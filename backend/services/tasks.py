"""Timezone-aware task generation, calendar bucketing, completion, and rescheduling."""

from __future__ import annotations

from datetime import date, datetime, time as dt_time, timedelta, timezone
import sqlite3
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from backend.models.connection import transaction
from backend.models.queries import utc_now_iso

VALID_TASK_STATUSES = frozenset({"pending", "completed", "skipped"})


def validate_timezone(iana_timezone: str) -> ZoneInfo:
    """Validate and return a ZoneInfo object for an IANA timezone name."""
    try:
        return ZoneInfo(iana_timezone)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Unknown IANA timezone: '{iana_timezone}'.") from exc


def local_date_hour_to_utc_iso(
    local_day: date,
    iana_timezone: str,
    local_hour: int = 19,
) -> str:
    """Convert a local calendar date and hour in the learner's timezone to UTC ISO-8601."""
    if not 0 <= local_hour <= 23:
        raise ValueError("local_hour must be between 0 and 23.")
    tz = validate_timezone(iana_timezone)
    local_dt = datetime.combine(local_day, dt_time(hour=local_hour, minute=0), tzinfo=tz)
    return local_dt.astimezone(timezone.utc).isoformat()


def generate_tasks_for_approved_syllabus(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    syllabus_id: int,
    start_date: date,
    iana_timezone: str,
    study_hour: int = 19,
) -> list[dict[str, Any]]:
    """Idempotently generate dated tasks for any topic in an approved syllabus lacking tasks."""
    validate_timezone(iana_timezone)
    syl = conn.execute(
        """
        SELECT * FROM syllabuses
        WHERE id = ? AND owner_id = ? AND status = 'approved'
        """,
        (syllabus_id, owner_id),
    ).fetchone()
    if syl is None:
        raise ValueError(f"Approved syllabus #{syllabus_id} not found for this learner.")

    topics = conn.execute(
        """
        SELECT * FROM topics
        WHERE syllabus_id = ? AND owner_id = ?
        ORDER BY order_index ASC, id ASC
        """,
        (syllabus_id, owner_id),
    ).fetchall()

    existing_topic_ids = {
        int(row["topic_id"])
        for row in conn.execute(
            """
            SELECT DISTINCT topic_id FROM tasks
            WHERE owner_id = ? AND syllabus_id = ?
            """,
            (owner_id, syllabus_id),
        ).fetchall()
    }

    hours_per_week = max(0.5, float(syl["hours_per_week"]))
    sessions_per_week = max(2, min(7, round(hours_per_week)))
    day_step = max(1, round(7 / sessions_per_week))

    # Continue scheduling after the latest existing task date if some tasks already exist.
    tz = validate_timezone(iana_timezone)
    latest_row = conn.execute(
        """
        SELECT MAX(due_at_utc) AS max_due FROM tasks
        WHERE owner_id = ? AND syllabus_id = ?
        """,
        (owner_id, syllabus_id),
    ).fetchone()
    if latest_row and latest_row["max_due"]:
        latest_local = datetime.fromisoformat(latest_row["max_due"]).astimezone(tz).date()
        next_day = max(start_date, latest_local + timedelta(days=day_step))
    else:
        next_day = start_date

    created_ids: list[int] = []
    now_iso = utc_now_iso()
    with transaction(conn):
        for topic in topics:
            topic_id = int(topic["id"])
            if topic_id in existing_topic_ids:
                continue
            due_utc = local_date_hour_to_utc_iso(
                next_day, iana_timezone, local_hour=study_hour
            )
            cur = conn.execute(
                """
                INSERT INTO tasks (
                    owner_id, syllabus_id, topic_id, title,
                    due_at_utc, status, source, created_at_utc
                ) VALUES (?, ?, ?, ?, ?, 'pending', 'syllabus', ?)
                """,
                (
                    owner_id,
                    syllabus_id,
                    topic_id,
                    f"Study & practice: {topic['title']}",
                    due_utc,
                    now_iso,
                ),
            )
            created_ids.append(int(cur.lastrowid))
            next_day = next_day + timedelta(days=day_step)

    if not created_ids:
        return []
    placeholders = ",".join("?" for _ in created_ids)
    rows = conn.execute(
        f"SELECT * FROM tasks WHERE id IN ({placeholders}) ORDER BY due_at_utc ASC",
        tuple(created_ids),
    ).fetchall()
    return [dict(r) for r in rows]


