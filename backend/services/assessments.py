"""Weekly Python assessments, grading, late-deadline checks, and revision task suggestions."""

from __future__ import annotations

from datetime import date, datetime, timezone
import json
import sqlite3
from typing import Any
from zoneinfo import ZoneInfo

from google.genai import types

from backend.models.connection import transaction
from backend.models.queries import utc_now_iso
from backend.configuration.grounding import format_grounded_context, gather_python_resources
from backend.services.credits import (
    deduct_for_late_assessment,
    get_week_task_map,
)
from backend.services.mentor import _generate_with_fallback
from backend.services.runner import evaluate_test_cases
from backend.services.syllabus import SyllabusValidationError, extract_json_object, local_date_to_utc_iso

ASSESSMENT_GENERATOR_PROMPT = """You are creating a short weekly Python assessment for a learner.
Return ONLY valid JSON (no prose outside JSON) matching this exact schema:
{
  "title": "Week N Python Assessment",
  "questions": [
    {
      "type": "mcq",
      "topic_title": "Exact topic title from the list",
      "prompt": "Clear Python question",
      "options": ["Option A", "Option B", "Option C", "Option D"],
      "correct_answer": "Option A",
      "explanation": "Brief explanation of why this is right."
    },
    {
      "type": "predict_output",
      "topic_title": "Exact topic title from the list",
      "prompt": "What does the following Python code print?",
      "code_snippet": "x = [1, 2, 3]\\nprint(len(x))",
      "expected_output": "3",
      "explanation": "Brief explanation."
    },
    {
      "type": "debug",
      "topic_title": "Exact topic title from the list",
      "prompt": "Fix the bug in this code so it passes the stdin/stdout test.",
      "starter_code": "n = int(input())\\nprint(n + 1)\\n",
      "test_cases": [
        {"name": "Double input", "stdin": "4\\n", "expected_stdout": "8"}
      ],
      "explanation": "Brief explanation of the fix."
    },
    {
      "type": "coding",
      "topic_title": "Exact topic title from the list",
      "prompt": "Write a Python script reading stdin and printing the expected output.",
      "starter_code": "# Write your solution here\\n",
      "test_cases": [
        {"name": "Sample case", "stdin": "hello\\n", "expected_stdout": "HELLO"}
      ],
      "explanation": "Brief explanation."
    }
  ]
}
Requirements:
- Include 4 questions covering all 4 types (mcq, predict_output, debug, coding) based strictly on the provided week's topics.
- Every question must test real Python 3.12+ behaviour with deterministic outputs.
"""


class AssessmentValidationError(ValueError):
    """Raised when generated assessment JSON fails schema validation."""


