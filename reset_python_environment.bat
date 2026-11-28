@echo off
setlocal
cd /d "%~dp0"

echo ==========================================
echo Chappy Hub Python Environment Reset
echo ==========================================
echo.
echo This deletes ONLY the local .venv folder.
echo Your Chappy Hub data, projects, people and memos are not deleted.
echo.
pause

if exist ".venv" (
    rmdir /s /q ".venv"
)

if exist ".venv" (
    echo.
    echo [ERROR] Could not remove .venv.
    echo Close Python/Chappy Hub windows and try again.
    echo.
    pause
    exit /b 1
)

echo.
echo Reset complete.
echo Now run run.bat.
echo.
pause
