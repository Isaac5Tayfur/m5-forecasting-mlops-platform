@echo off
setlocal EnableExtensions EnableDelayedExpansion
pushd "%~dp0\.." >nul || (echo ERROR: cannot cd to repo root & exit /b 1)

where python >nul 2>&1 || (
  echo ERROR: Python not found in PATH.
  goto :error
)

echo === PACKAGE ZIP (Windows) ===
python scripts\package_zip.py || goto :error

echo.
echo ZIP created at: dist\m5_forecasting_source_only.zip
popd >nul
endlocal
exit /b 0

:error
echo.
echo [ERROR] Packaging failed.
pause
popd >nul
endlocal
exit /b 1
