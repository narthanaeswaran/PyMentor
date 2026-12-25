"""Unit tests for Phase 2 timezone-aware task generation, bucketing, and rescheduling."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path
import sqlite3

import pytest

from backend.models.connection import get_connection, transaction
from backend.models.migrations import init_db
from backend.models.queries import get_or_create_user, utc_now_iso
from backend.services.syllabus import (
    approve_and_save_syllabus,
    build_default_task_schedule,
    create_manual_starter_draft,
)
from backend.services.tasks import (
    generate_tasks_for_approved_syllabus,
    list_tasks_by_bucket,
    local_date_hour_to_utc_iso,
    reschedule_task,
    set_task_status,
)


def _create_approved_syllabus_without_tasks(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
) -> int:
    now = utc_now_iso()
    with transaction(conn):
        cur = conn.execute(
            """
            INSERT INTO syllabuses (
                owner_id, title, goal_summary, hours_per_week,
                status, version, approved_at_utc, created_at_utc
            ) VALUES (?, 'Manual Plan', 'Learn Python', 4.0, 'approved', 1, ?, ?)
            """,
            (owner_id, now, now),
        )
        syl_id = int(cur.lastrowid)
        for idx, title in enumerate(("Variables & Types", "Functions")):
            conn.execute(
                """
                INSERT INTO topics (
                    syllabus_id, owner_id, order_index, title, lesson_markdown
                ) VALUES (?, ?, ?, ?, 'Lesson content')
                """,
                (syl_id, owner_id, idx, title),
            )
    return syl_id


def test_generate_tasks_for_approved_syllabus_is_duplicate_safe(tmp_path: Path) -> None:
    db_file = tmp_path / "tasks_gen.db"
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        alice = get_or_create_user(conn, username="alice", iana_timezone="Asia/Kolkata")
        syl_id = _create_approved_syllabus_without_tasks(conn, owner_id=alice["id"])

        created = generate_tasks_for_approved_syllabus(
            conn,
            owner_id=alice["id"],
            syllabus_id=syl_id,
            start_date=date(2026, 12, 25),
            iana_timezone="Asia/Kolkata",
            study_hour=19,
        )
        assert len(created) == 2

        # Re-running generation must not duplicate tasks.
        second = generate_tasks_for_approved_syllabus(
            conn,
            owner_id=alice["id"],
            syllabus_id=syl_id,
            start_date=date(2026, 12, 25),
            iana_timezone="Asia/Kolkata",
        )
        assert second == []
        total = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        assert total == 2
    finally:
        conn.close()


def test_timezone_date_bucketing_today_upcoming_overdue_completed(tmp_path: Path) -> None:
    db_file = tmp_path / "tz_buckets.db"
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        user = get_or_create_user(conn, username="kolkata_user", iana_timezone="Asia/Kolkata")
        syl_id = _create_approved_syllabus_without_tasks(conn, owner_id=user["id"])
        topics = conn.execute(
            "SELECT id FROM topics WHERE syllabus_id = ? ORDER BY order_index",
            (syl_id,),
        ).fetchall()

        # 2026-12-24 20:00 UTC is 2026-12-25 01:30 IST (already Dec 25 in Asia/Kolkata!).
        now_utc = datetime(2026, 12, 24, 20, 0, tzinfo=timezone.utc)
        now_iso = utc_now_iso()
        with transaction(conn):
            # Due Dec 24 IST -> overdue relative to Dec 25 IST
            conn.execute(
                """
                INSERT INTO tasks (owner_id, syllabus_id, topic_id, title, due_at_utc, status, created_at_utc)
                VALUES (?, ?, ?, 'Overdue Task', ?, 'pending', ?)
                """,
                (
                    user["id"],
                    syl_id,
                    topics[0]["id"],
                    local_date_hour_to_utc_iso(date(2026, 12, 24), "Asia/Kolkata", 19),
                    now_iso,
                ),
            )
            # Due Dec 25 IST -> today
            conn.execute(
                """
                INSERT INTO tasks (owner_id, syllabus_id, topic_id, title, due_at_utc, status, created_at_utc)
                VALUES (?, ?, ?, 'Today IST Task', ?, 'pending', ?)
                """,
                (
                    user["id"],
                    syl_id,
                    topics[1]["id"],
                    local_date_hour_to_utc_iso(date(2026, 12, 25), "Asia/Kolkata", 23),
                    now_iso,
                ),
            )
            # Due Dec 26 IST -> upcoming
            conn.execute(
                """
                INSERT INTO tasks (owner_id, syllabus_id, topic_id, title, due_at_utc, status, created_at_utc)
                VALUES (?, ?, ?, 'Upcoming Task', ?, 'pending', ?)
                """,
                (
                    user["id"],
                    syl_id,
                    topics[0]["id"],
                    local_date_hour_to_utc_iso(date(2026, 12, 26), "Asia/Kolkata", 10),
                    now_iso,
                ),
            )
            # Completed task
            conn.execute(
                """
                INSERT INTO tasks (owner_id, syllabus_id, topic_id, title, due_at_utc, status, completed_at_utc, created_at_utc)
                VALUES (?, ?, ?, 'Done Task', ?, 'completed', ?, ?)
                """,
                (
                    user["id"],
                    syl_id,
                    topics[1]["id"],
                    local_date_hour_to_utc_iso(date(2026, 12, 23), "Asia/Kolkata", 19),
                    now_iso,
                    now_iso,
                ),
            )

        buckets = list_tasks_by_bucket(
            conn,
            owner_id=user["id"],
            iana_timezone="Asia/Kolkata",
            now_utc=now_utc,
        )
        assert [t["title"] for t in buckets["overdue"]] == ["Overdue Task"]
        assert [t["title"] for t in buckets["today"]] == ["Today IST Task"]
        assert [t["title"] for t in buckets["upcoming"]] == ["Upcoming Task"]
        assert [t["title"] for t in buckets["completed"]] == ["Done Task"]

        # Reschedule overdue task to Dec 25 IST -> moves to Today and persists across reopen.
        overdue_id = int(buckets["overdue"][0]["id"])
        reschedule_task(
            conn,
            owner_id=user["id"],
            task_id=overdue_id,
            new_local_date=date(2026, 12, 25),
            iana_timezone="Asia/Kolkata",
            study_hour=19,
        )
    finally:
        conn.close()

    # Reopen connection (simulating restart) and verify persistence.
    init_db(db_file)
    conn2 = get_connection(db_file)
    try:
        buckets_after = list_tasks_by_bucket(
            conn2,
            owner_id=user["id"],
            iana_timezone="Asia/Kolkata",
            now_utc=datetime(2026, 12, 24, 20, 0, tzinfo=timezone.utc),
        )
        assert buckets_after["overdue"] == []
        assert len(buckets_after["today"]) == 2
    finally:
        conn2.close()


def test_task_isolation_between_users(tmp_path: Path) -> None:
    db_file = tmp_path / "task_isolation.db"
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        alice = get_or_create_user(conn, username="alice")
        bob = get_or_create_user(conn, username="bob")

        draft = create_manual_starter_draft(
            goal="Learn Python",
            skill_level="Beginner",
            hours_per_week=4.0,
        )
        schedule = build_default_task_schedule(draft, start_date=date(2026, 12, 25))
        syl_id = approve_and_save_syllabus(
            conn,
            owner_id=alice["id"],
            draft=draft,
            scheduled_tasks=schedule,
            iana_timezone="UTC",
        )

        alice_buckets = list_tasks_by_bucket(
            conn,
            owner_id=alice["id"],
            iana_timezone="UTC",
            now_utc=datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc),
        )
        bob_buckets = list_tasks_by_bucket(
            conn,
            owner_id=bob["id"],
            iana_timezone="UTC",
            now_utc=datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc),
        )
        assert len(alice_buckets["today"]) == 1
        assert all(len(v) == 0 for v in bob_buckets.values())

        alice_task_id = int(alice_buckets["today"][0]["id"])
        with pytest.raises(ValueError):
            reschedule_task(
                conn,
                owner_id=bob["id"],
                task_id=alice_task_id,
                new_local_date=date(2026, 12, 28),
                iana_timezone="UTC",
            )
        with pytest.raises(ValueError):
            set_task_status(
                conn,
                owner_id=bob["id"],
                task_id=alice_task_id,
                status="completed",
            )
        with pytest.raises(ValueError):
            generate_tasks_for_approved_syllabus(
                conn,
                owner_id=bob["id"],
                syllabus_id=syl_id,
                start_date=date(2026, 12, 25),
                iana_timezone="UTC",
            )
    finally:
        conn.close()
