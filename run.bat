@echo off
REM Sets up a local virtual environment on first run, then launches the app.
setlocal
cd /d "%~dp0"

where py >nul 2>&1 && (set PY=py -3) || (set PY=python)

if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment...
    %PY% -m venv .venv || goto :fail
    ".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
    echo Installing dependencies...
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :fail
)

start "" ".venv\Scripts\pythonw.exe" -m ytpl
exit /b 0

:fail
echo.
echo Setup failed. Install Python 3.9+ from https://www.python.org/downloads/
echo and make sure "Add python.exe to PATH" is ticked.
pause
exit /b 1
