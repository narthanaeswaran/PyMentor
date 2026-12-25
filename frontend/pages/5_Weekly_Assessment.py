"""Phase 4 page: Weekly Python assessments, grading, revision approvals, certificates, and credits."""

from __future__ import annotations

from pathlib import Path as _Path  # PROJECT_ROOT_BOOTSTRAP
import sys as _sys
_ROOT = str(_Path(__file__).resolve().parents[2])
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import streamlit as st

from backend.configuration.chatbot import format_api_error
from frontend.components.session import render_app_sidebar
from frontend.components.theme import AMBER_ACCENT, celebrate_milestone, get_app_favicon, render_svg_ring
from backend.models.connection import get_connection
from backend.models.queries import list_user_syllabuses
from backend.services.assessments import (
    AssessmentValidationError,
    approve_revision_tasks,
    build_revision_suggestions,
    create_or_load_weekly_assessment,
    get_assessment_results,
    list_syllabus_weeks_summary,
    submit_weekly_assessment,
)
from backend.services.credentials import (
    build_course_certificate_preview,
    build_weekly_badge_preview,
    check_course_certificate_eligibility,
    check_weekly_badge_eligibility,
    export_course_certificate_pdf,
    export_weekly_badge_pdf,
    generate_course_certificate,
    generate_weekly_badge,
    list_course_certificates,
    list_weekly_badges,
    render_badge_preview_html,
    render_certificate_preview_html,
)
from backend.services.credits import (
    get_credit_balance,
    get_credit_config,
    get_supportive_advice,
    list_milestone_badges,
)
from backend.services.reminders import sync_reminders_for_user
from backend.services.runner import run_python_code


def _render_question_inputs(
    assessment: dict[str, Any],
    questions: list[dict[str, Any]],
) -> list[str]:
    assessment_id = int(assessment["id"])
    answers: list[str] = []

    for idx, q in enumerate(questions):
        q_type = q["type"]
        with st.container(border=True):
            st.markdown(
                f"**Q{idx + 1} ({q_type.replace('_', ' ').upper()})** • Topic: *{q['topic_title']}*"
            )
            st.markdown(q["prompt"])

            if q_type == "mcq":
                options = q["options"]
                choice = st.radio(
                    "Choose one answer",
                    options=options,
                    key=f"assess_{assessment_id}_q_{idx}",
                    label_visibility="collapsed",
                )
                answers.append(str(choice))
            elif q_type == "predict_output":
                st.code(q["code_snippet"], language="python")
                out_val = st.text_input(
                    "Predicted output",
                    key=f"assess_{assessment_id}_q_{idx}",
                    placeholder="Type the exact output printed by the code...",
                )
                answers.append(str(out_val))
            else:
                # debug or coding
                code_key = f"assess_{assessment_id}_q_{idx}"
                if code_key not in st.session_state:
                    st.session_state[code_key] = q.get("starter_code", "")
                code_val = st.text_area(
                    "Python Code Answer",
                    key=code_key,
                    height=180,
                )
                first_tc = (q.get("test_cases") or [{}])[0]
                sample_stdin = str(first_tc.get("stdin", ""))
                if sample_stdin:
                    st.caption(f"Sample input (`stdin`): `{sample_stdin.strip()}` | Expected: `{first_tc.get('expected_stdout', '')}`")
                if st.button("Test locally", key=f"assess_{assessment_id}_run_{idx}"):
                    res = run_python_code(code_val, stdin_text=sample_stdin)
                    if res.exit_code == 0 and not res.timed_out:
                        st.code(res.stdout or "(empty stdout)", language="text")
                    else:
                        st.error(res.stderr or f"Exited with code {res.exit_code}")
                answers.append(str(code_val))

    return answers