def _enrich_task_row(row: sqlite3.Row, tz: ZoneInfo) -> dict[str, Any]:
    item = dict(row)
    due_utc = datetime.fromisoformat(item["due_at_utc"])
    if due_utc.tzinfo is None:
        due_utc = due_utc.replace(tzinfo=timezone.utc)
    local_due = due_utc.astimezone(tz)
    item["local_due_dt"] = local_due
    item["local_due_date"] = local_due.date()
    return item


def list_tasks_by_bucket(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    iana_timezone: str,
    now_utc: datetime | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Return owner tasks grouped into overdue, today, upcoming, and completed buckets."""
    tz = validate_timezone(iana_timezone)
    ref_utc = now_utc or datetime.now(timezone.utc)
    if ref_utc.tzinfo is None:
        ref_utc = ref_utc.replace(tzinfo=timezone.utc)
    local_today = ref_utc.astimezone(tz).date()

    rows = conn.execute(
        """
        SELECT
            t.*,
            tp.title AS topic_title,
            s.title AS syllabus_title
        FROM tasks t
        JOIN topics tp ON tp.id = t.topic_id
        JOIN syllabuses s ON s.id = t.syllabus_id
        WHERE t.owner_id = ?
        ORDER BY t.due_at_utc ASC, t.id ASC
        """,
        (owner_id,),
    ).fetchall()

    buckets: dict[str, list[dict[str, Any]]] = {
        "overdue": [],
        "today": [],
        "upcoming": [],
        "completed": [],
    }
    for row in rows:
        item = _enrich_task_row(row, tz)
        if item["status"] == "completed":
            buckets["completed"].append(item)
        elif item["status"] == "skipped":
            continue
        elif item["local_due_date"] < local_today:
            buckets["overdue"].append(item)
        elif item["local_due_date"] == local_today:
            buckets["today"].append(item)
        else:
            buckets["upcoming"].append(item)

    buckets["completed"].sort(
        key=lambda x: x.get("completed_at_utc") or x["due_at_utc"],
        reverse=True,
    )
    return buckets


def reschedule_task(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    task_id: int,
    new_local_date: date,
    iana_timezone: str,
    study_hour: int = 19,
) -> dict[str, Any]:
    """Move an owner-scoped task to a new local calendar date (stored in UTC)."""
    due_utc = local_date_hour_to_utc_iso(
        new_local_date, iana_timezone, local_hour=study_hour
    )
    with transaction(conn):
        cur = conn.execute(
            """
            UPDATE tasks
            SET due_at_utc = ?,
                status = CASE WHEN status = 'skipped' THEN 'pending' ELSE status END
            WHERE id = ? AND owner_id = ?
            """,
            (due_utc, task_id, owner_id),
        )
        if cur.rowcount == 0:
            raise ValueError(f"Task #{task_id} not found for this learner.")

    row = conn.execute(
        "SELECT * FROM tasks WHERE id = ? AND owner_id = ?",
        (task_id, owner_id),
    ).fetchone()
    return dict(row)


def set_task_status(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    task_id: int,
    status: str,
) -> dict[str, Any]:
    """Update a task's status ('pending', 'completed', or 'skipped') with owner scoping."""
    if status not in VALID_TASK_STATUSES:
        raise ValueError(f"Invalid task status '{status}'.")

    completed_at = utc_now_iso() if status == "completed" else None
    with transaction(conn):
        cur = conn.execute(
            """
            UPDATE tasks
            SET status = ?, completed_at_utc = ?
            WHERE id = ? AND owner_id = ?
            """,
            (status, completed_at, task_id, owner_id),
        )
        if cur.rowcount == 0:
            raise ValueError(f"Task #{task_id} not found for this learner.")

    row = conn.execute(
        "SELECT * FROM tasks WHERE id = ? AND owner_id = ?",
        (task_id, owner_id),
    ).fetchone()
    return dict(row)
