"""Local-only Python subprocess code runner with temp directory isolation and timeout.

WARNING: Subprocess execution on the local OS is intended ONLY for trusted personal
code during local development. It is NOT a multi-tenant security sandbox and must
not be exposed to untrusted public users.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from typing import Any

DEFAULT_TIMEOUT_SECONDS = 5.0
DEFAULT_MAX_OUTPUT_CHARS = 16_000


@dataclass(frozen=True)
class ExecutionResult:
    """Captured output from one isolated subprocess Python run."""

    stdout: str
    stderr: str
    exit_code: int
    duration_ms: int
    timed_out: bool = False


@dataclass(frozen=True)
class TestCaseResult:
    """Result for a single public or hidden challenge test case."""

    name: str
    passed: bool
    is_hidden: bool
    expected: str
    actual: str
    stderr: str
    timed_out: bool = False


@dataclass(frozen=True)
class TestSuiteResult:
    """Aggregated public and hidden test outcomes."""

    public_results: list[TestCaseResult]
    hidden_passed: int
    hidden_total: int
    all_passed: bool


def _build_sanitized_env() -> dict[str, str]:
    """Build a minimal environment dictionary stripping API keys and .env secrets."""
    safe_env: dict[str, str] = {
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
    }
    for key in ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP"):
        val = os.environ.get(key)
        if val:
            safe_env[key] = val
    return safe_env


def _truncate_output(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    return (
        text[:max_chars]
        + f"\n\n[Output truncated at {max_chars:,} characters]"
    )


def _write_extra_files(workdir: Path, extra_files: dict[str, str] | None) -> None:
    if not extra_files:
        return
    base = workdir.resolve()
    for rel_name, content in extra_files.items():
        clean_name = str(rel_name).strip()
        if not clean_name:
            continue
        target = (base / clean_name).resolve()
        if base not in target.parents and target != base:
            raise ValueError(f"Unsafe file path '{rel_name}' outside workspace.")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(str(content), encoding="utf-8")


def run_python_code(
    code: str,
    *,
    stdin_text: str = "",
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    max_output_chars: int = DEFAULT_MAX_OUTPUT_CHARS,
    extra_files: dict[str, str] | None = None,
) -> ExecutionResult:
    """Execute Python code in a fresh subprocess and temporary working directory."""
    if not isinstance(code, str) or not code.strip():
        return ExecutionResult(
            stdout="",
            stderr="No Python code to run.",
            exit_code=1,
            duration_ms=0,
            timed_out=False,
        )

    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="pymentor_run_") as tmp_dir:
        workdir = Path(tmp_dir)
        _write_extra_files(workdir, extra_files)
        script_path = workdir / "main.py"
        script_path.write_text(code, encoding="utf-8")

        try:
            proc = subprocess.run(
                [sys.executable, "-I", str(script_path)],
                input=stdin_text,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=str(workdir),
                env=_build_sanitized_env(),
                timeout=timeout_seconds,
            )
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            return ExecutionResult(
                stdout=_truncate_output(proc.stdout or "", max_output_chars),
                stderr=_truncate_output(proc.stderr or "", max_output_chars),
                exit_code=int(proc.returncode),
                duration_ms=elapsed_ms,
                timed_out=False,
            )
        except subprocess.TimeoutExpired as exc:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            out_str = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            err_str = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            timeout_note = f"\nExecution timed out after {timeout_seconds:.1f}s (possible infinite loop)."
            return ExecutionResult(
                stdout=_truncate_output(out_str, max_output_chars),
                stderr=_truncate_output((err_str + timeout_note).strip(), max_output_chars),
                exit_code=-1,
                duration_ms=elapsed_ms,
                timed_out=True,
            )


def evaluate_test_cases(
    code: str,
    *,
    public_tests: list[dict[str, Any]] | None = None,
    hidden_tests: list[dict[str, Any]] | None = None,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
) -> TestSuiteResult:
    """Run public and hidden challenge tests, each in its own isolated subprocess."""
    all_specs: list[tuple[bool, dict[str, Any]]] = [
        (False, tc) for tc in (public_tests or [])
    ] + [
        (True, tc) for tc in (hidden_tests or [])
    ]

    public_results: list[TestCaseResult] = []
    hidden_passed = 0
    hidden_total = len(hidden_tests or [])
    all_passed = True

    for idx, (is_hidden, spec) in enumerate(all_specs, start=1):
        name = str(spec.get("name") or f"Test {idx}")
        stdin_val = str(spec.get("stdin", ""))
        expected_stdout = str(spec.get("expected_stdout", "")).strip()
        extra_files = spec.get("extra_files")

        res = run_python_code(
            code,
            stdin_text=stdin_val,
            timeout_seconds=timeout_seconds,
            extra_files=extra_files if isinstance(extra_files, dict) else None,
        )
        actual_stdout = res.stdout.strip()
        passed = (
            not res.timed_out
            and res.exit_code == 0
            and actual_stdout == expected_stdout
        )
        if not passed:
            all_passed = False

        if is_hidden:
            if passed:
                hidden_passed += 1
        else:
            public_results.append(
                TestCaseResult(
                    name=name,
                    passed=passed,
                    is_hidden=False,
                    expected=expected_stdout,
                    actual=actual_stdout,
                    stderr=res.stderr,
                    timed_out=res.timed_out,
                )
            )

    return TestSuiteResult(
        public_results=public_results,
        hidden_passed=hidden_passed,
        hidden_total=hidden_total,
        all_passed=all_passed,
    )
