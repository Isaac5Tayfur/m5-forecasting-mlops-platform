#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

# 1) Check Docker Engine
if ! docker info >/dev/null 2>&1; then
  echo "ERROR: Docker engine not reachable. Start Docker Desktop." >&2
  exit 1
fi

DRY_RUN="0"
FORCE="0"
PURGE_VOLUMES="0"
RM_IMAGES="0"

usage() {
  cat <<'USAGE'
Usage: ./scripts/run_platform_down.sh [--dry-run] [--force] [--volumes|--purge] [--images]

Stops the platform compose stack.

Flags:
  --dry-run         Print the docker command that would run, without executing it.
  --force           Required for destructive actions (removing volumes and/or images).
  --volumes|--purge Remove compose volumes (-v). Requires --force.
  --images          Remove local compose images (--rmi local). Requires --force.

Examples:
  ./scripts/run_platform_down.sh
  ./scripts/run_platform_down.sh --dry-run --volumes
  ./scripts/run_platform_down.sh --force --volumes --images
USAGE
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run) DRY_RUN="1"; shift ;;
    --force) FORCE="1"; shift ;;
    --volumes|--purge) PURGE_VOLUMES="1"; shift ;;
    --images) RM_IMAGES="1"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "ERROR: Unknown arg: $1" >&2; usage >&2; exit 1 ;;
  esac
done

# 2) Safety guards (match .bat)
if [[ ("$PURGE_VOLUMES" == "1" || "$RM_IMAGES" == "1") && "$FORCE" != "1" ]]; then
  echo "ERROR: Refusing destructive action without --force." >&2
  if [[ "$PURGE_VOLUMES" == "1" ]]; then
    echo "       Re-run with: --force --volumes" >&2
  fi
  if [[ "$RM_IMAGES" == "1" ]]; then
    echo "       Re-run with: --force --images" >&2
  fi
  exit 1
fi

# 3) File existence check (robustness)
if [[ ! -f "compose.platform.yaml" ]]; then
  echo "ERROR: Required file 'compose.platform.yaml' not found in repo root." >&2
  exit 1
fi

VFLAG=()
if [[ "$PURGE_VOLUMES" == "1" ]]; then
  VFLAG+=(-v)
  echo "[PURGE MODE] Project volumes will be removed."
fi

RMI=()
if [[ "$RM_IMAGES" == "1" ]]; then
  RMI+=(--rmi local)
  echo "[IMAGES MODE] Local images will be removed."
fi

COMPOSE=(docker compose -f compose.yaml -f compose.platform.yaml --profile infra --profile app)
CMD=("${COMPOSE[@]}" down --remove-orphans "${VFLAG[@]}" "${RMI[@]}")

echo "=== PLATFORM DOWN ==="
echo "- Executing: ${COMPOSE[*]} down --remove-orphans ${VFLAG[*]} ${RMI[*]}"

if [[ "$DRY_RUN" == "1" ]]; then
  printf '[DRY RUN] '
  printf '%q ' "${CMD[@]}"
  echo
else
  # Like the .bat: warn but do not fail hard if already stopped
  if ! "${CMD[@]}"; then
    echo "WARN: Down command returned non-zero. It might already be stopped." >&2
  fi
fi

echo
echo "Platform stack stopped successfully."
