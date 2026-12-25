"""Shared learner profile, navigation sidebar, and Gemini settings helpers."""

from __future__ import annotations

import html
import os
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
import streamlit as st

from backend.configuration.chatbot import (
    DEFAULT_MODELS,
    SKILL_LEVEL_GUIDANCE,
    get_api_key,
    list_available_models,
)
from frontend.components.theme import apply_pymentor_theme, get_favicon_data_uri
from backend.models.connection import get_connection
from backend.models.migrations import init_db
from backend.models.queries import get_or_create_user, list_users

COMMON_TIMEZONES: tuple[str, ...] = (
    "Asia/Kolkata",
    "UTC",
    "America/New_York",
    "America/Chicago",
    "America/Los_Angeles",
    "Europe/London",
    "Europe/Berlin",
    "Asia/Singapore",
    "Australia/Sydney",
)


@st.cache_data(ttl=300, show_spinner=False)
def cached_models(api_key: str) -> list[str]:
    """Cache available Gemini models briefly per API key."""
    return list_available_models(api_key)


def ensure_learner_initialized() -> dict[str, Any]:
    """Initialize SQLite and return the active learner profile row."""
    init_db()
    conn = get_connection()
    try:
        users = list_users(conn)
        if not users:
            default_user = get_or_create_user(
                conn,
                username="learner1",
                display_name="Learner 1",
                iana_timezone="Asia/Kolkata",
                skill_level="Beginner",
            )
            users = [default_user]

        active_username = st.session_state.get("active_username") or users[0]["username"]
        active_user = get_or_create_user(conn, username=str(active_username))
        st.session_state.active_username = active_user["username"]
        return active_user
    finally:
        conn.close()


def get_gemini_runtime_config() -> dict[str, Any]:
    """Resolve Gemini API key and model from Settings session state or .env (no sidebar clutter)."""
    env_file = Path(__file__).resolve().parents[2] / ".env"
    load_dotenv(dotenv_path=env_file, override=True)
    override_key = str(st.session_state.get("dev_api_key_override", "") or "")
    effective_key = get_api_key(override_key)

    models = cached_models(effective_key)
    env_model = os.getenv("GEMINI_MODEL", "").strip()
    saved_model = str(st.session_state.get("dev_selected_model", "") or "").strip()
    custom_model = str(st.session_state.get("dev_custom_model", "") or "").strip()

    if custom_model:
        active_model = custom_model
    elif saved_model in models:
        active_model = saved_model
    elif env_model in models:
        active_model = env_model
    else:
        active_model = models[0] if models else DEFAULT_MODELS[0]

    return {
        "api_key": effective_key,
        "model": active_model,
        "models": models,
        "temperature": float(st.session_state.get("dev_temperature", 0.2)),
        "use_global_grounding": bool(
            st.session_state.get("dev_use_global_grounding", True)
        ),
        "skill_options": list(SKILL_LEVEL_GUIDANCE.keys()),
    }


def _initials(name: str) -> str:
    parts = [p[0].upper() for p in name.strip().split() if p]
    return "".join(parts[:2]) or "PY"


def render_app_sidebar(active_page: str = "dashboard") -> dict[str, Any]:
    """Render the clean, compact reference-style sidebar without developer/API clutter."""
    apply_pymentor_theme()
    active_user = ensure_learner_initialized()
    ai_cfg = get_gemini_runtime_config()

    display_name = str(active_user.get("display_name") or active_user["username"])
    skill_level = str(active_user.get("skill_level") or "Beginner")
    tz_name = str(active_user.get("iana_timezone") or "UTC")
    initials = _initials(display_name)

    with st.sidebar:
        icon_uri = get_favicon_data_uri()
        brand_img = (
            f'<img src="{icon_uri}" alt="PyMentor" '
            f'style="width:30px;height:30px;border-radius:8px;vertical-align:middle;margin-right:8px;'
            f'box-shadow:0 2px 6px rgba(46,34,51,0.22);" />'
            if icon_uri
            else ""
        )
        st.markdown(
            f'<div class="pym-brand" style="display:flex;align-items:center;">{brand_img}<span>Py<span>M</span>entor</span></div>',
            unsafe_allow_html=True,
        )
        st.markdown(
            f'<div class="pym-avatar-row">'
            f'  <div class="pym-avatar-circle">{html.escape(initials)}</div>'
            f'  <div>'
            f'    <div class="pym-avatar-name">{html.escape(display_name)}</div>'
            f'    <div class="pym-avatar-sub">{html.escape(skill_level)} • {html.escape(tz_name)}</div>'
            f'  </div>'
            f'</div>',
            unsafe_allow_html=True,
        )

        st.page_link("app.py", label="Dashboard", icon="📊", disabled=(active_page == "dashboard"))
        st.page_link(
            "pages/1_AI_Mentor.py",
            label="AI Mentor",
            icon="💬",
            disabled=(active_page == "mentor"),
        )
        st.page_link(
            "pages/2_Syllabus_Planner.py",
            label="Syllabus Planner",
            icon="📚",
            disabled=(active_page == "syllabus"),
        )
        st.page_link(
            "pages/3_Calendar_and_Reminders.py",
            label="Calendar & Reminders",
            icon="📅",
            disabled=(active_page == "calendar"),
        )
        st.page_link(
            "pages/4_Coding_Workspace.py",
            label="Coding Workspace",
            icon="💻",
            disabled=(active_page == "workspace"),
        )
        st.page_link(
            "pages/5_Weekly_Assessment.py",
            label="Weekly Assessment",
            icon="📝",
            disabled=(active_page == "assessment"),
        )
        st.page_link(
            "pages/7_Exam_and_Interview.py",
            label="Exam & Interview",
            icon="🎓",
            disabled=(active_page == "exam_interview"),
        )
        st.page_link(
            "pages/8_Study_Groups.py",
            label="Study Groups",
            icon="👥",
            disabled=(active_page == "groups"),
        )
        st.page_link(
            "pages/6_Settings.py",
            label="Settings",
            icon="⚙️",
            disabled=(active_page == "settings"),
        )

        st.divider()

        conn = get_connection()
        try:
            users = list_users(conn)
        finally:
            conn.close()

        usernames = [u["username"] for u in users]
        current_idx = (
            usernames.index(active_user["username"])
            if active_user["username"] in usernames
            else 0
        )
        selected_username = st.selectbox(
            "Switch Learner",
            options=usernames,
            index=current_idx,
            key="sidebar_switch_learner",
        )
        if selected_username != active_user["username"]:
            st.session_state.active_username = selected_username
            st.session_state.pop("syllabus_draft", None)
            st.session_state.pop("syllabus_schedule", None)
            st.rerun()

        if st.button("Log out", key="sidebar_logout_btn", use_container_width=True):
            st.session_state["pym_authenticated"] = False
            st.session_state["pym_entered_app"] = False
            st.session_state.pop("syllabus_draft", None)
            st.session_state.pop("syllabus_schedule", None)
            st.switch_page("app.py")

    return {
        "user": active_user,
        **ai_cfg,
    }
