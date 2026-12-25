"""PyMentor animated landing page and gated learner dashboard entry point."""

from __future__ import annotations

from pathlib import Path as _Path  # PROJECT_ROOT_BOOTSTRAP
import sys as _sys
_ROOT = str(_Path(__file__).resolve().parents[1])
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

import html
import os
import sys
from typing import Any

import streamlit as st
from streamlit.runtime.scriptrunner import get_script_run_ctx

from frontend.components.session import render_app_sidebar
from frontend.components.theme import (
    AMBER_ACCENT,
    MINT_ACCENT,
    PEACH_ACCENT,
    celebrate_milestone,
    get_app_favicon,
    get_favicon_data_uri,
    render_mini_calendar_html,
    render_svg_ring,
)
from backend.models.connection import get_connection
from backend.models.migrations import init_db
from backend.models.queries import get_or_create_user
from backend.services.dashboard import build_dashboard_summary
from backend.services.pdf_export import MissingStudyHoursError, export_latest_approved_syllabus_pdf
from backend.services.reminders import sync_reminders_for_user
from backend.services.rewards import award_syllabus_badge_if_complete
from backend.services.tasks import set_task_status

ONBOARDING_PAGE = "pages/2_Syllabus_Planner.py"
AUTH_PAGE = "pages/0_Auth.py"


def _enter_app() -> None:
    """Route Get Started buttons to the responsive PyMentor authentication page."""
    st.switch_page(AUTH_PAGE)


