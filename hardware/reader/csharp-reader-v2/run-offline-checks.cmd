@echo off
setlocal
powershell.exe -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%~dp0Run-OfflineChecks.ps1"
set "aspex_offline_exit=%errorlevel%"
echo.
echo Offline checks finished with exit code %aspex_offline_exit%.
pause
endlocal & exit /b %aspex_offline_exit%
