"""Production monitoring from prod.* tables.

Reads:
  - prod.inference_requests (status, latency)
  - prod.forecasts (yhat distribution)

Produces:
  - outputs/monitoring/prod_monitor_latest.json
  - outputs/monitoring/retrain_required.flag (present when retraining should run)
  - outputs/monitoring/drift_baseline_preds.parquet (created on first run)
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Tuple

import numpy as np
import pandas as pd
from sqlalchemy import text

from src.utils.config import config
from src.utils.db import get_engine
from src.utils.env import get_project_root, load_env
from src.utils.logs import logger


@dataclass(frozen=True)
class ProdThresholds:
    psi_warn: float = 0.10
    psi_fail: float = 0.20
    max_error_rate_warn: float = 0.02
    max_error_rate_fail: float = 0.05
    max_p95_latency_ms_warn: int = 2500
    max_p95_latency_ms_fail: int = 5000


def _psi(expected: np.ndarray, actual: np.ndarray, bins: int = 10) -> float:
    expected = expected[np.isfinite(expected)]
    actual = actual[np.isfinite(actual)]
    if expected.size == 0 or actual.size == 0:
        return float("nan")

    qs = np.linspace(0, 1, bins + 1)
    edges = np.unique(np.quantile(expected, qs))
    if edges.size < 3:
        return float("nan")

    e_counts, _ = np.histogram(expected, bins=edges)
    a_counts, _ = np.histogram(actual, bins=edges)

    e = e_counts / max(e_counts.sum(), 1)
    a = a_counts / max(a_counts.sum(), 1)

    eps = 1e-6
    e = np.clip(e, eps, None)
    a = np.clip(a, eps, None)

    return float(np.sum((a - e) * np.log(a / e)))


def _paths(root: Path) -> Tuple[Path, Path, Path]:
    out_dir = root / Path(config["paths"]["outputs"]) / "monitoring"
    out_dir.mkdir(parents=True, exist_ok=True)
    baseline_p = out_dir / "drift_baseline_preds.parquet"
    latest_json = out_dir / "prod_monitor_latest.json"
    flag = out_dir / "retrain_required.flag"
    return baseline_p, latest_json, flag


def _fetch_prod_window(lookback_hours: int) -> Tuple[pd.DataFrame, pd.DataFrame]:
    eng = get_engine()
    with eng.begin() as conn:
        req = pd.read_sql(
            text(
                """
                SELECT request_id, requested_at, status, latency_ms
                FROM prod.inference_requests
                WHERE requested_at >= now() - (:h || ' hours')::interval;
                """
            ),
            conn,
            params={"h": int(lookback_hours)},
        )
        preds = pd.read_sql(
            text(
                """
                SELECT f.yhat
                FROM prod.forecasts f
                JOIN prod.inference_requests r ON r.request_id = f.request_id
                WHERE r.requested_at >= now() - (:h || ' hours')::interval
                  AND r.status = 'ok';
                """
            ),
            conn,
            params={"h": int(lookback_hours)},
        )
    return req, preds


def run_prod_monitoring(lookback_hours: int = 24, fail_on_warn: bool = False) -> bool:
    """Run production monitoring checks. Raises on retrain trigger."""
    load_env(verbose=False)
    root = get_project_root()
    baseline_p, latest_json, flag = _paths(root)

    thr_cfg = ((config.get("monitoring_prod", {}) or {}).get("thresholds", {}) or {})
    thr = ProdThresholds(
        psi_warn=float(thr_cfg.get("psi_warn", 0.10)),
        psi_fail=float(thr_cfg.get("psi_fail", 0.20)),
        max_error_rate_warn=float(thr_cfg.get("max_error_rate_warn", 0.02)),
        max_error_rate_fail=float(thr_cfg.get("max_error_rate_fail", 0.05)),
        max_p95_latency_ms_warn=int(thr_cfg.get("max_p95_latency_ms_warn", 2500)),
        max_p95_latency_ms_fail=int(thr_cfg.get("max_p95_latency_ms_fail", 5000)),
    )

    req, preds = _fetch_prod_window(lookback_hours=lookback_hours)

    n_req = int(len(req))
    n_ok = int((req["status"] == "ok").sum()) if n_req else 0
    error_rate = float(1.0 - (n_ok / n_req)) if n_req else 0.0
    p95 = int(np.nanpercentile(req["latency_ms"].to_numpy(), 95)) if n_req and req["latency_ms"].notna().any() else 0

    status = "ok"
    psi = float("nan")
    needs_retrain = False

    if preds.empty:
        status = "warn"
    else:
        if baseline_p.exists():
            baseline = pd.read_parquet(baseline_p)
        else:
            baseline = None

        if baseline is None or baseline.empty or "yhat" not in baseline.columns:
            # initialize baseline from current traffic
            preds[["yhat"]].sample(min(len(preds), 200000), random_state=42).to_parquet(baseline_p, index=False)
            status = "warn"
        else:
            psi = _psi(baseline["yhat"].to_numpy(), preds["yhat"].to_numpy(), bins=10)
            if not np.isnan(psi):
                if psi >= thr.psi_fail:
                    status = "fail"
                elif psi >= thr.psi_warn:
                    status = "warn"

    # Operational health
    if error_rate >= thr.max_error_rate_fail or p95 >= thr.max_p95_latency_ms_fail:
        status = "fail"
    elif error_rate >= thr.max_error_rate_warn or p95 >= thr.max_p95_latency_ms_warn:
        status = "warn" if status != "fail" else "fail"

    if status == "fail" or (fail_on_warn and status == "warn"):
        needs_retrain = True

    out = {
        "ts_utc": datetime.now(timezone.utc).isoformat(),
        "lookback_hours": int(lookback_hours),
        "n_requests": n_req,
        "error_rate": error_rate,
        "p95_latency_ms": p95,
        "n_forecast_rows_ok": int(len(preds)),
        "psi_yhat": psi,
        "status": status,
        "needs_retrain": needs_retrain,
    }
    latest_json.write_text(json.dumps(out, indent=2), encoding="utf-8")

    if needs_retrain:
        flag.write_text("retrain\n", encoding="utf-8")
    else:
        if flag.exists():
            flag.unlink()

    logger.info("PROD MONITOR: %s", out)

    if needs_retrain:
        raise RuntimeError(f"PROD MONITOR triggered retraining gate (status={status}).")
    return status == "ok"
