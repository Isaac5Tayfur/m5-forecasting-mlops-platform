"""Load raw M5 reference tables into Postgres.

We intentionally load only:
  - raw.calendar
  - raw.sell_prices

We do NOT load the wide sales tables into Postgres because the M5 sales files
contain ~1900+ day columns and PostgreSQL has a practical column limit ~1600.
Sales are read from CSV during subset creation (etl build-subset).
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pandas as pd
from sqlalchemy import text

from src.utils.config import config
from src.utils.env import get_project_root, load_env
from src.utils.db import get_engine
from src.utils.logs import logger


def _ensure_schema(engine, schema: str = "raw") -> None:
    with engine.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {schema};"))


def _create_sell_prices_table(engine) -> None:
    ddl = """
    CREATE TABLE IF NOT EXISTS raw.sell_prices (
        store_id   TEXT NOT NULL,
        item_id    TEXT NOT NULL,
        wm_yr_wk   INTEGER NOT NULL,
        sell_price DOUBLE PRECISION
    );
    """
    with engine.begin() as conn:
        conn.execute(text(ddl))


def _truncate_table(engine, full_table_name: str) -> None:
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE TABLE {full_table_name};"))


def _copy_csv_to_table(engine, csv_path: Path, full_table_name: str, has_header: bool = True) -> None:
    """Bulk-load a CSV into Postgres using COPY for performance."""
    raw_conn = engine.raw_connection()
    try:
        with raw_conn.cursor() as cur, open(csv_path, "r", encoding="utf-8") as f:
            if has_header:
                next(f)
            cur.copy_expert(
                f"COPY {full_table_name} FROM STDIN WITH (FORMAT CSV)",
                f,
            )
        raw_conn.commit()
    finally:
        raw_conn.close()


def _bool_from_env(name: str) -> bool | None:
    v = os.getenv(name)
    if v is None:
        return None
    v = v.strip().lower()
    if v in {"0", "false", "no", "off", ""}:
        return False
    if v in {"1", "true", "yes", "on"}:
        return True
    return None


def load_to_postgres(chunksize: int = 50_000) -> None:
    """Load calendar and sell_prices into Postgres schema=raw."""
    load_env(verbose=False)

    root = get_project_root()
    raw_dir = root / config["paths"]["data_raw"] / "m5"
    if not raw_dir.exists():
        raise FileNotFoundError(
            f"Raw directory not found at {raw_dir}. "
            "Run: python -m src.cli etl extract-zips"
        )

    engine = get_engine()
    _ensure_schema(engine, "raw")

    files = [
        ("calendar.csv", "calendar", ["d", "wm_yr_wk"]),
        ("sell_prices.csv", "sell_prices", ["store_id", "item_id", "wm_yr_wk"]),
    ]

    # Wide sales tables are intentionally NOT loaded into Postgres.
    logger.info(
        "Skipping sales_train_* load: Postgres has a column limit and the M5 sales file has 1900+ day columns. "
        "Sales will be read from CSV during `etl build-subset`."
    )

    # COPY is used only for the large table; can be disabled via config or env for portability.
    use_copy = bool(config.get("etl", {}).get("use_copy", True))
    env_override = _bool_from_env("ETL_USE_COPY")
    if env_override is not None:
        use_copy = env_override

    for filename, table, indexes in files:
        fpath = raw_dir / filename
        if not fpath.exists():
            raise FileNotFoundError(f"Missing required file: {fpath}")

        logger.info("Loading %s into raw.%s ...", filename, table)

        dtype_map = None
        if table == "calendar":
            dtype_map = {
                "d": "string",
                "wm_yr_wk": "int64",
                "weekday": "string",
                "wday": "int64",
                "month": "int64",
                "year": "int64",
            }
        elif table == "sell_prices":
            dtype_map = {
                "store_id": "string",
                "item_id": "string",
                "wm_yr_wk": "int64",
                "sell_price": "float64",
            }

        # Fast path for sell_prices: Postgres COPY
        if table == "sell_prices" and use_copy:
            t0 = time.time()
            try:
                _create_sell_prices_table(engine)
                _truncate_table(engine, "raw.sell_prices")
                _copy_csv_to_table(engine, fpath, "raw.sell_prices", has_header=True)

                with engine.begin() as conn:
                    rows = conn.execute(text("SELECT COUNT(*) FROM raw.sell_prices;")).scalar()

                # Composite index for joins (best-effort)
                with engine.begin() as conn:
                    try:
                        conn.execute(
                            text(
                                "CREATE INDEX IF NOT EXISTS ix_sell_prices_keys "
                                "ON raw.sell_prices (store_id, item_id, wm_yr_wk);"
                            )
                        )
                    except Exception as e:
                        logger.warning("Index creation failed for raw.sell_prices: %s", e)

                dt = time.time() - t0
                logger.info("Loaded %s rows into raw.%s via COPY in %.1fs", rows, table, dt)
                continue
            except Exception as e:
                logger.warning("COPY load failed (%s). Falling back to pandas.to_sql...", e)

        # Fallback (and calendar): chunked pandas.to_sql
        first = True
        rows = 0

        for chunk in pd.read_csv(fpath, chunksize=chunksize, dtype=dtype_map):
            chunk.columns = (
                chunk.columns.astype(str)
                .str.strip()
                .str.lower()
                .str.replace(" ", "_", regex=False)
            )
            if_exists = "replace" if first else "append"
            chunk.to_sql(
                table,
                engine,
                schema="raw",
                if_exists=if_exists,
                index=False,
                method="multi",
            )
            rows += len(chunk)
            first = False

        logger.info("Loaded %s rows into raw.%s", rows, table)

        # Create indexes (best-effort)
        with engine.begin() as conn:
            for idx_col in indexes:
                idx_name = f"idx_{table}_{idx_col}"
                try:
                    conn.execute(text(f"CREATE INDEX IF NOT EXISTS {idx_name} ON raw.{table} ({idx_col});"))
                except Exception as e:
                    logger.warning("Index creation failed for %s.%s: %s", table, idx_col, e)

    logger.info("Load to Postgres complete.")


if __name__ == "__main__":
    load_to_postgres()
