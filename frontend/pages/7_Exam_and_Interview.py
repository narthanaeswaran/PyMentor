"""Phase 5A & 5B page: Source-linked exam prep notes and one-question-at-a-time interview trainer."""

from __future__ import annotations

from pathlib import Path as _Path  # PROJECT_ROOT_BOOTSTRAP
import sys as _sys
_ROOT = str(_Path(__file__).resolve().parents[2])
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from typing import Any

import streamlit as st

from backend.configuration.chatbot import format_api_error
from frontend.components.session import render_app_sidebar
from frontend.components.theme import celebrate_milestone, get_app_favicon
from backend.models.connection import get_connection
from backend.models.queries import list_user_syllabuses
from backend.services.interviews import (
    INTERVIEW_TRACKS,
    get_interview_session,
    list_interview_sessions,
    request_interview_hint,
    start_interview_session,
    submit_interview_answer,
)
from backend.services.resources import (
    StudyNoteValidationError,
    delete_study_note,
    generate_source_linked_note,
    list_user_study_notes,
)


def _render_exam_prep_tab(conn: Any, *, ctx: dict[str, Any], user: dict[str, Any]) -> None:
    owner_id = int(user["id"])
    st.subheader("Source-Linked Study Notes & Exam Prep")
    st.caption(
        "Every generated study note is grounded against retrieved official Python documentation & PEPs. "
        "Any unverified citation or claim is automatically flagged and stripped."
    )

    approved_syls = [
        s for s in list_user_syllabuses(conn, owner_id=owner_id) if s["status"] == "approved"
    ]
    syl_id = int(approved_syls[0]["id"]) if approved_syls else None

    topic_query = st.text_input(
        "Python Topic for Revision & Exam Prep",
        placeholder="e.g., decorators and functools, generators, OOP inheritance, PEP 8",
        key="exam_topic_input",
    )
    if st.button("Generate Source-Linked Notes", type="primary", key="btn_gen_exam_note"):
        with st.spinner("Retrieving official Python sources & verifying citations..."):
            try:
                note = generate_source_linked_note(
                    conn,
                    owner_id=owner_id,
                    topic_query=topic_query,
                    skill_level=str(user.get("skill_level") or "Beginner"),
                    api_key=str(ctx["api_key"]),
                    model=str(ctx["model"]),
                    syllabus_id=syl_id,
                )
                st.success(f"Saved private study note: **{note['title']}**")
                st.rerun()
            except (StudyNoteValidationError, ValueError) as exc:
                st.warning(str(exc))
            except Exception as exc:
                st.error(format_api_error(exc))

    notes = list_user_study_notes(conn, owner_id=owner_id)
    if not notes:
        st.info("No saved exam prep notes yet. Generate one above—notes remain private unless you opt in to share.")
        return

    st.markdown("---")
    st.markdown(f"#### Saved Study Notes ({len(notes)})")
    for note in notes:
        privacy_tag = "Shared via Opt-In" if note["is_shared"] else "Private"
        with st.expander(f"📘 {note['title']} ({privacy_tag})", expanded=(note["id"] == notes[0]["id"])):
            st.markdown(note["notes_markdown"])

            if note["unverified_claims"]:
                for flag in note["unverified_claims"]:
                    st.warning(flag)

            if note["citations"]:
                st.markdown("**Verified Official Sources**")
                for cit in note["citations"]:
                    st.markdown(f"- [{cit['title']}]({cit['url']}) (`{cit['source_type']}`)")

            if note["exam_questions"]:
                st.markdown("**Exam Practice Questions**")
                for idx, eq in enumerate(note["exam_questions"], start=1):
                    st.markdown(f"**Q{idx}.** {eq['question']}")
                    if eq.get("key_points"):
                        st.caption("Key points: " + " • ".join(eq["key_points"]))
                    with st.expander(f"Show Sample Answer #{idx}", expanded=False):
                        st.markdown(eq["sample_answer"])
                        if eq.get("citation_verified") and eq.get("source_url"):
                            st.caption(f"Verified reference: {eq['source_url']}")

            if st.button("Delete Note", key=f"del_note_{note['id']}"):
                delete_study_note(conn, owner_id=owner_id, note_id=int(note["id"]))
                st.rerun()


