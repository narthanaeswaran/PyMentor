"""Schema migrations for the PyMentor SQLite database."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from backend.models.connection import get_connection, transaction

MIGRATIONS: list[tuple[str, str]] = [
    (
        "001_phase1_core",
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            display_name TEXT NOT NULL,
            iana_timezone TEXT NOT NULL DEFAULT 'UTC',
            skill_level TEXT NOT NULL DEFAULT 'Beginner',
            reminders_opt_in INTEGER NOT NULL DEFAULT 1,
            reminder_channel TEXT NOT NULL DEFAULT 'in_app',
            email TEXT,
            created_at_utc TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS syllabuses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            goal_summary TEXT NOT NULL,
            hours_per_week REAL NOT NULL,
            status TEXT NOT NULL DEFAULT 'approved',
            version INTEGER NOT NULL DEFAULT 1,
            approved_at_utc TEXT NOT NULL,
            created_at_utc TEXT NOT NULL,
            FOREIGN KEY (owner_id) REFERENCES users (id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS topics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            syllabus_id INTEGER NOT NULL,
            owner_id INTEGER NOT NULL,
            order_index INTEGER NOT NULL,
            title TEXT NOT NULL,
            lesson_markdown TEXT NOT NULL,
            starter_code TEXT NOT NULL DEFAULT '',
            exercise_prompt TEXT NOT NULL DEFAULT '',
            public_tests_json TEXT NOT NULL DEFAULT '[]',
            hidden_tests_json TEXT NOT NULL DEFAULT '[]',
            estimated_minutes INTEGER NOT NULL DEFAULT 45,
            FOREIGN KEY (syllabus_id) REFERENCES syllabuses (id) ON DELETE CASCADE,
            FOREIGN KEY (owner_id) REFERENCES users (id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id INTEGER NOT NULL,
            syllabus_id INTEGER NOT NULL,
            topic_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            due_at_utc TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            source TEXT NOT NULL DEFAULT 'syllabus',
            completed_at_utc TEXT,
            created_at_utc TEXT NOT NULL,
            FOREIGN KEY (owner_id) REFERENCES users (id) ON DELETE CASCADE,
            FOREIGN KEY (syllabus_id) REFERENCES syllabuses (id) ON DELETE CASCADE,
            FOREIGN KEY (topic_id) REFERENCES topics (id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_syllabuses_owner
            ON syllabuses (owner_id, status);
        CREATE INDEX IF NOT EXISTS idx_topics_owner_syllabus
            ON topics (owner_id, syllabus_id, order_index);
        CREATE INDEX IF NOT EXISTS idx_tasks_owner_due
            ON tasks (owner_id, due_at_utc, status);
        """,
    ),
    (
        "002_phase2_reminders",
        """
        ALTER TABLE users ADD COLUMN reminder_lead_minutes INTEGER NOT NULL DEFAULT 60;
        ALTER TABLE users ADD COLUMN preferred_study_hour INTEGER NOT NULL DEFAULT 19;

        CREATE TABLE IF NOT EXISTS reminders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id INTEGER NOT NULL,
            task_id INTEGER NOT NULL,
            due_at_utc TEXT NOT NULL,
            remind_at_utc TEXT NOT NULL,
            channel TEXT NOT NULL DEFAULT 'in_app',
            status TEXT NOT NULL DEFAULT 'pending',
            attempt_count INTEGER NOT NULL DEFAULT 0,
            next_retry_utc TEXT,
            dedupe_key TEXT NOT NULL UNIQUE,
            last_error TEXT,
            sent_at_utc TEXT,
            created_at_utc TEXT NOT NULL,
            FOREIGN KEY (owner_id) REFERENCES users (id) ON DELETE CASCADE,
            FOREIGN KEY (task_id) REFERENCES tasks (id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_reminders_owner_status
            ON reminders (owner_id, status, remind_at_utc);
        """,
    ),
    (
        "003_phase2b_badges_and_ui",
        """
        ALTER TABLE users ADD COLUMN reduced_motion INTEGER NOT NULL DEFAULT 0;

        CREATE TABLE IF NOT EXISTS badges (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            learner_id INTEGER NOT NULL,
            syllabus_id INTEGER NOT NULL,
            badge_code TEXT NOT NULL,
            title TEXT NOT NULL,
            awarded_at_utc TEXT NOT NULL,
            FOREIGN KEY (learner_id) REFERENCES users (id) ON DELETE CASCADE,
            FOREIGN KEY (syllabus_id) REFERENCES syllabuses (id) ON DELETE CASCADE,
            UNIQUE (learner_id, syllabus_id, badge_code)
        );

        CREATE INDEX IF NOT EXISTS idx_badges_learner
            ON badges (learner_id, awarded_at_utc);
        """,
    ),
    (
        "004_phase3_attempts",
        """
        CREATE TABLE IF NOT EXISTS attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id INTEGER NOT NULL,
            task_id INTEGER,
            topic_id INTEGER NOT NULL,
            code TEXT NOT NULL,
            stdin_text TEXT NOT NULL DEFAULT '',
            stdout_text TEXT NOT NULL DEFAULT '',
            stderr_text TEXT NOT NULL DEFAULT '',
            exit_code INTEGER NOT NULL,
            passed INTEGER NOT NULL DEFAULT 0,
            duration_ms INTEGER NOT NULL DEFAULT 0,
            feedback_markdown TEXT NOT NULL DEFAULT '',
            created_at_utc TEXT NOT NULL,
            FOREIGN KEY (owner_id) REFERENCES users (id) ON DELETE CASCADE,
            FOREIGN KEY (task_id) REFERENCES tasks (id) ON DELETE SET NULL,
            FOREIGN KEY (topic_id) REFERENCES topics (id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_attempts_owner_topic
            ON attempts (owner_id, topic_id, created_at_utc);
        """,
    ),
    (
        "005_phase4_assessments_and_credits",
        """
        CREATE TABLE IF NOT EXISTS assessments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id INTEGER NOT NULL,
            syllabus_id INTEGER NOT NULL,
            week_number INTEGER NOT NULL,
            title TEXT NOT NULL,
            questions_json TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open',
            score_percent REAL,
            submitted_at_utc TEXT,
            created_at_utc TEXT NOT NULL,
            FOREIGN KEY (owner_id) REFERENCES users (id) ON DELETE CASCADE,
            FOREIGN KEY (syllabus_id) REFERENCES syllabuses (id) ON DELETE CASCADE,
            UNIQUE (owner_id, syllabus_id, week_number)
        );

        CREATE TABLE IF NOT EXISTS answers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            assessment_id INTEGER NOT NULL,
            owner_id INTEGER NOT NULL,
            question_index INTEGER NOT NULL,
            topic_title TEXT NOT NULL DEFAULT '',
            user_answer TEXT NOT NULL DEFAULT '',
            is_correct INTEGER NOT NULL DEFAULT 0,
            feedback_text TEXT NOT NULL DEFAULT '',
            FOREIGN KEY (assessment_id) REFERENCES assessments (id) ON DELETE CASCADE,
            FOREIGN KEY (owner_id) REFERENCES users (id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS credit_ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            learner_id INTEGER NOT NULL,
            syllabus_id INTEGER,
            assessment_id INTEGER,
            topic_id INTEGER,
            event_type TEXT NOT NULL,
            delta INTEGER NOT NULL,
            balance_after INTEGER NOT NULL,
            reason TEXT NOT NULL,
            dedupe_key TEXT NOT NULL UNIQUE,
            created_at_utc TEXT NOT NULL,
            FOREIGN KEY (learner_id) REFERENCES users (id) ON DELETE CASCADE,
            FOREIGN KEY (syllabus_id) REFERENCES syllabuses (id) ON DELETE SET NULL,
            FOREIGN KEY (assessment_id) REFERENCES assessments (id) ON DELETE SET NULL,
            FOREIGN KEY (topic_id) REFERENCES topics (id) ON DELETE SET NULL
        );

        CREATE TABLE IF NOT EXISTS milestone_badges (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            learner_id INTEGER NOT NULL,
            badge_code TEXT NOT NULL,
            title TEXT NOT NULL,
            awarded_at_utc TEXT NOT NULL,
            FOREIGN KEY (learner_id) REFERENCES users (id) ON DELETE CASCADE,
            UNIQUE (learner_id, badge_code)
        );

        CREATE TABLE IF NOT EXISTS weekly_certificates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            learner_id INTEGER NOT NULL,
            syllabus_id INTEGER NOT NULL,
            week_number INTEGER NOT NULL,
            title TEXT NOT NULL,
            issued_at_utc TEXT NOT NULL,
            FOREIGN KEY (learner_id) REFERENCES users (id) ON DELETE CASCADE,
            FOREIGN KEY (syllabus_id) REFERENCES syllabuses (id) ON DELETE CASCADE,
            UNIQUE (learner_id, syllabus_id, week_number)
        );

        CREATE INDEX IF NOT EXISTS idx_assessments_owner_week
            ON assessments (owner_id, syllabus_id, week_number);
        CREATE INDEX IF NOT EXISTS idx_credit_ledger_learner
            ON credit_ledger (learner_id, created_at_utc);
        """,
    ),
    (
        "006_phase4_badges_and_course_certs",
        """
        ALTER TABLE syllabuses ADD COLUMN started_at_utc TEXT;

        UPDATE syllabuses
        SET started_at_utc = COALESCE(
            (
                SELECT MIN(due_at_utc)
                FROM tasks
                WHERE tasks.syllabus_id = syllabuses.id
                  AND tasks.source = 'syllabus'
            ),
            approved_at_utc,
            created_at_utc
        )
        WHERE started_at_utc IS NULL;

        CREATE TABLE IF NOT EXISTS weekly_badges (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            learner_id INTEGER NOT NULL,
            syllabus_id INTEGER NOT NULL,
            week_number INTEGER NOT NULL,
            tier_code TEXT NOT NULL,
            tier_label TEXT NOT NULL,
            motivational_quote TEXT NOT NULL,
            credits_at_issue INTEGER NOT NULL,
            learner_full_name TEXT NOT NULL,
            course_name TEXT NOT NULL,
            issuance_id TEXT NOT NULL UNIQUE,
            issued_at_utc TEXT NOT NULL,
            FOREIGN KEY (learner_id) REFERENCES users (id) ON DELETE CASCADE,
            FOREIGN KEY (syllabus_id) REFERENCES syllabuses (id) ON DELETE CASCADE,
            UNIQUE (learner_id, syllabus_id, week_number)
        );

        CREATE TABLE IF NOT EXISTS course_certificates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            learner_id INTEGER NOT NULL,
            syllabus_id INTEGER NOT NULL,
            learner_full_name TEXT NOT NULL,
            course_name TEXT NOT NULL,
            course_start_date TEXT NOT NULL,
            completion_date TEXT NOT NULL,
            credits_at_issue INTEGER NOT NULL,
            issuance_id TEXT NOT NULL UNIQUE,
            issued_at_utc TEXT NOT NULL,
            FOREIGN KEY (learner_id) REFERENCES users (id) ON DELETE CASCADE,
            FOREIGN KEY (syllabus_id) REFERENCES syllabuses (id) ON DELETE CASCADE,
            UNIQUE (learner_id, syllabus_id)
        );

        CREATE INDEX IF NOT EXISTS idx_weekly_badges_learner
            ON weekly_badges (learner_id, syllabus_id, week_number);
        CREATE INDEX IF NOT EXISTS idx_course_certs_learner
            ON course_certificates (learner_id, syllabus_id);
        """,
    ),
    (
        "007_phase5_expansion",
        """
        CREATE TABLE IF NOT EXISTS study_notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id INTEGER NOT NULL,
            syllabus_id INTEGER,
            topic_query TEXT NOT NULL,
            title TEXT NOT NULL,
            notes_markdown TEXT NOT NULL,
            exam_questions_json TEXT NOT NULL DEFAULT '[]',
            citations_json TEXT NOT NULL DEFAULT '[]',
            unverified_claims_json TEXT NOT NULL DEFAULT '[]',
            is_shared INTEGER NOT NULL DEFAULT 0,
            created_at_utc TEXT NOT NULL,
            FOREIGN KEY (owner_id) REFERENCES users (id) ON DELETE CASCADE,
            FOREIGN KEY (syllabus_id) REFERENCES syllabuses (id) ON DELETE SET NULL
        );

        CREATE TABLE IF NOT EXISTS interview_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id INTEGER NOT NULL,
            track TEXT NOT NULL,
            difficulty TEXT NOT NULL,
            max_questions INTEGER NOT NULL DEFAULT 5,
            current_index INTEGER NOT NULL DEFAULT 0,
            questions_json TEXT NOT NULL DEFAULT '[]',
            turns_json TEXT NOT NULL DEFAULT '[]',
            status TEXT NOT NULL DEFAULT 'active',
            summary_markdown TEXT NOT NULL DEFAULT '',
            created_at_utc TEXT NOT NULL,
            completed_at_utc TEXT,
            FOREIGN KEY (owner_id) REFERENCES users (id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS study_groups (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            invite_code TEXT NOT NULL UNIQUE,
            created_at_utc TEXT NOT NULL,
            FOREIGN KEY (owner_id) REFERENCES users (id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS group_memberships (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            group_id INTEGER NOT NULL,
            member_id INTEGER NOT NULL,
            role TEXT NOT NULL DEFAULT 'member',
            joined_at_utc TEXT NOT NULL,
            FOREIGN KEY (group_id) REFERENCES study_groups (id) ON DELETE CASCADE,
            FOREIGN KEY (member_id) REFERENCES users (id) ON DELETE CASCADE,
            UNIQUE (group_id, member_id)
        );

        CREATE TABLE IF NOT EXISTS shared_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            group_id INTEGER NOT NULL,
            sharer_id INTEGER NOT NULL,
            item_type TEXT NOT NULL,
            note_id INTEGER,
            title TEXT NOT NULL,
            content_markdown TEXT NOT NULL,
            opted_in INTEGER NOT NULL DEFAULT 1,
            created_at_utc TEXT NOT NULL,
            FOREIGN KEY (group_id) REFERENCES study_groups (id) ON DELETE CASCADE,
            FOREIGN KEY (sharer_id) REFERENCES users (id) ON DELETE CASCADE,
            FOREIGN KEY (note_id) REFERENCES study_notes (id) ON DELETE SET NULL
        );

        CREATE INDEX IF NOT EXISTS idx_study_notes_owner
            ON study_notes (owner_id, created_at_utc);
        CREATE INDEX IF NOT EXISTS idx_interview_sessions_owner
            ON interview_sessions (owner_id, created_at_utc);
        CREATE INDEX IF NOT EXISTS idx_group_memberships_member
            ON group_memberships (member_id, group_id);
        CREATE INDEX IF NOT EXISTS idx_shared_items_group
            ON shared_items (group_id, created_at_utc);
        """,
    ),
    (
        "008_local_auth",
        """
        ALTER TABLE users ADD COLUMN password_hash TEXT;
        ALTER TABLE users ADD COLUMN auth_provider TEXT NOT NULL DEFAULT 'local';
        CREATE INDEX IF NOT EXISTS idx_users_email_lower
            ON users (LOWER(email));
        """,
    ),
]


def apply_migrations(conn: sqlite3.Connection) -> list[str]:
    """Apply any pending migrations in order and return newly applied IDs."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version TEXT PRIMARY KEY,
            applied_at_utc TEXT NOT NULL
        );
        """
    )
    applied_rows = conn.execute("SELECT version FROM schema_migrations").fetchall()
    applied = {row["version"] for row in applied_rows}
    newly_applied: list[str] = []

    for version, sql in MIGRATIONS:
        if version in applied:
            continue
        with transaction(conn):
            conn.executescript(sql)
            now_utc = datetime.now(timezone.utc).isoformat()
            conn.execute(
                "INSERT INTO schema_migrations (version, applied_at_utc) VALUES (?, ?)",
                (version, now_utc),
            )
        newly_applied.append(version)

    return newly_applied


def init_db(db_path: str | Path | None = None) -> Path:
    """Ensure the SQLite database exists and all migrations are applied."""
    conn = get_connection(db_path)
    try:
        apply_migrations(conn)
        row = conn.execute("PRAGMA database_list;").fetchone()
        return Path(row["file"]) if row and row["file"] else Path()
    finally:
        conn.close()
