"""File-based JSON session history store inside data/history/<session_id>.json."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import DATA_DIR

HISTORY_DIR = DATA_DIR / "history"


def _safe_session_id(session_id: str) -> str:
    """Normalize session_id into a safe filename stem without path traversal."""
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "", (session_id or "").strip())
    return cleaned or "default"


class HistoryStore:
    """Persists full chat sessions (questions, SQL, KPIs, tables, charts) as JSON files."""

    def __init__(self, history_dir: Path = HISTORY_DIR) -> None:
        self.history_dir = history_dir
        self.history_dir.mkdir(parents=True, exist_ok=True)

    def _session_path(self, session_id: str) -> Path:
        return self.history_dir / f"{_safe_session_id(session_id)}.json"

    def append_turn(
        self,
        session_id: str,
        question: str,
        response: dict[str, Any],
    ) -> dict[str, Any]:
        """Append one question + AskResponse turn to the session JSON file."""
        safe_id = _safe_session_id(session_id)
        path = self._session_path(safe_id)
        now = datetime.now(timezone.utc).isoformat()

        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                data = {}
        else:
            data = {}

        turns = list(data.get("turns") or [])
        turns.append({
            "question": question,
            "created_at": now,
            "response": response,
        })

        title = data.get("title") or question.strip()[:70]
        payload = {
            "session_id": safe_id,
            "title": title,
            "created_at": data.get("created_at") or now,
            "updated_at": now,
            "turns": turns,
        }
        path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        return payload

    def list_sessions(self) -> list[dict[str, Any]]:
        """List all saved session JSON files ordered newest first."""
        sessions: list[dict[str, Any]] = []
        for path in self.history_dir.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                turns = data.get("turns") or []
                sessions.append({
                    "session_id": data.get("session_id") or path.stem,
                    "filename": path.name,
                    "title": data.get("title") or path.stem,
                    "turn_count": len(turns),
                    "created_at": data.get("created_at") or "",
                    "updated_at": data.get("updated_at") or "",
                })
            except Exception:
                continue
        sessions.sort(key=lambda s: s.get("updated_at", ""), reverse=True)
        return sessions

    def load_session(self, session_id: str) -> dict[str, Any] | None:
        """Load one full session JSON by session_id."""
        path = self._session_path(session_id)
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None

    def get_recent_q_sql_history(
        self,
        session_id: str,
        limit: int = 3,
    ) -> list[dict[str, str]]:
        """Return last N successful {question, sql_query} pairs to restore follow-up context."""
        session = self.load_session(session_id)
        if not session:
            return []
        pairs: list[dict[str, str]] = []
        for turn in session.get("turns") or []:
            resp = turn.get("response") or {}
            if resp.get("status") == "success" and resp.get("sql_query"):
                pairs.append({
                    "question": turn.get("question", ""),
                    "sql_query": resp["sql_query"],
                })
        return pairs[-limit:]

    def delete_session(self, session_id: str) -> bool:
        """Delete a saved session JSON file if it exists."""
        path = self._session_path(session_id)
        if path.exists():
            path.unlink()
            return True
        return False
