# ROUTEWISE – Incremental Build Prompts (`BUILD_PROMPTS.md`)

Use these **19 prompts** one at a time with your coding agent. Each prompt builds **one small feature** that can be coded, run, and tested in **under 30 minutes**.

> **How to use this guide:**
> - Always copy and paste **one prompt at a time**.
> - Wait for the agent's plan and reply **`yes`** before it edits files.
> - Test the feature and make the Git commit before moving to the next prompt.
> - **Falling behind?** Prioritize prompts marked **`[MVP]`** first so the working app is ready and deployed by **Day 5**.
> - *Timeline note:* Prompts 8–10 build RAG & the 5 evaluation tests (Day 3 milestone), while Prompts 6–7 build SQLite & history persistence (Day 4 milestone). You may run them in exact numbered order (1 → 19) or run 8–10 right after 5 on Day 3.

---

### Prompt 1 – Project Setup, Gitignore, and Initial README   (Day 2, owner: Team Lead (Testing) & Frontend & Documentation) **[MVP]**
Goal: Create the clean starter repository structure with `requirements.txt`, `.gitignore`, `.env.example`, and an initial `README.md` describing ROUTEWISE and how to set up a Python 3.11+ virtual environment.
Files: `requirements.txt`, `.gitignore`, `.env.example`, `README.md`
Rules: follow AGENTS.md; no new packages unless listed (`streamlit`, `openai`, `python-dotenv`, `fastapi`, `uvicorn`, `pydantic`); keep code simple; never include real API keys
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Running `python -m venv .venv` and `pip install -r requirements.txt` succeeds cleanly, `git status` shows `.env` is ignored if created locally, and `README.md` explains how to run the project.
Commit message: "chore: initialize routewise repo structure, dependencies, and readme"

---

### Prompt 2 – AI Client Check Using Gemini OpenAI-Compatible Endpoint (`ai.py`)   (Day 2, owner: AI/Prompt Engineer) **[MVP]**
Goal: Create `ai.py` using the `openai` Python SDK pointed at the Google Gemini OpenAI-compatible base URL (`https://generativelanguage.googleapis.com/v1beta/openai/`) with the key loaded from `.env`, plus a `if __name__ == "__main__":` CLI check that prints one AI reply.
Files: `ai.py`
Rules: follow AGENTS.md; no new packages unless listed; keep code simple; read `GEMINI_API_KEY` from `.env` via `python-dotenv`
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Copy `.env.example` to `.env`, add your real Gemini key locally, run `python ai.py`, and see a clean transit greeting from Gemini printed in the terminal without any API key printed.
Commit message: "feat(ai): add gemini openai-compatible client and cli smoke check"

---

### Prompt 3 – Add Full System Prompt and Guardrails to `ai.py`   (Day 2, owner: AI/Prompt Engineer) **[MVP]**
Goal: Add the full `SYSTEM_PROMPT` constant from `docs/SRS.md` Section 5.1 into `ai.py` (strict city-transit grounding, off-topic refusal, traffic safety, privacy, and prompt-injection defense) and set `temperature=0.2` in a reusable `ask_ai(user_message, context="", history=None)` helper.
Files: `ai.py`
Rules: follow AGENTS.md; no new packages unless listed; keep code simple
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Run `python ai.py` with an off-topic question (e.g., `"Write a Python sorting algorithm"`) and verify it politely refuses using the ROUTEWISE refusal message.
Commit message: "feat(ai): add grounded system prompt and safety guardrails"

---

### Prompt 4 – Starter Streamlit Web Page (`app.py`)   (Day 2, owner: Frontend & Documentation) **[MVP]**
Goal: Build a minimal Streamlit app in `app.py` with the title **"ROUTEWISE – Find the Smarter Way Across the City"**, a simple route preference selector (`Fastest`, `Cheapest`, `Fewest Transfers`), and a basic chat box connected to `ask_ai()` in `ai.py` so Day 2 ends with a working browser preview pushed to GitHub.
Files: `app.py`
Rules: follow AGENTS.md; no new packages unless listed; keep code simple; do not put OpenAI client logic directly in `app.py`
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Run `streamlit run app.py`, open the browser URL, type a greeting in the chat box, and see the AI assistant reply inside the page.
Commit message: "feat(ui): create starter streamlit app connected to ai assistant"

---

