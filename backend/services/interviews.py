"""Phase 5B: Interactive Python Interview Trainer asking strictly one question at a time."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from google.genai import types

from backend.models.connection import transaction
from backend.models.queries import utc_now_iso
from backend.configuration.grounding import format_grounded_context, gather_python_resources
from backend.services.mentor import _generate_with_fallback
from backend.services.syllabus import SyllabusValidationError, extract_json_object

INTERVIEW_TRACKS: dict[str, str] = {
    "core_python": "Core Python (data model, decorators, iterators, memory, idioms)",
    "dsa": "Data Structures & Algorithms in Python (complexity, collections, recursion)",
    "debugging": "Debugging & Edge Cases (tracebacks, mutable defaults, concurrency pitfalls)",
    "system_thinking": "Python System & API Design (modularity, I/O, testing, performance)",
}

QUESTION_GEN_PROMPT = """You are conducting a technical Python mock interview.
Ask STRICTLY ONE focused question at a time tailored to the track and difficulty.
Return ONLY valid JSON:
{
  "question": "Single clear interview question (one question only, not a multi-part list)",
  "rubric": "2-3 concise points the candidate should cover"
}
"""

EVAL_ANSWER_PROMPT = """You are a supportive senior Python interviewer evaluating ONE interview response.
Return ONLY valid JSON:
{
  "score": 8,
  "evaluation": "Concise factual critique of the candidate's answer.",
  "strengths": ["Strength 1"],
  "gaps": ["Gap or follow-up point 1"],
  "next_question": "Optional single next question if not final turn, otherwise empty string",
  "next_rubric": "Rubric for next_question"
}
Keep score an integer from 0 to 10.
"""


def _parse_json_dict(raw_text: str, error_msg: str) -> dict[str, Any]:
    try:
        json_str = extract_json_object(raw_text)
    except SyllabusValidationError as exc:
        raise ValueError(error_msg) from exc
    try:
        payload = json.loads(json_str)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{error_msg}: {exc.msg}") from exc
    if not isinstance(payload, dict):
        raise ValueError(error_msg)
    return payload


def _hydrate_session(row: dict[str, Any]) -> dict[str, Any]:
    row["questions"] = json.loads(row.get("questions_json") or "[]")
    row["turns"] = json.loads(row.get("turns_json") or "[]")
    return row


def start_interview_session(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    track: str,
    difficulty: str,
    max_questions: int = 4,
    api_key: str,
    model: str,
) -> dict[str, Any]:
    """Start an interview session and generate ONLY Question #1."""
    if track not in INTERVIEW_TRACKS:
        raise ValueError(f"Unsupported interview track '{track}'.")
    if max_questions < 1 or max_questions > 10:
        raise ValueError("Question count must be between 1 and 10.")
    if not api_key:
        raise ValueError("Missing Gemini API key. Add GEMINI_API_KEY in Settings or `.env`.")

    track_desc = INTERVIEW_TRACKS[track]
    resources = gather_python_resources(track_desc)
    grounding_block = format_grounded_context(resources)

    prompt = (
        f"Track: {track_desc}\n"
        f"Difficulty: {difficulty}\n"
        f"Ask Question 1 of {max_questions}.\n\n"
        f"{grounding_block}"
    )
    config = types.GenerateContentConfig(
        system_instruction=QUESTION_GEN_PROMPT,
        temperature=0.3,
        response_mime_type="application/json",
    )
    raw = _generate_with_fallback(
        api_key=api_key,
        model=model,
        contents=prompt,
        config=config,
    )
    parsed = _parse_json_dict(raw, "Could not parse interview question from Gemini response.")
    q_text = str(parsed.get("question", "")).strip()
    if not q_text:
        raise ValueError("Interview generator returned an empty question.")

    questions = [{"question": q_text, "rubric": str(parsed.get("rubric", "")).strip()}]
    now_iso = utc_now_iso()

    with transaction(conn):
        cur = conn.execute(
            """
            INSERT INTO interview_sessions (
                owner_id, track, difficulty, max_questions, current_index,
                questions_json, turns_json, status, summary_markdown, created_at_utc
            ) VALUES (?, ?, ?, ?, 0, ?, '[]', 'active', '', ?)
            """,
            (owner_id, track, difficulty, int(max_questions), json.dumps(questions), now_iso),
        )
        session_id = int(cur.lastrowid)

    return get_interview_session(conn, owner_id=owner_id, session_id=session_id)


def request_interview_hint(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    session_id: int,
    current_draft: str = "",
    api_key: str,
    model: str,
) -> str:
    """Provide a progressive hint for the current question without revealing the full answer."""
    session = get_interview_session(conn, owner_id=owner_id, session_id=session_id)
    if session is None:
        raise ValueError(f"Interview session #{session_id} not found.")
    if session["status"] != "active":
        raise ValueError("This interview session is already completed.")
    if not api_key:
        raise ValueError("Missing Gemini API key.")

    idx = int(session["current_index"])
    current_q = session["questions"][idx]
    prompt = (
        f"Interview Question: {current_q['question']}\n"
        f"Candidate draft so far: {current_draft or '(none yet)'}\n\n"
        "Give a brief, encouraging 1-2 sentence hint nudging the candidate in the right direction "
        "without giving away the full model answer."
    )
    return _generate_with_fallback(
        api_key=api_key,
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(temperature=0.3),
    )


