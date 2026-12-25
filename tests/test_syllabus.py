"""Unit and integration tests for Phase 1 mentor and syllabus approval flow."""

from __future__ import annotations

from datetime import date
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

from google.genai import errors as genai_errors
import pytest
from streamlit.testing.v1 import AppTest

from backend.models.connection import get_connection
from backend.models.migrations import init_db
from backend.models.queries import get_or_create_user, list_user_syllabuses
from backend.services.mentor import generate_syllabus_draft
from backend.services.syllabus import (
    SyllabusValidationError,
    approve_and_save_syllabus,
    build_default_task_schedule,
    create_manual_starter_draft,
    parse_and_validate_syllabus_json,
)


def _sample_valid_json() -> str:
    return json.dumps(
        {
            "title": "Python Foundations",
            "goal_summary": "Build solid Python fundamentals for backend development.",
            "topics": [
                {
                    "title": "Data Types & Loops",
                    "lesson_markdown": "Master lists, dicts, sets, and loops in Python.",
                    "exercise_prompt": "Filter even numbers from a list.",
                    "starter_code": "nums = [1, 2, 3, 4]\n",
                    "estimated_minutes": 45,
                    "tasks": ["Study loops lesson", "Complete even-number filter"],
                    "public_tests": [
                        {"name": "Even filter", "stdin": "1 2 3 4\n", "expected_stdout": "2 4"}
                    ],
                    "hidden_tests": [
                        {"name": "Empty evens", "stdin": "1 3 5\n", "expected_stdout": ""}
                    ],
                }
            ],
        }
    )


def test_parse_fenced_valid_syllabus_json(tmp_path: Path) -> None:
    fenced = f"```json\n{_sample_valid_json()}\n```"
    draft = parse_and_validate_syllabus_json(fenced, hours_per_week=6.0)
    assert draft.title == "Python Foundations"
    assert len(draft.topics) == 1
    assert len(draft.topics[0].public_tests) == 1
    assert len(draft.topics[0].hidden_tests) == 1

    db_file = tmp_path / "tests_saved.db"
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        u = get_or_create_user(conn, username="alice", iana_timezone="UTC")
        sched = build_default_task_schedule(draft, start_date=date(2026, 12, 25))
        syl_id = approve_and_save_syllabus(conn, owner_id=u["id"], draft=draft, scheduled_tasks=sched, iana_timezone="UTC")
        row = conn.execute("SELECT public_tests_json, hidden_tests_json FROM topics WHERE syllabus_id = ?", (syl_id,)).fetchone()
        assert json.loads(row["public_tests_json"])[0]["name"] == "Even filter"
        assert json.loads(row["hidden_tests_json"])[0]["name"] == "Empty evens"
    finally:
        conn.close()
    assert draft.topics[0].tasks == ["Study loops lesson", "Complete even-number filter"]


