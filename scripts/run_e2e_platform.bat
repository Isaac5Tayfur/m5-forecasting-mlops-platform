@echo off
setlocal EnableExtensions EnableDelayedExpansion
pushd "%~dp0\.." >nul || (echo ERROR: cannot cd to repo root & exit /b 1)

docker info >nul 2>&1 || (
  echo ERROR: Docker Desktop is not running or engine not reachable.
  goto :error
)

if not exist "data\zips\*.zip" (
  echo ERROR: No zip found in data\zips\. Put the Kaggle M5 zip there first.
  goto :error
)

:: Project configuration
set "COMPOSE_ALL=docker compose -f compose.yaml -f compose.platform.yaml --profile infra --profile app"
set "APP_RUN=%COMPOSE_ALL% run --rm app"

:: Default: build unless --no-build is passed
set "DO_BUILD=1"
set "HELP=0"

set "FEATURE_VERSION=v1"
set "AS_OF_DATE="
set "QUANTILES=--quantiles"
set "SMOKE_FLAG="
set "FORCE_EXTRACT="

:: Defaults for healthcheck
set "PG_USER=m5"
set "PG_DB=m5"

:: Sync Postgres credentials from .env (ignore comments/blank)
if exist ".env" (
  for /f "usebackq tokens=1,* delims==" %%A in (".env") do (
    set "K=%%A"
    set "V=%%B"
    if not "!K!"=="" (
      if /i not "!K:~0,1!"=="#" (
        if /i "!K!"=="POSTGRES_USER" set "PG_USER=!V!"
        if /i "!K!"=="POSTGRES_DB"   set "PG_DB=!V!"
      )
    )
  )
)

:parse
if "%~1"=="" goto :parsed
if /i "%~1"=="--help" (set "HELP=1" & goto :usage)
if /i "%~1"=="-h" (set "HELP=1" & goto :usage)
if /i "%~1"=="--no-build" (set "DO_BUILD=0" & shift & goto :parse)
if /i "%~1"=="--build" (set "DO_BUILD=1" & shift & goto :parse)
if /i "%~1"=="--smoke" (set "SMOKE_FLAG=--smoke-backtest" & shift & goto :parse)
if /i "%~1"=="--no-quantiles" (set "QUANTILES=--no-quantiles" & shift & goto :parse)
if /i "%~1"=="--force-extract" (set "FORCE_EXTRACT=--force-extract" & shift & goto :parse)
if /i "%~1"=="--feature-version" (
  if "%~2"=="" (echo ERROR: --feature-version requires a value & goto :usage)
  set "FEATURE_VERSION=%~2" & shift & shift & goto :parse
)
if /i "%~1"=="--as-of-date" (
  if "%~2"=="" (echo ERROR: --as-of-date requires a value & goto :usage)
  set "AS_OF_DATE=%~2" & shift & shift & goto :parse
)
echo ERROR: Unknown arg: %~1
goto :usage

:parsed
echo === E2E DOCKER PIPELINE (DEFAULT) ===
echo Mode: Full Infra (Postgres + MLflow + MinIO)
echo Feature version: %FEATURE_VERSION%
if not "%SMOKE_FLAG%"=="" echo Test Mode:      SMOKE

echo.
echo [1/4] Build and Start Full Platform Stack...
set "UP_CMD=%COMPOSE_ALL% up -d"
if "%DO_BUILD%"=="1" set "UP_CMD=%UP_CMD% --build"
%UP_CMD% || goto :error

echo.
echo [2/4] Wait for Postgres readiness...
call :wait_postgres || goto :error

echo.
echo [3/4] Run pipeline (inside app container)...
set "CMD=python -m src.cli pipeline run --feature-version %FEATURE_VERSION% %QUANTILES% %SMOKE_FLAG% %FORCE_EXTRACT%"
if not "%AS_OF_DATE%"=="" set "CMD=%CMD% --as-of-date %AS_OF_DATE%"

%APP_RUN% %CMD% || goto :error

echo.
echo [4/4] Done.
echo - Check outputs\ for artifacts and reports.
popd >nul
endlocal
exit /b 0

:wait_postgres
set "PG_CID="
for /f %%i in ('%COMPOSE_ALL% ps -q postgres') do set "PG_CID=%%i"
if "%PG_CID%"=="" (
  echo ERROR: Could not resolve postgres container id.
  exit /b 1
)

echo Waiting for Postgres to be ready (pg_isready)...
set /a RETRIES=60
:wait_loop
docker exec %PG_CID% pg_isready -U %PG_USER% -d %PG_DB% >nul 2>&1
if %ERRORLEVEL%==0 exit /b 0
set /a RETRIES-=1
if %RETRIES% LEQ 0 (
  echo ERROR: Postgres healthcheck timed out.
  exit /b 1
)
timeout /t 2 >nul
goto :wait_loop

:usage
echo Usage: scripts\run_e2e_platform.bat [--no-build] [--smoke] [--feature-version v1] [--as-of-date YYYY-MM-DD] [--no-quantiles] [--force-extract]
popd >nul
endlocal
if "%HELP%"=="1" exit /b 0
exit /b 1

:error
echo.
echo [ERROR] FAILED.
popd >nul
endlocal
exit /b 1
