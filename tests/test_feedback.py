"""Unit and UI tests for Phase 3 AI feedback, workspace persistence, and completion."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from streamlit.testing.v1 import AppTest

from backend.models.connection import get_connection
from backend.models.migrations import init_db
from backend.models.queries import get_or_create_user
from backend.services.feedback import HINT_SYSTEM_PROMPT, SOLUTION_SYSTEM_PROMPT, get_code_feedback
from backend.services.runner import ExecutionResult, run_python_code
from backend.services.syllabus import (
    approve_and_save_syllabus,
    build_default_task_schedule,
    create_manual_starter_draft,
)
from backend.services.workspace import (
    complete_workspace_task,
    get_topic_workspace_data,
    save_code_attempt,
)


@patch("backend.services.feedback._generate_with_fallback")
def test_get_code_feedback_hints_before_solution_and_untested_guard(
    mock_gen: MagicMock,
) -> None:
    mock_gen.return_value = "Check your loop bounds."
    hint = get_code_feedback(
        api_key="fake-key",
        model="gemini-3.5-flash-lite",
        topic_title="Loops",
        exercise_prompt="Sum 1 to 5",
        code="print(1 + 2)",
        result=None,
        reveal_solution=False,
    )
    assert "loop" in hint.lower()
    call_kw = mock_gen.call_args.kwargs
    assert call_kw["config"].system_instruction == HINT_SYSTEM_PROMPT
    assert "NOT RUN YET" in call_kw["contents"]

    get_code_feedback(
        api_key="fake-key",
        model="gemini-3.5-flash-lite",
        topic_title="Loops",
        exercise_prompt="Sum 1 to 5",
        code="print(15)",
        result=ExecutionResult(stdout="15\n", stderr="", exit_code=0, duration_ms=10),
        reveal_solution=True,
    )
    assert mock_gen.call_args.kwargs["config"].system_instruction == SOLUTION_SYSTEM_PROMPT


def test_workspace_persistence_and_owner_isolation(tmp_path: Path) -> None:
    db_file = tmp_path / "ws_iso.db"
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        alice = get_or_create_user(conn, username="alice", iana_timezone="UTC")
        bob = get_or_create_user(conn, username="bob", iana_timezone="UTC")

        draft = create_manual_starter_draft(
            goal="Learn Python",
            skill_level="Beginner",
            hours_per_week=5.0,
        )
        sched = build_default_task_schedule(draft, start_date=date(2026, 12, 25))
        syl_id = approve_and_save_syllabus(
            conn,
            owner_id=alice["id"],
            draft=draft,
            scheduled_tasks=sched,
            iana_timezone="UTC",
        )
        topic_row = conn.execute(
            "SELECT id FROM topics WHERE syllabus_id = ? ORDER BY order_index LIMIT 1",
            (syl_id,),
        ).fetchone()
        task_row = conn.execute(
            "SELECT id FROM tasks WHERE topic_id = ? LIMIT 1",
            (topic_row["id"],),
        ).fetchone()
        topic_id = int(topic_row["id"])
        task_id = int(task_row["id"])

        assert get_topic_workspace_data(conn, owner_id=bob["id"], topic_id=topic_id) is None

        res = run_python_code("print('ok')\n")
        save_code_attempt(
            conn,
            owner_id=alice["id"],
            topic_id=topic_id,
            task_id=task_id,
            code="print('ok')\n",
            stdin_text="",
            result=res,
            passed=True,
        )
        with pytest.raises(ValueError):
            save_code_attempt(
                conn,
                owner_id=bob["id"],
                topic_id=topic_id,
                task_id=None,
                code="print('hack')\n",
                stdin_text="",
                result=res,
                passed=False,
            )

        data = get_topic_workspace_data(conn, owner_id=alice["id"], topic_id=topic_id)
        assert data is not None
        assert len(data["attempts"]) == 1
        assert data["attempts"][0]["code"] == "print('ok')\n"

        outcome = complete_workspace_task(
            conn,
            owner_id=alice["id"],
            topic_id=topic_id,
            task_id=task_id,
            code="print('done')\n",
            stdin_text="",
            result=res,
            passed=True,
        )
        assert outcome["completed_task_id"] == task_id
    finally:
        conn.close()


def test_coding_workspace_ui_runs_code_completes_and_reloads(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "ws_ui.db"
    monkeypatch.setenv("PYMENTOR_DB_PATH", str(db_file))
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        user = get_or_create_user(conn, username="learner1", iana_timezone="UTC")
        draft = create_manual_starter_draft(
            goal="Learn Python",
            skill_level="Beginner",
            hours_per_week=5.0,
        )
        sched = build_default_task_schedule(draft, start_date=date(2026, 12, 25))
        syl_id = approve_and_save_syllabus(
            conn,
            owner_id=user["id"],
            draft=draft,
            scheduled_tasks=sched,
            iana_timezone="UTC",
        )
        topic_id = int(
            conn.execute(
                "SELECT id FROM topics WHERE syllabus_id = ? ORDER BY order_index LIMIT 1",
                (syl_id,),
            ).fetchone()["id"]
        )
        task_id = int(
            conn.execute(
                "SELECT id FROM tasks WHERE topic_id = ? ORDER BY id LIMIT 1",
                (topic_id,),
            ).fetchone()["id"]
        )
    finally:
        conn.close()

    root = Path(__file__).resolve().parent.parent
    with patch("frontend.components.session.list_available_models", return_value=["gemini-3.5-flash-lite"]):
        at = AppTest.from_file(root / "frontend" / "app.py", default_timeout=15).run()
        at.switch_page("pages/4_Coding_Workspace.py").run()
        assert not at.exception, at.exception

        # 1. Run code independently (must NOT execute challenge tests) and immediately update attempt count
        editor = [ta for ta in at.text_area if ta.key == f"ws_code_{topic_id}"][0]
        editor.set_value("print('Workspace Run OK!')\n")
        [b for b in at.button if b.key == f"btn_run_{topic_id}"][0].click().run()
        assert not at.exception, at.exception
        assert any("Workspace Run OK!" in c.value for c in at.code)
        assert not any("Challenge Tests" in m.value for m in at.markdown)
        assert any(e.label == "Saved Attempts (1)" for e in at.expander)

        # 2. Reset restores starter code and clears previous run output without crashing
        [b for b in at.button if b.key == f"btn_reset_{topic_id}"][0].click().run()
        assert not at.exception, at.exception
        reset_editor = [ta for ta in at.text_area if ta.key == f"ws_code_{topic_id}"][0]
        assert "nums = [int(x) for x in input().split()]" in reset_editor.value
        assert not any("Workspace Run OK!" in c.value for c in at.code)

        # 3. Run Tests independently (fails on starter code, then passes on fixed code)
        [b for b in at.button if b.key == f"btn_tests_{topic_id}"][0].click().run()
        assert not at.exception, at.exception
        assert any("0 / 1 passed" in i.value for i in at.info)
        assert any(e.label == "Saved Attempts (2)" for e in at.expander)

        solution_code = "nums = [int(x) for x in input().split()]\nprint('Sum:', sum(nums))\n"
        [ta for ta in at.text_area if ta.key == f"ws_code_{topic_id}"][0].set_value(solution_code)
        [b for b in at.button if b.key == f"btn_tests_{topic_id}"][0].click().run()
        assert not at.exception, at.exception
        assert any("1 / 1 passed" in i.value for i in at.info)
        assert any(e.label == "Saved Attempts (3)" for e in at.expander)

        # 4. Complete task persists attempt & marks task completed
        [b for b in at.button if b.key == f"btn_done_{topic_id}"][0].click().run()
        assert not at.exception, at.exception
        assert any(e.label == "Saved Attempts (4)" for e in at.expander)

        # 5. Reload workspace and confirm saved code & completed task persisted.
        at_reload = AppTest.from_file(root / "frontend" / "app.py", default_timeout=15).run()
        at_reload.switch_page("pages/4_Coding_Workspace.py").run()
        assert not at_reload.exception, at_reload.exception
        reloaded_editor = [ta for ta in at_reload.text_area if ta.key == f"ws_code_{topic_id}"][0]
        assert "print('Sum:', sum(nums))" in reloaded_editor.value

        conn2 = get_connection(db_file)
        try:
            row = conn2.execute("SELECT status FROM tasks WHERE id = ?", (task_id,)).fetchone()
            assert row["status"] == "completed"
        finally:
            conn2.close()


def test_coding_workspace_no_tests_shows_clear_message(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "ws_no_tests.db"
    monkeypatch.setenv("PYMENTOR_DB_PATH", str(db_file))
    init_db(db_file)
    conn = get_connection(db_file)
    try:
        user = get_or_create_user(conn, username="learner1", iana_timezone="UTC")
        draft = create_manual_starter_draft(
            goal="Learn Python",
            skill_level="Beginner",
            hours_per_week=5.0,
        )
        draft.topics[0].public_tests = []
        draft.topics[0].hidden_tests = []
        sched = build_default_task_schedule(draft, start_date=date(2026, 12, 25))
        syl_id = approve_and_save_syllabus(
            conn,
            owner_id=user["id"],
            draft=draft,
            scheduled_tasks=sched,
            iana_timezone="UTC",
        )
        topic_id = int(
            conn.execute(
                "SELECT id FROM topics WHERE syllabus_id = ? ORDER BY order_index LIMIT 1",
                (syl_id,),
            ).fetchone()["id"]
        )
    finally:
        conn.close()

    root = Path(__file__).resolve().parent.parent
    with patch("frontend.components.session.list_available_models", return_value=["gemini-3.5-flash-lite"]):
        at = AppTest.from_file(root / "frontend" / "app.py", default_timeout=15).run()
        at.switch_page("pages/4_Coding_Workspace.py").run()
        assert any("No automated exercise tests are configured" in c.value for c in at.caption)

        [b for b in at.button if b.key == f"btn_tests_{topic_id}"][0].click().run()
        assert not at.exception, at.exception
        assert any("No automated exercise tests are configured" in i.value for i in at.info)