@pytest.mark.parametrize(
    "bad_payload",
    [
        "not json at all",
        "{}",
        json.dumps({"title": "X", "goal_summary": "Y", "topics": []}),
        json.dumps(
            {
                "title": "X",
                "goal_summary": "Y",
                "topics": [
                    {
                        "title": "T1",
                        "lesson_markdown": "L",
                        "estimated_minutes": -10,
                        "tasks": ["Do thing"],
                    }
                ],
            }
        ),
        json.dumps(
            {
                "title": "X",
                "goal_summary": "Y",
                "topics": [
                    {
                        "title": "T1",
                        "lesson_markdown": "L",
                        "estimated_minutes": 30,
                        "tasks": [],
                    }
                ],
            }
        ),
    ],
)
def test_invalid_ai_output_rejected_without_creating_tasks(
    bad_payload: str,
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "invalid.db"
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        user = get_or_create_user(conn, username="beginner1")
        with pytest.raises(SyllabusValidationError):
            parse_and_validate_syllabus_json(bad_payload, hours_per_week=5.0)

        assert list_user_syllabuses(conn, owner_id=user["id"]) == []
        task_count = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        assert task_count == 0
    finally:
        conn.close()


def test_approve_and_save_rolls_back_on_invalid_task_date(tmp_path: Path) -> None:
    db_file = tmp_path / "rollback.db"
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        user = get_or_create_user(conn, username="beginner2")
        draft = create_manual_starter_draft(
            goal="Learn Python",
            skill_level="Beginner",
            hours_per_week=5.0,
        )
        bad_schedule = [{"topic_index": 0, "title": "Task 1", "due_date": "not-a-date"}]
        with pytest.raises(SyllabusValidationError):
            approve_and_save_syllabus(
                conn,
                owner_id=user["id"],
                draft=draft,
                scheduled_tasks=bad_schedule,
                iana_timezone="Asia/Kolkata",
            )
        assert list_user_syllabuses(conn, owner_id=user["id"]) == []
    finally:
        conn.close()


@patch("backend.services.mentor.time.sleep")
@patch("backend.services.mentor._create_client")
def test_generate_syllabus_draft_falls_back_on_503(
    mock_create_client: MagicMock,
    mock_sleep: MagicMock,
) -> None:
    err_503 = genai_errors.ServerError(503, {"error": {"message": "busy"}}, None)
    mock_models = mock_create_client.return_value.models
    mock_models.generate_content.side_effect = [
        err_503,
        MagicMock(text=_sample_valid_json()),
    ]

    draft = generate_syllabus_draft(
        api_key="fake-key",
        model="gemini-3.5-flash-lite",
        skill_level="Beginner",
        goal="Learn Python",
        hours_per_week=5.0,
    )
    assert draft.title == "Python Foundations"
    assert mock_models.generate_content.call_count == 2
    mock_sleep.assert_called_once()


def test_syllabus_planner_page_create_edit_and_approve(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "ui_phase1.db"
    monkeypatch.setenv("PYMENTOR_DB_PATH", str(db_file))
    root = Path(__file__).resolve().parent.parent

    with patch("frontend.components.session.list_available_models", return_value=["gemini-3.5-flash-lite"]):
        at = AppTest.from_file(root / "frontend" / "app.py", default_timeout=10).run()
        at.switch_page("pages/2_Syllabus_Planner.py").run()
        assert not at.exception, at.exception

        # Click "Start Blank / Manual Draft"
        manual_btn = [b for b in at.button if b.label == "Start Blank / Manual Draft"][0]
        manual_btn.click().run()
        assert not at.exception, at.exception

        # Edit syllabus title and approve
        title_inputs = [ti for ti in at.text_input if ti.key == "edit_syl_title"]
        assert len(title_inputs) == 1
        title_inputs[0].set_value("My Custom Python Plan").run()

        approve_btn = [b for b in at.button if b.label == "Approve & Save Syllabus"][0]
        approve_btn.click().run()
        assert not at.exception, at.exception

        # Verify persisted in SQLite on reload
        at_reloaded = AppTest.from_file(root / "frontend" / "app.py", default_timeout=10).run()
        at_reloaded.switch_page("pages/2_Syllabus_Planner.py").run()
        assert not at_reloaded.exception, at_reloaded.exception
        conn = get_connection(db_file)
        try:
            rows = conn.execute("SELECT title, status FROM syllabuses").fetchall()
            assert len(rows) == 1
            assert rows[0]["title"] == "My Custom Python Plan"
            assert rows[0]["status"] == "approved"
        finally:
            conn.close()


def test_syllabus_planner_empty_goal_shows_warning_not_gemini_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "ui_empty_goal.db"
    monkeypatch.setenv("PYMENTOR_DB_PATH", str(db_file))
    root = Path(__file__).resolve().parent.parent

    with patch("frontend.components.session.list_available_models", return_value=["gemini-3.5-flash-lite"]):
        at = AppTest.from_file(root / "frontend" / "app.py", default_timeout=10).run()
        at.switch_page("pages/2_Syllabus_Planner.py").run()
        gen_btn = [b for b in at.button if b.label == "Generate AI Syllabus Draft"][0]
        gen_btn.click().run()
        assert not at.exception, at.exception
        assert len(at.error) == 0
        assert len(at.warning) >= 1
        assert "describe your Python learning goal" in at.warning[-1].value
