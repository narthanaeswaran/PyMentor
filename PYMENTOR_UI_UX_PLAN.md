# PyMentor — UI / UX Redesign Plan

**Status:** Proposal Only — **Awaiting Owner Approval before Implementation**  
**Visual Inspiration:** Attached rounded-card learning dashboard reference (search bar explicitly removed)  
**Stack Preserved:** Python 3.12 + Streamlit + SQLite + existing Gemini integration (zero new dependencies)  
**Constraint Check:** Plan-only update. No application code modified, Phase 3 not interrupted, and no dependencies installed.

---

## 1. Design Vision & Colour System (Accessible Contrast)

Transform PyMentor from a default Streamlit chatbot screen into a warm, calm, colourful Python learning dashboard while ensuring **WCAG AA contrast** (the reference image's pale text on lavender is darkened for effortless readability):

| Token | Hex | Usage | Contrast Pair |
| :--- | :--- | :--- | :--- |
| **Outer Canvas Backdrop** | `#C8B8C8` | Soft lavender app backdrop | Framing layer |
| **Main Card Surface** | `#F7F2EA` | Warm cream primary workspace & active nav pill | Text `#251C2B` (~13.5:1) |
| **Sidebar Surface** | `#EAE1E5` | Compact muted-lavender sidebar | Text `#2E2233` (~10.5:1) |
| **Inner Section Card** | `#E8DFE6` | Soft lavender-tinted Bento containers | Text `#251C2B` (~11.0:1) |
| **Metric Rail Cards** | `#6B4E6B` | Deep plum vertical summary cards (darkened from reference for crisp readability) | Text `#FFFFFF` (~7.8:1) |
| **Primary Purple Accent** | `#6D28D9` | Primary CTA buttons (**Continue Learning**, **Create syllabus**, **Approve**), active calendar day | Text `#FFFFFF` (~7.2:1) |
| **Peach / Coral Accent** | `#E26D82` / `#F29F67` | Syllabus completion ring & warm milestone highlights | On `#6B4E6B` / `#F7F2EA` |
| **Mint Accent** | `#34D399` / `#6EE7B7` | Weekly task progress ring & `"Syllabus Completed"` badge highlight | On `#6B4E6B` / `#1E3A2F` |
| **Warm Amber Accent** | `#F59E0B` | Assessment / Cheerful Credits ring & subtle celebrations | On `#6B4E6B` / `#422006` |
| **Muted Helper Text** | `#5A4B63` | Subtitles, timestamps, and phase notices | On `#F7F2EA` (~6.8:1) |

- **Typography & Geometry:** Clean sans-serif UI (`"Inter", "Segoe UI", sans-serif`) for headings/cards and monospace (`"JetBrains Mono", "Consolas", monospace`) reserved strictly for Python code; `16px–20px` rounded cards (`border-radius: 18px`), pill-shaped action tags, and consistent `16px` grid gaps.

---

## 2. Navigation & Page Structure

### 2.1 Compact Left Sidebar (Learner-Focused)
Hide Streamlit's raw filename list (`showSidebarNavigation = false` in `.streamlit/config.toml`) and render clean, compact navigation with `st.page_link`:
- **Brand Header:** `PyMentor` wordmark with purple Python badge.
- **Learner Mini-Card:** Circular initials avatar, display name, and current Python level (`Beginner` / `Intermediate` / `Pro`).
- **Primary Links:**
  1. **Dashboard** (`app.py` — **new landing page**)
  2. **AI Mentor** (`pages/1_AI_Mentor.py` — existing Python-only Q&A chatbot moved here from `app.py`)
  3. **Syllabus Planner** (`pages/2_Syllabus_Planner.py` — existing `1_Syllabus_Planner.py`)
  4. **Calendar & Reminders** (`pages/3_Calendar_and_Reminders.py` — existing `2_Calendar_and_Reminders.py`)
  5. **Coding Workspace** (`pages/4_Coding_Workspace.py` — Phase 3)
  6. **Weekly Assessment** (`pages/5_Weekly_Assessment.py` — Phase 4)
  7. **Settings** (`pages/6_Settings.py` — learner profile switcher, IANA timezone, reminder preferences, Reduced Motion toggle, and **Developer / Gemini API & Model settings** moved off the main dashboard!)
- **Bottom Action:** Quick **Switch Learner Profile** control.

### 2.2 Top Header Bar (Search Bar Removed)
Per your instruction, **no search bar** appears in the header:
- **Left:** Personalized greeting (`HELLO, <DISPLAY_NAME>!`) + active syllabus subtitle (or *"Ready to start your Python journey?"* for new learners).
- **Right:**
  - **In-App Reminder Bell** showing live pending reminder count (links straight to **Calendar & Reminders**).
  - **Primary Contextual CTA:** **Continue Learning** (opens next pending task/lesson) if an approved syllabus exists, or **Create syllabus** if none exists yet.

---

## 3. Landing Dashboard Layout (`app.py`)

### 3.1 New-Learner Empty State (Zero Fake Data)
When `syllabuses` has no `status='approved'` row for the active learner:
- Never show fake `60%` / `90%` / `75%` numbers.
- Display a friendly cream welcome card with:
  - Clear **Create syllabus** primary button (navigates to Syllabus Planner).
  - Secondary **Ask AI Mentor** button (navigates to AI Mentor chat).
  - Right summary rail shows `0 / 0 tasks`, `0 badges`, `0 Cheerful Credits`, and honest phase labels.

### 3.2 Active-Learner Bento Grid (Real Saved SQLite Data)
Inspired directly by the reference image:

```text
+-------------------------------------------------------------------+
| HELLO, <NAME>!                     [🔔 2 Reminders] [Continue ▶]  |
+----------------------------------------+--------------------------+
| [Today's Tasks]   [Upcoming Assessment]|  RIGHT SUMMARY RAIL      |
|  - Task pill 1     - Next date / status|  +--------------------+  |
|  - Task pill 2     - Recent score      |  | Syllabus Progress  |  |
|  > View Calendar   > Go to Assessment  |  |  (  75%  ) 6/8     |  |
+----------------------------------------+  +--------------------+  |
| [My Schedule — Mini Calendar + Next 3] |  | This Week Tasks    |  |
|  Mo Tu We.. | 24  Topic/Task (19:00)   |  |  (  50%  ) 2/4     |  |
|  [24] 25 26 | 26  Topic/Task (19:00)   |  +--------------------+  |
+----------------------------------------+  | Credits & Badges   |  |
| [Topic & Week-Wise Progress Cards]     |  |  ★ Credits | 🏅 1  |  |
|  Topic 1 (2/2 Done) | Topic 2 (1/3)    |  +--------------------+  |
|  [Download syllabus PDF] [Open lesson] |  [Download syllabus PDF]  |
+----------------------------------------+--------------------------+
```

1. **Today's & Overdue Tasks Card (Top-Left):**
   - Pill rows for Today's + Overdue tasks (`due_at_utc` formatted in learner's IANA timezone).
   - Clear buttons: **Complete task** (works today via Phase 2 `set_task_status`) and **Open lesson** (active in Phase 3; cleanly marked *"Starts in Phase 3"* until Phase 3 is built).
