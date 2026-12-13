"""Database & CSV/Excel connector with 2-step schema inspection and read-only execution."""

from __future__ import annotations

import hashlib
import re
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine

from app.config import DATA_DIR, settings
from app.sample_data_seed import ensure_sample_data


def _sanitize_identifier(name: str) -> str:
    """Convert filename or spreadsheet column name into a clean SQL identifier."""
    cleaned = re.sub(r"[^a-zA-Z0-9_]+", "_", name.strip().lower()).strip("_")
    if not cleaned:
        cleaned = "col"
    if cleaned[0].isdigit():
        cleaned = f"t_{cleaned}"
    return cleaned


class DatabaseManager:
    """Manages active SQLAlchemy or DuckDB (CSV/Excel) connection safely."""

    def __init__(self) -> None:
        ensure_sample_data(force=False)
        self.source_type: str = "sqlalchemy"  # "sqlalchemy" | "duckdb"
        self.source_label: str = "sample_data/retail_demo.db"
        self.dialect: str = "sqlite"
        self._engine: Engine | None = None
        self._duckdb_path: Path = DATA_DIR / "uploads.duckdb"
        self._executor = ThreadPoolExecutor(max_workers=4)

        default_url = settings.resolve_database_url()
        self.connect_url(default_url, label="Demo Retail DB (retail_demo.db)")

    def connect_url(self, database_url: str, label: str | None = None) -> dict[str, Any]:
        """Connect to SQLite, PostgreSQL, or MySQL via SQLAlchemy."""
        resolved = settings.resolve_database_url(database_url)
        connect_args = {"check_same_thread": False} if resolved.startswith("sqlite") else {}
        engine = create_engine(resolved, pool_pre_ping=True, connect_args=connect_args)

        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))

        if self._engine is not None:
            self._engine.dispose()

        self._engine = engine
        self.source_type = "sqlalchemy"
        dialect_name = engine.dialect.name.lower()
        if "postgres" in dialect_name:
            self.dialect = "postgres"
        elif "mysql" in dialect_name:
            self.dialect = "mysql"
        else:
            self.dialect = "sqlite"
        self.source_label = label or self._mask_url(resolved)
        return self.get_status()

    def load_tabular_bytes(self, filename: str, content: bytes) -> dict[str, Any]:
        """Load an uploaded CSV or Excel file into DuckDB as queryable SQL table(s)."""
        suffix = Path(filename).suffix.lower()
        tmp_path = DATA_DIR / f"_upload_tmp{suffix}"
        tmp_path.write_bytes(content)

        loaded_tables: list[str] = []
        con = duckdb.connect(str(self._duckdb_path))
        try:
            if suffix == ".csv":
                df = pd.read_csv(tmp_path)
                table_name = _sanitize_identifier(Path(filename).stem)
                df.columns = [_sanitize_identifier(str(c)) for c in df.columns]
                con.register("df_view", df)
                con.execute(f'CREATE OR REPLACE TABLE "{table_name}" AS SELECT * FROM df_view')
                loaded_tables.append(table_name)
            elif suffix in {".xlsx", ".xls"}:
                sheets = pd.read_excel(tmp_path, sheet_name=None)
                base_name = _sanitize_identifier(Path(filename).stem)
                for sheet_name, df in sheets.items():
                    if df.empty and len(df.columns) == 0:
                        continue
                    tname = (
                        base_name
                        if len(sheets) == 1
                        else f"{base_name}_{_sanitize_identifier(str(sheet_name))}"
                    )
                    df.columns = [_sanitize_identifier(str(c)) for c in df.columns]
                    con.register("df_view", df)
                    con.execute(f'CREATE OR REPLACE TABLE "{tname}" AS SELECT * FROM df_view')
                    loaded_tables.append(tname)
            else:
                raise ValueError("Unsupported file format. Please upload .csv, .xlsx, or .xls.")
        finally:
            con.close()
            if tmp_path.exists():
                tmp_path.unlink()

        if not loaded_tables:
            raise ValueError("Uploaded file contained no non-empty sheets or tables.")

        self.source_type = "duckdb"
        self.dialect = "duckdb"
        self.source_label = f"Uploaded File ({filename})"
        return {**self.get_status(), "loaded_tables": loaded_tables}

    @staticmethod
    def _mask_url(url: str) -> str:
        return re.sub(r"://([^:]+):([^@]+)@", r"://\1:***@", url)

    def get_status(self) -> dict[str, Any]:
        """Return active connection metadata and table summary."""
        tables = self.list_tables(settings.blocked_columns_set())
        return {
            "source_type": self.source_type,
            "source_label": self.source_label,
            "dialect": self.dialect,
            "table_count": len(tables),
            "tables": tables,
            "schema_fingerprint": self.get_schema_fingerprint(),
        }

    def list_tables(self, blocked_columns: set[str]) -> list[dict[str, Any]]:
        """Step 1 of 2-step schema inspection: list tables, row counts, and non-PII column names."""
        blocked = {c.lower() for c in blocked_columns}
        result: list[dict[str, Any]] = []

        if self.source_type == "duckdb":
            con = duckdb.connect(str(self._duckdb_path), read_only=True)
            try:
                rows = con.execute(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = 'main' ORDER BY table_name"
                ).fetchall()
                for (tname,) in rows:
                    cols_info = con.execute(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema = 'main' AND table_name = ? ORDER BY ordinal_position",
                        [tname],
                    ).fetchall()
                    all_cols = [c[0] for c in cols_info]
                    visible = [c for c in all_cols if c.lower() not in blocked]
                    hidden_count = len(all_cols) - len(visible)
                    rc = con.execute(f'SELECT COUNT(*) FROM "{tname}"').fetchone()[0]
                    result.append({
                        "table_name": tname,
                        "row_count": int(rc),
                        "columns": visible,
                        "hidden_pii_count": hidden_count,
                    })
            finally:
                con.close()
            return result

        assert self._engine is not None
        insp = inspect(self._engine)
        with self._engine.connect() as conn:
            for tname in sorted(insp.get_table_names()):
                cols = [c["name"] for c in insp.get_columns(tname)]
                visible = [c for c in cols if c.lower() not in blocked]
                hidden_count = len(cols) - len(visible)
                try:
                    rc = conn.execute(text(f'SELECT COUNT(*) FROM "{tname}"')).scalar() or 0
                except Exception:
                    rc = 0
                result.append({
                    "table_name": tname,
                    "row_count": int(rc),
                    "columns": visible,
                    "hidden_pii_count": hidden_count,
                })
        return result

    def get_detailed_schema(
        self,
        table_names: list[str],
        blocked_columns: set[str],
    ) -> tuple[str, set[str]]:
        """Step 2 of 2-step schema inspection: return detailed DDL-like text + PII table set."""
        blocked = {c.lower() for c in blocked_columns}
        tables_with_pii: set[str] = set()
        lines: list[str] = []

        if self.source_type == "duckdb":
            con = duckdb.connect(str(self._duckdb_path), read_only=True)
            try:
                for tname in table_names:
                    cols_info = con.execute(
                        "SELECT column_name, data_type FROM information_schema.columns "
                        "WHERE table_schema = 'main' AND table_name = ? ORDER BY ordinal_position",
                        [tname],
                    ).fetchall()
                    if not cols_info:
                        continue
                    col_defs = []
                    hidden = 0
                    for cname, ctype in cols_info:
                        if cname.lower() in blocked:
                            hidden += 1
                            tables_with_pii.add(tname.lower())
                        else:
                            col_defs.append(f"  - {cname} ({ctype})")
                    rc = con.execute(f'SELECT COUNT(*) FROM "{tname}"').fetchone()[0]
                    header = f"TABLE {tname} (~{rc} rows)"
                    if hidden:
                        header += f" [{hidden} PII column(s) hidden & blocked]"
                    lines.append(header)
                    lines.extend(col_defs)
            finally:
                con.close()
            return "\n".join(lines), tables_with_pii

        assert self._engine is not None
        insp = inspect(self._engine)
        existing_tables = set(insp.get_table_names())
        for tname in table_names:
            if tname not in existing_tables:
                continue
            cols = insp.get_columns(tname)
            fks = insp.get_foreign_keys(tname)
            pks = set(insp.get_pk_constraint(tname).get("constrained_columns") or [])
            col_defs = []
            hidden = 0
            for c in cols:
                cname = c["name"]
                if cname.lower() in blocked:
                    hidden += 1
                    tables_with_pii.add(tname.lower())
                    continue
                pk_tag = " [PK]" if cname in pks else ""
                col_defs.append(f"  - {cname} ({c['type']}){pk_tag}")
            fk_notes = []
            for fk in fks:
                constrained = ", ".join(fk.get("constrained_columns") or [])
                ref_tbl = fk.get("referred_table", "")
                ref_cols = ", ".join(fk.get("referred_columns") or [])
                if constrained and ref_tbl:
                    fk_notes.append(f"  * FK ({constrained}) -> {ref_tbl}({ref_cols})")

            header = f"TABLE {tname}"
            if hidden:
                header += f" [{hidden} PII column(s) hidden & blocked]"
            lines.append(header)
            lines.extend(col_defs)
            lines.extend(fk_notes)

        return "\n".join(lines), tables_with_pii

    def get_schema_fingerprint(self) -> str:
        """Stable hash of current table & column names for matching learned queries."""
        tables = self.list_tables(set())
        sig = "|".join(f"{t['table_name']}:{','.join(t['columns'])}" for t in tables)
        return hashlib.sha256(sig.encode("utf-8")).hexdigest()[:16]

    def _run_query_sync(self, sql: str) -> tuple[list[str], list[dict[str, Any]]]:
        if self.source_type == "duckdb":
            con = duckdb.connect(str(self._duckdb_path), read_only=True)
            try:
                rel = con.execute(sql)
                cols = [d[0] for d in (rel.description or [])]
                raw_rows = rel.fetchall()
                rows = [dict(zip(cols, self._normalize_row(r))) for r in raw_rows]
                return cols, rows
            finally:
                con.close()

        assert self._engine is not None
        with self._engine.connect() as conn:
            if self.dialect == "sqlite":
                conn.execute(text("PRAGMA query_only = ON"))
            elif self.dialect in {"postgres", "mysql"}:
                try:
                    conn.execute(text("SET TRANSACTION READ ONLY"))
                except Exception:
                    pass
            res = conn.execute(text(sql))
            cols = list(res.keys())
            rows = [dict(zip(cols, self._normalize_row(r))) for r in res.fetchall()]
            return cols, rows

    @staticmethod
    def _normalize_row(row: Any) -> list[Any]:
        out: list[Any] = []
        for val in row:
            if hasattr(val, "isoformat"):
                out.append(val.isoformat())
            elif isinstance(val, (bytes, bytearray)):
                out.append(val.decode("utf-8", errors="replace"))
            else:
                out.append(val)
        return out

    def execute_readonly_sql(
        self,
        sql: str,
        timeout_seconds: int | None = None,
    ) -> tuple[list[str], list[dict[str, Any]], int]:
        """Execute a validated read-only SQL query with timeout; returns (cols, rows, latency_ms)."""
        timeout = timeout_seconds or settings.query_timeout_seconds
        start = time.perf_counter()
        future = self._executor.submit(self._run_query_sync, sql)
        try:
            cols, rows = future.result(timeout=timeout)
        except FuturesTimeoutError as exc:
            raise TimeoutError(
                f"Query timed out after {timeout}s. Try narrowing the date range or simplifying joins."
            ) from exc
        latency_ms = int((time.perf_counter() - start) * 1000)
        return cols, rows, latency_ms


def compute_kpis(columns: list[str], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Compute deterministic KPI cards directly in Python (keeps Mode B 100% row-private)."""
    kpis: list[dict[str, Any]] = [{"label": "Rows Returned", "value": len(rows)}]
    if not rows:
        return kpis

    numeric_added = 0
    for col in columns:
        if col.lower().endswith("_id") or col.lower() == "id":
            continue
        nums = [
            float(r[col])
            for r in rows
            if isinstance(r.get(col), (int, float)) and not isinstance(r.get(col), bool)
        ]
        if len(nums) == len(rows) and len(nums) > 0:
            total = sum(nums)
            avg = total / len(nums)
            pretty_col = col.replace("_", " ").title()
            kpis.append({"label": f"Total {pretty_col}", "value": round(total, 2)})
            if len(rows) > 1:
                kpis.append({"label": f"Avg {pretty_col}", "value": round(avg, 2)})
            numeric_added += 1
            if numeric_added >= 2:
                break

    return kpis
