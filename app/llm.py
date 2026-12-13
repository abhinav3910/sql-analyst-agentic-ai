"""Model factory and explicit role definitions for Cloud (Gemini) and Local (Ollama).

Model Roles:
1. Schema Router  -> Picks the 3-6 relevant tables when a database has many tables.
2. SQL Architect  -> Writes read-only SQL, checks ambiguity, chooses chart layout,
                     and self-corrects when guardrails or DB execution return an error.
                     (Supports optional fallback escalation to a stronger model on retry >= 2.)
3. Insights Analyst -> Summarizes non-PII results into plain English (Modes A & C ONLY).
                       Never called in Mode B so zero database rows leave the backend.
"""

from __future__ import annotations

import json
import re
from typing import Any, Literal, TypeVar

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel

from app.config import CloudProvider, ModeId, get_mode_profiles, settings

ModelRole = Literal["schema_router", "sql_architect", "insights_analyst"]
T = TypeVar("T", bound=BaseModel)


def get_role_descriptions(cloud_provider: CloudProvider | None = None) -> dict[ModelRole, dict[str, str]]:
    """Return role descriptions reflecting the configured cloud provider."""
    cp = cloud_provider or settings.cloud_provider
    if cp == "openai":
        cloud_primary = settings.openai_model
        cloud_fallback = settings.openai_fallback_model
    else:
        cloud_primary = settings.gemini_primary_model
        cloud_fallback = settings.gemini_fallback_model

    return {
        "schema_router": {
            "title": "Schema Router",
            "purpose": "Filters large databases down to only the 3-6 relevant tables to save tokens and improve accuracy.",
            "mode_a_default": settings.ollama_chat_model,
            "mode_b_default": cloud_primary,
            "mode_c_default": cloud_primary,
        },
        "sql_architect": {
            "title": "SQL Architect (with Self-Correction)",
            "purpose": (
                "Generates read-only SELECT SQL, picks chart axes, asks clarifying questions if ambiguous, "
                "and repairs failed SQL using error feedback (with optional escalation on retry)."
            ),
            "mode_a_default": settings.ollama_sql_model,
            "mode_b_default": f"{cloud_primary} (fallback: {cloud_fallback})",
            "mode_c_default": f"{cloud_primary} (fallback: {cloud_fallback})",
        },
        "insights_analyst": {
            "title": "Insights Analyst",
            "purpose": (
                "Reads capped non-PII query results to write executive summaries and bullet findings. "
                "Disabled in Mode B (Zero-Row Cloud) so no data rows leave your server."
            ),
            "mode_a_default": settings.ollama_chat_model,
            "mode_b_default": "DISABLED (Mode B keeps all result rows local)",
            "mode_c_default": cloud_primary,
        },
    }


ROLE_DESCRIPTIONS = get_role_descriptions()


def resolve_model_name(
    mode: ModeId,
    role: ModelRole,
    retry_count: int = 0,
    model_override: str | None = None,
    cloud_provider_override: CloudProvider | None = None,
) -> tuple[str, str]:
    """Return (provider, model_name) for the requested mode, role, and retry count."""
    cp: CloudProvider = cloud_provider_override or settings.cloud_provider
    profile = get_mode_profiles(cp)[mode]
    provider = profile["llm_provider"]

    if model_override and model_override.strip():
        return provider, model_override.strip()

    if provider == "ollama":
        if role == "sql_architect":
            return "ollama", settings.ollama_sql_model
        return "ollama", settings.ollama_chat_model

    if provider == "openai":
        if role == "sql_architect" and retry_count >= 2 and settings.openai_fallback_model:
            return "openai", settings.openai_fallback_model
        return "openai", settings.openai_model

    # Cloud (Gemini)
    if role == "sql_architect" and retry_count >= 2 and settings.gemini_fallback_model:
        return "gemini", settings.gemini_fallback_model
    return "gemini", settings.gemini_primary_model


def build_chat_model(provider: str, model_name: str, temperature: float = 0.0) -> BaseChatModel:
    """Instantiate a LangChain chat model for the given provider."""
    if provider == "ollama":
        from langchain_ollama import ChatOllama

        return ChatOllama(
            model=model_name,
            base_url=settings.ollama_base_url,
            temperature=temperature,
        )

    if provider == "gemini":
        if not settings.gemini_api_key:
            raise ValueError(
                "GEMINI_API_KEY is not configured. Add it to sql-analyst/.env or switch to Mode A (Ollama)."
            )
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=model_name,
            google_api_key=settings.gemini_api_key,
            temperature=temperature,
        )

    if provider == "openai":
        if not settings.openai_api_key:
            raise ValueError(
                "OPENAI_API_KEY is not configured. Add it to sql-analyst/.env or switch CLOUD_PROVIDER=gemini / Mode A."
            )
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=model_name,
            api_key=settings.openai_api_key,
            temperature=temperature,
        )

    raise ValueError(f"Unsupported LLM provider: {provider}")


def _extract_json_block(raw_text: str) -> dict[str, Any]:
    """Extract a JSON object from raw LLM text (handles markdown code fences)."""
    text = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL)
    if fence_match:
        text = fence_match.group(1)
    else:
        brace_match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if brace_match:
            text = brace_match.group(0)
    return json.loads(text)


def invoke_structured(
    llm: BaseChatModel,
    schema_cls: type[T],
    system_prompt: str,
    user_prompt: str,
) -> T:
    """Invoke an LLM to return a validated Pydantic instance.

    Uses native `with_structured_output` first, and falls back to strict JSON parsing
    for local Ollama models that do not support tool/schema binding reliably.
    """
    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=user_prompt),
    ]

    try:
        structured = llm.with_structured_output(schema_cls)
        result = structured.invoke(messages)
        if isinstance(result, schema_cls):
            return result
        if isinstance(result, dict):
            return schema_cls.model_validate(result)
    except Exception:
        pass

    schema_json = json.dumps(schema_cls.model_json_schema(), indent=2)
    json_messages = [
        SystemMessage(
            content=(
                f"{system_prompt}\n\n"
                "CRITICAL: Respond ONLY with a valid JSON object matching this JSON schema "
                "(no markdown commentary outside the JSON):\n"
                f"{schema_json}"
            )
        ),
        HumanMessage(content=user_prompt),
    ]
    raw_response = llm.invoke(json_messages)
    content = raw_response.content
    if isinstance(content, list):
        content = "\n".join(
            part.get("text", "") if isinstance(part, dict) else str(part)
            for part in content
        )
    parsed = _extract_json_block(str(content))
    return schema_cls.model_validate(parsed)


def check_ollama_health() -> dict[str, Any]:
    """Check whether a local Ollama server is reachable and list pulled models."""
    import httpx

    try:
        resp = httpx.get(f"{settings.ollama_base_url.rstrip('/')}/api/tags", timeout=2.0)
        resp.raise_for_status()
        models = [m.get("name", "") for m in resp.json().get("models", [])]
        return {"available": True, "url": settings.ollama_base_url, "models": models}
    except Exception as exc:
        return {
            "available": False,
            "url": settings.ollama_base_url,
            "models": [],
            "error": str(exc),
        }
