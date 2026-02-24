# M5 Forecasting Platform (TFM)

[![CI](https://github.com/Isaac5Tayfur/m5-forecasting-mlops-platform/actions/workflows/ci.yml/badge.svg)](https://github.com/Isaac5Tayfur/m5-forecasting-mlops-platform/actions)

End-to-end forecasting product pipeline (ETL → feature engineering → training → serving → monitoring) built on the Kaggle **M5 Forecasting** dataset.

This repo is designed as a **production-like local platform** with deterministic, reproducible runs:

- **Postgres** (source of truth + inference logging)
- **Parquet feature store** (`data/features/`)
- **MLflow Tracking + Model Registry**
- **MinIO (S3-compatible)** as MLflow artifact store
- **Monitoring** checks (freshness + drift baseline/PSI)
- **QA**: schema contracts + leakage prevention + monitoring tests
- **Airflow (optional)**: orchestrates the same pipeline via DAGs (logs to the same MLflow + MinIO)

---

## Stack overview

```text
                   ┌───────────────────────────┐
Browser/Client ───►│ Streamlit Dashboard :8501 │
                   └───────────┬───────────────┘
                               │ reads
                               ▼
                   ┌─────────────────────────────┐
                   │ outputs/predictions/*.par   │
                   │ (batch prediction artifacts)│
                   └─────────────────────────────┘

                   ┌───────────────────────────┐
Browser/Client ───►│ FastAPI Serving API :8010 │
                   └───────────┬───────────────┘
                               │ reads/writes
        ┌──────────────────────┼────────────────────────┐
        ▼                      ▼                        ▼
┌─────────────────┐   ┌────────────────────┐   ┌────────────────────┐
│ Postgres :5432  │   │ MLflow UI :5000    │   │ MinIO S3 :9000     │
│ data + logs     │   │ runs + registry    │   │ console :9001      │
└─────────────────┘   └────────────────────┘   └────────────────────┘

(Optional overlay) Airflow UI :8088
```

Ports above reflect the defaults in `compose*.yaml` and `scripts/`. If you change them, update this block so the docs stay accurate.

## Quickstart (3 minutes)

### 0) Dataset placement (required)
Download the Kaggle M5 dataset zip and place it in:

- `data/zips/` ✅ (canonical path for Docker + teammates)

### 1) Run the smoke E2E (recommended first run)
This starts the Platform stack, waits for Postgres, and runs a **smoke** pipeline inside the `app` container.

**Windows (PowerShell)**
```bat
.\scripts\run_e2e_platform.bat --smoke
```

**Unix (bash / WSL / macOS / Linux)**
```bash
bash ./scripts/run_e2e_platform.sh --smoke
```

> Tip: if you already built images and want a faster iteration, pass `--no-build` to the scripts (this is a *script flag*, not a Docker Compose flag):
> - `.\scripts\run_e2e_platform.bat --smoke --no-build`

### 2) Open UIs
- MLflow UI: `http://localhost:5000`
- API (FastAPI): `http://localhost:8010/docs`
- Dashboard (Streamlit): `http://localhost:8501`
- MinIO Console: `http://localhost:9001`

---

## Common workflows

### Start / Stop Platform
**Windows**
```bat
.\scripts\run_platform_up.bat
.\scripts\run_platform_down.bat
```

**Unix**
```bash
bash ./scripts/run_platform_up.sh
bash ./scripts/run_platform_down.sh
```

### API (FastAPI)
**Windows**
```bat
.\scripts\run_api_platform.bat
```

**Unix**
```bash
bash ./scripts/run_api_platform.sh
```

### Dashboard (Streamlit)
**Windows**
```bat
.\scripts\run_dashboard_platform.bat
```

**Unix**
```bash
bash ./scripts/run_dashboard_platform.sh
```

### QA
**Windows**
```bat
.\scripts\run_qa_docker.bat
```

**Unix**
```bash
bash ./scripts/run_qa_docker.sh
```

### Backtest (Docker)
**Windows**
```bat
.\scripts\run_backtest_docker.bat --folds 3 --step 28 --down
```

**Unix**
```bash
bash ./scripts/run_backtest_docker.sh --folds 3 --step 28 --down
```

---

## Documentation map

- **All commands (copy/paste):** `docs/COMMANDS.md`
- **Operations + troubleshooting:** `docs/PLATFORM_RUNBOOK.md`
- **Release acceptance checklist:** `docs/RELEASE_CHECKLIST.md`
- **Architecture & design:** `docs/ARCHITECTURE.md`
- **Change history:** `docs/CHANGELOG.md`
- **Airflow overlay:** `airflow/README_airflow.md`

---

## Notes on “safe cleanup”
Scripts that can remove volumes/images are **fail-safe by default**. Destructive actions require `--force`.

**Windows (PowerShell)**
```bat
.\scripts\run_platform_down.bat
.\scripts\run_platform_down.bat --dry-run --volumes
.\scripts\run_platform_down.bat --volumes --force
```

**Unix (bash/WSL)**
```bash
bash ./scripts/run_platform_down.sh
bash ./scripts/run_platform_down.sh --dry-run --volumes
bash ./scripts/run_platform_down.sh --volumes --force
```

---

## Troubleshooting
If something looks off, start here: `docs/PLATFORM_RUNBOOK.md`.

Fast checks:
- Docker engine reachable: `docker info`
- Platform scripts: `.\scripts\run_platform_up.bat` / `.\scripts\run_platform_down.bat`
- API health: `http://localhost:8010/health`
- MLflow UI: `http://localhost:5000`
