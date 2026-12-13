"""LangGraph stateful orchestration for the Multi-Mode Agentic SQL Analyst.

Graph Flow:
  START -> prepare_context
        -> [route_tables (if >6 tables) ->] inspect_selected_schema
        -> generate_sql (SQL Architect)
        -> [clarification -> END] | validate_sql (AST Guardrails)
        -> [retry -> generate_sql] | execute_sql (Read-Only DB Runner)
        -> [retry -> generate_sql]
        -> [Mode B: skip LLM summary] | [Mode A/C: summarize_insights (Insights Analyst)]
        -> record_success_and_finish -> END
"""

from __future__ import annotations

import json
import operator
import time
from typing import Annotated, Any, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from app.config import CloudProvider, ModeId, get_mode_profiles, settings
from app.db_manager import DatabaseManager, compute_kpis
from app.guardrails import sanitize_error_for_mode_b, validate_and_secure_sql
from app.history_store import HistoryStore
from app.learning_store import LearningStore
from app.llm import build_chat_model, invoke_structured, resolve_model_name
from app.models import InsightsOutput, SQLGenerationOutput, TableSelectionOutput


class AnalystState(TypedDict):
    """State carried across LangGraph nodes and persisted per session thread_id."""

    session_id: str
    question: str
    mode: ModeId
    cloud_provider: CloudProvider | None
    model_override: str | None
    blocked_columns: list[str]

    dialect: str
    schema_fingerprint: str
    all_tables: list[dict[str, Any]]
    selected_tables: list[str]
    schema_text: str
    tables_with_pii: list[str]

    business_rules: list[str]
    learned_examples: list[dict[str, Any]]
    learned_lessons: list[str]
    history: Annotated[list[dict[str, str]], operator.add]

    retries: int
    last_error: str
    had_error_before_success: bool
    first_error: str

    needs_clarification: bool
    clarification_question: str | None
    sql_query: str
    sql_reasoning: str
    chart_type: str
    x_col: str | None
    y_col: str | None

    columns: list[str]
    rows: list[dict[str, Any]]
    kpis: list[dict[str, Any]]
    summary: str
    key_findings: list[str]
    learned_rule_suggestion: str | None

    models_used: dict[str, str]
    latency_ms: int
    query_id: int | None
    status: str


