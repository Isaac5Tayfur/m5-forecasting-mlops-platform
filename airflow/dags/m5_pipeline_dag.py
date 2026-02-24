from __future__ import annotations

from datetime import datetime

from airflow import DAG
from airflow.operators.bash import BashOperator

# This project uses the Kaggle M5 dataset, which is static (historical).
# For a portfolio/TFM demo, running once (@once) is the most reproducible setup:
# it avoids "daily" schedules using dates that don't exist in the dataset calendar.
PROJECT_DIR = "/opt/m5_project"
M5_PY = "/opt/m5_venv/bin/python"
CMD_PREFIX = f"cd {PROJECT_DIR} && {M5_PY} -m src.cli"

with DAG(
    dag_id="m5_forecasting_demo_once",
    start_date=datetime(2024, 1, 1),
    schedule="@once",
    catchup=False,
    tags=["m5", "forecasting", "mlops-platform", "demo"],
) as dag:
    e2e = BashOperator(
        task_id="e2e_pipeline_smoke",
        bash_command=(
            "set -euo pipefail; "
            f"{CMD_PREFIX} pipeline run --feature-version v1 --smoke-backtest"
        ),
    )

    e2e
