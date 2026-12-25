"""Settings page: Learner profile, timezone, accessibility, and developer API controls."""

from __future__ import annotations

from pathlib import Path as _Path  # PROJECT_ROOT_BOOTSTRAP
import sys as _sys
_ROOT = str(_Path(__file__).resolve().parents[2])
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import streamlit as st

from backend.configuration.chatbot import DEFAULT_MODELS, SKILL_LEVEL_GUIDANCE
from frontend.components.session import COMMON_TIMEZONES, render_app_sidebar
from frontend.components.theme import get_app_favicon
from backend.models.connection import get_connection
from backend.models.queries import get_or_create_user, update_user_preferences
from backend.services.reminders import sync_reminders_for_user


def main() -> None:
    """Render Learner Preferences and Developer AI Settings off the main dashboard."""
    st.set_page_config(
        page_title="PyMentor — Settings",
        page_icon=get_app_favicon(),
        layout="wide",
    )
    ctx = render_app_sidebar(active_page="settings")
    user = ctx["user"]

    st.markdown('<h1 class="pym-greeting">⚙️ Settings & Preferences</h1>', unsafe_allow_html=True)
    st.markdown(
        '<div class="pym-subgreeting">Manage your learner profile, timezone, accessibility, and AI backend options</div>',
        unsafe_allow_html=True,
    )

    tab_learner, tab_accounts, tab_developer = st.tabs(
        ["Learner & Accessibility", "Learner Profiles", "Developer & Gemini API"]
    )

    with tab_learner:
        skill_keys = list(SKILL_LEVEL_GUIDANCE.keys())
        cur_skill = (
            skill_keys.index(user["skill_level"])
            if user["skill_level"] in skill_keys
            else 0
        )
        tz_options = list(COMMON_TIMEZONES)
        if user["iana_timezone"] not in tz_options:
            tz_options.insert(0, user["iana_timezone"])

        c1, c2 = st.columns(2)
        with c1:
            new_skill = st.selectbox(
                "Default Python Level",
                options=skill_keys,
                index=cur_skill,
                key="set_skill",
            )
            selected_tz = st.selectbox(
                "Timezone (IANA)",
                options=tz_options,
                index=tz_options.index(user["iana_timezone"]),
                key="set_tz",
            )
            custom_tz = st.text_input(
                "Custom IANA Timezone (optional)",
                placeholder="e.g. Asia/Tokyo",
                key="set_custom_tz",
            ).strip()
        with c2:
            opt_in = st.toggle(
                "Enable In-App Study Reminders",
                value=bool(user.get("reminders_opt_in", 1)),
                key="set_opt_in",
            )
            study_hour = int(
                st.number_input(
                    "Preferred Daily Study Hour (0–23 local)",
                    min_value=0,
                    max_value=23,
                    value=int(user.get("preferred_study_hour", 19)),
                    key="set_study_hour",
                )
            )
            reduced_motion = st.toggle(
                "Reduced Motion (disable milestone animations)",
                value=bool(user.get("reduced_motion", 0)),
                key="set_reduced_motion",
            )

        if st.button("Save Learner Settings", type="primary", key="btn_save_learner"):
            target_tz = custom_tz or selected_tz
            try:
                ZoneInfo(target_tz)
            except ZoneInfoNotFoundError:
                st.error(f"Invalid IANA timezone `{target_tz}`.")
            else:
                conn = get_connection()
                try:
                    update_user_preferences(
                        conn,
                        user_id=int(user["id"]),
                        iana_timezone=target_tz,
                        skill_level=new_skill,
                        reminders_opt_in=opt_in,
                        preferred_study_hour=study_hour,
                        reduced_motion=reduced_motion,
                    )
                    sync_reminders_for_user(conn, owner_id=int(user["id"]))
                    st.success("Learner preferences saved!")
                    st.rerun()
                finally:
                    conn.close()

    with tab_accounts:
        st.subheader("Create or Switch Local Learner Profile")
        new_username = st.text_input(
            "Username",
            placeholder="e.g. priya",
            key="acct_new_username",
        ).strip()
        new_display = st.text_input(
            "Display Name",
            placeholder="e.g. Priya",
            key="acct_new_display",
        ).strip()
        if st.button("Create & Switch Profile", key="btn_create_profile"):
            if not new_username:
                st.warning("Enter a username first.")
            else:
                conn = get_connection()
                try:
                    created = get_or_create_user(
                        conn,
                        username=new_username,
                        display_name=new_display or new_username,
                        iana_timezone=str(user["iana_timezone"]),
                        skill_level=str(user["skill_level"]),
                    )
                    st.session_state.active_username = created["username"]
                    st.session_state.pop("syllabus_draft", None)
                    st.session_state.pop("syllabus_schedule", None)
                    st.success(f"Switched to profile `{created['username']}`.")
                    st.rerun()
                finally:
                    conn.close()

    with tab_developer:
        st.subheader("Gemini API & Model Configuration")
        st.caption(
            "Developer controls live here so the learner dashboard stays clean. "
            "By default, your key and model are loaded from `.env`."
        )
        api_override = st.text_input(
            "Override Gemini API Key (session only)",
            value=str(st.session_state.get("dev_api_key_override", "")),
            type="password",
            placeholder="Leave blank to use GEMINI_API_KEY from .env",
            key="input_dev_api_key",
        )
        models = ctx["models"]
        cur_model = ctx["model"]
        model_idx = models.index(cur_model) if cur_model in models else 0
        chosen_model = st.selectbox(
            "Gemini Model",
            options=models,
            index=model_idx,
            key="input_dev_model",
        )
        custom_model = st.text_input(
            "Custom Model ID (optional)",
            value=str(st.session_state.get("dev_custom_model", "")),
            placeholder=f"e.g. {DEFAULT_MODELS[0]}",
            key="input_dev_custom_model",
        ).strip()
        temperature = st.slider(
            "Creativity (Temperature)",
            min_value=0.0,
            max_value=1.0,
            value=float(ctx["temperature"]),
            step=0.1,
            key="input_dev_temp",
        )
        grounding_enabled = st.toggle(
            "Global Python Grounding (docs.python.org, PyPI & PEPs)",
            value=bool(ctx["use_global_grounding"]),
            key="input_dev_grounding",
        )

        if st.button("Apply Developer Settings", key="btn_apply_dev"):
            st.session_state["dev_api_key_override"] = api_override.strip()
            st.session_state["dev_selected_model"] = chosen_model
            st.session_state["dev_custom_model"] = custom_model
            st.session_state["dev_temperature"] = float(temperature)
            st.session_state["dev_use_global_grounding"] = bool(grounding_enabled)
            st.success("Developer AI settings applied for this session.")


if __name__ == "__main__":
    main()