2. **Upcoming Weekly Assessment Card (Top-Center):**
   - Shows assessment status, next scheduled weekly assessment date, and recent score when available (**Phase 4**). Before Phase 4 is built, displays an honest *"Upcoming in Phase 4 — Weekly Assessments"* state rather than fake working controls.
3. **My Schedule Mini Calendar + Next 3 Sessions (Middle-Left):**
   - Compact month grid highlighting scheduled study days in purple (`#6D28D9`) and today's local date, paired with the next 3 upcoming dated sessions (`day badge` + `title` + `local time`).
4. **Topic & Week-Wise Progress Cards (Bottom-Left):**
   - Shows each topic/week from the approved syllabus with `completed / total` tasks, percentage bar, and remaining portion indicator (`e.g., 2/3 tasks done — 1 left`).
   - Includes **Download syllabus PDF** button once an approved syllabus exists (Phase 2B).
5. **Right Summary Rail (3 Stacked Plum Cards):**
   - **Card 1 — Syllabus Completion:** Circular SVG ring showing `%` + `completed / total` required tasks.
   - **Card 2 — Weekly Study Pace:** Circular SVG ring showing current week's completed/scheduled tasks + `"Syllabus Completed"` badge status (Phase 2B).
   - **Card 3 — Cheerful Credits & Badges:** Shows earned `"Syllabus Completed"` badge (Phase 2B) and Weekly Assessment Cheerful Credits + latest score (Phase 4).

---

## 4. Phase Mapping & Feature Readiness Guardrails

No unfinished feature will ever be presented as working:

| Dashboard Feature | Source Data / Service | Mapped Phase | Display Until Built |
| :--- | :--- | :--- | :--- |
| Greeting, Profile Switcher, Reminder Bell | `users`, `services/reminders.py` | **Phase 1 & 2 (Live)** | Active immediately |
| Today's / Overdue Tasks + **Complete task** + Mini Schedule | `services/tasks.py` | **Phase 2 (Live)** | Active immediately |
| Syllabus `%`, `completed/total`, Topic-wise Progress | `db/queries.py`, `services/tasks.py` | **Phase 1 & 2 (Live)** | Active immediately |
| AI Mentor Chat & Goal Intake | `chatbot.py`, `grounding.py`, `services/mentor.py` | **Phase 1 (Live)** | Active immediately |
| **Download syllabus PDF** & **Syllabus Completed** Badge & Theme/Reduced Motion | `services/pdf_export.py`, `services/rewards.py`, `components/theme.py` | **Phase 2B (Next)** | Hidden or clearly badged *"Phase 2B"* until built |
| **Open lesson**, **Run code**, Saved Attempts | `pages/4_Coding_Workspace.py`, `services/runner.py` | **Phase 3** | Disabled/labelled *"Coming in Phase 3"* — no fake runner |
| Weekly Assessment Date, Status, Recent Results, **Cheerful Credits** | `services/assessments.py`, `services/credits.py` | **Phase 4** | Clearly labelled *"Coming in Phase 4"* — `0` real credits shown |
| Exam Prep Notes, Interview Trainer, Study Groups | `services/resources.py`, `interviews.py`, `groups.py` | **Phase 5** | Omitted from active nav or marked *"Phase 5"* |

