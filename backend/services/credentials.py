"""Credit-tiered weekly badges, 1-month course completion certificates, and PDF/preview renderers."""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, datetime, timezone
import html
import math
import sqlite3
from typing import Any
import uuid
from zoneinfo import ZoneInfo

from fpdf import FPDF

from backend.models.connection import transaction
from backend.models.queries import utc_now_iso
from backend.services.credits import CreditConfig, get_credit_balance, get_credit_config, get_week_task_map


@dataclass(frozen=True)
class BadgeTier:
    """Credit-tier visual and motivational specification adapted from reference templates."""

    tier_code: str
    tier_label: str
    credit_band: str
    headline: str
    motivational_quote: str
    primary_hex: str
    secondary_hex: str
    surface_hex: str
    ink_hex: str


BADGE_TIER_HIGH = BadgeTier(
    tier_code="high_achievement",
    tier_label="High-Achievement Badge",
    credit_band="40+ credits",
    headline="Don't Give Up",
    motivational_quote="Your hard work today will become your success tomorrow.",
    primary_hex="#102A52",
    secondary_hex="#D4AF37",
    surface_hex="#FDF8EB",
    ink_hex="#4A3728",
)

BADGE_TIER_STEADY = BadgeTier(
    tier_code="steady_progress",
    tier_label="Steady-Progress Badge",
    credit_band="30-39 credits",
    headline="Keep Going",
    motivational_quote="Nothing is impossible. Even the word says 'I'm Possible'.",
    primary_hex="#2563EB",
    secondary_hex="#F472B6",
    surface_hex="#FDF2F8",
    ink_hex="#1E293B",
)

BADGE_TIER_ENCOURAGING = BadgeTier(
    tier_code="encouraging",
    tier_label="Encouraging Learning Badge",
    credit_band="Below 30 credits",
    headline="Keep Learning",
    motivational_quote="A MISTAKE is an OPPORTUNITY TO LEARN not a REASON TO GIVE UP",
    primary_hex="#0D9488",
    secondary_hex="#E11D48",
    surface_hex="#FEFCE8",
    ink_hex="#1F2937",
)


def _safe_pdf_text(value: object) -> str:
    """Normalize punctuation to Latin-1 for core PDF fonts without garbling."""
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


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    cleaned = hex_color.lstrip("#")
    return int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16)


def resolve_badge_tier(credits_balance: int) -> BadgeTier:
    """Select the weekly badge tier strictly from the learner's credit balance."""
    if credits_balance >= 40:
        return BADGE_TIER_HIGH
    if credits_balance >= 30:
        return BADGE_TIER_STEADY
    return BADGE_TIER_ENCOURAGING


def get_badge_tier_by_code(tier_code: str) -> BadgeTier:
    """Look up a BadgeTier object from its stored tier_code."""
    mapping = {
        BADGE_TIER_HIGH.tier_code: BADGE_TIER_HIGH,
        BADGE_TIER_STEADY.tier_code: BADGE_TIER_STEADY,
        BADGE_TIER_ENCOURAGING.tier_code: BADGE_TIER_ENCOURAGING,
    }
    return mapping.get(tier_code, BADGE_TIER_ENCOURAGING)


def add_one_calendar_month(start_d: date) -> date:
    """Return the exact date one calendar month after start_d (clamped to month length)."""
    next_year = start_d.year + (1 if start_d.month == 12 else 0)
    next_month = 1 if start_d.month == 12 else start_d.month + 1
    max_day = calendar.monthrange(next_year, next_month)[1]
    return date(next_year, next_month, min(start_d.day, max_day))


def validate_learner_credential_details(
    full_name: str,
    course_name: str,
) -> tuple[str, str]:
    """Validate and trim required learner full name and course name."""
    clean_name = str(full_name or "").strip()
    clean_course = str(course_name or "").strip()
    if not clean_name:
        raise ValueError("Please enter your full name before generating.")
    if not clean_course:
        raise ValueError("Please enter the course name before generating.")
    return clean_name, clean_course


def _parse_utc_date_in_tz(ts: str, iana_timezone: str) -> date:
    dt = datetime.fromisoformat(ts)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(ZoneInfo(iana_timezone)).date()


