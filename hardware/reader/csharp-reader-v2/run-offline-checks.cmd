@echo off
setlocal
rem A cmd child of PowerShell 7 inherits its incompatible module search path.
rem This offline kit uses only the modules shipped with Windows PowerShell 5.1.
set "PSModulePath=%SystemRoot%\System32\WindowsPowerShell\v1.0\Modules"
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%~dp0Run-OfflineChecks.ps1"
set "aspex_offline_exit=%errorlevel%"
echo.
echo Offline checks finished with exit code %aspex_offline_exit%.
pause
endlocal & exit /b %aspex_offline_exit%
