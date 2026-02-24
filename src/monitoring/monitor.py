"""Monitoring checks (freshness + drift + contract coherence)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Any, Dict, Tuple

import numpy as np
import pandas as pd

from src.data.helpers import get_future_skeleton
from src.utils.config import config
from src.utils.env import get_project_root, load_env
from src.utils.logs import logger


@dataclass(frozen=True)
class MonitoringThresholds:
    max_missing_sell_price_rate: float = 0.05
    freshness_warn_missing_rate: float = 0.01
    psi_warn: float = 0.10
    psi_fail: float = 0.20


def _infer_as_of_date_from_predictions(pred_dir: Path) -> str:
    latest = pred_dir / "preds_latest.parquet"
    if latest.exists():
        try:
            df = pd.read_parquet(latest, columns=["as_of_date"])
            if "as_of_date" in df.columns and df["as_of_date"].notna().any():
                return str(df["as_of_date"].dropna().iloc[0])
        except Exception:
            pass

    candidates = sorted(pred_dir.glob("preds_asof_*.parquet"))
    if not candidates:
        raise FileNotFoundError(
            f"No predictions found in {pred_dir}. Run: python -m src.cli predict batch --as-of-date YYYY-MM-DD"
        )

    name = candidates[-1].name
    # supports: preds_asof_YYYY-MM-DD_fv_v1.parquet OR preds_asof_YYYY-MM-DD.parquet
    if name.startswith("preds_asof_"):
        rest = name.replace("preds_asof_", "")
        return rest[:10]
    raise RuntimeError("Could not infer as_of_date from prediction filenames.")


def _date_to_d_int(as_of_date: str) -> int:
    dt_as_of = pd.to_datetime(as_of_date)
    dt_start = pd.to_datetime("2011-01-29")  # d_1
    return int((dt_as_of - dt_start).days + 1)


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


def _load_reference_stats(root: Path) -> Optional[Dict[str, Any]]:
    ref_path = root / Path(config["paths"]["outputs"]) / "monitoring" / "reference_stats.json"
    if not ref_path.exists():
        return None
    try:
        return json.loads(ref_path.read_text(encoding="utf-8"))
    except Exception as e:
        raise RuntimeError(f"Failed to read reference stats at {ref_path}: {e}") from e


def _extract_single_feature_version(df: pd.DataFrame) -> Optional[str]:
    if "feature_version" not in df.columns:
        return None
    vals = df["feature_version"].dropna().astype(str).unique().tolist()
    if not vals:
        return None
    if len(vals) > 1:
        logger.warning("Predictions contain multiple feature_version values: %s (using first)", vals)
    return str(vals[0])


def _contract_check_feature_version(
    cur_preds: pd.DataFrame,
    expected_feature_version: str,
    reference: Optional[Dict[str, Any]],
) -> Tuple[bool, str]:
    """
    Contract rules:
      - preds_latest must contain feature_version and match expected_feature_version
      - if reference_stats.json exists and contains feature_version, it must match expected_feature_version
    Returns (ok, message). Raises on hard failures.
    """
    cur_fv = _extract_single_feature_version(cur_preds)
    if cur_fv is None:
        raise RuntimeError(
            "CONTRACT FAIL: predictions are missing feature_version. "
            "Re-run inference with: python -m src.cli predict batch --feature-version <vX> ..."
        )

    if str(cur_fv) != str(expected_feature_version):
        raise RuntimeError(
            f"CONTRACT FAIL: preds feature_version={cur_fv} but expected={expected_feature_version}. "
            "Re-run inference with the matching feature version."
        )

    if reference is None:
        return True, "reference_stats.json not found (skipping training-coherence check)."

    ref_fv = reference.get("feature_version")
    if ref_fv is None:
        return True, "reference_stats.json has no feature_version (skipping training-coherence check)."

    if str(ref_fv) != str(expected_feature_version):
        raise RuntimeError(
            f"CONTRACT FAIL: training reference feature_version={ref_fv} but expected={expected_feature_version}. "
            "Rebuild features + retrain, or align feature_version."
        )

    return True, f"Contract OK (feature_version={expected_feature_version})."


def _load_drift_baseline_predictions(root: Path) -> Optional[pd.DataFrame]:
    """Load drift baseline predictions from the previous successful run."""
    baseline_path = root / Path(config["paths"]["outputs"]) / "reports" / "drift_baseline_preds.parquet"
    if baseline_path.exists():
        return pd.read_parquet(baseline_path)
    return None


def _init_drift_baseline(root: Path, cur: pd.DataFrame) -> pd.DataFrame:
    reports_dir = root / Path(config["paths"]["outputs"]) / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)

    baseline_path = reports_dir / "drift_baseline_preds.parquet"
    meta_path = reports_dir / "drift_baseline_preds.meta.json"

    keep_cols = [c for c in ["store_id", "item_id", "d_int", "yhat", "as_of_date", "feature_version"] if c in cur.columns]
    if "yhat" not in keep_cols:
        keep_cols = ["yhat"]

    base = cur[keep_cols].copy()
    base.to_parquet(baseline_path, index=False)

    meta = {
        "created_at_utc": pd.Timestamp.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "as_of_date": str(cur["as_of_date"].dropna().iloc[0]) if "as_of_date" in cur.columns and cur["as_of_date"].notna().any() else None,
        "feature_version": _extract_single_feature_version(cur),
        "n_rows": int(len(base)),
    }
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    logger.info("Initialized drift baseline at %s", baseline_path)
    return base


def run_monitoring(
    as_of_date: Optional[str] = None,
    feature_version: str = "v1",
    horizon: int = 28,
    fail_on_warn: bool = False,
    thresholds: MonitoringThresholds = MonitoringThresholds(),
) -> bool:
    """
    Run monitoring checks.
    Returns:
      - True  if OK with no warnings
      - False if OK but with warnings
    Raises RuntimeError on failures.
    """
    load_env(verbose=False)
    root = get_project_root()

    pred_dir = root / Path(config["paths"]["outputs"]) / "predictions"
    pred_dir.mkdir(parents=True, exist_ok=True)

    # Determine as_of_date
    if as_of_date is None:
        as_of_date = _infer_as_of_date_from_predictions(pred_dir)

    try:
        pd.to_datetime(as_of_date)
    except Exception as e:
        raise ValueError(f"Invalid as_of_date: {as_of_date}. Expected YYYY-MM-DD.") from e

    start_d = _date_to_d_int(as_of_date) + 1
    end_d = start_d + int(horizon) - 1
    logger.info(
        "Monitoring for as_of_date=%s (feature_version=%s, d_int horizon=%s..%s)",
        as_of_date,
        feature_version,
        start_d,
        end_d,
    )

    warned = False

    # 1) Freshness via future skeleton
    wl_path = root / Path(config["paths"]["data_processed"]) / "working_long.parquet"
    if not wl_path.exists():
        raise FileNotFoundError(
            f"working_long.parquet not found at {wl_path}. Run: python -m src.cli etl build-subset"
        )

    wl = pd.read_parquet(wl_path, columns=["store_id", "item_id"])
    pairs = wl.drop_duplicates()

    skeleton = get_future_skeleton(start_d=start_d, end_d=end_d, series_pairs=pairs)
    if skeleton.empty:
        raise RuntimeError("FRESHNESS FAIL: future skeleton is empty.")

    if "sell_price" not in skeleton.columns:
        raise RuntimeError("FRESHNESS FAIL: future skeleton missing sell_price column.")

    miss_rate = float(skeleton["sell_price"].isna().mean())
    if miss_rate > thresholds.max_missing_sell_price_rate:
        raise RuntimeError(
            f"FRESHNESS FAIL: missing sell_price rate={miss_rate:.3f} > {thresholds.max_missing_sell_price_rate:.3f}"
        )

    if miss_rate > thresholds.freshness_warn_missing_rate:
        msg = f"FRESHNESS WARN: missing sell_price rate={miss_rate:.3f}"
        if fail_on_warn:
            raise RuntimeError(msg)
        warned = True
        logger.warning(msg)
    else:
        logger.info("Freshness OK (missing sell_price rate=%.3f)", miss_rate)

    # 2) Contract checks (feature_version)
    latest_preds_path = pred_dir / "preds_latest.parquet"
    if not latest_preds_path.exists():
        raise FileNotFoundError(
            f"preds_latest.parquet not found at {latest_preds_path}. "
            "Run: python -m src.cli predict batch --as-of-date YYYY-MM-DD --feature-version <vX>"
        )

    cur = pd.read_parquet(latest_preds_path)
    if "yhat" not in cur.columns:
        raise RuntimeError("CONTRACT FAIL: predictions missing 'yhat' column.")

    reference = _load_reference_stats(root)
    _ok, msg = _contract_check_feature_version(cur, feature_version, reference)
    logger.info(msg)

    # 3) Drift (PSI on yhat) - rolling baseline
    baseline = _load_drift_baseline_predictions(root)

    # First run (no baseline yet): initialize and skip drift check.
    if baseline is None or baseline.empty or "yhat" not in baseline.columns:
        logger.info("No drift baseline found. Initializing from current predictions.")
        _init_drift_baseline(root, cur)
        logger.info("Monitoring complete.")
        return not warned

    psi = _psi(baseline["yhat"].to_numpy(), cur["yhat"].to_numpy(), bins=10)
    if np.isnan(psi):
        logger.warning("Drift PSI could not be computed (degenerate distribution).")
        return not warned

    logger.info("Drift PSI(yhat)=%.4f", psi)

    if psi >= thresholds.psi_fail:
        raise RuntimeError(f"DRIFT FAIL: PSI={psi:.4f} >= {thresholds.psi_fail:.2f}")

    if psi >= thresholds.psi_warn:
        msg = f"DRIFT WARN: PSI={psi:.4f} >= {thresholds.psi_warn:.2f}"
        if fail_on_warn:
            raise RuntimeError(msg)
        warned = True
        logger.warning(msg)

    # Update baseline after a non-failing run (rolling baseline).
    _init_drift_baseline(root, cur)
    logger.info("Updated drift baseline predictions.")

    logger.info("Monitoring complete.")
    return not warned