def check_weekly_badge_eligibility(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    syllabus_id: int,
    week_number: int,
    iana_timezone: str,
    config: CreditConfig | None = None,
) -> dict[str, Any]:
    """Check whether all required tasks for week_number are completed and return tier snapshot."""
    week_map = get_week_task_map(
        conn,
        owner_id=owner_id,
        syllabus_id=syllabus_id,
        iana_timezone=iana_timezone,
    )
    tasks = week_map.get(int(week_number), [])
    required = [t for t in tasks if t["status"] != "skipped"]
    completed_count = sum(1 for t in required if t["status"] == "completed")
    total_count = len(required)
    remaining = max(0, total_count - completed_count)
    eligible = total_count > 0 and remaining == 0

    existing_row = conn.execute(
        """
        SELECT * FROM weekly_badges
        WHERE learner_id = ? AND syllabus_id = ? AND week_number = ?
        """,
        (owner_id, syllabus_id, int(week_number)),
    ).fetchone()
    already_issued = dict(existing_row) if existing_row else None

    credits_balance = get_credit_balance(conn, learner_id=owner_id, config=config or get_credit_config())
    tier = (
        get_badge_tier_by_code(str(already_issued["tier_code"]))
        if already_issued
        else resolve_badge_tier(credits_balance)
    )

    unfinished: list[str] = []
    if total_count == 0:
        unfinished.append(f"No required tasks found for Week {week_number}.")
    elif remaining > 0:
        unfinished.append(
            f"Complete all {remaining} remaining required task(s) in Week {week_number} to unlock this badge."
        )

    return {
        "week_number": int(week_number),
        "eligible": eligible,
        "completed_tasks": completed_count,
        "total_tasks": total_count,
        "remaining_tasks": remaining,
        "credits_balance": credits_balance,
        "tier": tier,
        "already_issued": already_issued,
        "unfinished_reasons": unfinished,
    }


def check_course_certificate_eligibility(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    syllabus_id: int,
    iana_timezone: str,
    as_of_utc: datetime | None = None,
) -> dict[str, Any]:
    """Verify both 1-calendar-month tenure AND 100% required course task completion."""
    syl_row = conn.execute(
        "SELECT * FROM syllabuses WHERE id = ? AND owner_id = ?",
        (syllabus_id, owner_id),
    ).fetchone()
    if syl_row is None:
        raise ValueError(f"Syllabus #{syllabus_id} not found for this learner.")
    syl = dict(syl_row)

    start_iso = str(
        syl.get("started_at_utc") or syl.get("approved_at_utc") or syl.get("created_at_utc")
    )
    course_start_date = _parse_utc_date_in_tz(start_iso, iana_timezone)
    earliest_eligible_date = add_one_calendar_month(course_start_date)

    ref_utc = as_of_utc or datetime.now(timezone.utc)
    if ref_utc.tzinfo is None:
        ref_utc = ref_utc.replace(tzinfo=timezone.utc)
    local_today = ref_utc.astimezone(ZoneInfo(iana_timezone)).date()
    one_month_elapsed = local_today >= earliest_eligible_date

    task_rows = conn.execute(
        """
        SELECT status FROM tasks
        WHERE owner_id = ? AND syllabus_id = ?
        """,
        (owner_id, syllabus_id),
    ).fetchall()
    required = [r for r in task_rows if r["status"] != "skipped"]
    total_tasks = len(required)
    completed_tasks = sum(1 for r in required if r["status"] == "completed")
    remaining_tasks = max(0, total_tasks - completed_tasks)
    all_tasks_completed = total_tasks > 0 and remaining_tasks == 0

    existing_row = conn.execute(
        """
        SELECT * FROM course_certificates
        WHERE learner_id = ? AND syllabus_id = ?
        """,
        (owner_id, syllabus_id),
    ).fetchone()
    already_issued = dict(existing_row) if existing_row else None

    unfinished: list[str] = []
    if not one_month_elapsed:
        unfinished.append(
            f"At least one calendar month must pass since course start ({course_start_date.isoformat()}). "
            f"Earliest eligible date: {earliest_eligible_date.isoformat()}."
        )
    if total_tasks == 0:
        unfinished.append("No scheduled course tasks found in this syllabus.")
    elif remaining_tasks > 0:
        unfinished.append(
            f"Complete {remaining_tasks} remaining required course task(s) ({completed_tasks}/{total_tasks} done)."
        )

    return {
        "syllabus_id": int(syllabus_id),
        "syllabus_title": str(syl["title"]),
        "course_start_date": course_start_date,
        "earliest_eligible_date": earliest_eligible_date,
        "local_today": local_today,
        "one_month_elapsed": one_month_elapsed,
        "completed_tasks": completed_tasks,
        "total_tasks": total_tasks,
        "remaining_tasks": remaining_tasks,
        "all_tasks_completed": all_tasks_completed,
        "eligible": one_month_elapsed and all_tasks_completed,
        "already_issued": already_issued,
        "unfinished_reasons": unfinished,
    }


