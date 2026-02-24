from __future__ import annotations

import json
import uuid
from typing import Any, Dict, Optional

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine

from src.utils.logs import logger


PROD_SCHEMA_SQL = """
CREATE SCHEMA IF NOT EXISTS prod;

CREATE TABLE IF NOT EXISTS prod.inference_requests (
  request_id UUID PRIMARY KEY,
  requested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  status TEXT NOT NULL,
  latency_ms INTEGER,
  model_name TEXT,
  model_version TEXT,
  model_stage TEXT,
  model_run_id TEXT,
  feature_version TEXT,
  as_of_date DATE,
  horizon INTEGER,
  n_series INTEGER,
  payload JSONB,
  error_message TEXT
);

CREATE INDEX IF NOT EXISTS ix_prod_requests_requested_at
  ON prod.inference_requests (requested_at DESC);

CREATE TABLE IF NOT EXISTS prod.forecasts (
  request_id UUID NOT NULL REFERENCES prod.inference_requests(request_id) ON DELETE CASCADE,
  store_id TEXT NOT NULL,
  item_id TEXT NOT NULL,
  d_int INTEGER NOT NULL,
  date DATE NOT NULL,
  yhat DOUBLE PRECISION NOT NULL,
  q10 DOUBLE PRECISION,
  q50 DOUBLE PRECISION,
  q90 DOUBLE PRECISION,
  PRIMARY KEY (request_id, store_id, item_id, d_int)
);

CREATE INDEX IF NOT EXISTS ix_prod_forecasts_series_date
  ON prod.forecasts (store_id, item_id, date);
"""


def ensure_prod_schema(engine: Engine) -> None:
    """Create prod.* tables if missing."""
    with engine.begin() as conn:
        conn.execute(text(PROD_SCHEMA_SQL))


def insert_request(
    engine: Engine,
    *,
    request_id: uuid.UUID,
    status: str,
    latency_ms: Optional[int],
    model_name: Optional[str],
    model_version: Optional[str],
    model_stage: Optional[str],
    model_run_id: Optional[str],
    feature_version: str,
    as_of_date: str,
    horizon: int,
    n_series: int,
    payload: Dict[str, Any],
    error_message: Optional[str] = None,
) -> None:
    q = text(
        """
        INSERT INTO prod.inference_requests (
          request_id, status, latency_ms, model_name, model_version, model_stage, model_run_id,
          feature_version, as_of_date, horizon, n_series, payload, error_message
        )
        VALUES (
          :request_id, :status, :latency_ms, :model_name, :model_version, :model_stage, :model_run_id,
          :feature_version, CAST(:as_of_date AS DATE), :horizon, :n_series, CAST(:payload AS JSONB), :error_message
        );
        """
    )
    with engine.begin() as conn:
        conn.execute(
            q,
            {
                "request_id": str(request_id),
                "status": status,
                "latency_ms": latency_ms,
                "model_name": model_name,
                "model_version": model_version,
                "model_stage": model_stage,
                "model_run_id": model_run_id,
                "feature_version": feature_version,
                "as_of_date": as_of_date,
                "horizon": int(horizon),
                "n_series": int(n_series),
                "payload": json.dumps(payload),
                "error_message": error_message,
            },
        )


def insert_forecasts(engine: Engine, request_id: uuid.UUID, preds: pd.DataFrame) -> None:
    """Insert forecasts rows for a given request."""
    if preds.empty:
        return
    cols = ["store_id", "item_id", "d_int", "date", "yhat", "q10", "q50", "q90"]
    for c in cols:
        if c not in preds.columns:
            preds[c] = None
    df = preds[cols].copy()
    df["request_id"] = str(request_id)

    # Use COPY-like bulk insert via pandas -> records
    rows = df.to_dict(orient="records")
    q = text(
        """
        INSERT INTO prod.forecasts (
          request_id, store_id, item_id, d_int, date, yhat, q10, q50, q90
        )
        VALUES (
          :request_id, :store_id, :item_id, :d_int, CAST(:date AS DATE), :yhat, :q10, :q50, :q90
        )
        ON CONFLICT (request_id, store_id, item_id, d_int) DO NOTHING;
        """
    )
    with engine.begin() as conn:
        conn.execute(q, rows)

