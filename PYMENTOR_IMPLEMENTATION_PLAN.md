# PyMentor — Revised Phased Implementation Plan

**Status:** **Phases 1–5 Complete & Verified** (`71+` unit/integration/`AppTest` UI tests passing)  
**Source of Truth:** [PYMENTOR_FOUNDATION.md](./PYMENTOR_FOUNDATION.md)  
**Workspace Root:** `c:\Users\ELCOT\Documents\AI chatbot`  
**Constraint Check:** Free Python 3.12 + Streamlit + SQLite + Gemini stack preserved; local-only runner enforced; Phase 5 study groups local-profile scoped until public auth/Postgres is requested.

---

## 1. Phase 0 — Actual Repository Inventory & Gap Analysis

### 1.1 Verified Existing Files & Current Stack
| Path | Current Role | Verified Status |
| :--- | :--- | :--- |
| `app.py` (291 lines) | Streamlit UI entry point (`main()`, `render_sidebar()`, `render_starter_cards()`, `render_sources()`, `handle_user_prompt()`, `export_markdown()`). Auto-starts Streamlit on `localhost:8501` if run via `python app.py`. | Working (`AppTest` startup OK: `🐍 PyMentor — Python AI Chatbot`). |
| `chatbot.py` (359 lines) | Gemini backend using `google-genai` (`_create_client()` pinned to `v1beta` with `15s` timeout), `stream_python_answer()` with non-streaming `send_message()` fallback and multi-model failover (`FALLBACK_MODELS`), `list_available_models()`, `prepare_grounded_prompt()`, `format_api_error()`, and `BASE_SYSTEM_PROMPT` (strict Python-only Q&A + anti-hallucination). | Working (8 unit tests pass). |
| `grounding.py` (287 lines) | Live global Python lookup: Python 3.12 stdlib (`docs.python.org` + `inspect`), PyPI JSON API (`pypi.org/pypi/<pkg>/json`), and PEP index (`peps.python.org/api/peps.json`). | Working (4 unit tests pass). |
| `tests/test_chatbot.py` | Unit tests for system instruction, key loading, file attachment truncation, model defaults, missing key error, streaming history, `503` fallback, and disconnect POST fallback. | 8/8 passing. |
| `tests/test_grounding.py` | Unit tests for stdlib/PyPI/PEP target extraction, stdlib docs lookup, mocked PyPI lookup, and Python 3 docs fallback anchor. | 4/4 passing. |
| `requirements.txt` | `streamlit>=1.41.0`, `google-genai>=1.0.0`, `python-dotenv>=1.0.0`, `pytest>=8.0.0`. *(Runtime uses `requests` & `httpx2` transitively; `requests` should be listed explicitly in a future cleanup.)* | Installed in `.venv` (Python 3.12.10). |
| `.env` / `.env.example` | Environment config for `GEMINI_API_KEY` and `GEMINI_MODEL`. | `.env` gitignored; **security note**: `.env.example` currently contains a real-looking key string on line 2 instead of a placeholder and should be reset to a placeholder before any Git commit. |
| `run.bat`, `.vscode/settings.json`, `README.md`, `.gitignore` | Local Windows launcher, VS Code `.venv`/`.env` injection config, docs, and ignore rules. | Present and working. |

### 1.2 Baseline Verification Results (Observed Before Planning)
- `.\.venv\Scripts\python.exe -m pytest -v`: **12 passed in 2.20s** (0 failures).
- `AppTest.from_file('app.py')` with `list_available_models` mocked: **started with 0 exceptions**, rendered title `🐍 PyMentor — Python AI Chatbot`.
- **Stack Decision:** Keep **Python 3.12 + Streamlit + `chatbot.py` (`google-genai`) + `grounding.py`**. **FastAPI is not present and is not needed** for the local prototype—Streamlit calls Python service modules directly. No React, TypeScript, Docker, or Kubernetes will be added.

