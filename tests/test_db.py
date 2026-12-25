"""Unit tests for SQLite initialization, migrations, and owner-scoped queries."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from backend.models.connection import get_connection
from backend.models.migrations import apply_migrations, init_db
from backend.models.queries import (
    get_or_create_user,
    get_syllabus_details,
    list_user_syllabuses,
    update_user_preferences,
)
from backend.services.syllabus import (
    approve_and_save_syllabus,
    build_default_task_schedule,
    create_manual_starter_draft,
)


def test_init_db_and_idempotent_migrations(tmp_path: Path) -> None:
    db_file = tmp_path / "pymentor_test.db"
    init_db(db_file)

    conn = get_connection(db_file)
    try:
        second_run = apply_migrations(conn)
        assert second_run == []

        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert {"users", "syllabuses", "topics", "tasks", "schema_migrations"} <= tables
    finally:
        conn.close()


def test_owner_isolation_between_two_users(tmp_path: Path) -> None:
    db_file = tmp_path / "isolation.db"
    init_db(db_file)

    conn = get_connection(db_file)
    try:
        alice = get_or_create_user(conn, username="alice", iana_timezone="Asia/Kolkata")
        bob = get_or_create_user(conn, username="bob", iana_timezone="UTC")

        draft = create_manual_starter_draft(
            goal="Learn Python basics",
            skill_level="Beginner",
            hours_per_week=4.0,
        )
        schedule = build_default_task_schedule(draft, start_date=date(2026, 12, 25))
        syl_id = approve_and_save_syllabus(
            conn,
            owner_id=alice["id"],
            draft=draft,
            scheduled_tasks=schedule,
            iana_timezone=alice["iana_timezone"],
        )

        assert len(list_user_syllabuses(conn, owner_id=alice["id"])) == 1
        assert list_user_syllabuses(conn, owner_id=bob["id"]) == []
        assert get_syllabus_details(conn, syllabus_id=syl_id, owner_id=bob["id"]) is None

        alice_details = get_syllabus_details(
            conn, syllabus_id=syl_id, owner_id=alice["id"]
        )
        assert alice_details is not None
        assert len(alice_details["topics"]) == 2
        assert len(alice_details["tasks"]) == 4
    finally:
        conn.close()


def test_update_user_preferences_persists(tmp_path: Path) -> None:
    db_file = tmp_path / "prefs.db"
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        user = get_or_create_user(conn, username="learner1")
        updated = update_user_preferences(
            conn,
            user_id=user["id"],
            iana_timezone="Europe/London",
            skill_level="Intermediate",
            reminders_opt_in=False,
        )
        assert updated["iana_timezone"] == "Europe/London"
        assert updated["skill_level"] == "Intermediate"
        assert updated["reminders_opt_in"] == 0
    finally:
        conn.close()
