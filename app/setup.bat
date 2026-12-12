@echo off
setlocal
title Reel Studio - first-time setup
set "HERE=%~dp0"
set "UV=%HERE%..\uv.exe"
set "CORE=%LOCALAPPDATA%\Reel Studio\core"
echo.
echo  Reel Studio - first-time setup
echo  ------------------------------
echo  This downloads Python and the libraries Reel Studio needs (about 150 MB).
echo  It only happens once. Speech engines are installed later, from inside the app.
echo.
if not exist "%UV%" (
  echo  Downloading uv, the installer Reel Studio uses - about 20 MB, once...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $z=Join-Path $env:TEMP 'reelstudio-uv.zip'; $d=Join-Path $env:TEMP 'reelstudio-uv'; Invoke-WebRequest 'https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip' -OutFile $z; Expand-Archive $z -DestinationPath $d -Force; Copy-Item (Join-Path $d 'uv.exe') '%UV%'"
)
if not exist "%UV%" (
  echo  Couldn't get uv.exe. Extract the whole zip, or check the internet connection.
  goto fail
)
rem an update only refreshes the libraries; the Python folder is made once (it can't be replaced while
rem anything is still using it)
if not exist "%CORE%\Scripts\python.exe" (
  "%UV%" venv --python 3.12 "%CORE%"
  if errorlevel 1 goto fail
)
"%UV%" pip install --python "%CORE%\Scripts\python.exe" -r "%HERE%requirements-core.txt"
if errorlevel 1 goto fail
copy /y "%HERE%core-version.txt" "%CORE%\reelstudio-core.txt" >nul
echo.
echo  All set. Starting Reel Studio...
timeout /t 2 >nul
exit /b 0
:fail
echo.
echo  Setup didn't finish. Check your internet connection and run Reel Studio.exe again.
echo  (If it keeps failing, send a screenshot of this window.)
pause
exit /b 1