### Prompt 5 – Deterministic 3-Route Comparison Engine (`backend.py`)   (Day 3, owner: Backend & Database) **[MVP]**
Goal: Create `backend.py` with sample route data for the 3-route demo journey (*Central Station → Tech Park*) and a `compare_routes(origin, destination, priority)` function that ranks routes deterministically by `fastest`, `cheapest`, or `fewest_transfers` and returns a plain-English recommendation reason.
Files: `backend.py`
Rules: follow AGENTS.md; no new packages unless listed; keep code simple
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Run a short Python one-liner calling `compare_routes("Central Station", "Tech Park", priority)` for all 3 priorities and confirm 3 different winners (`Metro + Shuttle` for fastest, `City Bus + Shuttle` for cheapest, `Express Bus B-101` for fewest transfers).
Commit message: "feat(backend): implement deterministic 3-route comparison engine"

---

### Prompt 6 – SQLite Database Tables and Seed Data (`db.py`)   (Day 3, owner: Backend & Database) **[MVP]**
Goal: Create `db.py` with `init_db()` and `seed_routes()` to create the 4 tables (`routes`, `route_comparisons`, `chat_history`, `tool_logs`) defined in `docs/SRS.md` Section 8, and populate sample city routes (including the 3 demo routes plus 3 extra sample routes) using parameterised `?` SQL queries.
Files: `db.py`
Rules: follow AGENTS.md; no new packages unless listed; keep code simple; use `?` placeholders for every SQL query
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Run `python db.py`, verify `routewise.db` is created, and see a printed count showing at least 6 sample routes loaded without duplicate inserts on a second run.
Commit message: "feat(db): create sqlite schema and idempotent sample route seeding"

---

### Prompt 7 – Save Comparisons and Chat History to SQLite   (Day 4, owner: Backend & Database & Frontend & Documentation) **[MVP]**
Goal: Add parameterised insert and fetch helpers in `db.py` (`save_comparison`, `get_recent_comparisons`, `save_chat_message`, `get_chat_history`), connect `backend.py` to read routes from SQLite instead of a hardcoded list, and update `app.py` so route comparisons and chat messages persist across browser reloads.
Files: `db.py`, `backend.py`, `app.py`
Rules: follow AGENTS.md; no new packages unless listed; keep code simple; parameterised `?` SQL only
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Run `streamlit run app.py`, compare routes once and send 2 chat messages, refresh the browser page (`F5`), and confirm both the chat history and comparison log still appear.
Commit message: "feat(db): persist route comparisons and chat history in sqlite"

---

### Prompt 8 – Create 6 Sample City Knowledge Documents (`data/docs/`)   (Day 3, owner: AI/Prompt Engineer & Frontend & Documentation) **[MVP]**
Goal: Author the 6 clean, plain-text sample knowledge documents in `data/docs/` covering city road maps, public transport guides, bus/metro routes, traffic rules, travel fare details, and tourist destination guides with consistent fictional route names, fares (INR), and safety rules.
Files: `data/docs/city_road_map.txt`, `data/docs/public_transport_guide.txt`, `data/docs/bus_metro_routes.txt`, `data/docs/traffic_rules.txt`, `data/docs/travel_fare_details.txt`, `data/docs/tourist_destination_guide.txt`
Rules: follow AGENTS.md; sample/public data only (no real personal data); keep facts consistent with the routes seeded in `db.py`
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Verify all 6 `.txt` files exist under `data/docs/`, each is non-empty (about 150–400 words), and facts match the sample routes in `db.py`.
Commit message: "docs(rag): add six sample city transit and tourist guide documents"

---

### Prompt 9 – Local Document Chunking & Keyword RAG Search (`backend.py` & `ai.py`)   (Day 3, owner: AI/Prompt Engineer) **[MVP]**
Goal: Add pure-Python document loading, 120-word overlapping chunking (25-word overlap), and keyword/term-frequency scoring (`retrieve_relevant_chunks(query, top_k=3)`) in `backend.py`, then create `answer_question(session_id, question)` that injects the top-3 chunks into `ask_ai()` and saves the turn to SQLite.
Files: `backend.py`, `ai.py`
Rules: follow AGENTS.md; no new packages unless listed (use Python standard library only); keep code simple
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Ask `"What is the student fare for Campus Shuttle CS-1?"` via Python CLI and confirm the answer quotes `INR 10` and cites `[travel_fare_details.txt]`.
Commit message: "feat(rag): add pure-python chunking and keyword retrieval pipeline"

---

