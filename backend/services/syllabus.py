"""Syllabus validation, scheduling, and SQLite approval persistence."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time as dt_time, timedelta, timezone
import json
import sqlite3
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from backend.models.connection import transaction
from backend.models.queries import utc_now_iso


class SyllabusValidationError(ValueError):
    """Raised when an AI-generated or manually edited syllabus fails validation."""


@dataclass
class TopicDraft:
    """Editable topic draft before explicit learner approval."""

    title: str
    lesson_markdown: str
    exercise_prompt: str = ""
    starter_code: str = ""
    estimated_minutes: int = 45
    tasks: list[str] = field(default_factory=list)
    public_tests: list[dict[str, Any]] = field(default_factory=list)
    hidden_tests: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class SyllabusDraft:
    """Editable syllabus draft containing ordered topics."""

    title: str
    goal_summary: str
    hours_per_week: float
    topics: list[TopicDraft]


def extract_json_object(raw_text: str) -> str:
    """Strip markdown code fences and locate the outermost JSON object."""
    text = raw_text.strip()
    if not text:
        raise SyllabusValidationError("AI returned an empty response instead of a syllabus.")

    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()

    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise SyllabusValidationError(
            "Could not find a valid JSON syllabus object in the AI response."
        )
    return text[start : end + 1]


def _require_non_empty_str(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SyllabusValidationError(f"Missing or empty '{field_name}'.")
    return value.strip()


def _normalize_test_cases(raw_tests: Any, *, prefix: str) -> list[dict[str, Any]]:
    """Normalize optional public/hidden challenge test dicts into safe test specs."""
    if not isinstance(raw_tests, list):
        return []
    cleaned: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_tests, start=1):
        if not isinstance(item, dict):
            continue
        if "expected_stdout" not in item:
            continue
        entry: dict[str, Any] = {
            "name": str(item.get("name") or f"{prefix} Test {idx}").strip(),
            "stdin": str(item.get("stdin", "")),
            "expected_stdout": str(item.get("expected_stdout", "")).strip(),
        }
        if isinstance(item.get("extra_files"), dict):
            entry["extra_files"] = item["extra_files"]
        cleaned.append(entry)
    return cleaned


def validate_syllabus_draft(draft: SyllabusDraft) -> SyllabusDraft:
    """Validate an already-constructed SyllabusDraft before DB persistence."""
    clean_title = _require_non_empty_str(draft.title, "title")
    clean_goal = _require_non_empty_str(draft.goal_summary, "goal_summary")

    if not isinstance(draft.hours_per_week, (int, float)) or draft.hours_per_week <= 0 or draft.hours_per_week > 80:
        raise SyllabusValidationError("'hours_per_week' must be between 0.5 and 80.")

    if not draft.topics:
        raise SyllabusValidationError("Syllabus must contain at least one topic.")

    clean_topics: list[TopicDraft] = []
    for idx, topic in enumerate(draft.topics, start=1):
        t_title = _require_non_empty_str(topic.title, f"topics[{idx}].title")
        t_lesson = _require_non_empty_str(
            topic.lesson_markdown, f"topics[{idx}].lesson_markdown"
        )
        if not isinstance(topic.estimated_minutes, int) or topic.estimated_minutes < 5 or topic.estimated_minutes > 600:
            raise SyllabusValidationError(
                f"topics[{idx}].estimated_minutes must be an integer between 5 and 600."
            )
        clean_tasks = [t.strip() for t in topic.tasks if isinstance(t, str) and t.strip()]
        if not clean_tasks:
            raise SyllabusValidationError(
                f"Topic '{t_title}' must include at least one study/practice task."
            )
        clean_topics.append(
            TopicDraft(
                title=t_title,
                lesson_markdown=t_lesson,
                exercise_prompt=(topic.exercise_prompt or "").strip(),
                starter_code=(topic.starter_code or "").rstrip(),
                estimated_minutes=topic.estimated_minutes,
                tasks=clean_tasks,
                public_tests=_normalize_test_cases(topic.public_tests, prefix="Public"),
                hidden_tests=_normalize_test_cases(topic.hidden_tests, prefix="Hidden"),
            )
        )

    return SyllabusDraft(
        title=clean_title,
        goal_summary=clean_goal,
        hours_per_week=float(draft.hours_per_week),
        topics=clean_topics,
    )


def parse_and_validate_syllabus_json(
    raw_text: str,
    *,
    hours_per_week: float,
) -> SyllabusDraft:
    """Parse raw JSON text from Gemini into a strictly validated SyllabusDraft."""
    json_str = extract_json_object(raw_text)
    try:
        payload = json.loads(json_str)
    except json.JSONDecodeError as exc:
        raise SyllabusValidationError(f"Invalid JSON syllabus format: {exc.msg}") from exc

    if not isinstance(payload, dict):
        raise SyllabusValidationError("Syllabus JSON must be an object at the top level.")

    raw_topics = payload.get("topics")
    if not isinstance(raw_topics, list) or not raw_topics:
        raise SyllabusValidationError("Syllabus JSON must contain a non-empty 'topics' list.")

    parsed_topics: list[TopicDraft] = []
    for idx, item in enumerate(raw_topics, start=1):
        if not isinstance(item, dict):
            raise SyllabusValidationError(f"topics[{idx}] must be an object.")
        est_raw = item.get("estimated_minutes", 45)
        if isinstance(est_raw, bool) or not isinstance(est_raw, int):
            raise SyllabusValidationError(f"topics[{idx}].estimated_minutes must be an integer.")

        raw_tasks = item.get("tasks")
        if not isinstance(raw_tasks, list):
            raise SyllabusValidationError(f"topics[{idx}].tasks must be a list of strings.")

        parsed_topics.append(
            TopicDraft(
                title=str(item.get("title", "")),
                lesson_markdown=str(item.get("lesson_markdown", "")),
                exercise_prompt=str(item.get("exercise_prompt", "")),
                starter_code=str(item.get("starter_code", "")),
                estimated_minutes=est_raw,
                tasks=[str(t) for t in raw_tasks],
                public_tests=_normalize_test_cases(item.get("public_tests"), prefix="Public"),
                hidden_tests=_normalize_test_cases(item.get("hidden_tests"), prefix="Hidden"),
            )
        )

    draft = SyllabusDraft(
        title=str(payload.get("title", "")),
        goal_summary=str(payload.get("goal_summary", "")),
        hours_per_week=float(hours_per_week),
        topics=parsed_topics,
    )
    return validate_syllabus_draft(draft)


def local_date_to_utc_iso(
    local_day: date,
    iana_timezone: str,
    local_hour: int = 19,
) -> str:
    """Convert a learner's local calendar date (at evening study hour) to UTC ISO-8601."""
    try:
        tz = ZoneInfo(iana_timezone)
    except ZoneInfoNotFoundError as exc:
        raise SyllabusValidationError(f"Unknown timezone '{iana_timezone}'.") from exc

    local_dt = datetime.combine(local_day, dt_time(hour=local_hour, minute=0), tzinfo=tz)
    return local_dt.astimezone(timezone.utc).isoformat()


