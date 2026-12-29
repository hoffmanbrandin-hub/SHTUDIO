@echo off
rem Shtudio: get the newest code. Double-click this (in B:\Vidgrab).
rem  - If this folder is a git repo with GitHub set up: pulls the newest version.
rem  - Otherwise, if bundle.txt is here (saved from the claude.ai project): writes it in.
rem  Then runs the quick tests (about 10 seconds).
rem The update may replace this very file, so it runs from a copy in %TEMP% (cmd reads .bat files as it goes).
if /i not "%~1"=="--from-copy" (
  copy /y "%~f0" "%TEMP%\vidgrab-update.bat" >nul
  "%TEMP%\vidgrab-update.bat" --from-copy "%~dp0"
  exit /b
)
cd /d "%~2"
title Shtudio update
set "PY="
py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys" >nul 2>nul && set "PY=python"
if not defined PY (
  echo [X] Python not found. Install it from python.org and tick "Add python.exe to PATH".
  pause
  exit /b 1
)
if exist ".git" (
  git remote get-url origin >nul 2>nul && goto pull
)
if exist "bundle.txt" goto bundle
echo Nothing to update from: no GitHub link and no bundle.txt here.
pause
exit /b 0

:pull
echo Getting the newest code from GitHub...
git pull --ff-only
if errorlevel 1 (
  echo [X] git pull failed: files here may have been changed by hand. Tell Claude what it says above.
  pause
  exit /b 1
)
%PY% run_tests.py
goto done

:bundle
echo Writing bundle.txt into this folder...
%PY% apply_bundle.py bundle.txt
if errorlevel 1 (
  echo [!] Something failed: see above.
  pause
  exit /b 1
)

:done
echo.
echo Up to date.
pause
