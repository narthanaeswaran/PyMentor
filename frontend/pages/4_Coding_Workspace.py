"""Phase 3 page: Topic lesson, Python editor, local subprocess terminal, and AI hints."""

from __future__ import annotations

from pathlib import Path as _Path  # PROJECT_ROOT_BOOTSTRAP
import sys as _sys
_ROOT = str(_Path(__file__).resolve().parents[2])
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from typing import Any

import streamlit as st

from backend.configuration.chatbot import format_api_error
from frontend.components.session import render_app_sidebar
from frontend.components.theme import get_app_favicon
from backend.models.connection import get_connection
from backend.configuration.grounding import gather_python_resources
from backend.services.credits import (
    award_for_unique_idea,
    deduct_for_show_solution,
    get_credit_balance,
    get_credit_config,
)
from backend.services.feedback import evaluate_unique_idea, get_code_feedback
from backend.services.runner import (
    ExecutionResult,
    TestSuiteResult,
    evaluate_test_cases,
    run_python_code,
)
from backend.services.workspace import (
    complete_workspace_task,
    get_topic_workspace_data,
    list_workspace_topics,
    save_code_attempt,
)


def _init_workspace_state(topic_id: int, default_code: str) -> None:
    editor_key = f"ws_code_{topic_id}"
    if editor_key not in st.session_state:
        st.session_state[editor_key] = default_code
    if "ws_last_result" not in st.session_state:
        st.session_state.ws_last_result = {}
    if "ws_last_tests" not in st.session_state:
        st.session_state.ws_last_tests = {}
    if "ws_last_feedback" not in st.session_state:
        st.session_state.ws_last_feedback = {}
    if "ws_notices" not in st.session_state:
        st.session_state.ws_notices = {}


def _reset_workspace_callback(topic_id: int, starter_code: str) -> None:
    """Restore starter code and clear previous outputs before widget instantiation."""
    st.session_state[f"ws_code_{topic_id}"] = starter_code
    st.session_state.get("ws_last_result", {}).pop(topic_id, None)
    st.session_state.get("ws_last_tests", {}).pop(topic_id, None)
    st.session_state.get("ws_last_feedback", {}).pop(topic_id, None)
    st.session_state.get("ws_notices", {}).pop(topic_id, None)


def _load_attempt_callback(topic_id: int, attempt_code: str) -> None:
    """Load a saved attempt into the editor before widget instantiation."""
    st.session_state[f"ws_code_{topic_id}"] = attempt_code


def _render_lesson_pane(topic: dict[str, Any], attempts: list[dict[str, Any]]) -> None:
    with st.container(border=True):
        st.subheader(f"{topic['order_index'] + 1}. {topic['title']}")
        st.caption(
            f"Syllabus: {topic['syllabus_title']} (v{topic['syllabus_version']}) • "
            f"Estimated: {topic['estimated_minutes']} min"
        )
        st.markdown(topic["lesson_markdown"] or "No lesson notes provided.")

        if topic.get("exercise_prompt"):
            st.markdown("---")
            st.markdown("**Practice Exercise**")
            st.info(topic["exercise_prompt"])

        refs = gather_python_resources(f"{topic['title']} {topic.get('exercise_prompt', '')}")
        if refs:
            links = " • ".join(f"[{r.title}]({r.url})" for r in refs)
            st.caption(f"Official References: {links}")

    with st.expander(f"Saved Attempts ({len(attempts)})", expanded=False):
        if not attempts:
            st.caption("No saved runs yet. Click **Run code** or **Complete task** to save progress.")
        else:
            for att in attempts[:10]:
                status_label = "Passed" if att["passed"] else f"Exit {att['exit_code']}"
                st.markdown(
                    f"**#{att['id']}** • `{status_label}` • {att['duration_ms']} ms • `{att['created_at_utc'][:19]}`"
                )
                st.button(
                    f"Load Attempt #{att['id']}",
                    key=f"load_att_{att['id']}",
                    on_click=_load_attempt_callback,
                    args=(int(topic["id"]), att["code"]),
                )


