"""Cheerful Credits ledger, milestone badges, supportive advice, and weekly certificates."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
import hashlib
import os
import re
import sqlite3
from typing import Any
from zoneinfo import ZoneInfo

from backend.models.connection import transaction
from backend.models.queries import utc_now_iso

MILESTONE_BADGE_CODE = "cheerful_40_milestone"
MILESTONE_BADGE_TITLE = "Cheerful Learner (40+ Credits)"


@dataclass(frozen=True)
class CreditConfig:
    """Configurable Cheerful Credits amounts and thresholds."""

    starting_credits: int = 30
    show_solution_cost: int = 5
    late_assessment_cost: int = 5
    unique_idea_award: int = 5
    milestone_threshold: int = 40
    support_advice_threshold: int = 30


def get_credit_config() -> CreditConfig:
    """Load credit amounts and thresholds from environment variables or defaults."""

    def _int_env(name: str, default: int) -> int:
        raw = os.getenv(name, "").strip()
        if not raw:
            return default
        try:
            return max(0, int(raw))
        except ValueError:
            return default

    return CreditConfig(
        starting_credits=_int_env("PYMENTOR_STARTING_CREDITS", 30),
        show_solution_cost=_int_env("PYMENTOR_SOLUTION_COST", 5),
        late_assessment_cost=_int_env("PYMENTOR_LATE_ASSESSMENT_COST", 5),
        unique_idea_award=_int_env("PYMENTOR_UNIQUE_IDEA_AWARD", 5),
        milestone_threshold=_int_env("PYMENTOR_CREDIT_MILESTONE_THRESHOLD", 40),
        support_advice_threshold=_int_env("PYMENTOR_CREDIT_ADVICE_THRESHOLD", 30),
    )


def code_fingerprint(code: str) -> str:
    """Return a deterministic short SHA-256 fingerprint of normalized Python code."""
    normalized = "\n".join(line.rstrip() for line in code.strip().splitlines())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def _slugify_idea(idea_key: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", idea_key).strip("-").lower()
    return slug[:48] or "unique-solution"


def _ensure_starting_grant_in_tx(
    conn: sqlite3.Connection,
    *,
    learner_id: int,
    config: CreditConfig,
) -> int:
    """Ensure the one-time starting credits grant exists inside an open transaction."""
    dedupe_key = f"starting_grant:user:{learner_id}"
    exists = conn.execute(
        "SELECT 1 FROM credit_ledger WHERE dedupe_key = ?",
        (dedupe_key,),
    ).fetchone()
    if exists is None:
        now_iso = utc_now_iso()
        conn.execute(
            """
            INSERT OR IGNORE INTO credit_ledger (
                learner_id, event_type, delta, balance_after,
                reason, dedupe_key, created_at_utc
            ) VALUES (?, 'starting_grant', ?, ?, ?, ?, ?)
            """,
            (
                learner_id,
                config.starting_credits,
                config.starting_credits,
                f"Welcome starting Cheerful Credits (+{config.starting_credits})",
                dedupe_key,
                now_iso,
            ),
        )

    row = conn.execute(
        "SELECT COALESCE(SUM(delta), 0) AS bal FROM credit_ledger WHERE learner_id = ?",
        (learner_id,),
    ).fetchone()
    return max(0, int(row["bal"]) if row else 0)


def ensure_starting_credits(
    conn: sqlite3.Connection,
    *,
    learner_id: int,
    config: CreditConfig | None = None,
) -> int:
    """Guarantee a learner receives their starting credits once and return balance."""
    cfg = config or get_credit_config()
    with transaction(conn):
        return _ensure_starting_grant_in_tx(conn, learner_id=learner_id, config=cfg)


def _record_credit_event(
    conn: sqlite3.Connection,
    *,
    learner_id: int,
    event_type: str,
    requested_delta: int,
    reason: str,
    dedupe_key: str,
    syllabus_id: int | None = None,
    assessment_id: int | None = None,
    topic_id: int | None = None,
    config: CreditConfig | None = None,
) -> dict[str, Any]:
    """Atomically record a deduplicated credit event, clamping balance >= 0."""
    cfg = config or get_credit_config()
    now_iso = utc_now_iso()

    with transaction(conn):
        current_balance = _ensure_starting_grant_in_tx(
            conn, learner_id=learner_id, config=cfg
        )
        existing = conn.execute(
            "SELECT delta, balance_after FROM credit_ledger WHERE dedupe_key = ?",
            (dedupe_key,),
        ).fetchone()
        if existing is not None:
            return {
                "applied": False,
                "delta": 0,
                "balance": current_balance,
                "milestone_awarded": False,
                "reason": reason,
            }

        new_balance = max(0, current_balance + int(requested_delta))
        actual_delta = new_balance - current_balance

        conn.execute(
            """
            INSERT INTO credit_ledger (
                learner_id, syllabus_id, assessment_id, topic_id,
                event_type, delta, balance_after, reason, dedupe_key, created_at_utc
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                learner_id,
                syllabus_id,
                assessment_id,
                topic_id,
                event_type,
                actual_delta,
                new_balance,
                reason,
                dedupe_key,
                now_iso,
            ),
        )

        milestone_awarded = False
        if new_balance >= cfg.milestone_threshold:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO milestone_badges (
                    learner_id, badge_code, title, awarded_at_utc
                ) VALUES (?, ?, ?, ?)
                """,
                (learner_id, MILESTONE_BADGE_CODE, MILESTONE_BADGE_TITLE, now_iso),
            )
            milestone_awarded = cur.rowcount > 0

    return {
        "applied": True,
        "delta": actual_delta,
        "balance": new_balance,
        "milestone_awarded": milestone_awarded,
        "reason": reason,
    }


def deduct_for_show_solution(
    conn: sqlite3.Connection,
    *,
    learner_id: int,
    topic_id: int,
    topic_title: str,
    code: str,
    config: CreditConfig | None = None,
) -> dict[str, Any]:
    """Deduct Show Solution cost once per distinct attempt without blocking at zero."""
    cfg = config or get_credit_config()
    fp = code_fingerprint(code)
    dedupe_key = f"show_solution:user:{learner_id}:topic:{topic_id}:attempt:{fp}"
    return _record_credit_event(
        conn,
        learner_id=learner_id,
        topic_id=topic_id,
        event_type="show_solution",
        requested_delta=-cfg.show_solution_cost,
        reason=f"Viewed full solution for '{topic_title}'",
        dedupe_key=dedupe_key,
        config=cfg,
    )


def deduct_for_late_assessment(
    conn: sqlite3.Connection,
    *,
    learner_id: int,
    syllabus_id: int,
    assessment_id: int,
    week_number: int,
    config: CreditConfig | None = None,
) -> dict[str, Any]:
    """Deduct late submission cost once per weekly assessment."""
    cfg = config or get_credit_config()
    dedupe_key = f"late_assessment:user:{learner_id}:assessment:{assessment_id}"
    return _record_credit_event(
        conn,
        learner_id=learner_id,
        syllabus_id=syllabus_id,
        assessment_id=assessment_id,
        event_type="late_assessment",
        requested_delta=-cfg.late_assessment_cost,
        reason=f"Submitted Week {week_number} assessment after scheduled deadline",
        dedupe_key=dedupe_key,
        config=cfg,
    )


def award_for_unique_idea(
    conn: sqlite3.Connection,
    *,
    learner_id: int,
    topic_id: int,
    topic_title: str,
    idea_key: str,
    reason: str,
    config: CreditConfig | None = None,
) -> dict[str, Any]:
    """Award credits once for a genuinely unique Python idea implemented in code."""
    cfg = config or get_credit_config()
    slug = _slugify_idea(idea_key)
    dedupe_key = f"unique_idea:user:{learner_id}:topic:{topic_id}:idea:{slug}"
    clean_reason = reason.strip() or f"Creative Python approach in '{topic_title}'"
    return _record_credit_event(
        conn,
        learner_id=learner_id,
        topic_id=topic_id,
        event_type="unique_idea",
        requested_delta=cfg.unique_idea_award,
        reason=f"Unique idea ({topic_title}): {clean_reason}",
        dedupe_key=dedupe_key,
        config=cfg,
    )


def get_credit_balance(
    conn: sqlite3.Connection,
    *,
    learner_id: int,
    config: CreditConfig | None = None,
) -> int:
    """Return the learner's current non-negative Cheerful Credits balance."""
    return ensure_starting_credits(conn, learner_id=learner_id, config=config)


