@echo off
setlocal
chcp 65001 >nul
set "HC_ACTION="
if /i "%~1"=="--check" set "HC_ACTION=--check"
if /i "%~1"=="--register" set "HC_ACTION=--register"
if /i "%~1"=="--config" set "HC_ACTION=--config"
if /i "%~1"=="--no-browser" set "HC_ACTION=--no-browser"
py -3 -I -c "import sys; sys.exit(sys.version_info[:2] < (3, 11))" >nul 2>&1
if not errorlevel 1 goto py
python -I -c "import sys; sys.exit(sys.version_info[:2] < (3, 11))" >nul 2>&1
if not errorlevel 1 goto python
echo Python 3.11+ not found. Download the standalone Windows ZIP:
echo https://github.com/thisisneymar123/HardwareCI/releases/latest
goto failed
:py
py -3 -I -X utf8 "%~dp0launch_source.py" %HC_ACTION%
goto finished
:python
python -I -X utf8 "%~dp0launch_source.py" %HC_ACTION%
:finished
if not errorlevel 1 exit /b 0
:failed
pause
exit /b 1
