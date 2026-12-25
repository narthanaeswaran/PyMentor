"""Standalone reminder delivery script (run via OS Task Scheduler / cron, not Streamlit).

Usage:
    .\\.venv\\Scripts\\python.exe jobs\\send_reminders.py

Note: In-app reminders are evaluated cleanly when the learner opens PyMentor.
Off-app email delivery while the computer or app is closed requires configuring
an external email provider and an always-on scheduler/host (not enabled by default).
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.models.connection import get_connection
from backend.models.migrations import init_db
from backend.services.reminders import process_due_reminders


def log_only_sender(reminder: dict[str, object]) -> None:
    """Default local-prototype sender that logs due reminders without external email setup."""
    channel = reminder.get("channel", "in_app")
    if channel == "email":
        raise RuntimeError(
            "External email delivery is not configured yet (requires opt-in SMTP/provider setup)."
        )
    print(
        f"[Reminder #{reminder['id']}] user={reminder['display_name']} "
        f"task={reminder['task_title']} due={reminder['due_at_utc']}"
    )


def main() -> int:
    """Run one reminder check pass against the SQLite database."""
    init_db()
    conn = get_connection()
    try:
        stats = process_due_reminders(
            conn,
            sender=log_only_sender,
            now_utc=datetime.now(timezone.utc),
        )
        print(f"Reminder pass complete: {stats}")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
