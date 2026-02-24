#!/usr/bin/env bash
set -euo pipefail

# E2E Platform pipeline (default): compose.yaml + compose.platform.yaml
# Usage:
#   ./scripts/run_e2e_platform.sh [--smoke] [--feature-version v1] [--as-of-date YYYY-MM-DD] [--no-quantiles] [--force-extract]

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${REPO_ROOT}"

if ! docker info >/dev/null 2>&1; then
  echo "ERROR: Docker engine not reachable. Is Docker running?"
  exit 1
fi

if ! ls data/zips/*.zip >/dev/null 2>&1; then
  echo "ERROR: No zip found in data/zips/. Put the Kaggle M5 zip there first."
  exit 1
fi

COMPOSE_ALL=(docker compose -f compose.yaml -f compose.platform.yaml --profile infra --profile app)
APP_RUN=("${COMPOSE_ALL[@]}" run --rm app)

DO_BUILD="1"

FEATURE_VERSION="v1"
AS_OF_DATE=""
QUANTILES="--quantiles"
SMOKE_FLAG=""
FORCE_EXTRACT=""

# Defaults for healthcheck
PG_USER="m5"
PG_DB="m5"

# Load optional .env for POSTGRES_USER/POSTGRES_DB if present (ignore comments/blank)
if [[ -f ".env" ]]; then
  while IFS='=' read -r k v; do
    [[ -z "${k}" ]] && continue
    [[ "${k:0:1}" == "#" ]] && continue
    case "${k}" in
      POSTGRES_USER) PG_USER="${v}" ;;
      POSTGRES_DB)   PG_DB="${v}" ;;
    esac
  done < .env
fi

usage() {
  echo "Usage: ./scripts/run_e2e_platform.sh [--no-build] [--smoke] [--feature-version v1] [--as-of-date YYYY-MM-DD] [--no-quantiles] [--force-extract]"
}

# Parse args
while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-build) DO_BUILD="0"; shift ;;
    --build) DO_BUILD="1"; shift ;;
    --smoke) SMOKE_FLAG="--smoke-backtest"; shift ;;
    --no-quantiles) QUANTILES="--no-quantiles"; shift ;;
    --force-extract) FORCE_EXTRACT="--force-extract"; shift ;;
    --feature-version) FEATURE_VERSION="${2:-}"; shift 2 ;;
    --as-of-date) AS_OF_DATE="${2:-}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "ERROR: Bad argument: $1"; usage; exit 1 ;;
  esac
done

echo "=== E2E DOCKER PIPELINE (DEFAULT) ==="
echo "Mode: Full Infra (Postgres + MLflow + MinIO)"
echo "Feature version: ${FEATURE_VERSION}"
[[ -n "${SMOKE_FLAG}" ]] && echo "Test Mode:      SMOKE"
echo ""

echo "[1/4] Build and Start Full Platform Stack..."
UP=("${COMPOSE_ALL[@]}" up -d)
[[ "${DO_BUILD}" == "1" ]] && UP+=(--build)
"${UP[@]}"

echo ""
echo "[2/4] Wait for Postgres readiness..."
PG_CID="$("${COMPOSE_ALL[@]}" ps -q postgres || true)"
if [[ -z "${PG_CID}" ]]; then
  echo "ERROR: Could not resolve postgres container id."
  exit 1
fi

echo "Waiting for Postgres to be ready (pg_isready)..."
RETRIES=60
until docker exec "${PG_CID}" pg_isready -U "${PG_USER}" -d "${PG_DB}" >/dev/null 2>&1; do
  RETRIES=$((RETRIES-1))
  if [[ "${RETRIES}" -le 0 ]]; then
    echo "ERROR: Postgres healthcheck timed out."
    exit 1
  fi
  sleep 2
done

echo ""
echo "[3/4] Run pipeline (inside app container)..."
CMD=(python -m src.cli pipeline run --feature-version "${FEATURE_VERSION}" "${QUANTILES}")
[[ -n "${SMOKE_FLAG}" ]] && CMD+=("${SMOKE_FLAG}")
[[ -n "${FORCE_EXTRACT}" ]] && CMD+=("${FORCE_EXTRACT}")
[[ -n "${AS_OF_DATE}" ]] && CMD+=(--as-of-date "${AS_OF_DATE}")

"${APP_RUN[@]}" "${CMD[@]}"

echo ""
echo "[4/4] Done."
echo "- Check outputs/ for artifacts and reports."