def _render_interview_tab(conn: Any, *, ctx: dict[str, Any], user: dict[str, Any]) -> None:
    owner_id = int(user["id"])
    st.subheader("Interactive Python Interview Trainer")
    st.caption(
        "Practice real technical interviews **one question at a time** with progressive hints and "
        "an end-of-session strengths/gaps summary."
    )

    sessions = list_interview_sessions(conn, owner_id=owner_id)
    active_sessions = [s for s in sessions if s["status"] == "active"]

    if not active_sessions:
        c1, c2, c3 = st.columns([2.2, 1.3, 1.0])
        with c1:
            track = st.selectbox(
                "Interview Track",
                options=list(INTERVIEW_TRACKS.keys()),
                format_func=lambda k: INTERVIEW_TRACKS[k],
                key="iv_track_sel",
            )
        with c2:
            difficulty = st.selectbox(
                "Difficulty",
                options=["beginner", "intermediate", "advanced"],
                format_func=str.title,
                key="iv_diff_sel",
            )
        with c3:
            num_q = st.number_input(
                "Questions",
                min_value=2,
                max_value=8,
                value=4,
                step=1,
                key="iv_count_sel",
            )
        if st.button("Start Interview Session", type="primary", key="btn_start_iv"):
            with st.spinner("Preparing Question #1..."):
                try:
                    start_interview_session(
                        conn,
                        owner_id=owner_id,
                        track=track,
                        difficulty=difficulty,
                        max_questions=int(num_q),
                        api_key=str(ctx["api_key"]),
                        model=str(ctx["model"]),
                    )
                    st.rerun()
                except ValueError as exc:
                    st.warning(str(exc))
                except Exception as exc:
                    st.error(format_api_error(exc))
    else:
        sess = get_interview_session(conn, owner_id=owner_id, session_id=int(active_sessions[0]["id"]))
        if sess is not None:
            idx = int(sess["current_index"])
            max_q = int(sess["max_questions"])
            current_q = sess["questions"][idx]

            with st.container(border=True):
                st.markdown(
                    f"**Active Session #{sess['id']}** • Track: `{sess['track']}` • "
                    f"**Question {idx + 1} of {max_q}**"
                )
                st.info(current_q["question"])

                ans_key = f"iv_ans_{sess['id']}_{idx}"
                user_answer = st.text_area(
                    "Your Answer",
                    height=150,
                    placeholder="Explain clearly or include short Python snippets...",
                    key=ans_key,
                )
                c_sub, c_hint = st.columns([2, 1])
                if c_hint.button("Get Interview Hint", key=f"btn_iv_hint_{sess['id']}_{idx}", use_container_width=True):
                    with st.spinner("Generating hint..."):
                        try:
                            hint = request_interview_hint(
                                conn,
                                owner_id=owner_id,
                                session_id=int(sess["id"]),
                                current_draft=user_answer,
                                api_key=str(ctx["api_key"]),
                                model=str(ctx["model"]),
                            )
                            st.session_state[f"iv_hint_txt_{sess['id']}_{idx}"] = hint
                        except Exception as exc:
                            st.error(format_api_error(exc))

                if c_sub.button("Submit Answer", type="primary", key=f"btn_iv_sub_{sess['id']}_{idx}", use_container_width=True):
                    with st.spinner("Evaluating your answer..."):
                        try:
                            updated = submit_interview_answer(
                                conn,
                                owner_id=owner_id,
                                session_id=int(sess["id"]),
                                user_answer=user_answer,
                                api_key=str(ctx["api_key"]),
                                model=str(ctx["model"]),
                            )
                            if updated["status"] == "completed":
                                st.session_state["iv_celebrate"] = True
                            st.rerun()
                        except ValueError as exc:
                            st.warning(str(exc))
                        except Exception as exc:
                            st.error(format_api_error(exc))

                hint_txt = st.session_state.get(f"iv_hint_txt_{sess['id']}_{idx}")
                if hint_txt:
                    st.caption(f"💡 **Hint:** {hint_txt}")

            if sess["turns"]:
                st.markdown("##### Previous Turn Feedback")
                last_turn = sess["turns"][-1]
                st.markdown(
                    f"**Q{last_turn['question_index'] + 1} Score: {last_turn['score']}/10** — {last_turn['evaluation']}"
                )

    past = [s for s in sessions if s["status"] == "completed"]
    if past:
        st.markdown("---")
        st.markdown("#### Completed Mock Interviews")
        for ps in past[:5]:
            with st.expander(f"Session #{ps['id']} ({ps['track']} • {ps['difficulty']})", expanded=(ps["id"] == past[0]["id"])):
                if ps["summary_markdown"]:
                    st.markdown(ps["summary_markdown"])
                for t in ps["turns"]:
                    st.markdown(f"- **Q{t['question_index'] + 1} ({t['score']}/10):** {t['question']} — *{t['evaluation']}*")


def main() -> None:
    """Render the Exam Prep & Interview Trainer page."""
    st.set_page_config(
        page_title="PyMentor — Exam Prep & Interviews",
        page_icon=get_app_favicon(),
        layout="wide",
    )
    ctx = render_app_sidebar(active_page="exam_interview")
    user = ctx["user"]

    st.markdown('<h1 class="pym-greeting">🎓 Exam Prep & Interview Trainer</h1>', unsafe_allow_html=True)
    st.markdown(
        '<div class="pym-subgreeting">Source-verified Python revision notes and single-question interactive mock interviews</div>',
        unsafe_allow_html=True,
    )

    if st.session_state.pop("iv_celebrate", False):
        celebrate_milestone(
            "Mock interview completed! Review your strengths and focus areas below.",
            reduced_motion=bool(user.get("reduced_motion", 0)),
        )

    conn = get_connection()
    try:
        tab_notes, tab_iv = st.tabs(["📘 Source-Linked Notes & Exam Prep", "🎤 Interview Trainer"])
        with tab_notes:
            _render_exam_prep_tab(conn, ctx=ctx, user=user)
        with tab_iv:
            _render_interview_tab(conn, ctx=ctx, user=user)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
