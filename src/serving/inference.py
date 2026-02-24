import pandas as pd
import numpy as np
from typing import Dict, Any
from src.utils.logs import logger
from src.models.lgbm import predict_lgbm


def _normalize_snap_to_lower(df: pd.DataFrame) -> pd.DataFrame:
    """
    Keep snap columns in lowercase: snap_ca, snap_tx, snap_wi.
    If something upstream accidentally has snap_CA/TX/WI, normalize to lowercase.
    """
    df = df.copy()
    rename_map = {
        "snap_CA": "snap_ca",
        "snap_TX": "snap_tx",
        "snap_WI": "snap_wi",
    }
    cols = {k: v for k, v in rename_map.items() if k in df.columns}
    if cols:
        df = df.rename(columns=cols)
    return df


def _fill_future_defaults(df: pd.DataFrame) -> pd.DataFrame:
    """Fill safe defaults for future skeleton (no leakage)."""
    df = df.copy()

    # Events: treat missing as "None" category
    for c in ["event_name_1", "event_type_1"]:
        if c in df.columns:
            df[c] = df[c].fillna("None").astype(str)

    # SNAP: missing -> 0
    for c in ["snap_ca", "snap_tx", "snap_wi"]:
        if c in df.columns:
            df[c] = df[c].fillna(0).astype(int)

    # sell_price: if missing, keep NaN (LGBM can handle), but warn if too many
    if "sell_price" in df.columns:
        miss = df["sell_price"].isna().mean()
        if miss > 0.01:
            logger.warning(f"sell_price has {miss:.1%} missing values in skeleton (this can degrade predictions).")

    return df


def _to_category(df: pd.DataFrame, cols) -> pd.DataFrame:
    df = df.copy()
    for c in cols:
        if c in df.columns:
            try:
                df[c] = df[c].astype("category")
            except Exception:
                # keep as-is if conversion fails
                pass
    return df


def predict_batch(
    model_bundle: Dict[str, Any],
    df_history_long: pd.DataFrame,
    df_future_skeleton: pd.DataFrame,
    start_d: int,
    end_d: int,
    strategy: str = "direct_multi_horizon",
) -> pd.DataFrame:
    """
    Direct multi-horizon inference (single model + feature 'h') consistent with SupervisedBuilder.build_direct:

    Training uses:
      - Static features from target day D (calendar + price)
      - Dynamic features from origin day (D - h), via groupby-shift(h)

    For real batch inference at cutoff_d = start_d - 1:
      - origin is fixed at cutoff_d
      - so dynamic features are taken from the cutoff day row and repeated for all horizons
      - static features come from future skeleton rows (D in [start_d..end_d])
      - h = D - cutoff_d

    Returns columns: store_id, item_id, d_int, date (if present), yhat, and optional qXX columns.
    """
    if strategy != "direct_multi_horizon":
        raise ValueError(f"Unsupported strategy: {strategy}")

    if df_history_long is None or df_history_long.empty:
        raise ValueError("df_history_long is empty (need engineered history with features).")
    if df_future_skeleton is None or df_future_skeleton.empty:
        raise ValueError("df_future_skeleton is empty (need future skeleton).")

    # Unwrap model bundle
    if not isinstance(model_bundle, dict):
        model_bundle = {"point": model_bundle}

    model_point = model_bundle.get("point")
    if model_point is None:
        raise ValueError("model_bundle must contain key 'point' (trained LGBM model).")

    quantiles = model_bundle.get("quantiles", {}) or {}

    start_d = int(start_d)
    end_d = int(end_d)
    if end_d < start_d:
        raise ValueError("end_d must be >= start_d")

    cutoff_d = start_d - 1
    H = end_d - start_d + 1

    hist = df_history_long.copy()
    fut = df_future_skeleton.copy()

    # Normalize snap naming to lowercase
    hist = _normalize_snap_to_lower(hist)
    fut = _normalize_snap_to_lower(fut)

    # Ensure d_int int
    hist["d_int"] = hist["d_int"].astype(int)
    fut["d_int"] = fut["d_int"].astype(int)

    # Keep only prediction window in skeleton
    fut = fut[(fut["d_int"] >= start_d) & (fut["d_int"] <= end_d)].copy()
    if fut.empty:
        logger.error("Future skeleton has no rows in the requested d_int window.")
        return pd.DataFrame()

    fut = _fill_future_defaults(fut)

    # Build cutoff "state" rows (one per store_id,item_id)
    state = hist[hist["d_int"] == cutoff_d].copy()
    if state.empty:
        raise ValueError(f"No history rows found at cutoff_d={cutoff_d}. "
                         f"Ensure df_history_long includes that day.")

    # Model expects these feature names
    model_features = list(model_point.feature_name())

    # Add h feature (needed by direct_multi_horizon)
    fut["h"] = fut["d_int"] - cutoff_d

    # Bring any missing item/store metadata + dynamic features from cutoff state
    # Only bring columns the model uses and that are missing in fut
    key = ["store_id", "item_id"]
    to_bring = [c for c in model_features if (c not in fut.columns and c in state.columns)]
    if to_bring:
        state_small = state[key + to_bring].drop_duplicates(subset=key).copy()
        fut = fut.merge(state_small, on=key, how="left")

    # If model expects columns not present anywhere, create as NaN (LGBM can handle; but warn)
    still_missing = [c for c in model_features if c not in fut.columns]
    if still_missing:
        logger.warning(f"Some model features are missing from prediction frame and will be created as NaN: {still_missing}")
        for c in still_missing:
            fut[c] = np.nan

    # Drop rows where dynamic lag/rolling features are NaN (usually means insufficient history)
    dyn_need = [c for c in model_features if c.startswith("lag_") or c.startswith("rolling_")]
    if dyn_need:
        before = len(fut)
        fut = fut.dropna(subset=dyn_need, how="any")
        dropped = before - len(fut)
        if dropped > 0:
            logger.warning(f"Dropped {dropped} rows due to missing dynamic features at cutoff (insufficient history).")

    if fut.empty:
        logger.error("After dropping insufficient-history rows, prediction frame is empty.")
        return pd.DataFrame()

    # Cast common categoricals (matches FeatureBuilder intent)
    cat_cols = ["item_id", "dept_id", "cat_id", "store_id", "state_id", "event_name_1", "event_type_1"]
    fut = _to_category(fut, cat_cols)

    # Predict point
    yhat = predict_lgbm(model_point, fut)
    yhat = np.clip(yhat, 0.0, None)  # safety for non-negative domain
    out_cols = [c for c in ["store_id", "item_id", "d_int", "date", "sell_price"] if c in fut.columns]
    out = fut[out_cols].copy()
    out["yhat"] = yhat

    # Predict quantiles (optional)
    def _qcol(alpha: Any) -> str:
        try:
            a = float(alpha)
        except Exception:
            a = float(str(alpha))
        return f"q{int(round(a * 100))}"

    for q, qm in quantiles.items():
        col = _qcol(q)
        qhat = predict_lgbm(qm, fut)
        qhat = np.clip(qhat, 0.0, None)
        out[col] = qhat

    out = out.sort_values(["store_id", "item_id", "d_int"]).reset_index(drop=True)
    return out
