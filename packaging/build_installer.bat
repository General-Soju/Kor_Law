@echo off
setlocal
call "%~dp0build.bat"
if errorlevel 1 exit /b 1
set "BIMON_ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%BIMON_ISCC%" set "BIMON_ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%BIMON_ISCC%" exit /b 2
"%BIMON_ISCC%" "%~dp0BimOn-Law.iss"
exit /b %errorlevel%