def build_weekly_badge_preview(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    syllabus_id: int,
    week_number: int,
    learner_full_name: str,
    course_name: str,
    iana_timezone: str,
    config: CreditConfig | None = None,
) -> dict[str, Any]:
    """Validate details and assemble a preview payload for a weekly badge without saving."""
    clean_name, clean_course = validate_learner_credential_details(learner_full_name, course_name)
    elig = check_weekly_badge_eligibility(
        conn,
        owner_id=owner_id,
        syllabus_id=syllabus_id,
        week_number=week_number,
        iana_timezone=iana_timezone,
        config=config,
    )
    if not elig["eligible"] and elig["already_issued"] is None:
        raise ValueError(" ".join(elig["unfinished_reasons"]))

    tier: BadgeTier = elig["tier"]
    issue_date_str = datetime.now(ZoneInfo(iana_timezone)).date().isoformat()
    if elig["already_issued"]:
        issued = elig["already_issued"]
        return {
            **issued,
            "tier": tier,
            "issue_date": issued["issued_at_utc"][:10],
            "is_preview": False,
        }

    return {
        "learner_id": int(owner_id),
        "syllabus_id": int(syllabus_id),
        "week_number": int(week_number),
        "tier": tier,
        "tier_code": tier.tier_code,
        "tier_label": tier.tier_label,
        "motivational_quote": tier.motivational_quote,
        "credits_at_issue": int(elig["credits_balance"]),
        "learner_full_name": clean_name,
        "course_name": clean_course,
        "issuance_id": "PREVIEW-PENDING-CONFIRMATION",
        "issue_date": issue_date_str,
        "is_preview": True,
    }


def generate_weekly_badge(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    syllabus_id: int,
    week_number: int,
    learner_full_name: str,
    course_name: str,
    iana_timezone: str,
    config: CreditConfig | None = None,
) -> dict[str, Any]:
    """Confirm eligibility, tier snapshot, and issue a weekly badge once (idempotent)."""
    clean_name, clean_course = validate_learner_credential_details(learner_full_name, course_name)
    elig = check_weekly_badge_eligibility(
        conn,
        owner_id=owner_id,
        syllabus_id=syllabus_id,
        week_number=week_number,
        iana_timezone=iana_timezone,
        config=config,
    )
    if elig["already_issued"] is not None:
        return {**elig["already_issued"], "already_existed": True}
    if not elig["eligible"]:
        raise ValueError(" ".join(elig["unfinished_reasons"]))

    credits_snapshot = int(elig["credits_balance"])
    tier = resolve_badge_tier(credits_snapshot)
    now_iso = utc_now_iso()
    local_stamp = datetime.now(ZoneInfo(iana_timezone)).date().strftime("%Y%m%d")
    issuance_id = f"PYM-WB-W{int(week_number)}-{local_stamp}-{uuid.uuid4().hex[:6].upper()}"

    with transaction(conn):
        conn.execute(
            """
            INSERT OR IGNORE INTO weekly_badges (
                learner_id, syllabus_id, week_number, tier_code, tier_label,
                motivational_quote, credits_at_issue, learner_full_name,
                course_name, issuance_id, issued_at_utc
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                owner_id,
                syllabus_id,
                int(week_number),
                tier.tier_code,
                tier.tier_label,
                tier.motivational_quote,
                credits_snapshot,
                clean_name,
                clean_course,
                issuance_id,
                now_iso,
            ),
        )

    row = conn.execute(
        """
        SELECT * FROM weekly_badges
        WHERE learner_id = ? AND syllabus_id = ? AND week_number = ?
        """,
        (owner_id, syllabus_id, int(week_number)),
    ).fetchone()
    return {**dict(row), "already_existed": False}


def build_course_certificate_preview(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    syllabus_id: int,
    learner_full_name: str,
    course_name: str,
    iana_timezone: str,
    as_of_utc: datetime | None = None,
) -> dict[str, Any]:
    """Validate details and assemble a preview payload for a course certificate."""
    clean_name, clean_course = validate_learner_credential_details(learner_full_name, course_name)
    elig = check_course_certificate_eligibility(
        conn,
        owner_id=owner_id,
        syllabus_id=syllabus_id,
        iana_timezone=iana_timezone,
        as_of_utc=as_of_utc,
    )
    if not elig["eligible"] and elig["already_issued"] is None:
        raise ValueError(" ".join(elig["unfinished_reasons"]))

    if elig["already_issued"]:
        return {**elig["already_issued"], "is_preview": False}

    return {
        "learner_id": int(owner_id),
        "syllabus_id": int(syllabus_id),
        "learner_full_name": clean_name,
        "course_name": clean_course,
        "course_start_date": elig["course_start_date"].isoformat(),
        "completion_date": elig["local_today"].isoformat(),
        "issuance_id": "PREVIEW-PENDING-CONFIRMATION",
        "is_preview": True,
    }


def generate_course_certificate(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    syllabus_id: int,
    learner_full_name: str,
    course_name: str,
    iana_timezone: str,
    as_of_utc: datetime | None = None,
    config: CreditConfig | None = None,
) -> dict[str, Any]:
    """Verify both 1-calendar-month tenure and all-tasks completion, then issue once."""
    clean_name, clean_course = validate_learner_credential_details(learner_full_name, course_name)
    elig = check_course_certificate_eligibility(
        conn,
        owner_id=owner_id,
        syllabus_id=syllabus_id,
        iana_timezone=iana_timezone,
        as_of_utc=as_of_utc,
    )
    if elig["already_issued"] is not None:
        return {**elig["already_issued"], "already_existed": True}
    if not elig["eligible"]:
        raise ValueError(" ".join(elig["unfinished_reasons"]))

    credits_snapshot = get_credit_balance(conn, learner_id=owner_id, config=config or get_credit_config())
    now_iso = utc_now_iso()
    completion_d = elig["local_today"]
    issuance_id = f"PYM-CC-{completion_d.strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

    with transaction(conn):
        conn.execute(
            """
            INSERT OR IGNORE INTO course_certificates (
                learner_id, syllabus_id, learner_full_name, course_name,
                course_start_date, completion_date, credits_at_issue,
                issuance_id, issued_at_utc
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                owner_id,
                syllabus_id,
                clean_name,
                clean_course,
                elig["course_start_date"].isoformat(),
                completion_d.isoformat(),
                credits_snapshot,
                issuance_id,
                now_iso,
            ),
        )

    row = conn.execute(
        """
        SELECT * FROM course_certificates
        WHERE learner_id = ? AND syllabus_id = ?
        """,
        (owner_id, syllabus_id),
    ).fetchone()
    return {**dict(row), "already_existed": False}


