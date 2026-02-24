@echo off
setlocal EnableExtensions EnableDelayedExpansion
pushd "%~dp0\.." >nul || (echo ERROR: cannot cd to repo root & exit /b 1)

:: Check Docker status
docker info >nul 2>&1 || (
  echo ERROR: Docker Desktop is not running or engine not reachable.
  goto :error
)

:: Default: always build unless --no-build is passed
set "DO_BUILD=1"
set "HELP=0"

:parse
if "%~1"=="" goto :run
if /i "%~1"=="--no-build" (set "DO_BUILD=0" & shift & goto :parse)
if /i "%~1"=="--build" (set "DO_BUILD=1" & shift & goto :parse)
if /i "%~1"=="--help" (set "HELP=1" & goto :usage)
if /i "%~1"=="-h" (set "HELP=1" & goto :usage)
echo ERROR: Unknown arg: %~1
goto :usage

:usage
echo Usage: %~0 [--no-build]
popd >nul
endlocal
if "%HELP%"=="1" exit /b 0
exit /b 1

:run
set "COMPOSE_APP=docker compose --profile app"
set "APP_RUN=%COMPOSE_APP% run --rm --no-deps app"

echo === QA DOCKER ===

if "%DO_BUILD%"=="1" (
  echo [1/4] Build image...
  %COMPOSE_APP% build app || goto :error
) else (
  echo [1/4] Skip build - using existing image...
)

echo.
echo [2/4] Compile (syntax check)...
%APP_RUN% python -m compileall -q src || goto :error

echo.
echo [3/4] Pipeline dry-run...
%APP_RUN% python -m src.cli pipeline run --dry-run || goto :error

echo.
echo [4/4] Pytest...
%APP_RUN% python -m pytest -q || goto :error

echo.
echo QA DOCKER OK.
popd >nul
endlocal
exit /b 0

:error
echo.
echo QA DOCKER FAILED.
popd >nul
endlocal
exit /b 1
