from __future__ import annotations

from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.bash import BashOperator
from airflow.utils.trigger_rule import TriggerRule

# Project is mounted here inside Airflow containers
PROJECT_DIR = "/opt/m5_project"
M5_PY = "/opt/m5_venv/bin/python"
CMD_PREFIX = f"cd {PROJECT_DIR} && {M5_PY} -m src.cli"

# Partition outputs per Airflow DAG run (optional but very professional)
BASE_ENV = {
    "M5_PIPELINE_RUN_ID": "{{ run_id }}",
}

default_args = {
    "retries": 1,
    "retry_delay": timedelta(minutes=5),
}

with DAG(
    dag_id="m5_prod_monitor_retrain",
    start_date=datetime(2024, 1, 1),
    schedule="@daily",
    catchup=False,
    default_args=default_args,
    max_active_runs=1,
    tags=["m5", "forecasting", "mlops", "prod", "monitoring", "retraining"],
) as dag:
    # 1) Run prod monitoring and FAIL if drift/health gates trigger (warns can be promoted to failure)
    monitor_prod = BashOperator(
        task_id="monitor_prod",
        env=BASE_ENV,
        append_env=True,    # Inherit Platform env (MLflow, DB)
        bash_command=(
            "set -euo pipefail; "
            f"{CMD_PREFIX} monitor prod --lookback-hours 24 --fail-on-warn"
        ),
    )

    # 2) Retrain only if monitor_prod fails (TriggerRule.ONE_FAILED)
    retrain = BashOperator(
        task_id="retrain_and_promote",
        env=BASE_ENV,
        append_env=True,    # Inherit Platform env (MLflow, DB)
        trigger_rule=TriggerRule.ONE_FAILED,
        bash_command=(
            "set -euo pipefail; "
            f"{CMD_PREFIX} features build --version v1 && "
            f"{CMD_PREFIX} train lgbm --feature-version v1 --quantiles"
        ),
    )

    # 3) Best-effort API reload (only if retrain succeeded; do nothing if retrain was skipped)
    #    NOTE: NONE_FAILED_MIN_ONE_SUCCESS avoids running if retrain was SKIPPED
    reload_api = BashOperator(
        task_id="reload_api_model",
        env=BASE_ENV,
        append_env=True,    # Inherit Platform env (even for curl)
        trigger_rule=TriggerRule.NONE_FAILED_MIN_ONE_SUCCESS,
        bash_command=(
            "set -euo pipefail; "
            'curl -sS -X POST "http://api:8010/reload-model" || true'
        ),
    )

    monitor_prod >> retrain >> reload_api
