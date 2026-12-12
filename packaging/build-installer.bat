@echo off
rem Builds dist\Take-Cutter-Setup-<version>.exe. Needs: .venv with requirements + pyinstaller,
rem models\small.en, ffmpeg on PATH, Inno Setup 6.
cd /d "%~dp0.."
set VERSION=%1
if "%VERSION%"=="" set VERSION=0.1.0
.venv\Scripts\python -m PyInstaller --noconfirm --clean --distpath dist --workpath build packaging\TakeCutter.spec || exit /b 1
set ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe
if not exist "%ISCC%" set ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe
"%ISCC%" /Qp /DAppVersion=%VERSION% packaging\installer.iss || exit /b 1
echo Built dist\Take-Cutter-Setup-%VERSION%.exe
