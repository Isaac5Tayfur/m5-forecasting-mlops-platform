from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import joblib
import mlflow

from src.registry.mlflow_registry import get_registry_config, get_latest_in_stage, build_quantile_model_name
from src.utils.config import config
from src.utils.logs import logger
from src.utils.mlflow_utils import setup_mlflow
from src.utils.env import get_project_root


@dataclass(frozen=True)
class LoadedModels:
    bundle: Dict[str, Any]
    meta: Dict[str, Any]


def _load_local_artifacts(artifact_dir: Path) -> LoadedModels:
    point_path = artifact_dir / "lgbm_point.pkl"
    if not point_path.exists():
        raise FileNotFoundError(f"Point model not found at {point_path}")
    model_point = joblib.load(point_path)

    quantiles: Dict[str, Any] = {}
    for q in (config.get("model", {}) or {}).get("quantiles", []):
        q_col = f"q{int(round(float(q) * 100))}"
        q_path = artifact_dir / f"lgbm_{q_col}.pkl"
        if q_path.exists():
            quantiles[q] = joblib.load(q_path)

    meta = {"source": "local_artifacts", "stage": None, "model_name": None, "model_version": None, "run_id": None}
    return LoadedModels(bundle={"point": model_point, "quantiles": quantiles}, meta=meta)


def _models_uri(model_name: str, stage_or_alias: str) -> str:
    """Build an MLflow Models URI.
    - Legacy stages: models:/name/Production
    - Aliases:       models:/name@prod
    """
    legacy_stages = {"None", "Staging", "Production", "Archived"}
    if stage_or_alias in legacy_stages:
        return f"models:/{model_name}/{stage_or_alias}"
    return f"models:/{model_name}@{stage_or_alias}"


def _load_from_registry(stage: str) -> Optional[LoadedModels]:
    mr = get_registry_config()
    if not mr.enabled:
        return None

    setup_mlflow()
    # Point model
    info = get_latest_in_stage(mr.point_model_name, stage)
    if info is None:
        return None
    try:
        point = mlflow.lightgbm.load_model(_models_uri(mr.point_model_name, stage))
    except Exception as e:
        logger.warning("Could not load point model from registry (%s/%s): %s", mr.point_model_name, stage, e)
        return None

    quantiles: Dict[str, Any] = {}
    q_versions: Dict[str, str] = {}
    for q in (config.get("model", {}) or {}).get("quantiles", []):
        qname = build_quantile_model_name(float(q))
        qinfo = get_latest_in_stage(qname, stage)
        if qinfo is None:
            continue
        try:
            qm = mlflow.lightgbm.load_model(_models_uri(qname, stage))
            quantiles[q] = qm
            q_versions[str(q)] = str(qinfo.get("version"))
        except Exception as e:
            logger.warning("Could not load quantile model from registry (%s/%s): %s", qname, stage, e)

    meta = {
        "source": "mlflow_registry",
        "stage": stage,
        "model_name": mr.point_model_name,
        "model_version": str(info.get("version")),
        "run_id": str(info.get("run_id")),
        "quantile_versions": q_versions or None,
    }
    return LoadedModels(bundle={"point": point, "quantiles": quantiles}, meta=meta)


def load_model_bundle(prefer_registry: bool = True, artifact_dir: Optional[Path] = None, stage: str = "prod") -> LoadedModels:
    """Load models for serving.

    Prefer MLflow Model Registry (Production) when enabled; fallback to local artifacts.
    """
    if prefer_registry:
        reg = _load_from_registry(stage=stage)
        if reg is not None:
            return reg

    if artifact_dir is None:
        root = get_project_root()
        artifact_dir = root / Path(config["paths"]["model_artifacts"]) / "current"
    return _load_local_artifacts(artifact_dir=artifact_dir)
