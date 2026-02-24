"""
Stratified subset builder for the M5 dataset (CSV-on-disk for sales wide table).

Why this exists:
- The original M5 sales table has ~1900+ day columns (d_1..d_1941).
- Postgres has a hard limit of ~1600 columns, so we DO NOT store wide sales in Postgres.
- We compute stratification metrics (total sales + intermittency) from the CSV in chunks,
  then re-read only the selected series and melt to long format.
- Calendar + sell_prices live in Postgres and are joined after melting.

Output:
- data/processed/working_long.parquet
- outputs/reports/subset_report.md
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import List, Set

import numpy as np
import pandas as pd
from sqlalchemy import bindparam, text

from src.data.contracts import LongFeatureSchema
from src.utils.config import config
from src.utils.env import get_project_root, load_env
from src.utils.logs import logger



# ---------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------
def get_db_connection():
    """Backwards-compatible alias for the SQLAlchemy engine."""
    from src.utils.db import get_engine

    return get_engine()


# ---------------------------------------------------------------------
# CSV helpers
# ---------------------------------------------------------------------
def infer_d_cols(sales_path: Path) -> List[str]:
    """Read ONLY the header of the sales CSV and return sorted d_ columns."""
    header_cols = pd.read_csv(sales_path, nrows=0).columns.tolist()
    d_cols = [c for c in header_cols if re.fullmatch(r"d_\d+", str(c))]
    d_cols.sort(key=lambda c: int(c.split("_")[1]))
    return d_cols


def d_to_int(d: str) -> int:
    """Convert 'd_123' -> 123."""
    return int(str(d).split("_")[1])


def _validate_prices_uniqueness(prices: pd.DataFrame) -> None:
    key_cols = ["store_id", "item_id", "wm_yr_wk"]
    if not all(c in prices.columns for c in key_cols):
        raise ValueError(f"sell_prices must include columns: {key_cols}")

    dup = prices.duplicated(subset=key_cols, keep=False)
    if dup.any():
        sample = prices.loc[dup, key_cols].head(10)
        raise ValueError(
            "sell_prices contains duplicate keys (store_id,item_id,wm_yr_wk). "
            f"This would multiply rows during the merge. Sample:\n{sample}"
        )


def _validate_calendar_uniqueness(calendar: pd.DataFrame) -> None:
    if "d" not in calendar.columns:
        raise ValueError("calendar must include column: d")

    dup = calendar.duplicated(subset=["d"], keep=False)
    if dup.any():
        sample = calendar.loc[dup, ["d"]].head(10)
        raise ValueError(
            "calendar contains duplicate 'd' rows. "
            f"This would multiply rows during the merge. Sample:\n{sample}"
        )


def _validate_working_long(working: pd.DataFrame) -> None:
    key_cols = ["store_id", "item_id", "d_int"]
    dup = working.duplicated(subset=key_cols, keep=False)
    if dup.any():
        sample = working.loc[dup, key_cols].head(20)
        raise ValueError(
            "working_long contains duplicate keys (store_id,item_id,d_int). "
            f"Sample:\n{sample}"
        )

    validation_cfg = config.get("validation", {})
    enabled = bool(validation_cfg.get("enabled", False))
    sample_rows = int(validation_cfg.get("sample_rows", 50_000))

    if not enabled:
        return

    n = min(sample_rows, len(working))
    sample_df = working.sample(n=n, random_state=42) if n < len(working) else working

    # Fail fast if the schema is violated.
    LongFeatureSchema.validate(sample_df, lazy=True)


# ---------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------
def build_stratified_subset() -> None:
    """Builds a stratified subset (A/B/C) per store and saves a long-format dataset."""
    logger.info("Starting stratified subset build...")
    load_env(verbose=False)

    root = get_project_root()

    # ----------------------------
    # Config parameters
    # ----------------------------
    subset_cfg = config["subset"]
    cat_id = subset_cfg["cat_id"]
    states = subset_cfg["states"]
    train_end_d = int(subset_cfg["train_end_d"])
    n_A = int(subset_cfg["n_A"])
    n_B = int(subset_cfg["n_B"])
    n_C = int(subset_cfg["n_C"])
    min_sales_C = int(subset_cfg.get("min_sales_for_C", 1))

    split_cfg = config.get("split", {})
    valid_end = split_cfg.get("valid_end", None)
    valid_end = int(valid_end) if valid_end is not None else None

    engine = get_db_connection()

    # ----------------------------
    # Locate sales CSV (wide)
    # ----------------------------
    raw_dir = (root / config["paths"]["data_raw"] / "m5").resolve()
    sales_path = raw_dir / "sales_train_evaluation.csv"
    if not sales_path.exists():
        sales_path = raw_dir / "sales_train_validation.csv"
    if not sales_path.exists():
        raise FileNotFoundError(
            f"Sales file not found in {raw_dir}. "
            "Expected sales_train_evaluation.csv (or sales_train_validation.csv)."
        )

    logger.info(f"Reading sales from disk (CSV wide): {sales_path}")

    # ----------------------------
    # Infer d_ columns from header
    # ----------------------------
    id_cols = ["id", "item_id", "dept_id", "cat_id", "store_id", "state_id"]

    all_d_cols = infer_d_cols(sales_path)
    if not all_d_cols:
        raise RuntimeError(f"No d_ columns found in {sales_path}.")

    # Train range: d_1..d_train_end
    d_cols_train = [c for c in all_d_cols if d_to_int(c) <= train_end_d]
    if not d_cols_train:
        raise RuntimeError(
            f"d_cols_train ended empty. train_end_d={train_end_d}, max d in file={all_d_cols[-1]}"
        )

    # Valid range for final melt: d_1..d_valid_end (or all available if not configured)
    if valid_end is None:
        valid_end = d_to_int(all_d_cols[-1])
    d_cols_all = [c for c in all_d_cols if d_to_int(c) <= valid_end]
    if not d_cols_all:
        raise RuntimeError(
            f"d_cols_all ended empty. valid_end={valid_end}, max d in file={all_d_cols[-1]}"
        )

    logger.info(f"d_cols_train: {d_cols_train[0]}..{d_cols_train[-1]} (n={len(d_cols_train)})")
    logger.info(f"d_cols_all:   {d_cols_all[0]}..{d_cols_all[-1]} (n={len(d_cols_all)})")

    # ----------------------------
    # 1) Compute stratification metrics from CSV in chunks
    # ----------------------------
    logger.info(
        f"Computing stratification metrics using d_1..d_{train_end_d} "
        f"({len(d_cols_train)} columns) in chunks..."
    )

    usecols_metrics = id_cols + d_cols_train
    metrics_parts: list[pd.DataFrame] = []

    for chunk in pd.read_csv(sales_path, usecols=usecols_metrics, chunksize=10_000):
        chunk = chunk[(chunk["cat_id"] == cat_id) & (chunk["state_id"].isin(states))]
        if chunk.empty:
            continue

        dvals = chunk[d_cols_train].to_numpy(dtype=np.int32, copy=False)
        total_sales = dvals.sum(axis=1)
        zero_count = (dvals == 0).sum(axis=1)
        zero_pct = zero_count / float(len(d_cols_train))

        metrics_parts.append(
            pd.DataFrame(
                {
                    "id": chunk["id"].values,
                    "item_id": chunk["item_id"].values,
                    "dept_id": chunk["dept_id"].values,
                    "cat_id": chunk["cat_id"].values,
                    "store_id": chunk["store_id"].values,
                    "state_id": chunk["state_id"].values,
                    "total_sales": total_sales,
                    "zero_count": zero_count,
                    "zero_pct": zero_pct,
                }
            )
        )

    if not metrics_parts:
        raise ValueError(f"No rows matched cat_id={cat_id} and states={states} in {sales_path.name}.")

    df_metrics = pd.concat(metrics_parts, ignore_index=True)
    logger.info(f"Loaded {len(df_metrics)} candidate series for stratification (metrics only).")

    # ----------------------------
    # 2) Stratified selection per store
    # ----------------------------
    selected_parts: list[pd.DataFrame] = []
    stores = df_metrics["store_id"].unique()

    for store in stores:
        sub = df_metrics[df_metrics["store_id"] == store].copy()
        sub = sub.sort_values("total_sales", ascending=False)

        bucket_A = sub.head(n_A).copy()
        bucket_A["bucket"] = "A"

        remaining = sub.iloc[n_A:].copy()

        if len(remaining) > n_B:
            mid_idx = len(remaining) // 2
            start_b = max(0, mid_idx - n_B // 2)
            end_b = start_b + n_B
            bucket_B = remaining.iloc[start_b:end_b].copy()
        else:
            bucket_B = remaining.head(n_B).copy()
        bucket_B["bucket"] = "B"

        remaining_after_B = remaining.drop(bucket_B.index, errors="ignore")

        candidates_C = remaining_after_B[
            (remaining_after_B["zero_pct"] > 0.5) & (remaining_after_B["total_sales"] >= min_sales_C)
        ].copy()

        bucket_C = candidates_C.sample(n_C, random_state=42).copy() if len(candidates_C) >= n_C else candidates_C.copy()
        bucket_C["bucket"] = "C"

        selected = pd.concat([bucket_A, bucket_B, bucket_C], ignore_index=True)
        selected_parts.append(selected)

        logger.info(
            f"Store {store}: Selected A={len(bucket_A)}, B={len(bucket_B)}, C={len(bucket_C)} "
            f"(candidates_C={len(candidates_C)})"
        )

    selected_meta = pd.concat(selected_parts, ignore_index=True)
    logger.info(f"Total selected series: {len(selected_meta)}")

    selected_id_set: Set[str] = set(selected_meta["id"].astype(str).tolist())

    # ----------------------------
    # 3) Re-read ONLY the selected wide rows and melt to long
    # ----------------------------
    logger.info(
        "Reloading selected wide rows from CSV for melt "
        f"(cols: {len(id_cols) + len(d_cols_all)} | d range: {d_cols_all[0]}..{d_cols_all[-1]})"
    )

    usecols_wide = id_cols + d_cols_all
    wide_parts: list[pd.DataFrame] = []

    for chunk in pd.read_csv(sales_path, usecols=usecols_wide, chunksize=5_000):
        chunk = chunk[chunk["id"].isin(selected_id_set)]
        if not chunk.empty:
            wide_parts.append(chunk)

    if not wide_parts:
        raise ValueError(
            "Selected IDs not found when re-reading sales file. "
            "This is unexpected; check the 'id' format consistency."
        )

    final_subset_wide = pd.concat(wide_parts, ignore_index=True)

    final_subset_wide = final_subset_wide.merge(
        selected_meta[["id", "bucket", "total_sales", "zero_pct"]],
        on="id",
        how="left",
    )

    logger.info("Melting to long format...")
    melted = final_subset_wide.melt(
        id_vars=["id", "item_id", "dept_id", "cat_id", "store_id", "state_id", "bucket"],
        value_vars=d_cols_all,
        var_name="d",
        value_name="sales",
    )

    melted["d_int"] = melted["d"].map(d_to_int).astype(np.int32)

    # ----------------------------
    # 4) Join Calendar & Prices from Postgres
    # ----------------------------
    logger.info("Joining calendar...")

    cal_sql = text(
        """
        SELECT *
        FROM raw.calendar
        WHERE substring(d, 3)::int <= :valid_end
        """
    )
    calendar = pd.read_sql(cal_sql, engine, params={"valid_end": int(valid_end)})
    _validate_calendar_uniqueness(calendar)

    if "wm_yr_wk" not in calendar.columns:
        raise ValueError("calendar must include column: wm_yr_wk")

    logger.info("Joining sell_prices...")

    target_items = sorted(final_subset_wide["item_id"].astype(str).unique().tolist())
    target_stores = sorted(final_subset_wide["store_id"].astype(str).unique().tolist())

    prices_sql = (
        text(
            """
            SELECT *
            FROM raw.sell_prices
            WHERE item_id IN :items
              AND store_id IN :stores
            """
        )
        .bindparams(bindparam("items", expanding=True))
        .bindparams(bindparam("stores", expanding=True))
    )
    prices = pd.read_sql(prices_sql, engine, params={"items": target_items, "stores": target_stores})
    _validate_prices_uniqueness(prices)

    working = melted.merge(calendar, on="d", how="left")
    if working["wm_yr_wk"].isna().any():
        missing = int(working["wm_yr_wk"].isna().sum())
        raise ValueError(f"Calendar join produced missing wm_yr_wk values (n_missing={missing}).")

    working = working.merge(prices, on=["store_id", "item_id", "wm_yr_wk"], how="left")

    # ----------------------------
    # 5) Final polish + dtypes
    # ----------------------------
    logger.info("Final polishing & dtype optimization...")

    if "date" in working.columns:
        working["date"] = pd.to_datetime(working["date"], errors="coerce")

    # sales is intentionally nullable (future days / unknowns). Do not coerce to int.
    working["sales"] = working["sales"].astype(np.float32)

    if "sell_price" in working.columns:
        working["sell_price"] = working["sell_price"].astype(np.float32)

    working = working.sort_values(["store_id", "item_id", "d_int"]).reset_index(drop=True)

    _validate_working_long(working)

    # ----------------------------
    # 6) Save outputs
    # ----------------------------
    out_path = (root / config["paths"]["data_processed"] / "working_long.parquet").resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    logger.info(f"Saving {len(working)} rows to {out_path} ...")
    working.to_parquet(out_path, index=False)

    report_path = (root / config["paths"]["outputs"] / "reports" / "subset_report.md").resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)
    _generate_subset_report(selected_meta, report_path)

    logger.info("Stratified subset build complete ✅")


def _generate_subset_report(selected_meta: pd.DataFrame, path: Path) -> None:
    """Creates a small markdown report describing bucket sizes and average metrics per store."""
    stats = (
        selected_meta.groupby(["store_id", "bucket"])
        .agg(
            count=("id", "count"),
            avg_total_sales=("total_sales", "mean"),
            avg_zero_pct=("zero_pct", "mean"),
        )
        .reset_index()
        .sort_values(["store_id", "bucket"])
    )

    md = "# Stratified Subset Report\n\n"
    md += stats.to_markdown(index=False)

    path.write_text(md, encoding="utf-8")
    logger.info(f"Subset report saved to {path}")


if __name__ == "__main__":
    build_stratified_subset()
