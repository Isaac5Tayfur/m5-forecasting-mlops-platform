#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

PY_EXE="python3"
command -v "${PY_EXE}" >/dev/null 2>&1 || PY_EXE="python"
command -v "${PY_EXE}" >/dev/null 2>&1 || { echo "ERROR: python not found." >&2; exit 1; }

echo "=== PACKAGE ZIP (Linux/macOS) ==="
"${PY_EXE}" scripts/package_zip.py
