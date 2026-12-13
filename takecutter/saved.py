"""Your work is kept on this computer, so a video you open again comes back as you left it.

For each video there are up to three files in %LOCALAPPDATA%\\TakeCutter\\projects (never next to
your video):
  <id>-listen.json   what the app heard (the words with their times) and where your face is,
                     so opening the video again skips the slow listening
  <id>-edit.json     your edit: kept lines and takes, trims and splits, zooms, word fixes, captions...
  <id>-preview.mp4   the small copy the window plays when it can't show the original (iPhone videos)
The id comes from the video's full path, size and time it was last changed, so a different or
changed file never picks up the wrong edit.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

from . import __version__

LISTEN_VERSION = 1   # raise this when listening changes, so old results are listened to again
KEEP = 40            # videos whose work is kept
KEEP_PREVIEWS = 3    # preview copies are bigger, so fewer of those


def folder() -> Path:
    base = os.environ.get("TAKE_CUTTER_SAVE_DIR")
    if base:
        return Path(base)
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local) / "TakeCutter" / "projects"


def video_id(path: str | Path) -> str:
    p = Path(path).resolve()
    st = p.stat()
    key = f"{str(p).lower()}|{st.st_size}|{int(st.st_mtime)}"
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, path)  # all or nothing: a crash never leaves half a file


def _read(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def load_listen(vid: str, script: str | None) -> dict | None:
    data = _read(folder() / f"{vid}-listen.json")
    if not data or data.get("v") != LISTEN_VERSION or data.get("script", "") != (script or ""):
        return None
    return data


def save_listen(vid: str, script: str | None, words: list, faces: list, extra: dict | None = None) -> None:
    _write(folder() / f"{vid}-listen.json",
           {"v": LISTEN_VERSION, "app": __version__, "script": script or "", "words": words,
            "faces": [list(f) for f in faces], **(extra or {})})


def load_edit(vid: str) -> dict | None:
    return _read(folder() / f"{vid}-edit.json")


def save_edit(vid: str, edit: dict) -> None:
    _write(folder() / f"{vid}-edit.json", {**edit, "saved_at": time.time()})


def preview_path(vid: str) -> Path:
    return folder() / f"{vid}-preview.mp4"


def prefs_file() -> Path:
    return folder().parent / "settings.json"


def load_prefs() -> dict:
    data = _read(prefs_file()) or {}
    return {k: v for k, v in data.items() if isinstance(k, str) and k.startswith("tc-") and isinstance(v, str)}


def save_prefs(prefs: dict) -> None:
    clean = {k: v for k, v in (prefs or {}).items()
             if isinstance(k, str) and k.startswith("tc-") and isinstance(v, str) and len(v) < 20_000}
    _write(prefs_file(), clean)


def tidy() -> None:
    """Keep the work for the most recent videos only (and the preview copies for fewer)."""
    base = folder()
    if not base.is_dir():
        return
    groups: dict[str, list[Path]] = {}
    for f in base.iterdir():
        if f.name.endswith(".tmp") or f.name.endswith(".tmp.mp4"):
            try:
                if time.time() - f.stat().st_mtime > 3600:  # left over from a crash
                    f.unlink()
            except OSError:
                pass
            continue
        vid = f.name.split("-", 1)[0]
        groups.setdefault(vid, []).append(f)

    def latest(files: list[Path]) -> float:
        return max((f.stat().st_mtime for f in files if f.exists()), default=0)

    order = sorted(groups, key=lambda v: latest(groups[v]), reverse=True)
    for rank, vid in enumerate(order):
        for f in groups[vid]:
            gone = rank >= KEEP or (rank >= KEEP_PREVIEWS and f.name.endswith("-preview.mp4"))
            if gone:
                try:
                    f.unlink()
                except OSError:
                    pass
