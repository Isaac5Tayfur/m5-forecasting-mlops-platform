from __future__ import annotations

import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Tuple

import pandas as pd
from fastapi import FastAPI, HTTPException
from fastapi.responses import RedirectResponse

from src.data.helpers import get_future_skeleton
from src.serving.inference import predict_batch
from src.serving.model_loader import load_model_bundle, LoadedModels
from src.serving.prod_db import ensure_prod_schema, insert_request, insert_forecasts
from src.serving.schemas import ForecastRequest, ForecastResponse, ModelMeta
from src.utils.config import config
from src.utils.db import get_engine
from src.utils.env import get_project_root, load_env
from src.utils.logs import logger
from src.serving.batch_predict import _as_of_to_cutoff_d_int


_MODEL_LOCK = threading.Lock()
_CACHED_MODELS: LoadedModels | None = None

_FEATURES_LOCK = threading.Lock()
_FEATURES_CACHE: Dict[Tuple[str, float], pd.DataFrame] = {}  # (feature_version, mtime) -> df

PROD_ALIAS = (config.get("model_registry", {}) or {}).get("stage_production", "Production")

def _get_artifact_dir(root: Path) -> Path:
    return root / Path(config["paths"]["model_artifacts"]) / "current"


def _load_models(force: bool = False) -> LoadedModels:
    global _CACHED_MODELS
    with _MODEL_LOCK:
        if _CACHED_MODELS is None or force:
            root = get_project_root()
            artifact_dir = _get_artifact_dir(root)
            _CACHED_MODELS = load_model_bundle(prefer_registry=True, artifact_dir=artifact_dir, stage=PROD_ALIAS)
            logger.info("Loaded models for API: %s", _CACHED_MODELS.meta)
        return _CACHED_MODELS


def _load_features(feature_version: str) -> pd.DataFrame:
    root = get_project_root()
    p = root / Path(config["paths"]["data_features"]) / f"features_{feature_version}.parquet"
    if not p.exists():
        raise FileNotFoundError(
            f"Features file not found: {p}. Run: python -m src.cli features build --version {feature_version}"
        )
    mtime = p.stat().st_mtime
    key = (feature_version, mtime)
    with _FEATURES_LOCK:
        if key in _FEATURES_CACHE:
            return _FEATURES_CACHE[key]
        df = pd.read_parquet(p)
        _FEATURES_CACHE.clear()
        _FEATURES_CACHE[key] = df
        return df


