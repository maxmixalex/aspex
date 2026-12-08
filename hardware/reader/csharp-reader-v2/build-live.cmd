@echo off
setlocal
set "reader_live_compiler=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%reader_live_compiler%" set "reader_live_compiler=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe"
if not exist "%reader_live_compiler%" exit /b 2
if not exist "%~dp0ReaderImagePin.cs" exit /b 3
"%reader_live_compiler%" /nologo /noconfig /target:exe /platform:anycpu /codepage:65001 /langversion:5 /optimize+ /warnaserror+ /define:READER_IMAGE /r:System.dll /r:System.Core.dll /r:System.Web.Extensions.dll /main:Aspex.ReaderV2.LiveProgram /win32manifest:"%~dp0app.manifest" /out:"%~dp0Aspex.ReaderInfo.Candidate.exe" /resource:"%~dp0aspex-nand-reader.bin",Aspex.ReaderV2.Binary /resource:"%~dp0aspex-nand-reader.sb",Aspex.ReaderV2.SB "%~dp0*.cs"
exit /b %errorlevel%
