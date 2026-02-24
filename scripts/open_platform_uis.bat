@echo off
setlocal EnableExtensions EnableDelayedExpansion
pushd "%~dp0\.." >nul || (echo ERROR: cannot cd to repo root & exit /b 1)

echo Opening UIs (if running)...
start "" "http://localhost:5000" >nul 2>&1
start "" "http://localhost:9001" >nul 2>&1
start "" "http://localhost:8501" >nul 2>&1
start "" "http://localhost:8010/docs" >nul 2>&1
start "" "http://localhost:8088" >nul 2>&1

echo Done.
popd >nul
endlocal
exit /b 0