def list_weekly_badges(
    conn: sqlite3.Connection,
    *,
    learner_id: int,
) -> list[dict[str, Any]]:
    """List saved weekly badges for a learner, newest week first."""
    rows = conn.execute(
        """
        SELECT wb.*, s.version AS syllabus_version
        FROM weekly_badges wb
        JOIN syllabuses s ON s.id = wb.syllabus_id
        WHERE wb.learner_id = ? AND s.owner_id = ?
        ORDER BY wb.syllabus_id DESC, wb.week_number DESC
        """,
        (learner_id, learner_id),
    ).fetchall()
    return [dict(r) for r in rows]


def list_course_certificates(
    conn: sqlite3.Connection,
    *,
    learner_id: int,
) -> list[dict[str, Any]]:
    """List saved course completion certificates for a learner."""
    rows = conn.execute(
        """
        SELECT cc.*, s.version AS syllabus_version
        FROM course_certificates cc
        JOIN syllabuses s ON s.id = cc.syllabus_id
        WHERE cc.learner_id = ? AND s.owner_id = ?
        ORDER BY cc.issued_at_utc DESC, cc.id DESC
        """,
        (learner_id, learner_id),
    ).fetchall()
    return [dict(r) for r in rows]


def export_course_certificate_pdf(cert: dict[str, Any]) -> bytes:
    """Generate a print-friendly A4 landscape Course Completion Certificate PDF (Image 1 reference)."""
    pdf = FPDF(orientation="L", unit="mm", format="A4")
    pdf.set_auto_page_break(False)
    pdf.add_page()

    page_w, page_h = 297.0, 210.0

    # Soft warm cream / off-white printable background
    pdf.set_fill_color(253, 251, 247)
    pdf.rect(0, 0, page_w, page_h, style="F")

    # Image 1 Top-left diagonal purple triangle & dark charcoal accent line
    pdf.set_fill_color(126, 87, 166)
    pdf.polygon([(0, 0), (74, 0), (0, 56)], style="F")
    pdf.set_draw_color(37, 28, 43)
    pdf.set_line_width(1.1)
    pdf.line(0, 61, 80, 0)

    # Image 1 Right-edge geometric purple & charcoal vertical bars
    pdf.set_fill_color(126, 87, 166)
    pdf.rect(287, 0, 8, 96, style="F")
    pdf.rect(287, 106, 8, 104, style="F")
    pdf.rect(267, 0, 7, 100, style="F")
    pdf.rect(267, 110, 7, 100, style="F")
    pdf.set_fill_color(56, 52, 58)
    pdf.rect(277, 0, 8, 134, style="F")
    pdf.rect(277, 144, 8, 66, style="F")

    # Thin outer ornamental frame lines (top & bottom horizontal dividers + left vertical flourish)
    pdf.set_draw_color(126, 87, 166)
    pdf.set_line_width(0.6)
    pdf.line(78, 13, 255, 13)
    pdf.line(35, 196, 255, 196)
    pdf.line(13, 68, 13, 184)
    # Corner flourish squares
    pdf.set_fill_color(37, 28, 43)
    pdf.rect(28, 165, 4.2, 4.2, style="F")
    pdf.set_fill_color(126, 87, 166)
    pdf.rect(32.5, 169.5, 4.2, 4.2, style="F")
    pdf.set_fill_color(37, 28, 43)
    pdf.rect(37, 174, 4.2, 4.2, style="F")

    # Center content area (leave clear space from right geometric bars: center x around 142)
    content_left = 40.0
    content_w = 205.0

    # Brand header
    pdf.set_xy(content_left, 22)
    pdf.set_font("Helvetica", "B", 13)
    pdf.set_text_color(126, 87, 166)
    pdf.cell(content_w, 7, _safe_pdf_text("PYMENTOR LEARNING STUDIO"), align="C", new_x="LMARGIN", new_y="NEXT")

    pdf.set_xy(content_left, 28)
    pdf.set_font("Helvetica", "", 8.5)
    pdf.set_text_color(107, 78, 107)
    pdf.cell(content_w, 5, _safe_pdf_text("Personalized Python Mastery & Guided Practice"), align="C")

    # Title: CERTIFICATE / OF COMPLETION
    pdf.set_xy(content_left, 42)
    pdf.set_font("Times", "B", 34)
    pdf.set_text_color(126, 87, 166)
    pdf.cell(content_w, 15, "CERTIFICATE", align="C")

    pdf.set_xy(content_left, 58)
    pdf.set_font("Times", "B", 20)
    pdf.set_text_color(126, 87, 166)
    pdf.cell(content_w, 10, "OF COMPLETION", align="C")

    # Presented to label
    pdf.set_xy(content_left, 79)
    pdf.set_font("Helvetica", "B", 10.5)
    pdf.set_text_color(37, 28, 43)
    pdf.cell(content_w, 7, "THIS CERTIFICATE IS PRESENTED TO", align="C")

    # Learner Name above underline
    learner_name = _safe_pdf_text(cert["learner_full_name"])
    pdf.set_xy(content_left, 94)
    pdf.set_font("Times", "BI", 27)
    pdf.set_text_color(37, 28, 43)
    pdf.cell(content_w, 13, learner_name, align="C")

    pdf.set_draw_color(56, 52, 58)
    pdf.set_line_width(0.6)
    pdf.line(74, 110, 211, 110)

    # Course line
    course_name = _safe_pdf_text(cert["course_name"])
    pdf.set_xy(content_left, 117)
    pdf.set_font("Times", "", 13)
    pdf.set_text_color(37, 28, 43)
    pdf.multi_cell(
        content_w,
        7.5,
        f"For successfully completing the PyMentor Python course:\n{course_name}",
        align="C",
    )

    # Details strip: Start date, Completion/Issue date, Issuance ID
    start_str = _safe_pdf_text(cert.get("course_start_date", ""))
    issue_str = _safe_pdf_text(cert.get("completion_date") or str(cert.get("issued_at_utc", ""))[:10])
    issuance_id = _safe_pdf_text(cert["issuance_id"])

    pdf.set_xy(content_left, 142)
    pdf.set_font("Helvetica", "", 9.5)
    pdf.set_text_color(90, 75, 98)
    pdf.cell(
        content_w,
        6,
        f"Course Start: {start_str}   |   Completed / Issued: {issue_str}   |   ID: {issuance_id}",
        align="C",
    )

    # Signature line matching Image 1 bottom center
    pdf.set_draw_color(56, 52, 58)
    pdf.set_line_width(0.5)
    pdf.line(106, 169, 179, 169)
    pdf.set_xy(content_left, 172)
    pdf.set_font("Helvetica", "", 8.5)
    pdf.set_text_color(126, 87, 166)
    pdf.cell(content_w, 5, "PYTHON COURSE MENTOR", align="C")
    pdf.set_xy(content_left, 177)
    pdf.set_font("Helvetica", "B", 9.5)
    pdf.set_text_color(37, 28, 43)
    pdf.cell(content_w, 5, "PYMENTOR STUDIO", align="C")

    return bytes(pdf.output())


