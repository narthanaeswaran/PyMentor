"""Syllabus completion progress and idempotent badge rewards."""

from __future__ import annotations

import sqlite3
from typing import Any

from backend.models.connection import transaction
from backend.models.queries import utc_now_iso

SYLLABUS_COMPLETED_BADGE_CODE = "syllabus_completed"
SYLLABUS_COMPLETED_BADGE_TITLE = "Syllabus Completed"


def get_syllabus_progress(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    syllabus_id: int,
) -> dict[str, Any]:
    """Compute overall and topic-wise task completion for one owner-scoped syllabus."""
    rows = conn.execute(
        """
        SELECT
            tp.id AS topic_id,
            tp.order_index,
            tp.title AS topic_title,
            tp.estimated_minutes,
            COUNT(CASE WHEN tk.status != 'skipped' THEN 1 END) AS total_tasks,
            COUNT(CASE WHEN tk.status = 'completed' THEN 1 END) AS completed_tasks
        FROM topics tp
        LEFT JOIN tasks tk
            ON tk.topic_id = tp.id AND tk.owner_id = tp.owner_id
        WHERE tp.syllabus_id = ? AND tp.owner_id = ?
        GROUP BY tp.id, tp.order_index, tp.title, tp.estimated_minutes
        ORDER BY tp.order_index ASC, tp.id ASC
        """,
        (syllabus_id, owner_id),
    ).fetchall()

    topics_summary: list[dict[str, Any]] = []
    total_all = 0
    completed_all = 0

    for row in rows:
        total = int(row["total_tasks"] or 0)
        completed = int(row["completed_tasks"] or 0)
        remaining = max(0, total - completed)
        pct = round((completed / total) * 100) if total > 0 else 0
        total_all += total
        completed_all += completed
        topics_summary.append(
            {
                "topic_id": int(row["topic_id"]),
                "order_index": int(row["order_index"]),
                "title": str(row["topic_title"]),
                "estimated_minutes": int(row["estimated_minutes"]),
                "total": total,
                "completed": completed,
                "remaining": remaining,
                "percent": pct,
            }
        )

    overall_pct = round((completed_all / total_all) * 100) if total_all > 0 else 0
    return {
        "syllabus_id": syllabus_id,
        "completed_tasks": completed_all,
        "total_tasks": total_all,
        "remaining_tasks": max(0, total_all - completed_all),
        "percent": overall_pct,
        "topics": topics_summary,
    }


def award_syllabus_badge_if_complete(
    conn: sqlite3.Connection,
    *,
    learner_id: int,
    syllabus_id: int,
) -> bool:
    """Award 'Syllabus Completed' badge once per learner/syllabus when all tasks finish.

    Returns True only when the badge was newly awarded in this call.
    """
    progress = get_syllabus_progress(
        conn,
        owner_id=learner_id,
        syllabus_id=syllabus_id,
    )
    if progress["total_tasks"] <= 0 or progress["completed_tasks"] < progress["total_tasks"]:
        return False

    now_iso = utc_now_iso()
    with transaction(conn):
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO badges (
                learner_id, syllabus_id, badge_code, title, awarded_at_utc
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                learner_id,
                syllabus_id,
                SYLLABUS_COMPLETED_BADGE_CODE,
                SYLLABUS_COMPLETED_BADGE_TITLE,
                now_iso,
            ),
        )
    return cur.rowcount > 0


def list_user_badges(
    conn: sqlite3.Connection,
    *,
    learner_id: int,
) -> list[dict[str, Any]]:
    """List earned completion badges for a learner, newest first."""
    rows = conn.execute(
        """
        SELECT b.*, s.title AS syllabus_title, s.version AS syllabus_version
        FROM badges b
        JOIN syllabuses s ON s.id = b.syllabus_id
        WHERE b.learner_id = ? AND s.owner_id = ?
        ORDER BY b.awarded_at_utc DESC, b.id DESC
        """,
        (learner_id, learner_id),
    ).fetchall()
    return [dict(r) for r in rows]
