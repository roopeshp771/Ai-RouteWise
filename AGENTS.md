# AGENTS.md — Coding Agent Rules for ROUTEWISE

These rules apply to every coding session and every prompt in `docs/BUILD_PROMPTS.md`.
Our team of III-year CSE students must be able to read, understand, and explain every single line of code during the Day 6 evaluation.

---

## 1. Workflow Rules (Always Follow)
1. **Plan First**: Before creating or editing any file, explain your short step-by-step plan and wait for the user to reply `"yes"`.
2. **Scope Lock**: Create or modify **only** the files listed in the `Files:` line of the current prompt. Do not touch unrelated files or refactor working code unless asked.
3. **Explain After**: After making changes, explain every file and key block line by line in plain English, and give the exact terminal command(s) to test it.
4. **One Small Feature at a Time**: Never jump ahead to future prompts. Keep every change runnable and testable in under 30 minutes.

---

## 2. Fixed Technology Stack (Do Not Change or Add Without Asking)
- **Language**: Python 3.11+
- **Frontend**: Streamlit (`app.py`)
- **Backend Logic**: Plain Python module (`backend.py`) + RAG helper (`rag.py` if scoped)
- **Database**: SQLite via Python built-in `sqlite3` (`db.py`)
- **AI Client**: OpenAI-compatible Python SDK (`openai`) pointed at the Google Gemini OpenAI-compatible endpoint (`ai.py`)
- **REST API**: FastAPI + Uvicorn (`api.py`) reusing functions from `backend.py`
- **Config**: `python-dotenv` reading from `.env`
- **Allowed Packages (`requirements.txt`)**:
  - `streamlit`
  - `openai`
  - `python-dotenv`
  - `fastapi`
  - `uvicorn`
  - `pydantic`
- **Package Rule**: **Ask before adding any new package.** Do not install paid services, external vector databases, ORMs (like SQLAlchemy), or LangChain/LlamaIndex.

---

## 3. Code Style & Readability
- Write **simple, readable Python** that a student can explain line by line.
- Avoid clever one-liners, deep inheritance, metaclasses, or unnecessary abstractions.
- Use small, single-purpose functions with clear names, type hints, and short docstrings.
- Write **comments in plain English** explaining *why* a step is needed (especially around SQL, RAG scoring, API calls, and tool calling).
- Keep UI layout in `app.py`, route/RAG/business logic in `backend.py`, database queries in `db.py`, LLM calls in `ai.py`, and HTTP routes in `api.py`. Never put SQL or OpenAI client setup inside `app.py` or `api.py`.

---

## 4. Security, Privacy & Database Rules
1. **No Secrets in Code**:
   - Never hardcode `GEMINI_API_KEY` or any token/password in Python files, Markdown, tests, or commits.
   - Always load secrets from `.env` using `os.getenv(...)` and keep `.env` listed in `.gitignore`.
   - Provide `.env.example` with placeholder values only.
   - Never print or display raw API keys in Streamlit, logs, or error messages.
2. **Parameterised SQL Only**:
   - Always use `?` placeholders with `cursor.execute(sql, params)` in `db.py`.
   - **NEVER** use f-strings, `%`, or `+` string concatenation to build SQL queries.
3. **Sample & Public Data Only**:
   - Use only fictional/sample transit routes, fares, traffic feeds, and public city guides.
   - Never store or prompt with real personal data (real names, phone numbers, emails, home addresses, or live user GPS).
4. **Safe AI & Error Handling**:
   - Handle missing API keys, network timeouts, and rate limits (`429`) gracefully with friendly user messages—never crash with a raw traceback.
   - Never execute arbitrary code from LLM outputs. Only run the single predefined Python tool function (`analyze_traffic_and_navigate`) with validated arguments.