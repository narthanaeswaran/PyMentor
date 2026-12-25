"""In-app and scheduled reminder syncing, deduplication, opt-out, and retry backoff."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
import sqlite3
from typing import Any

from backend.models.connection import transaction

DEFAULT_MAX_ATTEMPTS = 3
BASE_RETRY_MINUTES = 5


def build_dedupe_key(
    *,
    owner_id: int,
    task_id: int,
    due_at_utc: str,
    channel: str,
) -> str:
    """Create a deterministic unique key preventing duplicate reminder sends."""
    return f"user:{owner_id}:task:{task_id}:due:{due_at_utc}:ch:{channel}"


def _parse_utc(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def sync_reminders_for_user(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    now_utc: datetime | None = None,
) -> int:
    """Synchronize reminder rows with the user's tasks and opt-in preferences.

    Returns the number of newly scheduled reminder rows.
    """
    user = conn.execute("SELECT * FROM users WHERE id = ?", (owner_id,)).fetchone()
    if user is None:
        raise ValueError(f"User #{owner_id} not found.")

    ref_utc = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    now_iso = ref_utc.isoformat()

    with transaction(conn):
        if not int(user["reminders_opt_in"]):
            conn.execute(
                """
                UPDATE reminders
                SET status = 'cancelled'
                WHERE owner_id = ? AND status IN ('pending', 'failed')
                """,
                (owner_id,),
            )
            return 0

        # Cancel reminders whose task is no longer pending.
        conn.execute(
            """
            UPDATE reminders
            SET status = 'cancelled'
            WHERE owner_id = ?
              AND status IN ('pending', 'failed')
              AND task_id IN (
                  SELECT id FROM tasks WHERE owner_id = ? AND status != 'pending'
              )
            """,
            (owner_id, owner_id),
        )

        lead_minutes = max(0, int(user["reminder_lead_minutes"]))
        channel = str(user["reminder_channel"] or "in_app")
        pending_tasks = conn.execute(
            """
            SELECT id, due_at_utc FROM tasks
            WHERE owner_id = ? AND status = 'pending'
            """,
            (owner_id,),
        ).fetchall()

        inserted = 0
        for task in pending_tasks:
            task_id = int(task["id"])
            due_at_utc = str(task["due_at_utc"])
            dedupe_key = build_dedupe_key(
                owner_id=owner_id,
                task_id=task_id,
                due_at_utc=due_at_utc,
                channel=channel,
            )
            # Cancel stale pending reminders for the same task when due date or channel changed.
            conn.execute(
                """
                UPDATE reminders
                SET status = 'cancelled'
                WHERE owner_id = ?
                  AND task_id = ?
                  AND status IN ('pending', 'failed')
                  AND dedupe_key != ?
                """,
                (owner_id, task_id, dedupe_key),
            )

            remind_dt = _parse_utc(due_at_utc) - timedelta(minutes=lead_minutes)
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO reminders (
                    owner_id, task_id, due_at_utc, remind_at_utc,
                    channel, status, attempt_count, dedupe_key, created_at_utc
                ) VALUES (?, ?, ?, ?, ?, 'pending', 0, ?, ?)
                """,
                (
                    owner_id,
                    task_id,
                    due_at_utc,
                    remind_dt.isoformat(),
                    channel,
                    dedupe_key,
                    now_iso,
                ),
            )
            inserted += cur.rowcount

    return inserted


def get_due_in_app_reminders(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    now_utc: datetime | None = None,
) -> list[dict[str, Any]]:
    """Sync and return due in-app reminders for display on page load."""
    ref_utc = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    sync_reminders_for_user(conn, owner_id=owner_id, now_utc=ref_utc)

    user = conn.execute(
        "SELECT reminders_opt_in FROM users WHERE id = ?",
        (owner_id,),
    ).fetchone()
    if user is None or not int(user["reminders_opt_in"]):
        return []

    rows = conn.execute(
        """
        SELECT
            r.*,
            t.title AS task_title,
            tp.title AS topic_title
        FROM reminders r
        JOIN tasks t ON t.id = r.task_id
        JOIN topics tp ON tp.id = t.topic_id
        WHERE r.owner_id = ?
          AND r.channel = 'in_app'
          AND r.status = 'pending'
          AND r.remind_at_utc <= ?
          AND t.status = 'pending'
        ORDER BY r.due_at_utc ASC, r.id ASC
        """,
        (owner_id, ref_utc.isoformat()),
    ).fetchall()
    return [dict(r) for r in rows]


