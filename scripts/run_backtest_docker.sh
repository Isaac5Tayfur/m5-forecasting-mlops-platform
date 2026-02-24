#!/usr/bin/env bash
set -euo pipefail

# Navigate to repo root (robust)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${SCRIPT_DIR}/.."

# Verify Docker is running
docker info >/dev/null 2>&1 || { echo "ERROR: Docker engine not reachable. Start Docker Desktop." >&2; exit 1; }

# Default values
FOLDS="3"
STEP="28"
FEATURE_VERSION="v1"
SMOKE="0"
DOWN="0"
DO_BUILD="1"
DRY_RUN="0"
FORCE="0"
VOLUMES="0"

usage() {
  cat <<'EOF'
Usage: run_backtest_docker.sh [--folds N] [--step N] [--feature-version v1] [--smoke] [--build|--no-build] [--down] [--volumes] [--force] [--dry-run]

Notes:
  - Uses compose.yaml + compose.platform.yaml so the app container has MinIO S3 credentials and endpoint for MLflow artifacts.
  - Destructive actions require --force (e.g., --down --volumes --force).
EOF
}

# Parse arguments
while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-build) DO_BUILD="0"; shift ;;
    --build)    DO_BUILD="1"; shift ;;
    --dry-run)  DRY_RUN="1"; shift ;;
    --force)    FORCE="1"; shift ;;
    --volumes)  VOLUMES="1"; shift ;;
    --folds)
      [[ -n "${2:-}" ]] || { echo "ERROR: --folds requires a value" >&2; usage; exit 1; }
      FOLDS="$2"; shift 2 ;;
    --step)
      [[ -n "${2:-}" ]] || { echo "ERROR: --step requires a value" >&2; usage; exit 1; }
      STEP="$2"; shift 2 ;;
    --feature-version)
      [[ -n "${2:-}" ]] || { echo "ERROR: --feature-version requires a value" >&2; usage; exit 1; }
      FEATURE_VERSION="$2"; shift 2 ;;
    --smoke) SMOKE="1"; shift ;;
    --down)  DOWN="1"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "ERROR: Unknown arg: $1" >&2; usage; exit 1 ;;
  esac
done

# Safety gates
if [[ "$VOLUMES" == "1" && "$DOWN" == "0" ]]; then
  echo "ERROR: --volumes requires --down." >&2
  exit 1
fi
if [[ "$VOLUMES" == "1" && "$FORCE" != "1" ]]; then
  echo "ERROR: Refusing to remove volumes without --force. Use: --down --volumes --force" >&2
  exit 1
fi

run_cmd() {
  if [[ "$DRY_RUN" == "1" ]]; then
    echo "[dry-run] $*"
  else
    "$@"
  fi
}

echo "=== Backtest (Docker Platform) ==="

# Define Compose base commands (using arrays for safety)
COMPOSE_BASE=(docker compose -f compose.yaml -f compose.platform.yaml)
COMPOSE_INFRA=("${COMPOSE_BASE[@]}" --profile infra)
COMPOSE_APP=("${COMPOSE_BASE[@]}" --profile app)

echo "- Starting infrastructure (Postgres, MinIO, MLflow)..."
run_cmd "${COMPOSE_INFRA[@]}" up -d postgres mlflow-db minio minio-init mlflow

# Small wait to reduce service readiness flakiness
run_cmd sleep 2

if [[ "$DO_BUILD" == "1" ]]; then
  echo
  echo "Building app image..."
  run_cmd "${COMPOSE_APP[@]}" build app
fi

# Construct command array
CMD=(python -m src.cli backtest run --folds "${FOLDS}" --step "${STEP}" --feature-version "${FEATURE_VERSION}")
[[ "$SMOKE" == "1" ]] && CMD+=(--smoke)

echo
echo "- Running backtest container..."
run_cmd "${COMPOSE_APP[@]}" run --rm --no-deps -e PYTHONUNBUFFERED=1 app "${CMD[@]}"
RET_CODE=$?

# Propagate failure if the app container failed
if [[ $RET_CODE -ne 0 ]]; then
    echo
    echo "BACKTEST FAILED."
    exit $RET_CODE
fi

# Resolve outputs dir (best-effort parse from configs/default.yaml, fallback = outputs)
OUTPUTS_DIR="outputs"
if [[ -f "configs/default.yaml" ]]; then
  # Match: outputs: "outputs" (first occurrence)
  val="$(grep -E '^[[:space:]]*outputs:' configs/default.yaml | head -n 1 | sed -E 's/^[[:space:]]*outputs:[[:space:]]*//; s/"//g; s/[[:space:]]//g')"
  [[ -n "${val}" ]] && OUTPUTS_DIR="${val}"
fi

REPORT_SUBDIR="reports"
REPORT_FILE="backtest.md"
PREDS_FILE="backtest_preds.parquet"
if [[ "$SMOKE" == "1" ]]; then
  REPORT_SUBDIR="reports_smoke"
  REPORT_FILE="backtest_smoke.md"
  PREDS_FILE="backtest_preds_smoke.parquet"
fi

REPORT_PATH="${OUTPUTS_DIR}/${REPORT_SUBDIR}/${REPORT_FILE}"
PREDS_PATH="${OUTPUTS_DIR}/${REPORT_SUBDIR}/${PREDS_FILE}"

echo
echo "=== Outputs ==="
echo "- Report: ${REPORT_PATH}"
echo "- Predictions: ${PREDS_PATH}"
echo "- MLflow UI: http://localhost:5000"
echo

# Stack teardown
if [[ "$DOWN" == "1" ]]; then
  echo "Bringing stack down..."
  
  DOWN_CMD=("${COMPOSE_BASE[@]}" --profile infra --profile app down --remove-orphans)
  
  # Append -v if requested
  if [[ "$VOLUMES" == "1" ]]; then
    DOWN_CMD+=("-v")
  fi

  if [[ "$DRY_RUN" == "1" ]]; then
    echo "[dry-run] ${DOWN_CMD[*]}"
  else
    "${DOWN_CMD[@]}" >/dev/null 2>&1 || true
  fi
fi

echo "SUCCESS: Backtest finished OK."
