@echo off
setlocal
set "reader_v2_compiler=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%reader_v2_compiler%" set "reader_v2_compiler=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe"
if not exist "%reader_v2_compiler%" exit /b 2
set "reader_v2_meta=%~dp0..\csharp-metadata-v2"
if exist "%~dp0MetadataV2.cs" set "reader_v2_meta=%~dp0"
"%reader_v2_compiler%" /nologo /noconfig /target:exe /platform:anycpu /langversion:5 /optimize+ /warnaserror+ /r:System.dll /r:System.Core.dll /r:System.Web.Extensions.dll /main:Aspex.ReaderV2.Program /win32manifest:"%~dp0app.manifest" /out:"%~dp0Aspex.ReaderV2.Contracts.exe" "%~dp0Protocol.cs" "%~dp0Session.cs" "%~dp0NativeFeatures.cs" "%~dp0Contracts.cs" "%~dp0Program.cs" "%reader_v2_meta%\MetadataV2.cs" "%reader_v2_meta%\ValueCaps.cs"
exit /b %errorlevel%
