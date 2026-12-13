# Agentic AI SQL Analyst v1

A plug-and-play, single-screen **LangGraph Agentic AI SQL Analyst** that runs anywhere (`uvicorn` on Windows/Linux, Podman, or Docker) with zero coding required by end users.

Connect PostgreSQL, MySQL, SQLite, or upload CSV/Excel files — ask questions in plain English — and get verified `SELECT`-only SQL, KPI cards, interactive charts, CSV exports, and self-correcting & self-learning intelligence.

---

## Quick Start (Without Containers — Python + `uvicorn`)

### 1. Clone & install dependencies
```bash
git clone https://github.com/abhinav3910/sql-analyst-agentic-ai.git
cd sql-analyst-agentic-ai

python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# Linux / macOS:
# source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Configure `.env`
Copy `.env.example` to `.env`:
```bash
# Windows PowerShell:
Copy-Item .env.example .env
# Linux / macOS:
# cp .env.example .env
```
Open `.env` and configure your AI provider:
* **For Google Gemini (default, `CLOUD_PROVIDER=gemini`):** set `GEMINI_API_KEY=...`
* **For OpenAI (`CLOUD_PROVIDER=openai`):** set `OPENAI_API_KEY=...` (and `OPENAI_MODEL=gpt-4o-mini`)
* **For Local / Offline Ollama (Mode A):** no API key needed — see [Mode A Setup](#optional-setup-mode-a-local-ollama) below.

*(By default, `DATABASE_URL` uses the built-in `sample_data/retail_demo.db` SQLite database — zero external DB setup required to start.)*

### 3. Run the app
```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000
```
Open **`http://localhost:8000`** in your browser.

---

## Model Roles

| Role | Purpose | Mode A (Ollama) | Mode B (Cloud Zero-Row) | Mode C (Cloud Insights) |
| :--- | :--- | :--- | :--- | :--- |
| **Schema Router** | Picks 1–6 relevant tables when DB has >6 tables | `qwen2.5:7b` | `gemini-2.5-flash` / `gpt-4o-mini` | `gemini-2.5-flash` / `gpt-4o-mini` |
| **SQL Architect** | Writes read-only `SELECT` SQL, detects ambiguity, picks chart type/axes, self-corrects errors | `qwen2.5-coder:7b` | Primary (fallback: `gemini-2.5-pro` / `gpt-4o`) | Primary (fallback: `gemini-2.5-pro` / `gpt-4o`) |
| **Insights Analyst** | Writes plain-English summary & key findings from capped non-PII rows | `qwen2.5:7b` | **Disabled** (rows stay 100% local) | `gemini-2.5-flash` / `gpt-4o-mini` |

* You can switch **`CLOUD_PROVIDER`** (`gemini` ↔ `openai`) in `.env` **or** live inside the UI dropdown without restarting.
* You can also specify any model name dynamically in the UI **"Optional Model Override"** field.

---

## Privacy Modes (Config-Driven)

* **Mode A (`local`):** Uses **Ollama** (`qwen2.5-coder:7b` / `qwen2.5:7b`). 100% offline & private when running local models (also supports Ollama `:cloud` models if signed in via `ollama signin`).
* **Mode B (`schema_only`):** Uses Gemini or OpenAI. The LLM receives **only** table/column schema (PII hidden), business rules, and sanitized syntax errors on retry. **Zero database rows ever leave your server** — FastAPI returns KPIs, table, and chart directly to the browser.
* **Mode C (`summary_guarded`):** Uses Gemini or OpenAI with PII columns blocked and result rows capped (`MAX_ROWS_LLM=50`) so the LLM can write executive summaries safely.

---

## Run Complete Stack in Podman or Docker (App + PostgreSQL 16)

Make sure `.env` exists (`Copy-Item .env.example .env`) with your API key if using Mode B/C.

### Option 1: Using the included launcher script (Works with Podman or Docker, no compose plugin needed)
* **Windows (PowerShell):**
  ```powershell
  powershell -ExecutionPolicy Bypass -File scripts\run_container_app.ps1
  ```
  *(Pass `-UseHostPostgres` to connect to an existing PostgreSQL/pgAdmin on your host, or `-Down` to stop & remove containers.)*
* **Linux / macOS:**
  ```bash
  bash scripts/run_container_app.sh
  ```

### Option 2: Using Docker Compose
```bash
docker compose up --build
```
On container startup, [`scripts/container_start.py`](scripts/container_start.py) automatically waits for PostgreSQL, creates/seeds `retail_demo` if empty, and starts `uvicorn` at **`http://localhost:8000`**.

### Optional: Seed an Existing Local PostgreSQL / pgAdmin Server
```bash
python scripts/seed_postgres.py
```
Creates the `retail_demo` database if missing, creates the 5 demo tables with Primary/Foreign Keys, and populates all sample rows.

---

## Optional: Setup Mode A (Local Ollama)

1. Install Ollama from https://ollama.com
2. Pull the SQL + chat models:
   ```bash
   ollama pull qwen2.5-coder:7b
   ollama pull qwen2.5:7b
   ```
3. In the UI (`http://localhost:8000`), switch Mode to **Mode A — Private / Local (Ollama)**.

---

## Run Tests

```bash
pytest -v
```
