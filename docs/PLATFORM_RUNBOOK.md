# Platform Runbook (Default)

This is the **operational runbook** for running, validating, and troubleshooting the repository in a
**production-like** way.

It is aligned to the final repo narrative:

- ✅ **Docker Platform (default)**: `compose.yaml + compose.platform.yaml`
- ✅ **Airflow (optional overlay)**: attaches to Platform and logs to the **same** MLflow + MinIO

For copy/paste commands, use: **`docs/COMMANDS.md`**.

---

## Endpoints (when Platform is up)

| Component | URL |
|---|---|
| API health | http://localhost:8010/health |
| API docs (FastAPI) | http://localhost:8010/docs |
| MLflow UI | http://localhost:5000 |
| MinIO Console | http://localhost:9001 |
| MinIO S3 endpoint | http://localhost:9000 |
| Dashboard (Streamlit) | http://localhost:8501 |
| Airflow UI (optional) | http://localhost:8088 |

---

## Prerequisites

- Docker Desktop / Docker Engine running
- Docker Compose v2
- Kaggle M5 dataset zip placed in `data/zips/`

## Environment files (.env)

This repo ships only templates: `.env.example` and `airflow/.env.example`.
They are **not used unless you create** the real env files (`.env` and/or `airflow/.env`).

### What is actually loaded
- **Docker Compose (Platform)** reads `./.env` **automatically only if it exists** (otherwise it uses defaults and/or the `--env-file` you pass).
- **Python code** may load `./.env` via `src/utils/env.py` as a safe fallback (**does not override** env vars already provided by Compose).  
  _Note: Local execution requires installing project dependencies (including `python-dotenv`). This is only relevant if you run Python outside Docker._
- **Airflow overlay (CLI backbone)** is started with:
  `docker compose --env-file airflow/.env ...`
  The Airflow env file is intentionally **self-contained** for deterministic CLI runs.

### Creating env files (optional)
- Create `./.env` only if you want to override defaults or run steps outside Docker:
  - Windows: `copy .env.example .env`
  - Unix: `cp .env.example .env`

- Airflow overlay env (used by CLI):
  - Windows: `copy airflow\.env.example airflow\.env`
  - Unix: `cp airflow/.env.example airflow/.env`

### Drift rule (important)
`airflow/.env` duplicates shared variables intentionally (overlay determinism).
If you override shared credentials, keep them aligned in **both** `.env` and `airflow/.env`:
`POSTGRES_*` and `MINIO_ROOT_*`.

> Pitfall: changing credentials with existing Docker volumes may require resetting volumes (or manually updating the stored users/passwords), otherwise services can fail to authenticate.

---

## Standard run path (recommended)

### 1) First run (smoke)
**Windows**
```bat
.\scripts\run_e2e_platform.bat --smoke
```

**Unix**
```bash
bash ./scripts/run_e2e_platform.sh --smoke
```

This will:
- start Platform services,
- wait for Postgres readiness,
- run the pipeline inside the `app` container.

### 2) Verify health
- Open `http://localhost:8010/health` → API OK
- Open `http://localhost:5000` → MLflow UI reachable
- Open `http://localhost:8501` → Dashboard reachable (if you started it)

---

## Logs & where to look

### Docker services
- `docker compose -f compose.yaml -f compose.platform.yaml ps`
- `docker compose -f compose.yaml -f compose.platform.yaml logs -f <service>`

Typical services:
- `postgres`
- `mlflow`
- `minio`
- `api` (if started)
- `app` (run container; logs appear in your terminal when you run scripts)

---

## MLflow “what good looks like”

### Experiments
- You should see runs under an experiment name (as configured by the pipeline).
- Runs should have params/metrics and artifacts (models, reports, plots).

### Model Registry
- You should see a registered model and versions created from runs.
- It is normal that the **“Models”** page feels “lighter” than a run page — the run contains most artifact detail.

---

## Troubleshooting by symptom

### “unknown flag: --no-build”
Cause: `--no-build` was passed to `docker compose run` (Compose v2 doesn’t support it for `run`).  
Fix: use `--no-build` only as a **script flag** (e.g., `.\scripts\run_e2e_platform.bat --no-build`).

### API shows “Not Found”
- Confirm you’re using the right URL:
  - `http://localhost:8010/docs` (FastAPI docs)
  - `http://localhost:8010/health` (health endpoint)
- Check API container logs:
  - `docker compose -f compose.yaml -f compose.platform.yaml logs -f api`

### Ports already in use
If you see a bind error:
- stop conflicting services, or
- adjust the exposed ports in `compose.platform.yaml`.

### Dataset not found
If the script complains about missing zips:
- ensure the dataset zip(s) exist in `data/zips/`.

---

## Safe shutdown / reset

Prefer:
- `.\scripts\run_platform_down.bat` (safe default; no volume deletion)

Destructive actions require `--force`:
- preview: `.\scripts\run_platform_down.bat --dry-run --volumes`
- delete volumes: `.\scripts\run_platform_down.bat --volumes --force`

Reset (project-scoped):
- `.\scripts\reset_docker.bat`
