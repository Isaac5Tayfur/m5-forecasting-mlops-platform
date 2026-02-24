# Release Checklist (TFM / Portfolio) — Platform Default

Use this checklist before creating a **submission ZIP** or publishing a portfolio release.

**Official runtime model**
- ✅ **Docker Platform (default)**: `compose.yaml + compose.platform.yaml`
- ✅ **Airflow (optional overlay)**: attaches to Platform and logs to the *same* MLflow + MinIO

For operational details and troubleshooting, see: **`docs/PLATFORM_RUNBOOK.md`**.

---

## A) Definition of Done (must pass)

### A1) Reproducible run (smoke)
- [ ] With only Docker running and dataset zip in `data/zips/`, this works:
  - Windows: `.\scripts\run_e2e_platform.bat --smoke`
  - Unix: `bash ./scripts/run_e2e_platform.sh --smoke`

### A2) UIs reachable
- [ ] MLflow UI opens: `http://localhost:5000`
- [ ] API health reachable after starting API:
  - Start: `.\scripts\run_api_platform.bat`
  - Health: `http://localhost:8010/health`
- [ ] Dashboard reachable after starting dashboard:
  - Start: `.\scripts\run_dashboard_platform.bat`
  - URL: `http://localhost:8501`
- [ ] MinIO console reachable: `http://localhost:9001`

### A3) MLflow tracking is meaningful
- [ ] A run exists with params, metrics, and artifacts in MLflow (Experiments).
- [ ] A model is registered and a version is created in the Model Registry.

### A4) Safe operational controls
- [ ] `.\scripts\run_platform_down.bat` works (safe default).
- [ ] Destructive actions require `--force`:
  - `.\scripts\run_platform_down.bat --volumes --force`
  - `.\scripts\run_platform_down.bat --images --force`

---

## B) Repo hygiene (non‑negotiable)

### B1) Secrets & credentials
- [ ] No secrets committed.
- [ ] Repo root `.env` is **NOT** committed. Only `.env.example` exists.
- [ ] `airflow/.env` is **NOT** committed. Only `airflow/.env.example` exists.

### B2) No heavy artifacts committed
- [ ] No Kaggle dataset files committed (zips/extracted).
- [ ] No large runtime outputs committed (`outputs/`, caches, artifacts).

### B3) Clean ignore rules
- [ ] `.gitignore` covers `.env`, dataset, `outputs/`, local MLflow folders, and IDE caches.

---

## C) Optional but recommended

### C1) QA suite
- [ ] QA script runs successfully:
  - Windows: `.\scripts\run_qa_docker.bat`
  - Unix: `bash ./scripts/run_qa_docker.sh`

### C2) Backtest smoke
- [ ] Backtest runs (with safe `--down`):
  - `.\scripts\run_backtest_docker.bat --folds 3 --step 28 --down`

### C3) Airflow overlay
- [ ] Airflow starts and UI loads: `http://localhost:8088`
- [ ] DAGs are visible and triggerable.
