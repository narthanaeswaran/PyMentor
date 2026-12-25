"""Owner-scoped SQLite queries for users, syllabuses, topics, and tasks."""

from __future__ import annotations

from datetime import datetime, timezone
import sqlite3
from typing import Any


def utc_now_iso() -> str:
    """Return the current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def get_or_create_user(
    conn: sqlite3.Connection,
    *,
    username: str,
    display_name: str | None = None,
    iana_timezone: str = "UTC",
    skill_level: str = "Beginner",
) -> dict[str, Any]:
    """Fetch an existing user by username or create one if absent."""
    clean_username = username.strip().lower()
    if not clean_username:
        raise ValueError("Username cannot be empty.")

    row = conn.execute(
        "SELECT * FROM users WHERE username = ?",
        (clean_username,),
    ).fetchone()
    if row is not None:
        return dict(row)

    now = utc_now_iso()
    name = (display_name or clean_username).strip()
    cursor = conn.execute(
        """
        INSERT INTO users (
            username, display_name, iana_timezone, skill_level, created_at_utc
        ) VALUES (?, ?, ?, ?, ?)
        """,
        (clean_username, name, iana_timezone, skill_level, now),
    )
    conn.commit()
    created = conn.execute(
        "SELECT * FROM users WHERE id = ?",
        (cursor.lastrowid,),
    ).fetchone()
    return dict(created)


def list_users(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """List all local learner profiles ordered by ID."""
    rows = conn.execute("SELECT * FROM users ORDER BY id ASC").fetchall()
    return [dict(r) for r in rows]


def update_user_preferences(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    iana_timezone: str | None = None,
    skill_level: str | None = None,
    reminders_opt_in: bool | None = None,
    reminder_channel: str | None = None,
    email: str | None = None,
    reminder_lead_minutes: int | None = None,
    preferred_study_hour: int | None = None,
    reduced_motion: bool | None = None,
) -> dict[str, Any]:
    """Update preferences for a specific user."""
    updates: list[str] = []
    params: list[Any] = []
    if iana_timezone is not None:
        updates.append("iana_timezone = ?")
        params.append(iana_timezone)
    if skill_level is not None:
        updates.append("skill_level = ?")
        params.append(skill_level)
    if reminders_opt_in is not None:
        updates.append("reminders_opt_in = ?")
        params.append(int(reminders_opt_in))
    if reminder_channel is not None:
        updates.append("reminder_channel = ?")
        params.append(reminder_channel)
    if email is not None:
        updates.append("email = ?")
        params.append(email.strip() or None)
    if reminder_lead_minutes is not None:
        updates.append("reminder_lead_minutes = ?")
        params.append(int(reminder_lead_minutes))
    if preferred_study_hour is not None:
        updates.append("preferred_study_hour = ?")
        params.append(int(preferred_study_hour))
    if reduced_motion is not None:
        updates.append("reduced_motion = ?")
        params.append(int(reduced_motion))

    if updates:
        params.append(user_id)
        conn.execute(
            f"UPDATE users SET {', '.join(updates)} WHERE id = ?",
            tuple(params),
        )
        conn.commit()

    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        raise ValueError(f"User {user_id} not found.")
    return dict(row)


def list_user_syllabuses(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
) -> list[dict[str, Any]]:
    """Return all syllabuses owned by a learner, newest first."""
    rows = conn.execute(
        """
        SELECT * FROM syllabuses
        WHERE owner_id = ?
        ORDER BY id DESC
        """,
        (owner_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def get_syllabus_details(
    conn: sqlite3.Connection,
    *,
    syllabus_id: int,
    owner_id: int,
) -> dict[str, Any] | None:
    """Fetch one syllabus with its topics and tasks, strictly scoped to owner_id."""
    syl_row = conn.execute(
        "SELECT * FROM syllabuses WHERE id = ? AND owner_id = ?",
        (syllabus_id, owner_id),
    ).fetchone()
    if syl_row is None:
        return None

    topic_rows = conn.execute(
        """
        SELECT * FROM topics
        WHERE syllabus_id = ? AND owner_id = ?
        ORDER BY order_index ASC, id ASC
        """,
        (syllabus_id, owner_id),
    ).fetchall()

    task_rows = conn.execute(
        """
        SELECT * FROM tasks
        WHERE syllabus_id = ? AND owner_id = ?
        ORDER BY due_at_utc ASC, id ASC
        """,
        (syllabus_id, owner_id),
    ).fetchall()

    result = dict(syl_row)
    result["topics"] = [dict(t) for t in topic_rows]
    result["tasks"] = [dict(tk) for tk in task_rows]
    return result
