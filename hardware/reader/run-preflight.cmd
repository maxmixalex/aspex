@echo off
setlocal
cd /d "%~dp0"
py -3 -I -c "import sys; raise SystemExit(0 if sys.version_info >= (3,12) else 1)" >nul 2>nul
if not errorlevel 1 (
    set "ASPEX_PREFLIGHT_PY=py -3"
    goto inspect
)
python -I -c "import sys; raise SystemExit(0 if sys.version_info >= (3,12) else 1)" >nul 2>nul
if not errorlevel 1 (
    set "ASPEX_PREFLIGHT_PY=python"
    goto inspect
)
echo Python 3.12 or later was not found. See README.md. No device was opened.
pause
exit /b 2

:inspect
%ASPEX_PREFLIGHT_PY% -I preflight.py --self-check
if errorlevel 1 goto failed
echo Inspecting Windows HID descriptors. No calculator commands will be sent.
%ASPEX_PREFLIGHT_PY% -I preflight.py
if errorlevel 1 goto failed
pause
exit /b 0

:failed
echo Inspection did not complete. Read the JSON report or error above.
pause
exit /b 2
