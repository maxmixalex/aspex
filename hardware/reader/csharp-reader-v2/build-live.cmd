@echo off
setlocal
set "reader_live_compiler=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%reader_live_compiler%" set "reader_live_compiler=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe"
if not exist "%reader_live_compiler%" exit /b 2
if not exist "%~dp0ReaderImagePin.cs" exit /b 3
set "reader_framework_refs=%ASPEX_NET452_REFERENCE_DIR%"
if not defined reader_framework_refs set "reader_framework_refs=%ProgramFiles(x86)%\Reference Assemblies\Microsoft\Framework\.NETFramework\v4.5.2"
if not exist "%reader_framework_refs%\mscorlib.dll" (
  echo Install the .NET Framework 4.5.2 targeting pack or set ASPEX_NET452_REFERENCE_DIR.
  exit /b 4
)
"%reader_live_compiler%" /nologo /noconfig /target:exe /platform:anycpu /codepage:65001 /langversion:5 /optimize+ /warnaserror+ /define:READER_IMAGE /nostdlib+ /r:"%reader_framework_refs%\mscorlib.dll" /r:"%reader_framework_refs%\System.dll" /r:"%reader_framework_refs%\System.Core.dll" /r:"%reader_framework_refs%\System.Web.Extensions.dll" /main:Aspex.ReaderV2.LiveProgram /win32manifest:"%~dp0app.manifest" /out:"%~dp0Aspex.ReaderInfo.Candidate.exe" /resource:"%~dp0aspex-nand-reader.bin",Aspex.ReaderV2.Binary /resource:"%~dp0aspex-nand-reader.sb",Aspex.ReaderV2.SB "%~dp0*.cs"
exit /b %errorlevel%
