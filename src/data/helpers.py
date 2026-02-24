"""Helpers for inference-time data construction."""

from __future__ import annotations

import pandas as pd

from src.utils.env import load_env
from src.utils.db import get_engine
from src.utils.logs import logger


def get_future_skeleton(
    start_d: int,
    end_d: int,
    store_ids: list[str] | None = None,
    series_pairs: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Build the future "skeleton" dataframe for inference.

    The skeleton defines the cartesian product:
      (target day D in [start_d..end_d]) × (series: store_id,item_id)

    It joins:
      - calendar attributes (per day)
      - sell_price (per store_id,item_id,wm_yr_wk) as a LEFT join

    Parameters
    ----------
    start_d, end_d:
        M5 day index range (inclusive).
    store_ids:
        Optional filter of stores (useful to speed up when you know the subset).
    series_pairs:
        Optional DataFrame with columns ['store_id','item_id'] defining the target universe.
        If provided, it takes precedence over querying all sell_prices pairs.

    Returns
    -------
    pd.DataFrame
        Columns include:
          - d, d_int, date, wm_yr_wk
          - store_id, item_id
          - sell_price
          - calendar static fields (wday, month, year, snap_*, event_*)
    """
    load_env(verbose=False)
    engine = get_engine()

    # 1) Calendar subset
    cal_query = """
    SELECT d, date, wm_yr_wk, wday, month, year,
           snap_ca, snap_tx, snap_wi,
           event_name_1, event_type_1
    FROM raw.calendar
    """
    cal = pd.read_sql(cal_query, engine)
    cal["d_int"] = cal["d"].str.split("_").str[1].astype(int)
    cal = cal[(cal["d_int"] >= start_d) & (cal["d_int"] <= end_d)].copy()
    if cal.empty:
        logger.warning("Calendar returned no rows for d_int in [%s, %s]", start_d, end_d)
        return pd.DataFrame()

    # 2) Series universe
    if series_pairs is not None:
        pairs = series_pairs[["store_id", "item_id"]].drop_duplicates().copy()
    else:
        price_query = "SELECT DISTINCT store_id, item_id FROM raw.sell_prices"
        if store_ids:
            sid_str = str(tuple(store_ids)) if len(store_ids) > 1 else f"('{store_ids[0]}')"
            price_query += f" WHERE store_id IN {sid_str}"
        pairs = pd.read_sql(price_query, engine)

    if pairs.empty:
        logger.warning("No (store_id,item_id) pairs found for skeleton universe.")
        return pd.DataFrame()

    # 3) Cartesian product day × series
    cal["_k"] = 1
    pairs["_k"] = 1
    skeleton = cal.merge(pairs, on="_k", how="inner").drop(columns=["_k"])

    # 4) LEFT join sell_price by (store,item,week)
    price_query = "SELECT store_id, item_id, wm_yr_wk, sell_price FROM raw.sell_prices"
    if store_ids:
        sid_str = str(tuple(store_ids)) if len(store_ids) > 1 else f"('{store_ids[0]}')"
        price_query += f" WHERE store_id IN {sid_str}"
    prices = pd.read_sql(price_query, engine)

    out = skeleton.merge(prices, on=["store_id", "item_id", "wm_yr_wk"], how="left")

    return out