### Celebrations & Distraction-Free Study
- Subtle milestone celebration (`components/theme.py`) triggers **only** when a syllabus reaches 100% completion (`newly_awarded=True`) or a weekly assessment passes, and **respects the learner's Reduced Motion toggle** (`users.reduced_motion`).
- **Coding Workspace (`Phase 3`)** never plays celebratory animations while editing or running code.

---

## 5. Responsive Layout & Streamlit Limitations (Honest Assessment)

1. **Responsive Behaviour:** Desktop uses a 2-column Bento grid (`[1.8, 1.0]` outer columns, `[1, 1]` inner top row). Below `768px`, Streamlit automatically stacks columns vertically in reading order (`Today's Tasks` -> `Assessment` -> `My Schedule` -> `Topic Progress` -> `Summary Rail`), with CSS keeping card padding compact (`12px`) on narrow screens.
2. **Streamlit Layout Limitations (Zero-New-Dependency Trade-offs):**
   - **Circular Progress Rings:** Streamlit has no built-in radial ring chart widget. We will render clean, lightweight inline SVG rings (`st.html` / `st.markdown`) calculated directly in Python (`stroke-dashoffset`)—zero JS frameworks or extra packages, though SVG rings are static (hover tooltips limited).
   - **Mini Calendar Grid:** Built as a styled HTML/CSS or compact button grid inside Streamlit rather than a full interactive drag-and-drop calendar; clicking dates/rescheduling stays on the dedicated **Calendar & Reminders** page.
   - **Sidebar & Card Styling Fragility:** Streamlit renders widgets inside its own React DOM (`[data-testid="stSidebar"]`, `[data-testid="stHorizontalBlock"]`). Custom CSS keeps the cream/lavender rounded-card aesthetic clean, but future major Streamlit upgrades could require minor selector adjustments, and Streamlit does not support equal-height card stretching across arbitrary nested rows without fixed CSS flex rules.
   - **No In-Place SPA Routing:** Switching between Dashboard, AI Mentor, Syllabus Planner, and Calendar triggers a Streamlit page rerun (~100–300ms locally). All state persists safely in SQLite (`data/pymentor.db`) so reloads never lose learner progress.

---

## 6. File Map for Implementation (When Approved)

- **Config & Theme:** `.streamlit/config.toml`, `components/theme.py`, `components/session.py`
- **Dashboard & Pages:**
  - `app.py` (becomes **Dashboard** landing page)
  - `pages/1_AI_Mentor.py` (preserves current Python-only grounded chatbot & file upload UI)
  - `pages/2_Syllabus_Planner.py` (renamed/organized from `1_Syllabus_Planner.py`, plus **Download syllabus PDF** in Phase 2B)
  - `pages/3_Calendar_and_Reminders.py` (renamed/organized from `2_Calendar_and_Reminders.py`)
  - `pages/6_Settings.py` (learner preferences + developer API key / model controls moved out of dashboard)
- **Implemented (Phase 2B):** `app.py` (Dashboard), `pages/1_AI_Mentor.py`, `pages/2_Syllabus_Planner.py`, `pages/3_Calendar_and_Reminders.py`, `pages/6_Settings.py`, `components/theme.py`, `components/session.py`, `services/dashboard.py`, `services/rewards.py`, `.streamlit/config.toml`.
- **PDF Export Design Revision (Pending Approval to Modify `services/pdf_export.py`):** While the in-app dashboard uses soft lavender, cream, and plum cards, the exported syllabus PDF follows an **ink-friendly A4 portrait** print layout: white paper background, black text, thin light-grey borders, compact title/date-range/hours header, and a 4-column per-day table (`Day / Date`, `Topic to learn`, `Estimated time`, `Assigned task`) without solid purple banners, coloured row fills, or status columns.

---

**Next Step (Waiting for Your Approval):**
1. Confirm if you approve this visual layout and moving developer/API settings to **Settings** + moving the chatbot to **AI Mentor** so `app.py` becomes the **Dashboard**.
2. Confirm whether we should implement **Phase 2B + UI Redesign** next (and whether `fpdf2` is approved for PDF export), or proceed straight to **Phase 3 (Coding Workspace)** first.
