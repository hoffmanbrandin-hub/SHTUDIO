@echo off
rem Shtudio Sort: your Deadlock clips into one folder per hero. Drag a folder onto this file to sort that one.
cd /d "%~dp0"
set PY=..\studio\.venv\Scripts\python.exe
if not exist "%PY%" set PY=python
"%PY%" clipsort.py %*
echo.
pause
