"""Batch prediction pipeline.

Produces:
  - outputs/predictions/preds_asof_<YYYY-MM-DD>_fv_<vX>.parquet
  - outputs/predictions/preds_latest.parquet

The "latest" file is used by the dashboard and monitoring.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Optional

import joblib
import pandas as pd

from src.data.helpers import get_future_skeleton
from src.serving.inference import predict_batch
from src.utils.config import config
from src.utils.db import get_engine
from src.utils.env import get_project_root
from src.utils.logs import logger
from src.serving.model_loader import load_model_bundle
from src.registry.mlflow_registry import get_registry_config

def _get_production_ref() -> str:
    """
    Canonical production reference for this project.

    It may be:
      - an alias (recommended): "prod"
      - a legacy stage (optional): "Production"

    We fail-fast if missing to avoid silently serving the wrong model.
    """
    ref = str(get_registry_config().stage_production or "").strip()
    if not ref:
        raise ValueError(
            "Missing config: model_registry.stage_production. "
            "Set it in configs/default.yaml, e.g. 'prod' (alias) or 'Production' (legacy stage)."
        )
    return ref


def _as_of_to_cutoff_d_int(as_of_date: str) -> int:
    """Map YYYY-MM-DD to M5 cutoff d_int using raw.calendar."""
    from sqlalchemy import text
    from sqlalchemy.exc import SQLAlchemyError
    from src.utils.db import get_engine

    engine = get_engine()
    try:
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT d FROM raw.calendar WHERE date = :dt LIMIT 1;"),
                {"dt": as_of_date},
            ).fetchone()
    except SQLAlchemyError as e:
        raise RuntimeError(
            f"Could not map as_of_date={as_of_date} via raw.calendar due to a database error. "
            "Ensure Postgres is reachable and raw.calendar is populated."
        ) from e

    if row is None or row[0] is None:
        raise ValueError(f"as_of_date={as_of_date} not found in raw.calendar")

    d_str = str(row[0])  # expected 'd_XXXX'
    if not d_str.startswith("d_"):
        raise ValueError(f"Unexpected raw.calendar.d value: {d_str}")

    return int(d_str.split("_", 1)[1])


def _read_model_run_id(artifact_dir: Path) -> Optional[str]:
    meta_path = artifact_dir / "metadata.json"
    if not meta_path.exists():
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        return meta.get("run_id")
    except Exception:
        return None


def batch_serving_pipeline(as_of_date: str, feature_version: str = "v1") -> None:
    """Run batch inference for a given as-of-date (YYYY-MM-DD)."""
    logger.info(
        "Starting Batch Serving for as_of_date=%s (feature_version=%s) ...",
        as_of_date,
        feature_version,
    )

    root = get_project_root()

    # Paths
    artifact_dir = root / Path(config["paths"]["model_artifacts"]) / "current"
    point_path = artifact_dir / "lgbm_point.pkl"

    if not point_path.exists():
        raise FileNotFoundError(
            f"Point model not found at {point_path}. Run: python -m src.cli train lgbm"
        )

    features_path = root / Path(config["paths"]["data_features"]) / f"features_{feature_version}.parquet"
    if not features_path.exists():
        raise FileNotFoundError(
            f"Features not found at {features_path}. Run: python -m src.cli features build --version {feature_version}"
        )

    # 1) Load models (Registry preferred; production ref may be alias "prod" or legacy stage "Production")
    prod_ref = _get_production_ref()
    loaded = load_model_bundle(prefer_registry=True, artifact_dir=artifact_dir, stage=prod_ref)
    model_bundle = loaded.bundle
    model_meta = loaded.meta

    # 2) Load features (long format)
    df_full = pd.read_parquet(features_path)

    required_cols = {"store_id", "item_id", "d_int", "date", "sales"}
    missing = required_cols - set(df_full.columns)
    if missing:
        raise ValueError(f"features file is missing required columns: {sorted(missing)}")

    # 3) Compute horizon in d_int
    cutoff_d = _as_of_to_cutoff_d_int(as_of_date)
    horizon = int(config.get("horizon", 28))

    start_d = cutoff_d + 1
    end_d = start_d + horizon - 1
    logger.info("Inference horizon: d_int %s..%s", start_d, end_d)

    # 4) History up to cutoff
    df_history = df_full[df_full["d_int"] <= cutoff_d].copy()
    if df_history.empty:
        raise RuntimeError(f"History is empty for cutoff_d={cutoff_d} (as_of_date={as_of_date})")

    series_pairs = df_history[["store_id", "item_id"]].drop_duplicates()

    # 5) Future skeleton from DB joins (calendar + sell_prices)
    df_future = get_future_skeleton(start_d=start_d, end_d=end_d, series_pairs=series_pairs)
    if df_future.empty:
        raise RuntimeError("Future skeleton returned empty dataframe.")

    # 6) Predict
    preds = predict_batch(
        model_bundle=model_bundle,
        df_history_long=df_history,
        df_future_skeleton=df_future,
        start_d=start_d,
        end_d=end_d,
    )
    if preds.empty:
        raise RuntimeError("Prediction returned empty dataframe.")

    # 7) Add metadata and save
    preds = preds.copy()
    preds["as_of_date"] = as_of_date
    preds["created_at_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    preds["feature_version"] = feature_version
    run_id = model_meta.get("run_id") or _read_model_run_id(artifact_dir)
    preds["model_source"] = model_meta.get("source")
    preds["model_stage"] = model_meta.get("stage")
    preds["model_name"] = model_meta.get("model_name")
    preds["model_version"] = model_meta.get("model_version")
    preds["model_run_id"] = run_id
    preds["model_ref"] = prod_ref

    out_dir = root / Path(config["paths"]["outputs"]) / "predictions"
    out_dir.mkdir(parents=True, exist_ok=True)

    out_asof = out_dir / f"preds_asof_{as_of_date}_fv_{feature_version}.parquet"
    out_latest = out_dir / "preds_latest.parquet"

    preds.to_parquet(out_asof, index=False)
    preds.to_parquet(out_latest, index=False)

    logger.info("Saved predictions: %s", out_asof)
    logger.info("Saved latest predictions: %s", out_latest)
    logger.info("Batch serving complete.")
