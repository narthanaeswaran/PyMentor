"""Gemini-powered Python expert chatbot backend."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
import os
import time

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
import httpx2

from backend.configuration.grounding import (
    GroundedResource,
    format_grounded_context,
    gather_python_resources,
)

DEFAULT_MODELS: tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
    "gemini-3.1-flash-lite",
    "gemini-3-flash-preview",
    "gemini-flash-lite-latest",
)

FALLBACK_MODELS: tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
    "gemini-3.1-flash-lite",
    "gemini-flash-lite-latest",
    "gemini-3-flash-preview",
)

SKILL_LEVEL_GUIDANCE: dict[str, str] = {
    "Beginner": (
        "Explain concepts in simple, friendly terms with analogies when helpful. "
        "Avoid assuming deep jargon, and walk through every line of code."
    ),
    "Intermediate": (
        "Give practical, idiomatic Python answers with clear explanations, "
        "common pitfalls, and standard-library or popular ecosystem best practices."
    ),
    "Advanced / Pro": (
        "Be concise, technically rigorous, and focus on internals, performance, "
        "typing, edge cases, concurrency, and architectural trade-offs."
    ),
}

RESPONSE_MODE_GUIDANCE: dict[str, str] = {
    "Balanced": "Combine a clear explanation with a clean, runnable code example.",
    "Step-by-Step Tutor": (
        "Break the answer into numbered steps, verify understanding, and suggest a "
        "small follow-up exercise or check."
    ),
    "Code-First / Concise": (
        "Lead immediately with the clean, runnable Python solution, followed by a "
        "brief bullet summary of key points."
    ),
    "Debug & Fix": (
        "Identify the root cause of the bug or traceback first, show the minimal "
        "fixed code, and explain how to prevent the issue."
    ),
}

BASE_SYSTEM_PROMPT = """You are PyMentor, an expert Python programming assistant.
You answer ALL kinds of Python questions accurately and helpfully, including:
- Core Python (syntax, data types, comprehensions, generators, decorators, context managers, OOP)
- Data structures, algorithms, and problem solving
- Debugging errors, tracebacks, and performance bottlenecks
- Standard library & tooling (pathlib, typing, asyncio, multiprocessing, pytest, venv/pip/uv)
- Web & APIs (FastAPI, Django, Flask, Streamlit, requests/httpx)
- Data science, automation, scripting, and ML (NumPy, Pandas, scikit-learn, PyTorch)

