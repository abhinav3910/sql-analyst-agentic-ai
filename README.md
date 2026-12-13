# Agentic AI SQL Analyst v1

A plug-and-play, single-screen **LangGraph Agentic AI SQL Analyst** that runs anywhere (`uvicorn` on Windows/Linux or Docker) with zero coding required by end users.

---

## Model Roles

| Role | Purpose | Mode A (Local Ollama) | Mode B (Cloud Zero-Row) | Mode C (Cloud Insights) |
| :--- | :--- | :--- | :--- | :--- |
| **Schema Router** | Picks 1–6 relevant tables when DB has >6 tables | `qwen2.5:7b` | `gemini-2.5-flash` | `gemini-2.5-flash` |
| **SQL Architect** | Writes read-only `SELECT` SQL, detects ambiguity, selects chart type/axes, self-corrects errors | `qwen2.5-coder:7b` | `gemini-2.5-flash` (fallback: `gemini-2.5-pro`) | `gemini-2.5-flash` (fallback: `gemini-2.5-pro`) |
| **Insights Analyst** | Writes plain-English summary + key findings from capped non-PII rows | `qwen2.5:7b` | **Disabled** (rows stay 100% local) | `gemini-2.5-flash` |

---

## Privacy Modes (Config-Driven)

* **Mode A (`local`):** Uses local **Ollama** (`qwen2.5-coder:7b` / `qwen2.5:7b`). 100% offline; zero data leaves your machine.
* **Mode B (`schema_only`):** Uses **Gemini**. Gemini receives **only** table/column schema (PII hidden), business rules, and sanitized syntax errors on retry. **Zero database rows ever leave your server** — FastAPI returns KPIs, table, and chart directly to the browser.
* **Mode C (`summary_guarded`):** Uses **Gemini** with PII columns blocked and result rows capped (`MAX_ROWS_LLM=50`) so Gemini can write executive summaries safely.

---

## Run Without Docker (`uvicorn`)

From `sql-analyst/`:
```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000
```
Open: `http://localhost:8000`

*(If using the workspace virtual environment from the parent folder on Windows:)*
```powershell
.\venv\Scripts\python.exe -m uvicorn --app-dir sql-analyst app.main:app --host 0.0.0.0 --port 8000
```

## Run With Docker

```bash
cd sql-analyst
docker compose up --build
```

## Optional: Setup Mode A (Local Ollama)

1. Install Ollama from https://ollama.com
2. Pull the SQL + chat models:
   ```bash
   ollama pull qwen2.5-coder:7b
   ollama pull qwen2.5:7b
   ```
3. Switch the dropdown in the UI to **Mode A — 100% Private Local (Ollama Offline)**.

## Run Tests

```powershell
.\venv\Scripts\python.exe -m pytest sql-analyst/tests -v
```
