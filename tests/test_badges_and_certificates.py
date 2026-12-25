"""Tests for Phase 4 credit-tiered weekly badges, 1-month course certificates, confirmation, and PDFs."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import re
from unittest.mock import patch
import zlib

import pytest
from streamlit.testing.v1 import AppTest

from backend.models.connection import get_connection
from backend.models.migrations import init_db
from backend.models.queries import get_or_create_user
from backend.services.credentials import (
    add_one_calendar_month,
    build_course_certificate_preview,
    build_weekly_badge_preview,
    check_course_certificate_eligibility,
    check_weekly_badge_eligibility,
    export_course_certificate_pdf,
    export_weekly_badge_pdf,
    generate_course_certificate,
    generate_weekly_badge,
    list_course_certificates,
    list_weekly_badges,
    resolve_badge_tier,
)
from backend.services.credits import (
    award_for_unique_idea,
    deduct_for_show_solution,
    get_credit_balance,
)
from backend.services.syllabus import (
    approve_and_save_syllabus,
    build_default_task_schedule,
    create_manual_starter_draft,
)
from backend.services.tasks import set_task_status


def _extract_pdf_text_streams(pdf_bytes: bytes) -> str:
    """Decompress FlateDecode streams so text assertions work with stdlib zlib."""
    chunks: list[str] = [pdf_bytes.decode("latin-1", errors="ignore")]
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf_bytes, flags=re.DOTALL):
        raw_stream = match.group(1)
        try:
            chunks.append(zlib.decompress(raw_stream).decode("latin-1", errors="ignore"))
        except zlib.error:
            pass
    return "\n".join(chunks)


def _seed_two_week_course(
    db_file: Path,
    *,
    username: str = "learner1",
    display_name: str = "Maya Patel",
    start_date: date = date(2026, 11, 20),
) -> tuple[dict, int, list[dict]]:
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        user = get_or_create_user(
            conn,
            username=username,
            display_name=display_name,
            iana_timezone="UTC",
        )
        draft = create_manual_starter_draft(
            goal="Master Python fundamentals",
            skill_level="Beginner",
            hours_per_week=6.0,
        )
        # Schedule Week 1 on day 0 & 1, Week 2 on day 7 & 8
        scheduled_tasks = [
            {"topic_index": 0, "title": draft.topics[0].tasks[0], "due_date": start_date},
            {"topic_index": 0, "title": draft.topics[0].tasks[1], "due_date": start_date + timedelta(days=1)},
            {"topic_index": 1, "title": draft.topics[1].tasks[0], "due_date": start_date + timedelta(days=7)},
            {"topic_index": 1, "title": draft.topics[1].tasks[1], "due_date": start_date + timedelta(days=8)},
        ]
        syl_id = approve_and_save_syllabus(
            conn,
            owner_id=int(user["id"]),
            draft=draft,
            scheduled_tasks=scheduled_tasks,
            iana_timezone="UTC",
        )
        tasks = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM tasks WHERE owner_id = ? AND syllabus_id = ? ORDER BY due_at_utc ASC",
                (int(user["id"]), syl_id),
            ).fetchall()
        ]
        return user, syl_id, tasks
    finally:
        conn.close()


def test_credit_tier_boundaries_29_30_39_40() -> None:
    assert resolve_badge_tier(0).tier_code == "encouraging"
    assert resolve_badge_tier(29).tier_code == "encouraging"
    assert "OPPORTUNITY TO LEARN" in resolve_badge_tier(29).motivational_quote

    assert resolve_badge_tier(30).tier_code == "steady_progress"
    assert resolve_badge_tier(39).tier_code == "steady_progress"
    assert "I'm Possible" in resolve_badge_tier(30).motivational_quote

    assert resolve_badge_tier(40).tier_code == "high_achievement"
    assert resolve_badge_tier(100).tier_code == "high_achievement"
    assert "success tomorrow" in resolve_badge_tier(40).motivational_quote


def test_weekly_badge_eligibility_tier_retention_and_duplicate_prevention(tmp_path: Path) -> None:
    db_file = tmp_path / "weekly_badges.db"
    user, syl_id, tasks = _seed_two_week_course(db_file)
    owner_id = int(user["id"])
    topic_id = int(tasks[0]["topic_id"])

    conn = get_connection(db_file)
    try:
        # Incomplete Week 1 cannot generate badge
        elig_incomplete = check_weekly_badge_eligibility(
            conn,
            owner_id=owner_id,
            syllabus_id=syl_id,
            week_number=1,
            iana_timezone="UTC",
        )
        assert elig_incomplete["eligible"] is False
        with pytest.raises(ValueError, match="remaining required task"):
            generate_weekly_badge(
                conn,
                owner_id=owner_id,
                syllabus_id=syl_id,
                week_number=1,
                learner_full_name="Maya Patel",
                course_name="Python Beginner Learning Plan",
                iana_timezone="UTC",
            )

        # Complete Week 1 tasks (first 2 tasks); keep Week 2 pending
        set_task_status(conn, owner_id=owner_id, task_id=int(tasks[0]["id"]), status="completed")
        set_task_status(conn, owner_id=owner_id, task_id=int(tasks[1]["id"]), status="completed")

        # Raise credits from 30 -> 40 via two verified unique ideas
        award_for_unique_idea(conn, learner_id=owner_id, topic_id=topic_id, topic_title="Basics", idea_key="idea1", reason="Clean zip")
        award_for_unique_idea(conn, learner_id=owner_id, topic_id=topic_id, topic_title="Basics", idea_key="idea2", reason="Walrus")
        assert get_credit_balance(conn, learner_id=owner_id) == 40

        badge_w1 = generate_weekly_badge(
            conn,
            owner_id=owner_id,
            syllabus_id=syl_id,
            week_number=1,
            learner_full_name="Maya Patel",
            course_name="Python Beginner Learning Plan",
            iana_timezone="UTC",
        )
        assert badge_w1["tier_code"] == "high_achievement"
        assert badge_w1["credits_at_issue"] == 40
        assert badge_w1["already_existed"] is False

        # Duplicate generation for Week 1 does not insert a second row
        dup_w1 = generate_weekly_badge(
            conn,
            owner_id=owner_id,
            syllabus_id=syl_id,
            week_number=1,
            learner_full_name="Maya Patel",
            course_name="Python Beginner Learning Plan",
            iana_timezone="UTC",
        )
        assert dup_w1["already_existed"] is True
        assert dup_w1["issuance_id"] == badge_w1["issuance_id"]

        # Drop credits below 30 (40 -> 25): saved Week 1 high-achievement badge stays intact!
        for i in range(3):
            deduct_for_show_solution(conn, learner_id=owner_id, topic_id=topic_id, topic_title="Basics", code=f"c = {i}")
        assert get_credit_balance(conn, learner_id=owner_id) == 25

        saved = list_weekly_badges(conn, learner_id=owner_id)
        assert len(saved) == 1
        assert saved[0]["tier_code"] == "high_achievement"
        assert saved[0]["credits_at_issue"] == 40

        # Week 2 complete at 25 credits -> encouraging badge tier
        set_task_status(conn, owner_id=owner_id, task_id=int(tasks[2]["id"]), status="completed")
        set_task_status(conn, owner_id=owner_id, task_id=int(tasks[3]["id"]), status="completed")
        badge_w2 = generate_weekly_badge(
            conn,
            owner_id=owner_id,
            syllabus_id=syl_id,
            week_number=2,
            learner_full_name="Maya Patel",
            course_name="Python Beginner Learning Plan",
            iana_timezone="UTC",
        )
        assert badge_w2["tier_code"] == "encouraging"
        assert badge_w2["credits_at_issue"] == 25

        # Weekly badge completion alone did NOT create a course completion certificate
        assert list_course_certificates(conn, learner_id=owner_id) == []
    finally:
        conn.close()


def test_course_certificate_one_month_and_completion_gates_and_zero_credits(tmp_path: Path) -> None:
    assert add_one_calendar_month(date(2026, 1, 31)) == date(2026, 2, 28)
    assert add_one_calendar_month(date(2026, 11, 24)) == date(2026, 12, 24)

    db_file = tmp_path / "course_cert.db"
    user, syl_id, tasks = _seed_two_week_course(db_file, start_date=date(2026, 11, 24))
    owner_id = int(user["id"])
    topic_id = int(tasks[0]["topic_id"])

    conn = get_connection(db_file)
    try:
        # Drain to 0 credits to prove credits never gate certificate issuance
        for i in range(6):
            deduct_for_show_solution(conn, learner_id=owner_id, topic_id=topic_id, topic_title="Basics", code=f"x={i}")
        assert get_credit_balance(conn, learner_id=owner_id) == 0

        # 1. Incomplete course + over 1 month elapsed -> blocked, lists remaining tasks
        elig_incomplete = check_course_certificate_eligibility(
            conn,
            owner_id=owner_id,
            syllabus_id=syl_id,
            iana_timezone="UTC",
            as_of_utc=datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc),
        )
        assert elig_incomplete["eligible"] is False
        assert elig_incomplete["remaining_tasks"] == 4
        assert any("4 remaining" in r for r in elig_incomplete["unfinished_reasons"])

        # Complete Week 1 only (weekly completion alone must not allow course certificate)
        set_task_status(conn, owner_id=owner_id, task_id=int(tasks[0]["id"]), status="completed")
        set_task_status(conn, owner_id=owner_id, task_id=int(tasks[1]["id"]), status="completed")
        with pytest.raises(ValueError, match="remaining required course task"):
            generate_course_certificate(
                conn,
                owner_id=owner_id,
                syllabus_id=syl_id,
                learner_full_name="Maya Patel",
                course_name="Python Beginner Learning Plan",
                iana_timezone="UTC",
                as_of_utc=datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc),
            )

        # Complete remaining course tasks, check 1 day BEFORE 1 calendar month (2026-12-23)
        set_task_status(conn, owner_id=owner_id, task_id=int(tasks[2]["id"]), status="completed")
        set_task_status(conn, owner_id=owner_id, task_id=int(tasks[3]["id"]), status="completed")

        elig_early = check_course_certificate_eligibility(
            conn,
            owner_id=owner_id,
            syllabus_id=syl_id,
            iana_timezone="UTC",
            as_of_utc=datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc),
        )
        assert elig_early["eligible"] is False
        assert elig_early["earliest_eligible_date"] == date(2026, 12, 24)
        assert any("2026-12-24" in r for r in elig_early["unfinished_reasons"])

        # Check ON 1 calendar month (2026-12-24) at 0 credits -> eligible & issues once
        cert = generate_course_certificate(
            conn,
            owner_id=owner_id,
            syllabus_id=syl_id,
            learner_full_name="Maya Patel",
            course_name="Python Beginner Learning Plan",
            iana_timezone="UTC",
            as_of_utc=datetime(2026, 12, 24, 9, 0, tzinfo=timezone.utc),
        )
        assert cert["already_existed"] is False
        assert cert["credits_at_issue"] == 0
        assert cert["issuance_id"].startswith("PYM-CC-")

        # Duplicate call returns existing record without inserting second certificate
        cert_dup = generate_course_certificate(
            conn,
            owner_id=owner_id,
            syllabus_id=syl_id,
            learner_full_name="Maya Patel",
            course_name="Python Beginner Learning Plan",
            iana_timezone="UTC",
            as_of_utc=datetime(2026, 12, 26, 9, 0, tzinfo=timezone.utc),
        )
        assert cert_dup["already_existed"] is True
        assert cert_dup["issuance_id"] == cert["issuance_id"]
        assert len(list_course_certificates(conn, learner_id=owner_id)) == 1
    finally:
        conn.close()


def test_blank_details_rejected_and_pdfs_contain_required_fields(tmp_path: Path) -> None:
    db_file = tmp_path / "pdf_creds.db"
    user, syl_id, tasks = _seed_two_week_course(db_file, start_date=date(2026, 11, 1))
    owner_id = int(user["id"])

    conn = get_connection(db_file)
    try:
        for t in tasks:
            set_task_status(conn, owner_id=owner_id, task_id=int(t["id"]), status="completed")

        for bad_name, bad_course in [("", "Course"), ("   ", "Course"), ("Maya", ""), ("Maya", "   ")]:
            with pytest.raises(ValueError):
                build_weekly_badge_preview(
                    conn,
                    owner_id=owner_id,
                    syllabus_id=syl_id,
                    week_number=1,
                    learner_full_name=bad_name,
                    course_name=bad_course,
                    iana_timezone="UTC",
                )
            with pytest.raises(ValueError):
                build_course_certificate_preview(
                    conn,
                    owner_id=owner_id,
                    syllabus_id=syl_id,
                    learner_full_name=bad_name,
                    course_name=bad_course,
                    iana_timezone="UTC",
                    as_of_utc=datetime(2026, 12, 24, tzinfo=timezone.utc),
                )

        # Zero badges or certificates saved after failed validations
        assert list_weekly_badges(conn, learner_id=owner_id) == []
        assert list_course_certificates(conn, learner_id=owner_id) == []

        badge = generate_weekly_badge(
            conn,
            owner_id=owner_id,
            syllabus_id=syl_id,
            week_number=1,
            learner_full_name="Maya Patel",
            course_name="Python Mastery",
            iana_timezone="UTC",
        )
        badge_pdf = export_weekly_badge_pdf(badge)
        assert badge_pdf.startswith(b"%PDF")
        badge_text = _extract_pdf_text_streams(badge_pdf)
        assert "Maya Patel" in badge_text
        assert "Python Mastery" in badge_text
        assert badge["issuance_id"] in badge_text
        assert "Nothing is impossible" in badge_text

        cert = generate_course_certificate(
            conn,
            owner_id=owner_id,
            syllabus_id=syl_id,
            learner_full_name="Maya Patel",
            course_name="Python Mastery",
            iana_timezone="UTC",
            as_of_utc=datetime(2026, 12, 24, tzinfo=timezone.utc),
        )
        cert_pdf = export_course_certificate_pdf(cert)
        assert cert_pdf.startswith(b"%PDF")
        # A4 Landscape MediaBox (~841.89 x 595.28 pt): verify width > height
        mb = re.search(rb"/MediaBox\s*\[\s*0\s+0\s+([0-9.]+)\s+([0-9.]+)\s*\]", cert_pdf)
        assert mb is not None
        assert float(mb.group(1)) > float(mb.group(2))

        cert_text = _extract_pdf_text_streams(cert_pdf)
        assert "Maya Patel" in cert_text
        assert "Python Mastery" in cert_text
        assert cert["issuance_id"] in cert_text
        assert "2026-12-24" in cert_text
    finally:
        conn.close()


def test_ui_weekly_badge_and_course_certificate_flow_e2e(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "ui_creds_e2e.db"
    monkeypatch.setenv("PYMENTOR_DB_PATH", str(db_file))
    user, syl_id, tasks = _seed_two_week_course(db_file, start_date=date(2026, 11, 1))
    owner_id = int(user["id"])

    conn = get_connection(db_file)
    try:
        for t in tasks:
            set_task_status(conn, owner_id=owner_id, task_id=int(t["id"]), status="completed")
    finally:
        conn.close()

    root = Path(__file__).resolve().parent.parent
    with patch("frontend.components.session.list_available_models", return_value=["gemini-3.5-flash-lite"]):
        at = AppTest.from_file(root / "frontend" / "app.py", default_timeout=15).run()
        assert not at.exception, at.exception

        at.switch_page("pages/5_Weekly_Assessment.py").run()
        assert not at.exception, at.exception

        # Blank name triggers error and does NOT render Confirm button
        at.text_input(key=f"wb_name_{syl_id}_1").set_value("   ")
        at.button(key="wb_preview_btn_1").click().run()
        assert not at.exception, at.exception
        assert [e.value for e in at.error if "full name" in e.value.lower()]
        assert not [b for b in at.button if b.key == "wb_confirm_btn_1"]

        # Valid name & course -> Preview -> Confirm & Generate Weekly Badge
        at.text_input(key=f"wb_name_{syl_id}_1").set_value("Maya Patel")
        at.button(key="wb_preview_btn_1").click().run()
        assert not at.exception, at.exception
        at.button(key="wb_confirm_btn_1").click().run()
        assert not at.exception, at.exception

        # Valid Course Certificate -> Preview -> Confirm & Generate
        at.text_input(key=f"cc_name_{syl_id}").set_value("Maya Patel")
        at.button(key=f"cc_preview_btn_{syl_id}").click().run()
        assert not at.exception, at.exception
        at.button(key=f"cc_confirm_btn_{syl_id}").click().run()
        assert not at.exception, at.exception

        conn_check = get_connection(db_file)
        try:
            badges = list_weekly_badges(conn_check, learner_id=owner_id)
            certs = list_course_certificates(conn_check, learner_id=owner_id)
            assert len(badges) == 1
            assert badges[0]["tier_code"] == "steady_progress"
            assert len(certs) == 1
            assert certs[0]["learner_full_name"] == "Maya Patel"
        finally:
            conn_check.close()
