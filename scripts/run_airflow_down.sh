#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

docker info >/dev/null 2>&1 || { echo "ERROR: Docker engine not reachable."; exit 1; }

DRY_RUN="0"
FORCE="0"
PURGE_VOLUMES="0"   # safe default: preserve volumes
RM_IMAGES="0"
DANGEROUS_PASSTHRU="0"
PASSTHRU=()

usage() {
  cat <<'USAGE'
Usage: ./scripts/run_airflow_down.sh [--dry-run] [--force] [--volumes|--purge] [--images] [-- <docker compose down args>]

Stops the Airflow compose stack.

Flags:
  --dry-run          Print the docker commands that would run, without executing them.
  --force            Required for destructive actions (removing volumes and/or images).
  --volumes|--purge  Remove compose volumes (-v). Requires --force.
  --images           Remove local compose images (--rmi local). Requires --force.
  --no-purge         Backward-compatible alias for preserving volumes (default).

Any other arguments are passed through to 'docker compose ... down' (project-scoped).
Note: If you pass '-v' or '--rmi*' via passthrough, this script will require --force.

Examples:
  ./scripts/run_airflow_down.sh
  ./scripts/run_airflow_down.sh --dry-run --volumes
  ./scripts/run_airflow_down.sh --force --volumes
  ./scripts/run_airflow_down.sh --force --images
USAGE
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run) DRY_RUN="1"; shift ;;
    --force) FORCE="1"; shift ;;
    --volumes|--purge) PURGE_VOLUMES="1"; shift ;;
    --no-purge) PURGE_VOLUMES="0"; shift ;;
    --images) RM_IMAGES="1"; shift ;;
    -h|--help) usage; exit 0 ;;
    --) shift; PASSTHRU+=("$@"); break ;;
    *)
      # passthrough (but guard destructive flags)
      case "$1" in
        -v|--volumes|--rmi|--rmi=*) DANGEROUS_PASSTHRU="1" ;;
      esac
      PASSTHRU+=("$1"); shift
      ;;
  esac
done

if [[ ("$PURGE_VOLUMES" == "1" || "$RM_IMAGES" == "1" || "$DANGEROUS_PASSTHRU" == "1") && "$FORCE" != "1" ]]; then
  echo "ERROR: Refusing destructive action without --force." >&2
  echo "       Re-run with: --force --volumes and/or --force --images" >&2
  exit 1
fi

ENV_FILE="airflow/.env"
if [[ ! -f "$ENV_FILE" ]]; then
  ENV_FILE="airflow/.env.example"
fi

FILES=(-f "airflow/compose.airflow.yaml")
if [[ -f "airflow/compose.airflow.platform.override.yaml" ]]; then
  FILES+=(-f "airflow/compose.airflow.platform.override.yaml")
fi

VFLAG=()
[[ "$PURGE_VOLUMES" == "1" ]] && VFLAG+=(-v)

RMI=()
[[ "$RM_IMAGES" == "1" ]] && RMI+=(--rmi local)

CMD=(docker compose --env-file "$ENV_FILE" "${FILES[@]}" down --remove-orphans "${VFLAG[@]}" "${RMI[@]}")

if [[ "$DRY_RUN" == "1" ]]; then
  printf '[DRY RUN] '
  printf '%q ' "${CMD[@]}" "${PASSTHRU[@]}"
  echo
  echo "Airflow stopped."
  exit 0
fi

"${CMD[@]}" "${PASSTHRU[@]}"

echo "Airflow stopped."
