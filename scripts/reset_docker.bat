@echo off
setlocal EnableExtensions EnableDelayedExpansion
pushd "%~dp0\.." >nul || (echo ERROR: cannot cd to repo root & exit /b 1)

docker info >nul 2>&1 || (
  echo ERROR: Docker Desktop is not running or engine not reachable.
set "HELP=0"
  goto :error
)

set "DRY_RUN=0"
set "FORCE=0"
set "PURGE=0"
set "RM_IMAGES=0"

:parse
if "%~1"=="" goto :postparse
if /i "%~1"=="--dry-run" (set "DRY_RUN=1" & shift & goto :parse)
if /i "%~1"=="--force" (set "FORCE=1" & shift & goto :parse)
if /i "%~1"=="--purge" (set "PURGE=1" & shift & goto :parse)
if /i "%~1"=="--volumes" (set "PURGE=1" & shift & goto :parse)
if /i "%~1"=="--images" (set "RM_IMAGES=1" & shift & goto :parse)
if /i "%~1"=="--help" (set "HELP=1" & goto :usage)
if /i "%~1"=="-h" (set "HELP=1" & goto :usage)
echo ERROR: Unknown arg: %~1
goto :usage

:postparse
if "%FORCE%"=="0" if "%PURGE%"=="1" (
  echo ERROR: Refusing destructive action without --force.
  echo        Re-run with: --force --volumes
  goto :error
)
if "%FORCE%"=="0" if "%RM_IMAGES%"=="1" (
  echo ERROR: Refusing destructive action without --force.
  echo        Re-run with: --force --images
  goto :error
)

set "PURGE_VOLUMES="
if "%PURGE%"=="1" (
  set "PURGE_VOLUMES=-v"
  echo [PURGE MODE] Project volumes will be removed.
) else (
  echo [SAFE MODE] Project volumes will be preserved.
)

set "RMI="
if "%RM_IMAGES%"=="1" (
  set "RMI=--rmi local"
  echo [IMAGES MODE] Local compose images will be removed (--rmi local^).
)

echo === RESET DOCKER (project-scoped) ===

echo - Stop base compose stack (project)...
if "%DRY_RUN%"=="1" (
  echo [DRY RUN] docker compose --profile infra --profile app down --remove-orphans %PURGE_VOLUMES% %RMI% ^>nul 2^>^&1
) else (
  docker compose --profile infra --profile app down --remove-orphans %PURGE_VOLUMES% %RMI% >nul 2>&1 || (
    echo WARN: Base compose down returned non-zero - might already be stopped.
  )
)

if exist "compose.platform.yaml" (
  echo - Stop Platform stack...
  if "%DRY_RUN%"=="1" (
    echo [DRY RUN] docker compose -f compose.yaml -f compose.platform.yaml --profile infra --profile app down --remove-orphans %PURGE_VOLUMES% %RMI% ^>nul 2^>^&1
  ) else (
    docker compose -f compose.yaml -f compose.platform.yaml --profile infra --profile app down --remove-orphans %PURGE_VOLUMES% %RMI% >nul 2>&1 || (
      echo WARN: Platform stack down returned non-zero - might already be stopped.
    )
  )
)

if exist "airflow\compose.airflow.yaml" (
  echo - Stop Airflow stack...
  set "ENV_FILE=airflow\.env"
  if not exist "!ENV_FILE!" set "ENV_FILE=airflow\.env.example"

  if exist "airflow\compose.airflow.platform.override.yaml" (
    if "%DRY_RUN%"=="1" (
      echo [DRY RUN] docker compose --env-file "!ENV_FILE!" -f airflow\compose.airflow.yaml -f airflow\compose.airflow.platform.override.yaml down --remove-orphans %PURGE_VOLUMES% %RMI% ^>nul 2^>^&1
    ) else (
      docker compose --env-file "!ENV_FILE!" -f airflow\compose.airflow.yaml -f airflow\compose.airflow.platform.override.yaml down --remove-orphans %PURGE_VOLUMES% %RMI% >nul 2>&1 || (
        echo WARN: Airflow stack down returned non-zero - might already be stopped.
      )
    )
  ) else (
    if "%DRY_RUN%"=="1" (
      echo [DRY RUN] docker compose --env-file "!ENV_FILE!" -f airflow\compose.airflow.yaml down --remove-orphans %PURGE_VOLUMES% %RMI% ^>nul 2^>^&1
    ) else (
      docker compose --env-file "!ENV_FILE!" -f airflow\compose.airflow.yaml down --remove-orphans %PURGE_VOLUMES% %RMI% >nul 2>&1 || (
        echo WARN: Airflow stack down returned non-zero - might already be stopped.
      )
    )
  )
)

echo.
echo Done.
popd >nul
endlocal
exit /b 0

:usage
echo.
echo Usage: scripts\reset_docker.bat [--dry-run] [--force] [--volumes^|--purge] [--images]
echo.
echo Stops project-scoped compose stacks (base + platform + airflow if present).
echo Does NOT run system-wide prune.
echo.
echo   --dry-run          Print the docker commands that would run, without executing them.
echo   --force            Required for destructive actions (removing volumes and/or images).
echo   --volumes^|--purge  Remove compose volumes (-v). Requires --force.
echo   --images           Remove local compose images (--rmi local). Requires --force.
echo.
popd >nul
endlocal
if "%HELP%"=="1" exit /b 0
exit /b 1

:error
echo.
echo RESET FAILED.
popd >nul
endlocal
exit /b 1