def _inject_landing_styles(reduced_motion: bool) -> None:
    """Inject creamy #FFF9F0, lavender #E9DDFB, purple #7047D9, plum #24183D, and animations."""
    anim_css = (
        """
        .pym-fade-up, .pym-orb-node, .pym-orbit-ring-outer, .pym-orbit-center, .pym-feat-card, .pym-step-card {
            animation: none !important;
            transition: none !important;
        }
        """
        if reduced_motion
        else """
        @keyframes pym-fade-up {
            0% { opacity: 0; transform: translateY(18px); }
            100% { opacity: 1; transform: translateY(0px); }
        }
        @keyframes pym-orbit-float {
            0%, 100% { transform: translate(-50%, -50%) translateY(0px); }
            50% { transform: translate(-50%, -50%) translateY(-8px); }
        }
        @keyframes pym-orbit-spin {
            from { transform: rotate(0deg); }
            to { transform: rotate(360deg); }
        }
        @keyframes pym-center-pulse {
            0%, 100% { box-shadow: 0 10px 26px rgba(112, 71, 217, 0.22), 0 0 0 0 rgba(253, 224, 71, 0.45); }
            50% { box-shadow: 0 14px 34px rgba(112, 71, 217, 0.34), 0 0 0 12px rgba(253, 224, 71, 0); }
        }
        .pym-fade-up {
            animation: pym-fade-up 0.7s cubic-bezier(0.22, 1, 0.36, 1) both;
        }
        .pym-delay-1 { animation-delay: 0.08s; }
        .pym-delay-2 { animation-delay: 0.16s; }
        .pym-delay-3 { animation-delay: 0.24s; }
        .pym-orbit-ring-outer {
            animation: pym-orbit-spin 36s linear infinite;
        }
        .pym-orbit-center {
            animation: pym-center-pulse 3.6s ease-in-out infinite;
        }
        .pym-orb-node {
            animation: pym-orbit-float 5.0s ease-in-out infinite;
            transition: transform 0.22s ease, box-shadow 0.22s ease;
        }
        .pym-orb-node.orb-1 { animation-delay: 0s; }
        .pym-orb-node.orb-2 { animation-delay: -0.8s; }
        .pym-orb-node.orb-3 { animation-delay: -1.6s; }
        .pym-orb-node.orb-4 { animation-delay: -2.5s; }
        .pym-orb-node.orb-5 { animation-delay: -3.3s; }
        .pym-orb-node.orb-6 { animation-delay: -4.1s; }
        .pym-feat-card, .pym-step-card {
            transition: transform 0.22s ease, box-shadow 0.22s ease;
        }
        .pym-feat-card:hover, .pym-step-card:hover {
            transform: translateY(-4px);
            box-shadow: 0 16px 32px rgba(112, 71, 217, 0.12);
        }
        @media (prefers-reduced-motion: reduce) {
            .pym-fade-up, .pym-orb-node, .pym-orbit-ring-outer, .pym-orbit-center, .pym-feat-card, .pym-step-card {
                animation: none !important;
                transition: none !important;
            }
        }
        """
    )

    st.markdown(
        f"""
        <style>
        /* Hide Streamlit sidebar & collapse toggle on initial marketing landing page */
        [data-testid="stSidebar"],
        [data-testid="stSidebarCollapsedControl"] {{
            display: none !important;
        }}
        [data-testid="stHeader"] {{
            background: transparent;
        }}

        /* Creamy #FFF9F0 + Soft Lavender #E9DDFB background palette */
        [data-testid="stAppViewContainer"] {{
            background: linear-gradient(155deg, #FFF9F0 0%, #F4ECFE 48%, #E9DDFB 100%);
        }}
        [data-testid="stMainBlockContainer"] {{
            background-color: #FFF9F0;
            border: 1px solid #E5D7FA;
            border-radius: 26px;
            padding: 1.4rem 2.1rem 2rem 2.1rem;
            margin: 1rem auto;
            max-width: 1200px;
            box-shadow: 0 18px 46px rgba(36, 24, 61, 0.08);
            color: #24183D;
        }}

        /* Keyboard accessibility focus outlines */
        button:focus-visible, a:focus-visible, [tabindex]:focus-visible {{
            outline: 3px solid #7047D9 !important;
            outline-offset: 2px !important;
        }}

        /* Primary purple & secondary pill buttons */
        div[data-testid="stButton"] > button[kind="primary"] {{
            background-color: #7047D9 !important;
            border: none !important;
            color: #FFFFFF !important;
            border-radius: 999px !important;
            font-weight: 700 !important;
            box-shadow: 0 8px 20px rgba(112, 71, 217, 0.25);
        }}
        div[data-testid="stButton"] > button[kind="primary"]:hover {{
            background-color: #5B35C2 !important;
        }}
        div[data-testid="stButton"] > button[kind="secondary"] {{
            background-color: #FFFFFF !important;
            border: 1.5px solid #D8C8F8 !important;
            color: #24183D !important;
            border-radius: 999px !important;
            font-weight: 600 !important;
        }}
        div[data-testid="stButton"] > button[kind="secondary"]:hover {{
            background-color: #F4ECFE !important;
            border-color: #7047D9 !important;
        }}

        /* Compact Navbar */
        .pym-nav-logo {{
            display: inline-flex;
            align-items: center;
            gap: 0.6rem;
            font-size: 1.28rem;
            font-weight: 800;
            color: #24183D;
            letter-spacing: -0.02em;
            padding-top: 0.2rem;
        }}
        .pym-nav-logo-badge {{
            width: 34px;
            height: 34px;
            border-radius: 10px;
            background: linear-gradient(135deg, #7047D9 0%, #5230A8 100%);
            display: inline-flex;
            align-items: center;
            justify-content: center;
            box-shadow: 0 4px 12px rgba(112, 71, 217, 0.25);
        }}
        .pym-nav-divider {{
            height: 1px;
            background: #EDE2FB;
            margin: 0.35rem 0 1.2rem 0;
        }}

        /* Hero typography & badge */
        .pym-partner-pill {{
            display: inline-flex;
            align-items: center;
            gap: 0.4rem;
            background-color: #E9DDFB;
            color: #4C2B9F;
            border: 1px solid #D4BFFA;
            border-radius: 999px;
            padding: 0.34rem 0.95rem;
            font-size: 0.83rem;
            font-weight: 700;
            margin: 0.4rem 0 0.95rem 0;
        }}
        .pym-hero-title {{
            font-size: clamp(2rem, 3.4vw, 2.85rem);
            font-weight: 900;
            line-height: 1.12;
            color: #24183D;
            margin: 0 0 0.9rem 0;
            letter-spacing: -0.025em;
        }}
        .pym-hero-accent {{
            color: #7047D9;
            text-decoration: underline;
            text-decoration-color: #FDE047;
            text-decoration-thickness: 5px;
            text-underline-offset: 6px;
        }}
        .pym-hero-lead {{
            font-size: 1.05rem;
            line-height: 1.62;
            color: #453663;
            margin: 0 0 1.1rem 0;
            max-width: 34rem;
        }}

        /* Orbital illustration stage (right hero column) */
        .pym-orbit-stage {{
            position: relative;
            width: 100%;
            max-width: 360px;
            aspect-ratio: 1 / 1;
            margin: 0.25rem auto;
            border-radius: 28px;
            background: radial-gradient(circle at 50% 50%, #FFFFFF 0%, #F1E7FE 48%, #E9DDFB 100%);
            border: 1.5px solid #DECFFC;
            box-shadow: 0 16px 38px rgba(112, 71, 217, 0.14);
            overflow: hidden;
        }}
        .pym-orbit-ring-outer {{
            position: absolute;
            inset: 14%;
            border-radius: 999px;
            border: 1.8px dashed rgba(112, 71, 217, 0.36);
        }}
        .pym-orbit-ring-inner {{
            position: absolute;
            inset: 28%;
            border-radius: 999px;
            border: 1.5px solid rgba(250, 204, 21, 0.55);
            background: radial-gradient(circle, rgba(255, 249, 240, 0.92) 0%, rgba(233, 221, 251, 0.25) 100%);
        }}
        .pym-orbit-center {{
            position: absolute;
            left: 50%;
            top: 50%;
            transform: translate(-50%, -50%);
            width: 98px;
            height: 98px;
            border-radius: 26px;
            background: #FFF9F0;
            border: 3px solid #FDE68A;
            display: flex;
            align-items: center;
            justify-content: center;
        }}
        .pym-orb-node {{
            position: absolute;
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            gap: 2px;
            padding: 7px 10px;
            border-radius: 14px;
            background: #FFF9F0;
            border: 1.5px solid #DFD0FB;
            box-shadow: 0 8px 18px rgba(36, 24, 61, 0.11);
            font-size: 0.7rem;
            font-weight: 700;
            color: #24183D;
            white-space: nowrap;
        }}
        .pym-orb-node.orb-1 {{ left: 50%; top: 14%; transform: translate(-50%, -50%); background: #24183D; color: #FFFFFF; border-color: #7047D9; }}
        .pym-orb-node.orb-2 {{ left: 82%; top: 30%; transform: translate(-50%, -50%); }}
        .pym-orb-node.orb-3 {{ left: 84%; top: 68%; transform: translate(-50%, -50%); background: #FEF3C7; border-color: #FCD34D; }}
        .pym-orb-node.orb-4 {{ left: 50%; top: 86%; transform: translate(-50%, -50%); background: #E9DDFB; border-color: #BFA6F7; }}
        .pym-orb-node.orb-5 {{ left: 16%; top: 68%; transform: translate(-50%, -50%); }}
        .pym-orb-node.orb-6 {{ left: 18%; top: 30%; transform: translate(-50%, -50%); background: #FEF9C3; border-color: #FDE047; }}

        {anim_css}

        /* Section headers & feature cards */
        .pym-sec-eyebrow {{
            text-align: center;
            margin-top: 1.7rem;
        }}
        .pym-sec-eyebrow span {{
            display: inline-block;
            background: #E9DDFB;
            color: #5B35C2;
            border-radius: 999px;
            padding: 0.25rem 0.85rem;
            font-size: 0.78rem;
            font-weight: 700;
        }}
        .pym-sec-heading {{
            text-align: center;
            font-size: clamp(1.38rem, 2.3vw, 1.9rem);
            font-weight: 800;
            color: #24183D;
            margin: 0.45rem 0 1rem 0;
        }}
        .pym-sec-heading u {{
            text-decoration-color: #FDE047;
            text-decoration-thickness: 4px;
            text-underline-offset: 5px;
        }}
        .pym-feat-card {{
            background: #FFFFFF;
            border: 1px solid #E7DBFB;
            border-radius: 20px;
            padding: 1.15rem 1.05rem;
            box-shadow: 0 10px 24px rgba(36, 24, 61, 0.06);
            min-height: 205px;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            margin-bottom: 0.45rem;
        }}
        .pym-feat-illu {{
            width: 56px;
            height: 56px;
            border-radius: 16px;
            background: linear-gradient(135deg, #E9DDFB 0%, #FFF9F0 100%);
            border: 1px solid #DECFFC;
            display: flex;
            align-items: center;
            justify-content: center;
            margin-bottom: 0.7rem;
        }}
        .pym-feat-title {{
            font-size: 1.04rem;
            font-weight: 800;
            color: #24183D;
            margin-bottom: 0.3rem;
        }}
        .pym-feat-desc {{
            font-size: 0.87rem;
            line-height: 1.48;
            color: #4D3D6E;
        }}

        /* 4-Step Learning Journey cards */
        .pym-step-card {{
            background: linear-gradient(180deg, #FFFFFF 0%, #FAF5FF 100%);
            border: 1px solid #E6D8FA;
            border-radius: 18px;
            padding: 1rem 0.9rem;
            text-align: center;
            box-shadow: 0 8px 20px rgba(36, 24, 61, 0.05);
            min-height: 145px;
        }}
        .pym-step-badge {{
            display: inline-flex;
            align-items: center;
            justify-content: center;
            width: 28px;
            height: 28px;
            border-radius: 999px;
            background: #7047D9;
            color: #FFFFFF;
            font-weight: 800;
            font-size: 0.82rem;
            border: 2px solid #FDE047;
            margin-bottom: 0.45rem;
        }}
        .pym-step-title {{
            font-size: 0.95rem;
            font-weight: 800;
            color: #24183D;
            margin-bottom: 0.2rem;
        }}
        .pym-step-sub {{
            font-size: 0.81rem;
            color: #534275;
            line-height: 1.4;
        }}

        /* Final purple CTA banner */
        .pym-cta-banner {{
            background: linear-gradient(125deg, #24183D 0%, #5531B5 55%, #7047D9 100%);
            border-radius: 24px;
            padding: 1.75rem 1.85rem;
            color: #FFFFFF;
            box-shadow: 0 14px 34px rgba(36, 24, 61, 0.2);
            margin-top: 1.65rem;
            margin-bottom: 0.7rem;
        }}
        .pym-cta-banner h2 {{
            color: #FFFFFF;
            font-size: clamp(1.45rem, 2.5vw, 2rem);
            font-weight: 900;
            margin: 0 0 0.45rem 0;
        }}
        .pym-cta-banner .pym-butter {{
            color: #FDE047;
        }}
        .pym-cta-banner p {{
            color: #EDE4FF;
            margin: 0;
            font-size: 0.96rem;
            max-width: 34rem;
        }}

        /* Butter-yellow button wrapper */
        .pym-butter-btn div[data-testid="stButton"] > button {{
            background-color: #FDE047 !important;
            color: #24183D !important;
            border: 2px solid #FEF08A !important;
            border-radius: 999px !important;
            font-weight: 800 !important;
            box-shadow: 0 8px 20px rgba(0, 0, 0, 0.18);
        }}
        .pym-butter-btn div[data-testid="stButton"] > button:hover {{
            background-color: #FACC15 !important;
        }}

        /* Honest simple footer */
        .pym-footer {{
            border-top: 1px solid #E9DDFB;
            margin-top: 1.4rem;
            padding-top: 0.95rem;
            display: flex;
            flex-wrap: wrap;
            justify-content: space-between;
            gap: 0.6rem;
            font-size: 0.82rem;
            color: #534275;
        }}

        @media (max-width: 768px) {{
            [data-testid="stMainBlockContainer"] {{
                padding: 1rem 0.9rem 1.4rem 0.9rem;
                border-radius: 16px;
                margin: 0.35rem auto;
            }}
            .pym-orbit-stage {{
                max-width: 280px;
            }}
            .pym-orbit-center {{
                width: 74px;
                height: 74px;
            }}
            .pym-orb-node {{
                font-size: 0.62rem;
                padding: 5px 7px;
            }}
            .pym-feat-card {{
                min-height: auto;
            }}
            .pym-cta-banner {{
                padding: 1.25rem 1.1rem;
            }}
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def _render_landing_navbar() -> None:
    icon_uri = get_favicon_data_uri()
    logo_inner = (
        f'<img src="{icon_uri}" alt="" aria-hidden="true" '
        f'style="width:26px;height:26px;border-radius:7px;" />'
        if icon_uri
        else "🐍"
    )

    nav_logo, nav_help, nav_contact, nav_cta = st.columns([3.4, 1.05, 1.15, 1.6])
    with nav_logo:
        st.markdown(
            f'<nav aria-label="Primary Navigation" class="pym-nav-logo">'
            f'  <span class="pym-nav-logo-badge">{logo_inner}</span>'
            f'  <span>PyMentor</span>'
            f'</nav>',
            unsafe_allow_html=True,
        )
    with nav_help:
        if st.button("Help", key="nav_help_btn", type="secondary", use_container_width=True):
            st.session_state["landing_nav_notice"] = (
                None if st.session_state.get("landing_nav_notice") == "help" else "help"
            )
    with nav_contact:
        if st.button("Contact", key="nav_contact_btn", type="secondary", use_container_width=True):
            st.session_state["landing_nav_notice"] = (
                None if st.session_state.get("landing_nav_notice") == "contact" else "contact"
            )
    with nav_cta:
        if st.button("Get Started →", key="nav_get_started_btn", type="primary", use_container_width=True):
            _enter_app()

    st.markdown('<div class="pym-nav-divider"></div>', unsafe_allow_html=True)

    notice_kind = st.session_state.get("landing_nav_notice")
    if notice_kind == "help":
        with st.container(border=True):
            c_msg, c_act = st.columns([3.5, 1.5])
            c_msg.info(
                "**Help Destination Notice:** A dedicated Help Center page does not exist in PyMentor yet. "
                "For Python Q&A assistance, open **AI Mentor**."
            )
            if c_act.button("Open AI Mentor", key="nav_help_open_mentor", use_container_width=True):
                st.session_state["pym_entered_app"] = True
                st.switch_page("pages/1_AI_Mentor.py")
    elif notice_kind == "contact":
        st.info(
            "**Contact Destination Notice:** No dedicated Contact / Support email or form is configured "
            "in this local PyMentor build yet."
        )


def _orbital_illustration_html() -> str:
    icon_uri = get_favicon_data_uri()
    center_mark = (
        f'<img src="{icon_uri}" alt="Python logo" style="width:74px;height:74px;border-radius:18px;" />'
        if icon_uri
        else (
            '<svg width="58" height="58" viewBox="0 0 64 64" role="img" aria-label="Python logo">'
            '<rect x="14" y="8" width="24" height="22" rx="9" fill="#3776AB"/>'
            '<circle cx="22" cy="15" r="2.8" fill="#FFF9F0"/>'
            '<rect x="26" y="34" width="24" height="22" rx="9" fill="#FACC15"/>'
            '<circle cx="42" cy="49" r="2.8" fill="#24183D"/>'
            '</svg>'
        )
    )
    return (
        '<div class="pym-orbit-stage pym-fade-up pym-delay-2" aria-label="PyMentor orbital learning tools illustration">'
        '  <div class="pym-orbit-ring-outer" aria-hidden="true"></div>'
        '  <div class="pym-orbit-ring-inner" aria-hidden="true"></div>'
        f'  <div class="pym-orbit-center">{center_mark}</div>'
        '  <div class="pym-orb-node orb-1" aria-hidden="true"><span>&lt;/&gt;</span><span>Code</span></div>'
        '  <div class="pym-orb-node orb-2" aria-hidden="true"><span>🗄️</span><span>Database</span></div>'
        '  <div class="pym-orb-node orb-3" aria-hidden="true"><span>☁️</span><span>Cloud</span></div>'
        '  <div class="pym-orb-node orb-4" aria-hidden="true"><span>🤖</span><span>AI Mentor</span></div>'
        '  <div class="pym-orb-node orb-5" aria-hidden="true"><span>📊</span><span>Analytics</span></div>'
        '  <div class="pym-orb-node orb-6" aria-hidden="true"><span>📝</span><span>Quiz</span></div>'
        '</div>'
    )


def _render_hero_section() -> None:
    col_left, col_right = st.columns([1.22, 1.0], gap="large")

    with col_left:
        st.markdown(
            '<div class="pym-fade-up">'
            '  <div class="pym-partner-pill">★ Your Python Learning Partner</div>'
            '  <h1 class="pym-hero-title pym-delay-1">'
            '  Start Learning.<br>'
            '  Start Building <span class="pym-hero-accent">Your Career.</span>'
            '  </h1>'
            '  <p class="pym-hero-lead pym-delay-2">'
            '  Master Python with structured interactive lessons, hands-on local coding practice, '
            '  and step-by-step AI hints tailored to your pace.'
            '  </p>'
            '</div>',
            unsafe_allow_html=True,
        )
        c1, _ = st.columns([1.4, 2.0])
        with c1:
            if st.button("Get Started →", key="hero_get_started_btn", type="primary", use_container_width=True):
                _enter_app()

    with col_right:
        st.markdown(_orbital_illustration_html(), unsafe_allow_html=True)


def _feature_svg(kind: str) -> str:
    if kind == "lessons":
        return (
            '<svg width="30" height="30" viewBox="0 0 24 24" fill="none" aria-hidden="true">'
            '<rect x="3" y="4" width="18" height="12" rx="2" stroke="#7047D9" stroke-width="2" fill="#FFF9F0"/>'
            '<path d="M2 19h20" stroke="#24183D" stroke-width="2" stroke-linecap="round"/>'
            '<path d="M8 9h8M8 12h5" stroke="#F59E0B" stroke-width="2" stroke-linecap="round"/>'
            '</svg>'
        )
    if kind == "practice":
        return (
            '<svg width="30" height="30" viewBox="0 0 24 24" fill="none" aria-hidden="true">'
            '<rect x="3" y="4" width="18" height="16" rx="3" fill="#24183D"/>'
            '<path d="M8 10l-2.5 2L8 14M16 10l2.5 2L16 14M13 9l-2 6" stroke="#FDE047" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>'
            '</svg>'
        )
    if kind == "hints":
        return (
            '<svg width="30" height="30" viewBox="0 0 24 24" fill="none" aria-hidden="true">'
            '<rect x="4" y="6" width="16" height="12" rx="6" fill="#7047D9"/>'
            '<circle cx="9.5" cy="12" r="1.7" fill="#FDE047"/>'
            '<circle cx="14.5" cy="12" r="1.7" fill="#FDE047"/>'
            '<path d="M12 3v3" stroke="#7047D9" stroke-width="2" stroke-linecap="round"/>'
            '</svg>'
        )
    return (
        '<svg width="30" height="30" viewBox="0 0 24 24" fill="none" aria-hidden="true">'
        '<path d="M8 5h8v5a4 4 0 01-8 0V5z" fill="#FACC15" stroke="#24183D" stroke-width="1.6"/>'
        '<path d="M12 14v4M8.5 20h7" stroke="#7047D9" stroke-width="2" stroke-linecap="round"/>'
        '</svg>'
    )


def _render_feature_cards() -> None:
    st.markdown(
        '<div class="pym-sec-eyebrow"><span>Why PyMentor?</span></div>'
        '<h2 class="pym-sec-heading">Everything You Need to <u>Master Python</u></h2>',
        unsafe_allow_html=True,
    )

    cards = [
        (
            "lessons",
            "Interactive Lessons",
            "Follow clear topic notes matched to your approved syllabus and Python skill level.",
            "Explore Lessons",
            ONBOARDING_PAGE,
        ),
        (
            "practice",
            "Code Practice",
            "Write and run Python locally with custom inputs, temp files, and automated test cases.",
            "Practice Coding",
            "pages/4_Coding_Workspace.py",
        ),
        (
            "hints",
            "AI Hints",
            "Ask PyMentor whenever you are stuck for grounded hints that explain why errors happen.",
            "Ask AI Mentor",
            "pages/1_AI_Mentor.py",
        ),
        (
            "assessments",
            "Assessments",
            "Test weekly concepts with coding & output checks and earn badges and certificates.",
            "View Assessments",
            "pages/5_Weekly_Assessment.py",
        ),
    ]

    cols = st.columns(4, gap="medium")
    for idx, (kind, title, desc, btn_label, target_page) in enumerate(cards):
        with cols[idx]:
            st.markdown(
                f'<div class="pym-feat-card pym-fade-up pym-delay-{(idx % 3) + 1}">'
                f'  <div>'
                f'    <div class="pym-feat-illu">{_feature_svg(kind)}</div>'
                f'    <div class="pym-feat-title">{html.escape(title)}</div>'
                f'    <div class="pym-feat-desc">{html.escape(desc)}</div>'
                f'  </div>'
                f'</div>',
                unsafe_allow_html=True,
            )
            if st.button(f"{btn_label} →", key=f"feat_btn_{kind}", type="secondary", use_container_width=True):
                st.session_state["pym_entered_app"] = True
                st.switch_page(target_page)


def _render_learning_journey() -> None:
    st.markdown(
        '<div class="pym-sec-eyebrow"><span>Simple Steps</span></div>'
        '<h2 class="pym-sec-heading">Your Python <u>Learning Journey</u></h2>',
        unsafe_allow_html=True,
    )
    steps = [
        ("1", "Approve Your Plan", "Tell PyMentor your goal and customize your Python roadmap."),
        ("2", "Stay on Schedule", "Track daily tasks on your timezone calendar with gentle reminders."),
        ("3", "Code with AI Hints", "Run exercises locally, debug errors, and build confidence."),
        ("4", "Assess & Earn", "Take weekly checks, unlock badges, and earn course certificates."),
    ]
    cols = st.columns(4, gap="medium")
    for col, (num, title, sub) in zip(cols, steps, strict=True):
        with col:
            st.markdown(
                f'<div class="pym-step-card">'
                f'  <div class="pym-step-badge">{num}</div>'
                f'  <div class="pym-step-title">{html.escape(title)}</div>'
                f'  <div class="pym-step-sub">{html.escape(sub)}</div>'
                f'</div>',
                unsafe_allow_html=True,
            )


def _render_final_cta_banner() -> None:
    st.markdown(
        '<section class="pym-cta-banner" aria-label="Get Started Banner">'
        '  <h2>Dream. Code. <span class="pym-butter">Achieve.</span></h2>'
        '  <p>With PyMentor, you are not only memorizing syntax — you are building real Python problem-solving habits step by step.</p>'
        '</section>',
        unsafe_allow_html=True,
    )
    st.markdown('<div class="pym-butter-btn">', unsafe_allow_html=True)
    c_btn, _ = st.columns([1.4, 3.0])
    with c_btn:
        if st.button("Get Started Free →", key="banner_get_started_btn", use_container_width=True):
            _enter_app()
    st.markdown("</div>", unsafe_allow_html=True)


def _render_footer() -> None:
    st.markdown(
        '<footer class="pym-footer">'
        '  <span><strong>PyMentor</strong> • Personalized Python Learning Platform (Free Core Learning)</span>'
        '  <span>Onboarding: Syllabus Planner • Support: Use Help &amp; Contact in the top bar for availability</span>'
        '</footer>',
        unsafe_allow_html=True,
    )


def _render_landing_page(reduced_motion: bool) -> None:
    """Render ONLY the animated creamy-lavender landing page until Get Started is clicked."""
    _inject_landing_styles(reduced_motion=reduced_motion)
    _render_landing_navbar()
    _render_hero_section()
    _render_feature_cards()
    _render_learning_journey()
    _render_final_cta_banner()
    _render_footer()


# ---------------------------------------------------------------------------
# Active Learner Dashboard View (Opened AFTER clicking Get Started)
# ---------------------------------------------------------------------------


def _render_top_header(summary: dict[str, Any]) -> None:
    user = summary["user"]
    display_name = str(user.get("display_name") or user["username"]).upper()
    due_count = len(summary["due_reminders"])
    active_syl = summary["active_syllabus"]

    col_greet, col_home, col_bell, col_cta = st.columns([3.8, 1.1, 1.3, 1.8])
    with col_greet:
        st.markdown(
            f'<h1 class="pym-greeting">HELLO, {html.escape(display_name)}!</h1>',
            unsafe_allow_html=True,
        )
        if active_syl is not None:
            st.markdown(
                f'<div class="pym-subgreeting">Active Syllabus: <strong>{html.escape(active_syl["title"])}</strong> '
                f'(v{active_syl["version"]}) • {html.escape(user["iana_timezone"])}</div>',
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                '<div class="pym-subgreeting">Welcome to PyMentor — create your personalized Python syllabus to begin.</div>',
                unsafe_allow_html=True,
            )

    with col_home:
        if st.button("🏠 Home", key="dash_back_landing", use_container_width=True):
            st.session_state["pym_entered_app"] = False
            st.switch_page("app.py")

    with col_bell:
        bell_label = f"🔔 {due_count} Due" if due_count else "🔔 0 Due"
        if st.button(bell_label, key="dash_bell_btn", use_container_width=True):
            st.switch_page("pages/3_Calendar_and_Reminders.py")

    with col_cta:
        if active_syl is not None:
            if st.button("Continue Learning ▶", type="primary", key="dash_continue_btn", use_container_width=True):
                next_sessions = summary.get("next_sessions") or []
                if next_sessions:
                    st.session_state["workspace_topic_id"] = int(next_sessions[0]["topic_id"])
                    st.session_state["workspace_task_id"] = int(next_sessions[0]["id"])
                st.switch_page("pages/4_Coding_Workspace.py")
        else:
            if st.button("Create syllabus", type="primary", key="dash_create_top_btn", use_container_width=True):
                st.switch_page(ONBOARDING_PAGE)


def _render_empty_welcome() -> None:
    st.markdown(
        '<div class="pym-card">'
        '  <div class="pym-card-title">Start Your Free Python Learning Journey</div>'
        '  <p style="color:#251C2B; margin-bottom:0.6rem;">'
        '    You do not have an approved syllabus yet. Chat with PyMentor about your goals '
        '    and approve a personalized plan to unlock daily tasks, progress tracking, and badges.'
        '  </p>'
        '</div>',
        unsafe_allow_html=True,
    )
    c1, c2 = st.columns(2)
    with c1:
        if st.button("Create syllabus", type="primary", key="empty_create_syl", use_container_width=True):
            st.switch_page(ONBOARDING_PAGE)
    with c2:
        if st.button("Open AI Mentor", key="empty_open_mentor", use_container_width=True):
            st.switch_page("pages/1_AI_Mentor.py")


def _render_today_tasks_card(summary: dict[str, Any]) -> None:
    user = summary["user"]
    buckets = summary["buckets"]
    actionable = [*buckets["overdue"], *buckets["today"]]

    with st.container(border=True):
        st.markdown('<div class="pym-card-title">Today\'s Tasks</div>', unsafe_allow_html=True)
        if not actionable:
            st.caption("No overdue or due-today tasks right now. Great job staying on track!")
        else:
            for task in actionable[:4]:
                task_id = int(task["id"])
                is_overdue = task in buckets["overdue"]
                badge_cls = "pym-tag-peach" if is_overdue else "pym-tag-mint"
                badge_txt = "Overdue" if is_overdue else "Today"
                due_time = task["local_due_dt"].strftime("%b %d, %H:%M")

                c_txt, c_btn = st.columns([3.2, 1.5])
                with c_txt:
                    st.markdown(
                        f'<div class="pym-pill">'
                        f'  <div>'
                        f'    <div class="pym-pill-title">{html.escape(task["title"])}</div>'
                        f'    <div class="pym-pill-meta">{html.escape(task["topic_title"])} • {due_time}</div>'
                        f'  </div>'
                        f'  <span class="pym-badge-tag {badge_cls}">{badge_txt}</span>'
                        f'</div>',
                        unsafe_allow_html=True,
                    )
                with c_btn:
                    if st.button("Complete task", key=f"dash_done_{task_id}", use_container_width=True):
                        conn = get_connection()
                        try:
                            set_task_status(
                                conn,
                                owner_id=int(user["id"]),
                                task_id=task_id,
                                status="completed",
                            )
                            sync_reminders_for_user(conn, owner_id=int(user["id"]))
                            syl_id = int(task["syllabus_id"])
                            newly = award_syllabus_badge_if_complete(
                                conn,
                                learner_id=int(user["id"]),
                                syllabus_id=syl_id,
                            )
                            if newly:
                                st.session_state["just_awarded_badge"] = True
                            st.rerun()
                        finally:
                            conn.close()

        if st.button("See full calendar >", key="dash_see_cal", use_container_width=True):
            st.switch_page("pages/3_Calendar_and_Reminders.py")


def _render_assessment_card(summary: dict[str, Any]) -> None:
    assess = summary.get("assessment_summary") or {}
    next_week = assess.get("next_week")
    latest_sub = assess.get("latest_submitted")
    latest_score = int(assess.get("latest_score") or 0)

    with st.container(border=True):
        st.markdown('<div class="pym-card-title">Weekly Assessment</div>', unsafe_allow_html=True)
        if next_week is None:
            st.caption("Approve a syllabus with scheduled tasks to unlock weekly assessments.")
        else:
            wk_num = int(next_week["week_number"])
            due_str = next_week["deadline_local_dt"].strftime("%b %d, %H:%M")
            sub_meta = (
                f"Latest score: {latest_score}% • "
                if latest_sub is not None
                else "Not submitted yet • "
            )
            status_tag = (
                f'<span class="pym-badge-tag pym-tag-mint">{latest_score}%</span>'
                if latest_sub is not None and next_week.get("assessment") and next_week["assessment"].get("status") == "submitted"
                else f'<span class="pym-badge-tag pym-tag-amber">Week {wk_num}</span>'
            )
            st.markdown(
                f'<div class="pym-pill">'
                f'  <div>'
                f'    <div class="pym-pill-title">Week {wk_num} Python Assessment</div>'
                f'    <div class="pym-pill-meta">{sub_meta}Deadline: {due_str}</div>'
                f'  </div>'
                f'  {status_tag}'
                f'</div>',
                unsafe_allow_html=True,
            )
            st.caption(
                f"Topics: {', '.join(next_week['topic_titles'][:2])}"
                + ("..." if len(next_week["topic_titles"]) > 2 else "")
            )
            if st.button("Open Weekly Assessment", type="primary", key="dash_open_assess", use_container_width=True):
                st.session_state["assessment_selected_week"] = wk_num
                st.switch_page("pages/5_Weekly_Assessment.py")


def _render_schedule_card(summary: dict[str, Any]) -> None:
    local_today = summary["local_today"]
    next_sessions = summary["next_sessions"]
    scheduled_days = summary["scheduled_dates_in_month"]

    with st.container(border=True):
        st.markdown('<div class="pym-card-title">My Schedule</div>', unsafe_allow_html=True)
        cal_col, list_col = st.columns([1.05, 1.35], gap="small")
        with cal_col:
            st.markdown(
                render_mini_calendar_html(
                    local_today=local_today,
                    scheduled_dates=scheduled_days,
                ),
                unsafe_allow_html=True,
            )
        with list_col:
            if not next_sessions:
                st.caption("No upcoming sessions queued.")
            else:
                for task in next_sessions:
                    dt_local = task["local_due_dt"]
                    day_num = dt_local.strftime("%d")
                    time_txt = dt_local.strftime("%b %d • %H:%M")
                    st.markdown(
                        f'<div class="pym-pill">'
                        f'  <div style="display:flex; align-items:center; gap:0.65rem;">'
                        f'    <div style="background:#6D28D9; color:#FFF; font-weight:700; '
                        f'         border-radius:10px; padding:0.25rem 0.55rem; font-size:0.82rem;">{day_num}</div>'
                        f'    <div>'
                        f'      <div class="pym-pill-title">{html.escape(task["title"])}</div>'
                        f'      <div class="pym-pill-meta">{html.escape(task["topic_title"])} • {time_txt}</div>'
                        f'    </div>'
                        f'  </div>'
                        f'</div>',
                        unsafe_allow_html=True,
                    )


def _render_topic_progress_card(summary: dict[str, Any]) -> None:
    prog = summary["progress"]
    topics = prog.get("topics") or []
    with st.container(border=True):
        st.markdown(
            f'<div class="pym-card-title">Topic-Wise Progress ({prog["completed_tasks"]}/{prog["total_tasks"]} required • {prog["percent"]}%)</div>',
            unsafe_allow_html=True,
        )
        if not topics:
            st.caption("No syllabus topics yet.")
            return

        for tp in topics:
            c_left, c_right = st.columns([3.0, 1.3])
            with c_left:
                rem = int(tp["remaining"])
                rem_txt = "All done" if rem == 0 else f"{rem} task(s) left"
                st.markdown(
                    f"**{tp['order_index'] + 1}. {tp['title']}** — {tp['completed']}/{tp['total']} ({tp['percent']}%) • *{rem_txt}*"
                )
                st.progress(tp["percent"] / 100.0)
            with c_right:
                if st.button("Open lesson", key=f"dash_topic_{tp['topic_id']}", use_container_width=True):
                    st.session_state["workspace_topic_id"] = int(tp["topic_id"])
                    st.switch_page("pages/4_Coding_Workspace.py")


def _render_right_rail(summary: dict[str, Any]) -> None:
    prog = summary["progress"]
    week = summary["week_progress"]
    badges = summary["badges"]
    milestone_badges = summary.get("milestone_badges") or []
    weekly_badges = summary.get("weekly_badges") or []
    course_certs = summary.get("course_certificates") or []
    credits_total = int(summary["credits_total"])
    credit_history = summary.get("credit_history") or []
    assess = summary.get("assessment_summary") or {}
    latest_score = int(assess.get("latest_score") or 0)
    latest_sub = assess.get("latest_submitted")
    assess_subtitle = (
        f"Week {latest_sub['week_number']} • {latest_score}%"
        if latest_sub is not None
        else "No submitted score yet"
    )

    st.markdown('<div class="pym-rail-wrap">', unsafe_allow_html=True)
    st.markdown(
        render_svg_ring(
            percent=int(prog["percent"]),
            title="Syllabus Completion",
            subtitle=f"{prog['completed_tasks']} / {prog['total_tasks']} required tasks",
            ring_color=PEACH_ACCENT,
        ),
        unsafe_allow_html=True,
    )
    st.markdown(
        render_svg_ring(
            percent=int(week["percent"]),
            title="This Week's Tasks",
            subtitle=f"{week['completed']} / {week['total']} tasks this week",
            ring_color=MINT_ACCENT,
        ),
        unsafe_allow_html=True,
    )
    st.markdown(
        render_svg_ring(
            percent=latest_score,
            title="Weekly Assessment",
            subtitle=assess_subtitle,
            ring_color=AMBER_ACCENT,
        ),
        unsafe_allow_html=True,
    )

    reward_lines_list: list[str] = []
    for b in badges:
        reward_lines_list.append(
            f'<div style="font-size:0.78rem; color:#D1FAE5; margin-top:0.2rem;">🏅 {html.escape(b["title"])} ({html.escape(b["syllabus_title"])})</div>'
        )
    for mb in milestone_badges:
        reward_lines_list.append(
            f'<div style="font-size:0.78rem; color:#FDE68A; margin-top:0.2rem;">🌟 {html.escape(mb["title"])}</div>'
        )
    for wb in weekly_badges:
        reward_lines_list.append(
            f'<div style="font-size:0.78rem; color:#E0E7FF; margin-top:0.2rem;">🎖️ Week {wb["week_number"]}: {html.escape(wb["tier_label"])} ({wb["credits_at_issue"]} cr)</div>'
        )
    for cc in course_certs:
        reward_lines_list.append(
            f'<div style="font-size:0.78rem; color:#D1FAE5; margin-top:0.2rem;">📜 Course Certificate: {html.escape(cc["course_name"])}</div>'
        )
    badge_lines = (
        "".join(reward_lines_list)
        or '<div style="font-size:0.78rem; color:#F3EBF5;">Complete week or course tasks to unlock badges & certificates!</div>'
    )
    total_awards = len(badges) + len(milestone_badges) + len(weekly_badges) + len(course_certs)
    st.markdown(
        f'<div class="pym-plum-card">'
        f'  <div class="pym-plum-title">Rewards, Badges & Certificates</div>'
        f'  <div class="pym-plum-sub">Cheerful Credits: <strong>{credits_total}</strong> • Awards: <strong>{total_awards}</strong></div>'
        f'  {badge_lines}'
        f'</div>',
        unsafe_allow_html=True,
    )
    if st.button("Badges & Certificates", key="rail_open_creds", use_container_width=True):
        st.switch_page("pages/5_Weekly_Assessment.py")

    with st.expander(f"Credit Ledger History ({credits_total} cr)", expanded=False):
        if not credit_history:
            st.caption("No credit entries yet.")
        else:
            for item in credit_history:
                delta = int(item["delta"])
                sign = f"+{delta}" if delta > 0 else str(delta)
                st.markdown(
                    f"**{sign} cr** (bal: {item['balance_after']}) — {item['reason']}  \n"
                    f"<span style='font-size:0.75rem; color:#6B5B73;'>{str(item['created_at_utc'])[:16]} UTC</span>",
                    unsafe_allow_html=True,
                )

    if summary["active_syllabus"] is not None:
        conn = get_connection()
        try:
            pdf_bytes, pdf_filename = export_latest_approved_syllabus_pdf(
                conn,
                owner_id=int(summary["user"]["id"]),
                iana_timezone=str(summary["user"]["iana_timezone"]),
            )
            st.download_button(
                "Download syllabus PDF",
                data=pdf_bytes,
                file_name=pdf_filename,
                mime="application/pdf",
                type="primary",
                key="rail_download_pdf",
                use_container_width=True,
            )
        except MissingStudyHoursError:
            if st.button("Enter Study Hours for PDF", key="rail_fix_hours", use_container_width=True):
                st.switch_page(ONBOARDING_PAGE)
        finally:
            conn.close()
    else:
        if st.button("Create syllabus", key="rail_create_syl", use_container_width=True):
            st.switch_page(ONBOARDING_PAGE)
    st.markdown("</div>", unsafe_allow_html=True)


def _render_dashboard_view() -> None:
    """Render the full PyMentor Dashboard once learner enters the app via Get Started."""
    ctx = render_app_sidebar(active_page="dashboard")
    user = ctx["user"]

    if st.session_state.pop("just_awarded_badge", False):
        celebrate_milestone(
            "Milestone achieved! You earned the 'Syllabus Completed' badge!",
            reduced_motion=bool(user.get("reduced_motion", 0)),
        )

    conn = get_connection()
    try:
        summary = build_dashboard_summary(conn, user=user)
    finally:
        conn.close()

    _render_top_header(summary)

    supportive_advice = summary.get("supportive_advice") or []
    if supportive_advice:
        with st.container(border=True):
            st.markdown("**Supportive Study Suggestions** (all lessons, hints, and assessments stay 100% free)")
            for tip in supportive_advice:
                st.info(tip)

    left_col, right_col = st.columns([1.85, 1.0], gap="medium")
    with left_col:
        if summary["active_syllabus"] is None:
            _render_empty_welcome()
        else:
            row1_l, row1_r = st.columns(2, gap="small")
            with row1_l:
                _render_today_tasks_card(summary)
            with row1_r:
                _render_assessment_card(summary)

            _render_schedule_card(summary)
            _render_topic_progress_card(summary)

    with right_col:
        _render_right_rail(summary)


def main() -> None:
    """Show animated Landing Page first; open Dashboard ONLY after verified login."""
    st.set_page_config(
        page_title="PyMentor — Your Python Learning Partner",
        page_icon=get_app_favicon(),
        layout="wide",
    )

    entered = bool(st.session_state.get("pym_entered_app", False))
    authenticated = bool(st.session_state.get("pym_authenticated", False))
    if not (entered and authenticated):
        init_db()
        conn = get_connection()
        try:
            active_username = str(st.session_state.get("active_username", "learner1"))
            user = get_or_create_user(conn, username=active_username)
        finally:
            conn.close()
        _render_landing_page(reduced_motion=bool(user.get("reduced_motion", 0)))
    else:
        _render_dashboard_view()


if __name__ == "__main__":
    if get_script_run_ctx() is None:
        from streamlit.web import cli as stcli

        sys.argv = [
            "streamlit",
            "run",
            os.path.abspath(__file__),
            "--server.port",
            "8501",
            "--server.address",
            "localhost",
        ]
        raise SystemExit(stcli.main())
    main()
