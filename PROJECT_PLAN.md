# Agentic AI SQL Analyst (v1) — Complete Project Plan

> **Goal:** Build a plug-and-play, single-screen AI Data & SQL Analyst that any user (technical or non-technical) can run anywhere (**Windows, Linux server, or Docker container**) with zero coding — just connect a database or upload CSV/Excel, ask questions in plain English, and get verified SQL, tables, charts, CSV exports, and insights.

---

## 1. What Is This Project? (In Simple Words)

Most business teams have data sitting in databases (PostgreSQL, MySQL, SQLite) or large spreadsheets (CSV/Excel), while managers, founders, sales, and operations staff do not know how to write SQL. Static dashboards (like Power BI or Metabase) only answer pre-built questions.

**SQL Analyst v1** solves this with a single web screen:
1. **Connect data:** Paste a read-only database connection URL *or* upload CSV/Excel files.
2. **Ask in plain English:** Example — *"Show monthly revenue by region for 2026 and highlight the top 3 drops."*
3. **Get trustworthy results:**
   * Plain-English answer / key metrics
   * Interactive **Table** + automatic **Chart** (Bar / Line / Pie)
   * **Download CSV** button
   * Expandable **"View SQL Query"** box (so anyone can check the exact SQL and trust the numbers)

### Why Is This a True "Agentic AI" Project?
A normal chatbot just guesses an answer from memory in one step. An **Agentic AI** system:
1. **Reasons:** Looks at the question and decides which database tables to inspect.
2. **Acts:** Writes a SQL query and runs it on the real database.
3. **Observes:** Sees what the database returns — **including SQL errors or empty results**.
4. **Self-Corrects in a Loop:** If a column name was wrong or a query failed, it reads the error, fixes its own SQL, and tries again automatically before answering.

---

## 2. Why Would People Use This Instead of ChatGPT.com or Gemini.com?

If someone only wants quick stats on a small, non-sensitive Excel file, ChatGPT.com or Gemini.com already does that well. This solution is built for **5 real-world needs where public web chats fail**:

1. **Live Company Databases (No Manual Exporting):**
   Real business data lives in live PostgreSQL, MySQL, or SQL Server databases with 30–200 tables and millions of rows changing every second. Nobody can export 50 tables to Excel every hour and upload them to ChatGPT.com. This app queries the live database directly (read-only).
2. **Data Privacy & Compliance:**
   Companies (finance, healthcare, HR, SaaS, e-commerce) usually forbid employees from uploading customer names, emails, salaries, or invoices to `chatgpt.com` or `gemini.com`. This tool lets you **block sensitive columns**, run **Schema-Only Cloud Mode** (rows never sent to the LLM), or run **100% offline with Ollama**.
3. **Company Business Rules ("Consistent Truth"):**
   Public AI doesn't know that in *your* database `status = 4` means refunded, `is_test = 1` must be excluded, or `amount` is stored in paise/cents. Here you save a **Business Rules / Data Dictionary** once, so everyone gets consistent, accurate numbers.
4. **Scale & Exact Math:**
   Web chat uploads choke on big files (hundreds of MBs / millions of rows) or complex 5-table joins. Running real SQL in PostgreSQL/MySQL/DuckDB processes large data quickly with exact math.
5. **Team Access, Auditing & Reusability:**
   Runs on a shared internal URL (`http://your-server:8000`) for the whole team, logs every SQL query executed for auditing, and can later power Slack/Teams bots or scheduled reports.

---

## 3. Real-World Scenarios Where Teams Use This

* **Founders, Sales & Ops (Self-Service Reporting):** *"Give me customers who spent > \$5,000 last quarter but haven't ordered in 60 days"* → instant table + CSV export without waiting 2 days for a developer.
* **Startups & Small Businesses Without a Data Team:** Point one lightweight container at a read-replica database and give the whole team instant analytics without paying for expensive BI tools.
* **Customer Support & Finance Anomaly Checks:** *"Find orders where payment succeeded twice"* or *"Compare refund spikes by vendor"* without building custom admin screens.
* **Developers & QA Engineers:** Quickly explore unfamiliar legacy databases with 80+ tables, discover joins, and debug data issues.
* **Heavy CSV / Excel Analysis:** Analyze 200,000+ row CSVs that lag in Excel, using fast SQL via DuckDB.

