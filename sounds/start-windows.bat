@echo off
title Shtudio Sounds
cd /d "%~dp0"
echo ============================================
echo   Shtudio Sounds - starting up
echo   Folder: %CD%
echo ============================================
echo.

rem ---- 1. Find Python ----------------------------------------------
set "PY="
py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
if not defined PY (
  python -c "import sys" >nul 2>nul && set "PY=python"
)
if not defined PY (
  echo [X] Python was not found.
  echo     Install it from https://www.python.org/downloads/
  echo     IMPORTANT: tick "Add python.exe to PATH" on the first installer screen.
  echo     Then double-click this file again.
  echo.
  pause
  exit /b 1
)
for /f "delims=" %%v in ('%PY% -c "import sys;print(sys.version.split()[0])"') do set "PYVER=%%v"
echo [1/2] Python %PYVER% found.

rem ---- 2. ffmpeg check + launch (no packages to install: plain Python) ----
where ffmpeg >nul 2>nul
if errorlevel 1 (
  echo.
  echo [!] ffmpeg not found: sounds can't be read or shown as waveforms.
  echo     Fix: open PowerShell and run   winget install ffmpeg   then restart this file.
)
echo.
echo [2/2] Starting Shtudio Sounds... it opens in its own window
echo       or a browser tab at http://127.0.0.1:8768 (start with --tab to always use a tab)
echo       Keep this window open while you use it.
echo.
%PY% sounds_app.py %*
echo.
echo Shtudio Sounds stopped.
pause
