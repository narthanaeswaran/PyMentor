"""Tests for Phase 5: Source-linked exam notes, single-question interview trainer, and private study groups."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from backend.models.connection import get_connection
from backend.models.migrations import init_db
from backend.models.queries import get_or_create_user
from backend.configuration.grounding import GroundedResource
from backend.services.groups import (
    create_study_group,
    get_group_details_for_member,
    join_study_group_by_code,
    list_user_groups,
    remove_shared_item,
    share_progress_snapshot_to_group,
    share_study_note_to_group,
)
from backend.services.interviews import (
    get_interview_session,
    list_interview_sessions,
    request_interview_hint,
    start_interview_session,
    submit_interview_answer,
)
from backend.services.resources import (
    generate_source_linked_note,
    list_user_study_notes,
    verify_citations,
)


def test_citation_verification_flags_unverified_urls_and_preserves_privacy(tmp_path: Path) -> None:
    db_file = tmp_path / "phase5_notes.db"
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        alice = get_or_create_user(conn, username="alice", iana_timezone="UTC")
        bob = get_or_create_user(conn, username="bob", iana_timezone="UTC")

        retrieved = [
            GroundedResource(
                title="functools — wraps",
                url="https://docs.python.org/3/library/functools.html",
                summary="Preserve wrapped function metadata.",
                source_type="stdlib",
            )
        ]

        verified, flagged = verify_citations(
            [
                "https://docs.python.org/3/library/functools.html",
                "https://invented-blog.example.com/fake-pep-9999",
            ],
            retrieved,
        )
        assert len(verified) == 1
        assert verified[0]["url"] == "https://docs.python.org/3/library/functools.html"
        assert len(flagged) == 1
        assert "invented-blog.example.com" in flagged[0]

        ai_payload = json.dumps(
            {
                "title": "Decorators Exam Sheet",
                "notes_markdown": "Use `@functools.wraps` to preserve metadata.",
                "cited_urls": [
                    "https://docs.python.org/3/library/functools.html",
                    "https://hallucinated.example.org/pep-000",
                ],
                "exam_questions": [
                    {
                        "question": "Why use @functools.wraps?",
                        "key_points": ["Preserves __name__ and __doc__"],
                        "sample_answer": "It copies wrapper metadata via update_wrapper.",
                        "source_url": "https://docs.python.org/3/library/functools.html",
                    },
                    {
                        "question": "Unsupported external question",
                        "key_points": ["Fake"],
                        "sample_answer": "Fake",
                        "source_url": "https://hallucinated.example.org/pep-000",
                    },
                ],
            }
        )

        with patch("backend.services.resources._generate_with_fallback", return_value=ai_payload):
            saved = generate_source_linked_note(
                conn,
                owner_id=int(alice["id"]),
                topic_query="decorators",
                skill_level="Beginner",
                api_key="dummy",
                model="gemini-3.5-flash-lite",
                retrieved_override=retrieved,
            )

        assert saved["is_shared"] == 0
        assert len(saved["citations"]) == 1
        assert len(saved["unverified_claims"]) >= 1
        assert saved["exam_questions"][0]["citation_verified"] is True
        assert saved["exam_questions"][1]["citation_verified"] is False
        assert saved["exam_questions"][1]["source_url"] == ""

        # Owner isolation: Bob cannot see Alice's notes
        assert list_user_study_notes(conn, owner_id=int(bob["id"])) == []
    finally:
        conn.close()


def test_interview_trainer_asks_one_question_at_a_time_and_summarizes(tmp_path: Path) -> None:
    db_file = tmp_path / "phase5_interview.db"
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        alice = get_or_create_user(conn, username="alice", iana_timezone="UTC")
        bob = get_or_create_user(conn, username="bob", iana_timezone="UTC")

        q1_resp = json.dumps(
            {
                "question": "What is the difference between a list and a tuple in Python?",
                "rubric": "Mutability, memory/hashability",
            }
        )
        eval1_resp = json.dumps(
            {
                "score": 8,
                "evaluation": "Good distinction on mutability.",
                "strengths": ["Clearly explained mutability"],
                "gaps": ["Mention tuple hashability as dict keys"],
                "next_question": "Why should default function arguments never be mutable lists?",
                "next_rubric": "Evaluated once at def time",
            }
        )
        eval2_resp = json.dumps(
            {
                "score": 9,
                "evaluation": "Accurate explanation of def-time binding.",
                "strengths": ["Identified shared default across calls"],
                "gaps": ["Suggest None sentinel pattern"],
                "next_question": "",
                "next_rubric": "",
            }
        )

        with patch("backend.services.interviews._generate_with_fallback", return_value=q1_resp):
            sess = start_interview_session(
                conn,
                owner_id=int(alice["id"]),
                track="core_python",
                difficulty="beginner",
                max_questions=2,
                api_key="dummy",
                model="gemini-3.5-flash-lite",
            )

        assert sess["status"] == "active"
        assert len(sess["questions"]) == 1
        assert sess["current_index"] == 0

        # Bob cannot access or submit to Alice's session
        assert get_interview_session(conn, owner_id=int(bob["id"]), session_id=int(sess["id"])) is None
        with pytest.raises(ValueError):
            submit_interview_answer(
                conn,
                owner_id=int(bob["id"]),
                session_id=int(sess["id"]),
                user_answer="Hacked",
                api_key="dummy",
                model="gemini-3.5-flash-lite",
            )

        with patch("backend.services.interviews._generate_with_fallback", return_value="Consider mutability and hashability."):
            hint = request_interview_hint(
                conn,
                owner_id=int(alice["id"]),
                session_id=int(sess["id"]),
                current_draft="Lists change",
                api_key="dummy",
                model="gemini-3.5-flash-lite",
            )
            assert "mutability" in hint.lower()

        # Submit Q1 -> advances to Q2 ONLY
        with patch("backend.services.interviews._generate_with_fallback", return_value=eval1_resp):
            mid = submit_interview_answer(
                conn,
                owner_id=int(alice["id"]),
                session_id=int(sess["id"]),
                user_answer="Lists are mutable, tuples are immutable.",
                api_key="dummy",
                model="gemini-3.5-flash-lite",
            )
        assert mid["status"] == "active"
        assert mid["current_index"] == 1
        assert len(mid["questions"]) == 2
        assert len(mid["turns"]) == 1

        # Submit Q2 -> completes session with Strengths & Gaps summary
        with patch("backend.services.interviews._generate_with_fallback", return_value=eval2_resp):
            done = submit_interview_answer(
                conn,
                owner_id=int(alice["id"]),
                session_id=int(sess["id"]),
                user_answer="Defaults are evaluated once when def runs, so use None.",
                api_key="dummy",
                model="gemini-3.5-flash-lite",
            )
        assert done["status"] == "completed"
        assert len(done["turns"]) == 2
        assert "Average Score: 8.5/10" in done["summary_markdown"]
        assert "Strengths" in done["summary_markdown"]
        assert len(list_interview_sessions(conn, owner_id=int(alice["id"]))) == 1
    finally:
        conn.close()


def test_private_study_groups_access_isolation_and_opt_in_sharing(tmp_path: Path) -> None:
    db_file = tmp_path / "phase5_groups.db"
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        alice = get_or_create_user(conn, username="alice", display_name="Alice", iana_timezone="UTC")
        bob = get_or_create_user(conn, username="bob", display_name="Bob", iana_timezone="UTC")

        grp = create_study_group(
            conn,
            owner_id=int(alice["id"]),
            name="Python Night Owls",
            description="Daily problem solving",
        )
        gid = int(grp["id"])

        # Non-member Bob cannot list, view details, or share into Alice's private group
        assert list_user_groups(conn, member_id=int(bob["id"])) == []
        with pytest.raises(PermissionError):
            get_group_details_for_member(conn, member_id=int(bob["id"]), group_id=gid)
        with pytest.raises(PermissionError):
            share_progress_snapshot_to_group(
                conn,
                sharer_id=int(bob["id"]),
                group_id=gid,
                title="Intrude",
                summary_markdown="Trying without invite",
                opt_in_confirmed=True,
            )

        # Invalid invite code rejected
        with pytest.raises(ValueError):
            join_study_group_by_code(conn, member_id=int(bob["id"]), invite_code="PYM-GRP-WRONG")

        # Valid invite code admits Bob
        joined = join_study_group_by_code(
            conn,
            member_id=int(bob["id"]),
            invite_code=grp["invite_code"],
        )
        assert int(joined["id"]) == gid

        # Save a private note for Alice
        with patch("backend.services.resources._generate_with_fallback",
            return_value=json.dumps(
                {
                    "title": "Alice Generator Notes",
                    "notes_markdown": "Use `yield` for lazy sequences.",
                    "cited_urls": ["https://docs.python.org/3/tutorial/classes.html#generators"],
                    "exam_questions": [],
                }
            ),
        ):
            note = generate_source_linked_note(
                conn,
                owner_id=int(alice["id"]),
                topic_query="generators",
                skill_level="Beginner",
                api_key="dummy",
                model="gemini-3.5-flash-lite",
                retrieved_override=[
                    GroundedResource(
                        title="Generators",
                        url="https://docs.python.org/3/tutorial/classes.html#generators",
                        summary="Generators.",
                        source_type="stdlib",
                    )
                ],
            )

        # Sharing WITHOUT explicit opt-in must raise ValueError and leave feed empty
        with pytest.raises(ValueError, match="opt-in"):
            share_study_note_to_group(
                conn,
                sharer_id=int(alice["id"]),
                group_id=gid,
                note_id=int(note["id"]),
                opt_in_confirmed=False,
            )
        assert get_group_details_for_member(conn, member_id=int(bob["id"]), group_id=gid)["shared_items"] == []

        # Sharing WITH explicit opt-in reveals only the shared note to Bob
        shared = share_study_note_to_group(
            conn,
            sharer_id=int(alice["id"]),
            group_id=gid,
            note_id=int(note["id"]),
            opt_in_confirmed=True,
        )
        feed = get_group_details_for_member(conn, member_id=int(bob["id"]), group_id=gid)["shared_items"]
        assert len(feed) == 1
        assert feed[0]["title"] == "Alice Generator Notes"

        # Unsharing removes item cleanly
        assert remove_shared_item(conn, sharer_id=int(alice["id"]), item_id=int(shared["id"])) is True
        assert get_group_details_for_member(conn, member_id=int(bob["id"]), group_id=gid)["shared_items"] == []
    finally:
        conn.close()


def test_phase5_ui_pages_e2e(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "phase5_ui.db"
    monkeypatch.setenv("PYMENTOR_DB_PATH", str(db_file))
    root = Path(__file__).resolve().parent.parent

    note_json = json.dumps(
        {
            "title": "Lists & Tuples Notes",
            "notes_markdown": "Lists are mutable; tuples are immutable.",
            "cited_urls": ["https://docs.python.org/3/tutorial/datastructures.html"],
            "exam_questions": [
                {
                    "question": "Can a list be a dict key?",
                    "key_points": ["Unhashable"],
                    "sample_answer": "No, lists are mutable and unhashable.",
                    "source_url": "https://docs.python.org/3/tutorial/datastructures.html",
                }
            ],
        }
    )
    iv_q1 = json.dumps({"question": "What does len([1, 2, 3]) return?", "rubric": "3"})

    with (
        patch("frontend.components.session.list_available_models", return_value=["gemini-3.5-flash-lite"]),
        patch("frontend.components.session.get_api_key", return_value="dummy-key"),
        patch("backend.services.resources.gather_python_resources",
            return_value=[
                GroundedResource(
                    title="Data Structures",
                    url="https://docs.python.org/3/tutorial/datastructures.html",
                    summary="Lists and tuples.",
                    source_type="stdlib",
                )
            ],
        ),
        patch("backend.services.resources._generate_with_fallback", return_value=note_json),
        patch("backend.services.interviews._generate_with_fallback", return_value=iv_q1),
    ):
        at = AppTest.from_file(root / "frontend" / "app.py", default_timeout=15).run()
        assert not at.exception, at.exception

        # Exam & Interview page
        at.switch_page("pages/7_Exam_and_Interview.py").run()
        assert not at.exception, at.exception

        at.text_input(key="exam_topic_input").set_value("datastructures")
        at.button(key="btn_gen_exam_note").click().run()
        assert not at.exception, at.exception
        assert any("Lists & Tuples Notes" in e.label for e in at.expander)
        assert any("Lists are mutable" in m.value for m in at.markdown)

        at.button(key="btn_start_iv").click().run()
        assert not at.exception, at.exception
        assert any("len([1, 2, 3])" in info.value for info in at.info)

        # Study Groups page
        at.switch_page("pages/8_Study_Groups.py").run()
        assert not at.exception, at.exception

        at.text_input(key="grp_create_name").set_value("PyMentor Cohort")
        at.button(key="btn_create_grp").click().run()
        assert not at.exception, at.exception

        # Must require opt-in checkbox before sharing progress
        share_prog_btn = [b for b in at.button if b.key and b.key.startswith("btn_share_prog_")][0]
        at.text_area(key=[t.key for t in at.text_area if t.key.startswith("grp_snap_txt_")][0]).set_value("Completed Week 1!")
        share_prog_btn.click().run()
        assert not at.exception, at.exception
        assert any("opt-in" in w.value.lower() for w in at.warning)

        opt_chk = [c for c in at.checkbox if c.key and c.key.startswith("grp_prog_opt_")][0]
        opt_chk.check().run()
        share_prog_btn2 = [b for b in at.button if b.key and b.key.startswith("btn_share_prog_")][0]
        share_prog_btn2.click().run()
        assert not at.exception, at.exception
        assert any("Completed Week 1!" in m.value for m in at.markdown)
