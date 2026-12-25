"""Tests for the revised Cheerful Credits rules, milestone badges, advice, and weekly certificates."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from backend.models.connection import get_connection
from backend.models.migrations import init_db
from backend.models.queries import get_or_create_user
from backend.services.assessments import save_validated_assessment, submit_weekly_assessment
from backend.services.credits import (
    CreditConfig,
    award_for_unique_idea,
    deduct_for_show_solution,
    get_credit_balance,
    get_supportive_advice,
    list_credit_history,
    list_milestone_badges,
    list_weekly_certificates,
    sync_weekly_certificates_for_syllabus,
)
from backend.services.feedback import evaluate_unique_idea
from backend.services.runner import ExecutionResult
from backend.services.syllabus import (
    approve_and_save_syllabus,
    build_default_task_schedule,
    create_manual_starter_draft,
)
from backend.services.tasks import reschedule_task, set_task_status


def _seed_learner_and_syllabus(db_file: Path, *, username: str = "learner1") -> tuple[dict, int, list[dict]]:
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        user = get_or_create_user(conn, username=username, display_name="Maya", iana_timezone="UTC")
        draft = create_manual_starter_draft(
            goal="Master Python fundamentals",
            skill_level="Beginner",
            hours_per_week=6.0,
        )
        start_date = datetime(2026, 12, 1, tzinfo=timezone.utc).date()
        schedule = build_default_task_schedule(draft, start_date=start_date)
        syl_id = approve_and_save_syllabus(
            conn,
            owner_id=int(user["id"]),
            draft=draft,
            scheduled_tasks=schedule,
            iana_timezone="UTC",
        )
        tasks = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM tasks WHERE owner_id = ? AND syllabus_id = ? ORDER BY due_at_utc ASC",
                (int(user["id"]), syl_id),
            ).fetchall()
        ]
        return user, syl_id, tasks
    finally:
        conn.close()


def test_starting_credits_granted_once_and_zero_floor(tmp_path: Path) -> None:
    db_file = tmp_path / "credits_start.db"
    user, _, tasks = _seed_learner_and_syllabus(db_file)
    topic_id = int(tasks[0]["topic_id"])

    conn = get_connection(db_file)
    try:
        assert get_credit_balance(conn, learner_id=int(user["id"])) == 30
        # Calling repeatedly must not grant another +30
        assert get_credit_balance(conn, learner_id=int(user["id"])) == 30
        history = list_credit_history(conn, learner_id=int(user["id"]))
        assert sum(1 for h in history if h["event_type"] == "starting_grant") == 1

        # Drain down through distinct attempts: 7 attempts * 5 = 35 requested, clamped cleanly at 0
        for idx in range(7):
            res = deduct_for_show_solution(
                conn,
                learner_id=int(user["id"]),
                topic_id=topic_id,
                topic_title="Variables",
                code=f"x = {idx}\nprint(x)\n",
            )
            assert res["applied"] is True
            assert res["balance"] >= 0

        assert get_credit_balance(conn, learner_id=int(user["id"])) == 0
    finally:
        conn.close()


def test_show_solution_deducts_once_per_distinct_attempt(tmp_path: Path) -> None:
    db_file = tmp_path / "credits_sol.db"
    user, _, tasks = _seed_learner_and_syllabus(db_file)
    topic_id = int(tasks[0]["topic_id"])

    conn = get_connection(db_file)
    try:
        first = deduct_for_show_solution(
            conn,
            learner_id=int(user["id"]),
            topic_id=topic_id,
            topic_title="Variables",
            code="x = 1\nprint(x)\n",
        )
        assert first["applied"] is True
        assert first["delta"] == -5
        assert first["balance"] == 25

        # Same attempt (even with trailing whitespace differences) -> no second deduction
        repeat = deduct_for_show_solution(
            conn,
            learner_id=int(user["id"]),
            topic_id=topic_id,
            topic_title="Variables",
            code="x = 1\nprint(x)   ",
        )
        assert repeat["applied"] is False
        assert repeat["delta"] == 0
        assert repeat["balance"] == 25

        # New attempt with changed code -> deducts once for the new attempt
        second = deduct_for_show_solution(
            conn,
            learner_id=int(user["id"]),
            topic_id=topic_id,
            topic_title="Variables",
            code="x = 2\nprint(x * 3)\n",
        )
        assert second["applied"] is True
        assert second["delta"] == -5
        assert second["balance"] == 20
    finally:
        conn.close()


def test_unique_idea_uncertainty_and_deduplication_and_milestone_retention(tmp_path: Path) -> None:
    db_file = tmp_path / "credits_milestone.db"
    user, _, tasks = _seed_learner_and_syllabus(db_file)
    topic_id = int(tasks[0]["topic_id"])

    # Uncertainty check: failing execution or low confidence never auto-awards
    failed_exec = ExecutionResult(stdout="", stderr="SyntaxError", exit_code=1, duration_ms=5, timed_out=False)
    assert (
        evaluate_unique_idea(
            api_key="dummy",
            model="gemini-3.5-flash-lite",
            topic_title="Lists",
            starter_code="print(1)",
            code="print(",
            result=failed_exec,
        )
        is None
    )

    ok_exec = ExecutionResult(stdout="5", stderr="", exit_code=0, duration_ms=5, timed_out=False)
    with patch("backend.services.feedback._generate_with_fallback",
        return_value='{"is_unique": true, "confidence": "low", "idea_key": "gen", "reason": "Uncertain"}',
    ):
        assert (
            evaluate_unique_idea(
                api_key="dummy",
                model="gemini-3.5-flash-lite",
                topic_title="Lists",
                starter_code="# starter",
                code="print(sum(x for x in range(3)))",
                result=ok_exec,
            )
            is None
        )

    with patch("backend.services.feedback._generate_with_fallback",
        return_value='{"is_unique": true, "confidence": "high", "idea_key": "walrus_zip", "reason": "Used zip with walrus filtering"}',
    ):
        verified = evaluate_unique_idea(
            api_key="dummy",
            model="gemini-3.5-flash-lite",
            topic_title="Lists",
            starter_code="# starter",
            code="print([y for x in [1, 2, 3] if (y := x * 2) > 2])",
            result=ok_exec,
        )
        assert verified == {
            "idea_key": "walrus_zip",
            "reason": "Used zip with walrus filtering",
        }

    conn = get_connection(db_file)
    try:
        # 30 -> 35 (first unique idea) -> 35 again on duplicate -> 40 (second unique idea => milestone badge)
        r1 = award_for_unique_idea(
            conn,
            learner_id=int(user["id"]),
            topic_id=topic_id,
            topic_title="Lists",
            idea_key="walrus_zip",
            reason="Used zip with walrus filtering",
        )
        assert r1["balance"] == 35
        assert r1["milestone_awarded"] is False

        dup = award_for_unique_idea(
            conn,
            learner_id=int(user["id"]),
            topic_id=topic_id,
            topic_title="Lists",
            idea_key="walrus_zip",
            reason="Used zip with walrus filtering",
        )
        assert dup["applied"] is False
        assert dup["balance"] == 35

        r2 = award_for_unique_idea(
            conn,
            learner_id=int(user["id"]),
            topic_id=topic_id,
            topic_title="Lists",
            idea_key="generator_pipeline",
            reason="Built a generator pipeline",
        )
        assert r2["balance"] == 40
        assert r2["milestone_awarded"] is True

        badges = list_milestone_badges(conn, learner_id=int(user["id"]))
        assert len(badges) == 1

        # Deduct below 40 -> badge MUST still remain
        d1 = deduct_for_show_solution(
            conn,
            learner_id=int(user["id"]),
            topic_id=topic_id,
            topic_title="Lists",
            code="a = 1",
        )
        d2 = deduct_for_show_solution(
            conn,
            learner_id=int(user["id"]),
            topic_id=topic_id,
            topic_title="Lists",
            code="a = 2",
        )
        d3 = deduct_for_show_solution(
            conn,
            learner_id=int(user["id"]),
            topic_id=topic_id,
            topic_title="Lists",
            code="a = 3",
        )
        assert d3["balance"] == 25
        assert len(list_milestone_badges(conn, learner_id=int(user["id"]))) == 1

        # Balance < 30 triggers supportive, specific advice mentioning solution usage / topics
        advice = get_supportive_advice(conn, learner_id=int(user["id"]))
        assert advice
        assert any("Python Variables" in tip for tip in advice)
        assert all("shame" not in tip.lower() and "penalty" not in tip.lower() for tip in advice)
    finally:
        conn.close()


def test_late_assessment_deduction_respects_reschedule_and_no_duplicates(tmp_path: Path) -> None:
    db_file = tmp_path / "credits_late.db"
    user, syl_id, tasks = _seed_learner_and_syllabus(db_file)
    topic_id = int(tasks[0]["topic_id"])

    conn = get_connection(db_file)
    try:
        # Week 1 tasks start 2026-12-01..04. Save simple 1-question assessment for Week 1.
        assess = save_validated_assessment(
            conn,
            owner_id=int(user["id"]),
            syllabus_id=syl_id,
            week_number=1,
            title="Week 1 Check",
            questions=[
                {
                    "type": "mcq",
                    "topic_title": "Variables & Types",
                    "prompt": "Which creates a list?",
                    "options": ["[]", "{}", "()", "<>"],
                    "correct_answer": "[]",
                    "explanation": "Square brackets create a list.",
                }
            ],
        )

        # Reschedule the latest task in Week 1 from 2026-12-04 to 2026-12-07 -> submission on 2026-12-05 is ON TIME
        reschedule_task(
            conn,
            owner_id=int(user["id"]),
            task_id=int(tasks[-1]["id"]),
            new_local_date=datetime(2026, 12, 7, tzinfo=timezone.utc).date(),
            iana_timezone="UTC",
            study_hour=23,
        )
        res_on_time = submit_weekly_assessment(
            conn,
            owner_id=int(user["id"]),
            assessment_id=int(assess["id"]),
            user_answers=["[]"],
            iana_timezone="UTC",
            submitted_at_utc=datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc),
        )
        assert res_on_time["is_late"] is False
        assert get_credit_balance(conn, learner_id=int(user["id"])) == 30

        # Submit after the rescheduled deadline -> deducts 5 once
        res_late = submit_weekly_assessment(
            conn,
            owner_id=int(user["id"]),
            assessment_id=int(assess["id"]),
            user_answers=["[]"],
            iana_timezone="UTC",
            submitted_at_utc=datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc),
        )
        assert res_late["is_late"] is True
        assert res_late["late_credit_event"]["delta"] == -5
        assert get_credit_balance(conn, learner_id=int(user["id"])) == 25

        # Resubmit late again -> MUST NOT double deduct
        res_late_again = submit_weekly_assessment(
            conn,
            owner_id=int(user["id"]),
            assessment_id=int(assess["id"]),
            user_answers=["[]"],
            iana_timezone="UTC",
            submitted_at_utc=datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc),
        )
        assert res_late_again["late_credit_event"]["applied"] is False
        assert get_credit_balance(conn, learner_id=int(user["id"])) == 25
    finally:
        conn.close()


def test_weekly_certificate_issued_even_at_zero_credits_and_no_duplicates(tmp_path: Path) -> None:
    db_file = tmp_path / "credits_certs.db"
    user, syl_id, tasks = _seed_learner_and_syllabus(db_file)

    conn = get_connection(db_file)
    try:
        # Drain learner to 0 credits first to verify NO minimum credit balance is required
        cfg = CreditConfig(starting_credits=0)
        for i in range(6):
            deduct_for_show_solution(
                conn,
                learner_id=int(user["id"]),
                topic_id=int(tasks[0]["topic_id"]),
                topic_title="Vars",
                code=f"v = {i}",
            )
        assert get_credit_balance(conn, learner_id=int(user["id"]), config=cfg) == 0

        # Complete all but one task -> no certificate yet
        for t in tasks[:-1]:
            set_task_status(conn, owner_id=int(user["id"]), task_id=int(t["id"]), status="completed")
        assert sync_weekly_certificates_for_syllabus(
            conn,
            learner_id=int(user["id"]),
            syllabus_id=syl_id,
            iana_timezone="UTC",
        ) == []

        # Complete final required task (skipped counts as non-blocking too) -> certificate awarded once
        set_task_status(conn, owner_id=int(user["id"]), task_id=int(tasks[-1]["id"]), status="completed")
        issued = sync_weekly_certificates_for_syllabus(
            conn,
            learner_id=int(user["id"]),
            syllabus_id=syl_id,
            iana_timezone="UTC",
        )
        assert len(issued) == 1
        assert issued[0]["week_number"] == 1

        # Reopen task and complete again / re-sync -> NO duplicate certificate
        set_task_status(conn, owner_id=int(user["id"]), task_id=int(tasks[-1]["id"]), status="pending")
        set_task_status(conn, owner_id=int(user["id"]), task_id=int(tasks[-1]["id"]), status="completed")
        assert sync_weekly_certificates_for_syllabus(
            conn,
            learner_id=int(user["id"]),
            syllabus_id=syl_id,
            iana_timezone="UTC",
        ) == []
        certs = list_weekly_certificates(conn, learner_id=int(user["id"]))
        assert len(certs) == 1
    finally:
        conn.close()
