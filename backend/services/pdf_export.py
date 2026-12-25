"""Ink-friendly A4 portrait approved syllabus PDF export service using fpdf2."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
import re
import sqlite3
from typing import Any
from zoneinfo import ZoneInfo

from fpdf import FPDF

from backend.models.connection import transaction
from backend.models.queries import get_syllabus_details, list_user_syllabuses


class MissingStudyHoursError(ValueError):
    """Raised when one or more topics lack valid estimated study hours."""

    def __init__(self, missing_topics: list[dict[str, Any]]) -> None:
        self.missing_topics = missing_topics
        titles = ", ".join(str(t["title"]) for t in missing_topics)
        super().__init__(
            f"Please enter estimated study hours for: {titles}"
        )


def _safe_pdf_text(value: object) -> str:
    """Normalize punctuation and strip unsupported glyphs for core PDF fonts."""
    text = str(value or "")
    replacements = {
        "\u2014": "-",
        "\u2013": "-",
        "\u2022": "*",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2192": "->",
        "\u00a0": " ",
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    return text.encode("latin-1", errors="replace").decode("latin-1")


def _format_duration_minutes(total_minutes: float) -> str:
    """Format exact study minutes cleanly (e.g. '45 min', '1 hr 15 min', '2 hrs')."""
    mins = round(total_minutes)
    if mins < 60:
        return f"{mins} min"
    hours, rem = divmod(mins, 60)
    hr_unit = "hr" if hours == 1 else "hrs"
    if rem == 0:
        return f"{hours} {hr_unit}"
    return f"{hours} {hr_unit} {rem} min"


def find_topics_missing_hours(details: dict[str, Any]) -> list[dict[str, Any]]:
    """Return topics whose estimated_minutes is missing or <= 0."""
    missing: list[dict[str, Any]] = []
    for topic in details.get("topics", []):
        mins = topic.get("estimated_minutes")
        if mins is None or int(mins) <= 0:
            missing.append(topic)
    return missing


def update_topic_estimated_minutes(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    topic_id: int,
    estimated_minutes: int,
) -> None:
    """Save learner-entered estimated study minutes for an owner-scoped topic."""
    if estimated_minutes <= 0:
        raise ValueError("Estimated study minutes must be greater than 0.")
    with transaction(conn):
        cur = conn.execute(
            """
            UPDATE topics
            SET estimated_minutes = ?
            WHERE id = ? AND owner_id = ?
            """,
            (int(estimated_minutes), int(topic_id), int(owner_id)),
        )
        if cur.rowcount == 0:
            raise ValueError(f"Topic #{topic_id} not found for this learner.")


def _slugify_filename(title: str, version: int) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", title).strip("_").lower() or "pymentor_syllabus"
    return f"{slug}_v{version}.pdf"


def compute_syllabus_schedule_metrics(
    details: dict[str, Any],
    *,
    iana_timezone: str,
) -> dict[str, Any]:
    """Group approved syllabus tasks chronologically into one row per scheduled day."""
    if details.get("status") != "approved":
        raise ValueError("Only approved syllabuses can be exported to PDF.")

    missing = find_topics_missing_hours(details)
    if missing:
        raise MissingStudyHoursError(missing)

    tz = ZoneInfo(iana_timezone)
    topics_by_id = {int(t["id"]): t for t in details.get("topics", [])}
    tasks = sorted(
        list(details.get("tasks", [])),
        key=lambda t: (t["due_at_utc"], int(t["id"])),
    )

    task_count_by_topic: dict[int, int] = defaultdict(int)
    for task in tasks:
        task_count_by_topic[int(task["topic_id"])] += 1

    tasks_by_day: dict[date, list[dict[str, Any]]] = defaultdict(list)
    covered_topics: set[int] = set()
    for task in tasks:
        covered_topics.add(int(task["topic_id"]))
        local_day = datetime.fromisoformat(task["due_at_utc"]).astimezone(tz).date()
        tasks_by_day[local_day].append(task)

    sorted_days = sorted(tasks_by_day.keys())
    start_date = sorted_days[0] if sorted_days else None
    end_date = sorted_days[-1] if sorted_days else None

    rows: list[dict[str, Any]] = []
    weekly_hours: dict[str, float] = defaultdict(float)
    daily_hours: dict[str, float] = defaultdict(float)

    for day_idx, local_day in enumerate(sorted_days, start=1):
        day_tasks = tasks_by_day[local_day]
        day_topics: list[str] = []
        day_task_titles: list[str] = []
        day_minutes = 0.0

        for task in day_tasks:
            topic_id = int(task["topic_id"])
            topic = topics_by_id.get(topic_id, {})
            topic_title = str(topic.get("title") or "Topic")
            if topic_title not in day_topics:
                day_topics.append(topic_title)

            task_title = str(task["title"]).strip()
            if task_title:
                day_task_titles.append(task_title)

            topic_mins = float(topic.get("estimated_minutes", 0))
            count_for_topic = max(1, task_count_by_topic[topic_id])
            day_minutes += topic_mins / count_for_topic

        day_hours = day_minutes / 60.0
        week_num = ((local_day - start_date).days // 7) + 1 if start_date else 1
        date_str = local_day.strftime("%Y-%m-%d")
        weekly_hours[f"Week {week_num}"] += day_hours
        daily_hours[date_str] += day_hours

        rows.append(
            {
                "day_date": f"Day {day_idx} ({date_str})",
                "topic": "; ".join(day_topics),
                "estimated_minutes": day_minutes,
                "estimated_time": _format_duration_minutes(day_minutes),
                "assigned_task": "; ".join(day_task_titles),
            }
        )

    for topic in details.get("topics", []):
        topic_id = int(topic["id"])
        if topic_id in covered_topics:
            continue
        topic_mins = float(topic["estimated_minutes"])
        weekly_hours["Unscheduled"] += topic_mins / 60.0
        rows.append(
            {
                "day_date": "Unscheduled",
                "topic": str(topic["title"]),
                "estimated_minutes": topic_mins,
                "estimated_time": _format_duration_minutes(topic_mins),
                "assigned_task": "Topic study & practice",
            }
        )

    total_minutes = sum(float(t["estimated_minutes"]) for t in details.get("topics", []))
    total_hours = total_minutes / 60.0
    return {
        "start_date": start_date.isoformat() if start_date else "Not scheduled",
        "end_date": end_date.isoformat() if end_date else "Not scheduled",
        "total_minutes": round(total_minutes),
        "total_hours": round(total_hours, 2),
        "total_time_label": _format_duration_minutes(total_minutes),
        "weekly_totals": [(wk, round(hrs, 2)) for wk, hrs in weekly_hours.items()],
        "daily_totals": [(dy, round(hrs, 2)) for dy, hrs in daily_hours.items()],
        "rows": rows,
    }


def build_syllabus_pdf_bytes(
    details: dict[str, Any],
    *,
    iana_timezone: str,
) -> bytes:
    """Render an approved syllabus into a simple, ink-friendly A4 reference sheet (no table)."""
    metrics = compute_syllabus_schedule_metrics(details, iana_timezone=iana_timezone)
    tz = ZoneInfo(iana_timezone)

    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_margins(left=14, top=14, right=14)
    pdf.set_auto_page_break(auto=True, margin=14)
    pdf.add_page()

    # Pure white background, black text, subtle grey divider lines only
    pdf.set_fill_color(255, 255, 255)
    pdf.set_text_color(0, 0, 0)
    pdf.set_draw_color(200, 200, 200)
    pdf.set_line_width(0.25)

    # Syllabus details header
    pdf.set_font("Helvetica", "B", 14)
    pdf.multi_cell(
        0,
        7,
        _safe_pdf_text(f"{details['title']} (v{details['version']})"),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.ln(1)

    pdf.set_font("Helvetica", "", 9.5)
    meta_line = (
        f"Dates: {metrics['start_date']} to {metrics['end_date']}  |  "
        f"Total Study Time: {metrics['total_time_label']}  |  "
        f"Pace: {details.get('hours_per_week', '')} hrs/wk  |  "
        f"Timezone: {iana_timezone}"
    )
    pdf.multi_cell(0, 5, _safe_pdf_text(meta_line), new_x="LMARGIN", new_y="NEXT")

    goal_text = str(details.get("goal_summary") or "").strip()
    if goal_text:
        pdf.set_font("Helvetica", "", 9.5)
        pdf.multi_cell(0, 5, _safe_pdf_text(f"Goal: {goal_text}"), new_x="LMARGIN", new_y="NEXT")

    pdf.ln(2)
    y_rule = pdf.get_y()
    pdf.line(14, y_rule, 196, y_rule)
    pdf.ln(4)

    # Group scheduled tasks by topic_id while keeping chronological order
    tasks = sorted(
        list(details.get("tasks", [])),
        key=lambda t: (t["due_at_utc"], int(t["id"])),
    )
    all_dates = sorted({datetime.fromisoformat(t["due_at_utc"]).astimezone(tz).date() for t in tasks})
    day_number_by_date = {d: idx for idx, d in enumerate(all_dates, start=1)}

    tasks_by_topic: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for task in tasks:
        tasks_by_topic[int(task["topic_id"])].append(task)

    # Print each topic and its tasks cleanly as simple reference text
    for idx, topic in enumerate(details.get("topics", []), start=1):
        topic_id = int(topic["id"])
        est_label = _format_duration_minutes(float(topic["estimated_minutes"]))

        if pdf.get_y() > 260:
            pdf.add_page()

        pdf.set_font("Helvetica", "B", 10.5)
        pdf.multi_cell(
            0,
            5.5,
            _safe_pdf_text(f"{idx}. {topic['title']} ({est_label})"),
            new_x="LMARGIN",
            new_y="NEXT",
        )

        lesson = str(topic.get("lesson_markdown") or "").strip()
        if lesson:
            pdf.set_font("Helvetica", "", 9)
            pdf.set_x(18)
            pdf.multi_cell(0, 4.5, _safe_pdf_text(lesson), new_x="LMARGIN", new_y="NEXT")

        topic_tasks = tasks_by_topic.get(topic_id, [])
        if topic_tasks:
            pdf.set_font("Helvetica", "", 9.5)
            for task in topic_tasks:
                local_day = datetime.fromisoformat(task["due_at_utc"]).astimezone(tz).date()
                day_num = day_number_by_date.get(local_day, 1)
                line = f"- Day {day_num} ({local_day.strftime('%Y-%m-%d')}): {task['title']}"
                pdf.set_x(18)
                pdf.multi_cell(0, 4.8, _safe_pdf_text(line), new_x="LMARGIN", new_y="NEXT")
        else:
            pdf.set_font("Helvetica", "", 9)
            pdf.set_x(18)
            pdf.multi_cell(
                0,
                4.8,
                "- Unscheduled: Topic study & practice",
                new_x="LMARGIN",
                new_y="NEXT",
            )

        pdf.ln(2.5)

    return bytes(pdf.output())


def export_latest_approved_syllabus_pdf(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    iana_timezone: str,
) -> tuple[bytes, str]:
    """Fetch the latest approved syllabus for a learner and export it as PDF bytes."""
    syllabuses = [
        s for s in list_user_syllabuses(conn, owner_id=owner_id) if s["status"] == "approved"
    ]
    if not syllabuses:
        raise ValueError("No approved syllabus found to export. Approve a syllabus first.")

    latest = syllabuses[0]
    details = get_syllabus_details(
        conn,
        syllabus_id=int(latest["id"]),
        owner_id=owner_id,
    )
    if details is None:
        raise ValueError("Could not load approved syllabus details.")

    pdf_bytes = build_syllabus_pdf_bytes(details, iana_timezone=iana_timezone)
    filename = _slugify_filename(str(details["title"]), int(details["version"]))
    return pdf_bytes, filename