---

## 4. The 3 Privacy & AI Modes (Config-Driven Switching)

Instead of building three separate apps, **one codebase** switches cleanly between **Mode A, Mode B, and Mode C** using two settings (in `.env` or the UI):
* `LLM_PROVIDER`: `ollama` | `gemini` *(or `openai`)*
* `PRIVACY_MODE`: `local` | `schema_only` | `summary_guarded`

| Feature | Mode A: 100% Private Local | Mode B: Cloud Zero-Row | Mode C: Cloud Full Insights |
| :--- | :--- | :--- | :--- |
| **LLM Provider** | **Ollama** (runs on your laptop/server) | **Gemini** (or OpenAI) | **Gemini** (or OpenAI) |
| **Internet / API Key** | Not required (100% offline) | API Key required | API Key required |
| **What the LLM sees** | Question + Schema + Results (all stays local) | **Question + Table Schema ONLY** | Question + Schema + **Non-PII capped results** |
| **Who sends rows to UI?** | Local LLM summarizes + UI shows Table/Chart | **Python sends Table/Chart directly to UI** (rows NEVER sent to Gemini!) | Cloud LLM writes summary + UI shows Table/Chart |
| **Best for** | Healthcare, banking, strict offline companies | Best accuracy & speed **without exposing customer rows** | Executive summaries & narrative explanations |

### Honest Privacy Rules
* **Mode A (`local`):** Zero bytes ever leave the user's computer/server.
* **Mode B (`schema_only`):** Google/OpenAI **only** sees your table/column names, the user's question, and sanitized SQL syntax errors (if a retry happens). Actual customer rows and revenue numbers stay inside your backend.
* **Mode C (`summary_guarded`):** Sensitive PII columns (`email`, `phone`, `password`, `salary`, `ssn`, `card_number`, etc.) are blocked at the tool layer so they can never be queried or sent to the LLM, and rows sent for summarization are capped (e.g., max 50 aggregated rows).

---

## 5. Recommended AI Models

### Cloud Models (Modes B & C)
* **Default (Best speed, cost & huge schema context):** `gemini-2.5-flash` (or `gpt-4o-mini` / `gpt-4.1-mini`).
* **Hard / Complex Multi-Table SQL Upgrade:** `gemini-2.5-pro`, `claude-sonnet` (3.5 / 3.7 / 4), or `gpt-4o` / `gpt-4.1`.
* **Smart Hybrid Option:** Use `gemini-2.5-flash` for normal queries, and optionally switch to a stronger model only if a query fails twice.

### Local Models via Ollama (Mode A — 100% Private)
*Ollama replaces Gemini completely when running in Mode A.*
* **16 GB RAM Laptop (CPU or 6–8 GB GPU):** `qwen2.5:7b` / `qwen2.5-coder:7b` (best 7B SQL accuracy) or `llama3.1:8b`.
* **24–32 GB RAM / 12–16 GB VRAM Workstation:** `qwen2.5:14b` / `qwen2.5-coder:14b` (strong jump in multi-table joins).
* **Dedicated AI Server (24–48+ GB VRAM):** `qwen2.5:32b` / `qwen2.5-coder:32b` or `llama3.3:70b`.
* *Note:* Avoid tiny 1B–3B models (e.g., `llama3.2:3b`) for real databases — they frequently invent column names and fail on joins.

---

## 6. How It Works Under the Hood (LangGraph Architecture)

The entire agent runs as a **single LangGraph `StateGraph`** that handles all 3 modes:

