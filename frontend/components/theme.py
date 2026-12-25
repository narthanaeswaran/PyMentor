"""Shared visual theme, accessible colour tokens, SVG rings, and mini calendar UI."""

from __future__ import annotations

import base64
import calendar
from datetime import date
from functools import lru_cache
import html
import math
from pathlib import Path

import streamlit as st

PURPLE_PRIMARY = "#6D28D9"
PEACH_ACCENT = "#E26D82"
MINT_ACCENT = "#6EE7B7"
AMBER_ACCENT = "#F5B041"

_FAVICON_PNG = Path(__file__).resolve().parent.parent / "assets" / "pymentor_favicon.png"


def get_app_favicon() -> str:
    """Return the path to PyMentor's custom favicon PNG, or a Python emoji fallback."""
    return str(_FAVICON_PNG) if _FAVICON_PNG.is_file() else "🐍"


@lru_cache(maxsize=1)
def get_favicon_data_uri() -> str:
    """Return a cached base64 PNG data URI for displaying the favicon in the sidebar."""
    if not _FAVICON_PNG.is_file():
        return ""
    encoded = base64.b64encode(_FAVICON_PNG.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def apply_pymentor_theme() -> None:
    """Apply the soft lavender, warm cream, and plum dashboard styling."""
    st.markdown(
        """
        <style>
        /* Soft lavender outer backdrop framing the warm cream app canvas */
        [data-testid="stAppViewContainer"] {
            background: linear-gradient(135deg, #CFC0D0 0%, #C5B3C6 100%);
        }
        [data-testid="stHeader"] {
            background: transparent;
        }
        [data-testid="stMainBlockContainer"] {
            background-color: #F7F2EA;
            border-radius: 24px;
            padding: 1.6rem 2rem 2rem 2rem;
            margin: 1rem auto;
            max-width: 1240px;
            box-shadow: 0 14px 36px rgba(46, 34, 51, 0.12);
        }

        /* Compact muted-lavender sidebar */
        [data-testid="stSidebar"] {
            background-color: #EAE1E5;
            border-right: 1px solid #DDD0D8;
        }
        [data-testid="stSidebar"] > div:first-child {
            padding-top: 1.2rem;
        }
        [data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] {
            border-radius: 12px;
            padding: 0.45rem 0.75rem;
            margin-bottom: 0.2rem;
            color: #2E2233;
            font-weight: 500;
        }
        [data-testid="stSidebar"] [data-testid="stPageLink-NavLink"]:hover {
            background-color: rgba(247, 242, 234, 0.75);
        }

        /* Sidebar brand & learner avatar */
        .pym-brand {
            font-size: 1.55rem;
            font-weight: 800;
            letter-spacing: -0.02em;
            color: #251C2B;
            margin-bottom: 0.85rem;
        }
        .pym-brand span {
            color: #6D28D9;
        }
        .pym-avatar-row {
            display: flex;
            align-items: center;
            gap: 0.75rem;
            background: #F7F2EA;
            padding: 0.65rem 0.8rem;
            border-radius: 16px;
            margin-bottom: 1rem;
            border: 1px solid #DFD4DC;
        }
        .pym-avatar-circle {
            width: 42px;
            height: 42px;
            border-radius: 50%;
            background: linear-gradient(135deg, #6D28D9 0%, #E26D82 100%);
            color: #FFFFFF;
            font-weight: 700;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 1rem;
            flex-shrink: 0;
        }
        .pym-avatar-name {
            font-weight: 700;
            font-size: 0.95rem;
            color: #251C2B;
            line-height: 1.2;
        }
        .pym-avatar-sub {
            font-size: 0.78rem;
            color: #5A4B63;
        }

        /* Top greeting & cards */
        .pym-greeting {
            font-size: 1.65rem;
            font-weight: 800;
            letter-spacing: 0.01em;
            color: #251C2B;
            margin: 0;
        }
        .pym-subgreeting {
            font-size: 0.92rem;
            color: #5A4B63;
            margin-top: 0.15rem;
            margin-bottom: 0.8rem;
        }
        .pym-card {
            background-color: #E8DFE6;
            border-radius: 18px;
            padding: 1rem 1.1rem;
            margin-bottom: 1rem;
            border: 1px solid #DCD0D9;
        }
        .pym-card-title {
            font-size: 1rem;
            font-weight: 700;
            color: #251C2B;
            margin-bottom: 0.65rem;
        }
        .pym-pill {
            background-color: #F7F2EA;
            border-radius: 14px;
            padding: 0.55rem 0.8rem;
            margin-bottom: 0.45rem;
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 0.5rem;
            border: 1px solid #E2D8DF;
        }
        .pym-pill-title {
            font-weight: 600;
            font-size: 0.88rem;
            color: #251C2B;
        }
        .pym-pill-meta {
            font-size: 0.76rem;
            color: #5A4B63;
        }
        .pym-badge-tag {
            display: inline-block;
            padding: 0.18rem 0.55rem;
            border-radius: 999px;
            font-size: 0.74rem;
            font-weight: 700;
        }
        .pym-tag-peach { background: #FDE8EC; color: #881337; }
        .pym-tag-mint { background: #D1FAE5; color: #065F46; }
        .pym-tag-amber { background: #FEF3C7; color: #78350F; }
        .pym-tag-purple { background: #EDE9FE; color: #4C1D95; }

        /* Right summary plum rail */
        .pym-rail-wrap {
            background-color: #E3D8E1;
            border-radius: 20px;
            padding: 0.9rem;
            border: 1px solid #D6C7D4;
        }
        .pym-plum-card {
            background-color: #6B4E6B;
            color: #FFFFFF;
            border-radius: 16px;
            padding: 0.95rem 0.8rem;
            margin-bottom: 0.8rem;
            text-align: center;
            box-shadow: 0 4px 12px rgba(46, 34, 51, 0.12);
        }
        .pym-plum-title {
            font-size: 0.92rem;
            font-weight: 700;
            color: #FFFFFF;
            margin-bottom: 0.35rem;
        }
        .pym-plum-sub {
            font-size: 0.8rem;
            color: #F3EBF5;
            margin-top: 0.25rem;
        }

        /* Mini Calendar */
        .pym-cal-grid {
            background: #F7F2EA;
            border-radius: 14px;
            padding: 0.65rem;
            border: 1px solid #E0D5DD;
        }
        .pym-cal-month {
            text-align: center;
            font-weight: 700;
            font-size: 0.88rem;
            color: #251C2B;
            margin-bottom: 0.4rem;
        }
        .pym-cal-table {
            width: 100%;
            border-collapse: collapse;
            text-align: center;
            font-size: 0.78rem;
        }
        .pym-cal-table th {
            color: #5A4B63;
            font-weight: 600;
            padding-bottom: 0.25rem;
        }
        .pym-cal-table td {
            padding: 0.2rem 0.1rem;
            color: #251C2B;
        }
        .pym-day-pill {
            display: inline-flex;
            width: 24px;
            height: 24px;
            align-items: center;
            justify-content: center;
            border-radius: 50%;
            font-weight: 600;
        }
        .pym-day-scheduled {
            background-color: #6D28D9;
            color: #FFFFFF;
        }
        .pym-day-today {
            border: 2px solid #E26D82;
            font-weight: 800;
        }

        /* Primary button accent */
        div.stButton > button[kind="primary"] {
            background-color: #6D28D9;
            border-color: #6D28D9;
            color: #FFFFFF;
            border-radius: 12px;
            font-weight: 600;
        }
        div.stButton > button[kind="primary"]:hover {
            background-color: #5B21B6;
            border-color: #5B21B6;
        }
        div.stButton > button[kind="secondary"] {
            border-radius: 12px;
            font-weight: 600;
        }

        @media (max-width: 768px) {
            [data-testid="stMainBlockContainer"] {
                padding: 1rem 0.9rem;
                margin: 0.35rem;
                border-radius: 16px;
            }
            .pym-greeting {
                font-size: 1.3rem;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_svg_ring(
    *,
    percent: int,
    title: str,
    subtitle: str,
    ring_color: str,
) -> str:
    """Return HTML for a deep-plum metric card with a crisp inline SVG ring."""
    clamped = max(0, min(100, int(percent)))
    radius = 34
    circumference = 2 * math.pi * radius
    offset = circumference * (1 - clamped / 100.0)
    safe_title = html.escape(title)
    safe_sub = html.escape(subtitle)

    return (
        f'<div class="pym-plum-card">'
        f'  <div class="pym-plum-title">{safe_title}</div>'
        f'  <svg width="92" height="92" viewBox="0 0 92 92" role="img" aria-label="{safe_title} {clamped}%">'
        f'    <circle cx="46" cy="46" r="{radius}" fill="none" stroke="rgba(255,255,255,0.22)" stroke-width="8" />'
        f'    <circle cx="46" cy="46" r="{radius}" fill="none" stroke="{ring_color}" stroke-width="8" '
        f'      stroke-linecap="round" stroke-dasharray="{circumference:.2f}" '
        f'      stroke-dashoffset="{offset:.2f}" transform="rotate(-90 46 46)" />'
        f'    <text x="46" y="51" text-anchor="middle" fill="#FFFFFF" font-size="16" font-weight="700">{clamped}%</text>'
        f'  </svg>'
        f'  <div class="pym-plum-sub">{safe_sub}</div>'
        f'</div>'
    )


def render_mini_calendar_html(
    *,
    local_today: date,
    scheduled_dates: set[date],
) -> str:
    """Render a compact month calendar HTML table highlighting today and scheduled days."""
    cal = calendar.Calendar(firstweekday=0)
    weeks = cal.monthdatescalendar(local_today.year, local_today.month)
    month_label = local_today.strftime("%B %Y")

    rows_html: list[str] = []
    for week in weeks:
        cells: list[str] = []
        for day in week:
            if day.month != local_today.month:
                cells.append('<td><span style="opacity:0.35;">' + str(day.day) + "</span></td>")
                continue
            classes = ["pym-day-pill"]
            if day in scheduled_dates:
                classes.append("pym-day-scheduled")
            if day == local_today:
                classes.append("pym-day-today")
            cells.append(f'<td><span class="{" ".join(classes)}">{day.day}</span></td>')
        rows_html.append(f"<tr>{''.join(cells)}</tr>")

    return (
        f'<div class="pym-cal-grid">'
        f'  <div class="pym-cal-month">{html.escape(month_label)}</div>'
        f'  <table class="pym-cal-table">'
        f'    <thead><tr><th>Mo</th><th>Tu</th><th>We</th><th>Th</th><th>Fr</th><th>Sa</th><th>Su</th></tr></thead>'
        f'    <tbody>{"".join(rows_html)}</tbody>'
        f'  </table>'
        f'</div>'
    )


def celebrate_milestone(message: str, *, reduced_motion: bool = False) -> None:
    """Show warm milestone feedback and skip motion effects when reduced_motion is enabled."""
    st.success(message)
    if not reduced_motion:
        st.balloons()
