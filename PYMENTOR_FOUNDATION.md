# PyMentor Implementation Plan

Status: proposal only. No application code changes or Phase 1 until owner approval. Repository not inspected in this chat: paths below are proposed, not verified. Antigravity must inventory the actual project, tests, dependencies and existing Gemini/Streamlit integration first and revise this plan before approval.

## Principles
Free core learning; Python + Streamlit first; reuse existing backend and Gemini integration. No new framework without explanation and approval. Beginner-friendly modules, source-linked explanations, learner-approved schedules, hints before solutions unless requested. Credits never gate core learning. No paid service assumed.

## Phases

### 0 — Inventory and design
Inspect entry point, chatbot, tests, requirements, storage and environment configuration without exposing secrets. Map existing files to modules, document gaps, and update this plan with exact paths. Verify existing tests and app startup; report failures. No implementation until approval.

### 1 — Mentor and syllabus
Reuse chat; propose `services/mentor.py`, `services/syllabus.py`, `pages/` or existing equivalents. Collect level, goal and available time; draft structured topics and tasks; edit and explicitly approve before saving. Validate AI output; show errors and allow manual editing. Dependency: existing Gemini client; no new framework. Acceptance: beginner can create, edit and approve a plan; invalid AI output does not create tasks; existing chat tests pass.

### 2 — Calendar and reminders
Propose `services/tasks.py`, `services/reminders.py`, `db/`, `pages/calendar.py`. Display today, upcoming and overdue tasks; reschedule and complete. Store UTC timestamps plus IANA timezone. Start with in-app reminders on page load. For delivery while closed, evaluate a separately running scheduled job and opt-in email provider; free quotas and hosting uptime must be verified before promising delivery. Use unique reminder IDs, retry with backoff, record delivery status, avoid duplicate sends. No scheduler inside Streamlit reruns. Acceptance: timezone dates correct, overdue task reschedules, opt-out stops delivery, restart does not duplicate reminders; test job with fake clock and sender.

### 3 — Lesson and coding workspace
Propose `pages/workspace.py`, `services/runner.py`, `services/feedback.py`. Lesson, editor, input/output, reset, run, submit and saved attempts. File-handling exercises need temporary files. Mentor explains errors and offers hints or alternatives; never claim untested code passed. Separate challenge view with public and hidden tests where supported. Start local-only runner after approval; public execution is a separate gate (see below). Acceptance: correct and incorrect code, exceptions, input, timeout, task completion and reload work; test cases isolated from each other.

### 4 — Weekly assessment and Cheerful Credits
Propose `services/assessments.py`, `services/credits.py`, `pages/assessment.py`. Weekly topic-based MCQ, output, debugging and coding; show feedback and revision suggestions. Award configurable completion credits once per learner/assessment in a transaction with a unique constraint; optional improvement bonus separately tracked. Credits are non-monetary, no purchase or withdrawal. Acceptance: duplicate submissions and concurrent retries cannot double-award; weak topics suggest revision; core learning remains free.

### 5 — Expansion
Add source-linked notes and exam prep, interview trainer (one question at a time), curated resource retrieval, then private invite-only study groups. Propose `services/resources.py`, `services/interviews.py`, `services/groups.py` and corresponding pages. Verify citations actually support claims, group access isolation and opt-in sharing. Review costs and dependencies before each phase.

## Data design
Use existing storage if suitable; otherwise SQLite for local prototype. Tables: users (timezone, preferences), syllabuses (owner, status, version), topics, tasks (owner, topic, due UTC, status), attempts (task, code, result, timestamp), assessments (week, owner), answers, credit_ledger (learner, assessment, award type, amount; unique learner/assessment/award type), reminders (task, due UTC, channel, status, dedupe key). Use migrations, foreign keys, transactions and owner-scoped queries. Public multi-user deployment needs authentication and a durable shared database; SQLite on ephemeral hosting is not sufficient. Evaluate existing options before adding one. Group membership and invitations come later.

## Runner assessment
Local development only: a subprocess with timeout and temporary working directory can support trusted personal code, but is NOT a security sandbox. Do not expose it to public users. For public use evaluate browser-based Python (e.g. Pyodide in a worker) with time limits, restricted capabilities and no secrets; browser execution is not authoritative for hidden tests and has limitations for packages/files. Alternatively use a dedicated isolated execution service with resource, filesystem and network limits, no credentials and per-run isolation; review cost and operations first. No public runner until isolation, abuse limits and tests are approved. Never run user code in the app server process. Test timeout, output limits, file isolation and no access to application secrets before launch.

## Dependencies and approval
Python, Streamlit and existing Gemini integration: reuse if present. SQLite is built in for local storage. Standard library datetime/zoneinfo for scheduling; use existing scheduler if present, otherwise propose a simple separate scheduled job only when needed. Editor can start with Streamlit text area; richer editor optional. Authentication, durable storage, email delivery and public sandbox may require additional services; explain purpose, alternatives, free quotas, deployment and maintenance before requesting approval. Do not add React, TypeScript, Docker or new frameworks by default. Keep keys server-side, avoid logging secrets, and test usage limits and failure states.

## End-to-end acceptance
A learner chats about goals, approves a syllabus, sees dated tasks, opens a lesson, runs practice, saves progress, completes a weekly assessment, receives credits once, and returns to the same state. Test with a fresh account, two separate users, failed API calls, refresh/restart, missed reminders and repeated submissions. Confirm no paid gate and no unapproved schedule changes. Each phase requires owner approval and passing relevant tests before proceeding.

## Stop point
This document is a proposal, not evidence of repository inspection or implementation. Antigravity should first inspect the repository and update exact file paths and dependencies, then wait for owner approval. Do not touch application code or start Phase 1.
