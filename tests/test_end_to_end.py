"""End-to-end acceptance tests spanning PyMentor Phases 1 through 5 + two-user isolation."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from backend.models.connection import get_connection
from backend.models.migrations import init_db
from backend.models.queries import get_or_create_user
from backend.configuration.grounding import GroundedResource
from backend.services.assessments import (
    approve_revision_tasks,
    build_revision_suggestions,
    save_validated_assessment,
    submit_weekly_assessment,
)
from backend.services.credentials import (
    export_course_certificate_pdf,
    export_weekly_badge_pdf,
    generate_course_certificate,
    generate_weekly_badge,
)
from backend.services.credits import (
    award_for_unique_idea,
    deduct_for_show_solution,
    get_credit_balance,
)
from backend.services.dashboard import build_dashboard_summary
from backend.services.feedback import evaluate_unique_idea
from backend.services.groups import (
    create_study_group,
    get_group_details_for_member,
    join_study_group_by_code,
    share_study_note_to_group,
)
from backend.services.interviews import start_interview_session, submit_interview_answer
from backend.services.pdf_export import export_latest_approved_syllabus_pdf
from backend.services.reminders import (
    dismiss_in_app_reminder,
    get_due_in_app_reminders,
    sync_reminders_for_user,
)
from backend.services.resources import generate_source_linked_note
from backend.services.runner import run_python_code
from backend.services.syllabus import (
    SyllabusValidationError,
    approve_and_save_syllabus,
    create_manual_starter_draft,
    parse_and_validate_syllabus_json,
)
from backend.services.tasks import list_tasks_by_bucket, reschedule_task
from backend.services.workspace import complete_workspace_task


def test_full_learner_journey_phases_1_to_5_and_isolation(tmp_path: Path) -> None:
    db_file = tmp_path / "e2e_all_phases.db"
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        # Fresh learner + second isolated learner
        alice = get_or_create_user(conn, username="alice", display_name="Alice Rao", iana_timezone="Asia/Kolkata")
        bob = get_or_create_user(conn, username="bob", display_name="Bob Nair", iana_timezone="UTC")
        alice_id = int(alice["id"])
        bob_id = int(bob["id"])

        # Phase 1: Malformed AI syllabus fails safely without saving; valid starter draft approves with start date 35 days ago
        with pytest.raises(SyllabusValidationError):
            parse_and_validate_syllabus_json("not json at all", hours_per_week=6.0)

        draft = create_manual_starter_draft(goal="Master Python & interviews", skill_level="Beginner", hours_per_week=6.0)
        start_d = datetime.now(timezone.utc).date() - timedelta(days=35)
        scheduled = [
            {"topic_index": 0, "title": draft.topics[0].tasks[0], "due_date": start_d},
            {"topic_index": 0, "title": draft.topics[0].tasks[1], "due_date": start_d + timedelta(days=1)},
            {"topic_index": 1, "title": draft.topics[1].tasks[0], "due_date": start_d + timedelta(days=7)},
            {"topic_index": 1, "title": draft.topics[1].tasks[1], "due_date": start_d + timedelta(days=8)},
        ]
        syl_id = approve_and_save_syllabus(
            conn,
            owner_id=alice_id,
            draft=draft,
            scheduled_tasks=scheduled,
            iana_timezone="Asia/Kolkata",
        )

        # Phase 2B: Ink-friendly A4 portrait syllabus PDF exports cleanly
        syl_pdf, _ = export_latest_approved_syllabus_pdf(conn, owner_id=alice_id, iana_timezone="Asia/Kolkata")
        assert syl_pdf.startswith(b"%PDF")

        # Phase 2: Tasks appear as overdue; rescheduling Week 1 Task 0 moves it to Today and syncs reminders cleanly
        buckets = list_tasks_by_bucket(conn, owner_id=alice_id, iana_timezone="Asia/Kolkata")
        assert len(buckets["overdue"]) == 4
        today_local = datetime.now(timezone.utc).date()
        t0_id = int(buckets["overdue"][0]["id"])
        t0_topic_id = int(buckets["overdue"][0]["topic_id"])
        reschedule_task(conn, owner_id=alice_id, task_id=t0_id, new_local_date=today_local, iana_timezone="Asia/Kolkata")
        sync_reminders_for_user(conn, owner_id=alice_id)
        due_rems = get_due_in_app_reminders(conn, owner_id=alice_id)
        if due_rems:
            dismiss_in_app_reminder(conn, owner_id=alice_id, reminder_id=int(due_rems[0]["id"]))

        # Phase 3 + Phase 4 Credits: Run code locally, use Show Solution once (-5 cr), verify unique idea (+5 cr), complete all tasks
        res_ok = run_python_code('nums = [10, 20]\nprint("Sum:", sum(nums))\n')
        assert res_ok.exit_code == 0 and "Sum: 30" in res_ok.stdout

        assert get_credit_balance(conn, learner_id=alice_id) == 30
        deduct_for_show_solution(conn, learner_id=alice_id, topic_id=t0_topic_id, topic_title="Basics", code="print(1)")
        deduct_for_show_solution(conn, learner_id=alice_id, topic_id=t0_topic_id, topic_title="Basics", code="print(1)")
        assert get_credit_balance(conn, learner_id=alice_id) == 25

        with patch("backend.services.feedback._generate_with_fallback",
            return_value='{"is_unique": true, "confidence": "high", "idea_key": "sum_gen", "reason": "Generator sum"}',
        ):
            unique = evaluate_unique_idea(
                api_key="dummy",
                model="gemini-3.5-flash-lite",
                topic_title="Basics",
                starter_code="# starter",
                code='print(sum(int(x) for x in ["10", "20"]))',
                result=res_ok,
            )
        assert unique is not None
        award_for_unique_idea(
            conn,
            learner_id=alice_id,
            topic_id=t0_topic_id,
            topic_title="Basics",
            idea_key=unique["idea_key"],
            reason=unique["reason"],
        )
        assert get_credit_balance(conn, learner_id=alice_id) == 30

        # Complete all 4 tasks via workspace
        all_task_rows = conn.execute(
            "SELECT id, topic_id FROM tasks WHERE owner_id = ? AND syllabus_id = ?",
            (alice_id, syl_id),
        ).fetchall()
        for row in all_task_rows:
            outcome = complete_workspace_task(
                conn,
                owner_id=alice_id,
                topic_id=int(row["topic_id"]),
                task_id=int(row["id"]),
                code='print("Sum: 60")',
                stdin_text="",
                result=res_ok,
                passed=True,
                iana_timezone="Asia/Kolkata",
            )
        assert outcome["newly_awarded_badge"] is True

        # Phase 4 Weekly Assessment -> submit (1 wrong -> 50%), approve revision task -> total tasks become 5
        assess = save_validated_assessment(
            conn,
            owner_id=alice_id,
            syllabus_id=syl_id,
            week_number=1,
            title="Week 1 Check",
            questions=[
                {
                    "type": "mcq",
                    "topic_title": draft.topics[0].title,
                    "prompt": "Immutable sequence?",
                    "options": ["list", "tuple"],
                    "correct_answer": "tuple",
                    "explanation": "Tuples are immutable.",
                },
                {
                    "type": "predict_output",
                    "topic_title": draft.topics[0].title,
                    "prompt": "Output?",
                    "code_snippet": "print(2 + 2)",
                    "expected_output": "4",
                    "explanation": "4",
                },
            ],
        )
        sub_res = submit_weekly_assessment(
            conn,
            owner_id=alice_id,
            assessment_id=int(assess["id"]),
            user_answers=["list", "4"],
            iana_timezone="Asia/Kolkata",
            submitted_at_utc=datetime.now(timezone.utc) - timedelta(days=40),
        )
        assert sub_res["score_percent"] == 50.0
        revs = build_revision_suggestions(conn, owner_id=alice_id, syllabus_id=syl_id, weak_topics=sub_res["weak_topics"])
        approve_revision_tasks(
            conn,
            owner_id=alice_id,
            syllabus_id=syl_id,
            approved_items=revs,
            due_date=today_local + timedelta(days=1),
            iana_timezone="Asia/Kolkata",
        )
        # Complete revision task too so course has 100% completion (5/5)
        rev_row = conn.execute(
            "SELECT id, topic_id FROM tasks WHERE owner_id = ? AND source = 'revision'",
            (alice_id,),
        ).fetchone()
        complete_workspace_task(
            conn,
            owner_id=alice_id,
            topic_id=int(rev_row["topic_id"]),
            task_id=int(rev_row["id"]),
            code="print('rev done')",
            stdin_text="",
            result=res_ok,
            passed=True,
            iana_timezone="Asia/Kolkata",
        )

        # Phase 4 Badge (30 cr -> steady_progress) + 1-month Course Certificate + PDFs
        wb = generate_weekly_badge(
            conn,
            owner_id=alice_id,
            syllabus_id=syl_id,
            week_number=1,
            learner_full_name="Alice Rao",
            course_name=draft.title,
            iana_timezone="Asia/Kolkata",
        )
        assert wb["tier_code"] == "steady_progress"
        assert export_weekly_badge_pdf(wb).startswith(b"%PDF")

        cc = generate_course_certificate(
            conn,
            owner_id=alice_id,
            syllabus_id=syl_id,
            learner_full_name="Alice Rao",
            course_name=draft.title,
            iana_timezone="Asia/Kolkata",
        )
        assert export_course_certificate_pdf(cc).startswith(b"%PDF")

        # Phase 5: Source-linked note -> private group opt-in share -> single-question interview
        with patch("backend.services.resources._generate_with_fallback",
            return_value=json.dumps(
                {
                    "title": "Decorators Revision",
                    "notes_markdown": "Use `@functools.wraps`.",
                    "cited_urls": ["https://docs.python.org/3/library/functools.html"],
                    "exam_questions": [],
                }
            ),
        ):
            note = generate_source_linked_note(
                conn,
                owner_id=alice_id,
                topic_query="decorators",
                skill_level="Beginner",
                api_key="dummy",
                model="gemini-3.5-flash-lite",
                retrieved_override=[
                    GroundedResource(
                        title="functools",
                        url="https://docs.python.org/3/library/functools.html",
                        summary="Higher-order functions.",
                        source_type="stdlib",
                    )
                ],
            )

        grp = create_study_group(conn, owner_id=alice_id, name="Cohort A")
        join_study_group_by_code(conn, member_id=bob_id, invite_code=grp["invite_code"])
        share_study_note_to_group(conn, sharer_id=alice_id, group_id=int(grp["id"]), note_id=int(note["id"]), opt_in_confirmed=True)
        assert len(get_group_details_for_member(conn, member_id=bob_id, group_id=int(grp["id"]))["shared_items"]) == 1

        with patch("backend.services.interviews._generate_with_fallback", return_value='{"question": "Explain PEP 8.", "rubric": "Style"}'):
            iv = start_interview_session(conn, owner_id=alice_id, track="core_python", difficulty="beginner", max_questions=1, api_key="dummy", model="gemini-3.5-flash-lite")
        with patch("backend.services.interviews._generate_with_fallback", return_value='{"score": 9, "evaluation": "Clear", "strengths": ["Accurate"], "gaps": [], "next_question": "", "next_rubric": ""}'):
            iv_done = submit_interview_answer(conn, owner_id=alice_id, session_id=int(iv["id"]), user_answer="PEP 8 is Python style guide.", api_key="dummy", model="gemini-3.5-flash-lite")
        assert iv_done["status"] == "completed"

        # Dashboard summary for Alice vs Bob verifies isolation
        alice_summary = build_dashboard_summary(conn, user=alice)
        bob_summary = build_dashboard_summary(conn, user=bob)
        assert alice_summary["active_syllabus"] is not None
        assert len(alice_summary["weekly_badges"]) == 1
        assert len(alice_summary["course_certificates"]) == 1
        assert bob_summary["active_syllabus"] is None
        assert bob_summary["weekly_badges"] == []
    finally:
        conn.close()
