# Recipe for the packaged app: python -m PyInstaller packaging/TakeCutter.spec (run from the project folder)
import shutil
from pathlib import Path
from PyInstaller.utils.hooks import collect_all

ROOT = Path(SPECPATH).parent
ffmpeg_dir = Path(shutil.which("ffmpeg")).parent

datas = [
    (str(ROOT / "takecutter" / "ui"), "takecutter/ui"),
    (str(ROOT / "takecutter" / "assets"), "takecutter/assets"),
    (str(ROOT / "models" / "small.en"), "models/small.en"),
    (str(ffmpeg_dir / "ffmpeg.exe"), "ffmpeg"),
    (str(ffmpeg_dir / "ffprobe.exe"), "ffmpeg"),
    (str(ffmpeg_dir.parent / "LICENSE"), "ffmpeg"),
]
binaries, hiddenimports = [], ["pystray._win32", "clr"]
for pkg in ("faster_whisper", "ctranslate2", "webview", "clr_loader", "pythonnet", "onnxruntime", "tokenizers"):
    d, b, h = collect_all(pkg)
    datas += d; binaries += b; hiddenimports += h

a = Analysis([str(ROOT / "run.py")], pathex=[str(ROOT)], binaries=binaries, datas=datas,
             hiddenimports=hiddenimports, excludes=["playwright", "pytest", "tkinter", "matplotlib"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Take Cutter", console=False,
          icon=str(ROOT / "takecutter" / "assets" / "icon.ico"))
coll = COLLECT(exe, a.binaries, a.datas, name="Take Cutter")
