@echo off
rem Double-click this file to install Spanish Practice on Windows, or to update it
rem after downloading a newer copy of this folder. Running it again is safe.
rem It runs setup_windows.ps1 from this folder. Options: -RunTests -NoShortcuts
setlocal
title Spanish Practice setup
if not exist "%~dp0setup_windows.ps1" goto notextracted
if not exist "%~dp0requirements.lock" goto notextracted

set "PSEXE=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PSEXE%" set "PSEXE=powershell.exe"
rem Started from PowerShell 7, the module path points at PowerShell 7's modules,
rem which Windows PowerShell 5.1 cannot load. Unset, 5.1 uses its own defaults.
set "PSModulePath="
"%PSEXE%" -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup_windows.ps1" %*
set "RC=%ERRORLEVEL%"
if "%RC%"=="0" goto end
echo.
if "%RC%"=="2" goto problems
echo Setup did not finish. The messages above say what went wrong.
echo You can double-click setup_windows.cmd again; running it again is safe.
goto end

:problems
echo Setup finished, but with the problems listed above. The app may still work: try it.
echo You can double-click setup_windows.cmd again; running it again is safe.
goto end

:notextracted
echo This folder is missing files that setup needs.
echo If you opened the downloaded ZIP file directly, extract it first: right-click
echo the ZIP file, choose "Extract All...", then open the extracted folder and
echo double-click setup_windows.cmd there.
set "RC=1"

:end
echo.
if not defined CI pause
exit /b %RC%
