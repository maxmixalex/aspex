@echo off
setlocal
cd /d "%~dp0"
Aspex.HidMetadataV2.exe --self-check
if errorlevel 1 goto failed
echo Inspecting Windows HID descriptors. No calculator commands will be sent.
Aspex.HidMetadataV2.exe --no-pause
if errorlevel 1 goto failed
pause
exit /b 0
:failed
echo Inspection did not complete. Read the JSON report or error above.
pause
exit /b 2
