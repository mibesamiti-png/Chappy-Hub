@echo off
cd /d "%~dp0"
echo Chappy Hub v0.07.0 diagnostic launcher
echo.
call "%~dp0run.bat"
echo.
echo ==========================================
echo Diagnostic launcher finished.
echo If Chappy Hub did not open, send:
echo   startup_log.txt
echo to ChatGPT.
echo ==========================================
echo.
pause
