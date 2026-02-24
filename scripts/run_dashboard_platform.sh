#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

docker info >/dev/null 2>&1 || { echo "ERROR: Docker engine not reachable. Start Docker Desktop." >&2; exit 1; }

HOST="0.0.0.0"
PORT="8501"
DO_BUILD="1"

usage() {
  cat <<'USAGE'
Usage: ./scripts/run_dashboard_platform.sh [--no-build|--build] [--host HOST] [--port PORT]

Starts the Streamlit dashboard on the Platform stack.
USAGE
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-build) DO_BUILD="0"; shift ;;
    --build) DO_BUILD="1"; shift ;;
    --host) [[ -n "${2:-}" ]] || { echo "ERROR: --host requires a value" >&2; usage; exit 1; }; HOST="$2"; shift 2 ;;
    --port) [[ -n "${2:-}" ]] || { echo "ERROR: --port requires a value" >&2; usage; exit 1; }; PORT="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "ERROR: Unknown arg: $1" >&2; usage; exit 1 ;;

  esac
done

COMPOSE=(docker compose -f compose.yaml -f compose.platform.yaml --profile infra --profile app)

echo "=== Dashboard (Platform) ==="
echo "Ensuring Platform services are up..."
UP=("${COMPOSE[@]}" up -d)
[[ "$DO_BUILD" == "1" ]] && UP+=(--build)
"${UP[@]}" mlflow-db minio minio-init mlflow postgres

if [[ "$DO_BUILD" == "1" ]]; then
  echo
  echo "Building app image..."
  "${COMPOSE[@]}" build app
fi

echo
echo "Starting Streamlit (Ctrl+C to stop)..."
set +e
"${COMPOSE[@]}" run --rm -p "${PORT}:${PORT}" app python -m src.cli dashboard run --host "${HOST}" --port "${PORT}"
EC=$?
set -e
if [[ "$EC" -eq 130 ]]; then
  echo
  echo "Dashboard stopped by user."
  exit 0
fi
exit "$EC"
