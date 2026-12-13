@echo off
setlocal
cd /d "%~dp0"
set "ASPEX_METADATA_CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%ASPEX_METADATA_CSC%" set "ASPEX_METADATA_CSC=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe"
if not exist "%ASPEX_METADATA_CSC%" (
  echo The Windows .NET Framework compiler was not found. Use the supplied EXE.
  pause
  exit /b 2
)
if not exist "rebuilt" mkdir "rebuilt"
"%ASPEX_METADATA_CSC%" /nologo /noconfig /target:exe /platform:anycpu /langversion:5 /optimize+ /warnaserror+ /r:System.dll /r:System.Core.dll /r:System.Web.Extensions.dll /main:Aspex.MetadataV2.Program /win32manifest:app.manifest /out:rebuilt\Aspex.HidMetadataV2.exe MetadataV2.cs ValueCaps.cs
if errorlevel 1 goto failed
copy /y Aspex.HidMetadataV2.exe.config rebuilt\Aspex.HidMetadataV2.exe.config >nul
rebuilt\Aspex.HidMetadataV2.exe --self-check
if errorlevel 1 goto failed
echo Built rebuilt\Aspex.HidMetadataV2.exe. This command did not inspect a device.
pause
exit /b 0
:failed
echo Build or offline structure check failed. No device was opened by this script.
pause
exit /b 2
