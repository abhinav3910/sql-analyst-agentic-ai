"""FastAPI entrypoint serving the single-screen UI and SQL Analyst API."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from app.config import get_mode_profiles, settings
from app.db_manager import DatabaseManager
from app.graph import SQLAnalystEngine
from app.history_store import HistoryStore
from app.learning_store import LearningStore
from app.llm import check_ollama_health, get_role_descriptions
from app.models import (
    AskRequest,
    AskResponse,
    ConnectRequest,
    FeedbackRequest,
    RuleRequest,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(
    title="Agentic AI SQL Analyst v1",
    description="Multi-mode LangGraph SQL Analyst (Mode A Local Ollama, Mode B Cloud Zero-Row, Mode C Cloud Full Insights)",
    version="1.0.0",
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

db_manager = DatabaseManager()
learning_store = LearningStore()
history_store = HistoryStore()
analyst_engine = SQLAnalystEngine(
    db_manager=db_manager,
    store=learning_store,
    history_store=history_store,
)


@app.get("/", response_class=HTMLResponse)
def serve_ui() -> FileResponse:
    """Serve the lightweight zero-build single-screen web UI."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health() -> dict[str, Any]:
    """Return service health, active DB status, cloud key status, and Ollama reachability."""
    return {
        "status": "ok",
        "database": db_manager.get_status(),
        "cloud_provider": settings.cloud_provider,
        "gemini_configured": bool(settings.gemini_api_key),
        "openai_configured": bool(settings.openai_api_key),
        "ollama": check_ollama_health(),
    }


@app.get("/api/config")
def get_config() -> dict[str, Any]:
    """Expose Mode A / B / C contracts, model roles, and default guardrails."""
    return {
        "default_mode": settings.default_mode,
        "cloud_provider": settings.cloud_provider,
        "modes": get_mode_profiles(settings.cloud_provider),
        "modes_by_provider": {
            "gemini": get_mode_profiles("gemini"),
            "openai": get_mode_profiles("openai"),
        },
        "model_roles": get_role_descriptions(settings.cloud_provider),
        "blocked_columns": sorted(settings.blocked_columns_set()),
        "limits": {
            "max_sql_retries": settings.max_sql_retries,
            "query_timeout_seconds": settings.query_timeout_seconds,
            "max_rows_ui": settings.max_rows_ui,
            "max_rows_llm": settings.max_rows_llm,
        },
    }


@app.get("/api/schema")
def get_schema() -> dict[str, Any]:
    """Return active database tables and hidden PII column counts."""
    return db_manager.get_status()


@app.post("/api/connect")
def connect_database(req: ConnectRequest) -> dict[str, Any]:
    """Connect to a SQLite, PostgreSQL, or MySQL database URL."""
    try:
        return db_manager.connect_url(req.database_url)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to connect: {exc}") from exc


@app.post("/api/connect-demo")
def connect_demo_database() -> dict[str, Any]:
    """Reconnect to the built-in retail_demo.db sample database."""
    return db_manager.connect_url(
        settings.resolve_database_url(),
        label="Demo Retail DB (retail_demo.db)",
    )


@app.post("/api/upload")
async def upload_tabular_file(file: UploadFile = File(...)) -> dict[str, Any]:
    """Upload a CSV or Excel file and load it into DuckDB for instant SQL analytics."""
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing filename.")
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    try:
        return db_manager.load_tabular_bytes(file.filename, content)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/ask", response_model=AskResponse)
def ask_analyst(req: AskRequest) -> AskResponse:
    """Run the LangGraph Agentic SQL Analyst on a natural-language question."""
    result = analyst_engine.run_question(
        question=req.question,
        mode=req.mode,
        session_id=req.session_id,
        model_override=req.model_override,
        blocked_columns=req.blocked_columns,
        cloud_provider=req.cloud_provider,
    )
    return AskResponse(**result)


@app.post("/api/feedback")
def submit_feedback(req: FeedbackRequest) -> dict[str, Any]:
    """Record user verification/upvote so the agent improves its future SQL accuracy."""
    fingerprint = req.schema_fingerprint or db_manager.get_schema_fingerprint()
    if req.helpful and req.sql_query.strip():
        learning_store.save_verified_query(
            schema_fingerprint=fingerprint,
            question=req.question,
            sql_query=req.sql_query,
            chart_type=req.chart_type,
            x_col=req.x_col,
            y_col=req.y_col,
            source="user_upvoted",
            upvote=True,
        )
    if req.note and req.note.strip():
        learning_store.add_rule(req.note.strip(), category="learned_feedback")
    return {"status": "saved", "schema_fingerprint": fingerprint}


@app.get("/api/knowledge")
def get_knowledge() -> dict[str, Any]:
    """Inspect business rules, verified learned queries, and self-correction lessons."""
    fingerprint = db_manager.get_schema_fingerprint()
    return learning_store.get_knowledge_summary(fingerprint)


@app.post("/api/rules")
def add_rule(req: RuleRequest) -> dict[str, Any]:
    """Add a persistent business rule or data dictionary note."""
    return learning_store.add_rule(req.rule_text, category=req.category)


@app.delete("/api/rules/{rule_id}")
def delete_rule(rule_id: int) -> dict[str, str]:
    """Delete a business rule by ID."""
    learning_store.delete_rule(rule_id)
    return {"status": "deleted"}


@app.get("/api/audit")
def get_audit_logs(limit: int = 25) -> dict[str, Any]:
    """Return recent SQL query audit logs."""
    return {"logs": learning_store.list_audit_logs(limit=limit)}


@app.get("/api/history")
def list_history_sessions() -> dict[str, Any]:
    """List saved chat session JSON files from data/history/."""
    return {"sessions": history_store.list_sessions()}


@app.get("/api/history/{session_id}")
def get_history_session(session_id: str) -> dict[str, Any]:
    """Load one saved session JSON file with all turns and chart/table payloads."""
    session = history_store.load_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session history not found.")
    return session


@app.delete("/api/history/{session_id}")
def delete_history_session(session_id: str) -> dict[str, str]:
    """Delete a saved session JSON file."""
    if not history_store.delete_session(session_id):
        raise HTTPException(status_code=404, detail="Session history not found.")
    return {"status": "deleted"}