def _render_terminal_output(
    result: ExecutionResult | None,
    suite: TestSuiteResult | None,
    *,
    has_tests: bool,
) -> None:
    st.markdown("#### Output Terminal")
    if result is None and suite is None:
        st.caption("Click **Run code** to see stdout, stderr, and execution time here.")
        if not has_tests:
            st.caption("No automated exercise tests are configured for this topic yet.")
        return

    if result is not None:
        badge = (
            "Timed out"
            if result.timed_out
            else ("Success (exit 0)" if result.exit_code == 0 else f"Error (exit {result.exit_code})")
        )
        st.caption(f"Status: **{badge}** • Time: {result.duration_ms} ms")
        if result.stdout:
            st.code(result.stdout, language="text")
        else:
            st.caption("stdout: (empty)")
        if result.stderr:
            st.error(result.stderr)

    if suite is not None:
        st.markdown("#### Challenge Tests")
        for tc in suite.public_results:
            icon = "✅" if tc.passed else "❌"
            with st.container(border=True):
                st.markdown(f"{icon} **{tc.name}**")
                if not tc.passed:
                    st.caption(f"Expected: `{tc.expected}` | Actual: `{tc.actual}`")
                    if tc.stderr:
                        st.error(tc.stderr)
        if suite.hidden_total > 0:
            st.info(
                f"Hidden Tests: **{suite.hidden_passed} / {suite.hidden_total} passed**"
            )
    elif not has_tests:
        st.caption("No automated exercise tests are configured for this topic yet.")