def _render_results_and_revisions(
    conn: Any,
    *,
    user: dict[str, Any],
    syllabus_id: int,
    assessment_id: int,
    week_summary: dict[str, Any],
) -> None:
    results = get_assessment_results(
        conn,
        owner_id=int(user["id"]),
        assessment_id=assessment_id,
    )
    if not results or results["status"] != "submitted":
        return

    score = float(results["score_percent"] or 0.0)
    questions = results["questions"]
    graded_answers = results["answers"]
    correct_count = sum(1 for a in graded_answers if a["is_correct"])

    st.subheader(f"Results — {correct_count} / {len(questions)} ({score:.0f}%)")
    c_ring, c_detail = st.columns([1, 2])
    with c_ring:
        st.markdown(
            render_svg_ring(
                percent=round(score),
                title="Assessment Score",
                subtitle=f"{correct_count} of {len(questions)} correct",
                ring_color=AMBER_ACCENT,
            ),
            unsafe_allow_html=True,
        )
    with c_detail:
        weak_topics: list[str] = []
        for idx, ans in enumerate(graded_answers):
            icon = "✅" if ans["is_correct"] else "❌"
            st.markdown(f"{icon} **Q{idx + 1} ({ans['topic_title']})** — {ans['feedback_text']}")
            if not ans["is_correct"] and ans["topic_title"] not in weak_topics:
                weak_topics.append(str(ans["topic_title"]))

    if weak_topics:
        suggestions = build_revision_suggestions(
            conn,
            owner_id=int(user["id"]),
            syllabus_id=syllabus_id,
            weak_topics=weak_topics,
        )
        if suggestions:
            st.markdown("---")
            st.subheader("Optional Revision Tasks (Requires Your Approval)")
            st.caption("Select any weak-topic revision tasks you want added to your calendar.")
            chosen_items: list[dict[str, Any]] = []
            for s_idx, item in enumerate(suggestions):
                if st.checkbox(
                    item["title"],
                    value=True,
                    key=f"rev_chk_{assessment_id}_{s_idx}",
                ):
                    chosen_items.append(item)

            local_today = datetime.now(ZoneInfo(str(user["iana_timezone"]))).date()
            rev_due = st.date_input(
                "Schedule approved revision tasks for",
                value=local_today + timedelta(days=1),
                key=f"rev_date_{assessment_id}",
            )
            if st.button(
                "Approve & Add Revision Tasks",
                type="primary",
                key=f"rev_approve_{assessment_id}",
            ):
                created = approve_revision_tasks(
                    conn,
                    owner_id=int(user["id"]),
                    syllabus_id=syllabus_id,
                    approved_items=chosen_items,
                    due_date=rev_due,
                    iana_timezone=str(user["iana_timezone"]),
                    study_hour=int(user.get("preferred_study_hour", 19)),
                )
                sync_reminders_for_user(conn, owner_id=int(user["id"]))
                st.success(f"Added {len(created)} revision task(s) to your calendar!")
                st.rerun()