### Prompt 10 – Automated 5 AI Evaluation Questions (`tests/test_eval.py`)   (Day 3, owner: Team Lead (Testing)) **[MVP]**
Goal: Create `tests/test_eval.py` to test the route comparison logic and run the 5 required AI evaluation cases from `docs/SRS.md` Section 11 (2 answered from docs, 1 off-topic refusal, 1 prompt-injection refusal, and 1 placeholder/readiness check for tool calling once Prompt 12 is built).
Files: `tests/test_eval.py`
Rules: follow AGENTS.md; no new packages unless listed (use built-in assertions or `unittest`); keep code simple
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Run `python tests/test_eval.py` and see PASS printed for deterministic comparison and the first 4 AI eval checks (doc Q1, doc Q2, off-topic refusal, prompt injection defense).
Commit message: "test(eval): add automated route and ai evaluation test script"

---

### Prompt 11 – Sample Traffic Feed & `analyze_traffic_and_navigate` Tool (`backend.py`)   (Day 5, owner: Backend & Database) **[MVP]**
Goal: Create `data/traffic_status.json` with sample corridor congestion levels (`LOW`, `MODERATE`, `HIGH`, `BLOCKED`) and safety notes, and write `analyze_traffic_and_navigate(origin, destination, priority="fastest")` in `backend.py` to pick the fastest safe route, log the call to `tool_logs`, and return turn-by-turn steps.
Files: `data/traffic_status.json`, `backend.py`, `db.py`
Rules: follow AGENTS.md; no new packages unless listed; keep code simple; use `?` placeholders when logging to `tool_logs`
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Call `analyze_traffic_and_navigate("Central Station", "Tech Park")` from Python and confirm it avoids the congested `HIGH` Ring Road corridor, picks the safest fastest route, returns numbered turn-by-turn steps, and writes 1 row to `tool_logs`.
Commit message: "feat(tool): implement analyze_traffic_and_navigate function and traffic feed"

---

### Prompt 12 – Connect AI Agent Tool-Calling Loop (`ai.py` & `app.py`)   (Day 5, owner: AI/Prompt Engineer) **[MVP]**
Goal: Register the JSON schema for `analyze_traffic_and_navigate` in `ai.py` using OpenAI-compatible `tools=...`, handle the tool-call response by executing `backend.analyze_traffic_and_navigate(...)` and sending the tool result back to Gemini for the final answer, and display a `Tool Used` badge in `app.py` and pass `TC-05` in `tests/test_eval.py`.
Files: `ai.py`, `backend.py`, `app.py`, `tests/test_eval.py`
Rules: follow AGENTS.md; no new packages unless listed; keep code simple; only execute the single registered tool function
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Run `python tests/test_eval.py` (all 5 AI eval questions pass!) and ask in Streamlit: *"Analyze real-time traffic from Central Station to Tech Park and give me turn-by-turn navigation."*
Commit message: "feat(agent): enable gemini tool calling for traffic-aware navigation"

---

### Prompt 13 – FastAPI REST Endpoints Reusing `backend.py` (`api.py`)   (Day 5, owner: Backend & Database) **[MVP]**
Goal: Create `api.py` with FastAPI and Pydantic models exposing `GET /health`, `POST /routes/compare`, `POST /chat`, and `GET /history`, reusing functions from `backend.py` and `db.py` with clean HTTP status codes (`200`, `404`, `422`, `503`).
Files: `api.py`
Rules: follow AGENTS.md; no new packages unless listed; keep code simple; do not duplicate SQL or AI logic inside `api.py`
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Run `uvicorn api:app --reload`, open `http://127.0.0.1:8000/docs`, and test `GET /health`, `POST /routes/compare`, `POST /chat`, and `GET /history` in Swagger UI.
Commit message: "feat(api): add fastapi rest endpoints reusing backend logic"

---

### Prompt 14 – Graceful Error Handling for Missing Keys, Timeouts, and Rate Limits   (Day 5, owner: Team Lead (Testing)) **[MVP]**
Goal: Harden `ai.py`, `app.py`, and `api.py` so missing/invalid `GEMINI_API_KEY`, `RateLimitError (429)`, network timeouts, or missing route pairs never crash the app or leak stack traces/secrets, while keeping the 3-route comparator 100% functional offline.
Files: `ai.py`, `app.py`, `api.py`
Rules: follow AGENTS.md; no new packages unless listed; keep code simple; never print or expose API keys in error messages
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Temporarily set `GEMINI_API_KEY=invalid` in `.env`, verify Streamlit shows a friendly warning banner while Route Comparator still works, and verify `POST /chat` returns HTTP `503` JSON. Restore your valid key afterward.
Commit message: "fix(reliability): handle missing keys, rate limits, and api errors gracefully"

---

