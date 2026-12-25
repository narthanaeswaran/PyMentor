"""Tests for PyMentor Authentication (password rules, hashing, OAuth guards, and UI flow)."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from backend.models.connection import get_connection
from backend.models.migrations import init_db
from backend.services.auth import (
    authenticate_learner,
    check_password_rules,
    get_oauth_status,
    hash_password,
    register_learner,
    validate_email,
    validate_strong_password,
    verify_password,
)
from backend.services.credits import get_credit_balance
from backend.services.syllabus import (
    approve_and_save_syllabus,
    build_default_task_schedule,
    create_manual_starter_draft,
)


def test_email_and_password_policy_enforced_on_backend() -> None:
    assert validate_email("  Maya@Example.COM ") == "maya@example.com"
    for bad_email in ["", "not-an-email", "maya@", "@example.com"]:
        with pytest.raises(ValueError):
            validate_email(bad_email)

    weak_cases = [
        ("Ab1!", "at least 8"),          # too short
        ("abcdef1!", "uppercase"),       # missing uppercase
        ("ABCDEF1!", "lowercase"),       # missing lowercase
        ("Abcdefgh!", "number"),         # missing digit
        ("Abcdefg1", "special character"),  # missing special char
    ]
    for pw, expected_msg in weak_cases:
        with pytest.raises(ValueError, match=expected_msg):
            validate_strong_password(pw)

    rules_ok = check_password_rules("PyMentor!2026")
    assert all(rules_ok.values())
    validate_strong_password("PyMentor!2026")

    hashed = hash_password("PyMentor!2026")
    assert hashed.startswith("scrypt$")
    assert verify_password("PyMentor!2026", hashed) is True
    assert verify_password("WrongPass!2026", hashed) is False


def test_register_login_duplicate_email_and_invalid_password(tmp_path: Path) -> None:
    db_file = tmp_path / "auth_service.db"
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        user = register_learner(
            conn,
            email="Maya.Patel@example.com",
            password="PyMentor!2026",
            full_name="Maya Patel",
        )
        assert user["email"] == "maya.patel@example.com"
        assert user["display_name"] == "Maya Patel"
        assert get_credit_balance(conn, learner_id=int(user["id"])) == 30

        # Duplicate email rejected cleanly
        with pytest.raises(ValueError, match="already exists"):
            register_learner(
                conn,
                email="maya.patel@example.com",
                password="PyMentor!2026",
            )

        # Wrong password rejected
        with pytest.raises(ValueError, match="Invalid email or password"):
            authenticate_learner(
                conn,
                email="maya.patel@example.com",
                password="WrongPassword!1",
            )

        # Unknown email rejected
        with pytest.raises(ValueError, match="Invalid email or password"):
            authenticate_learner(
                conn,
                email="nobody@example.com",
                password="PyMentor!2026",
            )

        # Valid login returns same user
        authed = authenticate_learner(
            conn,
            email="maya.patel@example.com",
            password="PyMentor!2026",
        )
        assert int(authed["id"]) == int(user["id"])
    finally:
        conn.close()


def test_oauth_status_never_simulates_when_unconfigured(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in [
        "GOOGLE_OAUTH_CLIENT_ID",
        "GOOGLE_CLIENT_ID",
        "GOOGLE_OAUTH_CLIENT_SECRET",
        "GOOGLE_CLIENT_SECRET",
        "GOOGLE_OAUTH_REDIRECT_URI",
        "GOOGLE_REDIRECT_URI",
        "APPLE_CLIENT_ID",
        "APPLE_TEAM_ID",
        "APPLE_KEY_ID",
        "APPLE_REDIRECT_URI",
    ]:
        monkeypatch.delenv(var, raising=False)

    status = get_oauth_status()
    assert status["google"]["configured"] is False
    assert "GOOGLE_OAUTH_CLIENT_ID" in status["google"]["missing_vars"]
    assert status["apple"]["configured"] is False
    assert "APPLE_CLIENT_ID" in status["apple"]["missing_vars"]

    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "gid-123")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "gsec-456")
    monkeypatch.setenv("GOOGLE_OAUTH_REDIRECT_URI", "http://localhost:8501")
    configured = get_oauth_status()
    assert configured["google"]["configured"] is True
    assert "accounts.google.com/o/oauth2/v2/auth" in configured["google"]["auth_url"]


def test_ui_landing_get_started_to_auth_signup_and_login_flow(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "auth_ui.db"
    monkeypatch.setenv("PYMENTOR_DB_PATH", str(db_file))
    for var in [
        "GOOGLE_OAUTH_CLIENT_ID",
        "GOOGLE_CLIENT_ID",
        "APPLE_CLIENT_ID",
    ]:
        monkeypatch.delenv(var, raising=False)

    root = Path(__file__).resolve().parent.parent
    with patch("frontend.components.session.list_available_models", return_value=["gemini-3.5-flash-lite"]):
        # 1. Start on Landing Page -> click Get Started -> arrives at pages/0_Auth.py
        at = AppTest.from_file(root / "frontend" / "app.py", default_timeout=15).run()
        assert not at.exception, at.exception
        at.button(key="hero_get_started_btn").click().run()
        assert not at.exception, at.exception

        email_inp = at.text_input(key="auth_email")
        pw_inp = at.text_input(key="auth_password")
        assert email_inp.placeholder == "you@gmail.com"
        assert pw_inp.placeholder == "Enter your password"
        masked_proto_type = pw_inp.proto.type

        # 2. Show/hide password toggle switches input type cleanly
        at.checkbox(key="auth_show_pw").check().run()
        unmasked_proto_type = at.text_input(key="auth_password").proto.type
        assert masked_proto_type != unmasked_proto_type

        # 3. Verify no OAuth shortcut buttons appear; learners sign up & log in with own password
        assert not [b for b in at.button if b.key in ("auth_google_btn", "auth_apple_btn")]
        assert not at.session_state["pym_authenticated"] if "pym_authenticated" in at.session_state else True

        # 4. Switch to Sign Up tab -> verify live checklist rejects weak password cleanly
        at.button(key="auth_tab_signup").click().run()
        at.text_input(key="auth_full_name").set_value("Maya Patel")
        at.text_input(key="auth_email").set_value("maya@example.com")
        at.text_input(key="auth_password").set_value("weak123")
        at.button(key="auth_submit_btn").click().run()
        assert any("uppercase" in e.value.lower() or "special character" in e.value.lower() for e in at.error)

        # 5. Strong password Sign Up succeeds and opens Dashboard with onboarding CTA
        at.text_input(key="auth_password").set_value("PyMentor!2026")
        at.button(key="auth_submit_btn").click().run()
        assert not at.exception, at.exception
        assert at.session_state["pym_authenticated"] is True
        assert any("MAYA PATEL" in m.value for m in at.markdown)
        assert "Create syllabus" in [b.label for b in at.button]

        # Clicking Create syllabus moves smoothly into Syllabus Planner onboarding
        at.button(key="empty_create_syl").click().run()
        assert not at.exception, at.exception
        assert any("Syllabus Planner" in m.value for m in at.markdown)

        # 6. Approve syllabus for Maya, then test returning Login routes to Dashboard
        conn = get_connection(db_file)
        try:
            row = conn.execute("SELECT * FROM users WHERE LOWER(email) = 'maya@example.com'").fetchone()
            assert row is not None
            draft = create_manual_starter_draft(goal="Python", skill_level="Beginner", hours_per_week=6.0)
            approve_and_save_syllabus(
                conn,
                owner_id=int(row["id"]),
                draft=draft,
                scheduled_tasks=build_default_task_schedule(draft, start_date=datetime.now(timezone.utc).date()),
                iana_timezone="UTC",
            )
        finally:
            conn.close()

        at_login = AppTest.from_file(root / "frontend" / "app.py", default_timeout=15).run()
        at_login.button(key="banner_get_started_btn").click().run()
        at_login.text_input(key="auth_email").set_value("maya@example.com")
        at_login.text_input(key="auth_password").set_value("PyMentor!2026")
        at_login.button(key="auth_submit_btn").click().run()
        assert not at_login.exception, at_login.exception
        assert any("MAYA PATEL" in m.value for m in at_login.markdown)
