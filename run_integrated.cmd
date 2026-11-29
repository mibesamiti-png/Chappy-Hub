@echo off
cd /d "%~dp0"
python hub_integrated.py
if errorlevel 1 pause
