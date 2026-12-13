"""Where the checkout is, for the files the running code reads from it
(`alembic.ini` when the schema migrates at startup)."""

from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
