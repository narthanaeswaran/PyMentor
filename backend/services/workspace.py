"""Workspace persistence for topic lessons, saved code attempts, and task completion."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from backend.models.connection import transaction
from backend.models.queries import utc_now_iso
from backend.services.reminders import sync_reminders_for_user
from backend.services.rewards import award_syllabus_badge_if_complete
from backend.services.runner import ExecutionResult
from backend.services.tasks import set_task_status


def list_workspace_topics(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
) -> list[dict[str, Any]]:
    """List topics from the learner's approved syllabuses, newest syllabus first."""
    rows = conn.execute(
        """
        SELECT
            tp.id,
            tp.syllabus_id,
            tp.order_index,
            tp.title,
            tp.estimated_minutes,
            s.title AS syllabus_title,
            s.version AS syllabus_version
        FROM topics tp
        JOIN syllabuses s ON s.id = tp.syllabus_id
        WHERE tp.owner_id = ? AND s.owner_id = ? AND s.status = 'approved'
        ORDER BY s.id DESC, tp.order_index ASC, tp.id ASC
        """,
        (owner_id, owner_id),
    ).fetchall()
    return [dict(r) for r in rows]


def _safe_parse_tests(raw_json: str | None) -> list[dict[str, Any]]:
    if not raw_json:
        return []
    try:
        parsed = json.loads(raw_json)
        return parsed if isinstance(parsed, list) else []
    except json.JSONDecodeError:
        return []


def get_topic_workspace_data(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    topic_id: int,
) -> dict[str, Any] | None:
    """Fetch owner-scoped topic lesson, linked tasks, challenge tests, and saved attempts."""
    topic_row = conn.execute(
        """
        SELECT tp.*, s.title AS syllabus_title, s.version AS syllabus_version
        FROM topics tp
        JOIN syllabuses s ON s.id = tp.syllabus_id
        WHERE tp.id = ? AND tp.owner_id = ? AND s.owner_id = ?
        """,
        (topic_id, owner_id, owner_id),
    ).fetchone()
    if topic_row is None:
        return None

    task_rows = conn.execute(
        """
        SELECT * FROM tasks
        WHERE topic_id = ? AND owner_id = ?
        ORDER BY due_at_utc ASC, id ASC
        """,
        (topic_id, owner_id),
    ).fetchall()

    attempt_rows = conn.execute(
        """
        SELECT * FROM attempts
        WHERE topic_id = ? AND owner_id = ?
        ORDER BY id DESC
        LIMIT 20
        """,
        (topic_id, owner_id),
    ).fetchall()

    topic = dict(topic_row)
    topic["public_tests"] = _safe_parse_tests(topic.get("public_tests_json"))
    topic["hidden_tests"] = _safe_parse_tests(topic.get("hidden_tests_json"))

    return {
        "topic": topic,
        "tasks": [dict(t) for t in task_rows],
        "attempts": [dict(a) for a in attempt_rows],
    }


def save_code_attempt(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    topic_id: int,
    task_id: int | None,
    code: str,
    stdin_text: str,
    result: ExecutionResult,
    passed: bool,
    feedback_markdown: str = "",
) -> int:
    """Save an execution attempt to SQLite with strict owner scoping."""
    topic = conn.execute(
        "SELECT id FROM topics WHERE id = ? AND owner_id = ?",
        (topic_id, owner_id),
    ).fetchone()
    if topic is None:
        raise ValueError(f"Topic #{topic_id} not found for this learner.")

    if task_id is not None:
        task_row = conn.execute(
            "SELECT id FROM tasks WHERE id = ? AND owner_id = ?",
            (task_id, owner_id),
        ).fetchone()
        if task_row is None:
            raise ValueError(f"Task #{task_id} not found for this learner.")

    now_iso = utc_now_iso()
    with transaction(conn):
        cur = conn.execute(
            """
            INSERT INTO attempts (
                owner_id, task_id, topic_id, code, stdin_text,
                stdout_text, stderr_text, exit_code, passed,
                duration_ms, feedback_markdown, created_at_utc
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                owner_id,
                task_id,
                topic_id,
                code,
                stdin_text,
                result.stdout,
                result.stderr,
                result.exit_code,
                int(passed),
                result.duration_ms,
                feedback_markdown,
                now_iso,
            ),
        )
    return int(cur.lastrowid)


def complete_workspace_task(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    topic_id: int,
    task_id: int | None,
    code: str,
    stdin_text: str,
    result: ExecutionResult,
    passed: bool,
    iana_timezone: str = "UTC",
) -> dict[str, Any]:
    """Save final attempt, mark linked task completed, sync reminders, badges & certificates."""
    attempt_id = save_code_attempt(
        conn,
        owner_id=owner_id,
        topic_id=topic_id,
        task_id=task_id,
        code=code,
        stdin_text=stdin_text,
        result=result,
        passed=passed,
    )

    newly_awarded = False
    completed_task_id: int | None = None
    if task_id is not None:
        updated_task = set_task_status(
            conn,
            owner_id=owner_id,
            task_id=task_id,
            status="completed",
        )
        completed_task_id = int(updated_task["id"])
        sync_reminders_for_user(conn, owner_id=owner_id)
        newly_awarded = award_syllabus_badge_if_complete(
            conn,
            learner_id=owner_id,
            syllabus_id=int(updated_task["syllabus_id"]),
        )

    return {
        "attempt_id": attempt_id,
        "completed_task_id": completed_task_id,
        "newly_awarded_badge": newly_awarded,
    }