def _render_weekly_badges_tab(
    conn: Any,
    *,
    user: dict[str, Any],
    active_syl: dict[str, Any],
    weeks: list[dict[str, Any]],
) -> None:
    owner_id = int(user["id"])
    syllabus_id = int(active_syl["id"])
    tz_name = str(user["iana_timezone"])

    st.subheader("Credit-Tiered Weekly Badges")
    st.caption(
        "Eligible once all required tasks for a week are completed. Your tier is captured from "
        "your credit balance at generation (40+: High-Achievement • 30–39: Steady-Progress • <30: Encouraging) "
        "and previously issued badges stay preserved even if credits later drop."
    )

    week_nums = [int(w["week_number"]) for w in weeks]
    chosen_wk = st.selectbox(
        "Choose Week for Weekly Badge",
        options=week_nums,
        format_func=lambda wn: f"Week {wn}",
        key="wb_week_select",
    )
    elig = check_weekly_badge_eligibility(
        conn,
        owner_id=owner_id,
        syllabus_id=syllabus_id,
        week_number=int(chosen_wk),
        iana_timezone=tz_name,
    )
    tier = elig["tier"]
    st.caption(
        f"Week {chosen_wk} progress: **{elig['completed_tasks']}/{elig['total_tasks']}** required tasks • "
        f"Current balance: **{elig['credits_balance']} cr** -> Tier: **{tier.tier_label}**"
    )

    already_issued = elig["already_issued"]
    if already_issued is not None:
        st.success(
            f"Week {chosen_wk} badge already issued (`{already_issued['issuance_id']}`). "
            "You can download the PDF anytime below without creating duplicates."
        )
        st.markdown(render_badge_preview_html(already_issued), unsafe_allow_html=True)
        pdf_bytes = export_weekly_badge_pdf(already_issued)
        st.download_button(
            "Download Weekly Badge PDF",
            data=pdf_bytes,
            file_name=f"pymentor_week_{chosen_wk}_badge.pdf",
            mime="application/pdf",
            type="primary",
            key=f"wb_dl_active_{chosen_wk}",
        )
    elif not elig["eligible"]:
        for reason in elig["unfinished_reasons"]:
            st.warning(reason)
    else:
        default_name = str(user.get("display_name") or "").strip() or str(user["username"])
        default_course = str(active_syl["title"])
        name_val = st.text_input(
            "Full Name on Badge",
            value=default_name,
            key=f"wb_name_{syllabus_id}_{chosen_wk}",
        )
        course_val = st.text_input(
            "Course Name on Badge",
            value=default_course,
            key=f"wb_course_{syllabus_id}_{chosen_wk}",
        )
        preview_state_key = f"wb_preview_{syllabus_id}_{chosen_wk}"

        if st.button("Preview Weekly Badge", key=f"wb_preview_btn_{chosen_wk}"):
            try:
                preview = build_weekly_badge_preview(
                    conn,
                    owner_id=owner_id,
                    syllabus_id=syllabus_id,
                    week_number=int(chosen_wk),
                    learner_full_name=name_val,
                    course_name=course_val,
                    iana_timezone=tz_name,
                )
                st.session_state[preview_state_key] = preview
            except ValueError as exc:
                st.session_state.pop(preview_state_key, None)
                st.error(str(exc))

        preview = st.session_state.get(preview_state_key)
        if preview:
            # Keep confirmed details synced check or let learner inspect exact preview before confirming
            st.markdown("##### Badge Preview (Confirm Details Below Before Generating)")
            st.markdown(render_badge_preview_html(preview), unsafe_allow_html=True)
            if st.button(
                "Confirm & Generate Badge",
                type="primary",
                key=f"wb_confirm_btn_{chosen_wk}",
            ):
                if name_val.strip() != preview["learner_full_name"] or course_val.strip() != preview["course_name"]:
                    st.warning("Details changed after preview—please click Preview Weekly Badge again to confirm.")
                else:
                    try:
                        issued = generate_weekly_badge(
                            conn,
                            owner_id=owner_id,
                            syllabus_id=syllabus_id,
                            week_number=int(chosen_wk),
                            learner_full_name=preview["learner_full_name"],
                            course_name=preview["course_name"],
                            iana_timezone=tz_name,
                        )
                        st.session_state.pop(preview_state_key, None)
                        st.session_state["assess_celebrate_msg"] = (
                            f"Issued Week {chosen_wk} {issued['tier_label']}!"
                        )
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))

    saved_badges = list_weekly_badges(conn, learner_id=owner_id)
    if saved_badges:
        st.markdown("---")
        st.markdown("#### Saved Weekly Badges")
        for wb in saved_badges:
            with st.container(border=True):
                c_vis, c_dl = st.columns([3, 1.3])
                with c_vis:
                    st.markdown(render_badge_preview_html(wb), unsafe_allow_html=True)
                with c_dl:
                    st.download_button(
                        f"Download Week {wb['week_number']} PDF",
                        data=export_weekly_badge_pdf(wb),
                        file_name=f"pymentor_week_{wb['week_number']}_badge_{wb['id']}.pdf",
                        mime="application/pdf",
                        key=f"wb_dl_saved_{wb['id']}",
                        use_container_width=True,
                    )


