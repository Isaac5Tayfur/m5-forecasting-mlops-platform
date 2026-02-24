#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

docker info >/dev/null 2>&1 || { echo "ERROR: Docker engine not reachable. Start Docker Desktop." >&2; exit 1; }

if [[ ! -f "airflow/compose.airflow.yaml" ]]; then
  echo "ERROR: airflow/compose.airflow.yaml not found." >&2
  exit 1
fi

if [[ ! -f "airflow/compose.airflow.platform.override.yaml" ]]; then
  echo "ERROR: airflow/compose.airflow.platform.override.yaml not found." >&2
  exit 1
fi

# Default: do NOT build (Airflow overlay is usually stable). Use --build to rebuild.
DO_BUILD="0"
PASSTHRU=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --build) DO_BUILD="1"; shift ;;
    --no-build) DO_BUILD="0"; shift ;;
    -h|--help)
      echo "Usage: ./scripts/run_airflow_up.sh [--build|--no-build] [compose up passthrough args...]"
      exit 0
      ;;
    *) PASSTHRU+=("$1"); shift ;;
  esac
done

ENV_FILE="airflow/.env"
if [[ ! -f "${ENV_FILE}" ]]; then
  echo "airflow/.env not found. Creating from airflow/.env.example..."
  cp "airflow/.env.example" "${ENV_FILE}"
fi

# Sanity: Platform network should exist (created by Platform stack)
if ! docker network inspect m5_platform >/dev/null 2>&1; then
  echo "ERROR: Docker network 'm5_platform' not found." >&2
  echo "Start Platform first (scripts/run_platform_up.sh) to create the shared network." >&2
  exit 1
fi

FILES=(
  -f "airflow/compose.airflow.yaml"
  -f "airflow/compose.airflow.platform.override.yaml"
)

echo "=== AIRFLOW UP (overlay on Platform) ==="

CMD=(docker compose --env-file "${ENV_FILE}" "${FILES[@]}" up -d)
[[ "${DO_BUILD}" == "1" ]] && CMD+=(--build)

"${CMD[@]}" "${PASSTHRU[@]}"

echo
echo "Airflow is up. UI: http://localhost:8088  (airflow/airflow by default)"