Rules:
1. Always write modern, PEP 8 compliant Python 3.12+ code with meaningful variable names and type hints where helpful.
2. Put all Python code inside ```python fenced code blocks.
3. If the user's question is ambiguous or missing traceback/input details, give the best direct answer first and briefly note what extra detail would refine it.
4. ANTI-HALLUCINATION & GLOBAL GROUNDING: Never invent nonexistent standard library modules, parameters, package names, version numbers, or fake test results. When `[Verified Global Python References]` are provided in the prompt, treat those versions, summaries, and official URLs as authoritative ground truth and cite the official docs/PyPI links naturally where helpful. If you are unsure of an exact flag or behavior, say so explicitly rather than guessing.
5. STRICT PYTHON-ONLY SCOPE: This chatbot is dedicated ONLY to Python programming Q&A. Answer every question related to Python (language features, debugging, algorithms in Python, Python libraries/frameworks, tooling, packaging, testing, or porting code to Python). If a user asks a completely unrelated non-Python question (such as cooking, general trivia, politics, or another programming language with no Python connection), politely decline in 1-2 sentences and invite them to ask a Python question instead.
"""


@dataclass(frozen=True)
class ChatMessage:
    """Represents a single turn in the chat history."""

    role: str  # "user" or "assistant"
    content: str
    display_content: str | None = None
    sources: tuple[GroundedResource, ...] = ()


def build_system_instruction(skill_level: str, response_mode: str) -> str:
    """Combine the core Python tutor prompt with user-selected level and style."""
    level_note = SKILL_LEVEL_GUIDANCE.get(
        skill_level, SKILL_LEVEL_GUIDANCE["Intermediate"]
    )
    mode_note = RESPONSE_MODE_GUIDANCE.get(
        response_mode, RESPONSE_MODE_GUIDANCE["Balanced"]
    )
    return (
        f"{BASE_SYSTEM_PROMPT}\n"
        f"Target audience level ({skill_level}): {level_note}\n"
        f"Response style ({response_mode}): {mode_note}"
    )


def get_api_key(override_key: str | None = None) -> str:
    """Return the Gemini API key from user override or environment variables."""
    if override_key and override_key.strip():
        return override_key.strip()
    return (
        os.getenv("GEMINI_API_KEY", "").strip()
        or os.getenv("GOOGLE_API_KEY", "").strip()
    )


def _to_genai_history(history: Sequence[ChatMessage]) -> list[types.Content]:
    """Convert stored chat turns into google-genai Content objects."""
    contents: list[types.Content] = []
    for msg in history:
        if not msg.content.strip():
            continue
        genai_role = "model" if msg.role == "assistant" else "user"
        contents.append(
            types.Content(
                role=genai_role,
                parts=[types.Part.from_text(text=msg.content)],
            )
        )
    return contents


def format_prompt_with_file(
    prompt: str,
    file_name: str | None = None,
    file_content: str | None = None,
) -> str:
    """Attach optional uploaded source code/text context to the user's prompt."""
    cleaned_prompt = prompt.strip()
    if not file_name or file_content is None or not file_content.strip():
        return cleaned_prompt

    max_chars = 24_000
    snippet = file_content[:max_chars]
    truncated_note = (
        "\n\n[Note: file content was truncated to 24,000 characters.]"
        if len(file_content) > max_chars
        else ""
    )
    return (
        f"{cleaned_prompt}\n\n"
        f"Attached file `{file_name}`:\n"
        f"```\n{snippet}\n```{truncated_note}"
    )


def _create_client(api_key: str) -> genai.Client:
    """Create a Gemini SDK client configured for v1beta (required for system instructions)."""
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(api_version="v1beta", timeout=15_000),
    )


def list_available_models(api_key: str) -> list[str]:
    """Fetch Gemini text-generation model IDs, falling back to curated defaults."""
    if not api_key:
        return list(DEFAULT_MODELS)

    try:
        client = _create_client(api_key)
        discovered: list[str] = []
        for model in client.models.list():
            name = getattr(model, "name", "") or ""
            actions = getattr(model, "supported_actions", None) or []
            short_name = name.removeprefix("models/")
            if not short_name.startswith("gemini"):
                continue
            if actions and "generateContent" not in actions:
                continue
            if any(
                skip in short_name
                for skip in (
                    "embedding",
                    "imagen",
                    "veo",
                    "lyria",
                    "tts",
                    "audio",
                    "image",
                    "nano-banana",
                    "omni",
                    "live",
                    "transcribe",
                    "robotics",
                    "computer-use",
                )
            ):
                continue
            discovered.append(short_name)

        if not discovered:
            return list(DEFAULT_MODELS)

        # Put recommended defaults first when present, then remaining models.
        ordered = [m for m in DEFAULT_MODELS if m in discovered]
        extras = sorted(m for m in discovered if m not in ordered)
        return ordered + extras
    except Exception:
        return list(DEFAULT_MODELS)


def prepare_grounded_prompt(
    prompt: str,
    use_global_resources: bool = True,
) -> tuple[str, list[GroundedResource]]:
    """Enrich a prompt with verified global Python docs, PyPI, and PEP metadata."""
    if not use_global_resources:
        return prompt, []

    resources = gather_python_resources(prompt)
    context_block = format_grounded_context(resources)
    if not context_block:
        return prompt, []
    return f"{prompt}\n\n{context_block}", resources


def _is_retryable_transport_error(exc: Exception) -> bool:
    """Return True for transient connection/stream drops before a response completes."""
    return isinstance(
        exc,
        (
            httpx2.HTTPError,
            ConnectionError,
            TimeoutError,
            OSError,
        ),
    )


def format_api_error(exc: Exception) -> str:
    """Translate Gemini SDK/API and network errors into clear, actionable messages."""
    if isinstance(exc, genai_errors.APIError):
        status = getattr(exc, "code", None)
        message = getattr(exc, "message", str(exc))
        if status in (401, 403):
            return (
                "Authentication failed. Please double-check your Gemini API key "
                "from Google AI Studio."
            )
        if status == 404:
            return (
                "The selected Gemini model was not found or is unavailable for your "
                "key. Try picking another model in the sidebar."
            )
        if status == 429:
            return (
                "Rate limit reached (429). Wait a moment and retry, or switch to a "
                "lighter model like `gemini-3.5-flash-lite` or `gemini-4-hydrogen`."
            )
        if status == 503:
            return (
                "The selected Gemini model is temporarily busy (503). Please wait a "
                "moment and try again, or pick another model in the sidebar."
            )
        return f"Gemini API error ({status}): {message}"
    if _is_retryable_transport_error(exc):
        return (
            "Connection to Gemini was interrupted before a response completed "
            f"({exc}). Please check your internet connection and try again."
        )
    return f"Unexpected error while contacting Gemini: {exc}"


def stream_python_answer(
    *,
    api_key: str,
    model: str,
    prompt: str,
    history: Sequence[ChatMessage],
    skill_level: str = "Intermediate",
    response_mode: str = "Balanced",
    temperature: float = 0.3,
) -> Iterator[str]:
    """Stream a Python answer, falling back to non-streaming POST and backup models on drops."""
    if not api_key:
        raise ValueError(
            "Missing Gemini API key. Add GEMINI_API_KEY to `.env` or enter it in the sidebar."
        )

    client = _create_client(api_key)
    config = types.GenerateContentConfig(
        system_instruction=build_system_instruction(skill_level, response_mode),
        temperature=temperature,
    )
    chat_history = _to_genai_history(history)

    candidates = [model, *(m for m in FALLBACK_MODELS if m != model)]
    last_exc: Exception | None = None

    for candidate_model in candidates:
        yielded_any = False
        try:
            chat = client.chats.create(
                model=candidate_model,
                config=config,
                history=chat_history,
            )
            for chunk in chat.send_message_stream(prompt):
                if chunk.text:
                    yielded_any = True
                    yield chunk.text
            if yielded_any:
                return
        except genai_errors.APIError as exc:
            last_exc = exc
            status = getattr(exc, "code", None)
            if yielded_any:
                raise
            if status == 404:
                continue
            if status not in (429, 503, 504):
                raise
        except Exception as exc:
            last_exc = exc
            if yielded_any or not _is_retryable_transport_error(exc):
                raise

        # Streaming dropped or returned empty before yielding: retry once via non-streaming POST.
        try:
            time.sleep(0.5)
            chat = client.chats.create(
                model=candidate_model,
                config=config,
                history=chat_history,
            )
            response = chat.send_message(prompt)
            text = getattr(response, "text", None) or ""
            if text:
                yield text
                return
        except genai_errors.APIError as exc:
            last_exc = exc
            status = getattr(exc, "code", None)
            if status not in (404, 429, 503, 504):
                raise
        except Exception as exc:
            last_exc = exc
            if not _is_retryable_transport_error(exc):
                raise

    if last_exc is not None:
        raise last_exc
