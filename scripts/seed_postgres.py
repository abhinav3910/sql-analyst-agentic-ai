"""Idempotent PostgreSQL seeder for SQL Analyst v1 (works with local pgAdmin or Podman/Docker Postgres).

What it does:
1. Reads DATABASE_URL from sql-analyst/.env (or --url CLI argument).
2. Connects to PostgreSQL's `postgres` maintenance DB:
   - If the target DB (e.g. `retail_demo`) does NOT exist -> creates it.
   - If it ALREADY exists -> keeps it and proceeds to table creation & seeding.
3. Creates all 5 tables with proper PRIMARY KEY and FOREIGN KEY constraints,
   then copies all rows from sample_data/retail_demo.db cleanly.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.config import settings  # noqa: E402
from app.sample_data_seed import ensure_sample_data  # noqa: E402

DEFAULT_PG_URL = "postgresql+psycopg2://postgres:123456@localhost:5432/retail_demo"

PG_DDL = """
DROP TABLE IF EXISTS refunds CASCADE;
DROP TABLE IF EXISTS order_items CASCADE;
DROP TABLE IF EXISTS orders CASCADE;
DROP TABLE IF EXISTS products CASCADE;
DROP TABLE IF EXISTS customers CASCADE;

CREATE TABLE customers (
    customer_id INTEGER PRIMARY KEY,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL,
    phone TEXT NOT NULL,
    city TEXT NOT NULL,
    region TEXT NOT NULL,
    segment TEXT NOT NULL,
    is_test INTEGER NOT NULL DEFAULT 0,
    signup_date TEXT NOT NULL
);

CREATE TABLE products (
    product_id INTEGER PRIMARY KEY,
    product_name TEXT NOT NULL,
    category TEXT NOT NULL,
    unit_price DOUBLE PRECISION NOT NULL,
    cost_price DOUBLE PRECISION NOT NULL
);

CREATE TABLE orders (
    order_id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers(customer_id),
    order_date TEXT NOT NULL,
    status TEXT NOT NULL,
    payment_method TEXT NOT NULL,
    discount_amount DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    total_amount DOUBLE PRECISION NOT NULL
);

CREATE TABLE order_items (
    item_id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES orders(order_id),
    product_id INTEGER NOT NULL REFERENCES products(product_id),
    quantity INTEGER NOT NULL,
    line_total DOUBLE PRECISION NOT NULL
);

CREATE TABLE refunds (
    refund_id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES orders(order_id),
    refund_date TEXT NOT NULL,
    reason TEXT NOT NULL,
    refund_amount DOUBLE PRECISION NOT NULL
);
"""


def ensure_postgres_database(pg_url_str: str) -> None:
    """Create the target PostgreSQL database if it does not already exist."""
    url = make_url(pg_url_str)
    if "postgres" not in url.drivername.lower():
        raise ValueError(
            f"Expected a PostgreSQL URL, got '{url.drivername}'. "
            f"Example: {DEFAULT_PG_URL}"
        )

    target_db = url.database
    if not target_db:
        raise ValueError("Database name is missing in PostgreSQL URL.")

    admin_url = url.set(database="postgres")
    admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        with admin_engine.connect() as conn:
            exists = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :db"),
                {"db": target_db},
            ).scalar()
            if exists:
                print(f"[OK] Database '{target_db}' already exists.")
            else:
                safe_db = target_db.replace('"', '""')
                conn.execute(text(f'CREATE DATABASE "{safe_db}"'))
                print(f"[CREATED] Database '{target_db}' created successfully.")
    finally:
        admin_engine.dispose()


def seed_tables_from_sqlite(pg_url_str: str) -> None:
    """Create the 5 retail_demo tables (with PK/FK) and copy all rows from SQLite."""
    sqlite_path, _ = ensure_sample_data(force=False)
    sqlite_conn = sqlite3.connect(str(sqlite_path))
    sqlite_conn.row_factory = sqlite3.Row

    pg_engine = create_engine(pg_url_str)
    try:
        with pg_engine.begin() as pg_conn:
            for stmt in [s.strip() for s in PG_DDL.split(";") if s.strip()]:
                pg_conn.execute(text(stmt))

            tables = ["customers", "products", "orders", "order_items", "refunds"]
            for table in tables:
                rows = [dict(r) for r in sqlite_conn.execute(f"SELECT * FROM {table}").fetchall()]
                if not rows:
                    continue
                cols = list(rows[0].keys())
                col_list = ", ".join(cols)
                val_list = ", ".join(f":{c}" for c in cols)
                insert_sql = text(f"INSERT INTO {table} ({col_list}) VALUES ({val_list})")
                pg_conn.execute(insert_sql, rows)
                print(f"[SEEDED] {table}: {len(rows)} rows inserted.")
    finally:
        sqlite_conn.close()
        pg_engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Create & seed retail_demo in PostgreSQL.")
    parser.add_argument(
        "--url",
        default=None,
        help="PostgreSQL SQLAlchemy URL. Defaults to DATABASE_URL in .env (if Postgres) or localhost default.",
    )
    args = parser.parse_args()

    url = args.url
    if not url:
        env_url = settings.database_url.strip()
        url = env_url if "postgres" in env_url.lower() else DEFAULT_PG_URL

    print(f"Target PostgreSQL URL: {url.replace(make_url(url).password or '', '***')}")
    ensure_postgres_database(url)
    seed_tables_from_sqlite(url)
    print("\nDone! Refresh Tables in pgAdmin (Databases -> retail_demo -> Schemas -> public -> Tables).")


if __name__ == "__main__":
    main()
