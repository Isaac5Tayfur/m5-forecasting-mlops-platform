@echo off
setlocal EnableExtensions EnableDelayedExpansion
pushd "%~dp0\.." >nul || (echo ERROR: cannot cd to repo root & exit /b 1)

:: 1. Check Docker Engine
docker info >nul 2>&1 || (
  echo ERROR: Docker Desktop is not running or engine not reachable.
  goto :error
)

set "DRY_RUN=0"
set "FORCE=0"
set "PURGE=0"
set "RM_IMAGES=0"
set "HELP=0"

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
:: 2. Safety Guards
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

:: 3. Set Flags and inform user
set "VFLAG="
if "%PURGE%"=="1" (
  set "VFLAG=-v"
  echo [PURGE MODE] Project volumes will be removed.
)
set "RMIFLAG="
if "%RM_IMAGES%"=="1" (
  set "RMIFLAG=--rmi local"
  echo [IMAGES MODE] Local images will be removed.
)

set "COMPOSE=docker compose -f compose.yaml -f compose.platform.yaml --profile infra --profile app"

echo === PLATFORM DOWN ===

:: 4. File existence check (Robustness)
if not exist "compose.platform.yaml" (
  echo ERROR: Required file 'compose.platform.yaml' not found in repo root.
  goto :error
)

echo - Executing: %COMPOSE% down --remove-orphans %VFLAG% %RMIFLAG%
if "%DRY_RUN%"=="1" (
  echo [DRY RUN] %COMPOSE% down --remove-orphans %VFLAG% %RMIFLAG%
) else (
  %COMPOSE% down --remove-orphans %VFLAG% %RMIFLAG% || (
    echo WARN: Down command returned non-zero. It might already be stopped.
  )
)

echo.
echo Platform stack stopped successfully.
popd >nul
endlocal
exit /b 0

:usage
echo.
echo Usage: %~nx0 [--dry-run] [--force] [--volumes^|--purge] [--images]
echo.
echo   --dry-run         Print the docker command that would run, without executing it.
echo   --force           Required for destructive actions (removing volumes and/or images).
echo   --volumes^|--purge Remove compose volumes (-v). Requires --force.
echo   --images          Remove local compose images (--rmi local). Requires --force.
echo.
popd >nul
endlocal
if "%HELP%"=="1" exit /b 0
exit /b 1

:error
echo.
echo PLATFORM DOWN FAILED.
popd >nul
endlocal
exit /b 1
