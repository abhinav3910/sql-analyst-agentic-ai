"""Ensure pytest always tests against the local SQLite demo DB regardless of .env DATABASE_URL."""

from __future__ import annotations

import os
from pathlib import Path

SAMPLE_DB = (Path(__file__).resolve().parent.parent / "sample_data" / "retail_demo.db").as_posix()
os.environ["DATABASE_URL"] = f"sqlite:///{SAMPLE_DB}"
