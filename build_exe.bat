@echo off
REM Builds dist\YouTubePlaylistConverter.exe - a single-file Windows app.
REM If ffmpeg\bin\ffmpeg.exe exists next to this script it is bundled into the exe.
setlocal
cd /d "%~dp0"

where py >nul 2>&1 && (set PY=py -3) || (set PY=python)

if not exist ".venv\Scripts\python.exe" (
    %PY% -m venv .venv || goto :fail
)
set VPY=.venv\Scripts\python.exe
"%VPY%" -m pip install --upgrade pip >nul
"%VPY%" -m pip install -r requirements.txt pyinstaller || goto :fail

set EXTRA=
if exist "ffmpeg\bin\ffmpeg.exe" (
    echo Bundling ffmpeg into the exe...
    set EXTRA=--add-binary "ffmpeg\bin\ffmpeg.exe;ffmpeg\bin"
    if exist "ffmpeg\bin\ffprobe.exe" set EXTRA=%EXTRA% --add-binary "ffmpeg\bin\ffprobe.exe;ffmpeg\bin"
)

"%VPY%" -m PyInstaller --noconfirm --clean --onefile --windowed ^
    --name YouTubePlaylistConverter ^
    --hidden-import yt_dlp ^
    %EXTRA% ^
    launcher.py || goto :fail

echo.
echo Built: dist\YouTubePlaylistConverter.exe
pause
exit /b 0

:fail
echo.
echo Build failed. Install Python 3.9+ from https://www.python.org/downloads/ first.
pause
exit /b 1
