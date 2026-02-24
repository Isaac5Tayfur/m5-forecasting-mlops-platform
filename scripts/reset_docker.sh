#!/usr/bin/env bash
set -euo pipefail

# Project-scoped reset only (NO system-wide prune)
# Usage:
#   ./scripts/reset_docker.sh [--dry-run] [--force] [--volumes|--purge] [--images]

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

if ! docker info >/dev/null 2>&1; then
  echo "ERROR: Docker engine not reachable. Is Docker running?"
  exit 1
fi

DRY_RUN="0"
FORCE="0"
PURGE_VOLUMES="0"   # safe default
RM_IMAGES="0"

usage() {
  cat <<'USAGE'
Usage: ./scripts/reset_docker.sh [--dry-run] [--force] [--volumes|--purge] [--images]

Stops project-scoped compose stacks (base + platform + airflow if present).
Does NOT run system-wide prune.

Flags:
  --dry-run          Print the docker commands that would run, without executing them.
  --force            Required for destructive actions (removing volumes and/or images).
  --volumes|--purge  Remove compose volumes (-v). Requires --force.
  --images           Remove local compose images (--rmi local). Requires --force.

Examples:
  ./scripts/reset_docker.sh
  ./scripts/reset_docker.sh --dry-run --volumes
  ./scripts/reset_docker.sh --force --volumes --images
USAGE
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run) DRY_RUN="1"; shift ;;
    --force) FORCE="1"; shift ;;
    --volumes|--purge) PURGE_VOLUMES="1"; shift ;;
    --images) RM_IMAGES="1"; shift ;;
    -h|--help) usage; exit 0 ;;
    *)
      echo "ERROR: Unknown arg: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

if [[ ("$PURGE_VOLUMES" == "1" || "$RM_IMAGES" == "1") && "$FORCE" != "1" ]]; then
  echo "ERROR: Refusing destructive action without --force." >&2
  echo "       Re-run with: --force --volumes and/or --force --images" >&2
  exit 1
fi

VFLAG=()
[[ "$PURGE_VOLUMES" == "1" ]] && VFLAG+=(-v)

RMI=()
[[ "$RM_IMAGES" == "1" ]] && RMI+=(--rmi local)

run_silent_or_warn() {
  local warn="$1"; shift
  if [[ "$DRY_RUN" == "1" ]]; then
    printf '[DRY RUN] '
    printf '%q ' "$@"
    echo " >/dev/null 2>&1"
    return 0
  fi
  "$@" >/dev/null 2>&1 || echo "$warn"
}

echo "=== RESET DOCKER (project-scoped) ==="
if [[ "$PURGE_VOLUMES" == "1" ]]; then
  echo "[PURGE MODE] Project volumes will be removed."
else
  echo "[SAFE MODE] Project volumes will be preserved."
fi
if [[ "$RM_IMAGES" == "1" ]]; then
  echo "[IMAGES MODE] Local compose images will be removed (--rmi local)."
fi

echo "- Stop base compose stack (project)..."
run_silent_or_warn "WARN: Base compose down returned non-zero - might already be stopped."   docker compose --profile infra --profile app down --remove-orphans "${VFLAG[@]}" "${RMI[@]}"

if [[ -f "compose.platform.yaml" ]]; then
  echo "- Stop Platform stack..."
  run_silent_or_warn "WARN: Platform stack down returned non-zero - might already be stopped."     docker compose -f compose.yaml -f compose.platform.yaml --profile infra --profile app down --remove-orphans "${VFLAG[@]}" "${RMI[@]}"
fi

if [[ -f "airflow/compose.airflow.yaml" ]]; then
  echo "- Stop Airflow stack..."
  ENV_FILE="airflow/.env"
  [[ -f "${ENV_FILE}" ]] || ENV_FILE="airflow/.env.example"

  FILES=(-f airflow/compose.airflow.yaml)
  if [[ -f "airflow/compose.airflow.platform.override.yaml" ]]; then
    FILES+=(-f airflow/compose.airflow.platform.override.yaml)
  fi

  run_silent_or_warn "WARN: Airflow stack down returned non-zero - might already be stopped."     docker compose --env-file "${ENV_FILE}" "${FILES[@]}" down --remove-orphans "${VFLAG[@]}" "${RMI[@]}"
fi

echo ""
echo "Done."
