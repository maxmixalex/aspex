@echo off
setlocal
set "fixed_compiler=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%fixed_compiler%" set "fixed_compiler=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe"
if not exist "%fixed_compiler%" exit /b 2
set "fixed_refs=%ASPEX_NET452_REFERENCE_DIR%"
if not defined fixed_refs set "fixed_refs=%ProgramFiles(x86)%\Reference Assemblies\Microsoft\Framework\.NETFramework\v4.5.2"
if not exist "%fixed_refs%\mscorlib.dll" exit /b 3
"%fixed_compiler%" /nologo /noconfig /target:exe /platform:anycpu /codepage:65001 /langversion:5 /optimize+ /warnaserror+ /nostdlib+ /r:"%fixed_refs%\mscorlib.dll" /r:"%fixed_refs%\System.dll" /r:"%fixed_refs%\System.Core.dll" /r:"%fixed_refs%\System.Web.Extensions.dll" /main:Aspex.FixedUpdater.FixedUpdaterProgram /win32manifest:"%~dp0app.manifest" /out:"%~dp0Aspex.FixedUpdater.Candidate.exe" "%~dp0*.cs"
if errorlevel 1 exit /b %errorlevel%
exit /b %errorlevel%
