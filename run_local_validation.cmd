@echo off
cd /d "%~dp0"
python local_validation.py --copy %*
set "CHAPPY_TEST_EXIT=%ERRORLEVEL%"
echo.
echo Test exit code: %CHAPPY_TEST_EXIT%
pause
exit /b %CHAPPY_TEST_EXIT%
