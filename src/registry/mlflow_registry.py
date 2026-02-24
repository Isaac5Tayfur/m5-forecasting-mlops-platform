"""MLflow Model Registry helpers.

This module provides small utilities to:
  - register run artifacts as model versions
  - wait for READY
  - assign aliases (e.g., "Staging" / "Production") to versions
  - read the current alias target for gating/serving
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional, Dict, Any

import mlflow
from mlflow.tracking import MlflowClient

from src.utils.config import config
from src.utils.logs import logger
from src.utils.mlflow_utils import setup_mlflow


@dataclass(frozen=True)
class RegistryConfig:
    enabled: bool
    stage_candidate: str
    stage_production: str
    point_model_name: str
    quantile_model_prefix: str
    gate_metric: str
    gate_max_value: float
    gate_min_improvement: float


def get_registry_config() -> RegistryConfig:
    mr = (config or {}).get("model_registry", {}) if config is not None else {}
    gate = mr.get("gate", {})
    return RegistryConfig(
        enabled=bool(mr.get("enabled", False)),
        stage_candidate=str(mr.get("stage_candidate", "Staging")),
        stage_production=str(mr.get("stage_production", "Production")),
        point_model_name=str(mr.get("point_model_name", "m5_lgbm_point")),
        quantile_model_prefix=str(mr.get("quantile_model_prefix", "m5_lgbm_q")),
        gate_metric=str(gate.get("metric", "valid_wape")),
        gate_max_value=float(gate.get("max_value", 1.0)),
        gate_min_improvement=float(gate.get("min_improvement", 0.0)),
    )


def _client() -> MlflowClient:
    setup_mlflow()
    return MlflowClient()


def wait_until_ready(name: str, version: str, timeout_s: int = 120) -> None:
    """Wait until a registered model version is READY."""
    c = _client()
    t0 = time.time()
    while True:
        mv = c.get_model_version(name=name, version=str(version))
        if getattr(mv, "status", None) == "READY":
            return
        if time.time() - t0 > timeout_s:
            raise TimeoutError(
                f"Model {name} v{version} did not become READY within {timeout_s}s (status={getattr(mv, 'status', None)})."
            )
        time.sleep(1.0)


def register_model_version(model_uri: str, registered_name: str) -> str:
    """Register a run model artifact (runs:/...) under a registry name."""
    setup_mlflow()
    res = mlflow.register_model(model_uri=model_uri, name=registered_name)
    version = str(res.version)
    logger.info("Registered model: %s v%s (uri=%s)", registered_name, version, model_uri)
    return version


def transition_stage(name: str, version: str, stage: str, archive_existing: bool = True) -> None:
    """Assign an alias to a model version.

    Kept as `transition_stage(...)` to avoid touching callers.
    `stage` is treated as an ALIAS name (e.g., "Production", "Staging").
    `archive_existing` is ignored for aliases (alias assignment is unique by definition).
    """
    c = _client()

    # MLflow aliases API
    try:
        c.set_registered_model_alias(name=name, alias=str(stage), version=str(version))
        logger.info("Set alias %s for model %s -> v%s", stage, name, version)
        return
    except AttributeError:
        # Very old MLflow client: last resort fallback (keeps code runnable),
        # but will re-introduce deprecation warnings if used.

        # Map common alias names to legacy stages to avoid "Invalid stage: prod".
        _legacy_map = {
            "prod": "Production",
            "production": "Production",
            "staging": "Staging",
        }
        legacy_stage = _legacy_map.get(str(stage).lower(), str(stage))

        c.transition_model_version_stage(
            name=name,
            version=str(version),
            stage=legacy_stage,
            archive_existing_versions=bool(archive_existing),
        )
        logger.info("Transitioned model %s v%s -> %s (legacy stage fallback)", name, version, legacy_stage)


def get_latest_in_stage(name: str, stage: str) -> Optional[Dict[str, Any]]:
    """Return latest version info for an alias, or None.

    Kept as `get_latest_in_stage(...)` to avoid touching callers.
    `stage` is treated as an ALIAS name.
    """
    c = _client()

    # Aliases API
    try:
        mv = c.get_model_version_by_alias(name=name, alias=str(stage))
        return {
            "name": mv.name,
            "version": str(mv.version),
            "stage": str(stage),  # kept key for backward compatibility; value is now alias
            "run_id": mv.run_id,
        }
    except Exception:
        return None


def build_quantile_model_name(q: float) -> str:
    mr = get_registry_config()
    return f"{mr.quantile_model_prefix}{int(round(float(q) * 100))}"
