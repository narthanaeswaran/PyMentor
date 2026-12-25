"""Authentication service: email/password validation, scrypt hashing, and OAuth checks."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
from typing import Any
from urllib.parse import urlencode

from backend.models.connection import transaction
from backend.models.queries import utc_now_iso
from backend.services.credits import ensure_starting_credits

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


def validate_email(email: str) -> str:
    """Validate and normalize an email address."""
    cleaned = str(email or "").strip().lower()
    if not cleaned:
        raise ValueError("Please enter your email address.")
    if not EMAIL_RE.match(cleaned):
        raise ValueError("Please enter a valid email address (for example: you@gmail.com).")
    return cleaned


def check_password_rules(password: str) -> dict[str, bool]:
    """Evaluate all signup password strength rules individually for live and backend checks."""
    raw = str(password or "")
    return {
        "min_length": len(raw) >= 8,
        "has_upper": any(ch.isupper() for ch in raw),
        "has_lower": any(ch.islower() for ch in raw),
        "has_digit": any(ch.isdigit() for ch in raw),
        "has_special": any(not ch.isalnum() and not ch.isspace() for ch in raw),
    }


def validate_strong_password(password: str) -> None:
    """Enforce all 5 strong-password requirements on signup."""
    rules = check_password_rules(password)
    missing: list[str] = []
    if not rules["min_length"]:
        missing.append("at least 8 characters")
    if not rules["has_upper"]:
        missing.append("an uppercase letter")
    if not rules["has_lower"]:
        missing.append("a lowercase letter")
    if not rules["has_digit"]:
        missing.append("a number")
    if not rules["has_special"]:
        missing.append("a special character")
    if missing:
        raise ValueError("Password must include " + ", ".join(missing) + ".")


def hash_password(password: str) -> str:
    """Hash a password using stdlib scrypt with a random 16-byte per-user salt."""
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=2**14,
        r=8,
        p=1,
        dklen=32,
    )
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a password against a stored scrypt hash in constant time."""
    if not stored_hash or not stored_hash.startswith("scrypt$"):
        return False
    parts = stored_hash.split("$")
    if len(parts) != 3:
        return False
    try:
        salt = bytes.fromhex(parts[1])
        expected = bytes.fromhex(parts[2])
    except ValueError:
        return False

    actual = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=2**14,
        r=8,
        p=1,
        dklen=len(expected),
    )
    return hmac.compare_digest(actual, expected)


def _derive_unique_username(conn: sqlite3.Connection, email: str) -> str:
    base = re.sub(r"[^a-z0-9_]", "_", email.split("@", 1)[0].lower()).strip("_") or "learner"
    candidate = base
    suffix = 1
    while conn.execute("SELECT 1 FROM users WHERE username = ?", (candidate,)).fetchone() is not None:
        suffix += 1
        candidate = f"{base}_{suffix}"
    return candidate


def register_learner(
    conn: sqlite3.Connection,
    *,
    email: str,
    password: str,
    full_name: str = "",
) -> dict[str, Any]:
    """Create a new authenticated learner account or reject duplicate/weak credentials."""
    clean_email = validate_email(email)
    validate_strong_password(password)

    existing = conn.execute(
        "SELECT * FROM users WHERE LOWER(email) = ?",
        (clean_email,),
    ).fetchone()
    if existing is not None:
        raise ValueError("An account with this email already exists. Please log in instead.")

    pw_hash = hash_password(password)
    clean_name = str(full_name or "").strip() or clean_email.split("@", 1)[0].replace(".", " ").title()
    username = _derive_unique_username(conn, clean_email)
    now_iso = utc_now_iso()

    with transaction(conn):
        cur = conn.execute(
            """
            INSERT INTO users (
                username, display_name, iana_timezone, skill_level,
                email, password_hash, auth_provider, created_at_utc
            ) VALUES (?, ?, 'Asia/Kolkata', 'Beginner', ?, ?, 'local', ?)
            """,
            (username, clean_name, clean_email, pw_hash, now_iso),
        )
        user_id = int(cur.lastrowid)

    ensure_starting_credits(conn, learner_id=user_id)
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return dict(row)


