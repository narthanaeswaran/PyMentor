"""Phase 2 + 2B page: Timezone-aware task calendar, rescheduling, reminders, and completion badges."""

from __future__ import annotations

from pathlib import Path as _Path  # PROJECT_ROOT_BOOTSTRAP
import sys as _sys
_ROOT = str(_Path(__file__).resolve().parents[2])
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import streamlit as st

from frontend.components.session import render_app_sidebar
from frontend.components.theme import celebrate_milestone, get_app_favicon
from backend.models.connection import get_connection
from backend.models.queries import list_user_syllabuses, update_user_preferences
from backend.services.reminders import (
    dismiss_in_app_reminder,
    get_due_in_app_reminders,
    list_user_reminders,
    sync_reminders_for_user,
)
from backend.services.rewards import award_syllabus_badge_if_complete
from backend.services.tasks import (
    generate_tasks_for_approved_syllabus,
    list_tasks_by_bucket,
    reschedule_task,
    set_task_status,
)


def _render_in_app_reminders(user: dict[str, Any]) -> None:
    conn = get_connection()
    try:
        due_reminders = get_due_in_app_reminders(conn, owner_id=int(user["id"]))
        if not due_reminders:
            return

        tz = ZoneInfo(str(user["iana_timezone"]))
        st.subheader(f"Due In-App Reminders ({len(due_reminders)})")
        for rem in due_reminders:
            due_local = datetime.fromisoformat(rem["due_at_utc"]).astimezone(tz)
            c1, c2 = st.columns([5, 1])
            with c1:
                st.warning(
                    f"**{rem['task_title']}** (Topic: {rem['topic_title']}) — "
                    f"Due {due_local.strftime('%Y-%m-%d %H:%M %Z')}"
                )
            with c2:
                if st.button("Dismiss", key=f"dismiss_rem_{rem['id']}", use_container_width=True):
                    dismiss_in_app_reminder(
                        conn,
                        owner_id=int(user["id"]),
                        reminder_id=int(rem["id"]),
                    )
                    st.rerun()
    finally:
        conn.close()


def _render_reminder_preferences(user: dict[str, Any]) -> dict[str, Any]:
    with st.expander("Reminder Preferences & App-Closed Limitations", expanded=False):
        col1, col2, col3 = st.columns(3)
        with col1:
            opt_in = st.toggle(
                "Enable In-App Reminders",
                value=bool(user.get("reminders_opt_in", 1)),
                key="pref_reminders_opt_in",
            )
        with col2:
            lead_options = [0, 15, 30, 60, 120, 240]
            cur_lead = int(user.get("reminder_lead_minutes", 60))
            if cur_lead not in lead_options:
                lead_options.append(cur_lead)
                lead_options.sort()
            lead_mins = st.selectbox(
                "Remind Before Due Time (minutes)",
                options=lead_options,
                index=lead_options.index(cur_lead),
                key="pref_lead_mins",
            )
        with col3:
            study_hour = int(
                st.number_input(
                    "Preferred Study Hour (0–23 local)",
                    min_value=0,
                    max_value=23,
                    value=int(user.get("preferred_study_hour", 19)),
                    step=1,
                    key="pref_study_hour",
                )
            )

        if st.button("Save Reminder Preferences", key="save_rem_prefs"):
            conn = get_connection()
            try:
                user = update_user_preferences(
                    conn,
                    user_id=int(user["id"]),
                    reminders_opt_in=opt_in,
                    reminder_lead_minutes=int(lead_mins),
                    preferred_study_hour=study_hour,
                )
                sync_reminders_for_user(conn, owner_id=int(user["id"]))
                st.success("Reminder preferences updated.")
                st.rerun()
            finally:
                conn.close()

        st.info(
            "**How reminders work right now:** In-app reminders are checked automatically "
            "whenever you open PyMentor (no background scheduler inside Streamlit reruns). "
            "**Limitation when closed:** If your browser or computer is closed, Streamlit "
            "cannot send notifications by itself—background delivery requires running "
            "`jobs/send_reminders.py` via an external OS scheduler (or always-on host) "
            "and configuring an opt-in email provider after reviewing free-tier limits."
        )
    return user


def _render_syllabus_sync(user: dict[str, Any]) -> None:
    conn = get_connection()
    try:
        syllabuses = list_user_syllabuses(conn, owner_id=int(user["id"]))
        approved = [s for s in syllabuses if s["status"] == "approved"]
        if not approved:
            return

        with st.expander("Sync Missing Tasks from Approved Syllabus", expanded=False):
            options = {f"v{s['version']} — {s['title']}": int(s["id"]) for s in approved}
            chosen_label = st.selectbox(
                "Approved Syllabus",
                options=list(options.keys()),
                key="sync_syl_select",
            )
            local_today = datetime.now(ZoneInfo(str(user["iana_timezone"]))).date()
            start_day = st.date_input(
                "Start date for any unscheduled topics",
                value=local_today,
                key="sync_syl_start",
            )
            if st.button("Generate Missing Tasks (Duplicate-Safe)", key="btn_sync_tasks"):
                created = generate_tasks_for_approved_syllabus(
                    conn,
                    owner_id=int(user["id"]),
                    syllabus_id=options[chosen_label],
                    start_date=start_day,
                    iana_timezone=str(user["iana_timezone"]),
                    study_hour=int(user.get("preferred_study_hour", 19)),
                )
                sync_reminders_for_user(conn, owner_id=int(user["id"]))
                if created:
                    st.success(f"Created {len(created)} new task(s) from syllabus topics.")
                else:
                    st.info("All topics in this syllabus already have scheduled tasks.")
                st.rerun()
    finally:
        conn.close()


