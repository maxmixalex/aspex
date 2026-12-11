@echo off
setlocal
set "aspex_path_compiler=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%aspex_path_compiler%" set "aspex_path_compiler=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe"
if not exist "%aspex_path_compiler%" exit /b 2
set "reader_framework_refs=%ASPEX_NET452_REFERENCE_DIR%"
if not defined reader_framework_refs set "reader_framework_refs=%ProgramFiles(x86)%\Reference Assemblies\Microsoft\Framework\.NETFramework\v4.5.2"
if not exist "%reader_framework_refs%\mscorlib.dll" (
  echo Install the .NET Framework 4.5.2 targeting pack or set ASPEX_NET452_REFERENCE_DIR.
  exit /b 4
)
"%aspex_path_compiler%" /nologo /noconfig /target:exe /platform:anycpu /codepage:65001 /langversion:5 /optimize+ /warnaserror+ /nostdlib+ /r:"%reader_framework_refs%\mscorlib.dll" /r:"%reader_framework_refs%\System.dll" /r:"%reader_framework_refs%\System.Core.dll" /r:"%reader_framework_refs%\System.Web.Extensions.dll" /main:Aspex.ReaderV2.UsbPathDiagnostics /win32manifest:"%~dp0app.manifest" /out:"%~dp0Aspex.UsbPathDiagnostics.exe" "%~dp0MetadataV2.cs" "%~dp0ValueCaps.cs" "%~dp0FrameworkTarget.cs" "%~dp0DevicePath.cs" "%~dp0DevicePathContracts.cs" "%~dp0DescriptorLog.cs" "%~dp0WorkerSupervisor.cs" "%~dp0UsbPathDiagnostics.cs" "%~dp0UsbPathDiagnosticContracts.cs"
exit /b %errorlevel%
