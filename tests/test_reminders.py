"""Unit and UI tests for Phase 2 reminder deduplication, opt-out, backoff, and persistence."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from backend.models.connection import get_connection
from backend.models.migrations import init_db
from backend.models.queries import get_or_create_user, update_user_preferences
from backend.services.reminders import (
    dismiss_in_app_reminder,
    get_due_in_app_reminders,
    list_user_reminders,
    process_due_reminders,
    sync_reminders_for_user,
)
from backend.services.syllabus import (
    approve_and_save_syllabus,
    build_default_task_schedule,
    create_manual_starter_draft,
)
from backend.services.tasks import reschedule_task, set_task_status


def _seed_user_with_task(conn, *, username: str = "learner", start_day: date = date(2026, 12, 25)):
    user = get_or_create_user(conn, username=username, iana_timezone="UTC")
    draft = create_manual_starter_draft(
        goal="Learn Python",
        skill_level="Beginner",
        hours_per_week=7.0,
    )
    schedule = build_default_task_schedule(draft, start_date=start_day)[:1]
    approve_and_save_syllabus(
        conn,
        owner_id=user["id"],
        draft=draft,
        scheduled_tasks=schedule,
        iana_timezone="UTC",
    )
    task = conn.execute(
        "SELECT * FROM tasks WHERE owner_id = ? LIMIT 1",
        (user["id"],),
    ).fetchone()
    return user, dict(task)


def test_sync_reminders_deduplicates_and_updates_on_reschedule(tmp_path: Path) -> None:
    db_file = tmp_path / "rem_dedupe.db"
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        user, task = _seed_user_with_task(conn)
        first_count = sync_reminders_for_user(conn, owner_id=user["id"])
        second_count = sync_reminders_for_user(conn, owner_id=user["id"])
        assert first_count == 1
        assert second_count == 0

        # Rescheduling cancels old reminder and creates one new reminder.
        reschedule_task(
            conn,
            owner_id=user["id"],
            task_id=task["id"],
            new_local_date=date(2026, 12, 28),
            iana_timezone="UTC",
        )
        third_count = sync_reminders_for_user(conn, owner_id=user["id"])
        assert third_count == 1

        rems = list_user_reminders(conn, owner_id=user["id"])
        assert len(rems) == 2
        statuses = {r["status"] for r in rems}
        assert statuses == {"pending", "cancelled"}
    finally:
        conn.close()


def test_opt_out_stops_in_app_and_scheduled_delivery(tmp_path: Path) -> None:
    db_file = tmp_path / "rem_optout.db"
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        user, _ = _seed_user_with_task(conn, start_day=date(2026, 12, 25))
        due_clock = datetime(2026, 12, 25, 18, 30, tzinfo=timezone.utc)

        due = get_due_in_app_reminders(conn, owner_id=user["id"], now_utc=due_clock)
        assert len(due) == 1

        # Opt out and verify delivery stops immediately.
        update_user_preferences(conn, user_id=user["id"], reminders_opt_in=False)
        due_after = get_due_in_app_reminders(conn, owner_id=user["id"], now_utc=due_clock)
        assert due_after == []

        sent_calls: list[dict] = []
        stats = process_due_reminders(
            conn,
            sender=sent_calls.append,
            now_utc=due_clock,
        )
        assert sent_calls == []
        assert stats["sent"] == 0
    finally:
        conn.close()


def test_process_due_reminders_backoff_and_no_duplicate_on_restart(tmp_path: Path) -> None:
    db_file = tmp_path / "rem_job.db"
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        user, _ = _seed_user_with_task(conn, start_day=date(2026, 12, 25))
        t0 = datetime(2026, 12, 25, 18, 30, tzinfo=timezone.utc)

        # Attempt 1 fails -> records attempt_count=1 and schedules retry +5 mins.
        def failing_sender(_rem: dict) -> None:
            raise RuntimeError("temporary SMTP error")

        stats1 = process_due_reminders(conn, sender=failing_sender, now_utc=t0)
        assert stats1 == {"sent": 0, "failed": 1, "cancelled": 0}

        # Running 2 minutes later (before backoff window) must not retry yet.
        sent_log: list[int] = []
        stats_early = process_due_reminders(
            conn,
            sender=lambda r: sent_log.append(int(r["id"])),
            now_utc=t0 + timedelta(minutes=2),
        )
        assert stats_early == {"sent": 0, "failed": 0, "cancelled": 0}
        assert sent_log == []

        # Running 6 minutes later succeeds once.
        stats_ok = process_due_reminders(
            conn,
            sender=lambda r: sent_log.append(int(r["id"])),
            now_utc=t0 + timedelta(minutes=6),
        )
        assert stats_ok == {"sent": 1, "failed": 0, "cancelled": 0}
        assert len(sent_log) == 1
    finally:
        conn.close()

    # Reopen DB (simulating job/process restart) and re-run: zero duplicates sent!
    conn2 = get_connection(db_file)
    try:
        sent_after_restart: list[int] = []
        stats_restart = process_due_reminders(
            conn2,
            sender=lambda r: sent_after_restart.append(int(r["id"])),
            now_utc=datetime(2026, 12, 25, 19, 0, tzinfo=timezone.utc),
        )
        assert stats_restart == {"sent": 0, "failed": 0, "cancelled": 0}
        assert sent_after_restart == []
    finally:
        conn2.close()


def test_dismiss_in_app_reminder_isolated_and_persistent(tmp_path: Path) -> None:
    db_file = tmp_path / "rem_dismiss.db"
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        alice, _ = _seed_user_with_task(conn, username="alice", start_day=date(2026, 12, 25))
        bob = get_or_create_user(conn, username="bob", iana_timezone="UTC")

        due_clock = datetime(2026, 12, 25, 18, 30, tzinfo=timezone.utc)
        alice_due = get_due_in_app_reminders(conn, owner_id=alice["id"], now_utc=due_clock)
        assert len(alice_due) == 1
        assert get_due_in_app_reminders(conn, owner_id=bob["id"], now_utc=due_clock) == []

        rem_id = int(alice_due[0]["id"])
        assert dismiss_in_app_reminder(conn, owner_id=bob["id"], reminder_id=rem_id) is False
        assert dismiss_in_app_reminder(conn, owner_id=alice["id"], reminder_id=rem_id) is True
        assert get_due_in_app_reminders(conn, owner_id=alice["id"], now_utc=due_clock) == []
    finally:
        conn.close()


def test_calendar_page_renders_and_completes_task(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "ui_phase2.db"
    monkeypatch.setenv("PYMENTOR_DB_PATH", str(db_file))
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        user, task = _seed_user_with_task(
            conn,
            username="learner1",
            start_day=datetime.now(timezone.utc).date(),
        )
        task_id = int(task["id"])
    finally:
        conn.close()

    root = Path(__file__).resolve().parent.parent
    with patch("frontend.components.session.list_available_models", return_value=["gemini-3.5-flash-lite"]):
        at = AppTest.from_file(root / "frontend" / "app.py", default_timeout=10).run()
        at.switch_page("pages/3_Calendar_and_Reminders.py").run()
        assert not at.exception, at.exception

        complete_btns = [b for b in at.button if b.key == f"complete_today_{task_id}"]
        assert len(complete_btns) == 1
        complete_btns[0].click().run()
        assert not at.exception, at.exception

        # Reload page and verify completed status persisted in SQLite.
        at_reload = AppTest.from_file(root / "frontend" / "app.py", default_timeout=10).run()
        at_reload.switch_page("pages/3_Calendar_and_Reminders.py").run()
        assert not at_reload.exception, at_reload.exception
        conn2 = get_connection(db_file)
        try:
            row = conn2.execute("SELECT status FROM tasks WHERE id = ?", (task_id,)).fetchone()
            assert row is not None and row["status"] == "completed"
        finally:
            conn2.close()
