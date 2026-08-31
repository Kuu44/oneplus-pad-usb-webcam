@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Install-VideoCam.ps1" %*
set "VIDEOCAM_EXIT=%ERRORLEVEL%"
endlocal & exit /b %VIDEOCAM_EXIT%

