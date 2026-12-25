"""Gemini mentor service for goal discussion and structured syllabus drafting."""

from __future__ import annotations

from collections.abc import Sequence
import time

from google.genai import errors as genai_errors
from google.genai import types

from backend.configuration.chatbot import (
    FALLBACK_MODELS,
    ChatMessage,
    _create_client,
    _is_retryable_transport_error,
    _to_genai_history,
)
from backend.configuration.grounding import format_grounded_context, gather_python_resources
from backend.services.syllabus import SyllabusDraft, parse_and_validate_syllabus_json

GOAL_MENTOR_SYSTEM_PROMPT = """You are PyMentor, a friendly Python learning coach.
Help the learner clarify their Python level, concrete learning goal, and realistic weekly study hours.
Rules:
1. Keep all advice strictly focused on Python programming and learning plans.
2. Ask concise, encouraging follow-up questions if their goal or weekly time is unclear.
3. Recommend practical, free Python topics and exercises without inventing nonexistent tools.
4. Once you understand their level, goal, and hours/week, summarize the proposed focus areas and invite them to click "Generate AI Syllabus Draft".
"""

SYLLABUS_GENERATOR_PROMPT = """You are designing a personalized Python study syllabus.
Return ONLY valid JSON (no prose outside JSON) matching this exact schema:
{
  "title": "Short motivating Python syllabus title",
  "goal_summary": "1-2 sentence summary of the learner's Python goal",
  "topics": [
    {
      "title": "Topic title",
      "lesson_markdown": "Clear 3-5 sentence explanation of core Python concepts for this topic.",
      "exercise_prompt": "One concrete hands-on Python coding exercise reading from input() and printing the answer.",
      "starter_code": "Minimal starter Python snippet for the exercise.",
      "estimated_minutes": 45,
      "tasks": [
        "Actionable study task 1",
        "Actionable coding practice task 2"
      ],
      "public_tests": [
        {"name": "Sample case", "stdin": "example input\n", "expected_stdout": "expected output"}
      ],
      "hidden_tests": [
        {"name": "Edge case", "stdin": "edge input\n", "expected_stdout": "expected edge output"}
      ]
    }
  ]
}
Requirements:
- Include 4 to 7 progressive Python topics matched to the learner's skill level and goal.
- Keep estimated_minutes as an integer between 20 and 120.
- Each topic must have 1 to 3 concrete tasks.
- Include at least 1 public_tests item and 1 hidden_tests item per topic using deterministic stdin and exact expected_stdout matching the exercise_prompt.
- Use modern Python 3.12+ idioms and standard library/real PyPI packages only.
"""


def _generate_with_fallback(
    *,
    api_key: str,
    model: str,
    contents: object,
    config: types.GenerateContentConfig,
) -> str:
    """Call Gemini generate_content with model fallback on 404/429/503/504/network drops."""
    client = _create_client(api_key)
    candidates = [model, *(m for m in FALLBACK_MODELS if m != model)]
    last_exc: Exception | None = None

    for candidate_model in candidates:
        try:
            response = client.models.generate_content(
                model=candidate_model,
                contents=contents,  # type: ignore[arg-type]
                config=config,
            )
            text = getattr(response, "text", None) or ""
            if text.strip():
                return text
        except genai_errors.APIError as exc:
            last_exc = exc
            status = getattr(exc, "code", None)
            if status not in (404, 429, 503, 504):
                raise
            time.sleep(0.4)
        except Exception as exc:
            last_exc = exc
            if not _is_retryable_transport_error(exc):
                raise
            time.sleep(0.4)

    if last_exc is not None:
        raise last_exc
    raise RuntimeError("Gemini returned an empty response across all candidate models.")


def discuss_learning_goal(
    *,
    api_key: str,
    model: str,
    user_message: str,
    history: Sequence[ChatMessage],
    skill_level: str,
    goal_hint: str,
    hours_per_week: float,
) -> str:
    """Have a goal-planning conversation turn with PyMentor."""
    if not api_key:
        raise ValueError(
            "Missing Gemini API key. Add GEMINI_API_KEY to `.env` or enter it in the sidebar."
        )

    context = (
        f"Learner profile: level={skill_level}, goal_hint={goal_hint or 'not set'}, "
        f"weekly_hours={hours_per_week}.\n"
        f"Learner message: {user_message}"
    )
    contents = [*_to_genai_history(history), types.Content(role="user", parts=[types.Part.from_text(text=context)])]
    config = types.GenerateContentConfig(
        system_instruction=GOAL_MENTOR_SYSTEM_PROMPT,
        temperature=0.3,
    )
    return _generate_with_fallback(
        api_key=api_key,
        model=model,
        contents=contents,
        config=config,
    )


def generate_syllabus_draft(
    *,
    api_key: str,
    model: str,
    skill_level: str,
    goal: str,
    hours_per_week: float,
    discussion_notes: str = "",
) -> SyllabusDraft:
    """Generate and strictly validate a structured Python syllabus draft from Gemini."""
    if not api_key:
        raise ValueError(
            "Missing Gemini API key. Add GEMINI_API_KEY to `.env` or enter it in the sidebar."
        )
    if not goal.strip():
        raise ValueError("Please describe your Python learning goal first.")

    resources = gather_python_resources(f"{goal} {discussion_notes}")
    grounding_block = format_grounded_context(resources)

    prompt = (
        f"Learner skill level: {skill_level}\n"
        f"Learning goal: {goal.strip()}\n"
        f"Available study time: {hours_per_week} hours/week\n"
        f"Extra discussion notes: {discussion_notes.strip() or 'None'}\n\n"
        f"{grounding_block}"
    )
    config = types.GenerateContentConfig(
        system_instruction=SYLLABUS_GENERATOR_PROMPT,
        temperature=0.2,
        response_mime_type="application/json",
    )
    raw_text = _generate_with_fallback(
        api_key=api_key,
        model=model,
        contents=prompt,
        config=config,
    )
    return parse_and_validate_syllabus_json(raw_text, hours_per_week=hours_per_week)
