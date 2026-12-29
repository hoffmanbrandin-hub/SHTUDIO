@echo off
title Shtudio
rem Starts Shtudio, Shtudio Sounds and Shtudio Scout together (one window to keep open) and opens the launcher.
rem The private Python environment lives in studio\.venv (the same one studio\start-windows.bat uses).
cd /d "%~dp0studio"
echo ============================================
echo   Shtudio - starting up (with Sounds and Scout)
echo   Folder: %~dp0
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
echo [1/4] Python %PYVER% found.

rem ---- 2. Private environment ---------------------------------------
if not exist ".venv\Scripts\python.exe" (
  echo [2/4] Creating a private Python environment - first run only...
  %PY% -m venv .venv
  if errorlevel 1 (
    echo [X] Could not create the environment. Try reinstalling Python.
    pause
    exit /b 1
  )
) else (
  echo [2/4] Private environment already set up.
)
set "VPY=.venv\Scripts\python.exe"

rem ---- 3. Packages ----------------------------------------------------
rem (only when the package list changes: starting up no longer waits on pip every time)
set PKGS=numpy pillow "opencv-python-headless>=4.8,<5" perfect-freehand fonttools shapely
set "MARK=.venv\packages-v2.txt"
if exist "%MARK%" (
  echo [3/4] Packages already installed. ^(Delete %MARK% to update them.^)
) else (
  echo [3/4] Installing packages. First run downloads ~80 MB, please wait...
  "%VPY%" -m pip install --upgrade pip --disable-pip-version-check >nul 2>nul
  "%VPY%" -m pip install -U --disable-pip-version-check --progress-bar on %PKGS%
  if errorlevel 1 (
    echo [X] Package install failed - check your internet connection and try again.
    pause
    exit /b 1
  )
  echo installed> "%MARK%"
)

rem ---- 4. ffmpeg check + launch ----------------------------------------
where ffmpeg >nul 2>nul
if errorlevel 1 (
  echo.
  echo [!] ffmpeg not found: videos, sounds, rendering and exporting won't work.
  echo     Fix: open PowerShell and run   winget install ffmpeg   then restart this file.
)
echo.
echo [4/4] Starting Shtudio, Shtudio Sounds and Shtudio Scout...
echo       The launcher opens in its own window (Chrome / Edge app mode) or a browser tab
echo       at http://127.0.0.1:8766 (start with --tab to always use a tab).
echo       Keep this window open while you use them. Close it to stop all three.
echo.
"%VPY%" ..\shtudio.py %*
echo.
echo Shtudio stopped.
pause
