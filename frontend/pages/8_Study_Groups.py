"""Phase 5C page: Private invite-only study groups with explicit opt-in sharing."""

from __future__ import annotations

from pathlib import Path as _Path  # PROJECT_ROOT_BOOTSTRAP
import sys as _sys
_ROOT = str(_Path(__file__).resolve().parents[2])
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

import streamlit as st

from frontend.components.session import render_app_sidebar
from frontend.components.theme import get_app_favicon
from backend.models.connection import get_connection
from backend.services.groups import (
    create_study_group,
    get_group_details_for_member,
    join_study_group_by_code,
    list_user_groups,
    remove_shared_item,
    share_progress_snapshot_to_group,
    share_study_note_to_group,
)
from backend.services.resources import list_user_study_notes
from backend.services.rewards import get_syllabus_progress
from backend.models.queries import list_user_syllabuses


def main() -> None:
    """Render Private Invite-Only Study Groups page."""
    st.set_page_config(
        page_title="PyMentor — Study Groups",
        page_icon=get_app_favicon(),
        layout="wide",
    )
    ctx = render_app_sidebar(active_page="groups")
    user = ctx["user"]
    owner_id = int(user["id"])

    st.markdown('<h1 class="pym-greeting">👥 Private Study Groups</h1>', unsafe_allow_html=True)
    st.markdown(
        '<div class="pym-subgreeting">Invite-only study circles with strict access isolation and opt-in-only sharing</div>',
        unsafe_allow_html=True,
    )
    st.caption(
        "Local prototype note: Study groups currently connect learner profiles stored in this local SQLite database. "
        "Remote multi-device groups require hosted authentication + a shared central database (e.g. PostgreSQL) before public deployment."
    )

    conn = get_connection()
    try:
        c_create, c_join = st.columns(2, gap="medium")
        with c_create:
            with st.container(border=True):
                st.subheader("Create Private Group")
                grp_name = st.text_input("Group Name", placeholder="e.g., Weekend Python Cohort", key="grp_create_name")
                grp_desc = st.text_input("Description (optional)", placeholder="Focus & schedule notes", key="grp_create_desc")
                if st.button("Create Private Group", type="primary", key="btn_create_grp"):
                    try:
                        created = create_study_group(
                            conn,
                            owner_id=owner_id,
                            name=grp_name,
                            description=grp_desc,
                        )
                        st.success(f"Created **{created['name']}**! Share invite code `{created['invite_code']}` only with trusted peers.")
                        st.rerun()
                    except ValueError as exc:
                        st.warning(str(exc))

        with c_join:
            with st.container(border=True):
                st.subheader("Join via Invite Code")
                code_in = st.text_input("Invite Code", placeholder="e.g., PYM-GRP-1A2B3C4D", key="grp_join_code")
                if st.button("Join Group", type="primary", key="btn_join_grp"):
                    try:
                        joined = join_study_group_by_code(
                            conn,
                            member_id=owner_id,
                            invite_code=code_in,
                        )
                        st.success(f"Joined private group **{joined['name']}**!")
                        st.rerun()
                    except ValueError as exc:
                        st.warning(str(exc))

        my_groups = list_user_groups(conn, member_id=owner_id)
        if not my_groups:
            st.info("You are not a member of any private study group yet. Create one or join with an invite code above.")
            return

        group_labels = {
            f"{g['name']} ({g['member_count']} member(s) • {g['role']})": int(g["id"])
            for g in my_groups
        }
        chosen_lbl = st.selectbox(
            "Active Study Group",
            options=list(group_labels.keys()),
            key="grp_select_active",
        )
        group_id = group_labels[chosen_lbl]
        details = get_group_details_for_member(conn, member_id=owner_id, group_id=group_id)
        grp = details["group"]

        st.markdown("---")
        with st.container(border=True):
            st.markdown(f"### {grp['name']}")
            if grp["description"]:
                st.caption(grp["description"])
            st.markdown(f"**Invite Code:** `{grp['invite_code']}`")
            member_names = ", ".join(
                f"{m['display_name'] or m['username']} ({m['role']})"
                for m in details["members"]
            )
            st.caption(f"Members: {member_names}")

        c_share, c_feed = st.columns([1.05, 1.35], gap="medium")
        with c_share:
            with st.container(border=True):
                st.subheader("Opt-In Sharing (Default Private)")
                notes = list_user_study_notes(conn, owner_id=owner_id)
                if notes:
                    note_map = {n["title"]: int(n["id"]) for n in notes}
                    picked_note = st.selectbox("Choose Study Note to Share", options=list(note_map.keys()), key=f"grp_note_sel_{group_id}")
                    note_opt_in = st.checkbox(
                        "Yes, share this note with members of this group",
                        value=False,
                        key=f"grp_note_opt_{group_id}",
                    )
                    if st.button("Share Note", key=f"btn_share_note_{group_id}"):
                        try:
                            share_study_note_to_group(
                                conn,
                                sharer_id=owner_id,
                                group_id=group_id,
                                note_id=note_map[picked_note],
                                opt_in_confirmed=note_opt_in,
                            )
                            st.success("Shared study note with this group.")
                            st.rerun()
                        except (ValueError, PermissionError) as exc:
                            st.warning(str(exc))
                else:
                    st.caption("Generate a study note in Exam Prep & Interviews to share one here.")

                st.markdown("---")
                syls = [s for s in list_user_syllabuses(conn, owner_id=owner_id) if s["status"] == "approved"]
                default_snap = ""
                if syls:
                    prog = get_syllabus_progress(conn, owner_id=owner_id, syllabus_id=int(syls[0]["id"]))
                    default_snap = (
                        f"Working on **{syls[0]['title']}**: "
                        f"{prog['completed_tasks']}/{prog['total_tasks']} required tasks completed ({prog['percent']}%)."
                    )
                snap_text = st.text_area(
                    "Progress Snapshot Message",
                    value=default_snap,
                    height=85,
                    key=f"grp_snap_txt_{group_id}",
                )
                prog_opt_in = st.checkbox(
                    "Yes, share my progress snapshot with this group",
                    value=False,
                    key=f"grp_prog_opt_{group_id}",
                )
                if st.button("Share Progress Snapshot", key=f"btn_share_prog_{group_id}"):
                    try:
                        share_progress_snapshot_to_group(
                            conn,
                            sharer_id=owner_id,
                            group_id=group_id,
                            title="Learner Progress Update",
                            summary_markdown=snap_text,
                            opt_in_confirmed=prog_opt_in,
                        )
                        st.success("Shared progress update with this group.")
                        st.rerun()
                    except (ValueError, PermissionError) as exc:
                        st.warning(str(exc))

        with c_feed:
            with st.container(border=True):
                st.subheader(f"Shared Group Feed ({len(details['shared_items'])})")
                if not details["shared_items"]:
                    st.caption("Nothing shared yet. All learner notes and progress stay private by default.")
                else:
                    for item in details["shared_items"]:
                        with st.container(border=True):
                            st.markdown(f"**{item['title']}** • Shared by *{item['sharer_name']}*")
                            st.markdown(item["content_markdown"])
                            if int(item["sharer_id"]) == owner_id:
                                if st.button("Unshare", key=f"btn_unshare_{item['id']}"):
                                    remove_shared_item(conn, sharer_id=owner_id, item_id=int(item["id"]))
                                    st.rerun()
    finally:
        conn.close()


if __name__ == "__main__":
    main()
