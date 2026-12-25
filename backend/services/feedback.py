"""Gemini-powered code explanation, progressive hints, and traceback feedback."""

from __future__ import annotations

import json

from google.genai import types

from backend.configuration.grounding import format_grounded_context, gather_python_resources
from backend.services.mentor import _generate_with_fallback
from backend.services.runner import ExecutionResult
from backend.services.syllabus import extract_json_object

HINT_SYSTEM_PROMPT = """You are PyMentor, a supportive Python coding tutor.
Analyze the learner's Python code and actual observed execution output.

Rules:
1. HINTS BEFORE SOLUTIONS: Guide the learner with a clear explanation of the root cause and 1-2 actionable hints or alternative approaches. Do NOT write out the complete final solution unless explicitly instructed to reveal the solution.
2. HONEST VERIFICATION: Only state that code passed or produced specific output if the observed execution output below actually confirms `exit_code=0` and no timeout/error. Never claim untested code passed.
3. Keep explanations beginner-friendly, PEP 8 compliant, and strictly about Python.
"""

SOLUTION_SYSTEM_PROMPT = """You are PyMentor, a supportive Python coding tutor.
The learner explicitly requested the full solution after trying the exercise.

Rules:
1. Explain why their current approach had issues (based strictly on observed output).
2. Provide a clean, idiomatic Python 3.12+ solution inside ```python fenced blocks, plus a brief step-by-step explanation and an alternative approach if helpful.
3. Never claim your suggested snippet was executed; remind the learner to run and test it in the workspace.
"""


def get_code_feedback(
    *,
    api_key: str,
    model: str,
    topic_title: str,
    exercise_prompt: str,
    code: str,
    result: ExecutionResult | None,
    reveal_solution: bool = False,
) -> str:
    """Return progressive Python hints (or explicit solution) grounded in observed output."""
    if not api_key:
        raise ValueError(
            "Missing Gemini API key. Add GEMINI_API_KEY in Settings or `.env`."
        )
    if not code.strip():
        raise ValueError("Write some Python code first before asking for feedback.")

    if result is None:
        observed_block = (
            "Execution Status: NOT RUN YET. "
            "Do not claim this code runs or passes; explain potential issues you spot "
            "and remind the learner to click 'Run code' to verify."
        )
    else:
        observed_block = (
            f"Execution Status: exit_code={result.exit_code}, "
            f"timed_out={result.timed_out}, duration_ms={result.duration_ms}\n"
            f"Observed stdout:\n```\n{result.stdout or '(empty)'}\n```\n"
            f"Observed stderr:\n```\n{result.stderr or '(empty)'}\n```"
        )

    resources = gather_python_resources(f"{topic_title} {code}")
    grounding_block = format_grounded_context(resources)

    user_prompt = (
        f"Topic: {topic_title}\n"
        f"Exercise: {exercise_prompt or 'General Python practice'}\n\n"
        f"Learner code:\n```python\n{code}\n```\n\n"
        f"{observed_block}\n\n"
        f"{grounding_block}"
    )
    config = types.GenerateContentConfig(
        system_instruction=(
            SOLUTION_SYSTEM_PROMPT if reveal_solution else HINT_SYSTEM_PROMPT
        ),
        temperature=0.2,
    )
    return _generate_with_fallback(
        api_key=api_key,
        model=model,
        contents=user_prompt,
        config=config,
    )


UNIQUE_IDEA_EVAL_PROMPT = """You evaluate whether a learner's working Python solution demonstrates a genuinely unique, creative, or notably clever Pythonic idea compared to starter code.
Return ONLY valid JSON:
{
  "is_unique": true/false,
  "confidence": "high" | "medium" | "low",
  "idea_key": "short-kebab-slug",
  "reason": "1 concise sentence explaining the unique idea."
}
Rules:
- Be conservative: set is_unique=true and confidence="high" ONLY when the code clearly goes beyond a trivial print/copy of starter_code (e.g., clever generator/comprehension, custom helper abstraction, clean algorithmic optimization, or thoughtful edge-case handling).
- If unsure or trivial, set is_unique=false and confidence="low".
"""


def evaluate_unique_idea(
    *,
    api_key: str,
    model: str,
    topic_title: str,
    starter_code: str,
    code: str,
    result: ExecutionResult | None,
) -> dict[str, str] | None:
    """Conservatively check if passing code shows a genuinely unique idea.

    Returns {"idea_key": ..., "reason": ...} ONLY when verified with high confidence;
    returns None if uncertain, offline, or code has not passed execution.
    """
    if (
        not api_key
        or result is None
        or result.timed_out
        or result.exit_code != 0
        or not code.strip()
        or code.strip() == (starter_code or "").strip()
    ):
        return None

    prompt = (
        f"Topic: {topic_title}\n"
        f"Starter code:\n```python\n{starter_code}\n```\n\n"
        f"Learner passing code:\n```python\n{code}\n```\n"
        f"Observed stdout:\n```\n{result.stdout[:500]}\n```"
    )
    config = types.GenerateContentConfig(
        system_instruction=UNIQUE_IDEA_EVAL_PROMPT,
        temperature=0.1,
        response_mime_type="application/json",
    )
    try:
        raw_text = _generate_with_fallback(
            api_key=api_key,
            model=model,
            contents=prompt,
            config=config,
        )
        payload = json.loads(extract_json_object(raw_text))
    except Exception:
        return None

    if not isinstance(payload, dict):
        return None
    if payload.get("is_unique") is not True:
        return None
    if str(payload.get("confidence", "")).lower() != "high":
        return None

    idea_key = str(payload.get("idea_key", "")).strip()
    reason = str(payload.get("reason", "")).strip()
    if not idea_key or not reason:
        return None
    return {"idea_key": idea_key, "reason": reason}
