@echo off
rem Launch a practice session. Double-click for the default, or pass arguments:
rem   practice.cmd play compras --level blank
rem   practice.cmd weak
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Spanish Practice is not set up in this folder yet.
  echo Double-click setup_windows.cmd first, then try again.
  echo.
  pause
  exit /b 1
)
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
if "%~1"=="" (
  ".venv\Scripts\python.exe" study.py play vacaciones --level cue
) else (
  ".venv\Scripts\python.exe" study.py %*
)
echo.
pause
