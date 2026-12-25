"""Phase 1 + 2B page: Goal discussion, AI syllabus drafting, editing, approval, and progress."""

from __future__ import annotations

from pathlib import Path as _Path  # PROJECT_ROOT_BOOTSTRAP
import sys as _sys
_ROOT = str(_Path(__file__).resolve().parents[2])
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from datetime import date, datetime
from zoneinfo import ZoneInfo

import streamlit as st

from backend.configuration.chatbot import ChatMessage, format_api_error
from frontend.components.session import render_app_sidebar
from frontend.components.theme import get_app_favicon
from backend.models.connection import get_connection
from backend.models.queries import get_syllabus_details, list_user_syllabuses, update_user_preferences
from backend.services.mentor import discuss_learning_goal, generate_syllabus_draft
from backend.services.pdf_export import (
    MissingStudyHoursError,
    export_latest_approved_syllabus_pdf,
    update_topic_estimated_minutes,
)
from backend.services.reminders import sync_reminders_for_user
from backend.services.rewards import get_syllabus_progress
from backend.services.syllabus import (
    SyllabusDraft,
    SyllabusValidationError,
    TopicDraft,
    approve_and_save_syllabus,
    build_default_task_schedule,
    create_manual_starter_draft,
)


def _init_planner_state() -> None:
    if "goal_chat" not in st.session_state:
        st.session_state.goal_chat = []
    if "syllabus_draft" not in st.session_state:
        st.session_state.syllabus_draft = None
    if "syllabus_schedule" not in st.session_state:
        st.session_state.syllabus_schedule = []


def _reset_schedule_from_draft(draft: SyllabusDraft, start_day: date) -> None:
    st.session_state.syllabus_draft = draft
    st.session_state.syllabus_schedule = build_default_task_schedule(
        draft, start_date=start_day
    )


def _render_goal_discussion(
    ctx: dict[str, object],
    goal: str,
    skill_level: str,
    hours: float,
) -> str:
    st.subheader("1. Discuss Your Goals with PyMentor (Optional)")
    with st.expander("Chat about your goals before generating a syllabus", expanded=False):
        for msg in st.session_state.goal_chat:
            with st.chat_message(msg.role):
                st.markdown(msg.content)

        goal_msg = st.text_input(
            "Ask PyMentor to help shape your study plan",
            placeholder="e.g. I want to learn Python for data analysis in 6 weeks...",
            key="goal_chat_input",
        )
        col_send, col_clear = st.columns([1, 1])
        with col_send:
            if st.button("Ask Mentor", key="send_goal_chat", use_container_width=True):
                if not goal_msg.strip():
                    st.warning("Type a question or goal first.")
                else:
                    try:
                        reply = discuss_learning_goal(
                            api_key=str(ctx["api_key"]),
                            model=str(ctx["model"]),
                            user_message=goal_msg.strip(),
                            history=st.session_state.goal_chat,
                            skill_level=skill_level,
                            goal_hint=goal,
                            hours_per_week=hours,
                        )
                        st.session_state.goal_chat.append(
                            ChatMessage(role="user", content=goal_msg.strip())
                        )
                        st.session_state.goal_chat.append(
                            ChatMessage(role="assistant", content=reply)
                        )
                        st.rerun()
                    except Exception as exc:
                        st.error(format_api_error(exc))
        with col_clear:
            if st.button("Clear Goal Chat", key="clear_goal_chat", use_container_width=True):
                st.session_state.goal_chat = []
                st.rerun()

    return "\n".join(m.content for m in st.session_state.goal_chat if m.role == "user")