def _draw_five_star(pdf: FPDF, cx: float, cy: float, radius: float, color: tuple[int, int, int]) -> None:
    pts: list[tuple[float, float]] = []
    for i in range(10):
        angle = math.radians(-90 + i * 36)
        r = radius if i % 2 == 0 else radius * 0.42
        pts.append((cx + r * math.cos(angle), cy + r * math.sin(angle)))
    pdf.set_fill_color(*color)
    pdf.polygon(pts, style="F")


def export_weekly_badge_pdf(badge: dict[str, Any]) -> bytes:
    """Generate a compact, printable A5 portrait Weekly Badge PDF adapted from Images 2-7."""
    pdf = FPDF(orientation="P", unit="mm", format=(148.0, 210.0))
    pdf.set_auto_page_break(False)
    pdf.add_page()

    w, h = 148.0, 210.0
    tier = get_badge_tier_by_code(str(badge["tier_code"]))
    primary_rgb = _hex_to_rgb(tier.primary_hex)
    secondary_rgb = _hex_to_rgb(tier.secondary_hex)
    surface_rgb = _hex_to_rgb(tier.surface_hex)
    ink_rgb = _hex_to_rgb(tier.ink_hex)

    # White printable page with soft tinted inner card
    pdf.set_fill_color(255, 255, 255)
    pdf.rect(0, 0, w, h, style="F")

    pdf.set_fill_color(*surface_rgb)
    pdf.set_draw_color(*primary_rgb)
    pdf.set_line_width(0.8)
    pdf.rect(8, 8, w - 16, h - 16, style="DF")

    # Top title banner text
    pdf.set_xy(12, 13)
    pdf.set_font("Helvetica", "B", 11)
    pdf.set_text_color(*primary_rgb)
    pdf.cell(w - 24, 6, _safe_pdf_text(f"PYMENTOR • WEEK {badge['week_number']} BADGE"), align="C")

    pdf.set_xy(12, 19)
    pdf.set_font("Helvetica", "B", 13)
    pdf.set_text_color(*ink_rgb)
    pdf.cell(w - 24, 7, _safe_pdf_text(tier.tier_label.upper()), align="C")

    cx, cy = 74.0, 74.0

    if tier.tier_code == "high_achievement":
        # Images 2 + 3: Navy + gold scalloped rosette + twin ribbons + warm cream center
        pdf.set_fill_color(*primary_rgb)
        pdf.polygon([(55, 102), (43, 135), (56, 127), (64, 136), (72, 104)], style="F")
        pdf.polygon([(93, 102), (105, 135), (92, 127), (84, 136), (76, 104)], style="F")
        pdf.set_draw_color(*secondary_rgb)
        pdf.set_line_width(0.9)
        pdf.line(56, 105, 45.5, 133)
        pdf.line(92, 105, 102.5, 133)

        # Scalloped outer ring
        outer_pts: list[tuple[float, float]] = []
        for idx in range(48):
            ang = math.radians(idx * 7.5)
            r = 41.0 if idx % 2 == 0 else 37.5
            outer_pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
        pdf.set_fill_color(*primary_rgb)
        pdf.set_draw_color(*secondary_rgb)
        pdf.set_line_width(1.1)
        pdf.polygon(outer_pts, style="DF")

        # Gold circle frame + cream interior
        pdf.set_fill_color(*secondary_rgb)
        pdf.circle(cx, cy, 33.5, style="F")
        pdf.set_fill_color(*surface_rgb)
        pdf.circle(cx, cy, 30.2, style="F")
        _draw_five_star(pdf, cx, cy + 25.0, 2.7, secondary_rgb)

        pdf.set_xy(cx - 26, cy - 17)
        pdf.set_font("Times", "BI", 15)
        pdf.set_text_color(*ink_rgb)
        pdf.cell(52, 7, _safe_pdf_text(tier.headline), align="C")

        pdf.set_draw_color(*secondary_rgb)
        pdf.set_line_width(0.7)
        pdf.line(cx - 18, cy - 9, cx + 18, cy - 9)

        pdf.set_xy(cx - 25, cy - 5)
        pdf.set_font("Helvetica", "B", 8.8)
        pdf.set_text_color(*ink_rgb)
        pdf.multi_cell(50, 4.6, _safe_pdf_text(f'"{tier.motivational_quote}"'), align="C")

    elif tier.tier_code == "steady_progress":
        # Images 4 + 5: Royal blue + silver circle ring, rose-pink wash center, bottom pill nameplate
        pdf.set_fill_color(226, 232, 240)
        pdf.set_draw_color(148, 163, 184)
        pdf.set_line_width(0.8)
        pdf.circle(cx, cy, 40.0, style="DF")

        pdf.set_fill_color(*primary_rgb)
        pdf.circle(cx, cy, 35.5, style="F")

        # Soft rose watercolor tint interior (Image 5)
        pdf.set_fill_color(251, 207, 232)
        pdf.circle(cx, cy, 30.5, style="F")

        # Bottom nameplate pill + small blue/silver medallion (Image 4)
        pdf.set_fill_color(248, 250, 252)
        pdf.set_draw_color(*primary_rgb)
        pdf.set_line_width(1.2)
        pdf.rect(36, 113, 76, 14, style="DF")
        pdf.circle(cx, 108, 7.5, style="DF")
        _draw_five_star(pdf, cx, 108, 3.3, primary_rgb)

        pdf.set_xy(40, 116.5)
        pdf.set_font("Helvetica", "B", 9)
        pdf.set_text_color(*primary_rgb)
        pdf.cell(68, 7, _safe_pdf_text(f"WEEK {badge['week_number']} • STEADY PROGRESS"), align="C")

        pdf.set_xy(cx - 26, cy - 12)
        pdf.set_font("Times", "BI", 10.5)
        pdf.set_text_color(15, 23, 42)
        pdf.multi_cell(52, 5.2, _safe_pdf_text(f'"{tier.motivational_quote}"'), align="C")

    else:
        # Images 6 + 7: Teal stamp seal + inner double arcs + 6 stars + bold coral/charcoal quote
        pdf.set_draw_color(*primary_rgb)
        pdf.set_fill_color(254, 252, 232)
        pdf.set_line_width(2.4)
        pdf.circle(cx, cy, 40.0, style="DF")
        pdf.set_line_width(0.6)
        pdf.circle(cx, cy, 31.0, style="D")
        pdf.circle(cx, cy, 29.0, style="D")

        # 3 stars left & 3 stars right (Image 7)
        for sx, sy, sr in [
            (40.0, 56.0, 3.0),
            (37.5, 65.0, 2.1),
            (40.0, 92.0, 3.0),
            (108.0, 56.0, 3.0),
            (110.5, 65.0, 2.1),
            (108.0, 92.0, 3.0),
        ]:
            _draw_five_star(pdf, sx, sy, sr, primary_rgb)

        pdf.set_xy(cx - 25, cy - 16)
        pdf.set_font("Helvetica", "B", 8.5)
        pdf.set_text_color(225, 29, 72)
        pdf.multi_cell(50, 4.8, _safe_pdf_text(tier.motivational_quote), align="C")

    # Learner & Issuance metadata footer card (kept well below any badge ribbons/pill)
    pdf.set_fill_color(255, 255, 255)
    pdf.set_draw_color(210, 210, 220)
    pdf.set_line_width(0.5)
    pdf.rect(14, 141, w - 28, 53, style="DF")

    issue_str = _safe_pdf_text(str(badge.get("issue_date") or str(badge.get("issued_at_utc", ""))[:10]))
    issuance_id = _safe_pdf_text(badge["issuance_id"])

    pdf.set_xy(18, 144)
    pdf.set_font("Helvetica", "B", 11)
    pdf.set_text_color(*ink_rgb)
    pdf.cell(w - 36, 6.5, _safe_pdf_text(f"Awarded to: {badge['learner_full_name']}"), align="C")

    pdf.set_xy(18, 152)
    pdf.set_font("Helvetica", "", 9.5)
    pdf.set_text_color(55, 48, 66)
    pdf.multi_cell(w - 36, 5, _safe_pdf_text(f"Course: {badge['course_name']}"), align="C")

    pdf.set_xy(18, 166)
    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(85, 75, 100)
    pdf.cell(
        w - 36,
        5.5,
        _safe_pdf_text(
            f"Week {badge['week_number']} • Credits at Issuance: {badge['credits_at_issue']} ({tier.credit_band})"
        ),
        align="C",
    )

    pdf.set_xy(18, 174)
    pdf.set_font("Helvetica", "", 8.5)
    pdf.set_text_color(100, 95, 115)
    pdf.cell(w - 36, 5, f"Issued: {issue_str}   |   ID: {issuance_id}", align="C")

    pdf.set_xy(18, 183)
    pdf.set_font("Helvetica", "B", 8)
    pdf.set_text_color(*primary_rgb)
    pdf.cell(w - 36, 5, "PyMentor Personalized Python Learning Studio", align="C")

    return bytes(pdf.output())