def main() -> None:
    """Render the distraction-free Lesson & Python Coding Workspace page."""
    st.set_page_config(
        page_title="PyMentor — Coding Workspace",
        page_icon=get_app_favicon(),
        layout="wide",
    )
    ctx = render_app_sidebar(active_page="workspace")
    user = ctx["user"]

    # Monospace code editor styling (kept local and clean)
    st.markdown(
        """
        <style>
        textarea[aria-label="Python Code Editor"] {
            font-family: "JetBrains Mono", "Consolas", "Courier New", monospace !important;
            font-size: 0.9rem !important;
            line-height: 1.45 !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    st.markdown('<h1 class="pym-greeting">💻 Lesson & Coding Workspace</h1>', unsafe_allow_html=True)
    st.markdown(
        '<div class="pym-subgreeting">Practice Python locally with isolated temp-directory execution and progressive hints</div>',
        unsafe_allow_html=True,
    )

    credit_cfg = get_credit_config()
    conn = get_connection()
    try:
        current_credits = get_credit_balance(conn, learner_id=int(user["id"]), config=credit_cfg)
        topics = list_workspace_topics(conn, owner_id=int(user["id"]))
        if not topics:
            st.info("No approved syllabus topics yet. Create and approve a syllabus first.")
            if st.button("Create syllabus", type="primary"):
                st.switch_page("pages/2_Syllabus_Planner.py")
            return

        topic_labels = {
            f"v{t['syllabus_version']} • {t['order_index'] + 1}. {t['title']}": int(t["id"])
            for t in topics
        }
        label_list = list(topic_labels.keys())
        preselected_topic_id = st.session_state.get("workspace_topic_id")
        default_idx = 0
        if preselected_topic_id is not None:
            for idx, lbl in enumerate(label_list):
                if topic_labels[lbl] == int(preselected_topic_id):
                    default_idx = idx
                    break

        chosen_label = st.selectbox(
            "Select Lesson Topic",
            options=label_list,
            index=default_idx,
            key="ws_topic_select",
        )
        topic_id = topic_labels[chosen_label]
        st.session_state["workspace_topic_id"] = topic_id

        ws_data = get_topic_workspace_data(
            conn,
            owner_id=int(user["id"]),
            topic_id=topic_id,
        )
    finally:
        conn.close()

    if ws_data is None:
        st.error("Could not load selected topic.")
        return

    topic = ws_data["topic"]
    linked_tasks = ws_data["tasks"]
    attempts = ws_data["attempts"]

    # Choose default code: latest saved attempt on reload, otherwise starter_code
    latest_code = attempts[0]["code"] if attempts else (topic.get("starter_code") or "# Write your Python code here\n")
    _init_workspace_state(topic_id, latest_code)

    selected_task_id: int | None = None
    if linked_tasks:
        task_options = {
            f"[{t['status']}] {t['title']}": int(t["id"]) for t in linked_tasks
        }
        task_labels = list(task_options.keys())
        pre_task = st.session_state.get("workspace_task_id")
        t_idx = 0
        if pre_task is not None:
            for idx, lbl in enumerate(task_labels):
                if task_options[lbl] == int(pre_task):
                    t_idx = idx
                    break
        chosen_task_lbl = st.selectbox(
            "Linked Study Task",
            options=task_labels,
            index=t_idx,
            key=f"ws_task_sel_{topic_id}",
        )
        selected_task_id = task_options[chosen_task_lbl]

    left_col, right_col = st.columns([1.05, 1.25], gap="medium")
    with left_col:
        _render_lesson_pane(topic, attempts)

    with right_col:
        st.caption(
            f"Cheerful Credits: **{current_credits}** • "
            "Local development runner only (trusted personal code; 5s timeout, stripped env, isolated temp folder)."
        )
        editor_key = f"ws_code_{topic_id}"
        code_text = st.text_area(
            "Python Code Editor",
            key=editor_key,
            height=260,
        )

        with st.expander("Program Input (stdin) & Temp Workspace File", expanded=False):
            stdin_text = st.text_area(
                "Standard Input (stdin)",
                height=70,
                placeholder="Optional input lines for input()...",
                key=f"ws_stdin_{topic_id}",
            )
            c_fn, c_fc = st.columns([1, 2])
            with c_fn:
                extra_filename = st.text_input(
                    "Temp file name (optional)",
                    placeholder="e.g. sample.txt",
                    key=f"ws_file_name_{topic_id}",
                ).strip()
            with c_fc:
                extra_content = st.text_area(
                    "Temp file content",
                    height=70,
                    placeholder="Optional file content for open('sample.txt') exercises...",
                    key=f"ws_file_content_{topic_id}",
                )

        extra_files = (
            {extra_filename: extra_content} if extra_filename else None
        )
        has_tests = bool(topic.get("public_tests") or topic.get("hidden_tests"))
        starter_fallback = topic.get("starter_code") or "# Write your Python code here\n"

        r1_c1, r1_c2, r1_c3 = st.columns(3)
        run_clicked = r1_c1.button("Run code", type="primary", key=f"btn_run_{topic_id}", use_container_width=True)
        tests_clicked = r1_c2.button("Run Tests", key=f"btn_tests_{topic_id}", use_container_width=True)
        r1_c3.button(
            "Reset",
            key=f"btn_reset_{topic_id}",
            on_click=_reset_workspace_callback,
            args=(topic_id, starter_fallback),
            use_container_width=True,
        )

        r2_c1, r2_c2, r2_c3 = st.columns(3)
        hint_clicked = r2_c1.button("Get Hint", key=f"btn_hint_{topic_id}", use_container_width=True)
        sol_clicked = r2_c2.button(
            f"Show Solution (-{credit_cfg.show_solution_cost} cr)",
            key=f"btn_sol_{topic_id}",
            help=f"Costs {credit_cfg.show_solution_cost} Cheerful Credits once per distinct code attempt (all features remain accessible even at 0 credits).",
            use_container_width=True,
        )
        done_clicked = r2_c3.button("Complete task", key=f"btn_done_{topic_id}", use_container_width=True)
        st.caption(
            f"Show Solution costs {credit_cfg.show_solution_cost} credits once per distinct attempt "
            f"(+{credit_cfg.unique_idea_award} credits if your passing code demonstrates a verified unique idea)."
        )

        if run_clicked:
            res = run_python_code(
                code_text,
                stdin_text=stdin_text,
                extra_files=extra_files,
            )
            st.session_state.ws_last_result[topic_id] = res
            st.session_state.ws_notices.pop(topic_id, None)
            passed = (not res.timed_out) and (res.exit_code == 0)

            unique_res = None
            if passed and ctx.get("api_key"):
                unique_res = evaluate_unique_idea(
                    api_key=str(ctx["api_key"]),
                    model=str(ctx["model"]),
                    topic_title=str(topic["title"]),
                    starter_code=starter_fallback,
                    code=code_text,
                    result=res,
                )

            conn = get_connection()
            try:
                save_code_attempt(
                    conn,
                    owner_id=int(user["id"]),
                    topic_id=topic_id,
                    task_id=selected_task_id,
                    code=code_text,
                    stdin_text=stdin_text,
                    result=res,
                    passed=passed,
                )
                if unique_res is not None:
                    award = award_for_unique_idea(
                        conn,
                        learner_id=int(user["id"]),
                        topic_id=topic_id,
                        topic_title=str(topic["title"]),
                        idea_key=unique_res["idea_key"],
                        reason=unique_res["reason"],
                        config=credit_cfg,
                    )
                    if award["applied"]:
                        msg = f"Unique idea verified! +{award['delta']} Cheerful Credits: {unique_res['reason']}"
                        if award["milestone_awarded"]:
                            msg += " Milestone badge unlocked!"
                        st.session_state.ws_notices[topic_id] = ("success", msg)
            finally:
                conn.close()
            st.rerun()

        if tests_clicked:
            if not has_tests:
                st.session_state.ws_notices[topic_id] = (
                    "info",
                    "No automated exercise tests are configured for this topic yet. Use **Run code** to test your program.",
                )
            else:
                suite = evaluate_test_cases(
                    code_text,
                    public_tests=topic.get("public_tests"),
                    hidden_tests=topic.get("hidden_tests"),
                )
                st.session_state.ws_last_tests[topic_id] = suite
                summary_line = (
                    f"Public tests: {sum(1 for t in suite.public_results if t.passed)}/{len(suite.public_results)} passed; "
                    f"Hidden tests: {suite.hidden_passed}/{suite.hidden_total} passed."
                )
                test_exec = ExecutionResult(
                    stdout=summary_line,
                    stderr="",
                    exit_code=0 if suite.all_passed else 1,
                    duration_ms=0,
                    timed_out=False,
                )
                st.session_state.ws_notices[topic_id] = (
                    "success" if suite.all_passed else "warning",
                    "All public and hidden tests passed!" if suite.all_passed else "Some challenge tests failed—review the results below.",
                )
                conn = get_connection()
                try:
                    save_code_attempt(
                        conn,
                        owner_id=int(user["id"]),
                        topic_id=topic_id,
                        task_id=selected_task_id,
                        code=code_text,
                        stdin_text=stdin_text,
                        result=test_exec,
                        passed=suite.all_passed,
                    )
                finally:
                    conn.close()
                st.rerun()

        if hint_clicked or sol_clicked:
            last_res: ExecutionResult | None = st.session_state.ws_last_result.get(topic_id)
            with st.spinner("PyMentor is reviewing your code..."):
                try:
                    fb = get_code_feedback(
                        api_key=str(ctx["api_key"]),
                        model=str(ctx["model"]),
                        topic_title=str(topic["title"]),
                        exercise_prompt=str(topic.get("exercise_prompt") or ""),
                        code=code_text,
                        result=last_res,
                        reveal_solution=bool(sol_clicked),
                    )
                    st.session_state.ws_last_feedback[topic_id] = fb
                    if sol_clicked:
                        conn = get_connection()
                        try:
                            ded = deduct_for_show_solution(
                                conn,
                                learner_id=int(user["id"]),
                                topic_id=topic_id,
                                topic_title=str(topic["title"]),
                                code=code_text,
                                config=credit_cfg,
                            )
                        finally:
                            conn.close()
                        if ded["applied"] and ded["delta"] < 0:
                            st.session_state.ws_notices[topic_id] = (
                                "info",
                                f"Show Solution used {ded['delta']} Cheerful Credits (balance: {ded['balance']} cr).",
                            )
                        elif ded["applied"] and ded["delta"] == 0:
                            st.session_state.ws_notices[topic_id] = (
                                "info",
                                "Solution shown at 0 credits—learning tools stay free at every balance.",
                            )
                        st.rerun()
                except ValueError as exc:
                    st.warning(str(exc))
                except Exception as exc:
                    st.error(format_api_error(exc))

        if done_clicked:
            res = run_python_code(
                code_text,
                stdin_text=stdin_text,
                extra_files=extra_files,
            )
            st.session_state.ws_last_result[topic_id] = res

            suite = None
            if has_tests:
                suite = evaluate_test_cases(
                    code_text,
                    public_tests=topic.get("public_tests"),
                    hidden_tests=topic.get("hidden_tests"),
                )
                st.session_state.ws_last_tests[topic_id] = suite

            passed = suite.all_passed if suite is not None else (not res.timed_out and res.exit_code == 0)
            if has_tests and not passed:
                st.session_state.ws_notices[topic_id] = (
                    "warning",
                    "Tests did not all pass yet—fix the failing cases or check Get Hint.",
                )
                st.rerun()
            else:
                unique_res = None
                if not res.timed_out and res.exit_code == 0 and ctx.get("api_key"):
                    unique_res = evaluate_unique_idea(
                        api_key=str(ctx["api_key"]),
                        model=str(ctx["model"]),
                        topic_title=str(topic["title"]),
                        starter_code=starter_fallback,
                        code=code_text,
                        result=res,
                    )

                conn = get_connection()
                try:
                    outcome = complete_workspace_task(
                        conn,
                        owner_id=int(user["id"]),
                        topic_id=topic_id,
                        task_id=selected_task_id,
                        code=code_text,
                        stdin_text=stdin_text,
                        result=res,
                        passed=passed,
                        iana_timezone=str(user["iana_timezone"]),
                    )
                    msg = f"Saved attempt #{outcome['attempt_id']} and updated your progress!"
                    if unique_res is not None:
                        award = award_for_unique_idea(
                            conn,
                            learner_id=int(user["id"]),
                            topic_id=topic_id,
                            topic_title=str(topic["title"]),
                            idea_key=unique_res["idea_key"],
                            reason=unique_res["reason"],
                            config=credit_cfg,
                        )
                        if award["applied"]:
                            msg += f" Unique idea verified (+{award['delta']} cr): {unique_res['reason']}"
                    if outcome["newly_awarded_badge"]:
                        msg += " You also earned the 'Syllabus Completed' badge!"
                    st.session_state.ws_notices[topic_id] = ("success", msg)
                finally:
                    conn.close()
                st.rerun()

        notice = st.session_state.ws_notices.get(topic_id)
        if notice:
            level, message = notice
            if level == "success":
                st.success(message)
            elif level == "warning":
                st.warning(message)
            else:
                st.info(message)

        _render_terminal_output(
            st.session_state.ws_last_result.get(topic_id),
            st.session_state.ws_last_tests.get(topic_id),
            has_tests=has_tests,
        )

        fb_text = st.session_state.ws_last_feedback.get(topic_id)
        if fb_text:
            st.markdown("#### Mentor Feedback")
            with st.container(border=True):
                st.markdown(fb_text)


if __name__ == "__main__":
    main()