def build_default_task_schedule(
    draft: SyllabusDraft,
    *,
    start_date: date,
) -> list[dict[str, Any]]:
    """Generate editable task schedule rows spaced cleanly by available weekly hours."""
    validate_syllabus_draft(draft)
    # Approximate sessions per week (minimum 2, capped at 7) based on weekly hours.
    sessions_per_week = max(2, min(7, round(draft.hours_per_week / 1.0)))
    day_step = max(1, round(7 / sessions_per_week))

    scheduled: list[dict[str, Any]] = []
    current_day = start_date
    for topic_idx, topic in enumerate(draft.topics):
        for task_title in topic.tasks:
            scheduled.append(
                {
                    "topic_index": topic_idx,
                    "topic_title": topic.title,
                    "title": task_title,
                    "due_date": current_day,
                }
            )
            current_day = current_day + timedelta(days=day_step)
    return scheduled


def approve_and_save_syllabus(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    draft: SyllabusDraft,
    scheduled_tasks: list[dict[str, Any]],
    iana_timezone: str = "UTC",
) -> int:
    """Validate and atomically save an explicitly approved syllabus, topics, and tasks."""
    clean_draft = validate_syllabus_draft(draft)
    if not scheduled_tasks:
        raise SyllabusValidationError("At least one scheduled task is required before saving.")

    # Validate timezone and all task rows before starting the DB transaction.
    normalized_tasks: list[tuple[int, str, str]] = []
    topic_count = len(clean_draft.topics)
    for idx, task in enumerate(scheduled_tasks, start=1):
        t_idx = task.get("topic_index")
        if not isinstance(t_idx, int) or t_idx < 0 or t_idx >= topic_count:
            raise SyllabusValidationError(f"Task #{idx} references an invalid topic.")
        t_title = _require_non_empty_str(task.get("title"), f"scheduled_tasks[{idx}].title")
        due_val = task.get("due_date")
        if isinstance(due_val, str):
            try:
                due_val = date.fromisoformat(due_val)
            except ValueError as exc:
                raise SyllabusValidationError(
                    f"Task '{t_title}' has invalid date '{due_val}'."
                ) from exc
        if not isinstance(due_val, date):
            raise SyllabusValidationError(f"Task '{t_title}' is missing a valid due date.")
        due_utc = local_date_to_utc_iso(due_val, iana_timezone)
        normalized_tasks.append((t_idx, t_title, due_utc))

    now = utc_now_iso()
    started_at_utc = (
        min(due_utc for _, _, due_utc in normalized_tasks)
        if normalized_tasks
        else now
    )
    with transaction(conn):
        version_row = conn.execute(
            "SELECT COALESCE(MAX(version), 0) AS max_ver FROM syllabuses WHERE owner_id = ?",
            (owner_id,),
        ).fetchone()
        next_version = int(version_row["max_ver"]) + 1 if version_row else 1

        syl_cur = conn.execute(
            """
            INSERT INTO syllabuses (
                owner_id, title, goal_summary, hours_per_week,
                status, version, started_at_utc, approved_at_utc, created_at_utc
            ) VALUES (?, ?, ?, ?, 'approved', ?, ?, ?, ?)
            """,
            (
                owner_id,
                clean_draft.title,
                clean_draft.goal_summary,
                clean_draft.hours_per_week,
                next_version,
                started_at_utc,
                now,
                now,
            ),
        )
        syllabus_id = int(syl_cur.lastrowid)

        topic_id_by_index: dict[int, int] = {}
        for idx, topic in enumerate(clean_draft.topics):
            topic_cur = conn.execute(
                """
                INSERT INTO topics (
                    syllabus_id, owner_id, order_index, title,
                    lesson_markdown, starter_code, exercise_prompt,
                    public_tests_json, hidden_tests_json, estimated_minutes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    syllabus_id,
                    owner_id,
                    idx,
                    topic.title,
                    topic.lesson_markdown,
                    topic.starter_code,
                    topic.exercise_prompt,
                    json.dumps(topic.public_tests),
                    json.dumps(topic.hidden_tests),
                    topic.estimated_minutes,
                ),
            )
            topic_id_by_index[idx] = int(topic_cur.lastrowid)

        for t_idx, t_title, due_utc in normalized_tasks:
            conn.execute(
                """
                INSERT INTO tasks (
                    owner_id, syllabus_id, topic_id, title,
                    due_at_utc, status, source, created_at_utc
                ) VALUES (?, ?, ?, ?, ?, 'pending', 'syllabus', ?)
                """,
                (
                    owner_id,
                    syllabus_id,
                    topic_id_by_index[t_idx],
                    t_title,
                    due_utc,
                    now,
                ),
            )

    return syllabus_id


def create_manual_starter_draft(
    *,
    goal: str,
    skill_level: str,
    hours_per_week: float,
) -> SyllabusDraft:
    """Create an editable starter Python syllabus without requiring an API call."""
    clean_goal = goal.strip() or "Master Python fundamentals and build practical scripts"
    return SyllabusDraft(
        title=f"Python {skill_level} Learning Plan",
        goal_summary=clean_goal,
        hours_per_week=float(hours_per_week),
        topics=[
            TopicDraft(
                title="Python Variables, Types & Control Flow",
                lesson_markdown=(
                    "Learn Python variables, numbers, strings, `if/elif/else`, "
                    "and `for`/`while` loops with clean PEP 8 style."
                ),
                exercise_prompt="Read space-separated integers from stdin and print `Sum: <total>`.",
                starter_code='nums = [int(x) for x in input().split()]\nprint("Sum:", 0)\n',
                estimated_minutes=45,
                tasks=[
                    "Read lesson & run control-flow examples",
                    "Solve practice: sum numbers from stdin",
                ],
                public_tests=[
                    {"name": "Basic positive numbers", "stdin": "10 20 30\n", "expected_stdout": "Sum: 60"},
                ],
                hidden_tests=[
                    {"name": "Negative and zero values", "stdin": "-5 5 12\n", "expected_stdout": "Sum: 12"},
                ],
            ),
            TopicDraft(
                title="Functions, Lists & Dictionaries",
                lesson_markdown=(
                    "Organize reusable code with `def`, parameters, return values, "
                    "`list` comprehensions, and `dict` lookups."
                ),
                exercise_prompt=(
                    "Implement `word_counts(text)` so reading a line prints sorted "
                    "`word:count` pairs separated by spaces."
                ),
                starter_code=(
                    "def word_counts(text: str) -> dict[str, int]:\n"
                    "    counts: dict[str, int] = {}\n"
                    "    # TODO: count each word in text.split()\n"
                    "    return counts\n\n"
                    "line = input().strip()\n"
                    "res = word_counts(line)\n"
                    'print(" ".join(f"{k}:{res[k]}" for k in sorted(res)))\n'
                ),
                estimated_minutes=60,
                tasks=[
                    "Practice writing pure functions with type hints",
                    "Build word frequency counter exercise",
                ],
                public_tests=[
                    {"name": "Repeated words", "stdin": "hi python hi\n", "expected_stdout": "hi:2 python:1"},
                ],
                hidden_tests=[
                    {"name": "Distinct words", "stdin": "code code test\n", "expected_stdout": "code:2 test:1"},
                ],
            ),
        ],
    )
