"""Responsive PyMentor Authentication page (Email & Strong-Password Login / Sign Up)."""

from __future__ import annotations

from pathlib import Path as _Path  # PROJECT_ROOT_BOOTSTRAP
import sys as _sys
_ROOT = str(_Path(__file__).resolve().parents[2])
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

import html
import streamlit as st

from frontend.components.theme import get_app_favicon, get_favicon_data_uri
from backend.models.connection import get_connection
from backend.models.migrations import init_db
from backend.services.auth import (
    authenticate_learner,
    check_password_rules,
    register_learner,
    validate_email,
)


def _inject_auth_styles() -> None:
    st.markdown(
        """
        <style>
        /* Keep Auth screen clean & sidebar-free like the landing page */
        [data-testid="stSidebar"],
        [data-testid="stSidebarCollapsedControl"] {
            display: none !important;
        }
        [data-testid="stHeader"] {
            background: transparent;
        }
        [data-testid="stAppViewContainer"] {
            background: linear-gradient(145deg, #FFF9F0 0%, #F1E8FE 50%, #E9DDFB 100%);
        }
        [data-testid="stMainBlockContainer"] {
            background-color: #FFF9F0;
            border: 1px solid #E4D4FB;
            border-radius: 26px;
            padding: 1.5rem 2rem 2rem 2rem;
            margin: 1rem auto;
            max-width: 1120px;
            box-shadow: 0 20px 50px rgba(36, 24, 61, 0.10);
            color: #24183D;
        }

        button:focus-visible, input:focus-visible {
            outline: 3px solid #7047D9 !important;
            outline-offset: 2px !important;
        }

        div[data-testid="stButton"] > button[kind="primary"],
        div[data-testid="stFormSubmitButton"] > button[kind="primary"] {
            background: linear-gradient(135deg, #7047D9 0%, #5831C4 100%) !important;
            border: none !important;
            color: #FFFFFF !important;
            border-radius: 999px !important;
            font-weight: 700 !important;
            box-shadow: 0 8px 20px rgba(112, 71, 217, 0.25);
        }
        div[data-testid="stButton"] > button[kind="primary"]:hover,
        div[data-testid="stFormSubmitButton"] > button[kind="primary"]:hover {
            background: linear-gradient(135deg, #5B35C2 0%, #4924A8 100%) !important;
        }
        [data-testid="stForm"] {
            border: none !important;
            padding: 0 !important;
            background: transparent !important;
        }
        div[data-testid="stButton"] > button[kind="secondary"] {
            background-color: #FFFFFF !important;
            border: 1.5px solid #DED0FA !important;
            color: #24183D !important;
            border-radius: 999px !important;
            font-weight: 600 !important;
        }
        div[data-testid="stButton"] > button[kind="secondary"]:hover {
            background-color: #F4ECFE !important;
            border-color: #7047D9 !important;
        }

        /* Clean input rounding matching cream/lavender aesthetic */
        div[data-testid="stTextInput"] input {
            background-color: #FFFFFF !important;
            border-radius: 999px !important;
            border: 1.5px solid #DFD2FA !important;
            color: #24183D !important;
            padding: 0.55rem 1rem !important;
        }
        div[data-testid="stTextInput"] input:focus {
            border-color: #7047D9 !important;
        }

        .pym-auth-brand {
            display: flex;
            align-items: center;
            gap: 0.65rem;
            font-weight: 800;
            font-size: 1.25rem;
            color: #24183D;
        }
        .pym-auth-tagline {
            color: #6B5B8A;
            font-size: 0.82rem;
            font-weight: 600;
            border-left: 1.5px solid #DFD2FA;
            padding-left: 0.65rem;
        }
        .pym-auth-heading {
            font-size: 1.85rem;
            font-weight: 900;
            color: #24183D;
            margin: 0.7rem 0 0.2rem 0;
        }
        .pym-auth-sub {
            color: #544375;
            font-size: 0.94rem;
            margin-bottom: 0.85rem;
        }

        /* Live password strength box */
        .pym-pw-box {
            background: #F6F1FE;
            border: 1px solid #E2D5FA;
            border-radius: 16px;
            padding: 0.75rem 0.95rem;
            margin: 0.35rem 0 0.85rem 0;
            font-size: 0.82rem;
        }
        .pym-pw-title {
            font-weight: 700;
            color: #24183D;
            margin-bottom: 0.35rem;
        }
        .pym-pw-ok { color: #15803D; font-weight: 600; margin: 0.14rem 0; }
        .pym-pw-miss { color: #5E4E7D; margin: 0.14rem 0; }

        .pym-or-divider {
            display: flex;
            align-items: center;
            text-align: center;
            color: #6E5E8D;
            font-size: 0.82rem;
            font-weight: 600;
            margin: 0.85rem 0 0.75rem 0;
        }
        .pym-or-divider::before,
        .pym-or-divider::after {
            content: "";
            flex: 1;
            border-bottom: 1px solid #E5D9FB;
        }
        .pym-or-divider span {
            padding: 0 0.75rem;
        }

        /* Right playful illustration panel */
        .pym-auth-art-card {
            background: radial-gradient(circle at 50% 35%, #FFFFFF 0%, #EFE5FE 55%, #E9DDFB 100%);
            border: 1.5px solid #DFCFFD;
            border-radius: 24px;
            padding: 1.5rem 1.35rem;
            text-align: center;
            box-shadow: 0 14px 34px rgba(112, 71, 217, 0.12);
        }
        @keyframes pym-auth-bob {
            0%, 100% { transform: translateY(0px); }
            50% { transform: translateY(-6px); }
        }
        .pym-auth-float {
            animation: pym-auth-bob 4.8s ease-in-out infinite;
        }
        @media (prefers-reduced-motion: reduce) {
            .pym-auth-float { animation: none !important; }
        }
        .pym-art-pill {
            display: inline-block;
            background: #FFF9F0;
            border: 1px solid #FCD34D;
            color: #24183D;
            border-radius: 999px;
            padding: 0.25rem 0.85rem;
            font-size: 0.78rem;
            font-weight: 700;
            margin-top: 0.65rem;
        }
        .pym-art-title {
            font-size: 1.7rem;
            font-weight: 900;
            line-height: 1.15;
            color: #24183D;
            margin: 0.6rem 0 0.45rem 0;
        }
        .pym-art-title span {
            color: #7047D9;
            text-decoration: underline;
            text-decoration-color: #FACC15;
            text-decoration-thickness: 4px;
            text-underline-offset: 5px;
        }
        .pym-art-copy {
            color: #49386B;
            font-size: 0.9rem;
            max-width: 24rem;
            margin: 0 auto;
        }

        /* On mobile: prioritize the form & simplify the illustration */
        @media (max-width: 768px) {
            [data-testid="stMainBlockContainer"] {
                padding: 1rem 0.9rem 1.4rem 0.9rem;
                border-radius: 16px;
                margin: 0.35rem auto;
            }
            .pym-auth-svg-full {
                display: none !important;
            }
            .pym-auth-art-card {
                padding: 1rem;
                margin-top: 0.75rem;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _learner_illustration_html() -> str:
    return (
        '<div class="pym-auth-art-card" aria-label="PyMentor Python learner illustration">'
        '  <div class="pym-auth-svg-full pym-auth-float">'
        '    <svg viewBox="0 0 360 285" width="100%" style="max-width:348px;" role="img" aria-label="Smiling learner coding Python on a laptop surrounded by Python code, lesson book, AI lightbulb, database, and analytics tools">'
        '      <defs>'
        '        <filter id="pymSoftShadow" x="-20%" y="-20%" width="140%" height="140%">'
        '          <feDropShadow dx="0" dy="4" stdDeviation="4" flood-color="#24183D" flood-opacity="0.16" />'
        '        </filter>'
        '      </defs>'
        '      <!-- Soft orbital dashed halo & subtle sparkles -->'
        '      <circle cx="180" cy="148" r="115" fill="none" stroke="#C4B5FD" stroke-width="2" stroke-dasharray="6 6" />'
        '      <polygon points="120,66 123,72 129,75 123,78 120,84 117,78 111,75 117,72" fill="#FDE047" />'
        '      <polygon points="242,88 244,92 248,94 244,96 242,100 240,96 236,94 240,92" fill="#A78BFA" />'
        '      <circle cx="246" cy="204" r="3.5" fill="#7047D9" opacity="0.55" />'
        '      <circle cx="110" cy="202" r="3.5" fill="#F59E0B" opacity="0.65" />'
        '      <!-- 1. Top Center: Dual-Curve Python Logo -->'
        '      <g filter="url(#pymSoftShadow)">'
        '        <path d="M179 10c-9 0-15 4-15 10v6h15v2H158c-6 0-11 4-11 11s4 11 10 11h6v-6c0-5 4-9 10-9h15c4 0 8-3 8-8V18c0-5-6-8-17-8z" fill="#3776AB" />'
        '        <circle cx="171" cy="17" r="2.2" fill="#FFF9F0" />'
        '        <path d="M181 52c9 0 15-4 15-10v-6h-15v-2h21c6 0 11-4 11-11s-4-11-10-11h-6v6c0 5-4 9-10 9h-15c-4 0-8 3-8 8v9c0 5 6 8 17 8z" fill="#FACC15" />'
        '        <circle cx="189" cy="45" r="2.2" fill="#24183D" />'
        '      </g>'
        '      <!-- 2. Top Left: Terminal / Code Editor Window -->'
        '      <g filter="url(#pymSoftShadow)">'
        '        <rect x="40" y="46" width="60" height="44" rx="11" fill="#24183D" stroke="#7047D9" stroke-width="2" />'
        '        <circle cx="50" cy="55" r="2.3" fill="#FB7185" />'
        '        <circle cx="58" cy="55" r="2.3" fill="#FDE047" />'
        '        <circle cx="66" cy="55" r="2.3" fill="#34D399" />'
        '        <line x1="48" y1="65" x2="86" y2="65" stroke="#FDE047" stroke-width="2.8" stroke-linecap="round" />'
        '        <line x1="48" y1="73" x2="74" y2="73" stroke="#A78BFA" stroke-width="2.8" stroke-linecap="round" />'
        '        <line x1="48" y1="81" x2="82" y2="81" stroke="#6EE7B7" stroke-width="2.8" stroke-linecap="round" />'
        '      </g>'
        '      <!-- 3. Middle Left: SQLite Database Stack -->'
        '      <g filter="url(#pymSoftShadow)">'
        '        <rect x="24" y="108" width="44" height="44" rx="12" fill="#FFF9F0" stroke="#7047D9" stroke-width="2" />'
        '        <ellipse cx="46" cy="121" rx="11" ry="4" fill="#7047D9" />'
        '        <path d="M35 121v7c0 2.2 4.9 4 11 4s11-1.8 11-4v-7" fill="none" stroke="#7047D9" stroke-width="2.2" />'
        '        <path d="M35 128v7c0 2.2 4.9 4 11 4s11-1.8 11-4v-7" fill="none" stroke="#7047D9" stroke-width="2.2" />'
        '        <path d="M35 135v6c0 2.2 4.9 4 11 4s11-1.8 11-4v-6" fill="#E9DDFB" stroke="#7047D9" stroke-width="2.2" />'
        '      </g>'
        '      <!-- 4. Bottom Left: Analytics & Growth Card -->'
        '      <g filter="url(#pymSoftShadow)">'
        '        <rect x="38" y="172" width="48" height="46" rx="12" fill="#7047D9" />'
        '        <rect x="48" y="196" width="6" height="12" rx="2" fill="#FFF9F0" />'
        '        <rect x="58" y="188" width="6" height="20" rx="2" fill="#FDE047" />'
        '        <rect x="68" y="182" width="6" height="26" rx="2" fill="#6EE7B7" />'
        '        <path d="M47 188l11-7l8 3l9-8" fill="none" stroke="#FDE047" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />'
        '      </g>'
        '      <!-- 5. Top Right: Open Python Lesson Book -->'
        '      <g filter="url(#pymSoftShadow)">'
        '        <rect x="264" y="44" width="52" height="48" rx="13" fill="#7047D9" />'
        '        <path d="M274 58c5-2 11-2 16 1v19c-5-2-11-2-16 0z" fill="#FFF9F0" />'
        '        <path d="M306 58c-5-2-11-2-16 1v19c5-2 11-2 16 0z" fill="#EDE9FE" />'
        '        <line x1="278" y1="64" x2="286" y2="64" stroke="#7047D9" stroke-width="1.8" stroke-linecap="round" />'
        '        <line x1="278" y1="69" x2="286" y2="69" stroke="#7047D9" stroke-width="1.8" stroke-linecap="round" />'
        '        <line x1="294" y1="64" x2="302" y2="64" stroke="#7047D9" stroke-width="1.8" stroke-linecap="round" />'
        '        <line x1="294" y1="69" x2="301" y2="69" stroke="#F59E0B" stroke-width="2" stroke-linecap="round" />'
        '      </g>'
        '      <!-- 6. Middle Right: Glowing AI Hint Lightbulb -->'
        '      <g filter="url(#pymSoftShadow)">'
        '        <rect x="284" y="106" width="48" height="48" rx="14" fill="#FFF9F0" stroke="#F59E0B" stroke-width="2" />'
        '        <circle cx="308" cy="126" r="10" fill="#FDE047" stroke="#D97706" stroke-width="1.8" />'
        '        <path d="M304 135h8v5a3 3 0 01-8 0z" fill="#6B7280" />'
        '        <path d="M305 126c1.5-2.5 4.5-2.5 6 0" fill="none" stroke="#92400E" stroke-width="1.8" stroke-linecap="round" />'
        '        <line x1="308" y1="110" x2="308" y2="113" stroke="#F59E0B" stroke-width="2" stroke-linecap="round" />'
        '        <line x1="294" y1="120" x2="296" y2="122" stroke="#F59E0B" stroke-width="2" stroke-linecap="round" />'
        '        <line x1="322" y1="120" x2="320" y2="122" stroke="#F59E0B" stroke-width="2" stroke-linecap="round" />'
        '      </g>'
        '      <!-- 7. Bottom Right: Code Execution Bracket Badge -->'
        '      <g filter="url(#pymSoftShadow)">'
        '        <rect x="266" y="172" width="50" height="46" rx="12" fill="#7047D9" />'
        '        <text x="291" y="196" text-anchor="middle" fill="#FDE047" font-size="16" font-weight="900">&lt;/&gt;</text>'
        '        <line x1="278" y1="206" x2="304" y2="206" stroke="#FFF9F0" stroke-width="2.2" stroke-linecap="round" opacity="0.85" />'
        '      </g>'
        '      <!-- Center Friendly Python Learner Character -->'
        '      <ellipse cx="180" cy="256" rx="80" ry="12" fill="#D8C8F8" opacity="0.75" />'
        '      <circle cx="180" cy="98" r="28" fill="#F5C6AA" />'
        '      <path d="M150 96c2-24 58-27 60 0c-5-8-14-12-23-12c-8 0-12 4-19 2c-8-2-14 4-18 10z" fill="#24183D" />'
        '      <circle cx="169" cy="98" r="3" fill="#24183D" />'
        '      <circle cx="191" cy="98" r="3" fill="#24183D" />'
        '      <path d="M172 109c5 5 11 5 16 0" fill="none" stroke="#24183D" stroke-width="2.5" stroke-linecap="round" />'
        '      <circle cx="162" cy="105" r="3.5" fill="#F4A396" opacity="0.6" />'
        '      <circle cx="198" cy="105" r="3.5" fill="#F4A396" opacity="0.6" />'
        '      <!-- Purple PyMentor Hoodie & Collar -->'
        '      <path d="M134 170c0-28 21-44 46-44s46 16 46 44v38h-92z" fill="#7047D9" />'
        '      <path d="M162 128c8 10 28 10 36 0" fill="none" stroke="#5B35C2" stroke-width="4" stroke-linecap="round" />'
        '      <line x1="170" y1="134" x2="170" y2="152" stroke="#FFF9F0" stroke-width="2.5" stroke-linecap="round" />'
        '      <line x1="190" y1="134" x2="190" y2="152" stroke="#FFF9F0" stroke-width="2.5" stroke-linecap="round" />'
        '      <!-- Thumbs Up Hand -->'
        '      <circle cx="122" cy="146" r="11" fill="#F5C6AA" />'
        '      <rect x="118" y="126" width="8" height="14" rx="4" fill="#F5C6AA" />'
        '      <!-- Cross-legged Pants & Purple Sneakers -->'
        '      <path d="M124 210c18-10 94-10 112 0c8 12-4 28-24 28h-64c-20 0-32-16-24-28z" fill="#1E1B3A" />'
        '      <rect x="120" y="222" width="30" height="16" rx="8" fill="#7047D9" stroke="#FFF9F0" stroke-width="2" />'
        '      <rect x="210" y="222" width="30" height="16" rx="8" fill="#7047D9" stroke="#FFF9F0" stroke-width="2" />'
        '      <!-- Laptop with Detailed Python Logo -->'
        '      <rect x="138" y="156" width="84" height="54" rx="9" fill="#F3F4F6" stroke="#24183D" stroke-width="2.2" />'
        '      <circle cx="180" cy="183" r="14" fill="#7047D9" />'
        '      <text x="180" y="188" text-anchor="middle" fill="#FDE047" font-size="13" font-weight="900">Py</text>'
        '    </svg>'
        '  </div>'
        '  <div class="pym-art-pill">★ Your Python Learning Partner</div>'
        '  <div class="pym-art-title">Learn Today,<br><span>Build Tomorrow</span></div>'
        '  <p class="pym-art-copy">Master Python with interactive lessons, practice challenges and AI guidance.</p>'
        '</div>'
    )


def _password_checklist_html(password: str) -> str:
    rules = check_password_rules(password)
    items = [
        (rules["min_length"], "At least 8 characters"),
        (rules["has_upper"] and rules["has_lower"], "Uppercase and lowercase letters"),
        (rules["has_digit"], "Include a number (0–9)"),
        (rules["has_special"], "Include a special character (!@#...)"),
    ]
    rows = "".join(
        f'<div class="{"pym-pw-ok" if ok else "pym-pw-miss"}">'
        f'{"✅" if ok else "○"} {html.escape(label)}</div>'
        for ok, label in items
    )
    return (
        '<div class="pym-pw-box" aria-live="polite">'
        '  <div class="pym-pw-title">🛡️ Password must be strong</div>'
        f'  {rows}'
        '</div>'
    )


def _complete_login_transition(conn, user: dict) -> None:
    """Persist verified authentication cleanly and open the learner Dashboard."""
    st.session_state["active_username"] = str(user["username"])
    st.session_state["pym_authenticated"] = True
    st.session_state["pym_entered_app"] = True
    st.switch_page("app.py")


def main() -> None:
    """Render PyMentor Authentication (Login & Sign Up) page."""
    st.set_page_config(
        page_title="PyMentor — Login or Sign Up",
        page_icon=get_app_favicon(),
        layout="wide",
    )
    init_db()
    _inject_auth_styles()

    if "auth_mode" not in st.session_state:
        conn_mode = get_connection()
        try:
            has_any_pw_user = conn_mode.execute(
                "SELECT 1 FROM users WHERE password_hash IS NOT NULL LIMIT 1"
            ).fetchone()
        finally:
            conn_mode.close()
        st.session_state["auth_mode"] = "login" if has_any_pw_user else "signup"

    col_left, col_right = st.columns([1.05, 1.05], gap="large")

    with col_left:
        # Brand header + Back to Home link
        icon_uri = get_favicon_data_uri()
        brand_img = (
            f'<img src="{icon_uri}" alt="" aria-hidden="true" '
            f'style="width:30px;height:30px;border-radius:8px;" />'
            if icon_uri
            else "🐍"
        )
        c_brand, c_back = st.columns([2.6, 1.3])
        with c_brand:
            st.markdown(
                f'<div class="pym-auth-brand">{brand_img}<span>PyMentor</span>'
                f'<span class="pym-auth-tagline">Learn • Practice • Grow</span></div>',
                unsafe_allow_html=True,
            )
        with c_back:
            if st.button("← Back to Home", key="auth_back_home", type="secondary", use_container_width=True):
                st.session_state["pym_entered_app"] = False
                st.switch_page("app.py")

        mode = st.session_state["auth_mode"]
        if mode == "login":
            st.markdown(
                '<div class="pym-auth-heading">Welcome Back! 👋</div>'
                '<div class="pym-auth-sub">Login to continue your Python journey</div>',
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                '<div class="pym-auth-heading">Create Account 🚀</div>'
                '<div class="pym-auth-sub">Sign up for free lessons, practice, and AI hints</div>',
                unsafe_allow_html=True,
            )

        t_login, t_signup = st.columns(2, gap="small")
        with t_login:
            if st.button(
                "Login",
                key="auth_tab_login",
                type=("primary" if mode == "login" else "secondary"),
                use_container_width=True,
            ):
                st.session_state["auth_mode"] = "login"
                st.rerun()
        with t_signup:
            if st.button(
                "Sign Up",
                key="auth_tab_signup",
                type=("primary" if mode == "signup" else "secondary"),
                use_container_width=True,
            ):
                st.session_state["auth_mode"] = "signup"
                st.rerun()

        show_pw = st.checkbox("Show password", value=False, key="auth_show_pw")
        submit_label = "→ Login" if mode == "login" else "→ Create Account"

        with st.form(key=f"auth_form_{mode}", clear_on_submit=False, border=False):
            full_name_val = ""
            if mode == "signup":
                full_name_val = st.text_input(
                    "Full Name",
                    placeholder="e.g., Maya Patel",
                    key="auth_full_name",
                )

            email_val = st.text_input(
                "Email Address",
                placeholder="you@gmail.com",
                key="auth_email",
            )

            pw_val = st.text_input(
                "Password",
                placeholder="Enter your password",
                type=("default" if show_pw else "password"),
                key="auth_password",
            )

            if mode == "signup":
                st.markdown(_password_checklist_html(pw_val), unsafe_allow_html=True)

            submitted = st.form_submit_button(
                submit_label,
                key="auth_submit_btn",
                type="primary",
                use_container_width=True,
            )

        if submitted:
            spinner_txt = "Logging in..." if mode == "login" else "Creating your PyMentor account..."
            with st.spinner(spinner_txt):
                conn = get_connection()
                try:
                    if mode == "login":
                        user = authenticate_learner(conn, email=email_val, password=pw_val)
                    else:
                        user = register_learner(
                            conn,
                            email=email_val,
                            password=pw_val,
                            full_name=full_name_val,
                        )
                    _complete_login_transition(conn, user)
                except ValueError as exc:
                    st.session_state["auth_last_error"] = str(exc)
                    st.session_state["auth_unregistered_prompt"] = (
                        mode == "login" and "no account found" in str(exc).lower()
                    )
                finally:
                    conn.close()

        last_err = st.session_state.pop("auth_last_error", None)
        show_signup_jump = st.session_state.pop("auth_unregistered_prompt", False)
        if last_err:
            st.error(last_err)
            if show_signup_jump:
                if st.button("Switch to Sign Up with this email →", key="auth_err_signup_jump", type="secondary", use_container_width=True):
                    st.session_state["auth_mode"] = "signup"
                    st.rerun()

        st.write("")
        if mode == "login":
            if st.button("Don't have an account? Sign Up →", key="auth_switch_signup", type="secondary", use_container_width=True):
                st.session_state["auth_mode"] = "signup"
                st.rerun()
        else:
            if st.button("Already have an account? Login →", key="auth_switch_login", type="secondary", use_container_width=True):
                st.session_state["auth_mode"] = "login"
                st.rerun()

    with col_right:
        st.markdown(_learner_illustration_html(), unsafe_allow_html=True)


if __name__ == "__main__":
    main()
