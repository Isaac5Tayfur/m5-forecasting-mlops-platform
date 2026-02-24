# Architecture (Platform default)

This document describes the **end-to-end forecasting platform** built on the Kaggle M5 dataset, including:  
ETL → Feature Engineering → Training → Batch Prediction → Backtest → Monitoring → Dashboard → (Optional) Airflow Orchestration

**Official runtime model**
- ✅ **Docker Platform (default)**: `compose.yaml + compose.platform.yaml`
- ✅ **Airflow (optional overlay)**: attaches to Platform and logs to the *same* MLflow + MinIO

This repository is intentionally designed around a **single, production-like local platform**. All core run paths (pipeline, serving, dashboard, QA) are executed in containers on the Platform stack to ensure reproducibility.

---

## 1) System overview

### Core components
- **Postgres (pipeline DB)**  
  Stores the loaded raw tables (schema `raw`) and production monitoring tables for serving (schema `prod`).

- **Feature store (Parquet)**  
  Deterministic feature outputs saved under `data/features/` as `features_<feature_version>.parquet`.

- **Model artifacts**
  - Local “current” artifacts for serving fallback: `models/artifacts/current/`
  - Centralized artifacts for tracking and registry: **MLflow + MinIO** (Platform)

- **MLflow Tracking Server + Model Registry (Platform)**
  - Tracks runs, params, metrics, artifacts.
  - Hosts the registry for versioned models and promotion/aliasing (e.g., `prod` alias).

- **MinIO (S3-compatible)**
  - Stores MLflow artifacts under `s3://mlflow/artifacts/...`
  - Provides a production-like pattern while remaining fully local.

- **FastAPI serving**
  - Loads the currently selected model (registry alias / current artifacts fallback).
  - Logs inference requests and outputs to Postgres for monitoring.

- **Monitoring layer**
  - Freshness checks, contract checks, drift checks (PSI).
  - Designed to be deterministic and “decision-grade”.

- **Streamlit dashboard**
  - Reads `outputs/predictions/preds_latest.parquet` and related artifacts.
  - Visualizes forecasts (and quantiles when enabled).

- **Airflow (optional overlay)**
  - Orchestrates the same pipeline as DAG tasks.
  - Uses the same MLflow tracking server and MinIO artifact store as Platform.
  - Runs pipeline steps **inside** Airflow containers (BashOperator); no Docker socket / sibling containers.

---

## 2) High-level execution entrypoints (canonical)

### Platform (official)
Use the repo scripts to run the platform deterministically.

### Safety rails & build control
- Build control is **script-level**: pass `--no-build` to skip image builds when you know images are up to date.
- Cleanup is **fail-safe by default**: destructive actions require `--force` together with `--volumes` / `--images` (or `--purge`).


**Start / stop**
- Windows: `.\scripts\run_platform_up.bat` / `.\scripts\run_platform_down.bat`
- macOS/Linux: `bash scripts/run_platform_up.sh` / `bash scripts/run_platform_down.sh`

**End-to-end pipeline**
- Windows: `.\scripts\run_e2e_platform.bat`
- macOS/Linux: `bash scripts/run_e2e_platform.sh`

**Serving**
- API: `.\scripts\run_api_platform.*`
- Dashboard: `.\scripts\run_dashboard_platform.*`
- Open UIs: `.\scripts\open_platform_uis.*`

**QA**
- Docker QA (recommended): `.\scripts\run_qa_docker.*`

### Airflow (optional overlay)
- Windows: `.\scripts\run_airflow_up.bat` / `.\scripts\run_airflow_down.bat`
- macOS/Linux: `bash scripts/run_airflow_up.sh` / `bash scripts/run_airflow_down.sh`

> Airflow is not an alternative runtime. It extends Platform and attaches to the same external Docker network `m5_platform`.

---

## 3) Pipeline stage map (what happens where)

### 3.1 ETL
**Goal:** ingest Kaggle zip → extract CSVs → load into Postgres raw schema.

- **Extract**
  - Input: `data/zips/*.zip`
  - Output: `data/raw/m5/` (extracted Kaggle files)

- **Load DB**
  - Destination: Postgres schema `raw`
  - Key tables:
    - `raw.calendar` — date mapping and d index mapping
    - `raw.sell_prices` — required for future skeleton pricing joins

### 3.2 Working dataset (processed)
- Output: `data/processed/working_long.parquet`
- Long-format dataset used for feature engineering.
- Contract: preserves unknown future targets as **NaN** (sales unknown for future horizon).

### 3.3 Feature engineering
- Output: `data/features/features_<feature_version>.parquet`
- Contract: contains identifiers + temporal keys + engineered features:
  - `store_id, item_id, d_int, date, sales, ...features`

Feature builder is designed to be stateless and deterministic given the input working dataset and config.

### 3.4 Training
- Trains LightGBM point model and optional quantile models.
- Produces:
  - Local serving artifacts: `models/artifacts/current/`
  - MLflow run artifacts + registry logging (Platform)

### 3.5 Batch prediction
- Reads: `data/features/features_<feature_version>.parquet`
- Builds future skeleton (calendar + sell_prices joins)
- Outputs:
  - `outputs/predictions/preds_asof_<YYYY-MM-DD>_fv_<feature_version>.parquet`
  - `outputs/predictions/preds_latest.parquet`

### 3.6 Backtest
- Walk-forward backtest with configurable folds/step and feature_version.
- Writes:
  - `outputs/reports/backtest.md`
  - `outputs/reports/backtest_preds.parquet`
  - (smoke variants under `outputs/reports_smoke/`)

### 3.7 Monitoring
Runs checks that are meaningful for a production decision context:

