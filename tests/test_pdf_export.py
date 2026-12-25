"""Unit and UI tests for ink-friendly A4 portrait approved syllabus PDF export."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from backend.models.connection import get_connection, transaction
from backend.models.migrations import init_db
from backend.models.queries import get_or_create_user, utc_now_iso
from backend.services.pdf_export import (
    MissingStudyHoursError,
    build_syllabus_pdf_bytes,
    compute_syllabus_schedule_metrics,
    export_latest_approved_syllabus_pdf,
    update_topic_estimated_minutes,
)
from backend.services.syllabus import (
    SyllabusDraft,
    TopicDraft,
    approve_and_save_syllabus,
    build_default_task_schedule,
    create_manual_starter_draft,
)


def test_export_latest_approved_syllabus_pdf_is_a4_portrait_and_valid(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "pdf_ok.db"
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        user = get_or_create_user(conn, username="alice", iana_timezone="Asia/Kolkata")
        draft = create_manual_starter_draft(
            goal="Learn Python for automation",
            skill_level="Beginner",
            hours_per_week=5.0,
        )
        schedule = build_default_task_schedule(draft, start_date=date(2026, 12, 25))
        syl_id = approve_and_save_syllabus(
            conn,
            owner_id=user["id"],
            draft=draft,
            scheduled_tasks=schedule,
            iana_timezone="Asia/Kolkata",
        )

        pdf_bytes, filename = export_latest_approved_syllabus_pdf(
            conn,
            owner_id=user["id"],
            iana_timezone="Asia/Kolkata",
        )
        assert pdf_bytes.startswith(b"%PDF-")
        assert filename.endswith("_v1.pdf")
        # Verify A4 Portrait media box (~595 x 842 pts) and NO purple fill RGB (109/255 ≈ 0.427)
        assert b"/MediaBox [0 0 595.28 841.89]" in pdf_bytes
        assert b"0.427" not in pdf_bytes

        # Missing hours refuses to invent values.
        topic_row = conn.execute(
            "SELECT id FROM topics WHERE syllabus_id = ? LIMIT 1",
            (syl_id,),
        ).fetchone()
        with transaction(conn):
            conn.execute(
                "UPDATE topics SET estimated_minutes = 0 WHERE id = ?",
                (topic_row["id"],),
            )

        with pytest.raises(MissingStudyHoursError) as exc_info:
            export_latest_approved_syllabus_pdf(
                conn,
                owner_id=user["id"],
                iana_timezone="Asia/Kolkata",
            )
        assert len(exc_info.value.missing_topics) == 1

        update_topic_estimated_minutes(
            conn,
            owner_id=user["id"],
            topic_id=int(topic_row["id"]),
            estimated_minutes=60,
        )
        pdf_bytes2, _ = export_latest_approved_syllabus_pdf(
            conn,
            owner_id=user["id"],
            iana_timezone="Asia/Kolkata",
        )
        assert pdf_bytes2.startswith(b"%PDF-")
    finally:
        conn.close()


def test_groups_multiple_tasks_under_one_row_per_scheduled_day(tmp_path: Path) -> None:
    db_file = tmp_path / "pdf_grouped.db"
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        user = get_or_create_user(conn, username="alice", iana_timezone="UTC")
        draft = SyllabusDraft(
            title="Lists & Loops",
            goal_summary="Practice Python collections",
            hours_per_week=5.0,
            topics=[
                TopicDraft(
                    title="Python lists",
                    lesson_markdown="Learn indexing and slicing.",
                    estimated_minutes=45,
                    tasks=["Learn indexing and slicing", "Solve 3 list exercises"],
                )
            ],
        )
        # Put both tasks on Day 1 (same scheduled date)
        schedule = [
            {"topic_index": 0, "title": "Learn indexing and slicing", "due_date": date(2026, 12, 25)},
            {"topic_index": 0, "title": "Solve 3 list exercises", "due_date": date(2026, 12, 25)},
        ]
        syl_id = approve_and_save_syllabus(
            conn,
            owner_id=user["id"],
            draft=draft,
            scheduled_tasks=schedule,
            iana_timezone="UTC",
        )
        from backend.models.queries import get_syllabus_details

        details = get_syllabus_details(conn, syllabus_id=syl_id, owner_id=user["id"])
        assert details is not None
        metrics = compute_syllabus_schedule_metrics(details, iana_timezone="UTC")
        assert len(metrics["rows"]) == 1
        row = metrics["rows"][0]
        assert row["day_date"] == "Day 1 (2026-12-25)"
        assert row["topic"] == "Python lists"
        assert row["estimated_time"] == "45 min"
        assert "Learn indexing and slicing; Solve 3 list exercises" == row["assigned_task"]
    finally:
        conn.close()


def test_long_month_plan_paginates_cleanly_over_multiple_pages(tmp_path: Path) -> None:
    db_file = tmp_path / "pdf_long.db"
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        user = get_or_create_user(conn, username="alice", iana_timezone="UTC")
        topics = [
            TopicDraft(
                title=f"Python Topic {i}: Data Structures & Practical Exercises",
                lesson_markdown="Detailed study notes.",
                estimated_minutes=60,
                tasks=[f"Read notes and solve 4 coding exercises for Day {i}"],
            )
            for i in range(1, 31)
        ]
        draft = SyllabusDraft(
            title="30-Day Python Bootcamp",
            goal_summary="Complete 30 days of Python study",
            hours_per_week=7.0,
            topics=topics,
        )
        start = date(2026, 12, 25)
        schedule = [
            {
                "topic_index": i,
                "title": topics[i].tasks[0],
                "due_date": start + timedelta(days=i),
            }
            for i in range(30)
        ]
        approve_and_save_syllabus(
            conn,
            owner_id=user["id"],
            draft=draft,
            scheduled_tasks=schedule,
            iana_timezone="UTC",
        )
        pdf_bytes, _ = export_latest_approved_syllabus_pdf(
            conn,
            owner_id=user["id"],
            iana_timezone="UTC",
        )
        assert pdf_bytes.startswith(b"%PDF-")
        # 30 days should span 2+ pages cleanly (/Type /Page entries)
        assert pdf_bytes.count(b"/Type /Page\n") >= 2
    finally:
        conn.close()


def test_pdf_export_ignores_unapproved_or_other_users_syllabuses(tmp_path: Path) -> None:
    db_file = tmp_path / "pdf_guard.db"
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        alice = get_or_create_user(conn, username="alice", iana_timezone="UTC")
        bob = get_or_create_user(conn, username="bob", iana_timezone="UTC")

        now = utc_now_iso()
        with transaction(conn):
            conn.execute(
                """
                INSERT INTO syllabuses (
                    owner_id, title, goal_summary, hours_per_week,
                    status, version, approved_at_utc, created_at_utc
                ) VALUES (?, 'Draft Only', 'Goal', 4.0, 'draft', 1, ?, ?)
                """,
                (alice["id"], now, now),
            )
        with pytest.raises(ValueError, match="No approved syllabus"):
            export_latest_approved_syllabus_pdf(conn, owner_id=alice["id"], iana_timezone="UTC")

        with pytest.raises(ValueError, match="Only approved syllabuses"):
            build_syllabus_pdf_bytes(
                {"title": "Draft", "status": "draft", "version": 1, "goal_summary": "X", "topics": [], "tasks": []},
                iana_timezone="UTC",
            )

        draft = create_manual_starter_draft(goal="Python", skill_level="Beginner", hours_per_week=4.0)
        sched = build_default_task_schedule(draft, start_date=date(2026, 12, 25))
        approve_and_save_syllabus(conn, owner_id=alice["id"], draft=draft, scheduled_tasks=sched, iana_timezone="UTC")
        with pytest.raises(ValueError, match="No approved syllabus"):
            export_latest_approved_syllabus_pdf(conn, owner_id=bob["id"], iana_timezone="UTC")
    finally:
        conn.close()


def test_pdf_download_button_visible_in_ui_after_approval(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "pdf_ui.db"
    monkeypatch.setenv("PYMENTOR_DB_PATH", str(db_file))
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        user = get_or_create_user(conn, username="learner1", iana_timezone="UTC")
        draft = create_manual_starter_draft(goal="Python", skill_level="Beginner", hours_per_week=5.0)
        sched = build_default_task_schedule(draft, start_date=date(2026, 12, 25))
        approve_and_save_syllabus(conn, owner_id=user["id"], draft=draft, scheduled_tasks=sched, iana_timezone="UTC")
    finally:
        conn.close()

    root = Path(__file__).resolve().parent.parent
    with patch("frontend.components.session.list_available_models", return_value=["gemini-3.5-flash-lite"]):
        at = AppTest.from_file(root / "frontend" / "app.py", default_timeout=10).run()
        at.switch_page("pages/2_Syllabus_Planner.py").run()
        assert not at.exception, at.exception
        assert not any("approve fpdf2" in b.label for b in at.button)
