#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

open_url() {
  local url="$1"
  if command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$url" >/dev/null 2>&1 || true
  elif command -v open >/dev/null 2>&1; then
    open "$url" >/dev/null 2>&1 || true
  else
    python - <<'PY' "$url" >/dev/null 2>&1 || true
import sys, webbrowser
webbrowser.open(sys.argv[1])
PY
  fi
}

echo "Opening UIs (if running)..."
open_url "http://localhost:5000"   # MLflow
open_url "http://localhost:9001"   # MinIO Console
open_url "http://localhost:8501"   # Streamlit Dashboard
open_url "http://localhost:8010/docs" # API Docs
open_url "http://localhost:8088"   # Airflow
echo "Done."