### Prompt 15 – Streamlit UI Polish: Multi-Tab Layout, Charts, History & Docs Explorer   (Day 5, owner: Frontend & Documentation) **[Post-MVP]**
Goal: Organize `app.py` into 4 clean tabs (`Route Comparator`, `AI Transit Assistant`, `History & Tool Logs`, `City Guides`), add a visual Recommended Route highlight card and simple `st.bar_chart` comparing time & cost, add starter quick-question buttons, and add a Streamlit Secrets fallback for cloud deployment.
Files: `app.py`
Rules: follow AGENTS.md; no new packages unless listed; keep code simple
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Run `streamlit run app.py`, verify all 4 tabs render cleanly, test quick-question buttons, check the bar chart, and confirm `History & Tool Logs` displays saved SQLite records.
Commit message: "style(ui): polish multi-tab layout, route chart, and docs explorer"

---

### Prompt 16 – Update `README.md` with Screenshots, API Examples, and Architecture   (Day 5, owner: Frontend & Documentation) **[Post-MVP]**
Goal: Capture screenshots of the working Route Comparator, AI Chat with Tool Output, and FastAPI Swagger `/docs`, save them under `docs/screenshots/`, and update `README.md` with project overview, setup steps, architecture summary, team roles, and screenshots.
Files: `README.md`, `docs/screenshots/` (images added manually by user)
Rules: follow AGENTS.md; no secrets in screenshots or README
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Preview `README.md` on GitHub or VS Code Markdown Preview and confirm all screenshot links render and setup commands work from a fresh clone.
Commit message: "docs(readme): add architecture overview, usage guide, and app screenshots"

---

### Prompt 17 – Deploy to Streamlit Community Cloud   (Day 5, owner: Team Lead (Testing)) **[MVP]**
Goal: Verify `requirements.txt` and `app.py` cloud readiness (auto `init_db()` on startup and `st.secrets` fallback for `GEMINI_API_KEY`), push the feature-frozen `main` branch to GitHub, and guide the team step-by-step to deploy on Streamlit Community Cloud and test the live public URL.
Files: `ai.py`, `app.py`, `requirements.txt` (only if minor cloud-compatibility fix is needed)
Rules: follow AGENTS.md; never commit `.env` or `routewise.db`
First: explain your plan and wait for my "yes"
After: explain every change line by line, and tell me exactly how to test it
Test: Open the deployed `https://*.streamlit.app` URL in an incognito browser, run the 3-route comparison demo, and ask the AI one RAG question and one traffic-navigation question.
Commit message: "chore(deploy): verify streamlit community cloud compatibility and freeze features"

---

### Prompt 18 – Final Security & Code Quality Audit   (Day 5, owner: Team Lead (Testing) & Backend & Database) **[MVP]**
Goal: Perform a full security and readability audit across all Python files (`app.py`, `api.py`, `backend.py`, `db.py`, `ai.py`, `tests/test_eval.py`): check for hardcoded secrets, unsafe string-concatenated SQL, missing error handling, unused imports, or overly complex code.
Files: `app.py`, `api.py`, `backend.py`, `db.py`, `ai.py` (only small fixes if issues are found)
Rules: follow AGENTS.md; change nothing unrelated; do not add features (features are frozen)
First: explain your plan and wait for my "yes"
After: explain every finding and fix line by line, and tell me exactly how to test it
Test: Run a secret/SQL scan command, run `python tests/test_eval.py`, and confirm every file passes with zero hardcoded keys and 100% parameterised `?` SQL.
Commit message: "chore(audit): complete security, sql safety, and readability review"

---

### Prompt 19 – Day 6 Demo Script & Student Code-Explanation Guide (`docs/DEMO_SCRIPT.md`)   (Day 6, owner: All Team Members) **[MVP]**
Goal: Create `docs/DEMO_SCRIPT.md` with a timed 5-minute live demo flow (3-route comparison demo, RAG doc answer, refusal/injection safety demo, live traffic navigation tool call, FastAPI Swagger check) plus a clear file-by-file talking guide so each of the 4 team members can confidently explain their code during the Day 6 quiz and evaluation.
Files: `docs/DEMO_SCRIPT.md`
Rules: follow AGENTS.md; no application code changes
First: explain your plan and wait for my "yes"
After: explain every section clearly and suggest how to rehearse it in 15 minutes
Test: Each team member reads their assigned section of `docs/DEMO_SCRIPT.md` alongside their source file and completes one dry-run demo in under 5 minutes.
Commit message: "docs(demo): add day 6 live demo script and team code walkthrough"