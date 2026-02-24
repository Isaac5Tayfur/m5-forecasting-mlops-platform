from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional

from src.utils.config import config
from src.utils.env import get_project_root
from src.utils.logs import logger

ENV_KEY = "M5_PIPELINE_RUN_ID"


def resolve_run_id(run_id: Optional[str] = None) -> str:
    """
    Resolve the logical pipeline run id.

    Priority:
    1) explicit run_id param
    2) ENV M5_PIPELINE_RUN_ID
    3) auto-generate (UTC timestamp + short uuid)

    This run_id is used to partition outputs under outputs/runs/<run_id>/...
    """
    if run_id:
        os.environ[ENV_KEY] = str(run_id)
        return str(run_id)

    existing = os.getenv(ENV_KEY)
    if existing:
        return existing

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    rid = f"{ts}_{uuid.uuid4().hex[:8]}"
    os.environ[ENV_KEY] = rid
    return rid


def get_run_id() -> Optional[str]:
    return os.getenv(ENV_KEY)


def _outputs_root() -> Path:
    root = get_project_root()
    return (root / Path(config["paths"]["outputs"])).resolve()


def run_base_dir(run_id: Optional[str] = None) -> Optional[Path]:
    rid = run_id or get_run_id()
    if not rid:
        return None
    base = (_outputs_root() / "runs" / rid).resolve()
    base.mkdir(parents=True, exist_ok=True)
    return base


def run_path(rel: str, run_id: Optional[str] = None) -> Optional[Path]:
    """
    Build a partitioned run path: outputs/runs/<run_id>/<rel>.
    Returns None if run_id is not available.
    """
    base = run_base_dir(run_id)
    if base is None:
        return None
    p = (base / rel).resolve()
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def model_run_dir(run_id: Optional[str] = None) -> Optional[Path]:
    """
    Partition model artifacts: models/artifacts/runs/<run_id>/...
    """
    rid = run_id or get_run_id()
    if not rid:
        return None
    root = get_project_root()
    d = (root / Path(config["paths"]["model_artifacts"]) / "runs" / rid).resolve()
    d.mkdir(parents=True, exist_ok=True)
    return d


def write_run_manifest(payload: Mapping[str, Any], run_id: Optional[str] = None) -> Optional[Path]:
    rid = run_id or get_run_id()
    if not rid:
        return None

    p = run_path("run_manifest.json", rid)
    if p is None:
        return None

    enriched = dict(payload)
    enriched.setdefault("run_id", rid)
    enriched.setdefault("created_at_utc", datetime.now(timezone.utc).isoformat())

    p.write_text(json.dumps(enriched, indent=2), encoding="utf-8")
    logger.info("Run manifest written: %s", p)
    return p