def authenticate_learner(
    conn: sqlite3.Connection,
    *,
    email: str,
    password: str,
) -> dict[str, Any]:
    """Authenticate an existing learner by email and password."""
    clean_email = validate_email(email)
    raw_password = str(password or "")
    if not raw_password:
        raise ValueError("Please enter your password.")

    row = conn.execute(
        "SELECT * FROM users WHERE LOWER(email) = ? ORDER BY id ASC LIMIT 1",
        (clean_email,),
    ).fetchone()
    if row is None or not row["password_hash"]:
        raise ValueError(
            f"Invalid email or password — no account found for '{clean_email}'. "
            "Switch to the Sign Up tab first to create your account."
        )
    if not verify_password(raw_password, str(row["password_hash"])):
        raise ValueError("Invalid email or password — please double-check your password.")
    return dict(row)


def learner_has_approved_syllabus(conn: sqlite3.Connection, *, owner_id: int) -> bool:
    """Return True if this learner already has at least one approved syllabus."""
    row = conn.execute(
        "SELECT 1 FROM syllabuses WHERE owner_id = ? AND status = 'approved' LIMIT 1",
        (owner_id,),
    ).fetchone()
    return row is not None


def get_oauth_status() -> dict[str, dict[str, Any]]:
    """Inspect real OAuth provider configuration from environment variables (never simulates login)."""
    google_id = os.getenv("GOOGLE_OAUTH_CLIENT_ID", "").strip() or os.getenv("GOOGLE_CLIENT_ID", "").strip()
    google_secret = os.getenv("GOOGLE_OAUTH_CLIENT_SECRET", "").strip() or os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
    google_redirect = os.getenv("GOOGLE_OAUTH_REDIRECT_URI", "").strip() or os.getenv("GOOGLE_REDIRECT_URI", "").strip()

    google_missing: list[str] = []
    if not google_id:
        google_missing.append("GOOGLE_OAUTH_CLIENT_ID")
    if not google_secret:
        google_missing.append("GOOGLE_OAUTH_CLIENT_SECRET")
    if not google_redirect:
        google_missing.append("GOOGLE_OAUTH_REDIRECT_URI")

    google_auth_url = ""
    if not google_missing:
        params = urlencode(
            {
                "client_id": google_id,
                "redirect_uri": google_redirect,
                "response_type": "code",
                "scope": "openid email profile",
                "access_type": "offline",
                "prompt": "consent",
            }
        )
        google_auth_url = f"https://accounts.google.com/o/oauth2/v2/auth?{params}"

    apple_id = os.getenv("APPLE_CLIENT_ID", "").strip()
    apple_team = os.getenv("APPLE_TEAM_ID", "").strip()
    apple_key = os.getenv("APPLE_KEY_ID", "").strip()
    apple_redirect = os.getenv("APPLE_REDIRECT_URI", "").strip()

    apple_missing: list[str] = []
    if not apple_id:
        apple_missing.append("APPLE_CLIENT_ID")
    if not apple_team:
        apple_missing.append("APPLE_TEAM_ID")
    if not apple_key:
        apple_missing.append("APPLE_KEY_ID")
    if not apple_redirect:
        apple_missing.append("APPLE_REDIRECT_URI")

    apple_auth_url = ""
    if not apple_missing:
        params = urlencode(
            {
                "client_id": apple_id,
                "redirect_uri": apple_redirect,
                "response_type": "code id_token",
                "response_mode": "form_post",
                "scope": "name email",
            }
        )
        apple_auth_url = f"https://appleid.apple.com/auth/authorize?{params}"

    return {
        "google": {
            "configured": len(google_missing) == 0,
            "missing_vars": google_missing,
            "auth_url": google_auth_url,
        },
        "apple": {
            "configured": len(apple_missing) == 0,
            "missing_vars": apple_missing,
            "auth_url": apple_auth_url,
        },
    }
