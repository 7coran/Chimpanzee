@echo off
title Reel Studio - troubleshoot
set "PY=%LOCALAPPDATA%\Reel Studio\core\Scripts\python.exe"
if not exist "%PY%" (
  echo Reel Studio has not been set up yet. Run Reel Studio.exe first.
  pause
  exit /b 1
)
echo Starting Reel Studio with this console open so any errors show here...
"%PY%" "%~dp0app\run.pyw"
echo.
echo Reel Studio closed (exit code %errorlevel%).
pause