def _render_course_certificate_tab(
    conn: Any,
    *,
    user: dict[str, Any],
    active_syl: dict[str, Any],
) -> None:
    owner_id = int(user["id"])
    syllabus_id = int(active_syl["id"])
    tz_name = str(user["iana_timezone"])

    st.subheader("Course Completion Certificate")
    st.caption(
        "Requires BOTH: (1) at least one calendar month elapsed since recorded course start date, "
        "and (2) all required course tasks completed. Weekly task completion alone does not issue "
        "a course certificate, and credits are never required."
    )

    elig = check_course_certificate_eligibility(
        conn,
        owner_id=owner_id,
        syllabus_id=syllabus_id,
        iana_timezone=tz_name,
    )
    st.caption(
        f"Course Start Date: **{elig['course_start_date'].isoformat()}** • "
        f"Earliest Eligible Date: **{elig['earliest_eligible_date'].isoformat()}** • "
        f"Course Tasks: **{elig['completed_tasks']}/{elig['total_tasks']}** completed"
    )

    already_issued = elig["already_issued"]
    if already_issued is not None:
        st.success(
            f"Course Completion Certificate issued (`{already_issued['issuance_id']}`). "
            "Download your print-friendly A4 landscape PDF anytime below."
        )
        st.markdown(render_certificate_preview_html(already_issued), unsafe_allow_html=True)
        st.download_button(
            "Download Course Certificate PDF (A4 Landscape)",
            data=export_course_certificate_pdf(already_issued),
            file_name=f"pymentor_course_certificate_{syllabus_id}.pdf",
            mime="application/pdf",
            type="primary",
            key=f"cc_dl_active_{syllabus_id}",
        )
    elif not elig["eligible"]:
        st.warning(
            f"Not yet eligible. Earliest eligible date: **{elig['earliest_eligible_date'].isoformat()}**."
        )
        for reason in elig["unfinished_reasons"]:
            st.info(reason)
    else:
        default_name = str(user.get("display_name") or "").strip() or str(user["username"])
        default_course = str(active_syl["title"])
        name_val = st.text_input(
            "Full Name on Certificate",
            value=default_name,
            key=f"cc_name_{syllabus_id}",
        )
        course_val = st.text_input(
            "Course Name on Certificate",
            value=default_course,
            key=f"cc_course_{syllabus_id}",
        )
        preview_state_key = f"cc_preview_{syllabus_id}"

        if st.button("Preview Course Certificate", key=f"cc_preview_btn_{syllabus_id}"):
            try:
                preview = build_course_certificate_preview(
                    conn,
                    owner_id=owner_id,
                    syllabus_id=syllabus_id,
                    learner_full_name=name_val,
                    course_name=course_val,
                    iana_timezone=tz_name,
                )
                st.session_state[preview_state_key] = preview
            except ValueError as exc:
                st.session_state.pop(preview_state_key, None)
                st.error(str(exc))

        preview = st.session_state.get(preview_state_key)
        if preview:
            st.markdown("##### Certificate Preview (Confirm Details Below Before Generating)")
            st.markdown(render_certificate_preview_html(preview), unsafe_allow_html=True)
            if st.button(
                "Confirm & Generate Certificate",
                type="primary",
                key=f"cc_confirm_btn_{syllabus_id}",
            ):
                if name_val.strip() != preview["learner_full_name"] or course_val.strip() != preview["course_name"]:
                    st.warning("Details changed after preview—please click Preview Course Certificate again to confirm.")
                else:
                    try:
                        issued = generate_course_certificate(
                            conn,
                            owner_id=owner_id,
                            syllabus_id=syllabus_id,
                            learner_full_name=preview["learner_full_name"],
                            course_name=preview["course_name"],
                            iana_timezone=tz_name,
                        )
                        st.session_state.pop(preview_state_key, None)
                        st.session_state["assess_celebrate_msg"] = (
                            f"Congratulations! Course Certificate {issued['issuance_id']} generated!"
                        )
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))

    saved_certs = list_course_certificates(conn, learner_id=owner_id)
    if saved_certs and already_issued is None:
        st.markdown("---")
        st.markdown("#### Previous Course Certificates")
        for cc in saved_certs:
            with st.container(border=True):
                st.markdown(render_certificate_preview_html(cc), unsafe_allow_html=True)
                st.download_button(
                    f"Download Certificate PDF ({cc['course_name']})",
                    data=export_course_certificate_pdf(cc),
                    file_name=f"pymentor_certificate_{cc['id']}.pdf",
                    mime="application/pdf",
                    key=f"cc_dl_saved_{cc['id']}",
                )


