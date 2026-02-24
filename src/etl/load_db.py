"""Backward-compatible loader entrypoint.

The project historically used `src.etl.load.load_to_postgres`. Some orchestration
layers (scripts/CLI) prefer the name `load_db` for clarity.

This module provides a small wrapper so internal APIs remain stable.
"""

from __future__ import annotations

from src.etl.load import load_to_postgres


def load_db() -> None:
    """Load raw M5 CSVs into Postgres (schema=raw)."""
    load_to_postgres()
