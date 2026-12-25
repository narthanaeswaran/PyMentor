"""Phase 5A: Curated Python resource lookup, citation verification, and exam prep notes."""

from __future__ import annotations

import json
import sqlite3
from typing import Any
from urllib.parse import urlparse

from google.genai import types

from backend.models.connection import transaction
from backend.models.queries import utc_now_iso
from backend.configuration.grounding import GroundedResource, format_grounded_context, gather_python_resources
from backend.services.mentor import _generate_with_fallback
from backend.services.syllabus import SyllabusValidationError, extract_json_object

CURATED_TOPIC_DOCS: dict[str, list[GroundedResource]] = {
    "decorator": [
        GroundedResource(
            title="Python Glossary — Decorator",
            url="https://docs.python.org/3/glossary.html#term-decorator",
            summary="Official definition of Python function and class decorators and wrapper syntax.",
            source_type="stdlib",
        ),
        GroundedResource(
            title="functools — Higher-order functions and wraps",
            url="https://docs.python.org/3/library/functools.html",
            summary="Standard library tools including @functools.wraps and @functools.lru_cache.",
            source_type="stdlib",
        ),
    ],
    "generator": [
        GroundedResource(
            title="Python Tutorial — Generators",
            url="https://docs.python.org/3/tutorial/classes.html#generators",
            summary="Lazy iteration in Python using yield functions and generator expressions.",
            source_type="stdlib",
        ),
        GroundedResource(
            title="PEP 255 — Simple Generators",
            url="https://peps.python.org/pep-0255/",
            summary="Original specification introducing yield statements and generator iterators.",
            source_type="pep",
        ),
    ],
    "async": [
        GroundedResource(
            title="asyncio — Asynchronous I/O",
            url="https://docs.python.org/3/library/asyncio.html",
            summary="Coroutines, tasks, and event loops in the Python standard library.",
            source_type="stdlib",
        ),
    ],
    "oop": [
        GroundedResource(
            title="Python Tutorial — Classes",
            url="https://docs.python.org/3/tutorial/classes.html",
            summary="Classes, instances, inheritance, and method binding in Python.",
            source_type="stdlib",
        ),
    ],
    "typing": [
        GroundedResource(
            title="typing — Support for type hints",
            url="https://docs.python.org/3/library/typing.html",
            summary="Type annotations, generics, protocols, and static checking support.",
            source_type="stdlib",
        ),
        GroundedResource(
            title="PEP 484 — Type Hints",
            url="https://peps.python.org/pep-0484/",
            summary="Standard syntax and semantics for Python type annotations.",
            source_type="pep",
        ),
    ],
    "pep 8": [
        GroundedResource(
            title="PEP 8 — Style Guide for Python Code",
            url="https://peps.python.org/pep-0008/",
            summary="Official coding conventions for formatting, naming, and imports.",
            source_type="pep",
        ),
    ],
    "test": [
        GroundedResource(
            title="unittest — Unit testing framework",
            url="https://docs.python.org/3/library/unittest.html",
            summary="Standard library test discovery, assertions, and fixtures.",
            source_type="stdlib",
        ),
    ],
    "exception": [
        GroundedResource(
            title="Built-in Exceptions",
            url="https://docs.python.org/3/library/exceptions.html",
            summary="Hierarchy and semantics of standard Python exception classes.",
            source_type="stdlib",
        ),
    ],
    "file": [
        GroundedResource(
            title="Reading and Writing Files",
            url="https://docs.python.org/3/tutorial/inputoutput.html#reading-and-writing-files",
            summary="Safe file handling using context managers (with open(...)).",
            source_type="stdlib",
        ),
    ],
}

EXAM_PREP_PROMPT = """You are generating source-linked Python study notes and exam prep questions.
Return ONLY valid JSON (no markdown outside JSON) matching this schema:
{
  "title": "Concise study note title",
  "notes_markdown": "Structured study notes with examples grounded ONLY in the retrieved sources.",
  "cited_urls": ["https://docs.python.org/..."],
  "exam_questions": [
    {
      "question": "Clear Python exam/concept question",
      "key_points": ["Key idea 1", "Key idea 2"],
      "sample_answer": "Concise accurate Python answer",
      "source_url": "Exact URL from Retrieved Sources or empty string if conceptual"
    }
  ]
}
Strict rules:
- ONLY put URLs in `cited_urls` and `source_url` that appear verbatim in the Retrieved Sources section.
- Never invent URLs, PEP numbers, or unsupported version claims.
- Keep notes accurate for Python 3.12+.
"""


class StudyNoteValidationError(ValueError):
    """Raised when generated study notes or citations fail validation."""


