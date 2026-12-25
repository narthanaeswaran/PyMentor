"""Tests for Phase 4 Weekly Assessments, grading, revision suggestions, isolation, and UI flows."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from backend.models.connection import get_connection
from backend.models.migrations import init_db
from backend.models.queries import get_or_create_user
from backend.services.assessments import (
    AssessmentValidationError,
    approve_revision_tasks,
    build_revision_suggestions,
    get_assessment_results,
    parse_and_validate_assessment_json,
    save_validated_assessment,
    submit_weekly_assessment,
)
from backend.services.credits import get_credit_balance
from backend.services.syllabus import (
    approve_and_save_syllabus,
    build_default_task_schedule,
    create_manual_starter_draft,
)


def _sample_questions() -> list[dict]:
    return [
        {
            "type": "mcq",
            "topic_title": "Python Basics & Variables",
            "prompt": "What is the result of type(3 // 2)?",
            "options": ["int", "float", "str", "bool"],
            "correct_answer": "int",
            "explanation": "Floor division // of two ints returns an int.",
        },
        {
            "type": "predict_output",
            "topic_title": "Control Flow (if / loops)",
            "prompt": "What does this loop print?",
            "code_snippet": "total = 0\nfor i in range(3):\n    total += i\nprint(total)",
            "expected_output": "3",
            "explanation": "0 + 1 + 2 = 3.",
        },
        {
            "type": "debug",
            "topic_title": "Functions & Scope",
            "prompt": "Fix the script so it prints double the input integer.",
            "starter_code": "n = int(input())\nprint(n + 2)\n",
            "test_cases": [
                {"name": "Double 4", "stdin": "4\n", "expected_stdout": "8"},
            ],
            "explanation": "Multiply by 2 instead of adding 2.",
        },
        {
            "type": "coding",
            "topic_title": "Lists & Dictionaries",
            "prompt": "Read a line of text and print it in uppercase.",
            "starter_code": "# Read input and print uppercase\n",
            "test_cases": [
                {"name": "Upper hello", "stdin": "hello\n", "expected_stdout": "HELLO"},
            ],
            "explanation": "Use input().upper().",
        },
    ]


def test_invalid_assessment_json_rejected() -> None:
    with pytest.raises(AssessmentValidationError):
        parse_and_validate_assessment_json("{not valid json", week_number=1)

    with pytest.raises(AssessmentValidationError):
        parse_and_validate_assessment_json(
            json.dumps({"title": "Bad", "questions": [{"type": "mcq", "prompt": "Q", "options": ["A", "B"], "correct_answer": "C"}]}),
            week_number=1,
        )

    with pytest.raises(AssessmentValidationError):
        parse_and_validate_assessment_json(
            json.dumps({"title": "Bad Type", "questions": [{"type": "essay", "prompt": "Write"}]}),
            week_number=1,
        )


def test_mixed_assessment_grading_and_explicit_revision_tasks(tmp_path: Path) -> None:
    db_file = tmp_path / "assess_grade.db"
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        user = get_or_create_user(conn, username="learner1", display_name="Alex", iana_timezone="UTC")
        draft = create_manual_starter_draft(
            goal="Learn Python",
            skill_level="Beginner",
            hours_per_week=6.0,
        )
        future_start = datetime(2027, 6, 1, tzinfo=timezone.utc).date()
        schedule = build_default_task_schedule(draft, start_date=future_start)
        syl_id = approve_and_save_syllabus(
            conn,
            owner_id=int(user["id"]),
            draft=draft,
            scheduled_tasks=schedule,
            iana_timezone="UTC",
        )
        assess = save_validated_assessment(
            conn,
            owner_id=int(user["id"]),
            syllabus_id=syl_id,
            week_number=1,
            title="Week 1 Assessment",
            questions=_sample_questions(),
        )

        # Answer 2 correctly (MCQ + predict_output), 2 incorrectly (debug + coding)
        result = submit_weekly_assessment(
            conn,
            owner_id=int(user["id"]),
            assessment_id=int(assess["id"]),
            user_answers=[
                "int",
                "3",
                "n = int(input())\nprint(n + 2)\n",  # wrong (debug)
                "print('wrong')\n",  # wrong (coding)
            ],
            iana_timezone="UTC",
            submitted_at_utc=datetime(2027, 5, 20, tzinfo=timezone.utc),
        )
        assert result["score_percent"] == 50.0
        assert result["correct_count"] == 2
        assert result["total_questions"] == 4
        assert result["is_late"] is False
        assert len(result["weak_topics"]) == 2

        suggestions = build_revision_suggestions(
            conn,
            owner_id=int(user["id"]),
            syllabus_id=syl_id,
            weak_topics=result["weak_topics"],
        )
        assert len(suggestions) == 2

        # Tasks count before approval must remain 4 (no unapproved schedule changes)
        before_count = conn.execute(
            "SELECT COUNT(*) AS cnt FROM tasks WHERE owner_id = ?",
            (int(user["id"]),),
        ).fetchone()["cnt"]
        assert before_count == 4

        created = approve_revision_tasks(
            conn,
            owner_id=int(user["id"]),
            syllabus_id=syl_id,
            approved_items=suggestions,
            due_date=datetime(2027, 6, 10, tzinfo=timezone.utc).date(),
            iana_timezone="UTC",
        )
        assert len(created) == 2
        after_rows = conn.execute(
            "SELECT source FROM tasks WHERE owner_id = ? AND source = 'revision'",
            (int(user["id"]),),
        ).fetchall()
        assert len(after_rows) == 2
    finally:
        conn.close()


def test_assessment_user_isolation(tmp_path: Path) -> None:
    db_file = tmp_path / "assess_iso.db"
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        alice = get_or_create_user(conn, username="alice", iana_timezone="UTC")
        bob = get_or_create_user(conn, username="bob", iana_timezone="UTC")
        draft = create_manual_starter_draft(goal="Python", skill_level="Beginner", hours_per_week=5.0)
        start = datetime(2027, 1, 1, tzinfo=timezone.utc).date()
        syl_a = approve_and_save_syllabus(
            conn,
            owner_id=int(alice["id"]),
            draft=draft,
            scheduled_tasks=build_default_task_schedule(draft, start_date=start),
            iana_timezone="UTC",
        )
        assess_a = save_validated_assessment(
            conn,
            owner_id=int(alice["id"]),
            syllabus_id=syl_a,
            week_number=1,
            title="Alice Week 1",
            questions=_sample_questions()[:2],
        )
        assert get_assessment_results(conn, owner_id=int(bob["id"]), assessment_id=int(assess_a["id"])) is None
        with pytest.raises(ValueError):
            submit_weekly_assessment(
                conn,
                owner_id=int(bob["id"]),
                assessment_id=int(assess_a["id"]),
                user_answers=["int", "3"],
                iana_timezone="UTC",
            )
    finally:
        conn.close()


def test_ui_assessment_and_workspace_credits_e2e(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "assess_e2e.db"
    monkeypatch.setenv("PYMENTOR_DB_PATH", str(db_file))
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        user = get_or_create_user(conn, username="learner1", display_name="Maya", iana_timezone="UTC")
        draft = create_manual_starter_draft(goal="Learn Python", skill_level="Beginner", hours_per_week=6.0)
        start = datetime(2027, 8, 1, tzinfo=timezone.utc).date()
        syl_id = approve_and_save_syllabus(
            conn,
            owner_id=int(user["id"]),
            draft=draft,
            scheduled_tasks=build_default_task_schedule(draft, start_date=start),
            iana_timezone="UTC",
        )
        assess = save_validated_assessment(
            conn,
            owner_id=int(user["id"]),
            syllabus_id=syl_id,
            week_number=1,
            title="Week 1 Mastery Check",
            questions=_sample_questions(),
        )
        aid = int(assess["id"])
    finally:
        conn.close()

    root = Path(__file__).resolve().parent.parent
    with (
        patch("frontend.components.session.list_available_models", return_value=["gemini-3.5-flash-lite"]),
        patch("backend.services.feedback.get_code_feedback", return_value="Solution: `print('hi')`"),
    ):
        # 1. Start at Dashboard, navigate to Coding Workspace, click Show Solution twice on same code
        at = AppTest.from_file(root / "frontend" / "app.py", default_timeout=15).run()
        assert not at.exception, at.exception

        at.switch_page("pages/4_Coding_Workspace.py").run()
        assert not at.exception, at.exception

        sol_btns = [b for b in at.button if b.key and b.key.startswith("btn_sol_")]
        assert sol_btns
        sol_btns[0].click().run()
        assert not at.exception, at.exception

        conn_mid = get_connection(db_file)
        try:
            assert get_credit_balance(conn_mid, learner_id=int(user["id"])) == 25
        finally:
            conn_mid.close()

        # Click Show Solution a second time without changing code -> MUST NOT re-deduct
        sol_btns_again = [b for b in at.button if b.key and b.key.startswith("btn_sol_")]
        sol_btns_again[0].click().run()
        assert not at.exception, at.exception

        conn_mid2 = get_connection(db_file)
        try:
            assert get_credit_balance(conn_mid2, learner_id=int(user["id"])) == 25
        finally:
            conn_mid2.close()

        # 2. Switch to Weekly Assessment page, answer all 4 questions cleanly, and submit
        at.switch_page("pages/5_Weekly_Assessment.py").run()
        assert not at.exception, at.exception

        # Fill answers (radio idx 0 = MCQ, text_input idx 1 = predict_output, text_area debug + coding)
        at.radio(key=f"assess_{aid}_q_0").set_value("int")
        at.text_input(key=f"assess_{aid}_q_1").set_value("3")
        at.text_area(key=f"assess_{aid}_q_2").set_value("n = int(input())\nprint(n * 2)\n")
        at.text_area(key=f"assess_{aid}_q_3").set_value("print(input().upper())\n")

        submit_btn = [b for b in at.button if b.key == f"submit_assess_{aid}"][0]
        submit_btn.click().run()
        assert not at.exception, at.exception

        # 3. Verify persistence in DB + Dashboard rendering after reload
        conn_after = get_connection(db_file)
        try:
            saved = get_assessment_results(conn_after, owner_id=int(user["id"]), assessment_id=aid)
            assert saved is not None
            assert saved["status"] == "submitted"
            assert saved["score_percent"] == 100.0
        finally:
            conn_after.close()

        at_reload = AppTest.from_file(root / "frontend" / "app.py", default_timeout=15).run()
        assert not at_reload.exception, at_reload.exception
        all_markdown = "\n".join(m.value for m in at_reload.markdown)
        assert "100%" in all_markdown
        assert "Cheerful Credits" in all_markdown
