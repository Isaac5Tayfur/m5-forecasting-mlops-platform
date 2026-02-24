#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

echo "Setting executable permissions on *.sh in scripts/ ..."
chmod +x ./*.sh
if [[ -d "./_internal" ]]; then
  chmod +x ./_internal/*.sh 2>/dev/null || true
fi

echo "Done."
