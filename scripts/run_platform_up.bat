@echo off
setlocal EnableExtensions EnableDelayedExpansion
pushd "%~dp0\.." >nul || (echo ERROR: cannot cd to repo root & exit /b 1)

docker info >nul 2>&1
if errorlevel 1 (
  echo ERROR: Docker engine not reachable. Start Docker Desktop.
  popd >nul
  endlocal
  exit /b 1
)

set "COMPOSE=docker compose -f compose.yaml -f compose.platform.yaml --profile infra --profile app"

:: Default: build unless --no-build is passed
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

echo === PLATFORM UP (MLflow Server + MinIO) ===
set "UP_CMD=%COMPOSE% up -d"
if "%DO_BUILD%"=="1" set "UP_CMD=%UP_CMD% --build"

echo - !UP_CMD!
!UP_CMD! || (
  echo ERROR: Platform stack failed to start.
  popd >nul
  endlocal
  exit /b 1
)

echo.
echo Platform stack is up.
echo MLflow UI:  http://localhost:5000
echo MinIO UI:   http://localhost:9001
popd >nul
endlocal
exit /b 0
