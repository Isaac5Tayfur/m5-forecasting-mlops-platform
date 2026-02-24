"""Database utilities.

Centralizes Postgres connection settings for both Local and Docker execution.

- Local (Python on host, Postgres in Docker): POSTGRES_HOST=localhost
- Docker Compose (app container): POSTGRES_HOST=postgres (service name)
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from src.utils.env import load_env


@dataclass(frozen=True)
class PostgresSettings:
    host: str = "localhost"
    port: int = 5432
    user: str = "m5"
    password: str = "m5"
    db: str = "m5"

    @property
    def url(self) -> str:
        return f"postgresql://{self.user}:{self.password}@{self.host}:{self.port}/{self.db}"


def load_settings() -> PostgresSettings:
    """Load settings from environment (optionally populated via .env)."""
    load_env()

    host = os.getenv("POSTGRES_HOST", "localhost")
    port = int(os.getenv("POSTGRES_PORT", "5432"))
    user = os.getenv("POSTGRES_USER", "m5")
    password = os.getenv("POSTGRES_PASSWORD", "m5")
    db = os.getenv("POSTGRES_DB", "m5")
    return PostgresSettings(host=host, port=port, user=user, password=password, db=db)


def get_db_url() -> str:
    """Return the SQLAlchemy Postgres URL."""
    return load_settings().url


def get_engine(echo: bool = False) -> Engine:
    """Return a SQLAlchemy engine using env-driven settings."""
    return create_engine(get_db_url(), echo=echo, future=True)
