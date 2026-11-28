@echo off
cd /d "%~dp0"
echo Chappy Hub setup will be handled automatically by run.bat.
echo.
echo You can normally just run:
echo   run.bat
echo.
echo Press any key to start run.bat now.
pause >nul
call "%~dp0run.bat"
