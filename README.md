# ROUTEWISE – Find the Smarter Way Across the City

ROUTEWISE is an educational city-transit assistant built with Python. It compares fictional sample routes by travel time, fare, and transfers; answers transit questions using local guide documents; and can provide traffic-aware navigation from a sample traffic feed.

The route, fare, and traffic information is workshop sample data. It is not a live transit or traffic service.

## Features

- Compare sample routes by fastest, cheapest, or fewest transfers.
- Ask transit questions grounded in six local city-guide documents.
- Request traffic-aware navigation through the registered AI tool.
- Save route comparisons, chat messages, and tool executions in SQLite.
- Use the FastAPI endpoints to check service health, compare routes, chat, and review history.
- Continue comparing routes when the Gemini AI service is unavailable.

## Screenshots

Screenshot images are supplied manually. Add the files below under `docs/screenshots/`; the Markdown image links will render when those files are present. Do not include API keys, personal information, or other private data in screenshots.

### Route Comparator

![ROUTEWISE route comparator](docs/screenshots/route-comparator.png)

### AI Chat with Tool Output

![ROUTEWISE AI chat with navigation tool output](docs/screenshots/ai-chat-tool-output.png)

### FastAPI Swagger

![ROUTEWISE FastAPI Swagger documentation](docs/screenshots/fastapi-swagger.png)

## Requirements

- Python 3.11 or newer
- A Gemini API key for AI chat and navigation (route comparison works without it)

## Set up on Windows

Open PowerShell in the cloned project folder:

```powershell
python --version
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` and set `GEMINI_API_KEY` to your own key. Keep `.env` private; it is ignored by Git. The committed `.env.example` contains only a placeholder.

If PowerShell blocks virtual-environment activation, use the environment's Python directly instead:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py
```

## Run the application

Start the Streamlit app from the project folder:

```powershell
python -m streamlit run app.py
```

Open the local URL printed by Streamlit. The interface contains Route Comparator, AI Transit Assistant, History & Tool Logs, and City Guides tabs.

To run the REST API, open another terminal in the project folder:

```powershell
python -m uvicorn api:app --reload
```

Visit [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) to try the endpoints interactively. The API also serves [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health).

For Streamlit-hosted deployments, configure `GEMINI_API_KEY` in the hosting platform's Streamlit Secrets settings. The app uses that value when an environment variable is not set. Never put a real key in this README or commit it to source control.

## API examples

All examples below use PowerShell and assume the API is running at `http://127.0.0.1:8000`.

Check the API and SQLite route data:

```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8000/health"
```

Compare routes:

```powershell
$body = @{
    origin = "Central Station"
    destination = "Tech Park"
    priority = "cheapest"
} | ConvertTo-Json

Invoke-RestMethod `
    -Uri "http://127.0.0.1:8000/routes/compare" `
    -Method Post `
    -ContentType "application/json" `
    -Body $body
```

Ask a grounded chat question:

```powershell
$body = @{
    session_id = "api-demo-1"
    message = "What is the student fare for Campus Shuttle CS-1?"
} | ConvertTo-Json

Invoke-RestMethod `
    -Uri "http://127.0.0.1:8000/chat" `
    -Method Post `
    -ContentType "application/json" `
    -Body $body
```

Read recent comparisons and chat turns:

```powershell
Invoke-RestMethod `
    -Uri "http://127.0.0.1:8000/history?session_id=api-demo-1&limit=10"
```

The API returns `404` when a route pair is not available, `422` for invalid request data, and `503` when the AI or a supporting service is unavailable. A missing AI key does not prevent route comparisons.

## Architecture

```text
Browser
  ├── app.py (Streamlit tabs and user interaction)
  └── api.py (FastAPI endpoints and request validation)
          │
          ▼
backend.py (route ranking, document retrieval, chat and navigation orchestration)
  ├── ai.py (Gemini client, grounding prompt, and the navigation tool loop)
  ├── db.py (SQLite schema, sample data, and parameterized database helpers)
  └── data/
      ├── docs/ (six local transit and city-guide documents)
      └── traffic_status.json (fictional corridor status and safety notes)
```

The route comparator and route-comparison API call deterministic backend logic and do not require Gemini. AI chat needs `GEMINI_API_KEY`. Its retrieved answers use the local text documents, while navigation uses the sample traffic feed and records tool calls in SQLite.

The History tab displays saved comparisons and chat messages. Tool calls are saved in SQLite; listing those tool-log rows in the Streamlit tab requires a database read helper that is not currently part of the app interface.

## Team roles

- **Team Lead / Testing:** coordinate integration and run evaluation and smoke tests.
- **AI / Prompt Engineering:** maintain the Gemini client, grounded system prompt, document retrieval, and tool-calling workflow.
- **Backend / Database:** maintain deterministic route comparison, traffic navigation, SQLite schema, and persistence helpers.
- **Frontend / Documentation:** maintain the Streamlit interface, user guide, API usage examples, and screenshots.

## Tests

Run the offline route, document retrieval, guardrail, and mocked tool-call checks from the project folder:

```powershell
python tests\test_eval.py
```

The AI evaluation script does not make live Gemini requests. To test chat in the running app or API, configure a valid key in `.env` or Streamlit Secrets.