def render_badge_preview_html(badge: dict[str, Any]) -> str:
    """Render an inline HTML badge card adapted from Images 2-7 for UI preview & saved view."""
    tier = badge.get("tier") or get_badge_tier_by_code(str(badge["tier_code"]))
    name_esc = html.escape(str(badge["learner_full_name"]))
    course_esc = html.escape(str(badge["course_name"]))
    quote_esc = html.escape(str(tier.motivational_quote))
    headline_esc = html.escape(str(tier.headline))
    issue_esc = html.escape(str(badge.get("issue_date") or str(badge.get("issued_at_utc", ""))[:10]))
    id_esc = html.escape(str(badge["issuance_id"]))
    credits_val = int(badge["credits_at_issue"])
    week_num = int(badge["week_number"])

    if tier.tier_code == "high_achievement":
        circle_style = (
            f"border: 8px double {tier.secondary_hex}; "
            f"box-shadow: 0 0 0 6px {tier.primary_hex}; "
            f"background: {tier.surface_hex}; color: {tier.ink_hex};"
        )
        quote_block = (
            f'<div style="font-family: Georgia, serif; font-style: italic; font-size: 1.08rem; '
            f'font-weight: 700; border-bottom: 2px solid {tier.secondary_hex}; display: inline-block; '
            f'padding-bottom: 2px; margin-bottom: 6px;">{headline_esc}</div>'
            f'<div style="font-size: 0.86rem; line-height: 1.35; font-weight: 600;">"{quote_esc}"</div>'
        )
        accent_footer = (
            f'<div style="margin-top: 6px; font-size: 0.75rem; font-weight: 700; color: {tier.primary_hex};">'
            f'★ High-Achievement Rosette (40+ Credits) ★</div>'
        )
    elif tier.tier_code == "steady_progress":
        circle_style = (
            f"border: 7px solid {tier.primary_hex}; "
            f"box-shadow: 0 0 0 4px #E2E8F0; "
            f"background: radial-gradient(circle, #FBCFE8 0%, #FDF2F8 68%, #FFFFFF 100%); color: {tier.ink_hex};"
        )
        quote_block = (
            f'<div style="font-family: Georgia, serif; font-style: italic; font-size: 0.9rem; '
            f'line-height: 1.38; font-weight: 700;">"{quote_esc}"</div>'
        )
        accent_footer = (
            f'<div style="margin-top: 8px; display: inline-block; padding: 3px 14px; border-radius: 999px; '
            f'background: #FFFFFF; border: 2px solid {tier.primary_hex}; color: {tier.primary_hex}; '
            f'font-size: 0.74rem; font-weight: 700;">Week {week_num} • Steady Progress (30–39 Credits)</div>'
        )
    else:
        circle_style = (
            f"border: 7px solid {tier.primary_hex}; "
            f"box-shadow: inset 0 0 0 3px {tier.primary_hex}; "
            f"background: {tier.surface_hex}; color: {tier.ink_hex};"
        )
        quote_block = (
            f'<div style="font-size: 0.84rem; line-height: 1.38; font-weight: 800; color: {tier.secondary_hex};">'
            f'★ {quote_esc} ★</div>'
        )
        accent_footer = (
            f'<div style="margin-top: 6px; font-size: 0.75rem; font-weight: 700; color: {tier.primary_hex};">'
            f'Encouraging Seal (Below 30 Credits)</div>'
        )

    return (
        f'<div style="background:#FFFFFF; border:2px solid {tier.primary_hex}; border-radius:18px; '
        f'padding:14px; text-align:center; margin-bottom:10px;">'
        f'  <div style="font-size:0.75rem; font-weight:700; color:{tier.primary_hex}; letter-spacing:0.06em;">'
        f'    WEEK {week_num} • {html.escape(tier.tier_label.upper())}</div>'
        f'  <div style="width:215px; height:215px; border-radius:999px; margin:12px auto; '
        f'padding:18px; display:flex; flex-direction:column; justify-content:center; align-items:center; {circle_style}">'
        f'    {quote_block}'
        f'  </div>'
        f'  {accent_footer}'
        f'  <div style="margin-top:10px; font-size:0.9rem; color:#251C2B;"><strong>{name_esc}</strong></div>'
        f'  <div style="font-size:0.8rem; color:#4B3E57;">{course_esc}</div>'
        f'  <div style="font-size:0.74rem; color:#6B5B73; margin-top:4px;">Credits at issuance: <strong>{credits_val}</strong> • '
        f'Date: {issue_esc} • ID: <code>{id_esc}</code></div>'
        f'</div>'
    )


