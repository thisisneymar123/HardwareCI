@echo off
setlocal
chcp 65001 >nul
set "HC_ACTION="
if /i "%~1"=="--check" set "HC_ACTION=--check"
if /i "%~1"=="--register" set "HC_ACTION=--register"
if /i "%~1"=="--config" set "HC_ACTION=--config"
if /i "%~1"=="--no-browser" set "HC_ACTION=--no-browser"
if exist "%~dp0runtime\python.exe" goto portable
if exist "%~dp0scripts\open_workbench.cmd" goto source
echo HardwareCI: extract the full Windows ZIP before launching.
goto failed

:source
call "%~dp0scripts\open_workbench.cmd" %HC_ACTION%
exit /b %errorlevel%

:portable
"%~dp0runtime\python.exe" -I -B -X utf8 -m hardwareci.desktop --portable --root "%~dp0." %HC_ACTION%
if not errorlevel 1 exit /b 0
:failed
pause
exit /b 1
