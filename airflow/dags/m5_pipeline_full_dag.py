from __future__ import annotations

from datetime import datetime, timedelta
from textwrap import dedent

from airflow import DAG
from airflow.operators.bash import BashOperator
from airflow.utils.task_group import TaskGroup

# -----------------------------------------------------------------------------
# FULL PIPELINE DAG (Production-style visibility)
# -----------------------------------------------------------------------------
PROJECT_DIR = "/opt/m5_project"
M5_PY = "/opt/m5_venv/bin/python"
CMD_PREFIX = f"cd {PROJECT_DIR} && {M5_PY} -m src.cli"

# as_of_date resolution order:
# 1) dag_run.conf["as_of_date"]
# 2) XCom from etl.infer_as_of_date
# 3) fixed fallback (reproducible demo default)
AS_OF_DATE = "{{ (dag_run.conf.get('as_of_date') or ti.xcom_pull(task_ids='etl.infer_as_of_date') or '2016-04-24') | trim }}"

# Partition outputs per DAG run (optional but very professional)
BASE_ENV = {
    "M5_PIPELINE_RUN_ID": "{{ run_id }}",
}

default_args = {
    "retries": 1,
    "retry_delay": timedelta(minutes=2),
}

with DAG(
    dag_id="m5_forecasting_pipeline_full",
    start_date=datetime(2024, 1, 1),
    schedule=None,  # manual trigger recommended (full pipeline can be heavy)
    catchup=False,
    default_args=default_args,
    max_active_runs=1,
    tags=["m5", "forecasting", "mlops-platform", "full"],
    doc_md="""### M5 Forecasting – Full Pipeline DAG

Runs the pipeline as separate tasks for better visibility and retries:
1) Check dataset zip
2) ETL (extract → load-db → infer as_of_date → build subset)
3) Features
4) Train
5) Predict
6) Backtest
7) Monitor
""",
) as dag:
    # 0) Check dataset zip exists AND contains required files
    # We use dedent() to safely handle indentation in the Bash 'heredoc' block
    check_dataset_zip = BashOperator(
        task_id="check_dataset_zip",
        bash_command=dedent(f"""
            set -euo pipefail
            cd {PROJECT_DIR}
            {M5_PY} - <<'PY'
            import glob
            import sys
            import zipfile
            from pathlib import Path

            # Keep the Airflow check aligned with the repo's extractor definition
            from src.etl.extract_zips import REQUIRED_FILES

            # 0) If raw files are already extracted, we can skip requiring the Kaggle zip.
            raw_candidates = [
                Path("data/raw/m5"),
                Path("data/raw") / "m5",
            ]
            raw_dir = None
            for c in raw_candidates:
                if all((c / f).exists() for f in REQUIRED_FILES):
                    raw_dir = c
                    break

            if raw_dir is not None:
                # Use %s formatting to avoid conflicts with external f-string curly braces
                print("OK: raw files already present in %s. Skipping zip check." % raw_dir)
                sys.exit(0)

            # 1) Otherwise, require at least one valid Kaggle zip in data/zips/
            zips = sorted(glob.glob("data/zips/*.zip"))
            print("Found zip candidates:", zips)

            if not zips:
                print("ERROR: No .zip found in data/zips/ and raw files are not present in data/raw/m5/.")
                print("Put the Kaggle M5 zip into data/zips/ (e.g., m5-forecasting-accuracy.zip).")
                print("Expected basenames inside the zip:", sorted(REQUIRED_FILES))
                sys.exit(2)

            def is_valid_m5_zip(zip_path: str) -> bool:
                \"\"\"A zip is valid if it contains all REQUIRED_FILES (by basename).\"\"\"
                try:
                    with zipfile.ZipFile(zip_path, "r") as z:
                        members = set(Path(m).name for m in z.namelist())
                    return REQUIRED_FILES.issubset(members)
                except Exception:
                    return False

            valid = [p for p in zips if is_valid_m5_zip(p)]
            print("Valid M5 zip(s):", valid)

            if not valid:
                print("ERROR: Found zip(s) but none matched REQUIRED_FILES.")
                print("Required basenames:", sorted(REQUIRED_FILES))
                sys.exit(2)

            # Exit 0 only if at least one candidate is a valid M5 zip
            sys.exit(0)
            PY
        """),
    )

    # 1) ETL group
    with TaskGroup(group_id="etl", tooltip="Extract Kaggle zip, load Postgres raw tables, build subset") as etl:
        extract_zips = BashOperator(
            task_id="extract_zips",
            env=BASE_ENV,
            append_env=True,    # Inherit Platform env (MLflow, DB)
            bash_command=("set -euo pipefail; " f"{CMD_PREFIX} etl extract-zips"),
        )

        load_db = BashOperator(
            task_id="load_db",
            env=BASE_ENV,
            append_env=True,    # Inherit Platform env (MLflow, DB)
            bash_command=("set -euo pipefail; " f"{CMD_PREFIX} etl load-db"),
        )

        # Infer a safe default as_of_date AFTER DB load, so raw.calendar exists.
        # We also use dedent here for consistency and safety
        infer_as_of_date = BashOperator(
            task_id="infer_as_of_date",
            env=BASE_ENV,
            append_env=True,    # Inherit Platform env (MLflow, DB)
            do_xcom_push=True,
            bash_command=dedent(f"""
                set -euo pipefail
                cd {PROJECT_DIR}
                {M5_PY} - <<'PY'
                from src.cli import _resolve_horizon, _infer_as_of_date_from_db
                print(_infer_as_of_date_from_db(horizon=_resolve_horizon()))
                PY
            """),
        )

        build_subset = BashOperator(
            task_id="build_subset",
            env=BASE_ENV,
            append_env=True,    # Inherit Platform env (MLflow, DB)
            bash_command=("set -euo pipefail; " f"{CMD_PREFIX} etl build-subset"),
        )

        extract_zips >> load_db >> infer_as_of_date >> build_subset

    # 2) Features
    features_build = BashOperator(
        task_id="features_build_v1",
        env=BASE_ENV,
        append_env=True,    # Inherit Platform env (MLflow, DB)
        bash_command=("set -euo pipefail; " f"{CMD_PREFIX} features build --version v1"),
    )

    # 3) Train
    train_lgbm = BashOperator(
        task_id="train_lgbm_v1",
        env=BASE_ENV,
        append_env=True,    # Inherit Platform env (MLflow, DB)
        bash_command=("set -euo pipefail; " f"{CMD_PREFIX} train lgbm --feature-version v1 --quantiles"),
    )

    # 4) Predict
    predict_batch = BashOperator(
        task_id="predict_batch",
        env=BASE_ENV,
        append_env=True,    # Inherit Platform env (MLflow, DB)
        bash_command=("set -euo pipefail; " f"{CMD_PREFIX} predict batch --as-of-date {AS_OF_DATE} --feature-version v1"),
    )

    # 5) Backtest
    backtest = BashOperator(
        task_id="backtest",
        env=BASE_ENV,
        append_env=True,    # Inherit Platform env (MLflow, DB)
        bash_command=("set -euo pipefail; " f"{CMD_PREFIX} backtest run --feature-version v1"),
    )

    # 6) Monitor
    monitor = BashOperator(
        task_id="monitor",
        env=BASE_ENV,
        append_env=True,    # Inherit Platform env (MLflow, DB)
        bash_command=("set -euo pipefail; " f"{CMD_PREFIX} monitor run --as-of-date {AS_OF_DATE} --feature-version v1"),
    )

    # Orchestration
    check_dataset_zip >> etl >> features_build >> train_lgbm >> predict_batch >> backtest >> monitor
