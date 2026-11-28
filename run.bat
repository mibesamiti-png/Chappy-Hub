@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"

set "LOG=%~dp0startup_log.txt"
set "VENV=%~dp0.venv"
set "VENV_PY=%VENV%\Scripts\python.exe"

> "%LOG%" echo Chappy Hub startup log
>>"%LOG%" echo Directory: %CD%
>>"%LOG%" echo Date: %DATE% %TIME%
>>"%LOG%" echo.

echo ==========================================
echo Chappy Hub
if exist "%~dp0hub_version.txt" type "%~dp0hub_version.txt"
echo ==========================================
echo.

if not exist "%~dp0main.py" (
    echo [ERROR] main.py was not found.
    echo Please extract the entire ZIP first.
    >>"%LOG%" echo ERROR: main.py not found.
    pause
    exit /b 1
)

if not exist "%~dp0requirements.txt" (
    echo [ERROR] requirements.txt was not found.
    echo Please extract the entire ZIP first.
    >>"%LOG%" echo ERROR: requirements.txt not found.
    pause
    exit /b 1
)

REM ============================================================
REM Locate system Python
REM ============================================================
set "SYS_PY="

where py >nul 2>&1
if !errorlevel! equ 0 (
    set "SYS_PY=py -3"
) else (
    where python >nul 2>&1
    if !errorlevel! equ 0 (
        set "SYS_PY=python"
    )
)

if "%SYS_PY%"=="" (
    echo [ERROR] Python 3 was not found.
    >>"%LOG%" echo ERROR: Python not found.
    pause
    exit /b 1
)

REM ============================================================
REM Create venv if missing
REM ============================================================
if not exist "%VENV_PY%" (
    %SYS_PY% "%~dp0hub_update.py" disk
    call :create_venv
    if errorlevel 1 exit /b 1
)

REM ============================================================
REM Check venv Python
REM ============================================================
echo [1/5] Python:
"%VENV_PY%" --version
"%VENV_PY%" --version >>"%LOG%" 2>&1

if errorlevel 1 (
    echo [WARN] Existing virtual environment is broken.
    >>"%LOG%" echo WARN: venv python failed.
    call :rebuild_venv
    if errorlevel 1 exit /b 1
)

REM ============================================================
REM Check / repair pip
REM ============================================================
echo [2/5] Checking pip...
"%VENV_PY%" -m pip --version >>"%LOG%" 2>&1

if errorlevel 1 (
    echo [WARN] pip is damaged. Repairing with ensurepip...
    >>"%LOG%" echo WARN: pip check failed. Running ensurepip.

    "%VENV_PY%" -m ensurepip --upgrade --default-pip >>"%LOG%" 2>&1
    "%VENV_PY%" -m pip --version >>"%LOG%" 2>&1

    if errorlevel 1 (
        echo [WARN] pip repair failed. Rebuilding .venv...
        >>"%LOG%" echo WARN: ensurepip repair failed. Rebuilding venv.
        call :rebuild_venv
        if errorlevel 1 exit /b 1

        "%VENV_PY%" -m pip --version >>"%LOG%" 2>&1
        if errorlevel 1 (
            echo [ERROR] pip is still unavailable after rebuilding.
            >>"%LOG%" echo ERROR: pip unavailable after rebuild.
            echo Please send startup_log.txt to ChatGPT.
            pause
            exit /b 1
        )
    )
)

REM ============================================================
REM Check PySide6
REM ============================================================
echo [3/5] Checking PySide6...
"%VENV_PY%" -c "import PySide6; print(PySide6.__version__)" >>"%LOG%" 2>&1

if errorlevel 1 (
    "%VENV_PY%" "%~dp0hub_update.py" disk
    echo PySide6 is not installed yet.
    echo [4/5] Installing required libraries...
    echo This can take a few minutes on the first run.
    >>"%LOG%" echo Installing requirements...

    REM Intentionally DO NOT upgrade pip here.
    REM We use the working pip supplied by ensurepip/venv.
    "%VENV_PY%" -m pip install -r "%~dp0requirements.txt" >>"%LOG%" 2>&1

    if errorlevel 1 (
        echo.
        echo ==========================================
        echo [ERROR] Library installation failed.
        echo ==========================================
        echo See startup_log.txt
        >>"%LOG%" echo ERROR: requirements installation failed.
        pause
        exit /b 1
    )

    "%VENV_PY%" -c "import PySide6; print(PySide6.__version__)" >>"%LOG%" 2>&1
    if errorlevel 1 (
        echo [ERROR] PySide6 installation verification failed.
        >>"%LOG%" echo ERROR: PySide6 import failed after installation.
        pause
        exit /b 1
    )
) else (
    echo [4/5] PySide6 is ready.
)

REM ============================================================
REM Qt WebEngine probe + Launch
REM ============================================================
echo [5/5] Checking Qt WebEngine resources...
>>"%LOG%" echo.
>>"%LOG%" echo --- Qt WebEngine probe ---
"%VENV_PY%" "%~dp0webengine_probe.py" >>"%LOG%" 2>&1
>>"%LOG%" echo --- End probe ---
>>"%LOG%" echo.

set "CHAPPY_HUB_RESTART_SUPPORTED=1"
set "FORCE_UPDATE=0"
:launch_app
echo Checking updates and starting Chappy Hub...
echo Starting Chappy Hub...
echo.
>>"%LOG%" echo Launching through hub_launch.py...

if "!FORCE_UPDATE!"=="1" (
    "%VENV_PY%" "%~dp0hub_launch.py" launch --force-update >>"%LOG%" 2>&1
) else if /I "%~1"=="--offline" (
    "%VENV_PY%" "%~dp0hub_launch.py" launch --offline >>"%LOG%" 2>&1
) else (
    "%VENV_PY%" "%~dp0hub_launch.py" launch >>"%LOG%" 2>&1
)
set "APP_EXIT=!errorlevel!"
if "!APP_EXIT!"=="42" (
    set "FORCE_UPDATE=1"
    goto :launch_app
)

if not "!APP_EXIT!"=="0" (
    echo.
    echo ==========================================
    echo [ERROR] Chappy Hub exited with code !APP_EXIT!
    echo ==========================================
    echo Please send startup_log.txt to ChatGPT.
    echo.
    >>"%LOG%" echo Application exit code: !APP_EXIT!
    pause
    exit /b !APP_EXIT!
)

exit /b 0


:create_venv
echo Creating local Python environment...
>>"%LOG%" echo Creating venv...
%SYS_PY% -m venv "%VENV%" >>"%LOG%" 2>&1

if not exist "%VENV_PY%" (
    echo [ERROR] Could not create .venv
    >>"%LOG%" echo ERROR: venv creation failed.
    pause
    exit /b 1
)

REM Explicitly bootstrap pip once.
"%VENV_PY%" -m ensurepip --upgrade --default-pip >>"%LOG%" 2>&1
exit /b 0


:rebuild_venv
echo.
echo Rebuilding the local Python environment...
>>"%LOG%" echo Removing broken venv...

if exist "%VENV%" (
    rmdir /s /q "%VENV%" >>"%LOG%" 2>&1
)

if exist "%VENV%" (
    echo [ERROR] Could not remove the broken .venv folder.
    echo Close any Python/Chappy Hub windows and try again.
    >>"%LOG%" echo ERROR: could not remove venv.
    pause
    exit /b 1
)

call :create_venv
exit /b !errorlevel!
