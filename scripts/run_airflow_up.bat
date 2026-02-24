@echo off
setlocal EnableExtensions EnableDelayedExpansion
pushd "%~dp0\.." >nul || (echo ERROR: cannot cd to repo root & exit /b 1)

docker info >nul 2>&1 || (
  echo ERROR: Docker Desktop is not running or engine not reachable.
set "HELP=0"
  goto :error
)

if not exist "airflow\compose.airflow.yaml" (
  echo ERROR: airflow\compose.airflow.yaml not found.
  goto :error
)

set "DO_BUILD=0"
set "PASSTHRU="

:parse
if "%~1"=="" goto :postparse
if /i "%~1"=="--help" (set "HELP=1" & goto :usage)
if /i "%~1"=="-h" (set "HELP=1" & goto :usage)
if "%~1"=="--build" (set "DO_BUILD=1" & shift & goto :parse)
if "%~1"=="--no-build" (set "DO_BUILD=0" & shift & goto :parse)
set "PASSTHRU=%PASSTHRU% %~1"
shift
goto :parse

:postparse
if not exist "airflow\.env" (
  echo airflow\.env not found. Creating from airflow\.env.example...
  copy /Y "airflow\.env.example" "airflow\.env" >nul || goto :error
)

set "FILES=-f airflow\compose.airflow.yaml -f airflow\compose.airflow.platform.override.yaml"

if not exist "airflow\compose.airflow.platform.override.yaml" (
  echo ERROR: airflow\compose.airflow.platform.override.yaml not found.
  goto :error
)

docker network inspect m5_platform >nul 2>&1 || (
  echo ERROR: Docker network "m5_platform" not found. Start PLATFORM first: scripts\run_platform_up.bat
  goto :error
)
set "CMD=docker compose --env-file airflow\.env %FILES% up -d"
if "%DO_BUILD%"=="1" set "CMD=%CMD% --build"

echo === AIRFLOW UP (overlay on Platform) ===

%CMD% %PASSTHRU% || goto :error

echo.
echo Airflow is up. UI: http://localhost:8088  (airflow/airflow by default)
popd >nul
endlocal
exit /b 0

:usage
echo.
echo Usage: %~nx0 [--build^|--no-build] [compose up passthrough args...]
echo.
echo Starts the Airflow overlay stack (connects to the shared m5_platform network).
echo.
popd >nul
endlocal
if "%HELP%"=="1" exit /b 0
exit /b 1

:error
echo.
echo AIRFLOW UP FAILED.
popd >nul
endlocal
exit /b 1