def _render_draft_editor(user: dict[str, object], start_day: date) -> None:
    draft: SyllabusDraft | None = st.session_state.syllabus_draft
    if draft is None:
        return

    st.subheader("3. Review, Edit & Approve Your Draft")
    st.info(
        "Nothing is saved to your schedule until you review the topics and click "
        "**Approve & Save Syllabus**."
    )

    draft.title = st.text_input("Syllabus Title", value=draft.title, key="edit_syl_title")
    draft.goal_summary = st.text_area(
        "Goal Summary",
        value=draft.goal_summary,
        height=70,
        key="edit_syl_goal",
    )

    topics_to_remove: list[int] = []
    for idx, topic in enumerate(draft.topics):
        with st.expander(f"Topic {idx + 1}: {topic.title}", expanded=(idx == 0)):
            topic.title = st.text_input(
                "Topic Title",
                value=topic.title,
                key=f"topic_title_{idx}",
            )
            topic.estimated_minutes = int(
                st.number_input(
                    "Estimated Minutes",
                    min_value=5,
                    max_value=600,
                    value=int(topic.estimated_minutes),
                    step=5,
                    key=f"topic_mins_{idx}",
                )
            )
            topic.lesson_markdown = st.text_area(
                "Lesson Summary",
                value=topic.lesson_markdown,
                height=90,
                key=f"topic_lesson_{idx}",
            )
            topic.exercise_prompt = st.text_area(
                "Hands-on Exercise Prompt",
                value=topic.exercise_prompt,
                height=70,
                key=f"topic_exercise_{idx}",
            )
            topic.starter_code = st.text_area(
                "Starter Code",
                value=topic.starter_code,
                height=90,
                key=f"topic_starter_{idx}",
            )
            tasks_text = st.text_area(
                "Tasks for this topic (one task per line)",
                value="\n".join(topic.tasks),
                height=80,
                key=f"topic_tasks_{idx}",
            )
            topic.tasks = [line.strip() for line in tasks_text.splitlines() if line.strip()]

            if len(draft.topics) > 1 and st.button(
                f"Remove Topic {idx + 1}",
                key=f"remove_topic_{idx}",
            ):
                topics_to_remove.append(idx)

    if topics_to_remove:
        for idx in sorted(topics_to_remove, reverse=True):
            draft.topics.pop(idx)
        _reset_schedule_from_draft(draft, start_day)
        st.rerun()

    col_add, col_resched = st.columns(2)
    with col_add:
        if st.button("Add Custom Topic", use_container_width=True):
            draft.topics.append(
                TopicDraft(
                    title=f"New Python Topic {len(draft.topics) + 1}",
                    lesson_markdown="Write a short overview of what you want to learn here.",
                    exercise_prompt="Read a name from stdin and print `Hello, <name>!`.",
                    starter_code='name = input().strip()\nprint(f"Hello, {name}!")\n',
                    estimated_minutes=45,
                    tasks=["Study topic notes", "Complete coding practice"],
                    public_tests=[
                        {"name": "Sample greeting", "stdin": "Python\n", "expected_stdout": "Hello, Python!"},
                    ],
                    hidden_tests=[
                        {"name": "Trim whitespace", "stdin": "  Ada  \n", "expected_stdout": "Hello, Ada!"},
                    ],
                )
            )
            _reset_schedule_from_draft(draft, start_day)
            st.rerun()
    with col_resched:
        if st.button("Rebuild Task Dates from Topics", use_container_width=True):
            try:
                _reset_schedule_from_draft(draft, start_day)
                st.rerun()
            except SyllabusValidationError as exc:
                st.error(str(exc))

    st.markdown("#### Task Schedule Preview (Editable Dates)")
    schedule = st.session_state.syllabus_schedule
    for s_idx, item in enumerate(schedule):
        c1, c2, c3 = st.columns([2, 3, 2])
        with c1:
            st.caption(f"Topic {item['topic_index'] + 1}: {item['topic_title']}")
        with c2:
            item["title"] = st.text_input(
                "Task",
                value=item["title"],
                key=f"sched_title_{s_idx}",
                label_visibility="collapsed",
            )
        with c3:
            item["due_date"] = st.date_input(
                "Due Date",
                value=item["due_date"],
                key=f"sched_date_{s_idx}",
                label_visibility="collapsed",
            )

    if st.button("Approve & Save Syllabus", type="primary", use_container_width=True):
        conn = get_connection()
        try:
            syllabus_id = approve_and_save_syllabus(
                conn,
                owner_id=int(user["id"]),
                draft=draft,
                scheduled_tasks=schedule,
                iana_timezone=str(user["iana_timezone"]),
            )
            sync_reminders_for_user(conn, owner_id=int(user["id"]))
            st.session_state.syllabus_draft = None
            st.session_state.syllabus_schedule = []
            st.success(f"Approved and saved syllabus #{syllabus_id} with {len(schedule)} tasks!")
            st.rerun()
        except SyllabusValidationError as exc:
            st.error(f"Cannot approve plan: {exc}")
        finally:
            conn.close()


