@echo off
setlocal
cd /d "%~dp0"
if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" "%~dp0hub_foundation.py"
) else (
    python "%~dp0hub_foundation.py"
)
if errorlevel 1 pause
