"""Unit tests for the local-only Python subprocess runner and challenge isolation."""

from __future__ import annotations

import pytest

from backend.services.runner import evaluate_test_cases, run_python_code


def test_run_correct_code_and_stdin() -> None:
    res = run_python_code(
        "name = input().strip()\nprint(f'Hello, {name}!')\n",
        stdin_text="PyMentor\n",
    )
    assert res.exit_code == 0
    assert res.timed_out is False
    assert res.stdout.strip() == "Hello, PyMentor!"
    assert res.stderr == ""


def test_run_runtime_exception_returns_stderr() -> None:
    res = run_python_code("print(1 / 0)\n")
    assert res.exit_code != 0
    assert res.timed_out is False
    assert "ZeroDivisionError" in res.stderr


def test_run_timeout_on_infinite_loop() -> None:
    res = run_python_code("while True:\n    pass\n", timeout_seconds=0.4)
    assert res.timed_out is True
    assert res.exit_code == -1
    assert "timed out" in res.stderr.lower()


def test_run_truncates_large_output() -> None:
    res = run_python_code("print('A' * 500)\n", max_output_chars=100)
    assert res.exit_code == 0
    assert "Output truncated" in res.stdout


def test_run_strips_api_keys_from_subprocess_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "secret-should-not-leak")
    monkeypatch.setenv("PYMENTOR_DB_PATH", "secret-db-path")
    res = run_python_code(
        "import os\nprint(os.environ.get('GEMINI_API_KEY'), os.environ.get('PYMENTOR_DB_PATH'))\n"
    )
    assert res.exit_code == 0
    assert res.stdout.strip() == "None None"


def test_run_supports_temp_files_and_blocks_traversal() -> None:
    res = run_python_code(
        "with open('sample.txt') as f:\n    print(f.read().strip())\n",
        extra_files={"sample.txt": "42"},
    )
    assert res.exit_code == 0
    assert res.stdout.strip() == "42"

    with pytest.raises(ValueError, match="Unsafe file path"):
        run_python_code("print('hi')\n", extra_files={"../escape.txt": "nope"})


def test_challenge_tests_isolate_each_case() -> None:
    # Test 1 writes marker.txt; Test 2 asserts marker.txt does NOT exist!
    code = (
        "import os\n"
        "mode = input().strip()\n"
        "if mode == 'write':\n"
        "    open('marker.txt', 'w').write('x')\n"
        "    print('wrote')\n"
        "else:\n"
        "    print('exists' if os.path.exists('marker.txt') else 'clean')\n"
    )
    suite = evaluate_test_cases(
        code,
        public_tests=[{"name": "Case 1", "stdin": "write\n", "expected_stdout": "wrote"}],
        hidden_tests=[{"name": "Case 2", "stdin": "check\n", "expected_stdout": "clean"}],
    )
    assert suite.all_passed is True
    assert suite.public_results[0].passed is True
    assert suite.hidden_passed == 1
    assert suite.hidden_total == 1
