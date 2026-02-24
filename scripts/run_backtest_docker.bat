@echo off
setlocal EnableExtensions EnableDelayedExpansion
pushd "%~dp0\.." >nul || (echo ERROR: cannot cd to repo root & exit /b 1)

:: Verify Docker is running
docker info >nul 2>&1 || (
  echo ERROR: Docker engine not reachable. Start Docker Desktop.
  goto :error
)

:: Default values
set "FOLDS=3"
set "STEP=28"
set "FEATURE_VERSION=v1"
set "SMOKE=0"
set "DOWN=0"
set "DO_BUILD=1"
set "DRY_RUN=0"
set "FORCE=0"
set "VOLUMES=0"
set "HELP=0"

:parse
if "%~1"=="" goto :validate

if /i "%~1"=="--no-build" (set "DO_BUILD=0" & shift & goto :parse)
if /i "%~1"=="--build"    (set "DO_BUILD=1" & shift & goto :parse)
if /i "%~1"=="--dry-run"  (set "DRY_RUN=1" & shift & goto :parse)
if /i "%~1"=="--force"    (set "FORCE=1" & shift & goto :parse)
if /i "%~1"=="--volumes"  (set "VOLUMES=1" & shift & goto :parse)
if /i "%~1"=="--smoke"    (set "SMOKE=1" & shift & goto :parse)
if /i "%~1"=="--down"     (set "DOWN=1" & shift & goto :parse)

if /i "%~1"=="--folds" (
  if "%~2"=="" (echo ERROR: --folds requires a value & goto :help)
  set "FOLDS=%~2" & shift & shift & goto :parse
)
if /i "%~1"=="--step" (
  if "%~2"=="" (echo ERROR: --step requires a value & goto :help)
  set "STEP=%~2" & shift & shift & goto :parse
)
if /i "%~1"=="--feature-version" (
  if "%~2"=="" (echo ERROR: --feature-version requires a value & goto :help)
  set "FEATURE_VERSION=%~2" & shift & shift & goto :parse
)
if /i "%~1"=="-h" (set "HELP=1" & goto :help)
if /i "%~1"=="--help" (set "HELP=1" & goto :help)
echo ERROR: Unknown arg: %~1
goto :help

:help
echo.
echo Usage: %~nx0 [--folds N] [--step N] [--feature-version v1] [--smoke] [--build^|--no-build] [--down] [--volumes] [--force] [--dry-run]
echo.
echo Notes:
echo  - Uses compose.yaml + compose.platform.yaml so the app container has MinIO S3 credentials and endpoint for MLflow artifacts.
echo  - Destructive actions require --force (e.g., --down --volumes --force).
echo.
popd >nul
endlocal
if "%HELP%"=="1" exit /b 0
exit /b 1

:validate
:: Safety gates
if "%VOLUMES%"=="1" if "%DOWN%"=="0" (
  echo ERROR: --volumes requires --down.
  goto :error
)
if "%VOLUMES%"=="1" if not "%FORCE%"=="1" (
  echo ERROR: Refusing to remove volumes without --force. Use: --down --volumes --force
  goto :error
)

echo === Backtest (Docker Platform) ===

:: Compose base with BOTH config files (critical: MLflow artifacts -> MinIO, not AWS)
set "COMPOSE_BASE=docker compose -f compose.yaml -f compose.platform.yaml"
set "COMPOSE_INFRA=%COMPOSE_BASE% --profile infra"
set "COMPOSE_APP=%COMPOSE_BASE% --profile app"

echo - Starting infrastructure (Postgres, MinIO, MLflow)...
call :runcmd %COMPOSE_INFRA% up -d postgres mlflow-db minio minio-init mlflow || goto :error

:: Small wait to reduce service readiness flakiness
if "%DRY_RUN%"=="1" (
  echo [dry-run] timeout /t 2 /nobreak ^>nul
) else (
  timeout /t 2 /nobreak >nul
)

if "%DO_BUILD%"=="1" (
  echo.
  echo Building app image...
  call :runcmd %COMPOSE_APP% build app || goto :error
)

set "CMD=python -m src.cli backtest run --folds %FOLDS% --step %STEP% --feature-version %FEATURE_VERSION%"
if "%SMOKE%"=="1" set "CMD=%CMD% --smoke"

echo.
echo - Running backtest container...
call :runcmd %COMPOSE_APP% run --rm --no-deps -e PYTHONUNBUFFERED=1 app %CMD% || goto :error

:: --- SUCCESS SUMMARY (outputs) ---
call :resolve_outputs_dir
call :print_outputs_summary

if "%DOWN%"=="1" (
  echo.
  echo Bringing stack down...
  set "DOWN_CMD=%COMPOSE_BASE% --profile infra --profile app down --remove-orphans"
  if "%VOLUMES%"=="1" set "DOWN_CMD=!DOWN_CMD! -v"

  if "%DRY_RUN%"=="1" (
    echo [dry-run] !DOWN_CMD!
  ) else (
    !DOWN_CMD! >nul 2>&1
  )
)

echo.
echo SUCCESS: Backtest finished OK.
popd >nul
endlocal
exit /b 0

:resolve_outputs_dir
:: Best-effort parse of configs\default.yaml -> paths.outputs (fallback: outputs)
set "OUTPUTS_DIR=outputs"
if exist "configs\default.yaml" (
  for /f "usebackq delims=" %%L in (`findstr /r /c:"^[ ]*outputs:" "configs\default.yaml"`) do (
    set "LINE=%%L"
    goto :parse_line
  )
)
goto :eof

:parse_line
for /f "tokens=1,2*" %%a in ("!LINE!") do (
  set "RAW=%%b"
)
if defined RAW (
  set "RAW=!RAW:"=!"
  set "RAW=!RAW: =!"
  if not "!RAW!"=="" set "OUTPUTS_DIR=!RAW!"
)
goto :eof

:print_outputs_summary
set "REPORT_SUBDIR=reports"
set "REPORT_FILE=backtest.md"
set "PREDS_FILE=backtest_preds.parquet"
if "%SMOKE%"=="1" (
  set "REPORT_SUBDIR=reports_smoke"
  set "REPORT_FILE=backtest_smoke.md"
  set "PREDS_FILE=backtest_preds_smoke.parquet"
)

set "REPORT_PATH=%OUTPUTS_DIR%\%REPORT_SUBDIR%\%REPORT_FILE%"
set "PREDS_PATH=%OUTPUTS_DIR%\%REPORT_SUBDIR%\%PREDS_FILE%"

echo.
echo === Outputs ===
echo - Report: %REPORT_PATH%
echo - Predictions: %PREDS_PATH%
echo - MLflow UI: http://localhost:5000
echo.
goto :eof

:runcmd
if "%DRY_RUN%"=="1" (
  echo [dry-run] %*
  exit /b 0
)
%*
set "RC=%ERRORLEVEL%"
exit /b %RC%

:error
echo.
echo BACKTEST FAILED.
popd >nul
endlocal
exit /b 1