```text
START
  │
  ▼
[1. list_tables]         ── Fetches table names + short descriptions (doesn't dump 100 tables at once)
  │
  ▼
[2. inspect_schema]      ── Picks only the 3–6 relevant tables, fetches columns/types/joins,
  │                         hides blocked PII columns, injects Business Rules / Data Dictionary
  ▼
[3. generate_sql]        ── LLM outputs structured Pydantic JSON:
  │                         { sql_query, needs_clarification, clarification_question,
  │                           chart_type, x_col, y_col, explanation }
  ├─ If needs_clarification == True ──► END (ask user 1 quick question instead of guessing)
  ▼
[4. validate_sql]        ── Guardrail checks: SELECT-only, no blocked columns, single statement, LIMIT cap
  ├─ Invalid (and retries < 3) ──► back to [3. generate_sql] with rule error
  ├─ Invalid (retries >= 3)    ──► END (safe error message to user)
  ▼
[5. execute_sql]         ── Runs query (read-only + timeout) on Postgres / MySQL / SQLite / DuckDB
  ├─ SQL error (and retries < 3) ──► sanitize error (no raw data in Mode B) ──► back to [3. generate_sql]
  ├─ SQL error (retries >= 3)    ──► END (report safe failure + last SQL attempted)
  ▼
  ├── If Mode B (schema_only) ──────────────► END (Python computes basic KPIs + sends Table/Chart to UI)
  │
  └── If Mode A (local) or Mode C (summary) ► [6. summarize_insights] ──► END
                                                (LLM reads capped rows & writes plain-English summary)
```

### Key Smart Design Details
1. **2-Step Schema Lookup (Solves Large Databases):**
   If a user connects a DB with 100 tables, dumping all columns breaks smaller local models and wastes cloud tokens. Step 1 shows just table names + short descriptions; Step 2 loads columns only for the relevant tables.
2. **Pydantic Structured Output for Charts:**
   Because the LLM outputs `chart_type` (`bar`, `line`, `pie`, `table`) and `x_col` / `y_col` *alongside* the SQL query in Step 3, **even Mode B (`schema_only`) automatically draws the right chart in the UI** without Gemini ever seeing the result rows!
3. **Ask Instead of Guessing:**
   If a user asks something vague like *"Show sales"*, `needs_clarification=True` lets the bot ask *"Do you mean total gross sales or net revenue excluding cancelled orders?"* instead of returning misleading numbers.
4. **Multi-Turn Memory (`thread_id`):**
   Using a LangGraph checkpointer (`MemorySaver` / SQLite checkpointer), users can ask follow-up questions in the same chat:
   * *"Show top 10 products by revenue"*
   * *"Now filter that only for last month"*
   * *"Show it as a line chart by week"*

---

## 7. Security & Reliability Guardrails (Must-Have)

