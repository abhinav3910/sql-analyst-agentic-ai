"""FastAPI integration tests covering UI serving, CSV upload into DuckDB, rules, feedback, and /api/ask."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app import graph as graph_module
from app.main import app
from app.models import SQLGenerationOutput


def test_ui_health_config_and_csv_upload(monkeypatch):
    client = TestClient(app)

    r_ui = client.get("/")
    assert r_ui.status_code == 200
    assert "SQL Analyst" in r_ui.text

    r_cfg = client.get("/api/config")
    assert r_cfg.status_code == 200
    cfg = r_cfg.json()
    assert set(cfg["modes"].keys()) == {"A", "B", "C"}
    assert set(cfg["model_roles"].keys()) == {"schema_router", "sql_architect", "insights_analyst"}

    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json()["database"]["table_count"] >= 5

    # Upload CSV into DuckDB
    csv_bytes = b"region,sales\nNorth,1200\nSouth,2400\n"
    r_up = client.post(
        "/api/upload",
        files={"file": ("quarterly_sales.csv", csv_bytes, "text/csv")},
    )
    assert r_up.status_code == 200
    up_data = r_up.json()
    assert up_data["dialect"] == "duckdb"
    assert "quarterly_sales" in up_data["loaded_tables"]

    # Mock LLM for /api/ask against uploaded DuckDB CSV
    monkeypatch.setattr(graph_module, "build_chat_model", lambda p, m, temperature=0.0: object())
    monkeypatch.setattr(
        graph_module,
        "invoke_structured",
        lambda llm, cls, sys_p, usr_p: SQLGenerationOutput(
            sql_query="SELECT region, sales FROM quarterly_sales ORDER BY sales DESC",
            reasoning="Query uploaded CSV table",
            chart_type="bar",
            x_col="region",
            y_col="sales",
        ),
    )

    r_ask = client.post(
        "/api/ask",
        json={"question": "Show sales by region", "mode": "B", "session_id": "api-test"},
    )
    assert r_ask.status_code == 200
    ans = r_ask.json()
    assert ans["status"] == "success"
    assert ans["row_count"] == 2
    assert ans["rows"][0]["region"] == "South"

    # Reconnect back to demo DB cleanly
    r_demo = client.post("/api/connect-demo")
    assert r_demo.status_code == 200
    assert r_demo.json()["dialect"] == "sqlite"
