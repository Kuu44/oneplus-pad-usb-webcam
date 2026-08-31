@echo off
setlocal
cd /d "%~dp0"
call "%~dp0VideoCam.cmd" --check-virtualcam
set "VIDEOCAM_EXIT=%ERRORLEVEL%"
endlocal & exit /b %VIDEOCAM_EXIT%

