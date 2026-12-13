"""Self-improving knowledge store: business rules, verified query memory, self-correction lessons, and audit logs."""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import DATA_DIR

MEMORY_DB_PATH = DATA_DIR / "analyst_memory.db"

STOPWORDS = {
    "the", "a", "an", "is", "are", "was", "were", "what", "which", "who",
    "show", "me", "give", "get", "list", "all", "for", "of", "in", "on",
    "to", "by", "from", "with", "and", "or", "how", "many", "much", "top",
    "last", "this", "find", "please", "can", "you", "tell",
}


def _tokenize(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z0-9_]+", text.lower())
        if len(tok) > 1 and tok not in STOPWORDS
    }


class LearningStore:
    """SQLite-backed store enabling the SQL Analyst to improve itself over time."""

    def __init__(self, db_path: Path = MEMORY_DB_PATH) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS business_rules (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    rule_text TEXT NOT NULL UNIQUE,
                    category TEXT NOT NULL DEFAULT 'business_rule',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS learned_queries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    schema_fingerprint TEXT NOT NULL,
                    question TEXT NOT NULL,
                    sql_query TEXT NOT NULL,
                    chart_type TEXT NOT NULL DEFAULT 'table',
                    x_col TEXT,
                    y_col TEXT,
                    source TEXT NOT NULL DEFAULT 'auto_verified',
                    success_count INTEGER NOT NULL DEFAULT 1,
                    upvotes INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL,
                    UNIQUE(schema_fingerprint, question)
                );

                CREATE TABLE IF NOT EXISTS learned_lessons (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    schema_fingerprint TEXT NOT NULL,
                    error_pattern TEXT NOT NULL,
                    lesson_text TEXT NOT NULL,
                    hit_count INTEGER NOT NULL DEFAULT 1,
                    updated_at TEXT NOT NULL,
                    UNIQUE(schema_fingerprint, lesson_text)
                );

                CREATE TABLE IF NOT EXISTS audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    llm_provider TEXT NOT NULL,
                    model_name TEXT NOT NULL,
                    question TEXT NOT NULL,
                    sql_query TEXT,
                    status TEXT NOT NULL,
                    retries_used INTEGER NOT NULL DEFAULT 0,
                    row_count INTEGER NOT NULL DEFAULT 0,
                    latency_ms INTEGER NOT NULL DEFAULT 0,
                    error_message TEXT
                );
                """
            )
            existing_rules = conn.execute("SELECT COUNT(*) FROM business_rules").fetchone()[0]
            if existing_rules == 0:
                now = datetime.now(timezone.utc).isoformat()
                starter_rules = [
                    (
                        "Exclude test customers (customers.is_test = 1) from revenue, order, and customer analytics unless explicitly requested.",
                        "demo_rule",
                        now,
                    ),
                    (
                        "For net revenue or valid sales in retail_demo, include orders with status IN ('completed', 'shipped') and exclude 'cancelled' or 'refunded' unless asked about cancellations/refunds.",
                        "demo_rule",
                        now,
                    ),
                ]
                conn.executemany(
                    "INSERT OR IGNORE INTO business_rules (rule_text, category, created_at) VALUES (?, ?, ?)",
                    starter_rules,
                )

    # --- Business Rules ---
    def list_rules(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, rule_text, category, created_at FROM business_rules ORDER BY id DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def add_rule(self, rule_text: str, category: str = "business_rule") -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO business_rules (rule_text, category, created_at) VALUES (?, ?, ?)",
                (rule_text.strip(), category, now),
            )
            row = conn.execute(
                "SELECT id, rule_text, category, created_at FROM business_rules WHERE rule_text = ?",
                (rule_text.strip(),),
            ).fetchone()
            return dict(row)

    def delete_rule(self, rule_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM business_rules WHERE id = ?", (rule_id,))

    # --- Verified Query Memory (Few-shot self-improvement) ---
    def save_verified_query(
        self,
        schema_fingerprint: str,
        question: str,
        sql_query: str,
        chart_type: str = "table",
        x_col: str | None = None,
        y_col: str | None = None,
        source: str = "auto_verified",
        upvote: bool = False,
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        up_inc = 1 if upvote else 0
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO learned_queries
                    (schema_fingerprint, question, sql_query, chart_type, x_col, y_col, source, success_count, upvotes, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                ON CONFLICT(schema_fingerprint, question) DO UPDATE SET
                    sql_query = excluded.sql_query,
                    chart_type = excluded.chart_type,
                    x_col = excluded.x_col,
                    y_col = excluded.y_col,
                    source = CASE WHEN excluded.source = 'user_upvoted' THEN 'user_upvoted' ELSE learned_queries.source END,
                    success_count = learned_queries.success_count + 1,
                    upvotes = learned_queries.upvotes + ?,
                    updated_at = excluded.updated_at
                """,
                (
                    schema_fingerprint,
                    question.strip(),
                    sql_query.strip(),
                    chart_type,
                    x_col,
                    y_col,
                    source,
                    up_inc,
                    now,
                    up_inc,
                ),
            )

    def find_similar_queries(
        self,
        schema_fingerprint: str,
        question: str,
        limit: int = 3,
    ) -> list[dict[str, Any]]:
        q_tokens = _tokenize(question)
        if not q_tokens:
            return []

        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT question, sql_query, chart_type, x_col, y_col, success_count, upvotes, source
                FROM learned_queries
                WHERE schema_fingerprint = ?
                ORDER BY upvotes DESC, success_count DESC, updated_at DESC
                LIMIT 50
                """,
                (schema_fingerprint,),
            ).fetchall()

        scored: list[tuple[float, dict[str, Any]]] = []
        for r in rows:
            item = dict(r)
            item_tokens = _tokenize(item["question"])
            if not item_tokens:
                continue
            overlap = len(q_tokens & item_tokens) / max(1, len(q_tokens | item_tokens))
            bonus = 0.15 if item["upvotes"] > 0 else 0.0
            score = overlap + bonus
            if overlap > 0.15:
                scored.append((score, item))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [item for _, item in scored[:limit]]

    # --- Self-Correction Lessons ---
    def record_lesson(
        self,
        schema_fingerprint: str,
        error_pattern: str,
        lesson_text: str,
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO learned_lessons (schema_fingerprint, error_pattern, lesson_text, hit_count, updated_at)
                VALUES (?, ?, ?, 1, ?)
                ON CONFLICT(schema_fingerprint, lesson_text) DO UPDATE SET
                    hit_count = learned_lessons.hit_count + 1,
                    updated_at = excluded.updated_at
                """,
                (schema_fingerprint, error_pattern[:200], lesson_text.strip()[:500], now),
            )

    def get_lessons(self, schema_fingerprint: str, limit: int = 5) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, error_pattern, lesson_text, hit_count, updated_at
                FROM learned_lessons
                WHERE schema_fingerprint = ?
                ORDER BY hit_count DESC, updated_at DESC
                LIMIT ?
                """,
                (schema_fingerprint, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_knowledge_summary(self, schema_fingerprint: str) -> dict[str, Any]:
        with self._connect() as conn:
            lq_count = conn.execute(
                "SELECT COUNT(*) FROM learned_queries WHERE schema_fingerprint = ?",
                (schema_fingerprint,),
            ).fetchone()[0]
            ll_count = conn.execute(
                "SELECT COUNT(*) FROM learned_lessons WHERE schema_fingerprint = ?",
                (schema_fingerprint,),
            ).fetchone()[0]
            recent_queries = conn.execute(
                "SELECT id, question, sql_query, upvotes, success_count, source FROM learned_queries "
                "WHERE schema_fingerprint = ? ORDER BY upvotes DESC, updated_at DESC LIMIT 10",
                (schema_fingerprint,),
            ).fetchall()
        return {
            "rules": self.list_rules(),
            "learned_queries_count": int(lq_count),
            "learned_lessons_count": int(ll_count),
            "learned_queries": [dict(r) for r in recent_queries],
            "learned_lessons": self.get_lessons(schema_fingerprint, limit=10),
        }

    # --- Audit Trail ---
    def log_query(
        self,
        session_id: str,
        mode: str,
        llm_provider: str,
        model_name: str,
        question: str,
        sql_query: str,
        status: str,
        retries_used: int = 0,
        row_count: int = 0,
        latency_ms: int = 0,
        error_message: str | None = None,
    ) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO audit_logs
                    (created_at, session_id, mode, llm_provider, model_name, question,
                     sql_query, status, retries_used, row_count, latency_ms, error_message)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now,
                    session_id,
                    mode,
                    llm_provider,
                    model_name,
                    question,
                    sql_query,
                    status,
                    retries_used,
                    row_count,
                    latency_ms,
                    error_message,
                ),
            )
            return int(cur.lastrowid)

    def list_audit_logs(self, limit: int = 25) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]
