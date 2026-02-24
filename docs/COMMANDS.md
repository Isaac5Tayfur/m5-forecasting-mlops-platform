# Commands (Platform default)

This document lists the **canonical, copy/paste commands** to run the repository in a reproducible way.

**Official runtime:** **Docker Platform (default)** + **Airflow (optional overlay)**.  
Everything below assumes the Platform stack (`compose.yaml + compose.platform.yaml`).

> Notes
> - `--no-build` is a **script flag** (controls whether the script triggers Docker image builds).
> - Actions that remove volumes/images require `--force` (safety gate).
> - Prefer scripts over ad‑hoc compose commands for a deterministic experience.

---

## 0) Dataset placement (required)

Place the Kaggle M5 dataset zip(s) in:

- `data/zips/`

This is the canonical path for reproducibility (Docker + teammates).

---

## 1) Platform lifecycle

### Start Platform
**Windows**
```bat
.\scripts\run_platform_up.bat
```

**Unix**
```bash
bash ./scripts/run_platform_up.sh
```

No-build (skip image build step):
```bat
.\scripts\run_platform_up.bat --no-build
```

### Stop Platform (safe by default)
**Windows**
```bat
.\scripts\run_platform_down.bat
```

**Unix**
```bash
bash ./scripts/run_platform_down.sh
```

Remove volumes (explicit + forced):
```bat
.\scripts\run_platform_down.bat --volumes --force
```

Remove local compose images (explicit + forced):
```bat
.\scripts\run_platform_down.bat --images --force
```

Dry-run (print the docker command only):
```bat
.\scripts\run_platform_down.bat --dry-run --volumes
```

---

## 2) End-to-end pipeline (Platform)

### E2E (full)
**Windows**
```bat
.\scripts\run_e2e_platform.bat
```

**Unix**
```bash
bash ./scripts/run_e2e_platform.sh
```

### E2E (smoke)
**Windows**
```bat
.\scripts\run_e2e_platform.bat --smoke
```

**Unix**
```bash
bash ./scripts/run_e2e_platform.sh --smoke
```

Common options:
- `--no-build` (script-only)
- `--as-of-date YYYY-MM-DD`
- `--no-quantiles`
- `--force-extract`

Example:
```bat
.\scripts\run_e2e_platform.bat --smoke --as-of-date 2016-04-23 --no-build
```

---

## 3) Serving

### API (FastAPI)
**Windows**
```bat
.\scripts\run_api_platform.bat
```

**Unix**
```bash
bash ./scripts/run_api_platform.sh
```

Health:
- `http://localhost:8010/health`
Docs:
- `http://localhost:8010/docs`

### Dashboard (Streamlit)
**Windows**
```bat
.\scripts\run_dashboard_platform.bat
```

**Unix**
```bash
bash ./scripts/run_dashboard_platform.sh
```

URL:
- `http://localhost:8501`

---

## 4) QA (Docker profile)

**Windows**
```bat
.\scripts\run_qa_docker.bat
```

**Unix**
```bash
bash ./scripts/run_qa_docker.sh
```

No-build:
```bat
.\scripts\run_qa_docker.bat --no-build
```

---

## 5) Backtest (Docker)

**Windows**
```bat
.\scripts\run_backtest_docker.bat --folds 3 --step 28 --down
```

**Unix**
```bash
bash ./scripts/run_backtest_docker.sh --folds 3 --step 28 --down
```

Safety note:
- `--down` stops containers; to remove volumes you must add `--volumes --force`.

Example (remove volumes):
```bat
.\scripts\run_backtest_docker.bat --folds 3 --step 28 --down --volumes --force
```

---

## 6) Reset (project-scoped)

Reset (keeps volumes):
**Windows**
```bat
.\scripts\reset_docker.bat
```

**Unix**
```bash
bash ./scripts/reset_docker.sh
```

Reset (remove volumes; explicit + forced):
```bat
.\scripts\reset_docker.bat --volumes --force
```

Dry-run:
```bat
.\scripts\reset_docker.bat --dry-run --volumes
```

---

## 7) Airflow overlay (optional)

### Start Airflow (attaches to Platform):
**Windows**
```bat
.\scripts\run_airflow_up.bat
```

**Unix**
```bash
bash ./scripts/run_airflow_up.sh
```

Build step (--no-build by default):
```bat
.\scripts\run_airflow_up.bat --build
```

### Stop Airflow (safe by default):
**Windows**
```bat
.\scripts\run_airflow_down.bat
```

**Unix**
```bash
bash ./scripts/run_airflow_down.sh
```

Stop Airflow + remove volumes (explicit + forced):
```bat
.\scripts\run_airflow_down.bat --volumes --force
```

Airflow UI:
- `http://localhost:8088`
