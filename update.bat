@echo off
setlocal EnableExtensions
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Please start Chappy Hub with run.bat once before updating.
    pause
    exit /b 1
)
echo Close all Chappy Hub windows before applying an update.
".venv\Scripts\python.exe" hub_launch.py update
set "RC=%ERRORLEVEL%"
pause
exit /b %RC%
