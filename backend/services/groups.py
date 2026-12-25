"""Phase 5C: Private invite-only study groups with strict membership & opt-in sharing."""

from __future__ import annotations

import secrets
import sqlite3
from typing import Any

from backend.models.connection import transaction
from backend.models.queries import utc_now_iso


def _generate_invite_code() -> str:
    return f"PYM-GRP-{secrets.token_hex(4).upper()}"


def create_study_group(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    name: str,
    description: str = "",
) -> dict[str, Any]:
    """Create a private study group and enroll owner_id as first member."""
    clean_name = str(name or "").strip()
    if not clean_name:
        raise ValueError("Please enter a study group name.")
    clean_desc = str(description or "").strip()
    invite_code = _generate_invite_code()
    now_iso = utc_now_iso()

    with transaction(conn):
        cur = conn.execute(
            """
            INSERT INTO study_groups (owner_id, name, description, invite_code, created_at_utc)
            VALUES (?, ?, ?, ?, ?)
            """,
            (owner_id, clean_name, clean_desc, invite_code, now_iso),
        )
        group_id = int(cur.lastrowid)
        conn.execute(
            """
            INSERT INTO group_memberships (group_id, member_id, role, joined_at_utc)
            VALUES (?, ?, 'owner', ?)
            """,
            (group_id, owner_id, now_iso),
        )

    row = conn.execute("SELECT * FROM study_groups WHERE id = ?", (group_id,)).fetchone()
    return dict(row)


def join_study_group_by_code(
    conn: sqlite3.Connection,
    *,
    member_id: int,
    invite_code: str,
) -> dict[str, Any]:
    """Join an existing private study group strictly via its invite code."""
    clean_code = str(invite_code or "").strip().upper()
    if not clean_code:
        raise ValueError("Please enter a valid invite code.")

    group_row = conn.execute(
        "SELECT * FROM study_groups WHERE UPPER(invite_code) = ?",
        (clean_code,),
    ).fetchone()
    if group_row is None:
        raise ValueError("Invalid invite code—no private study group matched.")

    group = dict(group_row)
    now_iso = utc_now_iso()
    with transaction(conn):
        conn.execute(
            """
            INSERT OR IGNORE INTO group_memberships (group_id, member_id, role, joined_at_utc)
            VALUES (?, ?, 'member', ?)
            """,
            (int(group["id"]), member_id, now_iso),
        )
    return group


def _assert_membership(
    conn: sqlite3.Connection,
    *,
    group_id: int,
    member_id: int,
) -> None:
    row = conn.execute(
        "SELECT 1 FROM group_memberships WHERE group_id = ? AND member_id = ?",
        (group_id, member_id),
    ).fetchone()
    if row is None:
        raise PermissionError("Access denied: you are not a member of this private study group.")


