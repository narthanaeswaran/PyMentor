"""Unit tests for Phase 2B completion rewards and progress tracking."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from backend.models.connection import get_connection
from backend.models.migrations import init_db
from backend.models.queries import get_or_create_user
from backend.services.rewards import (
    award_syllabus_badge_if_complete,
    get_syllabus_progress,
    list_user_badges,
)
from backend.services.syllabus import (
    approve_and_save_syllabus,
    build_default_task_schedule,
    create_manual_starter_draft,
)
from backend.services.tasks import set_task_status


def test_syllabus_completion_badge_awarded_once_no_duplicates_on_reopen(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "rewards.db"
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        alice = get_or_create_user(conn, username="alice", iana_timezone="UTC")
        bob = get_or_create_user(conn, username="bob", iana_timezone="UTC")

        draft = create_manual_starter_draft(
            goal="Learn Python",
            skill_level="Beginner",
            hours_per_week=5.0,
        )
        schedule = build_default_task_schedule(draft, start_date=date(2026, 12, 25))
        syl_id = approve_and_save_syllabus(
            conn,
            owner_id=alice["id"],
            draft=draft,
            scheduled_tasks=schedule,
            iana_timezone="UTC",
        )

        # Partial progress -> no badge yet.
        tasks = conn.execute(
            "SELECT id FROM tasks WHERE syllabus_id = ? ORDER BY id ASC",
            (syl_id,),
        ).fetchall()
        assert len(tasks) == 4

        set_task_status(conn, owner_id=alice["id"], task_id=int(tasks[0]["id"]), status="completed")
        prog = get_syllabus_progress(conn, owner_id=alice["id"], syllabus_id=syl_id)
        assert prog["completed_tasks"] == 1
        assert prog["total_tasks"] == 4
        assert prog["percent"] == 25
        assert award_syllabus_badge_if_complete(conn, learner_id=alice["id"], syllabus_id=syl_id) is False

        # Complete remaining tasks -> badge awarded once.
        for t in tasks[1:]:
            set_task_status(conn, owner_id=alice["id"], task_id=int(t["id"]), status="completed")

        assert award_syllabus_badge_if_complete(conn, learner_id=alice["id"], syllabus_id=syl_id) is True
        # Calling again (reload) must NOT duplicate.
        assert award_syllabus_badge_if_complete(conn, learner_id=alice["id"], syllabus_id=syl_id) is False

        # Reopening and re-completing a task must NOT duplicate.
        set_task_status(conn, owner_id=alice["id"], task_id=int(tasks[0]["id"]), status="pending")
        set_task_status(conn, owner_id=alice["id"], task_id=int(tasks[0]["id"]), status="completed")
        assert award_syllabus_badge_if_complete(conn, learner_id=alice["id"], syllabus_id=syl_id) is False

        alice_badges = list_user_badges(conn, learner_id=alice["id"])
        assert len(alice_badges) == 1
        assert alice_badges[0]["title"] == "Syllabus Completed"
        # Isolated from Bob.
        assert list_user_badges(conn, learner_id=bob["id"]) == []
    finally:
        conn.close()
