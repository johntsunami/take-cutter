@echo off
rem One-click setup for people who downloaded the code (not the installer).
rem Installs everything Take Cutter needs into this folder, then adds a desktop shortcut.
setlocal
cd /d "%~dp0"
title Setting up Take Cutter

where py >nul 2>nul
if errorlevel 1 (
  echo Python is needed for the code version. Installing it now...
  winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements || goto :fail
)
where ffmpeg >nul 2>nul
if errorlevel 1 (
  echo FFmpeg is needed. Installing it now...
  winget install -e --id Gyan.FFmpeg --accept-package-agreements --accept-source-agreements || goto :fail
)

echo.
echo [1/3] Making a private Python space for Take Cutter...
if not exist .venv\Scripts\python.exe ( py -3.12 -m venv .venv || goto :fail )

echo [2/3] Installing what Take Cutter needs (a few minutes)...
.venv\Scripts\python -m pip install --upgrade pip >nul
.venv\Scripts\python -m pip install -r requirements.txt || goto :fail

echo [3/3] Downloading the English listening model (about 480 MB, only once)...
.venv\Scripts\python -c "from faster_whisper import download_model; download_model('small.en', output_dir='models/small.en')" || goto :fail
.venv\Scripts\python tools\make_icon.py >nul

powershell -NoProfile -Command "$d=[Environment]::GetFolderPath('Desktop'); $s=(New-Object -ComObject WScript.Shell).CreateShortcut(\"$d\Take Cutter.lnk\"); $s.TargetPath='%CD%\.venv\Scripts\pythonw.exe'; $s.Arguments='run.py'; $s.WorkingDirectory='%CD%'; $s.IconLocation='%CD%\takecutter\assets\icon.ico,0'; $s.Save()"

echo.
echo All done! Open Take Cutter from the shortcut on your desktop.
pause
exit /b 0

:fail
echo.
echo Setup didn't finish. Check your internet connection and try again.
pause
exit /b 1
