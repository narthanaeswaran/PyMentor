# PyMentor — Personalized Python Learning Studio

**PyMentor** is a modular, free-core Python learning web application powered by **Python 3.12**, **Streamlit**, **SQLite**, **Google Gemini (`google-genai`)**, and **`fpdf2`**.

---

## Project Structure

```text
AI chatbot/
├── frontend/
│   ├── app.py                        # Landing page & gated Dashboard entry point
│   ├── _bootstrap.py                 # Ensures project root is on sys.path
│   ├── pages/
│   │   ├── 0_Auth.py                 # Responsive Login & Sign Up page
│   │   ├── 1_AI_Mentor.py            # Python-only grounded AI mentor chat
│   │   ├── 2_Syllabus_Planner.py     # Goal intake, syllabus approval & A4 PDF export
│   │   ├── 3_Calendar_and_Reminders.py
│   │   ├── 4_Coding_Workspace.py     # Topic lessons, local runner, tests & AI hints
│   │   ├── 5_Weekly_Assessment.py    # Weekly checks, credits, badges & certificates
│   │   ├── 6_Settings.py             # Learner profile, timezone, motion & Gemini settings
│   │   ├── 7_Exam_and_Interview.py   # Citation-verified notes & 1-question interview trainer
│   │   └── 8_Study_Groups.py         # Private invite-only study groups
│   ├── components/
│   │   ├── session.py                # Sidebar navigation & learner/runtime config
│   │   └── theme.py                  # Theme CSS tokens, SVG rings, favicon helpers
│   └── assets/
│       ├── pymentor_favicon.png
│       └── pymentor_favicon.ico
├── backend/
│   ├── services/                     # Pure business logic (auth, syllabus, credits, runner, etc.)
│   ├── models/                       # SQLite connection, schema migrations & queries
│   └── configuration/                # Gemini client, global Python grounding & reminder job
├── tests/                            # Automated unit, integration & UI test suite
├── data/                             # Local SQLite database (gitignored)
├── .streamlit/config.toml            # Streamlit client & base theme settings
├── pytest.ini
├── requirements.txt
├── .env.example
├── .gitignore
├── run.bat
└── README.md
```

---

## Setup & Running on Windows

1. Get a free API key from [Google AI Studio](https://aistudio.google.com/apikey).
2. Copy `.env.example` to `.env` at the project root and set `GEMINI_API_KEY=...` (do not commit `.env`).
3. Start PyMentor locally:
   ```powershell
   .\.venv\Scripts\python.exe -m streamlit run frontend/app.py --server.port 8501 --server.headless true
   ```
   *(Or double-click `run.bat`.)*
4. Open `http://localhost:8501` in your browser.
5. Run the reminder scheduler pass (optional):
   ```powershell
   .\.venv\Scripts\python.exe backend/configuration/send_reminders.py
   ```
6. Run the automated test suite:
   ```powershell
   .\.venv\Scripts\python.exe -m pytest -v
   ```

> **Security Note:** The coding workspace runner (`backend/services/runner.py`) runs trusted personal code in a local temporary directory with a 5-second timeout and stripped environment variables. Do not expose this local runner to untrusted public users without an isolated sandbox.
