@echo off
title Shtudio Scout
cd /d "%~dp0"
echo ============================================
echo   Shtudio Scout - starting up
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

rem ---- 2. launch (no packages to install: plain Python) ----
echo.
echo [2/2] Starting Shtudio Scout... it opens in its own window
echo       or a browser tab at http://127.0.0.1:8769 (start with --tab to always use a tab)
echo       Keep this window open while you use it.
echo.
%PY% scout_app.py %*
echo.
echo Shtudio Scout stopped.
pause