def list_user_groups(
    conn: sqlite3.Connection,
    *,
    member_id: int,
) -> list[dict[str, Any]]:
    """Return ONLY private study groups where member_id holds active membership."""
    rows = conn.execute(
        """
        SELECT sg.*, gm.role, gm.joined_at_utc,
               (SELECT COUNT(*) FROM group_memberships m2 WHERE m2.group_id = sg.id) AS member_count
        FROM study_groups sg
        JOIN group_memberships gm ON gm.group_id = sg.id
        WHERE gm.member_id = ?
        ORDER BY sg.id DESC
        """,
        (member_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def get_group_details_for_member(
    conn: sqlite3.Connection,
    *,
    member_id: int,
    group_id: int,
) -> dict[str, Any]:
    """Return group metadata, member names, and opted-in shared items for verified members only."""
    _assert_membership(conn, group_id=group_id, member_id=member_id)

    group = dict(
        conn.execute("SELECT * FROM study_groups WHERE id = ?", (group_id,)).fetchone()
    )
    members = [
        dict(r)
        for r in conn.execute(
            """
            SELECT u.id, u.username, u.display_name, gm.role, gm.joined_at_utc
            FROM group_memberships gm
            JOIN users u ON u.id = gm.member_id
            WHERE gm.group_id = ?
            ORDER BY gm.joined_at_utc ASC, u.id ASC
            """,
            (group_id,),
        ).fetchall()
    ]
    shared_items = [
        dict(r)
        for r in conn.execute(
            """
            SELECT si.*, COALESCE(NULLIF(u.display_name, ''), u.username) AS sharer_name
            FROM shared_items si
            JOIN users u ON u.id = si.sharer_id
            WHERE si.group_id = ? AND si.opted_in = 1
            ORDER BY si.id DESC
            """,
            (group_id,),
        ).fetchall()
    ]
    return {
        "group": group,
        "members": members,
        "shared_items": shared_items,
    }


def share_study_note_to_group(
    conn: sqlite3.Connection,
    *,
    sharer_id: int,
    group_id: int,
    note_id: int,
    opt_in_confirmed: bool,
) -> dict[str, Any]:
    """Share an owned study note into a joined group ONLY when explicitly opted in."""
    if not opt_in_confirmed:
        raise ValueError(
            "Explicit opt-in confirmation is required before sharing notes to a study group."
        )
    _assert_membership(conn, group_id=group_id, member_id=sharer_id)

    note_row = conn.execute(
        "SELECT * FROM study_notes WHERE id = ? AND owner_id = ?",
        (note_id, sharer_id),
    ).fetchone()
    if note_row is None:
        raise ValueError("Study note not found for this learner.")
    note = dict(note_row)

    now_iso = utc_now_iso()
    with transaction(conn):
        cur = conn.execute(
            """
            INSERT INTO shared_items (
                group_id, sharer_id, item_type, note_id,
                title, content_markdown, opted_in, created_at_utc
            ) VALUES (?, ?, 'study_note', ?, ?, ?, 1, ?)
            """,
            (group_id, sharer_id, note_id, note["title"], note["notes_markdown"], now_iso),
        )
        conn.execute(
            "UPDATE study_notes SET is_shared = 1 WHERE id = ? AND owner_id = ?",
            (note_id, sharer_id),
        )
        item_id = int(cur.lastrowid)

    row = conn.execute("SELECT * FROM shared_items WHERE id = ?", (item_id,)).fetchone()
    return dict(row)


def share_progress_snapshot_to_group(
    conn: sqlite3.Connection,
    *,
    sharer_id: int,
    group_id: int,
    title: str,
    summary_markdown: str,
    opt_in_confirmed: bool,
) -> dict[str, Any]:
    """Share an explicit progress snapshot into a joined group ONLY when opted in."""
    if not opt_in_confirmed:
        raise ValueError(
            "Explicit opt-in confirmation is required before sharing progress."
        )
    _assert_membership(conn, group_id=group_id, member_id=sharer_id)

    clean_title = str(title or "").strip() or "Weekly Learning Progress"
    clean_body = str(summary_markdown or "").strip()
    if not clean_body:
        raise ValueError("Progress summary cannot be empty.")

    now_iso = utc_now_iso()
    with transaction(conn):
        cur = conn.execute(
            """
            INSERT INTO shared_items (
                group_id, sharer_id, item_type, note_id,
                title, content_markdown, opted_in, created_at_utc
            ) VALUES (?, ?, 'progress_snapshot', NULL, ?, ?, 1, ?)
            """,
            (group_id, sharer_id, clean_title, clean_body, now_iso),
        )
        item_id = int(cur.lastrowid)

    row = conn.execute("SELECT * FROM shared_items WHERE id = ?", (item_id,)).fetchone()
    return dict(row)


def remove_shared_item(
    conn: sqlite3.Connection,
    *,
    sharer_id: int,
    item_id: int,
) -> bool:
    """Allow the sharer to unshare / delete their own shared group item."""
    with transaction(conn):
        cur = conn.execute(
            "DELETE FROM shared_items WHERE id = ? AND sharer_id = ?",
            (item_id, sharer_id),
        )
        return cur.rowcount > 0
