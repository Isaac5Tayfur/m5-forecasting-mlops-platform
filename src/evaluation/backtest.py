# src/evaluation/backtest.py

from __future__ import annotations

from pathlib import Path

import mlflow
import pandas as pd

from src.data.helpers import get_future_skeleton
from src.data.supervised import SupervisedBuilder
from src.metrics.business import error_analysis
from src.models.lgbm import train_lgbm
from src.serving.inference import predict_batch
from src.utils.config import config
from src.utils.env import get_project_root
from src.utils.logs import logger
from src.utils.mlflow_utils import log_metrics_dict, log_params_dict, setup_mlflow


def run_backtest(
    folds: int = 3,
    step: int = 28,
    smoke: bool = False,
    feature_version: str = "v1",
) -> None:
    """
    Walk-forward backtest (expanding window).

    - Train on d_int <= cutoff
    - Predict cutoff+1 .. cutoff+step
    - Evaluate against realized sales in that horizon

    Writes:
      - outputs/reports/backtest.md (+ preds parquet)
      - outputs/reports_smoke/backtest_smoke.md (+ preds parquet) if smoke
    """
    if folds <= 0:
        raise ValueError("folds must be >= 1")
    if step <= 0:
        raise ValueError("step must be >= 1")

    logger.info("Starting Real Backtest (folds=%s, step=%s, fv=%s)...", folds, step, feature_version)

    setup_mlflow()

    root = get_project_root()

    features_path = (
        root
        / Path(config["paths"]["data_features"])
        / f"features_{feature_version}.parquet"
    )
    if not features_path.exists():
        raise FileNotFoundError(
            f"Features not found at {features_path}. Run: python -m src.cli features build --version {feature_version}"
        )

    df_full = pd.read_parquet(features_path)

    required_cols = {"store_id", "item_id", "d_int", "date", "sales"}
    missing = required_cols - set(df_full.columns)
    if missing:
        raise ValueError(f"features file is missing required columns: {sorted(missing)}")

    if "lag_28" not in df_full.columns:
        raise ValueError("features file must include 'lag_28' for naive baseline comparison.")

    if smoke:
        logger.info("Running in SMOKE mode: 1 fold, subset of items.")
        folds = 1
        sample_items = df_full["item_id"].drop_duplicates().head(80)
        df_full = df_full[df_full["item_id"].isin(sample_items)].copy()
    
    horizon = int(config.get("model", {}).get("horizon", config.get("horizon", 28)))
    gap_days = int(config.get("model", {}).get("gap_days", 28))
    valid_window = int(config.get("backtest", {}).get("valid_window_days", horizon))
    # Safety: the direct multi-horizon model is trained only for horizons 1..`horizon`.
    # Backtest `step` defines the prediction window length. If `step > horizon`, the model would
    # extrapolate beyond trained horizons, producing unreliable metrics/preds.
    if int(step) > int(horizon):
        raise ValueError(
            f"Backtest --step ({step}) is greater than model horizon ({horizon}). "
            "This would extrapolate beyond trained horizons (1..horizon) and makes results unreliable. "
            "Fix: set configs/default.yaml horizon >= step (recommended: match), or rerun with --step <= horizon."
        )


    sb = SupervisedBuilder(horizon=horizon)
    df_sup = sb.build_direct(df_full, gap_days=gap_days)

    max_d = int(df_full["d_int"].max())
    last_cutoff = max_d - step
    if last_cutoff <= 0:
        raise ValueError("Not enough history to run backtest with the given step/horizon.")

    cutoffs: list[int] = []
    cur = last_cutoff
    for _ in range(folds):
        cutoffs.append(cur)
        cur -= step
        if cur <= 0:
            break
    cutoffs = list(reversed(cutoffs))
    folds = len(cutoffs)

    if folds == 0:
        raise ValueError("Computed 0 folds. Adjust folds/step or ensure enough history.")

    logger.info("Backtest cutoffs: %s", cutoffs)

    report_dir = root / Path(config["paths"]["outputs"]) / ("reports_smoke" if smoke else "reports")
    report_dir.mkdir(parents=True, exist_ok=True)

    with mlflow.start_run(run_name="backtest_smoke" if smoke else "backtest") as _parent:
        log_params_dict(
            {
                "folds": folds,
                "step": step,
                "feature_version": feature_version,
                "smoke": smoke,
            }
        )

        all_fold_metrics = []
        all_fold_naive_metrics = []
        all_preds = []

        for fold_idx, cutoff_d in enumerate(cutoffs, start=1):
            start_d = cutoff_d + 1
            end_d = cutoff_d + step

            df_hist = df_full[df_full["d_int"] <= cutoff_d].copy()
            if df_hist.empty:
                raise RuntimeError(f"Fold {fold_idx}: history frame is empty for cutoff_d={cutoff_d}")

            series_pairs = df_hist[["store_id", "item_id"]].drop_duplicates()

            df_future = get_future_skeleton(
                start_d=start_d,
                end_d=end_d,
                series_pairs=series_pairs,
            )
            if df_future.empty:
                raise RuntimeError(f"Fold {fold_idx}: future skeleton empty for {start_d}..{end_d}")

            # Supervised dataset for this fold (target day <= cutoff)
            df_sup_fold = df_sup[df_sup["d_int"] <= cutoff_d].copy()

            split_d = cutoff_d - valid_window
            df_train_sup = df_sup_fold[df_sup_fold["d_int"] <= split_d].copy()
            df_valid_sup = df_sup_fold[df_sup_fold["d_int"] > split_d].copy()

            # Safety fallback (SMOKE / tiny history)
            if df_train_sup.empty or df_valid_sup.empty:
                df_train_sup = df_sup_fold
                df_valid_sup = None

            with mlflow.start_run(run_name=f"fold_{fold_idx}", nested=True):
                log_params_dict(
                    {
                        "fold": fold_idx,
                        "cutoff_d": cutoff_d,
                        "start_d": start_d,
                        "end_d": end_d,
                        "horizon": horizon,
                        "gap_days": gap_days,
                        "valid_window": valid_window,
                        "split_d": split_d,
                    }
                )

                model = train_lgbm(df_train=df_train_sup, df_valid=df_valid_sup)

                preds = predict_batch(
                    model_bundle=model,
                    df_history_long=df_hist,  # IMPORTANT: keep full history for cutoff state
                    df_future_skeleton=df_future,
                    start_d=start_d,
                    end_d=end_d,
                )
                if preds.empty:
                    raise RuntimeError(f"Fold {fold_idx}: prediction returned empty dataframe.")

                truth = df_full[
                    (df_full["d_int"] >= start_d) & (df_full["d_int"] <= end_d)
                ][["store_id", "item_id", "d_int", "sales"]].rename(columns={"sales": "sales_true"})

                res = preds.merge(truth, on=["store_id", "item_id", "d_int"], how="left")
                res["fold"] = fold_idx

                baseline = df_full[
                    (df_full["d_int"] >= start_d) & (df_full["d_int"] <= end_d)
                ][["store_id", "item_id", "d_int", "lag_28"]].rename(columns={"lag_28": "yhat_naive"})

                res = res.merge(baseline, on=["store_id", "item_id", "d_int"], how="left")
                res["yhat_naive"] = res["yhat_naive"].fillna(0.0).clip(lower=0.0)

                met = error_analysis(res, target="sales_true", pred="yhat")
                met["fold"] = fold_idx

                met_naive = error_analysis(res, target="sales_true", pred="yhat_naive")
                met_naive["fold"] = fold_idx

                log_metrics_dict(met, prefix="model")
                log_metrics_dict(met_naive, prefix="naive")

                all_fold_metrics.append(met)
                all_fold_naive_metrics.append(met_naive)
                all_preds.append(res)

        metrics_df = pd.DataFrame(all_fold_metrics)
        naive_metrics_df = pd.DataFrame(all_fold_naive_metrics)

        preds_df = pd.concat(all_preds, ignore_index=True)
        preds_out = report_dir / ("backtest_preds_smoke.parquet" if smoke else "backtest_preds.parquet")
        preds_df.to_parquet(preds_out, index=False)

        report_path = report_dir / ("backtest_smoke.md" if smoke else "backtest.md")
        avg = metrics_df.drop(columns=["fold"], errors="ignore").mean(numeric_only=True)
        avg_naive = naive_metrics_df.drop(columns=["fold"], errors="ignore").mean(numeric_only=True)

        md = []
        md.append(f"# Backtest Report ({'SMOKE' if smoke else 'FULL'})\n")
        md.append(f"- folds: {folds}\n")
        md.append(f"- step: {step}\n")
        md.append(f"- feature_version: {feature_version}\n")
        md.append(f"- series: {df_full[['store_id','item_id']].drop_duplicates().shape[0]}\n")
        md.append(f"- baseline: lag_28\n\n")

        md.append("## Per-fold metrics (Model)\n\n")
        md.append(metrics_df.to_markdown(index=False))
        md.append("\n\n## Per-fold metrics (Naive baseline)\n\n")
        md.append(naive_metrics_df.to_markdown(index=False))

        md.append("\n\n## Average metrics\n\n")
        md.append(pd.DataFrame([avg]).to_markdown(index=False))
        md.append("\n\n## Average metrics (Naive)\n\n")
        md.append(pd.DataFrame([avg_naive]).to_markdown(index=False))

        report_path.write_text("\n".join(md), encoding="utf-8")

        mlflow.log_artifact(str(report_path), artifact_path="backtest")
        mlflow.log_artifact(str(preds_out), artifact_path="backtest")

        log_metrics_dict(avg.to_dict(), prefix="avg_model")
        log_metrics_dict(avg_naive.to_dict(), prefix="avg_naive")

    logger.info("Backtest complete. Report: %s", report_path)
    logger.info("Backtest preds: %s", preds_out)