def _render_task_list(
    tasks: list[dict[str, Any]],
    *,
    user: dict[str, Any],
    bucket_name: str,
) -> None:
    if not tasks:
        st.caption(f"No {bucket_name} tasks.")
        return

    study_hour = int(user.get("preferred_study_hour", 19))
    tz_name = str(user["iana_timezone"])

    for task in tasks:
        task_id = int(task["id"])
        due_str = task["local_due_dt"].strftime("%Y-%m-%d %H:%M %Z")
        with st.container(border=True):
            c_info, c_date, c_actions = st.columns([4, 2, 2])
            with c_info:
                st.markdown(f"**{task['title']}**")
                st.caption(
                    f"Topic: {task['topic_title']} • Syllabus: {task['syllabus_title']} • Due: {due_str}"
                )
            with c_date:
                new_date = st.date_input(
                    "Reschedule date",
                    value=task["local_due_date"],
                    key=f"date_{bucket_name}_{task_id}",
                    label_visibility="collapsed",
                )
                if st.button(
                    "Reschedule",
                    key=f"resched_{bucket_name}_{task_id}",
                    use_container_width=True,
                ):
                    conn = get_connection()
                    try:
                        reschedule_task(
                            conn,
                            owner_id=int(user["id"]),
                            task_id=task_id,
                            new_local_date=new_date,
                            iana_timezone=tz_name,
                            study_hour=study_hour,
                        )
                        sync_reminders_for_user(conn, owner_id=int(user["id"]))
                        st.rerun()
                    finally:
                        conn.close()
            with c_actions:
                if task["status"] == "completed":
                    if st.button(
                        "Reopen",
                        key=f"reopen_{bucket_name}_{task_id}",
                        use_container_width=True,
                    ):
                        conn = get_connection()
                        try:
                            set_task_status(
                                conn,
                                owner_id=int(user["id"]),
                                task_id=task_id,
                                status="pending",
                            )
                            sync_reminders_for_user(conn, owner_id=int(user["id"]))
                            st.rerun()
                        finally:
                            conn.close()
                else:
                    if st.button(
                        "Open lesson",
                        key=f"open_{bucket_name}_{task_id}",
                        use_container_width=True,
                    ):
                        st.session_state["workspace_topic_id"] = int(task["topic_id"])
                        st.session_state["workspace_task_id"] = task_id
                        st.switch_page("pages/4_Coding_Workspace.py")
                    if st.button(
                        "Complete task",
                        key=f"complete_{bucket_name}_{task_id}",
                        type="primary",
                        use_container_width=True,
                    ):
                        conn = get_connection()
                        try:
                            set_task_status(
                                conn,
                                owner_id=int(user["id"]),
                                task_id=task_id,
                                status="completed",
                            )
                            sync_reminders_for_user(conn, owner_id=int(user["id"]))
                            newly = award_syllabus_badge_if_complete(
                                conn,
                                learner_id=int(user["id"]),
                                syllabus_id=int(task["syllabus_id"]),
                            )
                            if newly:
                                st.session_state["just_awarded_badge"] = True
                            st.rerun()
                        finally:
                            conn.close()


def main() -> None:
    """Render the Calendar and Reminders page."""
    st.set_page_config(
        page_title="PyMentor — Calendar & Reminders",
        page_icon=get_app_favicon(),
        layout="wide",
    )
    ctx = render_app_sidebar(active_page="calendar")
    user = ctx["user"]

    if st.session_state.pop("just_awarded_badge", False):
        celebrate_milestone(
            "Milestone achieved! You earned the 'Syllabus Completed' badge!",
            reduced_motion=bool(user.get("reduced_motion", 0)),
        )

    st.markdown('<h1 class="pym-greeting">📅 Study Calendar & Reminders</h1>', unsafe_allow_html=True)
    st.markdown(
        f'<div class="pym-subgreeting">Manage daily Python study tasks in `{user["iana_timezone"]}`</div>',
        unsafe_allow_html=True,
    )

    _render_in_app_reminders(user)
    user = _render_reminder_preferences(user)
    _render_syllabus_sync(user)

    conn = get_connection()
    try:
        buckets = list_tasks_by_bucket(
            conn,
            owner_id=int(user["id"]),
            iana_timezone=str(user["iana_timezone"]),
        )
        reminders_history = list_user_reminders(conn, owner_id=int(user["id"]))
    finally:
        conn.close()

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Overdue", len(buckets["overdue"]))
    m2.metric("Today", len(buckets["today"]))
    m3.metric("Upcoming", len(buckets["upcoming"]))
    m4.metric("Completed", len(buckets["completed"]))

    tab_today, tab_overdue, tab_upcoming, tab_completed = st.tabs(
        [
            f"Today ({len(buckets['today'])})",
            f"Overdue ({len(buckets['overdue'])})",
            f"Upcoming ({len(buckets['upcoming'])})",
            f"Completed ({len(buckets['completed'])})",
        ]
    )
    with tab_today:
        _render_task_list(buckets["today"], user=user, bucket_name="today")
    with tab_overdue:
        _render_task_list(buckets["overdue"], user=user, bucket_name="overdue")
    with tab_upcoming:
        _render_task_list(buckets["upcoming"], user=user, bucket_name="upcoming")
    with tab_completed:
        _render_task_list(buckets["completed"], user=user, bucket_name="completed")

    with st.expander("Reminder Delivery Log", expanded=False):
        if not reminders_history:
            st.caption("No reminders scheduled yet.")
        else:
            for rem in reminders_history[:25]:
                st.write(
                    f"• `{rem['status']}` | {rem['task_title']} | "
                    f"Channel: `{rem['channel']}` | Attempts: {rem['attempt_count']} | "
                    f"Dedupe: `{rem['dedupe_key']}`"
                )


if __name__ == "__main__":
    main()
