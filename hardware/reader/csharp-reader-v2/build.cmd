@echo off
setlocal
set "reader_v2_compiler=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%reader_v2_compiler%" set "reader_v2_compiler=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe"
if not exist "%reader_v2_compiler%" exit /b 2
set "reader_v2_meta=%~dp0..\csharp-metadata-v2"
set reader_v2_dependencies="%reader_v2_meta%\MetadataV2.cs" "%reader_v2_meta%\ValueCaps.cs"
if exist "%~dp0MetadataV2.cs" set "reader_v2_dependencies="
set "reader_framework_refs=%ASPEX_NET452_REFERENCE_DIR%"
if not defined reader_framework_refs set "reader_framework_refs=%ProgramFiles(x86)%\Reference Assemblies\Microsoft\Framework\.NETFramework\v4.5.2"
if not exist "%reader_framework_refs%\mscorlib.dll" (
  echo Install the .NET Framework 4.5.2 targeting pack or set ASPEX_NET452_REFERENCE_DIR.
  exit /b 4
)
"%reader_v2_compiler%" /nologo /noconfig /target:exe /platform:anycpu /codepage:65001 /langversion:5 /optimize+ /warnaserror+ /nostdlib+ /r:"%reader_framework_refs%\mscorlib.dll" /r:"%reader_framework_refs%\System.dll" /r:"%reader_framework_refs%\System.Core.dll" /r:"%reader_framework_refs%\System.Web.Extensions.dll" /main:Aspex.ReaderV2.Program /win32manifest:"%~dp0app.manifest" /out:"%~dp0Aspex.ReaderV2.Contracts.exe" "%~dp0*.cs" %reader_v2_dependencies%
exit /b %errorlevel%
