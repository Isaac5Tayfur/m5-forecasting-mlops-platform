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
set "DANGEROUS_PASSTHRU=0"
set "PASSTHRU="

:parse
if "%~1"=="" goto :postparse
if /i "%~1"=="--dry-run" (set "DRY_RUN=1" & shift & goto :parse)
if /i "%~1"=="--force" (set "FORCE=1" & shift & goto :parse)
if /i "%~1"=="--purge" (set "PURGE=1" & shift & goto :parse)
if /i "%~1"=="--volumes" (set "PURGE=1" & shift & goto :parse)
if /i "%~1"=="--no-purge" (set "PURGE=0" & shift & goto :parse)
if /i "%~1"=="--images" (set "RM_IMAGES=1" & shift & goto :parse)
if /i "%~1"=="--help" (set "HELP=1" & goto :usage)
if /i "%~1"=="-h" (set "HELP=1" & goto :usage)

set "ARG=%~1"
if /i "%ARG%"=="-v" set "DANGEROUS_PASSTHRU=1"
if /i "%ARG%"=="--volumes" set "DANGEROUS_PASSTHRU=1"
if /i "%ARG%"=="--rmi" set "DANGEROUS_PASSTHRU=1"
if /i "!ARG:~0,5!"=="--rmi" set "DANGEROUS_PASSTHRU=1"

set "PASSTHRU=%PASSTHRU% %~1"
shift
goto :parse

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
if "%FORCE%"=="0" if "%DANGEROUS_PASSTHRU%"=="1" (
  echo ERROR: Refusing destructive passthrough without --force.
  echo        You passed -v/--rmi via passthrough. Re-run with --force.
  goto :error
)

set "ENV_FILE=airflow\.env"
if not exist "%ENV_FILE%" set "ENV_FILE=airflow\.env.example"

set "FILES=-f airflow\compose.airflow.yaml"
if exist "airflow\compose.airflow.platform.override.yaml" (
  set "FILES=%FILES% -f airflow\compose.airflow.platform.override.yaml"
)

set "VFLAG="
if "%PURGE%"=="1" set "VFLAG=-v"
set "RMIFLAG="
if "%RM_IMAGES%"=="1" set "RMIFLAG=--rmi local"

set "CMD=docker compose --env-file %ENV_FILE% %FILES% down --remove-orphans %VFLAG% %RMIFLAG%"

if "%DRY_RUN%"=="1" (
  echo [DRY RUN] %CMD% %PASSTHRU%
  echo Airflow stopped.
  popd >nul
  endlocal
  exit /b 0
)

%CMD% %PASSTHRU% || goto :error
echo Airflow stopped.
popd >nul
endlocal
exit /b 0

:usage
echo.
echo Usage: scripts\run_airflow_down.bat [--dry-run] [--force] [--volumes^|--purge] [--images] [--no-purge] [compose-down-args...]
echo.
echo   --dry-run          Print the docker commands that would run, without executing them.
echo   --force            Required for destructive actions (removing volumes and/or images).
echo   --volumes^|--purge  Remove compose volumes (-v). Requires --force.
echo   --images           Remove local compose images (--rmi local). Requires --force.
echo   --no-purge         Backward-compatible alias for preserving volumes (default).
echo.
echo Any other args are passed through to 'docker compose ... down'. If you pass -v/--rmi via passthrough, --force is required.
echo.
popd >nul
endlocal
if "%HELP%"=="1" exit /b 0
exit /b 1

:error
echo.
echo AIRFLOW DOWN FAILED.
popd >nul
endlocal
exit /b 1
