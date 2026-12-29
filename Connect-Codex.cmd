@echo off
setlocal
call "%~dp0HardwareCI.cmd" --register
if errorlevel 1 exit /b 1
pause
