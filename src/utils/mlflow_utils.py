# src/utils/mlflow_utils.py

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlparse

import mlflow

from src.utils.config import config
from src.utils.env import get_project_root
from src.utils.logs import logger


def _normalize_tracking_uri(uri: str | None) -> str:
    """
    Normalize MLflow tracking URI deterministically.

    Policy:
    - Resolve relative paths against the PROJECT ROOT (not the shell CWD).
    - Support:
        * http(s)://... (recommended: Platform MLflow server)
        * file:./mlruns
        * ./mlruns
    """
    root = get_project_root()

    if not uri:
        # Platform default: internal MLflow tracking server (Docker Compose DNS)
        return "http://mlflow:5000"

    parsed = urlparse(uri)
    scheme = parsed.scheme

    # --- SQLITE ---
    if scheme == "sqlite":
        raw_path = parsed.path  # e.g. "/C:/x/y.db" or "/./.mlflow/mlflow.db" or "/mlflow.db"
        # Windows absolute comes as "/C:/..."
        if raw_path.startswith("/") and len(raw_path) >= 3 and raw_path[2] == ":":
            path = Path(raw_path.lstrip("/"))
        else:
            path = Path(raw_path.lstrip("/")) if raw_path.startswith("/") else Path(raw_path)

        if not path.is_absolute():
            path = (root / path).resolve()

        path.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{path.as_posix()}"

    # --- FILE URI OR PLAIN PATH ---
    if scheme == "file":
        # file URI path comes as "/C:/..." on Windows
        raw_path = parsed.path
        if raw_path.startswith("/") and len(raw_path) >= 3 and raw_path[2] == ":":
            path = Path(raw_path.lstrip("/"))
        else:
            path = Path(raw_path)

        if not path.is_absolute():
            path = (root / path).resolve()
        return path.as_uri()

    if scheme == "":
        # plain path like "./mlruns"
        path = Path(uri)
        if not path.is_absolute():
            path = (root / path).resolve()
        return path.as_uri()

    # other schemes (http/https/databricks/etc.)
    return uri


def setup_mlflow() -> None:
    """
    Configure MLflow tracking URI and experiment.
    Safe to call multiple times.
    """
    root = get_project_root()

    # Allow override by env vars (handy in teams / CI)
    uri_raw = os.getenv("MLFLOW_TRACKING_URI")
    exp_name = os.getenv("MLFLOW_EXPERIMENT_NAME")

    # Fallback to config if env vars not set
    if uri_raw is None:
        if config is None:
            raise RuntimeError(
                "Config is not loaded (src/utils/config.py returned None) and "
                "MLFLOW_TRACKING_URI is not set."
            )
        uri_raw = config["mlflow"]["tracking_uri"]

    if exp_name is None:
        if config is None:
            exp_name = "m5_forecasting_product"
        else:
            exp_name = config["mlflow"]["experiment"]

    uri = _normalize_tracking_uri(uri_raw)
    mlflow.set_tracking_uri(uri)
    logger.info(f"MLflow tracking URI set to: {uri}")

    # Keep artifacts tidy under project root (especially important for sqlite backend)
    artifacts_dir = (root / ".mlflow" / "artifacts").resolve()
    artifacts_dir.mkdir(parents=True, exist_ok=True)

    try:
        mlflow.set_experiment(exp_name)
        logger.info(f"MLflow experiment set to: {exp_name}")
    except Exception as e:
        logger.warning(f"Failed to set MLflow experiment '{exp_name}': {e}")


def log_params_dict(params: dict) -> None:
    """Log parameters to the currently active MLflow run."""
    if mlflow.active_run() is None:
        return
    for k, v in params.items():
        mlflow.log_param(k, v)


def log_metrics_dict(
    metrics: dict,
    step: int | None = None,
    prefix: str | None = None,
) -> None:
    """Log scalar metrics to the currently active MLflow run.

    If `prefix` is provided, metric names are logged as: "{prefix}_{key}".

    Contract (business/technical coherence):
      - Metrics must be numeric and finite (no NaN/Inf).
      - If not, we fail fast with a clear error so the pipeline never "passes" with invalid evaluation.
    """
    import math

    if mlflow.active_run() is None:
        return

    p = None
    if prefix is not None:
        p = str(prefix).strip().replace(" ", "_").strip("_") or None

    for k, v in (metrics or {}).items():
        name = f"{p}_{k}" if p else str(k)

        try:
            fv = float(v)
        except (TypeError, ValueError) as e:
            raise TypeError(f"Metric '{name}' must be numeric; got {v!r}.") from e

        if not math.isfinite(fv):
            raise ValueError(f"Metric '{name}' must be finite; got {fv}.")

        mlflow.log_metric(name, fv, step=step)
