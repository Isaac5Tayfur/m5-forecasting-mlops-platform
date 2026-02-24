@echo off
setlocal EnableExtensions EnableDelayedExpansion
pushd "%~dp0\.." >nul || (echo ERROR: cannot cd to repo root & exit /b 1)

docker info >nul 2>&1 || (
  echo ERROR: Docker Desktop is not running or engine not reachable.
  goto :error
)

:: Default: build unless --no-build is passed
set "DO_BUILD=1"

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

set "COMPOSE=docker compose -f compose.yaml -f compose.platform.yaml --profile infra --profile app"

echo === API (Platform) ===
echo Bringing up Platform services needed for MLflow+MinIO and API...
set "UP_CMD=%COMPOSE% up -d"
if "%DO_BUILD%"=="1" set "UP_CMD=%UP_CMD% --build"
%UP_CMD% mlflow-db minio minio-init mlflow postgres api || goto :error

echo.
echo Platform API is up.
echo API Docs:  http://localhost:8010/docs
echo MLflow UI: http://localhost:5000
echo MinIO UI:  http://localhost:9001
popd >nul
endlocal
exit /b 0

:error
echo.
echo PLATFORM API START FAILED.
popd >nul
endlocal
exit /b 1
