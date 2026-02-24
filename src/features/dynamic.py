"""Dynamic (time-dependent) feature engineering.

IMPORTANT (Leakage):
Any feature derived from the target 'sales' must use at least shift(1) so that
at day t we only use information available up to t-1.
"""

from __future__ import annotations

import pandas as pd

from src.utils.config import config


def add_dynamic_features(df: pd.DataFrame) -> pd.DataFrame:
    """Add lag and rolling-window features per (store_id,item_id).

    Required columns:
      - store_id, item_id, d_int, sales

    Returns a new DataFrame (copy) with lag_* and rolling_* columns added.
    """
    if df.empty:
        return df

    # Defensive defaults if config is not available (e.g. during very early setup)
    lags = [1, 7, 28]
    windows = [7, 28]
    if config is not None:
        lags = config["features"]["lags"]
        windows = config["features"]["windows"]

    out = df.copy()

    # Ensure deterministic ordering to avoid leakage from unsorted input
    out = out.sort_values(["store_id", "item_id", "d_int"]).reset_index(drop=True)

    g = out.groupby(["store_id", "item_id"])["sales"]

    # 1) Lags
    for lag in lags:
        out[f"lag_{lag}"] = g.shift(lag)

    # 2) Rolling features computed on sales shifted by 1 day (no same-day leakage)
    base_shift = 1
    for w in windows:
        shifted = g.shift(base_shift)
        out[f"rolling_mean_{w}"] = shifted.rolling(w).mean()
        out[f"rolling_std_{w}"] = shifted.rolling(w).std()

    return out
