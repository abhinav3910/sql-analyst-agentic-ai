"""Application configuration and explicit Mode A / B / C privacy contracts."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
SAMPLE_DATA_DIR = BASE_DIR / "sample_data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
SAMPLE_DATA_DIR.mkdir(parents=True, exist_ok=True)

# Load sql-analyst/.env first so local project config always takes precedence.
load_dotenv(BASE_DIR / ".env", override=False)

ModeId = Literal["A", "B", "C"]
CloudProvider = Literal["gemini", "openai"]


def get_mode_profiles(cloud_provider: CloudProvider = "gemini") -> dict[ModeId, dict[str, Any]]:
    """Build Mode A / B / C contracts dynamically for the active cloud provider."""
    cloud_label = "OpenAI" if cloud_provider == "openai" else "Gemini"
    return {
        "A": {
            "id": "A",
            "name": "Mode A — 100% Private Local (Ollama)",
            "llm_provider": "ollama",
            "privacy_mode": "local",
            "send_rows_to_llm": True,
            "data_leaves_server": False,
            "what_llm_receives": (
                "User question, non-PII table schema, business rules, learned query hints, "
                "and capped non-PII SQL result rows (everything stays 100% inside your local Ollama)."
            ),
            "what_llm_decides": (
                "1) Which tables to inspect, 2) Exact read-only SQL + chart recommendation, "
                "3) Whether to ask a clarifying question, 4) How to fix failed SQL, "
                "5) Narrative insights and optional learned business lesson."
            ),
        },
        "B": {
            "id": "B",
            "name": f"Mode B — Cloud Zero-Row ({cloud_label} Schema-Only)",
            "llm_provider": cloud_provider,
            "privacy_mode": "schema_only",
            "send_rows_to_llm": False,
            "data_leaves_server": True,
            "what_llm_receives": (
                "ONLY user question, table/column schema (PII columns hidden), business rules, "
                "learned query hints, and sanitized SQL syntax errors on retry. "
                f"ZERO database result rows are ever sent to {cloud_label}."
            ),
            "what_llm_decides": (
                "1) Which tables to inspect, 2) Exact read-only SQL + chart recommendation "
                "(chart_type, x_col, y_col), 3) Whether clarification is needed, "
                "4) How to fix failed SQL. Python renders KPIs, table, and chart directly to the UI."
            ),
        },
        "C": {
            "id": "C",
            "name": f"Mode C — Cloud Full Insights ({cloud_label} + PII Guard)",
            "llm_provider": cloud_provider,
            "privacy_mode": "summary_guarded",
            "send_rows_to_llm": True,
            "data_leaves_server": True,
            "what_llm_receives": (
                "User question, non-PII schema, business rules, learned query hints, "
                "and capped non-PII SQL result rows (PII columns blocked; max_rows_llm enforced)."
            ),
            "what_llm_decides": (
                "1) Which tables to inspect, 2) Exact read-only SQL + chart recommendation, "
                "3) Whether clarification is needed, 4) How to fix failed SQL, "
                "5) Executive plain-English summary, key findings, and learned lesson suggestions."
            ),
        },
    }


class Settings(BaseSettings):
    """Runtime settings loaded from .env and environment variables."""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    default_mode: ModeId = "B"
    cloud_provider: CloudProvider = "gemini"

    gemini_api_key: str = ""
    gemini_primary_model: str = "gemini-2.5-flash"
    gemini_fallback_model: str = "gemini-2.5-pro"

    ollama_base_url: str = "http://localhost:11434"
    ollama_sql_model: str = "qwen2.5-coder:7b"
    ollama_chat_model: str = "qwen2.5:7b"

    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    openai_fallback_model: str = "gpt-4o"

    langchain_tracing_v2: bool = False
    langchain_api_key: str = ""
    langchain_project: str = "sql-analyst-v1"

    database_url: str = f"sqlite:///{(SAMPLE_DATA_DIR / 'retail_demo.db').as_posix()}"
    blocked_columns: str = (
        "email,phone,password,password_hash,ssn,aadhaar,card_number,secret,token,api_key"
    )
    max_sql_retries: int = Field(default=3, ge=1, le=5)
    query_timeout_seconds: int = Field(default=10, ge=1, le=60)
    max_rows_ui: int = Field(default=500, ge=10, le=5000)
    max_rows_llm: int = Field(default=50, ge=5, le=200)

    def blocked_columns_set(self, extra: list[str] | None = None) -> set[str]:
        """Return normalized lowercase set of blocked PII column names."""
        cols = {
            c.strip().lower()
            for c in self.blocked_columns.split(",")
            if c.strip()
        }
        if extra:
            cols.update(c.strip().lower() for c in extra if c.strip())
        return cols

    def resolve_database_url(self, raw_url: str | None = None) -> str:
        """Resolve relative sqlite paths cleanly relative to sql-analyst/."""
        url = (raw_url or self.database_url).strip()
        if url.startswith("sqlite:///") and not url.startswith("sqlite:////"):
            rel_path = url[len("sqlite:///") :]
            p = Path(rel_path)
            if not p.is_absolute():
                p = (BASE_DIR / p).resolve()
            return f"sqlite:///{p.as_posix()}"
        return url


settings = Settings()
MODE_PROFILES = get_mode_profiles(settings.cloud_provider)

# Mirror Gemini key into GOOGLE_API_KEY for Google GenAI SDK compatibility if unset.
if settings.gemini_api_key and not os.environ.get("GOOGLE_API_KEY"):
    os.environ["GOOGLE_API_KEY"] = settings.gemini_api_key
