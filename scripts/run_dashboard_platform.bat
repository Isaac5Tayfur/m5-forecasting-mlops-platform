@echo off
setlocal EnableExtensions EnableDelayedExpansion
pushd "%~dp0\.." >nul || (echo ERROR: cannot cd to repo root & exit /b 1)

docker info >nul 2>&1 || (
  echo ERROR: Docker Desktop is not running or engine not reachable.
  goto :error
)

set "HOST=0.0.0.0"
set "PORT=8501"

:: Default: build unless --no-build is passed
set "DO_BUILD=1"

:parse
if "%~1"=="" goto :run
if /i "%~1"=="--help" (set "HELP=1" & goto :usage)
if /i "%~1"=="-h" (set "HELP=1" & goto :usage)
if /i "%~1"=="--no-build" (set "DO_BUILD=0" & shift & goto :parse)
if /i "%~1"=="--build" (set "DO_BUILD=1" & shift & goto :parse)
if "%~1"=="--host" (
  if "%~2"=="" (echo ERROR: --host requires a value & goto :usage)
  set "HOST=%~2" & shift & shift & goto :parse
)
if "%~1"=="--port" (
  if "%~2"=="" (echo ERROR: --port requires a value & goto :usage)
  set "PORT=%~2" & shift & shift & goto :parse
)
echo ERROR: Unknown arg: %~1
goto :usage

:run
set "COMPOSE=docker compose -f compose.yaml -f compose.platform.yaml --profile infra --profile app"

echo === Dashboard (Platform) ===
echo Ensuring Platform services are up...
set "UP_CMD=%COMPOSE% up -d"
if "%DO_BUILD%"=="1" set "UP_CMD=%UP_CMD% --build"
%UP_CMD% mlflow-db minio minio-init mlflow postgres || goto :error

if "%DO_BUILD%"=="1" (
  echo.
  echo Building app image...
  %COMPOSE% build app || goto :error
)

echo.
echo Starting Streamlit (Ctrl+C to stop)...
%COMPOSE% run --rm -p %PORT%:%PORT% app python -m src.cli dashboard run --host %HOST% --port %PORT%
set "EC=!ERRORLEVEL!"
if not "!EC!"=="0" (
  if "!EC!"=="130" (
    echo.
    echo Dashboard stopped by user.
  ) else if "!EC!"=="3221225786" (
    echo.
    echo Dashboard stopped by user.
  ) else (
    goto :error
  )
)
popd >nul
endlocal
exit /b 0

:usage
echo.
echo Usage: %~nx0 [--no-build] [--host HOST] [--port PORT]
echo.
echo Defaults: --host 0.0.0.0   --port 8501
echo.
popd >nul
endlocal
if "%HELP%"=="1" exit /b 0
exit /b 1

:error
echo.
echo PLATFORM DASHBOARD START FAILED.
popd >nul
endlocal
exit /b 1
