"""AST-level SQL safety guardrails, PII blocking, LIMIT enforcement, and error sanitization."""

from __future__ import annotations

import re
from dataclasses import dataclass

import sqlglot
from sqlglot import exp

DANGEROUS_KEYWORDS = {
    "INSERT",
    "UPDATE",
    "DELETE",
    "DROP",
    "ALTER",
    "TRUNCATE",
    "CREATE",
    "REPLACE",
    "GRANT",
    "REVOKE",
    "ATTACH",
    "DETACH",
    "PRAGMA",
    "COPY",
    "CALL",
    "EXEC",
    "EXECUTE",
    "MERGE",
    "VACUUM",
}

ALLOWED_ROOT_NODES = (exp.Select, exp.Union, exp.Subquery)


@dataclass
class GuardrailResult:
    """Result of validating and normalizing a candidate SQL query."""

    is_valid: bool
    safe_sql: str = ""
    error: str = ""


def _strip_string_literals_and_comments(sql: str) -> str:
    """Remove SQL comments and string literals before keyword scanning."""
    no_block = re.sub(r"/\*.*?\*/", " ", sql, flags=re.DOTALL)
    no_line = re.sub(r"--[^\n]*", " ", no_block)
    no_single = re.sub(r"'(?:''|[^'])*'", "''", no_line)
    return no_single


def _enforce_limit(parsed: exp.Expression, dialect: str, max_rows: int) -> str:
    """Ensure the top-level query has a LIMIT <= max_rows."""
    if isinstance(parsed, exp.Select):
        limit_node = parsed.args.get("limit")
        if limit_node is None:
            parsed = parsed.limit(max_rows)
        else:
            try:
                existing = int(limit_node.expression.this)
                if existing > max_rows:
                    parsed = parsed.limit(max_rows)
            except Exception:
                parsed = parsed.limit(max_rows)
        return parsed.sql(dialect=dialect)

    # For UNION / WITH / Subquery roots, check top-level limit arg if present
    limit_node = parsed.args.get("limit")
    if limit_node is None and hasattr(parsed, "limit"):
        parsed = parsed.limit(max_rows)
    elif limit_node is not None:
        try:
            existing = int(limit_node.expression.this)
            if existing > max_rows and hasattr(parsed, "limit"):
                parsed = parsed.limit(max_rows)
        except Exception:
            if hasattr(parsed, "limit"):
                parsed = parsed.limit(max_rows)
    return parsed.sql(dialect=dialect)


def validate_and_secure_sql(
    sql: str,
    dialect: str,
    blocked_columns: set[str],
    tables_with_pii: set[str] | None = None,
    max_rows: int = 500,
) -> GuardrailResult:
    """Validate that SQL is a single read-only SELECT without PII column access."""
    if not sql or not sql.strip():
        return GuardrailResult(is_valid=False, error="Empty SQL query generated.")

    raw_sql = sql.strip().rstrip(";").strip()
    cleaned_for_scan = _strip_string_literals_and_comments(raw_sql).upper()

    # Defense-in-depth keyword check
    for kw in DANGEROUS_KEYWORDS:
        if re.search(rf"\b{kw}\b", cleaned_for_scan):
            return GuardrailResult(
                is_valid=False,
                error=f"Blocked unsafe SQL keyword '{kw}'. Only read-only SELECT queries are allowed.",
            )

    try:
        statements = sqlglot.parse(raw_sql, read=dialect)
    except Exception as exc:
        return GuardrailResult(is_valid=False, error=f"SQL syntax parse error: {exc}")

    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        return GuardrailResult(
            is_valid=False,
            error="Only a single SELECT SQL statement is allowed (multiple statements rejected).",
        )

    parsed = statements[0]
    if not isinstance(parsed, ALLOWED_ROOT_NODES):
        return GuardrailResult(
            is_valid=False,
            error=f"Disallowed SQL statement type '{type(parsed).__name__}'. Only SELECT queries are permitted.",
        )

    # Check for blocked PII columns anywhere in AST
    normalized_blocked = {c.lower() for c in blocked_columns}
    for col in parsed.find_all(exp.Column):
        col_name = (col.name or "").strip().lower()
        if col_name in normalized_blocked:
            return GuardrailResult(
                is_valid=False,
                error=(
                    f"Access to protected PII column '{col_name}' is blocked. "
                    "Rewrite the query using only non-PII columns."
                ),
            )

    # Block SELECT * on tables that contain PII columns (unless inside COUNT(*))
    pii_tables_lower = {t.lower() for t in (tables_with_pii or set())}
    referenced_tables = {
        (tbl.name or "").strip().lower()
        for tbl in parsed.find_all(exp.Table)
        if tbl.name
    }
    alias_to_table: dict[str, str] = {}
    for tbl in parsed.find_all(exp.Table):
        if tbl.name:
            tname = tbl.name.strip().lower()
            alias = (tbl.alias or "").strip().lower()
            if alias:
                alias_to_table[alias] = tname

    for star in parsed.find_all(exp.Star):
        # Allow COUNT(*) — star parent is Count
        if isinstance(star.parent, exp.Count):
            continue
        # Check qualified table.* or bare SELECT *
        parent = star.parent
        if isinstance(parent, exp.Column) and parent.table:
            target = alias_to_table.get(parent.table.lower(), parent.table.lower())
            if target in pii_tables_lower:
                return GuardrailResult(
                    is_valid=False,
                    error=(
                        f"Cannot use '{parent.table}.*' because table '{target}' contains protected PII columns. "
                        "Explicitly list only allowed non-PII columns."
                    ),
                )
        elif referenced_tables & pii_tables_lower:
            blocked_hit = sorted(referenced_tables & pii_tables_lower)
            return GuardrailResult(
                is_valid=False,
                error=(
                    f"Cannot use 'SELECT *' on table(s) {blocked_hit} containing protected PII columns. "
                    "Explicitly list only allowed non-PII columns."
                ),
            )

    safe_sql = _enforce_limit(parsed, dialect=dialect, max_rows=max_rows)
    return GuardrailResult(is_valid=True, safe_sql=safe_sql)


def sanitize_error_for_mode_b(error_message: str) -> str:
    """Strip quoted literals from runtime DB errors so Mode B never leaks row data to Gemini."""
    sanitized = re.sub(r"'[^']*'", "'<redacted>'", error_message)
    sanitized = re.sub(r'"[^"]*"', '"<redacted>"', sanitized)
    return sanitized[:500]
