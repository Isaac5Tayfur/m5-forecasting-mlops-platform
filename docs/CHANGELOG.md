# CHANGELOG (Platform-first)

This changelog records the engineered improvements applied during the “production-like / cum laude” hardening.
It is **file-centric** and actionable.

**Scope / naming**
- Default runtime is **Docker Platform**: `compose.yaml + compose.platform.yaml`
- Airflow is an **optional overlay** that attaches to Platform

---

## Area: Platform stack (Docker)

- `compose.yaml`
  - Baseline services and shared environment defaults.
- `compose.platform.yaml`
  - Adds the Platform services:
    - MinIO (S3 artifacts)
    - MLflow Tracking Server
    - MLflow backend Postgres (mlflow-db)
  - Wires app/api containers to:
    - `MLFLOW_TRACKING_URI=http://mlflow:5000`
    - `MLFLOW_S3_ENDPOINT_URL=http://minio:9000`
    - `AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY` sourced from MinIO root credentials
  - Healthchecks for core infra services (db/minio/mlflow) where applicable.

- `docker/Dockerfile.mlflow`
  - MLflow server image for Platform.
- `docker/Dockerfile.minio`
  - MinIO image wrapper for Platform.

---

## Area: Orchestration / CLI

- `src/cli.py`
  - Adds a one-command pipeline run (`pipeline run`) with `--dry-run` and skip flags.
  - Standardizes entrypoints using `python -m` (portable across OS/Docker).
  - Propagates `feature_version` across features/train/predict/backtest/monitor.
  - Dashboard run uses `sys.executable -m streamlit`.
  - QA run uses `sys.executable -m pytest`.

---

## Area: ETL

- `src/etl/load_db.py`
  - Wrapper around the existing load implementation for stable orchestration naming.
- `src/etl/subset.py`
  - Preserves `sales` as float and keeps NaNs (prevents target contamination).
  - Adds sampled Pandera validation (real contract enforcement).

---

## Area: Feature engineering / Pipelines

- `src/pipelines/features.py`
  - Resolves paths via project root for portability.
  - Writes `data/features/features_<version>.parquet`.

---

## Area: Training / MLflow Registry (signature, no input_example)

- `src/pipelines/train.py`
  - Logs models to MLflow with:
    - `signature` via `infer_signature(X, yhat)`
    - `input_example` is intentionally **omitted** to avoid noisy LightGBM categorical-feature validation during MLflow model logging.  
      (Model artifacts/metrics are still logged normally)
  - Registers models to MLflow Registry:
    - point model: `m5_lgbm_point`
    - quantile models: `m5_lgbm_q{XX}` (via configured prefix)
  - Waits until registry versions are READY and transitions to Candidate (no archive by default).

- `src/utils/mlflow_utils.py`
  - MLflow tracking URI + experiment are **env-overridable**:
    - uses `MLFLOW_TRACKING_URI` if set, else config fallback
  - Safe to call multiple times.

---

## Area: Serving / Predictions

- `src/serving/batch_predict.py`
  - Adds `feature_version` support and versioned features input.
  - Writes:
    - `preds_asof_*`
    - `preds_latest.parquet`
  - Adds metadata columns:
    - `as_of_date`
    - `created_at_utc`
    - `feature_version`
    - `model_run_id`

- `src/serving/api.py`
  - Adds/maintains serving endpoints:
    - `GET /health`
    - `POST /reload-model` (used by Airflow retrain loop)

---

## Area: Evaluation / Backtest

- `src/evaluation/backtest.py`
  - Adds `feature_version` support and removes hardcoded feature paths.
  - Produces structured report + parquet outputs (usable as monitoring baselines).

---

## Area: Monitoring

- `src/monitoring/monitor.py`
  - Freshness check (e.g., sell_price missing rate).
  - Contract check for `feature_version` coherence:
    - predictions vs `reference_stats.json` (if present)
  - Drift check via PSI on `yhat` with warn/fail thresholds.
  - Baseline initialization when no baseline exists.

---

## Area: Airflow (overlay on Platform)

- `airflow/compose.airflow.yaml`
  - Base Airflow services and metadata DB.
- `airflow/compose.airflow.platform.override.yaml`
  - Attaches Airflow to Platform and wires MLflow/MinIO env:
    - `MLFLOW_TRACKING_URI=http://mlflow:5000`
    - `MLFLOW_S3_ENDPOINT_URL=http://minio:9000`
    - `AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY` derived from MinIO root credentials

- `airflow/dags/m5_pipeline_dag.py`
  - DAG id: `m5_forecasting_demo_once`
- `airflow/dags/m5_pipeline_full_dag.py`
  - DAG id: `m5_forecasting_pipeline_full`
- `airflow/dags/m5_prod_monitor_retrain_dag.py`
  - DAG id: `m5_prod_monitor_retrain`
  - Production-like loop:
    - monitor → conditional retrain → API reload

---

## Area: Scripts (cross-platform)

### Safety rails & build control
- Script-level `--no-build` is supported on the canonical runners to skip image builds (Compose v2 `run` does **not** accept `--no-build`).
- Destructive cleanup is gated behind explicit flags:
  - `--dry-run` prints commands without executing.
  - `--force` is required together with `--volumes` / `--images` (or `--purge`) to actually delete data.


### Canonical (stakeholder) scripts
- `scripts/run_platform_up.(bat|sh)`
- `scripts/run_platform_down.(bat|sh)`
- `scripts/run_e2e_platform.(bat|sh)`
- `scripts/run_api_platform.(bat|sh)`
- `scripts/run_dashboard_platform.(bat|sh)`
- `scripts/open_platform_uis.(bat|sh)`
- `scripts/run_qa_docker.(bat|sh)`
- `scripts/run_airflow_up.(bat|sh)`
- `scripts/run_airflow_down.(bat|sh)`
- `scripts/reset_docker.(bat|sh)` (project-scoped reset)
- `scripts/package_zip.(bat|sh)`
- `scripts/package_zip.py` (shared implementation)
- `scripts/chmod_scripts.(bat|sh)` (permissions utility)

---

## Area: Tests / CI

- `tests/test_monitoring_psi.py`
  - PSI correctness tests (identical vs shifted distributions).
- `tests/test_contract_feature_version.py`
  - Contract mismatch tests (preds missing feature_version, mismatch vs reference).
- `tests/test_cli_pipeline_dry_run.py`
  - CLI pipeline dry-run smoke via Typer CliRunner.

- `.github/workflows/ci.yml`
  - CI: ruff (select F) + compileall + pytest + CLI dry-run.
- `pyproject.toml`
  - Central config for pytest and ruff.

---

## Notes

- Data artifacts (`outputs/`, `mlruns/`, `data/`) are excluded from the packaging ZIP.
- Platform documentation is centralized in the main `docs/` set:
  - `docs/ARCHITECTURE.md`
  - `docs/COMMANDS.md`
  - `docs/RELEASE_CHECKLIST.md`
  - `docs/PLATFORM_RUNBOOK.md`
