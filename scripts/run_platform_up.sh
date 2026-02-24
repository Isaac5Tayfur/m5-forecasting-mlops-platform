#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

if ! docker info >/dev/null 2>&1; then
  echo "ERROR: Docker engine not reachable. Start Docker Desktop." >&2
  exit 1
fi

COMPOSE=(docker compose -f compose.yaml -f compose.platform.yaml --profile infra --profile app)

DO_BUILD="1"

usage() {
  echo "Usage: ./scripts/run_platform_up.sh [--no-build]"
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-build) DO_BUILD="0"; shift ;;
    --build) DO_BUILD="1"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "ERROR: Unknown arg: $1" >&2; usage; exit 1 ;;
  esac
done

echo "=== PLATFORM UP (MLflow Server + MinIO) ==="
UP=("${COMPOSE[@]}" up -d)
[[ "${DO_BUILD}" == "1" ]] && UP+=(--build)

echo "- ${UP[*]}"
"${UP[@]}"

echo
echo "Platform stack is up."
echo "MLflow UI:  http://localhost:5000"
echo "MinIO UI:   http://localhost:9001"
