@echo off
rem Builds dist\Take-Cutter-Setup-<version>.exe. Needs: .venv with requirements + pyinstaller,
rem models\small.en, ffmpeg on PATH, Inno Setup 6.
cd /d "%~dp0.."
rem The version comes from takecutter\__init__.py, so the app and its installer always agree.
for /f %%v in ('.venv\Scripts\python -c "import takecutter; print(takecutter.__version__)"') do set VERSION=%%v
if not "%1"=="" if not "%1"=="%VERSION%" (echo Version %1 doesn't match takecutter\__init__.py ^(%VERSION%^). & exit /b 1)
.venv\Scripts\python -m PyInstaller --noconfirm --clean --distpath dist --workpath build packaging\TakeCutter.spec || exit /b 1
set ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe
if not exist "%ISCC%" set ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe
"%ISCC%" /Qp /DAppVersion=%VERSION% packaging\installer.iss || exit /b 1
echo Built dist\Take-Cutter-Setup-%VERSION%.exe