- **Freshness**: e.g., missing-rate in future skeleton sell prices
- **Contract**: feature_version coherence, required columns present, metadata coherence
- **Drift**: PSI on `yhat` vs baseline predictions (initialized once then updated)

Outputs:
- `outputs/monitoring/reference_stats.json` (optional)
- `outputs/reports/drift_baseline_preds.parquet` (baseline store, when used)

### 3.8 Dashboard
- Streamlit reads `outputs/predictions/preds_latest.parquet` (+ optional artifacts)
- Visualizes:
  - forecast timeline
  - uncertainty bands (quantiles)
  - comparisons to recent actuals (where available)
  - metadata (`as_of_date`, `feature_version`, `created_at_utc`)

---

## 4) Directory map (ownership)

### `src/`
- `cli.py`  
  Single orchestration surface for all actions. One-command E2E via `pipeline run`.

- `etl/`
  - `extract_zips.py` — extract Kaggle zip into `data/raw/m5`
  - `load.py` — load raw CSVs into Postgres schema `raw`
  - `load_db.py` — stable wrapper for orchestration naming
  - `subset.py` — build working dataset (`data/processed/working_long.parquet`) with contract enforcement

- `features/`
  - `feature_builder.py` — stateless feature transformations

- `pipelines/`
  - `features.py` — builds `features_<feature_version>.parquet`
  - `train.py` — training orchestration + persistence + MLflow logging

- `models/`
  - `lgbm.py` — model training logic + metadata

- `serving/`
  - `inference.py` — pure inference utilities (no disk I/O)
  - `batch_predict.py` — batch inference: skeleton build + predictions + parquet outputs

- `evaluation/`
  - `backtest.py` — walk-forward backtest and reports

- `monitoring/`
  - `monitor.py` — freshness + contract + drift checks

- `dashboard/`
  - `app.py` — Streamlit UI

### `data/`
- `data/zips/` — user-provided Kaggle zips (not committed)
- `data/raw/m5/` — extracted raw files
- `data/processed/` — processed working dataset
- `data/features/` — feature store parquet outputs

### `models/`
- `models/artifacts/current/` — local “current” model artifacts for serving fallback

### `outputs/`
- `outputs/predictions/` — batch predictions and “latest”
- `outputs/reports/` — backtest report + predictions
- `outputs/reports_smoke/` — smoke-mode reports
- `outputs/monitoring/` — monitoring outputs (reference stats, baselines, etc.)

### `airflow/`
- Compose + DAGs for optional orchestration overlay on Platform.

### `scripts/`
- One-command runners for Platform, serving, QA, and Airflow overlay.

### `tests/`
- Schema contracts + monitoring/leakage tests.

---

## 5) Data & artifact contracts (hard requirements)

### 5.1 Raw dataset
- Input: `data/zips/*.zip`  
  Kaggle M5 zip (user-provided; not committed)
- Extracted: `data/raw/m5/`

### 5.2 Postgres (schema `raw`)
- `raw.calendar`  
  used to map `as_of_date` to cutoff `d_int`
- `raw.sell_prices`  
  required for future skeleton price joins

### 5.3 Processed dataset
- `data/processed/working_long.parquet`  
  - Long-format dataset for feature engineering
  - **Invariant:** `sales` is float with NaNs preserved for unknown future horizon

### 5.4 Features
- `data/features/features_<feature_version>.parquet`  
  Must contain identifiers and temporal keys:
  - `store_id, item_id, d_int, date, sales, ...features`

### 5.5 Models (local artifacts)
- `models/artifacts/current/lgbm_point.pkl`
- `models/artifacts/current/lgbm_qXX.pkl` (optional)
- `models/artifacts/current/metadata.json` (optional; includes `run_id`, `feature_version`, etc.)

### 5.6 Predictions
- `outputs/predictions/preds_asof_<YYYY-MM-DD>_fv_<feature_version>.parquet`
- `outputs/predictions/preds_latest.parquet`

**`preds_latest.parquet` must include (hard contract):**
- `yhat`
- `store_id`, `item_id`
- `d_int`
- `as_of_date`
- `created_at_utc`
- `feature_version`
- `model_run_id` (optional but recommended)

### 5.7 Monitoring coherence
- `outputs/monitoring/reference_stats.json` (optional)
  - If present and includes `feature_version`, it must match inference `feature_version`.

---

## 6) Feature versioning rule (non-negotiable)

Any run MUST be internally consistent:

- training and inference use the same `features_<feature_version>.parquet`
- predictions include the same `feature_version`
- monitoring enforces this contract and fails fast on incoherence

This is a core reproducibility guarantee and enables safe comparisons across runs.

---

## 7) Failure modes (what to check first)

### Prediction fails due to missing sell prices
- verify `raw.sell_prices` is loaded
- verify calendar mapping for `as_of_date` exists

### Monitoring fails contract check
- regenerate predictions with the correct `--feature-version`
- ensure `preds_latest.parquet` includes required columns + metadata

### Docker runs fail due to paths
- always run via `scripts/` or `python -m src.cli`
- avoid directly invoking internal modules (breaks runtime context)
- for Airflow, verify the overlay is attached to `m5_platform` and the repo is mounted at `/opt/m5_project` (see `airflow/README_airflow.md`)

---

## 8) Security & reproducibility notes

- Platform uses env vars for credentials; **do not hardcode secrets** in code.
- Keep `.env` / `airflow/.env` local; commit only `.env.example`.
- Use the scripts to ensure deterministic run context:
  - consistent env
  - consistent compose merges
  - consistent MLflow tracking and artifact storage

---

## 9) Where to look next

- Command cookbook: `docs/COMMANDS.md`
- Release checklist: `docs/RELEASE_CHECKLIST.md`
- Airflow overlay details: `airflow/README_airflow.md`