def render_certificate_preview_html(cert: dict[str, Any]) -> str:
    """Render an inline HTML Course Completion Certificate preview adapted from Image 1."""
    name_esc = html.escape(str(cert["learner_full_name"]))
    course_esc = html.escape(str(cert["course_name"]))
    start_esc = html.escape(str(cert.get("course_start_date", "")))
    end_esc = html.escape(str(cert.get("completion_date") or str(cert.get("issued_at_utc", ""))[:10]))
    id_esc = html.escape(str(cert["issuance_id"]))

    return (
        '<div style="position:relative; background:#FDFBF7; border:2px solid #7E57A6; '
        'border-right:12px solid #7E57A6; border-radius:14px; padding:22px 26px; text-align:center; '
        'color:#251C2B; margin:8px 0 12px 0;">'
        '  <div style="font-size:0.78rem; font-weight:700; letter-spacing:0.1em; color:#7E57A6;">PYMENTOR LEARNING STUDIO</div>'
        '  <div style="font-family:Georgia, serif; font-size:1.8rem; font-weight:800; color:#7E57A6; margin-top:4px; line-height:1.1;">'
        '    CERTIFICATE<br><span style="font-size:1.1rem;">OF COMPLETION</span></div>'
        '  <div style="font-size:0.78rem; font-weight:700; letter-spacing:0.08em; margin-top:14px;">THIS CERTIFICATE IS PRESENTED TO</div>'
        f'  <div style="font-family:Georgia, serif; font-style:italic; font-size:1.45rem; font-weight:700; '
        f'margin:8px auto 4px auto; border-bottom:2px solid #38343A; display:inline-block; padding:0 26px;">{name_esc}</div>'
        f'  <div style="font-size:0.92rem; margin-top:8px;">For successfully completing the PyMentor Python course:<br>'
        f'<strong>{course_esc}</strong></div>'
        f'  <div style="font-size:0.76rem; color:#5A4B62; margin-top:12px;">'
        f'Course Start: <strong>{start_esc}</strong> • Completion Date: <strong>{end_esc}</strong> • ID: <code>{id_esc}</code></div>'
        '  <div style="margin-top:12px; font-size:0.74rem; color:#7E57A6; font-weight:700;">PYMENTOR STUDIO • PYTHON COURSE MENTOR</div>'
        '</div>'
    )