def _parse_utc(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def list_syllabus_weeks_summary(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    syllabus_id: int,
    iana_timezone: str,
) -> list[dict[str, Any]]:
    """Return week summaries (topics, latest task deadline, completion, assessment) for a syllabus."""
    week_map = get_week_task_map(
        conn,
        owner_id=owner_id,
        syllabus_id=syllabus_id,
        iana_timezone=iana_timezone,
    )
    if not week_map:
        return []

    tz = ZoneInfo(iana_timezone)
    existing_assessments = {
        int(row["week_number"]): dict(row)
        for row in conn.execute(
            """
            SELECT * FROM assessments
            WHERE owner_id = ? AND syllabus_id = ?
            """,
            (owner_id, syllabus_id),
        ).fetchall()
    }

    summaries: list[dict[str, Any]] = []
    for week_num, tasks in week_map.items():
        topic_titles: list[str] = []
        topic_ids: list[int] = []
        for t in tasks:
            if t["topic_title"] not in topic_titles:
                topic_titles.append(str(t["topic_title"]))
                topic_ids.append(int(t["topic_id"]))

        required = [t for t in tasks if t["status"] != "skipped"]
        completed_count = sum(1 for t in required if t["status"] == "completed")
        latest_due_utc = max(str(t["due_at_utc"]) for t in tasks)
        deadline_local = _parse_utc(latest_due_utc).astimezone(tz)

        summaries.append(
            {
                "week_number": week_num,
                "topic_titles": topic_titles,
                "topic_ids": topic_ids,
                "total_tasks": len(required),
                "completed_tasks": completed_count,
                "deadline_utc": latest_due_utc,
                "deadline_local_dt": deadline_local,
                "assessment": existing_assessments.get(week_num),
            }
        )
    return summaries


def get_week_deadline_utc(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    syllabus_id: int,
    week_number: int,
    iana_timezone: str,
) -> datetime | None:
    """Return the latest scheduled task due timestamp in UTC for the given week."""
    week_map = get_week_task_map(
        conn,
        owner_id=owner_id,
        syllabus_id=syllabus_id,
        iana_timezone=iana_timezone,
    )
    tasks = week_map.get(week_number, [])
    if not tasks:
        return None
    latest_iso = max(str(t["due_at_utc"]) for t in tasks)
    return _parse_utc(latest_iso)


def parse_and_validate_assessment_json(
    raw_text: str,
    *,
    week_number: int,
) -> dict[str, Any]:
    """Validate generated weekly assessment JSON strictly."""
    try:
        json_str = extract_json_object(raw_text)
    except SyllabusValidationError as exc:
        raise AssessmentValidationError(str(exc)) from exc
    try:
        payload = json.loads(json_str)
    except json.JSONDecodeError as exc:
        raise AssessmentValidationError(f"Invalid assessment JSON: {exc.msg}") from exc

    if not isinstance(payload, dict):
        raise AssessmentValidationError("Assessment JSON must be an object.")
    raw_questions = payload.get("questions")
    if not isinstance(raw_questions, list) or not raw_questions:
        raise AssessmentValidationError("Assessment must contain at least one question.")

    clean_questions: list[dict[str, Any]] = []
    for idx, q in enumerate(raw_questions, start=1):
        if not isinstance(q, dict):
            raise AssessmentValidationError(f"Question #{idx} must be an object.")
        q_type = str(q.get("type", "")).strip().lower()
        prompt = str(q.get("prompt", "")).strip()
        topic_title = str(q.get("topic_title", "")).strip() or f"Week {week_number} Python"
        explanation = str(q.get("explanation", "")).strip() or "Review the topic lesson."
        if not prompt:
            raise AssessmentValidationError(f"Question #{idx} is missing a prompt.")

        if q_type == "mcq":
            options = [str(o).strip() for o in (q.get("options") or []) if str(o).strip()]
            correct = str(q.get("correct_answer", "")).strip()
            if len(options) < 2 or correct not in options:
                raise AssessmentValidationError(
                    f"MCQ Question #{idx} must have valid options and matching correct_answer."
                )
            clean_questions.append(
                {
                    "type": "mcq",
                    "topic_title": topic_title,
                    "prompt": prompt,
                    "options": options,
                    "correct_answer": correct,
                    "explanation": explanation,
                }
            )
        elif q_type == "predict_output":
            snippet = str(q.get("code_snippet", "")).rstrip()
            expected = str(q.get("expected_output", "")).strip()
            if not snippet or expected == "":
                raise AssessmentValidationError(
                    f"Predict-output Question #{idx} needs code_snippet and expected_output."
                )
            clean_questions.append(
                {
                    "type": "predict_output",
                    "topic_title": topic_title,
                    "prompt": prompt,
                    "code_snippet": snippet,
                    "expected_output": expected,
                    "explanation": explanation,
                }
            )
        elif q_type in ("debug", "coding"):
            starter = str(q.get("starter_code", "")).rstrip()
            raw_tcs = q.get("test_cases") or []
            tcs: list[dict[str, Any]] = []
            for tc_idx, tc in enumerate(raw_tcs, start=1):
                if isinstance(tc, dict) and "expected_stdout" in tc:
                    tcs.append(
                        {
                            "name": str(tc.get("name") or f"Case {tc_idx}"),
                            "stdin": str(tc.get("stdin", "")),
                            "expected_stdout": str(tc.get("expected_stdout", "")).strip(),
                        }
                    )
            if not tcs:
                raise AssessmentValidationError(
                    f"{q_type.capitalize()} Question #{idx} must include at least one test_case."
                )
            clean_questions.append(
                {
                    "type": q_type,
                    "topic_title": topic_title,
                    "prompt": prompt,
                    "starter_code": starter or "# Write your Python code here\n",
                    "test_cases": tcs,
                    "explanation": explanation,
                }
            )
        else:
            raise AssessmentValidationError(f"Unsupported question type '{q_type}'.")

    title = str(payload.get("title", "")).strip() or f"Week {week_number} Python Assessment"
    return {"title": title, "questions": clean_questions}


def create_or_load_weekly_assessment(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    syllabus_id: int,
    week_number: int,
    topic_titles: list[str],
    api_key: str,
    model: str,
) -> dict[str, Any]:
    """Return an existing weekly assessment or generate and save a new one via Gemini."""
    existing = conn.execute(
        """
        SELECT * FROM assessments
        WHERE owner_id = ? AND syllabus_id = ? AND week_number = ?
        """,
        (owner_id, syllabus_id, week_number),
    ).fetchone()
    if existing is not None:
        return dict(existing)

    if not api_key:
        raise ValueError(
            "Missing Gemini API key. Add GEMINI_API_KEY in Settings or `.env`."
        )
    if not topic_titles:
        raise ValueError(f"No topics scheduled for Week {week_number}.")

    resources = gather_python_resources(" ".join(topic_titles))
    grounding_block = format_grounded_context(resources)
    prompt = (
        f"Week number: {week_number}\n"
        f"Topics to assess: {', '.join(topic_titles)}\n\n"
        f"{grounding_block}"
    )
    config = types.GenerateContentConfig(
        system_instruction=ASSESSMENT_GENERATOR_PROMPT,
        temperature=0.2,
        response_mime_type="application/json",
    )
    raw_text = _generate_with_fallback(
        api_key=api_key,
        model=model,
        contents=prompt,
        config=config,
    )
    validated = parse_and_validate_assessment_json(raw_text, week_number=week_number)

    return save_validated_assessment(
        conn,
        owner_id=owner_id,
        syllabus_id=syllabus_id,
        week_number=week_number,
        title=validated["title"],
        questions=validated["questions"],
    )


def save_validated_assessment(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    syllabus_id: int,
    week_number: int,
    title: str,
    questions: list[dict[str, Any]],
) -> dict[str, Any]:
    """Persist a validated weekly assessment inside an atomic transaction."""
    if not questions:
        raise AssessmentValidationError("Assessment must contain at least one question.")

    now_iso = utc_now_iso()
    with transaction(conn):
        conn.execute(
            """
            INSERT OR IGNORE INTO assessments (
                owner_id, syllabus_id, week_number, title,
                questions_json, status, created_at_utc
            ) VALUES (?, ?, ?, ?, ?, 'open', ?)
            """,
            (
                owner_id,
                syllabus_id,
                week_number,
                title,
                json.dumps(questions),
                now_iso,
            ),
        )
    row = conn.execute(
        """
        SELECT * FROM assessments
        WHERE owner_id = ? AND syllabus_id = ? AND week_number = ?
        """,
        (owner_id, syllabus_id, week_number),
    ).fetchone()
    return dict(row)


def submit_weekly_assessment(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    assessment_id: int,
    user_answers: list[str],
    iana_timezone: str,
    submitted_at_utc: datetime | None = None,
) -> dict[str, Any]:
    """Grade answers, persist results, apply one-time late penalty if past deadline."""
    row = conn.execute(
        "SELECT * FROM assessments WHERE id = ? AND owner_id = ?",
        (assessment_id, owner_id),
    ).fetchone()
    if row is None:
        raise ValueError(f"Assessment #{assessment_id} not found for this learner.")

    assessment = dict(row)
    questions: list[dict[str, Any]] = json.loads(assessment["questions_json"])
    if len(user_answers) != len(questions):
        raise ValueError("Answer count does not match assessment question count.")

    graded: list[dict[str, Any]] = []
    correct_count = 0
    weak_topics: list[str] = []

    for idx, (q, ans) in enumerate(zip(questions, user_answers, strict=True)):
        q_type = q["type"]
        user_val = str(ans or "")
        is_correct = False
        feedback = q.get("explanation", "")

        if q_type == "mcq":
            is_correct = user_val.strip().lower() == str(q["correct_answer"]).strip().lower()
            if not is_correct:
                feedback = f"Expected '{q['correct_answer']}'. {feedback}"
        elif q_type == "predict_output":
            is_correct = user_val.strip() == str(q["expected_output"]).strip()
            if not is_correct:
                feedback = f"Expected output `{q['expected_output']}`. {feedback}"
        elif q_type in ("debug", "coding"):
            suite = evaluate_test_cases(
                user_val,
                public_tests=q.get("test_cases", []),
                hidden_tests=[],
            )
            is_correct = suite.all_passed
            if not is_correct:
                failed = [r for r in suite.public_results if not r.passed]
                detail = (
                    f"Expected `{failed[0].expected}`, got `{failed[0].actual}`."
                    if failed
                    else "Code tests failed."
                )
                feedback = f"{detail} {feedback}".strip()

        if is_correct:
            correct_count += 1
        elif q.get("topic_title") and q["topic_title"] not in weak_topics:
            weak_topics.append(str(q["topic_title"]))

        graded.append(
            {
                "question_index": idx,
                "topic_title": str(q.get("topic_title", "")),
                "user_answer": user_val,
                "is_correct": is_correct,
                "feedback_text": feedback,
            }
        )

    score_percent = round((correct_count / len(questions)) * 100.0, 1)
    submit_dt = (submitted_at_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    submit_iso = submit_dt.isoformat()

    with transaction(conn):
        conn.execute(
            "DELETE FROM answers WHERE assessment_id = ? AND owner_id = ?",
            (assessment_id, owner_id),
        )
        for item in graded:
            conn.execute(
                """
                INSERT INTO answers (
                    assessment_id, owner_id, question_index,
                    topic_title, user_answer, is_correct, feedback_text
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    assessment_id,
                    owner_id,
                    item["question_index"],
                    item["topic_title"],
                    item["user_answer"],
                    int(item["is_correct"]),
                    item["feedback_text"],
                ),
            )
        conn.execute(
            """
            UPDATE assessments
            SET status = 'submitted',
                score_percent = ?,
                submitted_at_utc = ?
            WHERE id = ? AND owner_id = ?
            """,
            (score_percent, submit_iso, assessment_id, owner_id),
        )

    deadline_dt = get_week_deadline_utc(
        conn,
        owner_id=owner_id,
        syllabus_id=int(assessment["syllabus_id"]),
        week_number=int(assessment["week_number"]),
        iana_timezone=iana_timezone,
    )
    is_late = deadline_dt is not None and submit_dt > deadline_dt
    late_credit_event = None
    if is_late:
        late_credit_event = deduct_for_late_assessment(
            conn,
            learner_id=owner_id,
            syllabus_id=int(assessment["syllabus_id"]),
            assessment_id=assessment_id,
            week_number=int(assessment["week_number"]),
        )

    return {
        "assessment_id": assessment_id,
        "score_percent": score_percent,
        "correct_count": correct_count,
        "total_questions": len(questions),
        "graded_answers": graded,
        "weak_topics": weak_topics,
        "is_late": is_late,
        "late_credit_event": late_credit_event,
    }


def get_assessment_results(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    assessment_id: int,
) -> dict[str, Any] | None:
    """Fetch a saved assessment and its graded answers for one owner."""
    row = conn.execute(
        "SELECT * FROM assessments WHERE id = ? AND owner_id = ?",
        (assessment_id, owner_id),
    ).fetchone()
    if row is None:
        return None
    answers = conn.execute(
        """
        SELECT * FROM answers
        WHERE assessment_id = ? AND owner_id = ?
        ORDER BY question_index ASC
        """,
        (assessment_id, owner_id),
    ).fetchall()
    result = dict(row)
    result["questions"] = json.loads(result["questions_json"])
    result["answers"] = [dict(a) for a in answers]
    return result


def build_revision_suggestions(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    syllabus_id: int,
    weak_topics: list[str],
) -> list[dict[str, Any]]:
    """Map weak assessment topics to concrete optional revision task proposals."""
    if not weak_topics:
        return []

    topics = conn.execute(
        "SELECT id, title FROM topics WHERE syllabus_id = ? AND owner_id = ?",
        (syllabus_id, owner_id),
    ).fetchall()
    by_lower = {str(t["title"]).strip().lower(): dict(t) for t in topics}
    fallback_topic = dict(topics[0]) if topics else None

    suggestions: list[dict[str, Any]] = []
    for weak_title in weak_topics:
        matched = by_lower.get(weak_title.strip().lower())
        if matched is None:
            for key_lower, t_dict in by_lower.items():
                if weak_title.lower() in key_lower or key_lower in weak_title.lower():
                    matched = t_dict
                    break
        target = matched or fallback_topic
        if target is None:
            continue
        suggestions.append(
            {
                "topic_id": int(target["id"]),
                "topic_title": str(target["title"]),
                "title": f"Revision practice: {weak_title}",
            }
        )
    return suggestions


def approve_revision_tasks(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    syllabus_id: int,
    approved_items: list[dict[str, Any]],
    due_date: date,
    iana_timezone: str,
    study_hour: int = 19,
) -> list[int]:
    """Insert learner-approved revision tasks into tasks table inside a transaction."""
    if not approved_items:
        return []

    due_utc = local_date_to_utc_iso(due_date, iana_timezone, local_hour=study_hour)
    now_iso = utc_now_iso()
    created_ids: list[int] = []
    with transaction(conn):
        for item in approved_items:
            topic_id = int(item["topic_id"])
            title = str(item["title"]).strip()
            if not title:
                continue
            cur = conn.execute(
                """
                INSERT INTO tasks (
                    owner_id, syllabus_id, topic_id, title,
                    due_at_utc, status, source, created_at_utc
                ) VALUES (?, ?, ?, ?, ?, 'pending', 'revision', ?)
                """,
                (owner_id, syllabus_id, topic_id, title, due_utc, now_iso),
            )
            created_ids.append(int(cur.lastrowid))
    return created_ids
