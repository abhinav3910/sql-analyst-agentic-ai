"""Tests for Mode A/B/C isolation, self-correction loop, 2-step routing, and learning memory."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from app import graph as graph_module
from app.db_manager import DatabaseManager
from app.graph import SQLAnalystEngine
from app.learning_store import LearningStore
from app.models import InsightsOutput, SQLGenerationOutput, TableSelectionOutput


class FakeLLM:
    """Marker LLM object passed into mocked invoke_structured."""

    def __init__(self, provider: str, model_name: str) -> None:
        self.provider = provider
        self.model_name = model_name


def _make_isolated_engine(tmp_path: Path) -> tuple[SQLAnalystEngine, DatabaseManager, LearningStore]:
    db = DatabaseManager()
    store = LearningStore(db_path=tmp_path / "memory.db")
    engine = SQLAnalystEngine(db_manager=db, store=store)
    return engine, db, store


def test_mode_b_never_sends_rows_to_llm(tmp_path, monkeypatch):
    engine, _, _ = _make_isolated_engine(tmp_path)
    calls: list[dict] = []

    def fake_build(provider: str, model_name: str, temperature: float = 0.0):
        return FakeLLM(provider, model_name)

    def fake_invoke(llm, schema_cls, system_prompt: str, user_prompt: str):
        calls.append({
            "provider": llm.provider,
            "model": llm.model_name,
            "schema_cls": schema_cls.__name__,
            "system_prompt": system_prompt,
            "user_prompt": user_prompt,
        })
        assert schema_cls is SQLGenerationOutput, "InsightsOutput must NEVER be called in Mode B!"
        return SQLGenerationOutput(
            needs_clarification=False,
            sql_query=(
                "SELECT p.category, ROUND(SUM(oi.line_total), 2) AS revenue "
                "FROM order_items oi JOIN products p ON oi.product_id = p.product_id "
                "GROUP BY p.category ORDER BY revenue DESC"
            ),
            reasoning="Aggregate product category revenue.",
            chart_type="bar",
            x_col="category",
            y_col="revenue",
        )

    monkeypatch.setattr(graph_module, "build_chat_model", fake_build)
    monkeypatch.setattr(graph_module, "invoke_structured", fake_invoke)

    res = engine.run_question("Revenue by category", mode="B", session_id="t-mode-b")
    assert res["status"] == "success"
    assert len(calls) == 1
    assert calls[0]["provider"] == "gemini"
    assert "DISABLED" in res["model_used"]["insights_analyst"]
    assert res["row_count"] >= 3
    assert res["chart"]["type"] == "bar"
    assert len(res["kpis"]) >= 2
    assert "example.com" not in calls[0]["user_prompt"]


def test_mode_c_calls_insights_with_capped_non_pii_rows(tmp_path, monkeypatch):
    engine, _, _ = _make_isolated_engine(tmp_path)
    calls: list[str] = []

    def fake_build(provider: str, model_name: str, temperature: float = 0.0):
        return FakeLLM(provider, model_name)

    def fake_invoke(llm, schema_cls, system_prompt: str, user_prompt: str):
        calls.append(schema_cls.__name__)
        if schema_cls is SQLGenerationOutput:
            return SQLGenerationOutput(
                sql_query="SELECT region, COUNT(*) AS customer_count FROM customers WHERE is_test = 0 GROUP BY region",
                reasoning="Count customers per region.",
                chart_type="pie",
                x_col="region",
                y_col="customer_count",
            )
        assert "email" not in user_prompt.lower()
        return InsightsOutput(
            summary="South and West regions lead in customer counts.",
            key_findings=["West and South hold the largest customer segments."],
            learned_rule_suggestion="Always filter is_test = 0 when counting customers.",
        )

    monkeypatch.setattr(graph_module, "build_chat_model", fake_build)
    monkeypatch.setattr(graph_module, "invoke_structured", fake_invoke)

    res = engine.run_question("Customers by region", mode="C", session_id="t-mode-c")
    assert res["status"] == "success"
    assert calls == ["SQLGenerationOutput", "InsightsOutput"]
    assert "South and West" in res["summary"]
    assert res["learned_rule_suggestion"] is not None


def test_mode_a_uses_ollama_and_learns_from_self_correction(tmp_path, monkeypatch):
    engine, _, store = _make_isolated_engine(tmp_path)
    sql_attempts = {"count": 0}
    seen_prompts: list[str] = []

    def fake_build(provider: str, model_name: str, temperature: float = 0.0):
        assert provider == "ollama"
        return FakeLLM(provider, model_name)

    def fake_invoke(llm, schema_cls, system_prompt: str, user_prompt: str):
        if schema_cls is SQLGenerationOutput:
            seen_prompts.append(user_prompt)
            sql_attempts["count"] += 1
            if sql_attempts["count"] == 1:
                # Attempt 1 intentionally fails PII guardrail (SELECT * on customers)
                return SQLGenerationOutput(
                    sql_query="SELECT * FROM customers",
                    reasoning="First naive attempt.",
                    chart_type="table",
                )
            # Attempt 2 self-corrects
            return SQLGenerationOutput(
                sql_query="SELECT city, COUNT(*) AS customer_count FROM customers WHERE is_test = 0 GROUP BY city ORDER BY customer_count DESC",
                reasoning="Fixed to select only city and count non-test customers.",
                chart_type="bar",
                x_col="city",
                y_col="customer_count",
            )
        return InsightsOutput(
            summary="Top cities ranked by customer count.",
            key_findings=["Mumbai and Bengaluru rank among top cities."],
        )

    monkeypatch.setattr(graph_module, "build_chat_model", fake_build)
    monkeypatch.setattr(graph_module, "invoke_structured", fake_invoke)

    res1 = engine.run_question("Customer count by city", mode="A", session_id="t-mode-a")
    assert res1["status"] == "success"
    assert res1["self_corrected"] is True
    assert res1["retries_used"] == 1
    assert "qwen2.5-coder" in res1["model_used"]["sql_architect"]

    # Second similar question should automatically receive learned query + learned lesson
    sql_attempts["count"] = 1  # skip failure on 2nd run
    res2 = engine.run_question("Show customer count by city", mode="A", session_id="t-mode-a")
    assert res2["status"] == "success"
    assert res2["learned_hint_used"] is True
    assert "SELECT city, COUNT(*)" in seen_prompts[-1]

    knowledge = store.get_knowledge_summary(engine.db.get_schema_fingerprint())
    assert knowledge["learned_queries_count"] >= 1
    assert knowledge["learned_lessons_count"] >= 1


def test_two_step_schema_router_activates_for_large_db(tmp_path, monkeypatch):
    large_db = tmp_path / "many_tables.db"
    conn = sqlite3.connect(str(large_db))
    for i in range(1, 9):
        conn.execute(f"CREATE TABLE tbl_{i} (id INTEGER PRIMARY KEY, val_{i} INTEGER)")
        conn.execute(f"INSERT INTO tbl_{i} VALUES (1, {i * 10})")
    conn.commit()
    conn.close()

    db = DatabaseManager()
    db.connect_url(f"sqlite:///{large_db.as_posix()}", label="Many Tables DB")
    store = LearningStore(db_path=tmp_path / "mem2.db")
    engine = SQLAnalystEngine(db_manager=db, store=store)

    seen_schemas: list[str] = []

    def fake_build(provider: str, model_name: str, temperature: float = 0.0):
        return FakeLLM(provider, model_name)

    def fake_invoke(llm, schema_cls, system_prompt: str, user_prompt: str):
        if schema_cls is TableSelectionOutput:
            return TableSelectionOutput(selected_tables=["tbl_3"], reasoning="Question asks about tbl_3.")
        seen_schemas.append(user_prompt)
        return SQLGenerationOutput(
            sql_query="SELECT val_3 FROM tbl_3",
            reasoning="Fetch val_3",
            chart_type="table",
        )

    monkeypatch.setattr(graph_module, "build_chat_model", fake_build)
    monkeypatch.setattr(graph_module, "invoke_structured", fake_invoke)

    res = engine.run_question("Get val_3 from tbl_3", mode="B", session_id="t-large")
    assert res["status"] == "success"
    assert "schema_router" in res["model_used"]
    assert "TABLE tbl_3" in seen_schemas[0]
    assert "TABLE tbl_1" not in seen_schemas[0]


def test_dynamic_cloud_provider_openai_switching_and_fallback(tmp_path, monkeypatch):
    engine, _, _ = _make_isolated_engine(tmp_path)
    models_called: list[tuple[str, str]] = []
    attempts = {"n": 0}

    def fake_build(provider: str, model_name: str, temperature: float = 0.0):
        models_called.append((provider, model_name))
        return FakeLLM(provider, model_name)

    def fake_invoke(llm, schema_cls, system_prompt: str, user_prompt: str):
        attempts["n"] += 1
        if attempts["n"] <= 2:
            # First two attempts fail SQL validation so retry 2 escalates to openai_fallback_model
            return SQLGenerationOutput(
                sql_query="DELETE FROM orders",
                reasoning="Bad query to trigger retry escalation.",
                chart_type="table",
            )
        return SQLGenerationOutput(
            sql_query="SELECT status, COUNT(*) AS order_count FROM orders GROUP BY status",
            reasoning="Valid count by status",
            chart_type="bar",
            x_col="status",
            y_col="order_count",
        )

    monkeypatch.setattr(graph_module, "build_chat_model", fake_build)
    monkeypatch.setattr(graph_module, "invoke_structured", fake_invoke)

    res = engine.run_question(
        "Count orders by status",
        mode="B",
        cloud_provider="openai",
        session_id="t-openai",
    )
    assert res["status"] == "success"
    assert res["retries_used"] == 2
    assert models_called[0] == ("openai", "gpt-4o-mini")
    assert models_called[-1] == ("openai", "gpt-4o")
    assert "OpenAI" in res["mode_name"]
    assert "OpenAI" in res["model_used"]["insights_analyst"]
