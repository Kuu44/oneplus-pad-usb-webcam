@echo off
setlocal
cd /d "%~dp0"
set "VIDEOCAM_PY=%~dp0runtime\.venv\Scripts\python.exe"
if exist "%VIDEOCAM_PY%" (
  "%VIDEOCAM_PY%" -m src.videocam --stop
) else (
  echo VideoCam is not installed; no session was stopped.
  exit /b 1
)
set "VIDEOCAM_EXIT=%ERRORLEVEL%"
endlocal & exit /b %VIDEOCAM_EXIT%

