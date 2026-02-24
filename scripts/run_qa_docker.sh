#!/usr/bin/env bash
set -euo pipefail

# QA DOCKER (app-only)
# Usage:
#   ./scripts/run_qa_docker.sh [--no-build]
#
# Default: build image. Use --no-build to reuse existing image.

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${REPO_ROOT}"

if ! docker info >/dev/null 2>&1; then
  echo "ERROR: Docker engine not reachable. Is Docker running?"
  exit 1
fi

DO_BUILD=1

usage() {
  echo "Usage: ./scripts/run_qa_docker.sh [--no-build]"
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-build) DO_BUILD=0; shift ;;
    --build) DO_BUILD=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "ERROR: Unknown arg: $1"; usage; exit 1 ;;
  esac
done

COMPOSE_APP=(docker compose --profile app)
APP_RUN=("${COMPOSE_APP[@]}" run --rm --no-deps app)

echo "=== QA DOCKER ==="

if [[ "${DO_BUILD}" -eq 1 ]]; then
  echo "[1/4] Build image..."
  "${COMPOSE_APP[@]}" build app
else
  echo "[1/4] Skip build - using existing image..."
fi

echo ""
echo "[2/4] Compile (syntax check)..."
"${APP_RUN[@]}" python -m compileall -q src

echo ""
echo "[3/4] Pipeline dry-run..."
"${APP_RUN[@]}" python -m src.cli pipeline run --dry-run

echo ""
echo "[4/4] Pytest..."
"${APP_RUN[@]}" python -m pytest -q

echo ""
echo "QA DOCKER OK."