def main() -> None:
    """Render the Weekly Assessment & Cheerful Credits page."""
    st.set_page_config(
        page_title="PyMentor — Weekly Assessment",
        page_icon=get_app_favicon(),
        layout="wide",
    )
    ctx = render_app_sidebar(active_page="assessment")
    user = ctx["user"]
    owner_id = int(user["id"])
    cfg = get_credit_config()

    st.markdown('<h1 class="pym-greeting">📝 Weekly Assessment & Credits</h1>', unsafe_allow_html=True)
    st.markdown(
        '<div class="pym-subgreeting">Check your weekly Python mastery, earn Cheerful Credits & certificates, and schedule optional revision</div>',
        unsafe_allow_html=True,
    )

    celebrate_msg = st.session_state.pop("assess_celebrate_msg", None)
    if celebrate_msg:
        display_text = (
            celebrate_msg
            if isinstance(celebrate_msg, str)
            else "Weekly assessment submitted! Check your feedback and progress below."
        )
        celebrate_milestone(
            display_text,
            reduced_motion=bool(user.get("reduced_motion", 0)),
        )

    conn = get_connection()
    try:
        balance = get_credit_balance(conn, learner_id=owner_id, config=cfg)
        advice = get_supportive_advice(conn, learner_id=owner_id, config=cfg)
        badges = list_milestone_badges(conn, learner_id=owner_id)
        approved_syllabuses = [
            s for s in list_user_syllabuses(conn, owner_id=owner_id) if s["status"] == "approved"
        ]

        c_bal, c_cfg = st.columns([2, 2])
        with c_bal:
            st.metric("Cheerful Credits Balance", balance)
        with c_cfg:
            st.caption(
                f"Starting grant: {cfg.starting_credits} • Late assessment: -{cfg.late_assessment_cost} cr • "
                f"Milestone badge: {cfg.milestone_threshold}+ cr • Core learning is always free"
            )

        if advice:
            st.info("**Supportive Study Tips:** " + " ".join(advice))
        if badges:
            st.caption("Milestone Badges: " + " • ".join(f"🏅 {b['title']}" for b in badges))

        if not approved_syllabuses:
            st.info("Create and approve a syllabus first to unlock weekly assessments.")
            if st.button("Create syllabus", type="primary"):
                st.switch_page("pages/2_Syllabus_Planner.py")
            return

        active_syl = approved_syllabuses[0]
        syllabus_id = int(active_syl["id"])

        weeks = list_syllabus_weeks_summary(
            conn,
            owner_id=owner_id,
            syllabus_id=syllabus_id,
            iana_timezone=str(user["iana_timezone"]),
        )
        if not weeks:
            st.info("No scheduled tasks yet in this syllabus.")
            return

        tab_assess, tab_badges, tab_cert = st.tabs(
            ["📝 Weekly Assessment", "🎖️ Weekly Badges", "🎓 Course Certificate"]
        )

        with tab_assess:
            week_labels = {
                f"Week {w['week_number']} ({w['completed_tasks']}/{w['total_tasks']} tasks • Due {w['deadline_local_dt'].strftime('%Y-%m-%d %H:%M %Z')})": w
                for w in weeks
            }
            chosen_lbl = st.selectbox(
                f"Select Week — {active_syl['title']}",
                options=list(week_labels.keys()),
                key="assess_week_select",
            )
            week_summary = week_labels[chosen_lbl]
            week_num = int(week_summary["week_number"])

            st.caption(
                f"Topics covered: {', '.join(week_summary['topic_titles'])} • "
                f"Deadline (respects schedule changes): **{week_summary['deadline_local_dt'].strftime('%Y-%m-%d %H:%M %Z')}** "
                f"(Submitting after deadline deducts {cfg.late_assessment_cost} credits once, minimum balance 0)"
            )

            assessment = week_summary["assessment"]
            if assessment is None:
                if st.button("Start Weekly Assessment", type="primary", key=f"start_assess_{week_num}"):
                    with st.spinner("PyMentor is preparing your weekly Python questions..."):
                        try:
                            create_or_load_weekly_assessment(
                                conn,
                                owner_id=owner_id,
                                syllabus_id=syllabus_id,
                                week_number=week_num,
                                topic_titles=week_summary["topic_titles"],
                                api_key=str(ctx["api_key"]),
                                model=str(ctx["model"]),
                            )
                            st.rerun()
                        except AssessmentValidationError as exc:
                            st.error(f"Generated assessment could not be validated: {exc}")
                        except ValueError as exc:
                            st.warning(str(exc))
                        except Exception as exc:
                            st.error(format_api_error(exc))
            else:
                import json

                questions = json.loads(assessment["questions_json"])
                st.subheader(assessment["title"])
                user_answers = _render_question_inputs(assessment, questions)

                submit_label = (
                    "Resubmit Assessment" if assessment["status"] == "submitted" else "Submit Assessment"
                )
                if st.button(submit_label, type="primary", key=f"submit_assess_{assessment['id']}"):
                    outcome = submit_weekly_assessment(
                        conn,
                        owner_id=owner_id,
                        assessment_id=int(assessment["id"]),
                        user_answers=user_answers,
                        iana_timezone=str(user["iana_timezone"]),
                    )
                    if outcome["is_late"] and outcome["late_credit_event"]:
                        ev = outcome["late_credit_event"]
                        if ev["applied"]:
                            st.warning(
                                f"Submitted after Week {week_num} deadline ({ev['delta']} credits). "
                                f"Current balance: {ev['balance']}."
                            )
                    st.session_state["assess_celebrate_msg"] = True
                    st.rerun()

                if assessment["status"] == "submitted":
                    st.markdown("---")
                    _render_results_and_revisions(
                        conn,
                        user=user,
                        syllabus_id=syllabus_id,
                        assessment_id=int(assessment["id"]),
                        week_summary=week_summary,
                    )

        with tab_badges:
            _render_weekly_badges_tab(
                conn,
                user=user,
                active_syl=active_syl,
                weeks=weeks,
            )

        with tab_cert:
            _render_course_certificate_tab(
                conn,
                user=user,
                active_syl=active_syl,
            )
    finally:
        conn.close()


if __name__ == "__main__":
    main()
