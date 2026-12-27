@echo off
setlocal
cd /d "%~dp0.."
set "PYTHONUTF8=1"
set "HC_PYTHON=python"
if exist ".venv\Scripts\python.exe" set "HC_PYTHON=.venv\Scripts\python.exe"
"%HC_PYTHON%" -m hardwareci ui --port 0 --open
if errorlevel 1 (
    echo HardwareCI did not start. Check Python 3.11+ and run: python -m pip install -e .
    pause
    exit /b 1
)
