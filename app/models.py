"""Pydantic schemas for structured LLM outputs and API request/response contracts."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.config import CloudProvider, ModeId

ChartType = Literal["table", "bar", "line", "pie"]


class TableSelectionOutput(BaseModel):
    """Structured output for the Schema Router role (2-step schema lookup)."""

    selected_tables: list[str] = Field(
        default_factory=list,
        description="Up to 6 table names most relevant to answering the user's question.",
    )
    reasoning: str = Field(
        default="",
        description="Short explanation of why these tables were chosen.",
    )


class SQLGenerationOutput(BaseModel):
    """Structured output for the SQL Architect role."""

    needs_clarification: bool = Field(
        default=False,
        description="True only if the question is genuinely too ambiguous to write SQL safely.",
    )
    clarification_question: str | None = Field(
        default=None,
        description="One concise clarifying question for the user when needs_clarification is True.",
    )
    sql_query: str = Field(
        default="",
        description="Single read-only SELECT (or WITH ... SELECT) SQL query.",
    )
    reasoning: str = Field(
        default="",
        description="Brief explanation of tables, filters, and joins chosen.",
    )
    chart_type: ChartType = Field(
        default="table",
        description="Best visualization type for the expected output.",
    )
    x_col: str | None = Field(
        default=None,
        description="Column name for chart X-axis / labels (if chart_type != table).",
    )
    y_col: str | None = Field(
        default=None,
        description="Numeric column name for chart Y-axis / values (if chart_type != table).",
    )


class InsightsOutput(BaseModel):
    """Structured output for the Insights Analyst role (Modes A and C only)."""

    summary: str = Field(
        description="Clear, concise plain-English answer directly addressing the user's question."
    )
    key_findings: list[str] = Field(
        default_factory=list,
        description="2 to 4 concise bullet takeaways grounded strictly in the query results.",
    )
    learned_rule_suggestion: str | None = Field(
        default=None,
        description="Optional reusable business rule or schema tip discovered during analysis.",
    )


class ConnectRequest(BaseModel):
    """Request to connect to a SQLAlchemy database URL."""

    database_url: str


class AskRequest(BaseModel):
    """Request to run the Agentic SQL Analyst on a user question."""

    question: str = Field(..., min_length=1, max_length=2000)
    mode: ModeId = "B"
    cloud_provider: CloudProvider | None = None
    session_id: str = "default"
    model_override: str | None = None
    blocked_columns: list[str] | None = None


class AskResponse(BaseModel):
    """Unified response returned to the single-screen UI."""

    status: Literal["success", "clarification", "error"]
    mode: ModeId
    mode_name: str
    privacy_guarantee: str
    model_used: dict[str, str]
    needs_clarification: bool = False
    clarification_question: str | None = None
    summary: str = ""
    key_findings: list[str] = Field(default_factory=list)
    sql_query: str = ""
    sql_reasoning: str = ""
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    row_count: int = 0
    kpis: list[dict[str, Any]] = Field(default_factory=list)
    chart: dict[str, Any] = Field(default_factory=dict)
    retries_used: int = 0
    self_corrected: bool = False
    learned_hint_used: bool = False
    learned_rule_suggestion: str | None = None
    error_message: str | None = None
    query_id: int | None = None
    latency_ms: int = 0


class RuleRequest(BaseModel):
    """Create a persistent business rule / data dictionary note."""

    rule_text: str = Field(..., min_length=3, max_length=1000)
    category: str = "business_rule"


class FeedbackRequest(BaseModel):
    """User feedback that teaches the agent which queries/rules to keep."""

    question: str
    sql_query: str
    helpful: bool = True
    chart_type: ChartType = "table"
    x_col: str | None = None
    y_col: str | None = None
    schema_fingerprint: str = ""
    note: str | None = None