def list_credit_history(
    conn: sqlite3.Connection,
    *,
    learner_id: int,
    limit: int = 25,
    config: CreditConfig | None = None,
) -> list[dict[str, Any]]:
    """Return recent credit ledger entries for one learner, newest first."""
    ensure_starting_credits(conn, learner_id=learner_id, config=config)
    rows = conn.execute(
        """
        SELECT * FROM credit_ledger
        WHERE learner_id = ?
        ORDER BY id DESC
        LIMIT ?
        """,
        (learner_id, int(limit)),
    ).fetchall()
    return [dict(r) for r in rows]


def list_milestone_badges(
    conn: sqlite3.Connection,
    *,
    learner_id: int,
) -> list[dict[str, Any]]:
    """Return persistent milestone badges earned by a learner."""
    rows = conn.execute(
        """
        SELECT * FROM milestone_badges
        WHERE learner_id = ?
        ORDER BY awarded_at_utc DESC, id DESC
        """,
        (learner_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def get_supportive_advice(
    conn: sqlite3.Connection,
    *,
    learner_id: int,
    config: CreditConfig | None = None,
) -> list[str]:
    """Generate supportive, specific learning advice when balance is below threshold."""
    cfg = config or get_credit_config()
    balance = get_credit_balance(conn, learner_id=learner_id, config=cfg)
    if balance >= cfg.support_advice_threshold:
        return []

    advice: list[str] = []

    weak_rows = conn.execute(
        """
        SELECT topic_title, COUNT(*) AS misses
        FROM answers
        WHERE owner_id = ? AND is_correct = 0 AND topic_title != ''
        GROUP BY topic_title
        ORDER BY misses DESC
        LIMIT 2
        """,
        (learner_id,),
    ).fetchall()
    for row in weak_rows:
        advice.append(
            f"Revisit '{row['topic_title']}' — reviewing the lesson notes and running small "
            "examples in Coding Workspace can boost your confidence here."
        )

    sol_rows = conn.execute(
        """
        SELECT tp.title AS topic_title, COUNT(*) AS uses
        FROM credit_ledger cl
        JOIN topics tp ON tp.id = cl.topic_id
        WHERE cl.learner_id = ? AND cl.event_type = 'show_solution'
        GROUP BY tp.id, tp.title
        ORDER BY uses DESC
        LIMIT 2
        """,
        (learner_id,),
    ).fetchall()
    for row in sol_rows:
        advice.append(
            f"On '{row['topic_title']}', try testing small inputs with Run code and using "
            "Get Hint first—you keep full access to every lesson and hint at any balance."
        )

    if not advice:
        advice.append(
            "Take your time with each exercise: test small inputs with Run code, use Get Hint "
            "before revealing solutions, and complete your weekly tasks on schedule."
        )
    return advice


def get_week_task_map(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    syllabus_id: int,
    iana_timezone: str,
) -> dict[int, list[dict[str, Any]]]:
    """Group a syllabus's tasks into Week 1, Week 2, ... relative to earliest local task date."""
    tz = ZoneInfo(iana_timezone)
    rows = conn.execute(
        """
        SELECT t.*, tp.title AS topic_title
        FROM tasks t
        JOIN topics tp ON tp.id = t.topic_id
        WHERE t.owner_id = ? AND t.syllabus_id = ?
        ORDER BY t.due_at_utc ASC, t.id ASC
        """,
        (owner_id, syllabus_id),
    ).fetchall()
    if not rows:
        return {}

    enriched: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        local_dt = datetime.fromisoformat(item["due_at_utc"]).astimezone(tz)
        item["local_due_dt"] = local_dt
        item["local_due_date"] = local_dt.date()
        enriched.append(item)

    start_date = min(item["local_due_date"] for item in enriched)
    by_week: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for item in enriched:
        week_num = ((item["local_due_date"] - start_date).days // 7) + 1
        by_week[week_num].append(item)
    return dict(sorted(by_week.items()))


def issue_weekly_certificate_if_eligible(
    conn: sqlite3.Connection,
    *,
    learner_id: int,
    syllabus_id: int,
    week_number: int,
    iana_timezone: str,
) -> dict[str, Any] | None:
    """Issue a weekly completion certificate once when all required tasks in that week finish.

    Does NOT require a minimum credit balance. Returns the certificate dict if newly issued.
    """
    week_map = get_week_task_map(
        conn,
        owner_id=learner_id,
        syllabus_id=syllabus_id,
        iana_timezone=iana_timezone,
    )
    week_tasks = week_map.get(week_number, [])
    required = [t for t in week_tasks if t["status"] != "skipped"]
    if not required or not all(t["status"] == "completed" for t in required):
        return None

    syl_row = conn.execute(
        "SELECT title FROM syllabuses WHERE id = ? AND owner_id = ?",
        (syllabus_id, learner_id),
    ).fetchone()
    if syl_row is None:
        return None

    cert_title = f"Week {week_number} Completion Certificate — {syl_row['title']}"
    now_iso = utc_now_iso()
    with transaction(conn):
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO weekly_certificates (
                learner_id, syllabus_id, week_number, title, issued_at_utc
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (learner_id, syllabus_id, week_number, cert_title, now_iso),
        )
    if cur.rowcount == 0:
        return None

    row = conn.execute(
        """
        SELECT * FROM weekly_certificates
        WHERE learner_id = ? AND syllabus_id = ? AND week_number = ?
        """,
        (learner_id, syllabus_id, week_number),
    ).fetchone()
    return dict(row) if row else None


def sync_weekly_certificates_for_syllabus(
    conn: sqlite3.Connection,
    *,
    learner_id: int,
    syllabus_id: int,
    iana_timezone: str,
) -> list[dict[str, Any]]:
    """Check all weeks in a syllabus and return any newly issued certificates."""
    week_map = get_week_task_map(
        conn,
        owner_id=learner_id,
        syllabus_id=syllabus_id,
        iana_timezone=iana_timezone,
    )
    newly_issued: list[dict[str, Any]] = []
    for week_num in sorted(week_map.keys()):
        cert = issue_weekly_certificate_if_eligible(
            conn,
            learner_id=learner_id,
            syllabus_id=syllabus_id,
            week_number=week_num,
            iana_timezone=iana_timezone,
        )
        if cert is not None:
            newly_issued.append(cert)
    return newly_issued


def list_weekly_certificates(
    conn: sqlite3.Connection,
    *,
    learner_id: int,
) -> list[dict[str, Any]]:
    """List weekly completion certificates earned by a learner, newest first."""
    rows = conn.execute(
        """
        SELECT wc.*, s.title AS syllabus_title, s.version AS syllabus_version
        FROM weekly_certificates wc
        JOIN syllabuses s ON s.id = wc.syllabus_id
        WHERE wc.learner_id = ? AND s.owner_id = ?
        ORDER BY wc.issued_at_utc DESC, wc.id DESC
        """,
        (learner_id, learner_id),
    ).fetchall()
    return [dict(r) for r in rows]
