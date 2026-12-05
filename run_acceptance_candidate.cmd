@echo off
setlocal
cd /d "%~dp0"
python hub_integrated.py --isolated-acceptance
if errorlevel 1 pause
