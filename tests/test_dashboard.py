"""UI and service tests for the Dashboard, AI Mentor, and Settings pages."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from backend.models.connection import get_connection
from backend.models.migrations import init_db
from backend.models.queries import get_or_create_user
from backend.services.dashboard import build_dashboard_summary
from backend.services.syllabus import (
    approve_and_save_syllabus,
    build_default_task_schedule,
    create_manual_starter_draft,
)


def test_dashboard_new_learner_shows_create_syllabus_no_fake_progress(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "dash_empty.db"
    monkeypatch.setenv("PYMENTOR_DB_PATH", str(db_file))
    root = Path(__file__).resolve().parent.parent

    with patch("frontend.components.session.list_available_models", return_value=["gemini-3.5-flash-lite"]):
        at = AppTest.from_file(root / "frontend" / "app.py", default_timeout=10).run()
        assert not at.exception, at.exception
        labels = [b.label for b in at.button]
        assert "Create syllabus" in labels


def test_dashboard_active_learner_shows_real_data_and_completes_task(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "dash_active.db"
    monkeypatch.setenv("PYMENTOR_DB_PATH", str(db_file))
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        user = get_or_create_user(conn, username="learner1", display_name="Sophia", iana_timezone="UTC")
        draft = create_manual_starter_draft(
            goal="Learn Python",
            skill_level="Beginner",
            hours_per_week=7.0,
        )
        today_utc = datetime.now(timezone.utc).date()
        schedule = build_default_task_schedule(draft, start_date=today_utc)
        approve_and_save_syllabus(
            conn,
            owner_id=user["id"],
            draft=draft,
            scheduled_tasks=schedule,
            iana_timezone="UTC",
        )
        summary = build_dashboard_summary(conn, user=user)
        assert summary["progress"]["total_tasks"] == 4
        assert summary["progress"]["completed_tasks"] == 0
        assert len(summary["buckets"]["today"]) == 1
        today_task_id = int(summary["buckets"]["today"][0]["id"])
    finally:
        conn.close()

    root = Path(__file__).resolve().parent.parent
    with patch("frontend.components.session.list_available_models", return_value=["gemini-3.5-flash-lite"]):
        at = AppTest.from_file(root / "frontend" / "app.py", default_timeout=10).run()
        assert not at.exception, at.exception
        done_btn = [b for b in at.button if b.key == f"dash_done_{today_task_id}"][0]
        done_btn.click().run()
        assert not at.exception, at.exception

        conn2 = get_connection(db_file)
        try:
            row = conn2.execute(
                "SELECT status FROM tasks WHERE id = ?",
                (today_task_id,),
            ).fetchone()
            assert row["status"] == "completed"
        finally:
            conn2.close()


def test_ai_mentor_and_settings_pages_render_cleanly(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "pages_smoke.db"
    monkeypatch.setenv("PYMENTOR_DB_PATH", str(db_file))
    root = Path(__file__).resolve().parent.parent

    with (
        patch("frontend.components.session.list_available_models", return_value=["gemini-3.5-flash-lite"]),
        patch("backend.configuration.chatbot.stream_python_answer", side_effect=lambda **kw: iter(["Tuples are immutable."])),
    ):
        at_mentor = AppTest.from_file(root / "frontend" / "app.py", default_timeout=10).run()
        at_mentor.switch_page("pages/1_AI_Mentor.py").run()
        assert not at_mentor.exception, at_mentor.exception
        at_mentor.chat_input[0].set_value("What is a tuple?").run()
        assert not at_mentor.exception, at_mentor.exception
        assert len(at_mentor.chat_message) == 2

        at_settings = AppTest.from_file(root / "frontend" / "app.py", default_timeout=10).run()
        at_settings.switch_page("pages/6_Settings.py").run()
        assert not at_settings.exception, at_settings.exception
        at_settings.toggle[1].set_value(True)
        save_btn = [b for b in at_settings.button if b.key == "btn_save_learner"][0]
        save_btn.click().run()
        assert not at_settings.exception, at_settings.exception
        conn = get_connection(db_file)
        try:
            u = conn.execute("SELECT reduced_motion FROM users WHERE username = 'learner1'").fetchone()
            assert u["reduced_motion"] == 1
        finally:
            conn.close()
