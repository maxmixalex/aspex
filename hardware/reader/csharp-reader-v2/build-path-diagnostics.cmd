@echo off
setlocal
set "aspex_path_compiler=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%aspex_path_compiler%" set "aspex_path_compiler=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe"
if not exist "%aspex_path_compiler%" exit /b 2
"%aspex_path_compiler%" /nologo /noconfig /target:exe /platform:anycpu /codepage:65001 /langversion:5 /optimize+ /warnaserror+ /r:System.dll /r:System.Core.dll /r:System.Web.Extensions.dll /main:Aspex.ReaderV2.UsbPathDiagnostics /win32manifest:"%~dp0app.manifest" /out:"%~dp0Aspex.UsbPathDiagnostics.exe" "%~dp0MetadataV2.cs" "%~dp0ValueCaps.cs" "%~dp0DevicePath.cs" "%~dp0DevicePathContracts.cs" "%~dp0DescriptorLog.cs" "%~dp0WorkerSupervisor.cs" "%~dp0UsbPathDiagnostics.cs" "%~dp0UsbPathDiagnosticContracts.cs"
exit /b %errorlevel%
