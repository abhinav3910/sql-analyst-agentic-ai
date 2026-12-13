"""Container entrypoint: seeds Postgres demo tables if empty, then launches uvicorn."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from sqlalchemy import create_engine, inspect

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.config import settings  # noqa: E402
from scripts.seed_postgres import ensure_postgres_database, seed_tables_from_sqlite  # noqa: E402


def wait_and_seed_if_needed() -> None:
    db_url = settings.database_url.strip()
    if "postgres" not in db_url.lower():
        return

    if os.environ.get("AUTO_SEED_DEMO", "true").lower() != "true":
        return

    for attempt in range(1, 21):
        try:
            ensure_postgres_database(db_url)
            engine = create_engine(db_url)
            try:
                existing = set(inspect(engine).get_table_names())
            finally:
                engine.dispose()

            if "customers" not in existing:
                print("[INIT] Empty PostgreSQL DB detected — seeding retail_demo tables...")
                seed_tables_from_sqlite(db_url)
            else:
                print("[OK] PostgreSQL tables already present — skipping seed.")
            return
        except Exception as exc:
            print(f"[WAIT {attempt}/20] Waiting for PostgreSQL ({exc})...")
            time.sleep(2)

    print("[WARN] Could not reach PostgreSQL during container init; starting uvicorn anyway.")


def main() -> None:
    wait_and_seed_if_needed()
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000)


if __name__ == "__main__":
    main()
