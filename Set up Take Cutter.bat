@echo off
rem One-click setup for people who downloaded the CODE (most people should use the installer instead:
rem see the Releases page). Installs everything Take Cutter needs into this folder and adds a desktop shortcut.
setlocal
cd /d "%~dp0"
title Setting up Take Cutter

rem --- Python 3.12 (only for this code version; the installer doesn't need it) ---
set PY=
py -3.12 -c "" >nul 2>nul && set PY=py -3.12
if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set PY="%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined PY (
  echo Installing Python 3.12...
  winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
  if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set PY="%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
)
if not defined PY goto :fail

rem --- FFmpeg, copied into this folder so the app always finds it ---
if not exist ffmpeg\ffmpeg.exe (
  echo Getting FFmpeg, the video tool...
  where ffmpeg >nul 2>nul || winget install -e --id Gyan.FFmpeg --accept-package-agreements --accept-source-agreements
  mkdir ffmpeg 2>nul
  for /f "delims=" %%F in ('where ffmpeg 2^>nul') do if not exist ffmpeg\ffmpeg.exe copy /y "%%~dpF\ffmpeg.exe" ffmpeg\ >nul & copy /y "%%~dpF\ffprobe.exe" ffmpeg\ >nul
  if not exist ffmpeg\ffmpeg.exe for /r "%LOCALAPPDATA%\Microsoft\WinGet\Packages" %%F in (ffmpeg.exe) do if not exist ffmpeg\ffmpeg.exe copy /y "%%~dpF\ffmpeg.exe" ffmpeg\ >nul & copy /y "%%~dpF\ffprobe.exe" ffmpeg\ >nul
)
if not exist ffmpeg\ffmpeg.exe goto :fail

echo.
echo [1/3] Making a private Python space for Take Cutter...
if not exist .venv\Scripts\python.exe ( %PY% -m venv .venv || goto :fail )

echo [2/3] Installing what Take Cutter needs (a few minutes)...
.venv\Scripts\python -m pip install --upgrade pip >nul
.venv\Scripts\python -m pip install -r requirements.txt || goto :fail

echo [3/3] Downloading the English listening model (about 480 MB, only once)...
if not exist models\small.en\model.bin (
  .venv\Scripts\python -c "from faster_whisper import download_model; download_model('small.en', output_dir='models/small.en')" || goto :fail
)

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