def _render_saved_syllabuses(user: dict[str, object]) -> None:
    st.divider()
    st.subheader("Saved Approved Syllabuses")
    conn = get_connection()
    try:
        syllabuses = list_user_syllabuses(conn, owner_id=int(user["id"]))
        if not syllabuses:
            st.info("No approved syllabuses saved yet. Create and approve a syllabus above to begin.")
            return

        approved = [s for s in syllabuses if s["status"] == "approved"]
        if approved:
            try:
                pdf_bytes, pdf_filename = export_latest_approved_syllabus_pdf(
                    conn,
                    owner_id=int(user["id"]),
                    iana_timezone=str(user["iana_timezone"]),
                )
                st.download_button(
                    "Download syllabus PDF",
                    data=pdf_bytes,
                    file_name=pdf_filename,
                    mime="application/pdf",
                    type="primary",
                    key="btn_download_latest_pdf",
                )
            except MissingStudyHoursError as exc:
                st.warning(
                    "Enter estimated study minutes for these topics before exporting PDF:"
                )
                entered_mins: dict[int, int] = {}
                for mt in exc.missing_topics:
                    tid = int(mt["id"])
                    entered_mins[tid] = int(
                        st.number_input(
                            f"Estimated minutes for '{mt['title']}'",
                            min_value=5,
                            max_value=600,
                            value=45,
                            step=5,
                            key=f"missing_mins_{tid}",
                        )
                    )
                if st.button("Save Study Hours", key="btn_save_missing_hours"):
                    for tid, mins in entered_mins.items():
                        update_topic_estimated_minutes(
                            conn,
                            owner_id=int(user["id"]),
                            topic_id=tid,
                            estimated_minutes=mins,
                        )
                    st.success("Study hours saved!")
                    st.rerun()

        tz = ZoneInfo(str(user["iana_timezone"]))
        for syl in syllabuses:
            details = get_syllabus_details(
                conn,
                syllabus_id=int(syl["id"]),
                owner_id=int(user["id"]),
            )
            if not details:
                continue
            prog = get_syllabus_progress(
                conn,
                owner_id=int(user["id"]),
                syllabus_id=int(syl["id"]),
            )
            with st.expander(
                f"v{details['version']} — {details['title']} "
                f"({prog['completed_tasks']}/{prog['total_tasks']} tasks • {prog['percent']}%)",
                expanded=(syl["id"] == syllabuses[0]["id"]),
            ):
                st.progress(prog["percent"] / 100.0)
                st.write(f"**Goal:** {details['goal_summary']}")
                st.caption(
                    f"Weekly pace: {details['hours_per_week']} hrs/wk • "
                    f"Status: {details['status']} • Timezone: {user['iana_timezone']}"
                )
                for topic in details["topics"]:
                    st.markdown(
                        f"- **{topic['order_index'] + 1}. {topic['title']}** "
                        f"({topic['estimated_minutes']} min) — {topic['lesson_markdown']}"
                    )
                st.markdown("**Scheduled Tasks:**")
                for task in details["tasks"]:
                    due_local = datetime.fromisoformat(task["due_at_utc"]).astimezone(tz)
                    st.write(
                        f"• [{task['status']}] {task['title']} — "
                        f"Due {due_local.strftime('%Y-%m-%d %H:%M %Z')}"
                    )
    finally:
        conn.close()


def main() -> None:
    """Render the Syllabus Planner page."""
    st.set_page_config(
        page_title="PyMentor — Syllabus Planner",
        page_icon=get_app_favicon(),
        layout="wide",
    )
    _init_planner_state()
    ctx = render_app_sidebar(active_page="syllabus")
    user = ctx["user"]

    st.markdown('<h1 class="pym-greeting">📚 Syllabus Planner</h1>', unsafe_allow_html=True)
    st.markdown(
        f'<div class="pym-subgreeting">Design, customize, and approve your Python roadmap • {user["iana_timezone"]}</div>',
        unsafe_allow_html=True,
    )

    skill_options: list[str] = ctx["skill_options"]
    default_skill_idx = (
        skill_options.index(user["skill_level"])
        if user["skill_level"] in skill_options
        else 0
    )

    c1, c2, c3 = st.columns(3)
    with c1:
        skill_level = st.selectbox(
            "Current Python Level",
            options=skill_options,
            index=default_skill_idx,
            key="intake_skill",
        )
    with c2:
        hours_per_week = float(
            st.number_input(
                "Hours Available / Week",
                min_value=1.0,
                max_value=60.0,
                value=5.0,
                step=0.5,
                key="intake_hours",
            )
        )
    with c3:
        local_today = datetime.now(ZoneInfo(str(user["iana_timezone"]))).date()
        start_day = st.date_input("Start Date", value=local_today, key="intake_start")

    goal = st.text_area(
        "2. What is your Python learning goal?",
        placeholder="e.g. Learn Python from scratch to build FastAPI backends and pass coding interviews.",
        height=80,
        key="intake_goal",
    )

    discussion_notes = _render_goal_discussion(ctx, goal, skill_level, hours_per_week)

    col_ai, col_manual = st.columns(2)
    with col_ai:
        if st.button("Generate AI Syllabus Draft", type="primary", use_container_width=True):
            conn = get_connection()
            try:
                update_user_preferences(
                    conn,
                    user_id=int(user["id"]),
                    skill_level=skill_level,
                )
            finally:
                conn.close()

            effective_goal = goal.strip() or discussion_notes.strip()
            if not effective_goal:
                st.warning(
                    "Please describe your Python learning goal in box 2 above "
                    "(or discuss it in step 1) before generating an AI syllabus."
                )
            else:
                with st.spinner("PyMentor is designing your Python syllabus..."):
                    try:
                        draft = generate_syllabus_draft(
                            api_key=str(ctx["api_key"]),
                            model=str(ctx["model"]),
                            skill_level=skill_level,
                            goal=effective_goal,
                            hours_per_week=hours_per_week,
                            discussion_notes=discussion_notes,
                        )
                        _reset_schedule_from_draft(draft, start_day)
                        st.rerun()
                    except SyllabusValidationError as exc:
                        st.error(
                            f"AI draft could not be validated (no tasks were created): {exc}"
                        )
                    except ValueError as exc:
                        st.warning(str(exc))
                    except Exception as exc:
                        st.error(format_api_error(exc))

    with col_manual:
        if st.button("Start Blank / Manual Draft", use_container_width=True):
            draft = create_manual_starter_draft(
                goal=goal,
                skill_level=skill_level,
                hours_per_week=hours_per_week,
            )
            _reset_schedule_from_draft(draft, start_day)
            st.rerun()

    _render_draft_editor(user, start_day)
    _render_saved_syllabuses(user)


if __name__ == "__main__":
    main()
