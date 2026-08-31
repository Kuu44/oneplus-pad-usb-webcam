@echo off
setlocal
cd /d "%~dp0"
set "VIDEOCAM_PY=%~dp0runtime\.venv\Scripts\python.exe"
if not exist "%VIDEOCAM_PY%" (
  echo VideoCam is not installed. Run Install.cmd first.
  endlocal & exit /b 1
)
"%VIDEOCAM_PY%" -m src.videocam %*
set "VIDEOCAM_EXIT=%ERRORLEVEL%"
endlocal & exit /b %VIDEOCAM_EXIT%

