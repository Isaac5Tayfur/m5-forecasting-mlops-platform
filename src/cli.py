"""Typer-based CLI entrypoint for the M5 Forecasting Product.

Run examples (local):
  python -m src.cli --help
  python -m src.cli etl extract-zips
  python -m src.cli etl load-db
  python -m src.cli etl build-subset
  python -m src.cli features build --version v1
  python -m src.cli train lgbm --feature-version v1 --quantiles
  python -m src.cli predict batch --as-of-date 2016-04-24 --feature-version v1
  python -m src.cli monitor run --as-of-date 2016-04-24 --feature-version v1
  python -m src.cli backtest run --folds 3 --step 28 --feature-version v1
  python -m src.cli pipeline run --feature-version v1 --as-of-date 2016-04-24

In Docker:
  docker compose --profile app run --rm app python -m src.cli --help
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Optional

import subprocess
import sys
import warnings

# Silence setuptools/distutils compatibility noise (third-party import-order; does not affect results).
warnings.filterwarnings(
    "ignore",
    message=r".*Distutils was imported before Setuptools.*",
    category=UserWarning,
)
warnings.filterwarnings(
    "ignore",
    message=r".*Setuptools is replacing distutils.*",
    category=UserWarning,
)

import typer

from src.utils.env import load_env
from src.utils.logs import setup_logger
from src.utils.config import config
from src.utils.run_context import resolve_run_id, write_run_manifest

logger = setup_logger()

app = typer.Typer(name="m5-product", help="M5 Forecasting Production Pipeline")

pipeline_app = typer.Typer(name="pipeline", help="End-to-end orchestration (one command).")
etl_app = typer.Typer(name="etl", help="ETL subcommands")
features_app = typer.Typer(name="features", help="Feature engineering subcommands")
train_app = typer.Typer(name="train", help="Training subcommands")
backtest_app = typer.Typer(name="backtest", help="Backtest / evaluation subcommands")
predict_app = typer.Typer(name="predict", help="Batch prediction subcommands")
monitor_app = typer.Typer(name="monitor", help="Monitoring / drift subcommands")
dashboard_app = typer.Typer(name="dashboard", help="Streamlit dashboard")
qa_app = typer.Typer(name="qa", help="Quality checks (tests, sanity checks)")
serve_app = typer.Typer(name="serve", help="Online serving (FastAPI)")

app.add_typer(pipeline_app)
app.add_typer(etl_app)
app.add_typer(features_app)
app.add_typer(train_app)
app.add_typer(backtest_app)
app.add_typer(predict_app)
app.add_typer(monitor_app)
app.add_typer(dashboard_app)
app.add_typer(qa_app)
app.add_typer(serve_app)


@app.callback()
def _bootstrap() -> None:
    """Load .env once at startup (silent by default)."""
    load_env(verbose=False)


def _resolve_horizon() -> int:
    model_cfg = config.get("model", {})
    if "horizon" in model_cfg:
        return int(model_cfg["horizon"])
    if "horizon" in config:
        return int(config["horizon"])
    return 28


def _infer_as_of_date_from_db(horizon: int) -> str:
    """Infer a safe default as_of_date from Postgres.

    Strategy: MAX(raw.calendar.date) - horizon days.

    This requires:
      - Postgres reachable
      - raw.calendar table exists
      - raw.calendar contains at least one row
    """
    from src.utils.db import get_engine
    from sqlalchemy.exc import ProgrammingError, SQLAlchemyError

    engine = get_engine()

    try:
        with engine.connect() as conn:
            # Fast, explicit existence check (Postgres-only).
            table_ref = conn.exec_driver_sql("SELECT to_regclass('raw.calendar');").scalar()
            if table_ref is None:
                raise RuntimeError(
                    "Cannot infer --as-of-date because Postgres table raw.calendar does not exist. "
                    "Run 'python -m src.cli etl load-db' (or run the full pipeline without --skip-db-load), "
                    "or pass --as-of-date explicitly."
                )

            max_date = conn.exec_driver_sql("SELECT MAX(date) FROM raw.calendar;").scalar()

    except ProgrammingError as e:
        raise RuntimeError(
            "Cannot infer --as-of-date due to a database programming error while reading raw.calendar. "
            "Verify the schema/table exists and the DB user has permissions, or pass --as-of-date explicitly."
        ) from e
    except SQLAlchemyError as e:
        raise RuntimeError(
            "Cannot infer --as-of-date due to a database error (connectivity/SQLAlchemy). "
            "Check DB connectivity and credentials, or pass --as-of-date explicitly."
        ) from e

    if max_date is None:
        raise RuntimeError(
            "Cannot infer --as-of-date because raw.calendar is empty. "
            "Run 'python -m src.cli etl load-db' (ensure data is loaded), or pass --as-of-date explicitly."
        )

    if isinstance(max_date, str):
        max_date = date.fromisoformat(max_date)

    inferred = max_date - timedelta(days=int(horizon))
    return inferred.isoformat()


def _echo_pipeline_plan(plan) -> None:
    typer.echo("=== PIPELINE PLAN ===")
    for name, enabled, meta in plan:
        flag = "RUN " if enabled else "SKIP"
        suffix = f"  {meta}" if meta else ""
        typer.echo(f"{flag}  {name}{suffix}")


@pipeline_app.command("run")
def pipeline_run(
    feature_version: str = typer.Option("v1", "--feature-version", help="Feature version tag."),
    as_of_date: Optional[str] = typer.Option(None, "--as-of-date", help="Forecast origin date (YYYY-MM-DD)."),
    quantiles: bool = typer.Option(True, "--quantiles/--no-quantiles", help="Train quantile models."),
    backtest_folds: int = typer.Option(3, "--backtest-folds", help="Number of folds for backtesting."),
    backtest_step: int = typer.Option(28, "--backtest-step", help="Step size for backtesting (days)."),
    smoke_backtest: bool = typer.Option(False, "--smoke-backtest", help="Run backtest in smoke mode."),
    force_extract: bool = typer.Option(False, "--force-extract", help="Force re-extraction of the Kaggle zip."),
    skip_extract: bool = typer.Option(False, "--skip-extract", help="Skip zip extraction."),
    skip_db_load: bool = typer.Option(False, "--skip-db-load", help="Skip loading raw tables into Postgres."),
    skip_subset: bool = typer.Option(False, "--skip-subset", help="Skip subset/working dataset build."),
    skip_features: bool = typer.Option(False, "--skip-features", help="Skip feature build."),
    skip_train: bool = typer.Option(False, "--skip-train", help="Skip training."),
    skip_predict: bool = typer.Option(False, "--skip-predict", help="Skip batch predictions."),
    skip_backtest: bool = typer.Option(False, "--skip-backtest", help="Skip backtest."),
    skip_monitor: bool = typer.Option(False, "--skip-monitor", help="Skip monitoring."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Print the plan and exit (no work performed)."),
    fail_on_warn: bool = typer.Option(False, "--fail-on-warn", help="Treat monitoring warnings as failures."),
    run_id: Optional[str] = typer.Option(
        None,
        "--run-id",
        help="Logical pipeline run id used to write a run manifest under outputs/runs/<run_id>/ (optional).",
    ),
):
    """Run the full pipeline in order (ETL → Features → Train → Predict → Backtest → Monitor)."""
    horizon = _resolve_horizon()

    resolved_as_of = as_of_date
    needs_as_of = (not skip_predict) or (not skip_monitor)

    # For display only (we may infer later).
    plan_as_of = resolved_as_of if resolved_as_of is not None else "AUTO"

    plan = [
        ("etl extract-zips", not skip_extract, {"force": force_extract}),
        ("etl load-db", not skip_db_load, {}),
        ("etl build-subset", not skip_subset, {}),
        (f"features build ({feature_version})", not skip_features, {}),
        (f"train lgbm ({feature_version})", not skip_train, {"quantiles": quantiles}),
        (f"predict batch ({feature_version})", not skip_predict, {"as_of_date": plan_as_of}),
        (f"backtest run ({feature_version})", not skip_backtest, {"smoke": smoke_backtest}),
        (f"monitor run ({feature_version})", not skip_monitor, {"as_of_date": plan_as_of}),
    ]

    if dry_run:
        _echo_pipeline_plan(plan)
        return

    # Run-id (for reproducibility / output partitioning). If not provided, auto-generate one.
    rid = resolve_run_id(run_id)

    # Minimal manifest for auditability (safe, does not change existing outputs)
    write_run_manifest(
        {
            "mode": "pipeline_run",
            "feature_version": feature_version,
            "as_of_date": as_of_date,
            "quantiles": quantiles,
            "backtest_folds": backtest_folds,
            "backtest_step": backtest_step,
            "smoke_backtest": smoke_backtest,
            "force_extract": force_extract,
            "skip": {
                "extract": skip_extract,
                "db_load": skip_db_load,
                "subset": skip_subset,
                "features": skip_features,
                "train": skip_train,
                "predict": skip_predict,
                "backtest": skip_backtest,
                "monitor": skip_monitor,
            },
            "fail_on_warn": fail_on_warn,
            "horizon": horizon,
        },
        run_id=rid,
    )

    logger.info("=== PIPELINE PLAN ===")
    for name, enabled, meta in plan:
        flag = "RUN " if enabled else "SKIP"
        logger.info("%s  %s  %s", flag, name, meta if meta else "")

    # 1) Extract
    if not skip_extract:
        from src.etl.extract_zips import extract_zips

        extract_zips(force=force_extract)

    # 2) Load DB (if enabled)
    if not skip_db_load:
        from src.etl.load_db import load_db

        load_db()

    # ✅ 3) Infer as_of_date ONLY after DB load had a chance to run (or was intentionally skipped).
    # This prevents "raw.calendar does not exist" on a fresh DB.
    if needs_as_of and resolved_as_of is None:
        resolved_as_of = _infer_as_of_date_from_db(horizon=horizon)
        logger.info("Inferred as_of_date=%s from DB (horizon=%s).", resolved_as_of, horizon)

    # 4) Subset
    if not skip_subset:
        from src.etl.subset import build_stratified_subset

        build_stratified_subset()

    # 5) Features
    if not skip_features:
        from src.pipelines.features import build_features_pipeline

        build_features_pipeline(version=feature_version)

    # 6) Train
    if not skip_train:
        from src.pipelines.train import train_pipeline

        train_pipeline(feature_version=feature_version, quantiles=quantiles)

    # 7) Predict
    if not skip_predict:
        from src.serving.batch_predict import batch_serving_pipeline

        batch_serving_pipeline(as_of_date=resolved_as_of, feature_version=feature_version)

    # 8) Backtest
    if not skip_backtest:
        from src.evaluation.backtest import run_backtest

        run_backtest(
            folds=int(backtest_folds),
            step=int(backtest_step),
            feature_version=feature_version,
            smoke=smoke_backtest,
        )

    # 9) Monitor
    if not skip_monitor:
        from src.monitoring.monitor import run_monitoring

        ok = run_monitoring(as_of_date=resolved_as_of, feature_version=feature_version)
        if not ok and fail_on_warn:
            raise typer.Exit(code=2)


@etl_app.command("extract-zips")
def etl_extract_zips(force: bool = typer.Option(False, "--force", help="Re-extract even if files already exist.")):
    """Extract Kaggle M5 zip to data/raw/m5."""
    from src.etl.extract_zips import extract_zips
    extract_zips(force=force)


@etl_app.command("load-db")
def etl_load_db():
    """Load calendar and sell_prices into Postgres (schema=raw)."""
    from src.etl.load_db import load_db
    load_db()


@etl_app.command("build-subset")
def etl_build_subset():
    """Build the working subset dataset used for features/modeling."""
    from src.etl.subset import build_stratified_subset
    build_stratified_subset()


@features_app.command("build")
def features_build(version: str = typer.Option("v1", "--version", help="Feature version tag.")):
    """Generate and persist features."""
    from src.pipelines.features import build_features_pipeline
    build_features_pipeline(version=version)


@train_app.command("lgbm")
def train_lgbm(
    feature_version: str = typer.Option("v1", "--feature-version", help="Features version to train on."),
    quantiles: bool = typer.Option(False, "--quantiles/--no-quantiles", help="Train quantile models."),
):
    """Train LightGBM model(s) and write artifacts to models/artifacts/current."""
    from src.pipelines.train import train_pipeline
    train_pipeline(feature_version=feature_version, quantiles=quantiles)


@predict_app.command("batch")
def predict_batch(
    as_of_date: str = typer.Option(..., "--as-of-date", help="Forecast origin date (YYYY-MM-DD)."),
    feature_version: str = typer.Option("v1", "--feature-version", help="Feature version tag."),
):
    """Run batch predictions and write outputs/predictions/*."""
    from src.serving.batch_predict import batch_serving_pipeline
    batch_serving_pipeline(as_of_date=as_of_date, feature_version=feature_version)


@monitor_app.command("run")
def monitor_run(
    as_of_date: str = typer.Option(..., "--as-of-date", help="Forecast origin date (YYYY-MM-DD)."),
    feature_version: str = typer.Option("v1", "--feature-version", help="Feature version tag."),
):
    """Run monitoring / drift checks."""
    from src.monitoring.monitor import run_monitoring
    run_monitoring(as_of_date=as_of_date, feature_version=feature_version)



@monitor_app.command("prod")
def monitor_prod(
    lookback_hours: int = typer.Option(24, "--lookback-hours", help="Lookback window in hours."),
    fail_on_warn: bool = typer.Option(False, "--fail-on-warn", help="Trigger retrain on WARN as well."),
):
    """Monitor production traffic from prod.* tables."""
    from src.monitoring.prod_monitor import run_prod_monitoring
    run_prod_monitoring(lookback_hours=lookback_hours, fail_on_warn=fail_on_warn)

@backtest_app.command("run")
def backtest_run(
    folds: int = typer.Option(3, "--folds", help="Number of folds."),
    step: int = typer.Option(28, "--step", help="Step size (days)."),
    feature_version: str = typer.Option("v1", "--feature-version", help="Feature version tag."),
    smoke: bool = typer.Option(False, "--smoke", help="Run in smoke mode (fast)."),
):
    """Run rolling-origin evaluation."""
    from src.evaluation.backtest import run_backtest
    run_backtest(folds=folds, step=step, feature_version=feature_version, smoke=smoke)


@dashboard_app.command("run")
def dashboard_run(
    host: str = typer.Option("0.0.0.0", "--host", help="Streamlit server host."),
    port: int = typer.Option(8501, "--port", help="Streamlit server port."),
):
    """Launch the Streamlit dashboard."""
    dashboard_path = Path("src/dashboard/app.py")
    cmd = [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        str(dashboard_path),
        "--server.address",
        host,
        "--server.port",
        str(port),
    ]
    raise typer.Exit(code=subprocess.call(cmd))



@serve_app.command("api")
def serve_api(
    host: str = typer.Option("0.0.0.0", "--host", help="API host."),
    port: int = typer.Option(8010, "--port", help="API port."),
):
    """Launch the FastAPI server (online serving)."""
    from src.serving.api import app as fastapi_app
    import uvicorn

    uvicorn.run(fastapi_app, host=host, port=int(port), log_level="info")

@qa_app.command("run")
def qa_run():
    """Run unit tests and basic sanity checks. Exits non-zero on failure."""
    logger.info("Running pytest...")
    res = subprocess.run([sys.executable, "-m", "pytest", "-q"], check=False)
    if res.returncode != 0:
        raise typer.Exit(code=res.returncode)
    logger.info("QA Complete.")


if __name__ == "__main__":
    app()