class SQLAnalystEngine:
    """Encapsulates the compiled LangGraph agent, DB manager, and learning store."""

    def __init__(
        self,
        db_manager: DatabaseManager,
        store: LearningStore,
        history_store: HistoryStore | None = None,
    ) -> None:
        self.db = db_manager
        self.store = store
        self.history_store = history_store
        self.checkpointer = MemorySaver()
        self.graph = self._build_graph()

    def _build_graph(self):
        builder = StateGraph(AnalystState)

        builder.add_node("prepare_context", self._node_prepare_context)
        builder.add_node("route_tables", self._node_route_tables)
        builder.add_node("inspect_selected_schema", self._node_inspect_selected_schema)
        builder.add_node("generate_sql", self._node_generate_sql)
        builder.add_node("validate_sql", self._node_validate_sql)
        builder.add_node("execute_sql", self._node_execute_sql)
        builder.add_node("summarize_insights", self._node_summarize_insights)
        builder.add_node("record_success", self._node_record_success)
        builder.add_node("finalize_clarification", self._node_finalize_clarification)
        builder.add_node("finalize_error", self._node_finalize_error)

        builder.add_edge(START, "prepare_context")
        builder.add_conditional_edges(
            "prepare_context",
            self._after_prepare_context,
            {
                "error": "finalize_error",
                "route_tables": "route_tables",
                "inspect": "inspect_selected_schema",
            },
        )
        builder.add_edge("route_tables", "inspect_selected_schema")
        builder.add_edge("inspect_selected_schema", "generate_sql")
        builder.add_conditional_edges(
            "generate_sql",
            self._after_generate_sql,
            {
                "error": "finalize_error",
                "clarification": "finalize_clarification",
                "validate": "validate_sql",
            },
        )
        builder.add_conditional_edges(
            "validate_sql",
            self._after_validate_sql,
            {
                "retry": "generate_sql",
                "error": "finalize_error",
                "execute": "execute_sql",
            },
        )
        builder.add_conditional_edges(
            "execute_sql",
            self._after_execute_sql,
            {
                "retry": "generate_sql",
                "error": "finalize_error",
                "summarize": "summarize_insights",
                "skip_summary": "record_success",
            },
        )
        builder.add_edge("summarize_insights", "record_success")
        builder.add_edge("record_success", END)
        builder.add_edge("finalize_clarification", END)
        builder.add_edge("finalize_error", END)

        return builder.compile(checkpointer=self.checkpointer)

    # --- Nodes ---
    def _node_prepare_context(self, state: AnalystState) -> dict[str, Any]:
        blocked = settings.blocked_columns_set(state.get("blocked_columns"))
        tables = self.db.list_tables(blocked)
        fingerprint = self.db.get_schema_fingerprint()
        if not tables:
            return {
                "dialect": self.db.dialect,
                "schema_fingerprint": fingerprint,
                "all_tables": [],
                "status": "error",
                "last_error": "No tables found in the connected data source. Connect a DB or upload a CSV/Excel file.",
            }

        rules = [r["rule_text"] for r in self.store.list_rules()]
        examples = self.store.find_similar_queries(fingerprint, state["question"], limit=3)
        lessons = [l["lesson_text"] for l in self.store.get_lessons(fingerprint, limit=5)]
        selected = [t["table_name"] for t in tables] if len(tables) <= 6 else []

        # Restore Q & SQL context from disk JSON if MemorySaver is empty (e.g. after server restart)
        restored_history: list[dict[str, str]] = []
        if not state.get("history") and self.history_store is not None:
            restored_history = self.history_store.get_recent_q_sql_history(
                state["session_id"], limit=3
            )

        out: dict[str, Any] = {
            "dialect": self.db.dialect,
            "schema_fingerprint": fingerprint,
            "all_tables": tables,
            "selected_tables": selected,
            "business_rules": rules,
            "learned_examples": examples,
            "learned_lessons": lessons,
            "status": "running",
        }
        if restored_history:
            out["history"] = restored_history
        return out

    def _node_route_tables(self, state: AnalystState) -> dict[str, Any]:
        mode = state["mode"]
        provider, model_name = resolve_model_name(
            mode,
            "schema_router",
            model_override=state.get("model_override"),
            cloud_provider_override=state.get("cloud_provider"),
        )
        table_lines = [
            f"- {t['table_name']} (~{t['row_count']} rows): columns = {', '.join(t['columns'])}"
            for t in state["all_tables"]
        ]
        sys_prompt = (
            "You are the Schema Router. Given a user question and a database table catalog, "
            "pick ONLY the 1 to 6 tables most relevant to answering the question."
        )
        user_prompt = (
            f"Question: {state['question']}\n\n"
            "Available Tables:\n" + "\n".join(table_lines)
        )
        valid_names = {t["table_name"] for t in state["all_tables"]}
        try:
            llm = build_chat_model(provider, model_name, temperature=0.0)
            out = invoke_structured(llm, TableSelectionOutput, sys_prompt, user_prompt)
            picked = [t for t in out.selected_tables if t in valid_names][:6]
            if not picked:
                picked = [t["table_name"] for t in state["all_tables"][:6]]
        except Exception:
            picked = [t["table_name"] for t in state["all_tables"][:6]]

        models_used = dict(state.get("models_used") or {})
        models_used["schema_router"] = f"{provider}:{model_name}"
        return {"selected_tables": picked, "models_used": models_used}

    def _node_inspect_selected_schema(self, state: AnalystState) -> dict[str, Any]:
        blocked = settings.blocked_columns_set(state.get("blocked_columns"))
        schema_text, pii_tables = self.db.get_detailed_schema(
            state["selected_tables"], blocked
        )
        return {
            "schema_text": schema_text,
            "tables_with_pii": sorted(pii_tables),
        }

    def _node_generate_sql(self, state: AnalystState) -> dict[str, Any]:
        mode = state["mode"]
        retries = state.get("retries", 0)
        provider, model_name = resolve_model_name(
            mode,
            "sql_architect",
            retry_count=retries,
            model_override=state.get("model_override"),
            cloud_provider_override=state.get("cloud_provider"),
        )
        models_used = dict(state.get("models_used") or {})
        models_used["sql_architect"] = f"{provider}:{model_name}"

        rules_block = (
            "\n".join(f"- {r}" for r in state.get("business_rules", []))
            or "- None specified."
        )
        examples_block = "None yet."
        if state.get("learned_examples"):
            examples_block = "\n".join(
                f"Q: {ex['question']}\nSQL: {ex['sql_query']}"
                for ex in state["learned_examples"]
            )
        lessons_block = (
            "\n".join(f"- {l}" for l in state.get("learned_lessons", []))
            or "- None yet."
        )
        history_items = (state.get("history") or [])[-3:]
        history_block = (
            "\n".join(
                f"Prev Q: {h['question']}\nPrev SQL: {h['sql_query']}"
                for h in history_items
            )
            or "None."
        )
        retry_block = ""
        if retries > 0 and state.get("last_error"):
            retry_block = (
                f"\n\nPREVIOUS ATTEMPT FAILED (Retry {retries}/{settings.max_sql_retries}):\n"
                f"Previous SQL: {state.get('sql_query', '')}\n"
                f"Error: {state['last_error']}\n"
                "Fix the SQL query carefully based on this error and the exact schema below."
            )

        sys_prompt = (
            f"You are the SQL Architect for a {state['dialect']} database.\n"
            "Rules you MUST obey:\n"
            "1. Generate ONLY a single read-only SELECT (or WITH ... SELECT) query valid for "
            f"{state['dialect']}.\n"
            "2. NEVER query or mention hidden PII columns, and NEVER use `SELECT *` on tables marked as having PII columns.\n"
            "3. Use ONLY exact table and column names present in the schema.\n"
            "4. Set needs_clarification=true ONLY if the user prompt is genuinely impossible to interpret without guessing.\n"
            "5. Pick the best chart_type ('table', 'bar', 'line', 'pie') and exact output column aliases for x_col and y_col.\n"
            "   - Use 'line' for dates/months/time series, 'bar' for category comparisons, 'pie' for <= 7 share slices, 'table' for detail lists or single KPI numbers."
        )

        user_prompt = (
            f"Database Dialect: {state['dialect']}\n\n"
            f"Schema:\n{state['schema_text']}\n\n"
            f"Business Rules / Data Dictionary:\n{rules_block}\n\n"
            f"Verified Similar Queries (from learned memory):\n{examples_block}\n\n"
            f"Past Learned Pitfalls to Avoid:\n{lessons_block}\n\n"
            f"Recent Conversation Context (Q & SQL only):\n{history_block}\n\n"
            f"Current User Question: {state['question']}"
            f"{retry_block}"
        )

        try:
            llm = build_chat_model(provider, model_name, temperature=0.0)
            out = invoke_structured(llm, SQLGenerationOutput, sys_prompt, user_prompt)
            return {
                "needs_clarification": out.needs_clarification,
                "clarification_question": out.clarification_question,
                "sql_query": out.sql_query.strip(),
                "sql_reasoning": out.reasoning,
                "chart_type": out.chart_type,
                "x_col": out.x_col,
                "y_col": out.y_col,
                "models_used": models_used,
                "last_error": "",
            }
        except Exception as exc:
            hint = ""
            if provider == "ollama":
                hint = (
                    f" Make sure Ollama is running at {settings.ollama_base_url} "
                    f"and model '{model_name}' is pulled (`ollama pull {model_name}`)."
                )
            return {
                "status": "error",
                "last_error": f"LLM invocation failed ({provider}:{model_name}): {exc}.{hint}",
                "models_used": models_used,
            }

    def _node_validate_sql(self, state: AnalystState) -> dict[str, Any]:
        blocked = settings.blocked_columns_set(state.get("blocked_columns"))
        res = validate_and_secure_sql(
            sql=state.get("sql_query", ""),
            dialect=state["dialect"],
            blocked_columns=blocked,
            tables_with_pii=set(state.get("tables_with_pii") or []),
            max_rows=settings.max_rows_ui,
        )
        if res.is_valid:
            return {"sql_query": res.safe_sql, "last_error": ""}

        retries = state.get("retries", 0) + 1
        first_err = state.get("first_error") or res.error
        return {
            "retries": retries,
            "last_error": res.error,
            "had_error_before_success": True,
            "first_error": first_err,
        }

    def _node_execute_sql(self, state: AnalystState) -> dict[str, Any]:
        try:
            cols, rows, latency_ms = self.db.execute_readonly_sql(state["sql_query"])
            kpis = compute_kpis(cols, rows)
            return {
                "columns": cols,
                "rows": rows,
                "kpis": kpis,
                "latency_ms": latency_ms,
                "last_error": "",
            }
        except Exception as exc:
            err_msg = str(exc)
            if state["mode"] == "B":
                err_msg = sanitize_error_for_mode_b(err_msg)
            retries = state.get("retries", 0) + 1
            first_err = state.get("first_error") or err_msg
            return {
                "retries": retries,
                "last_error": f"Database execution error: {err_msg}",
                "had_error_before_success": True,
                "first_error": first_err,
            }

    def _node_summarize_insights(self, state: AnalystState) -> dict[str, Any]:
        """Mode A & Mode C ONLY — never executed in Mode B."""
        mode = state["mode"]
        if mode == "B":
            # Hard safety assertion: Mode B never sends result rows to any LLM.
            return {}

        provider, model_name = resolve_model_name(
            mode,
            "insights_analyst",
            model_override=state.get("model_override"),
            cloud_provider_override=state.get("cloud_provider"),
        )
        models_used = dict(state.get("models_used") or {})
        models_used["insights_analyst"] = f"{provider}:{model_name}"

        rows_for_llm = (state.get("rows") or [])[: settings.max_rows_llm]
        sys_prompt = (
            "You are the Insights Analyst. Read the SQL query, KPIs, and capped non-PII rows, "
            "and write a concise, accurate plain-English summary with 2-4 bullet key findings. "
            "Never invent numbers not present in the data."
        )
        user_prompt = (
            f"Question: {state['question']}\n"
            f"SQL Used: {state['sql_query']}\n"
            f"Total Rows Returned: {len(state.get('rows') or [])}\n"
            f"KPIs: {json.dumps(state.get('kpis') or [])}\n"
            f"Sample/Capped Rows (max {settings.max_rows_llm}): {json.dumps(rows_for_llm, default=str)}"
        )

        try:
            llm = build_chat_model(provider, model_name, temperature=0.1)
            out = invoke_structured(llm, InsightsOutput, sys_prompt, user_prompt)
            return {
                "summary": out.summary,
                "key_findings": out.key_findings,
                "learned_rule_suggestion": out.learned_rule_suggestion,
                "models_used": models_used,
            }
        except Exception:
            row_cnt = len(state.get("rows") or [])
            return {
                "summary": f"Query completed successfully and returned {row_cnt} row(s).",
                "key_findings": [
                    f"{k['label']}: {k['value']}" for k in (state.get("kpis") or [])
                ],
                "models_used": models_used,
            }

    def _node_record_success(self, state: AnalystState) -> dict[str, Any]:
        mode = state["mode"]
        cp = state.get("cloud_provider") or settings.cloud_provider
        profile = get_mode_profiles(cp)[mode]
        cloud_label = "OpenAI" if cp == "openai" else "Gemini"
        rows = state.get("rows") or []

        # In Mode B, build a clean deterministic summary without calling any LLM.
        summary = state.get("summary") or ""
        key_findings = state.get("key_findings") or []
        models_used = dict(state.get("models_used") or {})

        if mode == "B":
            models_used["insights_analyst"] = f"DISABLED (Mode B: Zero rows sent to {cloud_label})"
            if not rows:
                summary = f"Query executed successfully (0 rows matched). Zero database rows were sent to {cloud_label}."
            else:
                summary = (
                    f"Returned {len(rows)} row(s) directly from your database. "
                    f"Mode B kept all result rows 100% local (zero rows sent to {cloud_label})."
                )
            key_findings = [f"{k['label']}: {k['value']}" for k in (state.get("kpis") or [])]

        # Self-improvement: persist verified query + self-correction lesson
        fingerprint = state.get("schema_fingerprint", "")
        if fingerprint and state.get("sql_query"):
            self.store.save_verified_query(
                schema_fingerprint=fingerprint,
                question=state["question"],
                sql_query=state["sql_query"],
                chart_type=state.get("chart_type", "table"),
                x_col=state.get("x_col"),
                y_col=state.get("y_col"),
                source="self_corrected" if state.get("had_error_before_success") else "auto_verified",
            )
            if state.get("had_error_before_success") and state.get("first_error"):
                lesson = (
                    f"When answering questions like '{state['question'][:80]}', avoid error "
                    f"({state['first_error'][:120]}). Valid SQL pattern: {state['sql_query'][:220]}"
                )
                self.store.record_lesson(fingerprint, state["first_error"], lesson)

        primary_model = models_used.get("sql_architect", "")
        qid = self.store.log_query(
            session_id=state["session_id"],
            mode=mode,
            llm_provider=profile["llm_provider"],
            model_name=primary_model,
            question=state["question"],
            sql_query=state.get("sql_query", ""),
            status="success",
            retries_used=state.get("retries", 0),
            row_count=len(rows),
            latency_ms=state.get("latency_ms", 0),
        )

        return {
            "status": "success",
            "summary": summary,
            "key_findings": key_findings,
            "models_used": models_used,
            "query_id": qid,
            "history": [{"question": state["question"], "sql_query": state.get("sql_query", "")}],
        }

    def _node_finalize_clarification(self, state: AnalystState) -> dict[str, Any]:
        cp = state.get("cloud_provider") or settings.cloud_provider
        profile = get_mode_profiles(cp)[state["mode"]]
        models_used = state.get("models_used") or {}
        qid = self.store.log_query(
            session_id=state["session_id"],
            mode=state["mode"],
            llm_provider=profile["llm_provider"],
            model_name=models_used.get("sql_architect", ""),
            question=state["question"],
            sql_query="",
            status="clarification",
        )
        return {
            "status": "clarification",
            "summary": state.get("clarification_question") or "Could you please clarify your question?",
            "query_id": qid,
        }

    def _node_finalize_error(self, state: AnalystState) -> dict[str, Any]:
        cp = state.get("cloud_provider") or settings.cloud_provider
        profile = get_mode_profiles(cp)[state["mode"]]
        models_used = state.get("models_used") or {}
        err = state.get("last_error") or "Unable to complete query."
        qid = self.store.log_query(
            session_id=state["session_id"],
            mode=state["mode"],
            llm_provider=profile["llm_provider"],
            model_name=models_used.get("sql_architect", ""),
            question=state["question"],
            sql_query=state.get("sql_query", ""),
            status="error",
            retries_used=state.get("retries", 0),
            error_message=err,
        )
        return {"status": "error", "last_error": err, "query_id": qid}

    # --- Conditional Edges ---
    @staticmethod
    def _after_prepare_context(state: AnalystState) -> str:
        if state.get("status") == "error":
            return "error"
        if len(state.get("all_tables") or []) > 6:
            return "route_tables"
        return "inspect"

    @staticmethod
    def _after_generate_sql(state: AnalystState) -> str:
        if state.get("status") == "error":
            return "error"
        if state.get("needs_clarification"):
            return "clarification"
        return "validate"

    @staticmethod
    def _after_validate_sql(state: AnalystState) -> str:
        if not state.get("last_error"):
            return "execute"
        if state.get("retries", 0) < settings.max_sql_retries:
            return "retry"
        return "error"

    @staticmethod
    def _after_execute_sql(state: AnalystState) -> str:
        if state.get("last_error"):
            if state.get("retries", 0) < settings.max_sql_retries:
                return "retry"
            return "error"
        if state["mode"] == "B":
            return "skip_summary"
        return "summarize"

    # --- Public Runner ---
    def run_question(
        self,
        question: str,
        mode: ModeId = "B",
        session_id: str = "default",
        model_override: str | None = None,
        blocked_columns: list[str] | None = None,
        cloud_provider: CloudProvider | None = None,
    ) -> dict[str, Any]:
        """Run one user question through the LangGraph agent and return structured response data."""
        start_t = time.perf_counter()
        active_cp: CloudProvider = cloud_provider or settings.cloud_provider
        initial_state: AnalystState = {
            "session_id": session_id,
            "question": question,
            "mode": mode,
            "cloud_provider": active_cp,
            "model_override": model_override,
            "blocked_columns": blocked_columns or [],
            "dialect": self.db.dialect,
            "schema_fingerprint": "",
            "all_tables": [],
            "selected_tables": [],
            "schema_text": "",
            "tables_with_pii": [],
            "business_rules": [],
            "learned_examples": [],
            "learned_lessons": [],
            "history": [],
            "retries": 0,
            "last_error": "",
            "had_error_before_success": False,
            "first_error": "",
            "needs_clarification": False,
            "clarification_question": None,
            "sql_query": "",
            "sql_reasoning": "",
            "chart_type": "table",
            "x_col": None,
            "y_col": None,
            "columns": [],
            "rows": [],
            "kpis": [],
            "summary": "",
            "key_findings": [],
            "learned_rule_suggestion": None,
            "models_used": {},
            "latency_ms": 0,
            "query_id": None,
            "status": "running",
        }

        final_state = self.graph.invoke(
            initial_state,
            config={"configurable": {"thread_id": session_id}},
        )
        total_ms = int((time.perf_counter() - start_t) * 1000)
        profile = get_mode_profiles(active_cp)[mode]

        cols = final_state.get("columns") or []
        chart_type = final_state.get("chart_type") or "table"
        x_col = final_state.get("x_col")
        y_col = final_state.get("y_col")
        if chart_type != "table" and (x_col not in cols or y_col not in cols):
            chart_type = "table"

        response_payload = {
            "status": final_state.get("status", "error"),
            "mode": mode,
            "mode_name": profile["name"],
            "privacy_guarantee": profile["what_llm_receives"],
            "model_used": final_state.get("models_used") or {},
            "needs_clarification": bool(final_state.get("needs_clarification")),
            "clarification_question": final_state.get("clarification_question"),
            "summary": final_state.get("summary") or "",
            "key_findings": final_state.get("key_findings") or [],
            "sql_query": final_state.get("sql_query") or "",
            "sql_reasoning": final_state.get("sql_reasoning") or "",
            "columns": cols,
            "rows": final_state.get("rows") or [],
            "row_count": len(final_state.get("rows") or []),
            "kpis": final_state.get("kpis") or [],
            "chart": {
                "type": chart_type,
                "x_col": x_col,
                "y_col": y_col,
            },
            "retries_used": final_state.get("retries", 0),
            "self_corrected": bool(
                final_state.get("status") == "success"
                and final_state.get("had_error_before_success")
            ),
            "learned_hint_used": bool(final_state.get("learned_examples")),
            "learned_rule_suggestion": final_state.get("learned_rule_suggestion"),
            "error_message": final_state.get("last_error") or None,
            "query_id": final_state.get("query_id"),
            "latency_ms": total_ms,
        }
        if self.history_store is not None:
            self.history_store.append_turn(session_id, question, response_payload)
        return response_payload