def retrieve_curated_resources(topic_query: str) -> list[GroundedResource]:
    """Combine curated official Python docs/PEPs with live stdlib/PyPI/PEP grounding."""
    lowered = topic_query.lower()
    curated: list[GroundedResource] = []
    seen_urls: set[str] = set()

    for keyword, items in CURATED_TOPIC_DOCS.items():
        if keyword in lowered:
            for item in items:
                if item.url not in seen_urls:
                    seen_urls.add(item.url)
                    curated.append(item)

    for res in gather_python_resources(topic_query):
        if res.url not in seen_urls:
            seen_urls.add(res.url)
            curated.append(res)

    return curated[:5]


def _normalize_url(url: str) -> str:
    parsed = urlparse(url.strip())
    if not parsed.scheme or not parsed.netloc:
        return ""
    path = parsed.path.rstrip("/")
    base = f"{parsed.scheme.lower()}://{parsed.netloc.lower()}{path}"
    return f"{base}#{parsed.fragment}" if parsed.fragment else base


def verify_citations(
    claimed_urls: list[str],
    retrieved_resources: list[GroundedResource],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Verify claimed citation URLs strictly against retrieved resources.

    Returns `(verified_citations, flagged_unverified_claims)`.
    """
    by_norm: dict[str, GroundedResource] = {}
    for res in retrieved_resources:
        norm = _normalize_url(res.url)
        if norm:
            by_norm[norm] = res
            by_norm[norm.split("#", 1)[0]] = res

    verified: list[dict[str, Any]] = []
    verified_seen: set[str] = set()
    flagged: list[str] = []

    for raw_url in claimed_urls:
        clean = str(raw_url or "").strip()
        if not clean:
            continue
        norm = _normalize_url(clean)
        matched = by_norm.get(norm) or by_norm.get(norm.split("#", 1)[0])
        if matched is None:
            flagged.append(
                f"Unverified citation flagged and removed: '{clean}' was not among retrieved official sources."
            )
            continue
        if matched.url not in verified_seen:
            verified_seen.add(matched.url)
            verified.append(
                {
                    "title": matched.title,
                    "url": matched.url,
                    "source_type": matched.source_type,
                    "summary": matched.summary,
                    "verified": True,
                }
            )

    return verified, flagged


def parse_and_verify_study_note(
    raw_text: str,
    *,
    topic_query: str,
    retrieved_resources: list[GroundedResource],
) -> dict[str, Any]:
    """Parse AI study-note JSON and audit every cited URL against retrieved resources."""
    try:
        json_str = extract_json_object(raw_text)
    except SyllabusValidationError as exc:
        raise StudyNoteValidationError(str(exc)) from exc

    try:
        payload = json.loads(json_str)
    except json.JSONDecodeError as exc:
        raise StudyNoteValidationError(f"Invalid study note JSON: {exc.msg}") from exc

    if not isinstance(payload, dict):
        raise StudyNoteValidationError("Study note payload must be a JSON object.")

    title = str(payload.get("title", "")).strip() or f"Python Exam Notes: {topic_query.strip()}"
    notes_md = str(payload.get("notes_markdown", "")).strip()
    if not notes_md:
        raise StudyNoteValidationError("Study note content cannot be empty.")

    raw_cited = [str(u) for u in (payload.get("cited_urls") or []) if str(u).strip()]
    raw_questions = payload.get("exam_questions") or []
    if not isinstance(raw_questions, list):
        raise StudyNoteValidationError("exam_questions must be a list.")

    question_urls = [
        str(q.get("source_url", "")).strip()
        for q in raw_questions
        if isinstance(q, dict) and str(q.get("source_url", "")).strip()
    ]

    verified_citations, flagged_claims = verify_citations(
        [*raw_cited, *question_urls],
        retrieved_resources,
    )

    if not verified_citations and retrieved_resources:
        # Attach retrieved official references cleanly if model omitted URLs, while preserving flags
        for res in retrieved_resources:
            verified_citations.append(
                {
                    "title": res.title,
                    "url": res.url,
                    "source_type": res.source_type,
                    "summary": res.summary,
                    "verified": True,
                }
            )

    verified_url_set = {_normalize_url(c["url"]) for c in verified_citations}
    verified_url_bases = {u.split("#", 1)[0] for u in verified_url_set}

    clean_questions: list[dict[str, Any]] = []
    for q in raw_questions:
        if not isinstance(q, dict):
            continue
        q_text = str(q.get("question", "")).strip()
        answer_text = str(q.get("sample_answer", "")).strip()
        if not q_text or not answer_text:
            continue
        key_pts = [str(p).strip() for p in (q.get("key_points") or []) if str(p).strip()]
        raw_src = str(q.get("source_url", "")).strip()
        norm_src = _normalize_url(raw_src)
        src_verified = bool(
            norm_src and (norm_src in verified_url_set or norm_src.split("#", 1)[0] in verified_url_bases)
        )
        clean_questions.append(
            {
                "question": q_text,
                "key_points": key_pts,
                "sample_answer": answer_text,
                "source_url": raw_src if src_verified else "",
                "citation_verified": src_verified,
            }
        )

    return {
        "title": title,
        "notes_markdown": notes_md,
        "exam_questions": clean_questions,
        "citations": verified_citations,
        "unverified_claims": flagged_claims,
    }


def generate_source_linked_note(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    topic_query: str,
    skill_level: str,
    api_key: str,
    model: str,
    syllabus_id: int | None = None,
    retrieved_override: list[GroundedResource] | None = None,
) -> dict[str, Any]:
    """Retrieve official Python docs, generate exam prep notes, verify citations, and save."""
    clean_query = topic_query.strip()
    if not clean_query:
        raise ValueError("Please enter a Python topic for exam prep notes.")
    if not api_key:
        raise ValueError("Missing Gemini API key. Add GEMINI_API_KEY in Settings or `.env`.")

    retrieved = (
        retrieved_override
        if retrieved_override is not None
        else retrieve_curated_resources(clean_query)
    )
    grounding_block = format_grounded_context(retrieved)
    prompt = (
        f"Learner level: {skill_level}\n"
        f"Topic: {clean_query}\n\n"
        f"{grounding_block}"
    )
    config = types.GenerateContentConfig(
        system_instruction=EXAM_PREP_PROMPT,
        temperature=0.25,
        response_mime_type="application/json",
    )
    raw_text = _generate_with_fallback(
        api_key=api_key,
        model=model,
        contents=prompt,
        config=config,
    )
    parsed = parse_and_verify_study_note(
        raw_text,
        topic_query=clean_query,
        retrieved_resources=retrieved,
    )

    return save_study_note(
        conn,
        owner_id=owner_id,
        syllabus_id=syllabus_id,
        topic_query=clean_query,
        title=parsed["title"],
        notes_markdown=parsed["notes_markdown"],
        exam_questions=parsed["exam_questions"],
        citations=parsed["citations"],
        unverified_claims=parsed["unverified_claims"],
    )


def save_study_note(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    topic_query: str,
    title: str,
    notes_markdown: str,
    exam_questions: list[dict[str, Any]],
    citations: list[dict[str, Any]],
    unverified_claims: list[str],
    syllabus_id: int | None = None,
) -> dict[str, Any]:
    """Save a private (is_shared=0) source-linked study note inside a transaction."""
    now_iso = utc_now_iso()
    with transaction(conn):
        cur = conn.execute(
            """
            INSERT INTO study_notes (
                owner_id, syllabus_id, topic_query, title, notes_markdown,
                exam_questions_json, citations_json, unverified_claims_json,
                is_shared, created_at_utc
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (
                owner_id,
                syllabus_id,
                topic_query,
                title,
                notes_markdown,
                json.dumps(exam_questions),
                json.dumps(citations),
                json.dumps(unverified_claims),
                now_iso,
            ),
        )
        note_id = int(cur.lastrowid)

    row = conn.execute(
        "SELECT * FROM study_notes WHERE id = ? AND owner_id = ?",
        (note_id, owner_id),
    ).fetchone()
    return _hydrate_note(dict(row))


def _hydrate_note(row: dict[str, Any]) -> dict[str, Any]:
    row["exam_questions"] = json.loads(row.get("exam_questions_json") or "[]")
    row["citations"] = json.loads(row.get("citations_json") or "[]")
    row["unverified_claims"] = json.loads(row.get("unverified_claims_json") or "[]")
    return row


def list_user_study_notes(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
) -> list[dict[str, Any]]:
    """Return owner-scoped study notes newest first."""
    rows = conn.execute(
        """
        SELECT * FROM study_notes
        WHERE owner_id = ?
        ORDER BY id DESC
        """,
        (owner_id,),
    ).fetchall()
    return [_hydrate_note(dict(r)) for r in rows]


def delete_study_note(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    note_id: int,
) -> bool:
    """Delete a study note owned by owner_id."""
    with transaction(conn):
        cur = conn.execute(
            "DELETE FROM study_notes WHERE id = ? AND owner_id = ?",
            (note_id, owner_id),
        )
        return cur.rowcount > 0
