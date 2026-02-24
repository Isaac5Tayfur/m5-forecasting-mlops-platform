#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

docker info >/dev/null 2>&1 || { echo "ERROR: Docker engine not reachable. Start Docker Desktop." >&2; exit 1; }

COMPOSE=(docker compose -f compose.yaml -f compose.platform.yaml --profile infra --profile app)

DO_BUILD="1"

usage() {
  echo "Usage: ./scripts/run_api_platform.sh [--no-build]"
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-build) DO_BUILD="0"; shift ;;
    --build) DO_BUILD="1"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "ERROR: Unknown arg: $1" >&2; usage; exit 1 ;;
  esac
done

echo "=== API (Platform) ==="
echo "Bringing up Platform services needed for MLflow+MinIO and API..."
UP=("${COMPOSE[@]}" up -d)
[[ "$DO_BUILD" == "1" ]] && UP+=(--build)
"${UP[@]}" mlflow-db minio minio-init mlflow postgres api

echo
echo "Platform API is up."
echo "API Docs:  http://localhost:8010/docs"
echo "MLflow UI: http://localhost:5000"
echo "MinIO UI:  http://localhost:9001"