def submit_interview_answer(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    session_id: int,
    user_answer: str,
    api_key: str,
    model: str,
) -> dict[str, Any]:
    """Evaluate the candidate's answer, record the turn, and advance one step."""
    session = get_interview_session(conn, owner_id=owner_id, session_id=session_id)
    if session is None:
        raise ValueError(f"Interview session #{session_id} not found for this learner.")
    if session["status"] != "active":
        raise ValueError("This interview session is already completed.")

    clean_ans = str(user_answer or "").strip()
    if not clean_ans:
        raise ValueError("Please type your answer before submitting.")
    if not api_key:
        raise ValueError("Missing Gemini API key. Add GEMINI_API_KEY in Settings or `.env`.")

    questions: list[dict[str, Any]] = list(session["questions"])
    turns: list[dict[str, Any]] = list(session["turns"])
    idx = int(session["current_index"])
    current_q = questions[idx]
    max_q = int(session["max_questions"])
    is_final = (idx + 1) >= max_q

    prior_topics = ", ".join(q["question"][:60] for q in questions)
    prompt = (
        f"Track: {INTERVIEW_TRACKS.get(session['track'], session['track'])}\n"
        f"Difficulty: {session['difficulty']}\n"
        f"Question #{idx + 1} of {max_q}: {current_q['question']}\n"
        f"Expected Rubric: {current_q.get('rubric', '')}\n"
        f"Candidate Answer: {clean_ans}\n"
        f"Already asked topics: {prior_topics}\n"
        + (
            "This is the final question; leave `next_question` empty."
            if is_final
            else f"Generate `next_question` for Question #{idx + 2} adapting to the candidate's answer."
        )
    )
    config = types.GenerateContentConfig(
        system_instruction=EVAL_ANSWER_PROMPT,
        temperature=0.25,
        response_mime_type="application/json",
    )
    raw = _generate_with_fallback(
        api_key=api_key,
        model=model,
        contents=prompt,
        config=config,
    )
    parsed = _parse_json_dict(raw, "Could not parse interview evaluation.")

    score = max(0, min(10, int(parsed.get("score", 0))))
    strengths = [str(s).strip() for s in (parsed.get("strengths") or []) if str(s).strip()]
    gaps = [str(g).strip() for g in (parsed.get("gaps") or []) if str(g).strip()]
    evaluation = str(parsed.get("evaluation", "")).strip() or "Response recorded."

    turns.append(
        {
            "question_index": idx,
            "question": current_q["question"],
            "user_answer": clean_ans,
            "score": score,
            "evaluation": evaluation,
            "strengths": strengths,
            "gaps": gaps,
        }
    )

    new_status = "completed" if is_final else "active"
    next_index = idx if is_final else idx + 1
    summary_md = ""
    completed_at = None

    if not is_final:
        next_q_text = str(parsed.get("next_question", "")).strip()
        if not next_q_text:
            next_q_text = "Explain how you would write unit tests for edge cases in Python."
        questions.append(
            {
                "question": next_q_text,
                "rubric": str(parsed.get("next_rubric", "")).strip(),
            }
        )
    else:
        avg_score = round(sum(int(t["score"]) for t in turns) / len(turns), 1)
        all_strengths = [s for t in turns for s in t["strengths"]]
        all_gaps = [g for t in turns for g in t["gaps"]]
        summary_lines = [
            f"### Interview Complete — Average Score: {avg_score}/10",
            "",
            "**Strengths:**",
            *(f"- {s}" for s in (all_strengths[:6] or ["Clear communication on core concepts."])),
            "",
            "**Focus Areas / Gaps:**",
            *(f"- {g}" for g in (all_gaps[:6] or ["Keep practicing edge-case explanations."])),
        ]
        summary_md = "\n".join(summary_lines)
        completed_at = utc_now_iso()

    with transaction(conn):
        conn.execute(
            """
            UPDATE interview_sessions
            SET current_index = ?,
                questions_json = ?,
                turns_json = ?,
                status = ?,
                summary_markdown = ?,
                completed_at_utc = ?
            WHERE id = ? AND owner_id = ?
            """,
            (
                next_index,
                json.dumps(questions),
                json.dumps(turns),
                new_status,
                summary_md,
                completed_at,
                session_id,
                owner_id,
            ),
        )

    return get_interview_session(conn, owner_id=owner_id, session_id=session_id)


def get_interview_session(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    session_id: int,
) -> dict[str, Any] | None:
    """Fetch a single owner-scoped interview session."""
    row = conn.execute(
        "SELECT * FROM interview_sessions WHERE id = ? AND owner_id = ?",
        (session_id, owner_id),
    ).fetchone()
    return _hydrate_session(dict(row)) if row else None


def list_interview_sessions(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
) -> list[dict[str, Any]]:
    """List interview sessions owned by one learner, newest first."""
    rows = conn.execute(
        "SELECT * FROM interview_sessions WHERE owner_id = ? ORDER BY id DESC",
        (owner_id,),
    ).fetchall()
    return [_hydrate_session(dict(r)) for r in rows]
