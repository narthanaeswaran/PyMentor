"""Dashboard data aggregator reading real saved SQLite progress for a learner."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import sqlite3
from typing import Any
from zoneinfo import ZoneInfo

from backend.models.queries import list_user_syllabuses
from backend.services.assessments import list_syllabus_weeks_summary
from backend.services.credentials import (
    list_course_certificates,
    list_weekly_badges,
)
from backend.services.credits import (
    get_credit_balance,
    get_supportive_advice,
    list_credit_history,
    list_milestone_badges,
)
from backend.services.reminders import get_due_in_app_reminders
from backend.services.rewards import get_syllabus_progress, list_user_badges
from backend.services.tasks import list_tasks_by_bucket


def build_dashboard_summary(
    conn: sqlite3.Connection,
    *,
    user: dict[str, Any],
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Assemble real SQLite metrics, assessments, credits, schedule, and badges for the dashboard."""
    owner_id = int(user["id"])
    tz_name = str(user.get("iana_timezone") or "UTC")
    tz = ZoneInfo(tz_name)
    ref_utc = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    local_today = ref_utc.astimezone(tz).date()

    syllabuses = [
        s for s in list_user_syllabuses(conn, owner_id=owner_id) if s["status"] == "approved"
    ]
    active_syllabus = syllabuses[0] if syllabuses else None

    buckets = list_tasks_by_bucket(
        conn,
        owner_id=owner_id,
        iana_timezone=tz_name,
        now_utc=ref_utc,
    )
    due_reminders = get_due_in_app_reminders(
        conn,
        owner_id=owner_id,
        now_utc=ref_utc,
    )
    badges = list_user_badges(conn, learner_id=owner_id)
    milestone_badges = list_milestone_badges(conn, learner_id=owner_id)

    credits_total = get_credit_balance(conn, learner_id=owner_id)
    credit_history = list_credit_history(conn, learner_id=owner_id, limit=12)
    supportive_advice = get_supportive_advice(conn, learner_id=owner_id)

    assessment_summary: dict[str, Any] = {
        "next_week": None,
        "latest_submitted": None,
        "latest_score": 0,
        "weeks": [],
    }

    if active_syllabus is not None:
        syl_id = int(active_syllabus["id"])
        progress = get_syllabus_progress(
            conn,
            owner_id=owner_id,
            syllabus_id=syl_id,
        )
        weeks = list_syllabus_weeks_summary(
            conn,
            owner_id=owner_id,
            syllabus_id=syl_id,
            iana_timezone=tz_name,
        )
        submitted_weeks = [
            w for w in weeks if w["assessment"] and w["assessment"]["status"] == "submitted"
        ]
        next_weeks = [
            w for w in weeks if not w["assessment"] or w["assessment"]["status"] != "submitted"
        ]
        latest_sub = submitted_weeks[-1]["assessment"] if submitted_weeks else None
        assessment_summary = {
            "next_week": next_weeks[0] if next_weeks else (weeks[-1] if weeks else None),
            "latest_submitted": latest_sub,
            "latest_score": round(float(latest_sub["score_percent"])) if latest_sub and latest_sub.get("score_percent") is not None else 0,
            "weeks": weeks,
        }
    else:
        progress = {
            "syllabus_id": None,
            "completed_tasks": 0,
            "total_tasks": 0,
            "remaining_tasks": 0,
            "percent": 0,
            "topics": [],
        }

    weekly_badges = list_weekly_badges(conn, learner_id=owner_id)
    course_certificates = list_course_certificates(conn, learner_id=owner_id)

    # Weekly pace: tasks whose local due date falls in the learner's current Mon..Sun week.
    week_start = local_today - timedelta(days=local_today.weekday())
    week_end = week_start + timedelta(days=6)
    all_tasks = [
        *buckets["overdue"],
        *buckets["today"],
        *buckets["upcoming"],
        *buckets["completed"],
    ]
    week_tasks = [
        t for t in all_tasks if week_start <= t["local_due_date"] <= week_end
    ]
    week_completed = sum(1 for t in week_tasks if t["status"] == "completed")
    week_total = len(week_tasks)
    week_percent = round((week_completed / week_total) * 100) if week_total > 0 else 0

    pending_chronological = sorted(
        [*buckets["overdue"], *buckets["today"], *buckets["upcoming"]],
        key=lambda t: t["due_at_utc"],
    )
    next_sessions = pending_chronological[:3]

    scheduled_dates_in_month: set[date] = {
        t["local_due_date"]
        for t in [*buckets["overdue"], *buckets["today"], *buckets["upcoming"]]
        if t["local_due_date"].year == local_today.year
        and t["local_due_date"].month == local_today.month
    }

    return {
        "user": user,
        "local_today": local_today,
        "active_syllabus": active_syllabus,
        "progress": progress,
        "week_progress": {
            "completed": week_completed,
            "total": week_total,
            "percent": week_percent,
        },
        "buckets": buckets,
        "due_reminders": due_reminders,
        "next_sessions": next_sessions,
        "scheduled_dates_in_month": scheduled_dates_in_month,
        "badges": badges,
        "milestone_badges": milestone_badges,
        "weekly_badges": weekly_badges,
        "course_certificates": course_certificates,
        "credits_total": credits_total,
        "credit_history": credit_history,
        "supportive_advice": supportive_advice,
        "assessment_summary": assessment_summary,
    }
