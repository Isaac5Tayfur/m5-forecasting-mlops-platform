"""Training pipeline.

Trains:
  - A point LightGBM model (Poisson objective)
  - Optional quantile LightGBM models

Artifacts:
  - models/artifacts/current/lgbm_point.pkl
  - models/artifacts/current/lgbm_q10.pkl, lgbm_q50.pkl, lgbm_q90.pkl (if enabled)
  - outputs/monitoring/reference_stats.json (baseline statistics for monitoring)

Notes:
- MLflow is used for experiment tracking. Child runs are created under a parent run.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from datetime import datetime, timezone

import joblib
import mlflow
import mlflow.lightgbm as mlflow_lgbm
from mlflow.models.signature import infer_signature
import numpy as np
import pandas as pd

from src.data.supervised import SupervisedBuilder
from src.metrics.business import error_analysis
from src.models.lgbm import train_lgbm, predict_lgbm
from src.utils.config import config
from src.utils.env import get_project_root
from src.utils.logs import logger
from src.utils.mlflow_utils import setup_mlflow, log_metrics_dict, log_params_dict

from src.registry.mlflow_registry import (
    get_registry_config,
    register_model_version,
    transition_stage,
    wait_until_ready,
    build_quantile_model_name,
    get_latest_in_stage,
)


def _models_uri(model_name: str, stage_or_alias: str) -> str:
    """Build an MLflow Models URI.
    - Legacy stages: models:/name/Production
    - Aliases:       models:/name@prod
    """
    legacy_stages = {"None", "Staging", "Production", "Archived"}
    if stage_or_alias in legacy_stages:
        return f"models:/{model_name}/{stage_or_alias}"
    return f"models:/{model_name}@{stage_or_alias}"



def _signature_sample(df: pd.DataFrame, feature_names: list[str], n_rows: int = 200) -> pd.DataFrame:
    """Create a deterministic sample used only for MLflow signature inference.

    Why:
    - MLflow warns if integer columns exist (ints cannot represent NaNs, but inference-time NaNs force floats).
    - Passing `input_example=` triggers MLflow to run a predict() capture step that may fail with LightGBM
      categorical feature metadata mismatches.

    Strategy:
    - Use a small head() slice for determinism.
    - Cast integer/bool columns to float to keep the schema robust to missing values.
    """
    X = df.loc[:, feature_names].head(n_rows).copy()
    for c in X.columns:
        if pd.api.types.is_integer_dtype(X[c]) or pd.api.types.is_bool_dtype(X[c]):
            X[c] = X[c].astype("float64")
    return X


def _col_stats(x: pd.Series) -> dict:
    x_num = pd.to_numeric(x, errors="coerce")
    miss = float(x_num.isna().mean())
    if x_num.notna().sum() == 0:
        return {"missing_rate": miss, "mean": None, "std": None, "p05": None, "p50": None, "p95": None}
    return {
        "missing_rate": miss,
        "mean": float(np.nanmean(x_num)),
        "std": float(np.nanstd(x_num)),
        "p05": float(np.nanquantile(x_num, 0.05)),
        "p50": float(np.nanquantile(x_num, 0.50)),
        "p95": float(np.nanquantile(x_num, 0.95)),
    }


def _get_git_sha() -> str | None:
    """Best-effort git commit SHA for reproducibility (returns None if unavailable)."""
    for env_key in ("GIT_SHA", "GITHUB_SHA", "CI_COMMIT_SHA"):
        val = os.getenv(env_key)
        if val:
            return val[:12]
    try:
        sha = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], stderr=subprocess.DEVNULL)
        return sha.decode("utf-8").strip()
    except Exception:
        return None


def train_pipeline(feature_version: str = "v1", quantiles: bool = True) -> None:
    setup_mlflow()

    root = get_project_root()

    # 1) Load long features
    features_path = root / config["paths"]["data_features"] / f"features_{feature_version}.parquet"
    if not features_path.exists():
        raise FileNotFoundError(
            f"Features file not found: {features_path}. "
            "Run: python -m src.cli features build --version v1"
        )

    logger.info("Loading features: %s", features_path)
    df = pd.read_parquet(features_path)

    # 2) Supervised dataset (Direct strategy)
    horizon = int(config.get("model", {}).get("horizon", config.get("horizon", 28)))
    gap_days = int(config.get("model", {}).get("gap_days", 28))
    logger.info("Building supervised dataset (horizon=%s, gap_days=%s)...", horizon, gap_days)

    sb = SupervisedBuilder(horizon=horizon)
    df_supervised = sb.build_direct(df, gap_days=gap_days)

    # 3) Split by TARGET day (d_int)
    train_end_d = int(config["split"]["train_end"])
    valid_end_d = int(config["split"]["valid_end"])

    train_mask = df_supervised["d_int"] <= train_end_d
    valid_mask = (df_supervised["d_int"] > train_end_d) & (df_supervised["d_int"] <= valid_end_d)

    df_train = df_supervised[train_mask].copy()
    df_valid = df_supervised[valid_mask].copy()

    logger.info("Train rows: %s | Valid rows: %s", len(df_train), len(df_valid))
    if df_train.empty or df_valid.empty:
        raise ValueError("Empty train/valid split. Check split config and feature dates.")

    # Artifact directories
    artifact_dir = root / config["paths"]["model_artifacts"] / "current"
    artifact_dir.mkdir(parents=True, exist_ok=True)

    monitoring_dir = root / config["paths"]["outputs"] / "monitoring"
    monitoring_dir.mkdir(parents=True, exist_ok=True)

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_name = f"train_{feature_version}_{ts}"

    # Parent run (required for nested runs)
    with mlflow.start_run(run_name=run_name):
        log_params_dict(
            {
                "feature_version": feature_version,
                "horizon": horizon,
                "gap_days": gap_days,
                "train_end_d": train_end_d,
                "valid_end_d": valid_end_d,
                "quantiles": quantiles,
            }
        )

        mr = get_registry_config()
        registered_versions: dict[str, str] = {}
        registered_quantile_versions: dict[str, str] = {}
        candidate_metrics: dict[str, float] = {}
        prod_metrics: dict[str, float] = {}

        # 4) Train point model
        with mlflow.start_run(run_name="point_poisson", nested=True):
            logger.info("Training point model (poisson)...")
            model_point = train_lgbm(df_train, df_valid, objective="poisson")
            joblib.dump(model_point, artifact_dir / "lgbm_point.pkl")

            # Valid metrics
            y_pred = predict_lgbm(model_point, df_valid)
            df_valid_eval = df_valid.copy()
            df_valid_eval["yhat"] = y_pred
            metrics = error_analysis(df_valid_eval, target="sales", pred="yhat")
            log_metrics_dict(metrics)
            # Registry: log as MLflow Model + register as candidate (Staging)
            candidate_metrics["valid_wape"] = float(metrics.get("wape")) if "wape" in metrics else float("nan")
            if mr.enabled:
                run_id_child = mlflow.active_run().info.run_id
                _X_sig = _signature_sample(df_train, list(model_point.feature_name()))
                _y_sig = model_point.predict(_X_sig)
                _sig = infer_signature(_X_sig, _y_sig)
                mlflow_lgbm.log_model(
                    model_point,
                    artifact_path="model_point",
                    signature=_sig,
                )
                model_uri = f"runs:/{run_id_child}/model_point"
                v = register_model_version(model_uri=model_uri, registered_name=mr.point_model_name)
                wait_until_ready(mr.point_model_name, v, timeout_s=120)
                transition_stage(mr.point_model_name, v, mr.stage_candidate, archive_existing=False)
                registered_versions["point"] = v


        # 5) Train quantiles
        if quantiles:
            qs = config["model"]["quantiles"]  # e.g. [0.1, 0.5, 0.9]
            for q in qs:
                with mlflow.start_run(run_name=f"quantile_{q}", nested=True):
                    logger.info("Training quantile model q=%s...", q)
                    model_q = train_lgbm(
                        df_train,
                        df_valid,
                        objective="quantile",
                        params_override={"alpha": float(q)},
                    )
                    fname = f"lgbm_q{int(float(q)*100)}.pkl"  # e.g. lgbm_q50.pkl
                    joblib.dump(model_q, artifact_dir / fname)

                    # Pinball loss on valid
                    y_true = df_valid["sales"].values
                    y_q = predict_lgbm(model_q, df_valid)
                    diff = y_true - y_q
                    pinball = np.mean(np.maximum(float(q) * diff, (float(q) - 1.0) * diff))
                    log_metrics_dict({"pinball_loss": float(pinball)})
                    # Registry: log & register candidate quantile model
                    if mr.enabled:
                        run_id_child = mlflow.active_run().info.run_id
                        artifact_path = f"model_q{int(round(float(q) * 100))}"
                        _X_sig = _signature_sample(df_train, list(model_q.feature_name()))
                        _y_sig = model_q.predict(_X_sig)
                        _sig = infer_signature(_X_sig, _y_sig)
                        mlflow_lgbm.log_model(
                            model_q,
                            artifact_path=artifact_path,
                            signature=_sig,
                        )
                        model_uri = f"runs:/{run_id_child}/{artifact_path}"
                        qname = build_quantile_model_name(float(q))
                        vq = register_model_version(model_uri=model_uri, registered_name=qname)
                        wait_until_ready(qname, vq, timeout_s=120)
                        transition_stage(qname, vq, mr.stage_candidate, archive_existing=False)
                        registered_quantile_versions[str(q)] = vq

        # 6) Save baseline stats for monitoring (based on point model feature space)
        feature_cols = list(model_point.feature_name())
        ref = {
            "created_at_utc": ts,
            "feature_version": feature_version,
            "train_end_d": train_end_d,
            "valid_end_d": valid_end_d,
            "horizon": horizon,
            "gap_days": gap_days,
            "n_train_rows": int(len(df_train)),
            "n_valid_rows": int(len(df_valid)),
            "feature_stats": {c: _col_stats(df_train[c]) for c in feature_cols if c in df_train.columns},
            "target_stats": _col_stats(df_train["sales"]),
        }
        ref_path = monitoring_dir / "reference_stats.json"
        ref_path.write_text(json.dumps(ref, indent=2), encoding="utf-8")

        # Metadata for reproducibility
        # --- Promotion gate ---
        # Compare candidate vs current Production on the SAME validation slice.
        # If candidate improves and passes thresholds -> promote to Production.
        if mr.enabled and ("point" in registered_versions):
            try:
                prod_info = get_latest_in_stage(mr.point_model_name, mr.stage_production)
                if prod_info is not None:
                    prod_point = mlflow_lgbm.load_model(_models_uri(mr.point_model_name, mr.stage_production))
                    y_prod = predict_lgbm(prod_point, df_valid)
                    df_prod_eval = df_valid.copy()
                    df_prod_eval["yhat"] = y_prod
                    m_prod = error_analysis(df_prod_eval, target="sales", pred="yhat")
                    prod_metrics["valid_wape"] = float(m_prod.get("wape"))
                    log_metrics_dict({"prod_valid_wape": prod_metrics["valid_wape"]})
                else:
                    prod_metrics["valid_wape"] = float("nan")

                cand = float(candidate_metrics.get("valid_wape", float("nan")))
                prod = float(prod_metrics.get("valid_wape", float("nan")))
                improve = (prod != prod) or (cand <= (prod - mr.gate_min_improvement))  # prod!=prod => NaN/no prod
                pass_max = (cand <= mr.gate_max_value) if cand == cand else False

                should_promote = (prod != prod and pass_max) or (improve and pass_max)

                logger.info(
                    "Promotion gate: cand_wape=%.6f, prod_wape=%s, min_impr=%.6f, max=%.6f => promote=%s",
                    cand,
                    "None" if prod != prod else f"{prod:.6f}",
                    mr.gate_min_improvement,
                    mr.gate_max_value,
                    should_promote,
                )

                if should_promote:
                    # Promote point model
                    transition_stage(mr.point_model_name, registered_versions["point"], mr.stage_production, archive_existing=True)
                    # Promote quantiles as a coherent bundle (best-effort)
                    for q_str, vq in registered_quantile_versions.items():
                        qname = build_quantile_model_name(float(q_str))
                        transition_stage(qname, vq, mr.stage_production, archive_existing=True)
            except Exception as e:
                logger.warning("Promotion gate failed (registry not updated): %s", e)



        meta = {
            "run_id": mlflow.active_run().info.run_id,
            "run_name": run_name,
            "created_at_utc": ts,
            "feature_version": feature_version,
            "git_sha": _get_git_sha(),
        }
        meta_path = artifact_dir / "metadata.json"
        meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")

        # Log artifacts in MLflow under stable subfolders
        mlflow.log_artifacts(str(artifact_dir), artifact_path="model")
        mlflow.log_artifact(str(ref_path), artifact_path="monitoring")

        # Log active config for reproducibility (best-effort)
        cfg_path = root / "configs" / "default.yaml"
        if cfg_path.exists():
            mlflow.log_artifact(str(cfg_path), artifact_path="config")

    logger.info("Training complete. Artifacts: %s", artifact_dir)