def dismiss_in_app_reminder(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    reminder_id: int,
    now_utc: datetime | None = None,
) -> bool:
    """Mark an in-app reminder as acknowledged ('sent') so it won't reappear."""
    ref_iso = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
    with transaction(conn):
        cur = conn.execute(
            """
            UPDATE reminders
            SET status = 'sent', sent_at_utc = ?, last_error = NULL
            WHERE id = ? AND owner_id = ? AND status = 'pending'
            """,
            (ref_iso, reminder_id, owner_id),
        )
    return cur.rowcount > 0


def list_user_reminders(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
) -> list[dict[str, Any]]:
    """List reminder records for one learner (for transparency/debugging)."""
    rows = conn.execute(
        """
        SELECT r.*, t.title AS task_title
        FROM reminders r
        JOIN tasks t ON t.id = r.task_id
        WHERE r.owner_id = ?
        ORDER BY r.remind_at_utc DESC, r.id DESC
        """,
        (owner_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def process_due_reminders(
    conn: sqlite3.Connection,
    *,
    sender: Callable[[dict[str, Any]], None],
    now_utc: datetime | None = None,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    base_retry_minutes: int = BASE_RETRY_MINUTES,
) -> dict[str, int]:
    """Process due scheduled reminders with deduplication, opt-out guard, and backoff.

    Designed to run from an external scheduled job (`jobs/send_reminders.py`),
    never inside a Streamlit rerun loop.
    """
    ref_utc = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    ref_iso = ref_utc.isoformat()

    users = conn.execute("SELECT id FROM users").fetchall()
    for user in users:
        sync_reminders_for_user(conn, owner_id=int(user["id"]), now_utc=ref_utc)

    candidates = conn.execute(
        """
        SELECT
            r.*,
            u.reminders_opt_in,
            u.email,
            u.display_name,
            u.iana_timezone,
            t.title AS task_title,
            t.status AS task_status
        FROM reminders r
        JOIN users u ON u.id = r.owner_id
        JOIN tasks t ON t.id = r.task_id
        WHERE r.status IN ('pending', 'failed')
          AND r.attempt_count < ?
          AND r.remind_at_utc <= ?
          AND (r.next_retry_utc IS NULL OR r.next_retry_utc <= ?)
        ORDER BY r.remind_at_utc ASC, r.id ASC
        """,
        (max_attempts, ref_iso, ref_iso),
    ).fetchall()

    stats = {"sent": 0, "failed": 0, "cancelled": 0}
    for row in candidates:
        item = dict(row)
        rem_id = int(item["id"])

        if not int(item["reminders_opt_in"]) or item["task_status"] != "pending":
            with transaction(conn):
                conn.execute(
                    "UPDATE reminders SET status = 'cancelled' WHERE id = ?",
                    (rem_id,),
                )
            stats["cancelled"] += 1
            continue

        try:
            sender(item)
        except Exception as exc:
            next_attempt = int(item["attempt_count"]) + 1
            backoff_mins = base_retry_minutes * (2 ** (next_attempt - 1))
            retry_at = (ref_utc + timedelta(minutes=backoff_mins)).isoformat()
            with transaction(conn):
                conn.execute(
                    """
                    UPDATE reminders
                    SET status = 'failed',
                        attempt_count = ?,
                        next_retry_utc = ?,
                        last_error = ?
                    WHERE id = ?
                    """,
                    (next_attempt, retry_at, str(exc)[:500], rem_id),
                )
            stats["failed"] += 1
        else:
            with transaction(conn):
                conn.execute(
                    """
                    UPDATE reminders
                    SET status = 'sent',
                        attempt_count = attempt_count + 1,
                        sent_at_utc = ?,
                        next_retry_utc = NULL,
                        last_error = NULL
                    WHERE id = ?
                    """,
                    (ref_iso, rem_id),
                )
            stats["sent"] += 1

    return stats
