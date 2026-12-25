"""AI Mentor page: Python-only Q&A chatbot with global Python resource grounding."""

from __future__ import annotations

from pathlib import Path as _Path  # PROJECT_ROOT_BOOTSTRAP
import sys as _sys
_ROOT = str(_Path(__file__).resolve().parents[2])
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

import streamlit as st

from backend.configuration.chatbot import (
    RESPONSE_MODE_GUIDANCE,
    SKILL_LEVEL_GUIDANCE,
    ChatMessage,
    format_api_error,
    format_prompt_with_file,
    prepare_grounded_prompt,
    stream_python_answer,
)
from frontend.components.session import render_app_sidebar
from frontend.components.theme import get_app_favicon
from backend.configuration.grounding import GroundedResource

STARTER_PROMPTS: list[tuple[str, str]] = [
    ("Core Python", "Explain Python decorators and generators with a practical example."),
    ("Debug Code", "Why do I get `TypeError: 'NoneType' object is not subscriptable` and how do I fix it?"),
    ("DSA & Logic", "Show me how to implement LRU Cache in Python cleanly and explain its time complexity."),
    ("FastAPI / Web", "Build a minimal FastAPI CRUD endpoint with Pydantic validation in Python."),
    ("Pandas / Data", "How do I group, aggregate, and handle missing values in a Pandas DataFrame?"),
    ("Async / Typing", "How does `asyncio.gather` work compared to threading in Python?"),
]


def init_mentor_state() -> None:
    """Initialize chat session state."""
    if "messages" not in st.session_state:
        st.session_state.messages = []
    if "queued_prompt" not in st.session_state:
        st.session_state.queued_prompt = None


def export_markdown(messages: list[ChatMessage]) -> str:
    """Format the current chat conversation as downloadable Markdown."""
    lines = ["# PyMentor Python Chat Export\n"]
    for msg in messages:
        speaker = "You" if msg.role == "user" else "PyMentor"
        lines.append(f"## {speaker}\n\n{msg.content}\n")
    return "\n".join(lines)


def render_sources(sources: tuple[GroundedResource, ...] | list[GroundedResource]) -> None:
    """Render verified global Python resource links under an assistant message."""
    if not sources:
        return
    links = " • ".join(f"[{src.title}]({src.url})" for src in sources)
    st.caption(f"Verified Global Resources: {links}")


def render_starter_cards() -> None:
    """Display quick-start example Python questions when chat is empty."""
    st.info(
        "Ask me anything about Python — basics, debugging tracebacks, OOP, "
        "algorithms, FastAPI/Django, Pandas/ML, async, testing, or code reviews!"
    )
    cols = st.columns(3)
    for idx, (label, prompt) in enumerate(STARTER_PROMPTS):
        with cols[idx % 3]:
            if st.button(f"{label}", key=f"starter_{idx}", use_container_width=True):
                st.session_state.queued_prompt = prompt
                st.rerun()


def handle_user_prompt(prompt: str, config: dict[str, object]) -> None:
    """Send user prompt to Gemini, stream the reply, and persist history."""
    history_before = list(st.session_state.messages)
    full_prompt = format_prompt_with_file(
        prompt,
        file_name=config["attached_name"],  # type: ignore[arg-type]
        file_content=config["attached_content"],  # type: ignore[arg-type]
    )

    display_prompt = (
        f"{prompt}\n\n*(Attached `{config['attached_name']}`)*"
        if config["attached_name"]
        else prompt
    )

    with st.chat_message("user", avatar="🧑‍💻"):
        st.markdown(display_prompt)

    with st.chat_message("assistant", avatar="🐍"):
        try:
            grounded_prompt, sources = prepare_grounded_prompt(
                full_prompt,
                use_global_resources=bool(config["use_global_grounding"]),
            )
            stream = stream_python_answer(
                api_key=str(config["api_key"]),
                model=str(config["model"]),
                prompt=grounded_prompt,
                history=history_before,
                skill_level=str(config["skill_level"]),
                response_mode=str(config["response_mode"]),
                temperature=float(config["temperature"]),
            )
            assistant_reply = st.write_stream(stream)
            reply_text = str(assistant_reply)
            render_sources(sources)
        except Exception as exc:
            st.error(format_api_error(exc))
            return

    st.session_state.messages.append(
        ChatMessage(role="user", content=full_prompt, display_content=display_prompt)
    )
    st.session_state.messages.append(
        ChatMessage(role="assistant", content=reply_text, sources=tuple(sources))
    )