### 1.3 Gaps Against Foundation & End-to-End Learner Journey
1. **No Persistence / Multi-User Scoping:** `st.session_state.messages` in `app.py` is memory-only; refreshing or restarting loses all history. No `users` table or `owner_id` scoping exists.
2. **No Goal Intake or Syllabus Approval Flow:** Chat is free-form Q&A only; there is no structured goal/level/time collector, validated JSON syllabus draft, edit UI, or explicit learner approval gate.
3. **No Calendar, Tasks, or Reminders:** No dated tasks, UTC/IANA timezone handling, reschedule/overdue views, or out-of-band reminder job.
4. **No Lesson + Code Editor + Output Terminal Workspace:** Users can upload `.py` files for review, but cannot read structured topic lessons, edit code in-app, supply `stdin`, run/test code safely, or save attempts.
5. **No Weekly Assessments or Cheerful Credits:** No quiz/coding evaluation engine, weak-topic revision suggestions, or idempotent `credit_ledger`.
6. **No Phase 5 Expansion Features:** No exam notes builder, one-question-at-a-time interview trainer, or private invite-only study groups.

---

## 2. Architecture & Module Connection Map

Keep the root lightweight and organize new modules cleanly so beginners can trace every connection:

- **`app.py`** — Dashboard landing page (active syllabus metrics, Today's Tasks, Weekly Assessment card, mini schedule, SVG progress rings, rewards & ledger).
- **`pages/`** (native Streamlit multipage files routed via `components/session.py`):
  - `pages/1_AI_Mentor.py` — Strictly Python-only Q&A mentor with grounded citations and file upload review.
  - `pages/2_Syllabus_Planner.py` — Goal discussion, AI/manual syllabus draft editing, explicit approval, and ink-friendly A4 PDF export.
  - `pages/3_Calendar_and_Reminders.py` — Today / Upcoming / Overdue / Completed task buckets, rescheduling, timezone & opt-in reminder settings.
  - `pages/4_Coding_Workspace.py` — Topic lesson + Python code editor + stdin/temp-file local subprocess terminal + Run Tests + hints / `Show Solution (-5 cr)` + unique-idea check + saved attempts.
  - `pages/5_Weekly_Assessment.py` — Weekly mixed assessments, optional revision approval, Cheerful Credits & advice, tiered Weekly Badges (`40+` / `30–39` / `<30`), 1-month Course Completion Certificate, and printable PDFs.
  - `pages/6_Settings.py` — Learner profile creation/switching, timezone, study hour, reminder channel preferences, reduced-motion accessibility, and Gemini API key / model settings.
  - `pages/7_Exam_and_Interview.py` — Phase 5A Source-Linked Study Notes & Exam Prep + Phase 5B single-question Interactive Interview Trainer.
  - `pages/8_Study_Groups.py` — Phase 5C Private Invite-Only Study Groups with opt-in-only sharing.
- **`components/`** — Reusable Streamlit UI helpers (`components/session.py` for active learner selection, timezone, and reduced-motion preferences; `components/theme.py` for purple/warm styling, progress bars, friendly empty states, and milestone celebrations).
- **`.streamlit/config.toml`** *(Phase 2B)* — Native Streamlit theme palette (purple primary + warm accent colors).
- **`db/`** — SQLite connection, migrations, and owner-scoped queries (`db/connection.py`, `db/migrations.py`, `db/queries.py`).
- **`services/`** — Pure Python business logic (independently testable without Streamlit UI):
  - `services/mentor.py` & `services/syllabus.py` (Phase 1 — Implemented)
  - `services/tasks.py` & `services/reminders.py` (Phase 2 — Implemented)
  - `services/pdf_export.py` & `services/rewards.py` (Phase 2B — Implemented)
  - `services/dashboard.py` (Phase 2B/4 — Implemented)
  - `services/runner.py`, `services/feedback.py` & `services/workspace.py` (Phase 3 — Implemented)
  - `services/assessments.py`, `services/credits.py` & `services/credentials.py` (Phase 4 — Implemented)
  - `services/resources.py`, `services/interviews.py`, `services/groups.py` (Phase 5 — Implemented)
- **`jobs/`** — Standalone scripts run outside Streamlit (`jobs/send_reminders.py` for Phase 2 optional background delivery).
- **`chatbot.py` & `grounding.py`** — Preserved and reused by `services/mentor.py`, `services/feedback.py`, and `services/resources.py` for Gemini calls, fallback handling, and official Python docs/PyPI/PEP grounding.

---

## 3. Data Design (SQLite Local Prototype)

Built-in Python `sqlite3` stored locally at `data/pymentor.db` (gitignored), with `PRAGMA foreign_keys = ON`, explicit transactions, and sequential SQL/Python migrations tracked in `schema_migrations`.

### Core Tables
1. **`users`**: `id`, `username` (unique), `display_name`, `iana_timezone` (default `'UTC'`), `skill_level`, `reminders_opt_in` (boolean), `reminder_channel` (`'in_app'` | `'email'`), `email` (nullable), `reminder_lead_minutes` (int), `preferred_study_hour` (int), `reduced_motion` (boolean, Phase 2B), `created_at_utc`. *(Local prototype uses a simple profile switcher; public deployment requires real auth + Postgres.)*
2. **`syllabuses`**: `id`, `owner_id` (FK -> `users.id`), `title`, `goal_summary`, `hours_per_week`, `status` (`'draft'` | `'approved'` | `'archived'`), `version`, `started_at_utc`, `approved_at_utc`, `created_at_utc`.
3. **`topics`**: `id`, `syllabus_id` (FK -> `syllabuses.id`), `owner_id`, `order_index`, `title`, `lesson_markdown`, `starter_code`, `exercise_prompt`, `public_tests_json`, `hidden_tests_json`, `estimated_minutes`.
4. **`tasks`**: `id`, `owner_id`, `syllabus_id`, `topic_id` (FK -> `topics.id`), `title`, `due_at_utc`, `status` (`'pending'` | `'completed'` | `'skipped'`), `source` (`'syllabus'` | `'revision'` | `'manual'`), `completed_at_utc`, `created_at_utc`.
5. **`attempts`**: `id`, `owner_id`, `task_id` (FK -> `tasks.id`, nullable), `topic_id` (FK -> `topics.id`), `code`, `stdin_text`, `stdout_text`, `stderr_text`, `exit_code`, `passed` (boolean), `duration_ms`, `feedback_markdown`, `created_at_utc`.
6. **`assessments`**: `id`, `owner_id`, `syllabus_id`, `week_number`, `title`, `questions_json`, `status` (`'open'` | `'submitted'`), `score_percent`, `submitted_at_utc`, `created_at_utc`.
7. **`answers`**: `id`, `assessment_id` (FK -> `assessments.id`), `owner_id`, `question_index`, `user_answer`, `is_correct`, `feedback_text`.
8. **`credit_ledger`**: `id`, `learner_id` (FK -> `users.id`), `assessment_id` (FK -> `assessments.id`), `award_type` (`'completion'` | `'improvement_bonus'`), `amount` (integer), `created_at_utc`.  
   - **Constraint:** `UNIQUE(learner_id, assessment_id, award_type)` inside an explicit DB transaction so duplicate clicks or concurrent retries can never double-award. Non-monetary; never gates core learning.
9. **`reminders`**: `id`, `owner_id`, `task_id` (FK -> `tasks.id`), `due_at_utc`, `channel` (`'in_app'` | `'email'`), `status` (`'pending'` | `'sent'` | `'failed'` | `'cancelled'`), `attempt_count`, `next_retry_utc`, `dedupe_key` (UNIQUE), `last_error`, `sent_at_utc`.
10. **`badges`** *(Phase 2B — Completion Rewards)*: `id`, `learner_id` (FK -> `users.id`), `syllabus_id` (FK -> `syllabuses.id`), `badge_code` (`'syllabus_completed'`), `title` (`'Syllabus Completed'`), `awarded_at_utc`.  
   - **Constraint:** `UNIQUE(learner_id, syllabus_id, badge_code)` inside a transaction so duplicate page reloads or reopening/re-completing a task never awards a second badge. Kept completely separate from Phase 4 credits, weekly badges, and course certificates.
11. **`weekly_badges`** *(Phase 4 — Credit-Tiered Weekly Badges)*: `id`, `learner_id` (FK -> `users.id`), `syllabus_id` (FK -> `syllabuses.id`), `week_number`, `tier_code` (`'high_achievement'` | `'steady_progress'` | `'encouraging'`), `tier_label`, `motivational_quote`, `credits_at_issue`, `learner_full_name`, `course_name`, `issuance_id` (UNIQUE), `issued_at_utc`.  
   - **Constraint:** `UNIQUE(learner_id, syllabus_id, week_number)` so a learner cannot generate duplicate badges for the same week, and previously issued badges remain unchanged even if credits later drop.
12. **`course_certificates`** *(Phase 4 — Course Completion Certificates)*: `id`, `learner_id` (FK -> `users.id`), `syllabus_id` (FK -> `syllabuses.id`), `learner_full_name`, `course_name`, `course_start_date`, `completion_date`, `credits_at_issue`, `issuance_id` (UNIQUE), `issued_at_utc`.  
   - **Constraint:** `UNIQUE(learner_id, syllabus_id)`. Enabled only when **both** (a) at least 1 calendar month has passed since `syllabuses.started_at_utc` and (b) all required tasks (`status != 'skipped'`) in the syllabus are `'completed'`. Never gated on credits.
13. **Phase 5 Tables (added only in Phase 5):** `study_notes`, `interview_sessions`, `study_groups`, `group_memberships`, `group_invitations`, `shared_items`.

**Public Hosting Limitation Note:** SQLite on ephemeral cloud hosting (e.g., free Streamlit Community Cloud) loses local files on container restarts and lacks multi-instance locking. Public multi-user launch requires authentication plus a durable hosted database (e.g., PostgreSQL / Supabase, which already has an MCP integration available if you later choose it—requires separate approval).

---

## 4. Python Code Runner Security & Deployment Assessment

### 4.1 Local Development Runner (Phase 3 — Trusted Personal Use Only)
- **Approach:** Run user code out-of-process via `subprocess.run([sys.executable, "-I", script_path], ...)` inside a fresh `tempfile.TemporaryDirectory()`.
- **Guardrails:**
  - Never run `exec()`/`eval()` inside the Streamlit server process.
  - Pass a stripped `env` dictionary (only `PATH`/`PYTHONIOENCODING=utf-8`; **strip `GEMINI_API_KEY`, `GOOGLE_API_KEY`, and `.env` vars**).
  - Enforce hard `timeout` (e.g., 5 seconds), capture and cap `stdout`/`stderr` (e.g., 16 KB max), and supply `input=` for `stdin` exercises.
  - Clean up temporary files immediately after each run; isolate each test case in its own subprocess and temp directory.
- **Warning:** `subprocess` on the host OS is **not** a security sandbox (local Python can still access network or host user files if malicious). **Do not expose this runner to public users.**

### 4.2 Public Deployment Options (Separate Gate Before Any Public Runner)
| Option | How It Works | Pros | Limitations & Trade-offs |
| :--- | :--- | :--- | :--- |
| **A. Browser-Side Pyodide (Web Worker)** | Python compiled to WebAssembly runs inside the learner's browser tab via a Web Worker with an execution timeout. | Zero server CPU cost, free static/Streamlit embedding, zero access to server secrets or server filesystem. | Cannot enforce authoritative hidden grading (user controls browser memory); limited C-extension packages and virtual-only file I/O. |
| **B. Dedicated Isolated Sandbox Service** | Separate microVM / locked-down container runner (e.g., gVisor / Firecracker / ephemeral container with `--network=none`, read-only rootfs, CPU/RAM/disk cgroups, no secrets). | Authoritative hidden test grading, full CPython support, real isolation between users. | Requires non-trivial infrastructure/ops and typically paid cloud compute beyond free tiers (or strict per-minute quotas). |

**Public Gate Requirement:** No public runner will be deployed until isolation, memory/CPU/time/output limits, network blocking, secret isolation, and abuse tests pass and receive your explicit approval.

---

## 5. Phased Implementation Plan

### Phase 1 — Mentor Goal Intake & Personalized Syllabus
- **Existing Files Reused:** `app.py`, `chatbot.py` (`_create_client`, `FALLBACK_MODELS`, `format_api_error`), `grounding.py`, `tests/test_chatbot.py`.
- **Proposed New Files:**
  - `db/connection.py`, `db/migrations.py`, `db/queries.py`
  - `components/session.py` (active local learner profile & timezone selector)
  - `services/mentor.py` (goal/level/weekly-hours intake prompts + Gemini JSON draft call)
  - `services/syllabus.py` (schema validation, draft editing, explicit approval transaction saving `syllabuses`, `topics`, and initial `tasks`)
  - `pages/1_Syllabus_Planner.py`
  - `tests/test_db.py`, `tests/test_syllabus.py`
- **Dependencies:** Zero new third-party dependencies (`sqlite3`, `json`, `dataclasses`, and existing `google-genai` / `pydantic` already installed via `google-genai`).
- **Data Changes:** Create `users`, `syllabuses`, `topics`, `tasks`, and `schema_migrations`.
- **Expected Behavior:**
  1. Learner chats with PyMentor about their goal, current Python level, and weekly hours.
  2. AI generates a structured syllabus JSON (topics, descriptions, estimated minutes, suggested task dates).
  3. Output is strictly validated (required fields, positive durations, valid task sequence). On invalid AI output or Gemini `429`/`503`, a clear error is shown, **zero** tasks are saved, and the learner can retry or edit manually.
  4. Learner can rename, reorder, add/remove topics, adjust dates, and click **Approve & Save Plan** before anything is committed.
- **Free-Tier / Paid Flags:** Uses existing Gemini API free tier (subject to rate limits; fallback models already mitigate `503`).
- **Acceptance Tests:**
  - Beginner creates, edits, and explicitly approves a syllabus; reloading persists it from SQLite.
  - Malformed AI JSON returns a validation error and leaves `syllabuses`/`topics`/`tasks` tables unchanged.
  - Two separate local user profiles cannot view or modify each other's syllabuses or tasks.
  - All 12 existing tests in `tests/test_chatbot.py` and `tests/test_grounding.py` continue to pass.

### Phase 2 — Calendar, Timezone Scheduling & Opt-In Reminders
- **Existing Files Reused:** `db/`, `components/session.py`, `pages/1_Syllabus_Planner.py` (links tasks).
- **Proposed New Files:**
  - `services/tasks.py` (today / upcoming / overdue queries using `zoneinfo`, complete, skip, reschedule)
  - `services/reminders.py` (UTC scheduling, unique `dedupe_key`, opt-in/opt-out enforcement, retry with exponential backoff, delivery status ledger)
  - `pages/2_Calendar_and_Reminders.py`
  - `jobs/send_reminders.py` (standalone CLI script for external OS cron / Windows Task Scheduler — **never** run inside Streamlit reruns)
  - `tests/test_tasks.py`, `tests/test_reminders.py`
- **Dependencies:** Standard library `datetime` and `zoneinfo` (`tzdata` is already installed in `.venv` via `pandas`). **No new dependency** for in-app reminders + local OS scheduled job. Optional email delivery while app is closed requires choosing and approving an email transport (see Section 6).
- **Data Changes:** Add `reminders` table (`dedupe_key` UNIQUE, `channel`, `status`, `attempt_count`, `next_retry_utc`).
- **Expected Behavior:**
  - All timestamps stored as ISO-8601 UTC in SQLite; rendered and bucketed into Today / Upcoming / Overdue using the learner's IANA timezone (e.g., `Asia/Kolkata`).
  - Overdue tasks appear prominently with 1-click reschedule or completion.
  - In-app reminders appear cleanly on page load when opted in; opting out cancels pending reminders and blocks sends.
  - Running `jobs/send_reminders.py` repeatedly or after a restart never sends duplicate reminders for the same `(task_id, due_at_utc, channel)`.
- **Free-Tier / Paid Flags:** Background email delivery while the PC/app is closed requires an always-on host/scheduler and an email provider (free tiers have daily send caps and uptime limits that must be verified before promising off-app delivery).
- **Acceptance Tests:**
  - Timezone boundary test (e.g., `23:30` local vs UTC next day) places tasks on the right calendar day.
  - Overdue task reschedules cleanly and updates future reminder `dedupe_key`.
  - Opt-out immediately stops delivery in `services/reminders.py`.
  - Automated test of `jobs/send_reminders.py` with a fake clock and fake sender verifies retry backoff on transient failure and zero duplicate sends across restarts.

### Phase 2B — Syllabus PDF Export (Ink-Friendly), Completion Rewards & Friendlier UI (Implemented)
- **Implemented & Verified:** `services/pdf_export.py`, `services/rewards.py`, `services/dashboard.py`, `components/theme.py`, `.streamlit/config.toml`, `db/migrations.py` (`003_phase2b_badges_and_ui`), `app.py`, `pages/2_Syllabus_Planner.py`, `pages/3_Calendar_and_Reminders.py`, `pages/6_Settings.py`, `tests/test_pdf_export.py`, `tests/test_rewards.py`, `tests/test_dashboard.py`, and approved dependency `fpdf2>=2.8.0` (`2.9.0` installed).
- **PDF Export (`services/pdf_export.py`):** Uses an **ink-friendly A4 portrait** layout for white-paper B&W printing (compact title/date-range/hours header, 4-column chronological per-day rows `Day / Date`, `Topic to learn`, `Estimated time`, `Assigned task`, grouping same-day tasks, multi-page header repetition, `MissingStudyHoursError` prompt instead of invented hours).

### Phase 3 — Topic Lesson, Python Editor, Local Runner & AI Hints (Implemented)
- **Files Implemented:** `db/migrations.py` (`004_phase3_attempts`), `services/runner.py`, `services/feedback.py`, `services/workspace.py`, `pages/4_Coding_Workspace.py`, `tests/test_runner.py`, `tests/test_feedback.py`.
- **Dependencies:** Standard library `subprocess`, `tempfile`, `pathlib`, `sys`. Starts with built-in `st.text_area` (monospace styling); `streamlit-ace` is an optional future enhancement pending your approval (see Section 6).
- **Data Changes:** Use `attempts` table; update `tasks.status = 'completed'` when learner submits a passing attempt (or marks complete).
- **Expected Behavior:**
  - Learner opens a scheduled task -> views lesson + official docs links + starter code.
  - Runs code with optional `stdin` or temporary workspace files (`open("sample.txt", ...)` works safely inside the isolated temp dir).
  - Sees live stdout, stderr, exit code, and execution time.
  - Asks PyMentor for a hint -> receives tiered hints grounded in actual stdout/stderr without spoiling the full solution unless requested.
  - Challenge mode separates public test results from hidden test pass/fail and runs each test case in its own clean temp directory.
  - Reloading the page restores the learner's latest saved code and attempt history.
- **Free-Tier / Paid Flags:** Local-only runner is 100% free; public multi-user runner is gated (Section 4.2).
- **Acceptance Tests:**
  - Correct code, wrong output, syntax/runtime exceptions, `input()`/`stdin`, file I/O in temp dir, and infinite-loop timeout all behave as expected.
  - Test cases do not leak temporary files or globals between runs.
  - `GEMINI_API_KEY` is inaccessible to user code inside `services/runner.py`.
  - Task completion persists across page reload.

### Phase 4 — Weekly Assessment, Revised Cheerful Credits, Tiered Weekly Badges & Course Certificates
- **Existing Files Reused:** `chatbot.py`, `grounding.py`, `services/tasks.py`, `services/runner.py`, `services/feedback.py`, `db/`, existing `fpdf2` PDF library (`2.9.0`, no new packages).
- **Files Updated / Added:**
  - `db/migrations.py` (`005_phase4_assessments_and_credits`, `006_phase4_badges_and_course_certs`)
  - `services/assessments.py` (generates/validates weekly assessments: MCQ, predict-output, debugging, and coding questions via `services/runner.py`; analyzes weak topics and proposes optional revision tasks for learner approval)
  - `services/credits.py` (configurable Cheerful Credits rules: 30 starting credits once; `-5` once per distinct `Show Solution` attempt; `-5` once per late assessment respecting rescheduled deadlines; `+5` once per high-confidence verified unique coding idea; persistent `40+` milestone badge; non-negative balance floor at `0`; supportive non-shaming study advice below `30`)
  - `services/credentials.py` (credit-tiered weekly badges, 1-calendar-month + all-tasks course completion certificates, preview & confirmation validation against saved DB progress, and printable `fpdf2` PDF generators)
  - `pages/5_Weekly_Assessment.py` (assessments, credits balance, tiered weekly badge & course certificate confirmation, preview, and PDF downloads)
  - `app.py`, `services/dashboard.py`, `components/session.py`, `pages/3_Calendar_and_Reminders.py`, `pages/4_Coding_Workspace.py`
  - `tests/test_assessments.py`, `tests/test_credits.py`, `tests/test_badges_and_certificates.py`
- **Dependencies:** **Zero new dependencies** (`fpdf2>=2.8.0` already installed covers both A4 landscape certificates and compact badge PDFs).
- **Visual Template Mapping (Adapted to PyMentor Purple / Lavender / Cream Palette):**
  - **Course Completion Certificate (Reference Image 1):** Print-friendly **A4 landscape** certificate on cream/off-white background with PyMentor purple top-left accent, purple + charcoal right-edge geometric bars, ornamental border flourishes, purple heading, learner name rule, course line, issue date, unique issuance ID, and signature line.
  - **40+ Credits — High-Achievement Weekly Badge (Reference Images 2 & 3):** Navy-blue and metallic gold scalloped rosette seal with laurel wreath & twin ribbons, holding: *"Don't Give Up — Your hard work today will become your success tomorrow."*
  - **30–39 Credits — Steady-Progress Weekly Badge (Reference Images 4 & 5):** Royal-blue & silver circular ring frame with blush-rose center accent and bottom nameplate banner, holding: *"Nothing is impossible. Even the word says 'I'm Possible'."*
  - **Below 30 Credits — Encouraging Learning Weekly Badge (Reference Images 6 & 7):** Teal circular double-ring star seal with bold magenta/charcoal motivational text: *"A MISTAKE is an OPPORTUNITY TO LEARN not a REASON TO GIVE UP"*.
- **Badge & Certificate Rules & Learner Confirmation:**
  - **Weekly Badges:** Eligible when all required tasks for that week finish. Tier is chosen from actual credit balance at generation (`>=40`, `30–39`, `<30`) and saved (`week_number`, `credits_at_issue`, `tier_code`, `issuance_id`, date) so earned badges remain if credits later drop. `UNIQUE(learner_id, syllabus_id, week_number)` prevents duplicates.
  - **Course Completion Certificate:** Eligible only when **both** (a) at least 1 calendar month has passed since `syllabuses.started_at_utc` and (b) all required tasks in the course are completed. Before eligibility, show earliest eligible date and unfinished tasks. Never gated on credits, and weekly completion alone never issues a course certificate.
  - **Confirmation Flow & PDFs:** Before generating a badge or certificate, learner enters/confirms non-blank **Full Name** and **Course Name**, inspects a live visual preview, and explicitly confirms. Server re-verifies real DB eligibility, saves the issued record with a unique `issuance_id`, and provides repeat PDF downloads (`A4` landscape for certificates; compact `A5` portrait for badges) without creating duplicates.
- **Free-Tier / Paid Flags:** 100% free locally; core learning never gated behind credits.
- **Acceptance Tests:**
  - Credit rules: duplicate submissions/retries, zero balance clamp, badge retention, late deadline reschedules, unique-idea uncertainty guard.
  - Boundaries & credentials: `29`/`30`/`39`/`40` credit tier selection, week-end completion, 1-calendar-month boundary (including short months), incomplete course block, earliest eligible date display, blank details rejection, typed-input-cannot-bypass-eligibility, duplicate prevention, and A4 landscape / compact badge PDF validation & re-downloads.

### Phase 5 — Expansion (Source Notes, Interview Trainer, Study Groups — Implemented)
- **Files Implemented:** `db/migrations.py` (`007_phase5_expansion`), `services/resources.py`, `services/interviews.py`, `services/groups.py`, `pages/7_Exam_and_Interview.py`, `pages/8_Study_Groups.py`, `components/session.py`, `tests/test_phase5.py`.
- **Dependencies:** Zero new dependencies (`sqlite3`, `google-genai`, `grounding.py`, `urllib.parse`, `secrets`, Streamlit).
1. **5A — Source-Linked Exam Prep & Notes (`services/resources.py`, `pages/7_Exam_and_Interview.py`):**
   - Combines `CURATED_TOPIC_DOCS` and `grounding.gather_python_resources()` with strict citation verification (`verify_citations()`), stripping any unretrieved URL and flagging `unverified_claims`. Generates saved private (`is_shared=0`) revision notes and exam practice Q&As.
2. **5B — Interview Trainer (`services/interviews.py`, `pages/7_Exam_and_Interview.py`):**
   - Conducts mock interviews strictly **one question at a time** across `core_python`, `dsa`, `debugging`, and `system_thinking`, offering progressive hints (`request_interview_hint()`), turn-by-turn scoring, and an end-of-session Strengths & Gaps summary.
3. **5C — Private Invite-Only Study Groups (`services/groups.py`, `pages/8_Study_Groups.py`):**
   - High-entropy invite codes (`PYM-GRP-...`), strict membership enforcement on every query (`PermissionError` for non-members), and **opt-in-only** sharing (`opt_in_confirmed=True` required) of study notes and progress snapshots.
   - **Hosting/Auth Note:** Currently scopes groups across local SQLite profiles; remote multi-device study groups remain gated on hosted auth + central PostgreSQL.

---

## 6. Dependencies & Approval Gate

Only **one** approved third-party PDF package (`fpdf2>=2.8.0`, installed in Phase 2B) was added beyond the base stack (`streamlit`, `google-genai`, `python-dotenv`, `pytest`, plus built-in Python modules). Any future public-launch or external-service dependency requires separate approval:

| Candidate | Phase | 1. What It Does | 2. Why Current Stack Isn't Enough | 3. Free & Limitations | 4. How to Learn, Run & Maintain |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **None (Built-in `sqlite3`, `subprocess`, `zoneinfo`)** | Phases 1–5 | Local DB, local runner, timezone math, invite codes. | Handles all core local prototype needs cleanly. | 100% free, built into Python 3.12. | Standard Python modules; zero extra install or upgrade burden. |
| **`fpdf2`** *(Approved & Installed — Phase 2B & Phase 4)* | Phase 2B & Phase 4 *(PDF Export)* | Pure-Python PDF generator writing selectable-text syllabus tables, A4 landscape course certificates, and compact weekly badge PDFs. | Built-in Python/Streamlit has no PDF writer (`Pillow` only produces rasterized image PDFs without crisp selectable text). | Free & open source (LGPL-3.0); zero external binaries or paid limits. | `pip install fpdf2` (`fpdf2>=2.8.0` in `requirements.txt`); isolated inside `services/pdf_export.py` and `services/credentials.py`. |
| **`streamlit-ace`** *(Optional)* | Phase 3 | Adds syntax highlighting, line numbers, and indentation to the in-app code editor. | Built-in `st.text_area` works reliably but has plain-text editing without Python syntax highlighting. | Free (MIT open source). Community component—can occasionally lag behind newest Streamlit versions. | `pip install streamlit-ace`; drop-in replacement for `st.text_area` in `pages/3_Coding_Workspace.py`; easy to swap back if needed. |
| **Opt-in Email Delivery (`smtplib` stdlib vs. Resend/SendGrid)** | Phase 2 *(only if off-app email needed)* | Sends reminder emails when the Streamlit app is closed. | In-app reminders only show when the browser tab is open; Streamlit cannot push emails while closed. | `smtplib` with Gmail App Password is free (tight daily caps, manual setup). Resend/SendGrid have free tiers (~100 emails/day) but require external accounts & uptime host. | Configured via `.env` and invoked only by `jobs/send_reminders.py` via Windows Task Scheduler. |
| **PostgreSQL + Auth (e.g., Supabase)** | Public Multi-User / Phase 5C | Durable shared database and login accounts across devices. | Local SQLite loses data on ephemeral cloud hosts and doesn't authenticate remote users. | Free tiers exist (e.g., 500 MB DB, project pausing on inactivity); production uptime/scale costs money. | Uses standard SQL/Python client; managed migrations in `db/`. Only needed when leaving local single-machine use. |
| **Public Code Sandbox (Pyodide or Isolated Service)** | Public Phase 3 | Runs untrusted public learners' Python safely. | Local `subprocess` has host filesystem/network access and is unsafe for public users. | Pyodide is free (browser-side limits); isolated container sandboxes require cloud compute/ops cost. | Separate worker/service; requires dedicated security testing before launch. |

---

## 7. End-to-End Acceptance Checklist (Verified)

All Phases 1–5 are complete and verified via unit, integration, and Streamlit `AppTest` tests (`tests/test_end_to_end.py` plus per-module test suites):
1. Fresh learner discusses goals with PyMentor -> validates/edits/approves syllabus -> tasks saved with UTC timestamps and learner's IANA timezone, plus ink-friendly A4 portrait syllabus PDF export.
2. Learner views Today/Upcoming/Overdue tasks -> reschedules an overdue task -> triggers reminder check -> opt-out stops reminders and restarts do not duplicate sends.
3. Learner opens a topic lesson -> writes, runs, fails, gets hints/`Show Solution (-5 cr)` once per attempt, fixes, runs challenge tests, and submits Python code -> saved attempt and task completion survive reload.
4. Learner completes Weekly Assessment -> late penalties respect rescheduled deadlines and deduplicate -> weak topics propose revision tasks requiring explicit approval -> tiered Weekly Badges (`40+` / `30–39` / `<30`) & 1-calendar-month Course Completion Certificates export as printable PDFs without credit gates.
5. Source-linked exam notes verify citations; Interview Trainer asks one question at a time; Private Study Groups enforce membership and opt-in-only sharing. Two-user isolation and Gemini error resilience verified.