def create_app() -> FastAPI:
    load_env(verbose=False)
    app = FastAPI(title="M5 Forecasting API", version="1.0.0")

    @app.get("/", include_in_schema=False)
    def root():
        return RedirectResponse(url="/docs")

    @app.get("/health")
    def health() -> Dict[str, Any]:
        """Lightweight healthcheck."""
        try:
            eng = get_engine()
            ensure_prod_schema(eng)
            _ = _load_models(force=False)
            return {"status": "ok", "api_port": (config.get("serving", {}) or {}).get("api_port", 8010)}
        except Exception as e:
            raise HTTPException(status_code=503, detail=str(e))

    @app.post("/reload-model")
    def reload_model() -> Dict[str, Any]:
        """Reload model bundle from MLflow Registry Production (or local fallback)."""
        try:
            m = _load_models(force=True)
            return {"status": "ok", "model": m.meta}
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @app.post("/forecast", response_model=ForecastResponse)
    def forecast(req: ForecastRequest) -> ForecastResponse:
        t0 = time.time()
        request_id = uuid.uuid4()

        max_series = int((config.get("serving", {}) or {}).get("max_series_per_request", 50))
        if len(req.series) > max_series:
            raise HTTPException(status_code=400, detail=f"Too many series ({len(req.series)}). Max is {max_series}.")

        eng = get_engine()
        ensure_prod_schema(eng)

        payload = req.model_dump()
        try:
            models = _load_models(force=False)
            df_full = _load_features(req.feature_version)

            required_cols = {"store_id", "item_id", "d_int", "date", "sales"}
            missing = required_cols - set(df_full.columns)
            if missing:
                raise ValueError(f"features file is missing required columns: {sorted(missing)}")

            # Series filter
            pairs = pd.DataFrame([s.model_dump() for s in req.series])
            df_full = df_full.merge(pairs, on=["store_id", "item_id"], how="inner")
            if df_full.empty:
                raise ValueError("No rows found for requested series in features file.")

            cutoff_d = _as_of_to_cutoff_d_int(req.as_of_date)
            start_d = cutoff_d + 1
            end_d = cutoff_d + int(req.horizon)

            df_history = df_full[df_full["d_int"] <= cutoff_d].copy()
            if df_history.empty:
                raise ValueError(f"History is empty for cutoff_d={cutoff_d} (as_of_date={req.as_of_date}).")

            # Future skeleton from DB joins (calendar + sell_prices)
            df_future = get_future_skeleton(start_d=start_d, end_d=end_d, series_pairs=pairs)
            if df_future.empty:
                raise ValueError("Future skeleton returned empty dataframe. Ensure raw.calendar and raw.sell_prices are loaded.")

            strategy_cfg = (config.get("inference", {}) or {}).get("strategy", "direct_multi_horizon")
            if isinstance(strategy_cfg, dict):
                strategy_name = str(strategy_cfg.get("name", "direct_multi_horizon"))
            else:
                strategy_name = str(strategy_cfg)

            preds = predict_batch(
                model_bundle=models.bundle,
                df_history_long=df_history,
                df_future_skeleton=df_future,
                start_d=start_d,
                end_d=end_d,
                strategy=strategy_name,
            )
            if preds.empty:
                raise ValueError("Prediction returned empty dataframe.")

            # Attach model meta for traceability
            preds = preds.copy()
            preds["as_of_date"] = req.as_of_date
            preds["feature_version"] = req.feature_version
            preds["model_source"] = models.meta.get("source")
            preds["model_stage"] = models.meta.get("stage")
            preds["model_name"] = models.meta.get("model_name")
            preds["model_version"] = models.meta.get("model_version")
            preds["model_run_id"] = models.meta.get("run_id")

            latency_ms = int(round((time.time() - t0) * 1000.0))

            # Persist prod logs (request + forecasts)
            insert_request(
                eng,
                request_id=request_id,
                status="ok",
                latency_ms=latency_ms,
                model_name=models.meta.get("model_name"),
                model_version=models.meta.get("model_version"),
                model_stage=models.meta.get("stage"),
                model_run_id=models.meta.get("run_id"),
                feature_version=req.feature_version,
                as_of_date=req.as_of_date,
                horizon=int(req.horizon),
                n_series=len(req.series),
                payload=payload,
                error_message=None,
            )
            insert_forecasts(eng, request_id=request_id, preds=preds)

            model_meta = ModelMeta(**models.meta)
            return ForecastResponse(
                request_id=str(request_id),
                model=model_meta,
                n_rows=int(len(preds)),
                predictions=preds.to_dict(orient="records"),
            )

        except Exception as e:
            latency_ms = int(round((time.time() - t0) * 1000.0))
            try:
                insert_request(
                    eng,
                    request_id=request_id,
                    status="error",
                    latency_ms=latency_ms,
                    model_name=None,
                    model_version=None,
                    model_stage=None,
                    model_run_id=None,
                    feature_version=req.feature_version,
                    as_of_date=req.as_of_date,
                    horizon=int(req.horizon),
                    n_series=len(req.series),
                    payload=payload,
                    error_message=str(e),
                )
            except Exception as e2:
                logger.warning("Failed to log error request to prod.inference_requests: %s", e2)

            raise HTTPException(status_code=500, detail=str(e))

    return app


app = create_app()