def main() -> None:
    """Render the Python-only AI Mentor page."""
    st.set_page_config(
        page_title="PyMentor — AI Mentor",
        page_icon=get_app_favicon(),
        layout="wide",
    )
    init_mentor_state()
    ctx = render_app_sidebar(active_page="mentor")
    user = ctx["user"]

    st.markdown('<h1 class="pym-greeting">🐍 AI Python Mentor</h1>', unsafe_allow_html=True)
    st.markdown(
        '<div class="pym-subgreeting">Strictly dedicated to Python Q&A • Grounded in docs.python.org, PyPI & PEPs</div>',
        unsafe_allow_html=True,
    )

    skill_keys = list(SKILL_LEVEL_GUIDANCE.keys())
    default_skill = (
        skill_keys.index(user["skill_level"])
        if user["skill_level"] in skill_keys
        else 1
    )

    with st.expander("Study Style & Code Attachment", expanded=False):
        c1, c2, c3, c4 = st.columns([1.5, 1.5, 2, 1])
        with c1:
            skill_level = st.selectbox(
                "Python Level",
                options=skill_keys,
                index=default_skill,
                key="mentor_skill_level",
            )
        with c2:
            response_mode = st.selectbox(
                "Answer Style",
                options=list(RESPONSE_MODE_GUIDANCE.keys()),
                index=0,
                key="mentor_response_mode",
            )
        with c3:
            uploaded_file = st.file_uploader(
                "Attach Python file or traceback",
                type=["py", "txt", "md", "json", "csv", "log", "ipynb"],
                key="mentor_file_upload",
            )
        with c4:
            if st.button("Clear Chat", use_container_width=True):
                st.session_state.messages = []
                st.session_state.queued_prompt = None
                st.rerun()
            if st.session_state.messages:
                st.download_button(
                    "Export .md",
                    data=export_markdown(st.session_state.messages),
                    file_name="pymentor_chat.md",
                    mime="text/markdown",
                    use_container_width=True,
                )

    attached_name: str | None = None
    attached_content: str | None = None
    if uploaded_file is not None:
        attached_name = uploaded_file.name
        attached_content = uploaded_file.getvalue().decode("utf-8", errors="replace")
        st.caption(f"Attached `{attached_name}` ({len(attached_content):,} chars)")

    if not ctx["api_key"]:
        st.warning("No Gemini API key configured. Add `GEMINI_API_KEY` in Settings or `.env`.")

    config: dict[str, object] = {
        "api_key": ctx["api_key"],
        "model": ctx["model"],
        "skill_level": skill_level,
        "response_mode": response_mode,
        "temperature": ctx["temperature"],
        "use_global_grounding": ctx["use_global_grounding"],
        "attached_name": attached_name,
        "attached_content": attached_content,
    }

    starter_placeholder = st.empty()
    if not st.session_state.messages:
        with starter_placeholder.container():
            render_starter_cards()

    for msg in st.session_state.messages:
        avatar = "🧑‍💻" if msg.role == "user" else "🐍"
        with st.chat_message(msg.role, avatar=avatar):
            st.markdown(msg.display_content or msg.content)
            if msg.role == "assistant":
                render_sources(msg.sources)

    typed_prompt = st.chat_input(
        "Ask any Python question or paste your code/error...",
        key="chat_prompt_input",
    )
    active_prompt = typed_prompt or st.session_state.queued_prompt
    if st.session_state.queued_prompt:
        st.session_state.queued_prompt = None

    if active_prompt:
        starter_placeholder.empty()
        handle_user_prompt(active_prompt, config)


if __name__ == "__main__":
    main()