1. **Read-Only Enforcement (Code + Database):**
   * Reject any query containing `INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `TRUNCATE`, `CREATE`, `REPLACE`, `GRANT`, `REVOKE`, `ATTACH`, or multiple `;` statements (using a proper SQL parser like `sqlglot` / `sqlparse`, not just naive string checks).
   * Always recommend connecting with a **read-only database user**.
2. **PII Column Blocklist:**
   * Configurable list (e.g., `password`, `password_hash`, `email`, `phone`, `ssn`, `aadhaar`, `card_number`, `token`, `secret`).
   * Blocked columns are hidden during schema inspection **and** rejected if referenced in SQL.
3. **Resource Limits:**
   * Auto-append/enforce `LIMIT` (e.g., max `500` rows returned to UI, max `50` rows sent to LLM in Modes A/C).
   * Query execution timeout (e.g., `10 seconds`) so a bad join cannot freeze a database.
   * Max retry loop cap (`max_retries = 3`) so the LLM never enters an infinite loop or burns excessive tokens.
4. **Audit Logging:**
   * Save timestamp, user/session ID, privacy mode, prompt, generated SQL, status (`success`/`blocked`/`error`), and execution time to a local log/SQLite file.

---

## 8. Single-Screen UI Design

Everything lives on **one clean web screen** (served by FastAPI, no frontend build step required using plain HTML/Tailwind/Chart.js or Plotly):

* **Left Sidebar (Setup & Controls):**
  * **Data Source:**
    * Radio toggle: `Database URL` (PostgreSQL / MySQL / SQLite) **or** `Upload CSV / Excel` (auto-loaded into DuckDB/SQLite)
    * **Test Connection** button + list of detected tables
  * **AI & Privacy Mode Selector:**
    * `Mode A — Local Private (Ollama)` + model name input (e.g., `qwen2.5:7b`)
    * `Mode B — Cloud Zero-Row (Gemini Schema-Only)`
    * `Mode C — Cloud Full Insights (Gemini + PII Guard)`
  * **Business Rules / Data Dictionary (Optional text box or YAML upload):**
    * Plain English notes like *"Exclude orders where status = 'cancelled'"*
  * **Blocked PII Columns:** Editable comma-separated list

* **Main Area (Ask & Explore):**
  * **Starter Question Chips** (auto-suggested from the connected schema, e.g., *"Show table summary"*, *"Top 10 records by amount"*)
  * **Chat Input Box** for plain-English questions & follow-ups
  * **Result Card for each answer:**
    1. Plain-English Answer / KPI Cards (Row count, Total/Avg where numeric)
    2. **Tabs:** `Chart` | `Data Table` | `SQL Query Used`
    3. **Download CSV** button

---

## 9. Project Folder Structure & Tech Stack

### Tech Stack
* **Backend & API:** `fastapi`, `uvicorn`
* **Agent Orchestration:** `langgraph`, `langchain`, `langchain-core`, `pydantic`
* **LLM Providers:** `langchain-google-genai` (Gemini), `langchain-ollama` (Ollama), optional `langchain-openai`
* **Databases & Files:** `sqlalchemy`, `duckdb` (for fast CSV/Excel SQL), `pandas` / `openpyxl` (Excel reading), `psycopg2-binary` (Postgres), `pymysql` (MySQL)
* **SQL Safety Parser:** `sqlglot` (AST-level `SELECT`-only & column validation)
* **Frontend:** Single-page HTML + Vanilla JS + Tailwind CDN + Chart.js (zero Node.js build required — keeps installation simple!)
* **Observability (Optional):** `langsmith`

### Folder Structure inside `sql-analyst/`

```text
sql-analyst/
├── PROJECT_PLAN.md          # This complete plan
├── .env.example             # Sample configuration (API keys, default mode, blocked columns)
├── requirements.txt         # Python dependencies
├── Dockerfile               # Optional container image (runs the exact same uvicorn command)
├── docker-compose.yml       # Optional 1-command start (app + optional Ollama or sample DB)
├── sample_data/             # Demo SQLite DB & sample CSV so anyone can test immediately
│   └── retail_demo.db
├── app/
│   ├── __init__.py
│   ├── main.py              # FastAPI server: serves UI + /api/connect, /api/upload, /api/ask, /api/health
│   ├── config.py            # Pydantic settings: LLM_PROVIDER, PRIVACY_MODE, BLOCKED_COLUMNS, limits
│   ├── llm.py               # Model factory: cleanly switches Gemini <-> Ollama <-> OpenAI
│   ├── db_manager.py        # Handles Postgres/MySQL/SQLite + CSV/Excel -> DuckDB, timeouts, schema lookup
│   ├── guardrails.py        # sqlglot read-only validator, PII column checker, LIMIT enforcer, error sanitizer
│   ├── models.py            # Pydantic schemas for Agent SQL output, API requests, and responses
│   ├── graph.py             # LangGraph StateGraph (all 3 modes + retry loop + memory checkpointer)
│   ├── audit.py             # Saves query audit logs (timestamp, mode, question, SQL, status)
│   └── static/
│       └── index.html       # Single-screen UI (connect data, pick mode, ask questions, view table/chart/SQL)
└── tests/
    ├── test_guardrails.py   # Tests that DROP/DELETE/UPDATE and PII columns are strictly blocked
    ├── test_modes.py        # Tests Mode A, B, C routing (ensuring Mode B never sends rows to LLM)
    └── test_sql_agent.py    # End-to-end SQL queries + self-correction tests on sample_data
