"""Tests for file-based JSON session history persistence and server-restart continuation."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app import graph as graph_module
from app import main as main_module
from app.db_manager import DatabaseManager
from app.graph import SQLAnalystEngine
from app.history_store import HistoryStore
from app.learning_store import LearningStore
from app.models import SQLGenerationOutput


def test_history_store_persists_and_restores_context_across_restart(tmp_path, monkeypatch):
    hist_dir = tmp_path / "history"
    history_store = HistoryStore(history_dir=hist_dir)
    db = DatabaseManager()
    learn_store = LearningStore(db_path=tmp_path / "mem.db")

    seen_prompts: list[str] = []

    def fake_build(provider: str, model_name: str, temperature: float = 0.0):
        return object()

    def fake_invoke(llm, schema_cls, system_prompt: str, user_prompt: str):
        seen_prompts.append(user_prompt)
        return SQLGenerationOutput(
            sql_query="SELECT region, COUNT(*) AS orders_cnt FROM orders o JOIN customers c ON o.customer_id = c.customer_id GROUP BY region",
            reasoning="Count orders by region",
            chart_type="bar",
            x_col="region",
            y_col="orders_cnt",
        )

    monkeypatch.setattr(graph_module, "build_chat_model", fake_build)
    monkeypatch.setattr(graph_module, "invoke_structured", fake_invoke)

    # Engine 1 handles turn 1 and saves JSON file
    engine1 = SQLAnalystEngine(db_manager=db, store=learn_store, history_store=history_store)
    res1 = engine1.run_question("Orders by region", mode="B", session_id="sess-persist-1")
    assert res1["status"] == "success"
    assert (hist_dir / "sess-persist-1.json").exists()

    # Simulate server restart by creating a brand-new engine with a fresh MemorySaver
    engine2 = SQLAnalystEngine(db_manager=db, store=learn_store, history_store=history_store)
    res2 = engine2.run_question("Now filter that for West", mode="B", session_id="sess-persist-1")
    assert res2["status"] == "success"
    assert "Prev Q: Orders by region" in seen_prompts[-1]

    sessions = history_store.list_sessions()
    assert len(sessions) == 1
    assert sessions[0]["session_id"] == "sess-persist-1"
    assert sessions[0]["turn_count"] == 2

    loaded = history_store.load_session("sess-persist-1")
    assert loaded is not None
    assert loaded["turns"][0]["response"]["chart"]["type"] == "bar"

    assert history_store.delete_session("sess-persist-1") is True
    assert history_store.list_sessions() == []


def test_history_api_endpoints(tmp_path, monkeypatch):
    temp_hist = HistoryStore(history_dir=tmp_path / "api_hist")
    monkeypatch.setattr(main_module, "history_store", temp_hist)
    monkeypatch.setattr(main_module.analyst_engine, "history_store", temp_hist)
    monkeypatch.setattr(graph_module, "build_chat_model", lambda p, m, temperature=0.0: object())
    monkeypatch.setattr(
        graph_module,
        "invoke_structured",
        lambda llm, cls, sys_p, usr_p: SQLGenerationOutput(
            sql_query="SELECT category, COUNT(*) AS cnt FROM products GROUP BY category",
            reasoning="Products per category",
            chart_type="pie",
            x_col="category",
            y_col="cnt",
        ),
    )

    client = TestClient(main_module.app)
    r_ask = client.post(
        "/api/ask",
        json={"question": "Products per category", "mode": "B", "session_id": "sess-api-hist"},
    )
    assert r_ask.status_code == 200

    r_list = client.get("/api/history")
    assert r_list.status_code == 200
    sessions = r_list.json()["sessions"]
    assert len(sessions) == 1
    assert sessions[0]["session_id"] == "sess-api-hist"

    r_get = client.get("/api/history/sess-api-hist")
    assert r_get.status_code == 200
    assert r_get.json()["turns"][0]["question"] == "Products per category"

    r_del = client.delete("/api/history/sess-api-hist")
    assert r_del.status_code == 200
    assert client.get("/api/history").json()["sessions"] == []