```

---

## 10. How It Runs Anywhere (Zero Container Required, Container Optional)

1. **Directly with Python + `uvicorn` (Windows / Linux / Mac):**
   ```bash
   cd sql-analyst
   pip install -r requirements.txt
   uvicorn app.main:app --host 0.0.0.0 --port 8000
   ```
   Open browser at `http://localhost:8000`.

2. **With Docker (Optional for Servers / Teams):**
   ```bash
   docker compose up --build
   ```
   Runs the exact same `uvicorn` command inside an isolated container.

---

## 11. Step-by-Step Development Roadmap

### Phase 1 — Foundation & Sample Data (Day 1)
* Set up `requirements.txt`, `.env.example`, and `app/config.py`.
* Create a realistic `sample_data/retail_demo.db` (customers, products, orders, order_items, refunds — including PII columns like `email` and `phone` to test guardrails, and business rules like `status = 'cancelled'`).
* Build `app/llm.py` to switch cleanly between `gemini-2.5-flash` and Ollama (`qwen2.5:7b` / `14b`).

### Phase 2 — Database Connector & Guardrails (Day 1–2)
* Build `app/db_manager.py`:
  * Connect to SQLite / PostgreSQL / MySQL via SQLAlchemy.
  * Support uploading `.csv` / `.xlsx` files into DuckDB so they become queryable SQL tables immediately.
  * Implement 2-step schema inspection (list tables → inspect selected tables, filtering out `BLOCKED_COLUMNS`).
* Build `app/guardrails.py` using `sqlglot`:
  * Strictly allow single `SELECT` (or `WITH ... SELECT`) statements only.
  * Block any mention of `BLOCKED_COLUMNS`.
  * Enforce `LIMIT` and execution timeout.
  * Sanitize DB error strings for Mode B.
* Write unit tests in `tests/test_guardrails.py` to prove dangerous queries cannot pass.

### Phase 3 — LangGraph SQL Agent (Day 2–3)
* Define Pydantic output schema (`app/models.py`) for generated SQL, clarification flag, and chart recommendation.
* Build `app/graph.py` with `StateGraph`, nodes (`list_tables`, `inspect_schema`, `generate_sql`, `validate_sql`, `execute_sql`, `summarize_insights`), retry counter (`max_retries = 3`), conditional Mode B branch, and `MemorySaver` checkpointer for follow-up chat.
* Test all 3 modes (`local`, `schema_only`, `summary_guarded`) and self-correction on broken SQL.

### Phase 4 — FastAPI Backend & Single-Screen UI (Day 3–4)
* Build `app/main.py` endpoints (`/api/connect`, `/api/upload`, `/api/schema`, `/api/ask`, `/api/export-csv`, `/api/audit`).
* Build `app/static/index.html` single-screen interface with:
  * Connection & mode switcher sidebar
  * Business rules editor
  * Chat interface with KPI summary, Chart.js graphs, sortable table, SQL viewer, and CSV export.

### Phase 5 — Packaging, Docs & Evaluation (Day 4–5)
* Add `Dockerfile` and `docker-compose.yml`.
* Add `tests/test_modes.py` and `tests/test_sql_agent.py` (verifying Mode B sends zero result rows to the LLM).
* Optionally enable LangSmith tracing to inspect latency, token cost, and accuracy across 10+ benchmark questions.

---

## 12. Future v2 Ideas (After v1 Works Solidly)
* **User Login & Role Permissions:** Different users allowed to see different tables.
* **Slack / Microsoft Teams Bot:** Reuse `app/graph.py` directly from Slack commands.
* **Scheduled Reports:** Run saved plain-English questions daily/weekly and email/Slack summaries.
* **MCP Server Mode:** Expose the SQL Analyst as an MCP tool so other AI agents (like your *AI Engineering Teammate*) can also query telemetry/business databases safely.
