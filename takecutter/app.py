"""The Take Cutter window."""
from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import tempfile
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import webview
from webview.dom import DOMEventHandler

from . import export as exporter
from . import __version__, captions, looks, saved, update
from .media import app_root, make_preview, probe, write_preview_wav
from .project import Project

UI = app_root() / "takecutter" / "ui"
ASSETS = app_root() / "takecutter" / "assets"
VIDEO_TYPES = {".mp4", ".mov", ".m4v"}
TOKEN = secrets.token_urlsafe(16)  # only this window can fetch the video from the little local server


class State:
    project: Project | None = None
    preview_wav: Path | None = None
    last_export: Path | None = None
    current: Path | None = None        # the video being worked on
    preview: Path | None = None        # small copy for the window, if the original won't play there
    preview_started = False
    busy = False
    update_info: dict | None = None    # the newer version GitHub offered, if any
    update_stop = threading.Event()


state = State()
window: webview.Window | None = None
test_events: list | None = None  # only used by the automatic screen test (no real window)


def js(fn: str, *args) -> None:
    if window:
        window.evaluate_js(f"TC.{fn}(" + ",".join(json.dumps(a) for a in args) + ")")
    elif test_events is not None:
        test_events.append([fn, list(args)])


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep quiet
        pass

    def do_GET(self):
        prefix = f"/{TOKEN}/"
        if not self.path.startswith(prefix):
            return self.send_error(404)
        name = self.path[len(prefix):].split("?")[0] or "index.html"
        if name == "video" and state.current:
            return self._send_file(state.current, "video/mp4")
        if name == "preview.mp4" and state.preview:
            return self._send_file(state.preview, "video/mp4")
        if name == "audio.wav" and state.preview_wav:
            return self._send_file(state.preview_wav, "audio/wav")
        if name.startswith("fonts/"):  # the caption fonts (only .ttf files from that one folder)
            fonts = {p.name: p for p in (UI / "fonts").glob("*.ttf")}
            if name[6:] in fonts:
                return self._send_file(fonts[name[6:]], "font/ttf")
            return self.send_error(404)
        files = {p.name: p for p in UI.iterdir() if p.is_file()}
        if name in files:
            kind = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}.get(files[name].suffix)
            return self._send_file(files[name], (kind or "application/octet-stream") + "; charset=utf-8")
        if name == "events" and test_events is not None:
            events = test_events[:]
            del test_events[: len(events)]
            return self._send_json(events)
        self.send_error(404)

    def do_POST(self):
        # the automatic screen test calls the same functions the window does
        prefix = f"/{TOKEN}/api/"
        if test_events is None or not self.path.startswith(prefix):
            return self.send_error(404)
        args = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"[]")
        self._send_json(getattr(Api(), self.path[len(prefix):])(*args))

    def _send_json(self, value):
        body = json.dumps(value).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path, kind: str):
        size = path.stat().st_size
        start, end = 0, size - 1
        rng = self.headers.get("Range")
        if rng and rng.startswith("bytes="):
            a, _, b = rng[6:].split(",")[0].partition("-")
            start = int(a) if a else max(0, size - int(b))
            end = int(b) if a and b else size - 1
            end = min(end, size - 1)
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            with open(path, "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = f.read(min(1 << 20, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (ConnectionError, OSError):
            pass  # the player stopped reading; that's normal when seeking


def friendly(err: Exception) -> str:
    traceback.print_exc()
    return str(err) if isinstance(err, RuntimeError) else f"Something went wrong: {err}"


class Api:
    def pick_file(self):
        result = window.create_file_dialog(
            webview.FileDialog.OPEN, allow_multiple=False,
            file_types=("Videos (*.mp4;*.mov;*.m4v)", "All files (*.*)"))
        return result[0] if result else None

    def start(self, path: str, script: str = ""):
        if state.busy:
            return
        if Path(path).suffix.lower() not in VIDEO_TYPES:
            js("error", "Please choose an .mp4 or .mov video.")
            return
        state.busy = True
        state.current, state.preview, state.preview_started = Path(path), None, False

        def work():
            try:
                project = Project(path)
                project.analyse(script or None, lambda msg, frac: js("progress", msg, frac))
                wav = Path(tempfile.gettempdir()) / f"takecutter-preview-{os.getpid()}.wav"
                write_preview_wav(project.audio, wav)
                project.audio = None  # free memory; the loudness map is enough from here on
                state.project, state.preview_wav = project, wav
                js("loaded", project.to_json())
            except Exception as e:  # noqa: BLE001
                js("error", friendly(e))
            finally:
                state.busy = False

        threading.Thread(target=work, daemon=True).start()

    def make_preview(self):
        """The window can't show this video (e.g. iPhone HEVC): make a small copy just for previewing."""
        if state.preview_started or not state.current:
            return
        state.preview_started = True
        source = state.current

        def work():
            try:
                # kept with your saved work, so opening the video again doesn't make it again
                target = saved.preview_path(saved.video_id(source))
                if not (target.is_file() and target.stat().st_size > 0):
                    target.parent.mkdir(parents=True, exist_ok=True)
                    part = target.with_name(target.stem + ".tmp.mp4")
                    make_preview(source, probe(source), part, lambda f: js("previewProgress", f))
                    os.replace(part, target)
                if state.current == source:
                    state.preview = target
                    js("previewReady")
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                js("previewFailed", str(e))

        threading.Thread(target=work, daemon=True).start()

    def load_prefs(self):
        """Your preferences (timeline size, video size, usual caption style...), kept in a file."""
        try:
            return saved.load_prefs()
        except OSError:
            return {}

    def save_prefs(self, prefs: dict):
        try:
            saved.save_prefs(prefs)
            return True
        except OSError:
            return False

    def save_edit(self, edit: dict):
        """Keep your edit on this computer (called a second after each change)."""
        if state.project and state.project.id and edit.get("id") == state.project.id:
            try:
                saved.save_edit(state.project.id, edit)
                return True
            except OSError:
                traceback.print_exc()
        return False

    def plan(self, selection: dict, gap: float, options: dict | None = None):
        options = options or {}
        pieces = state.project.pieces(selection, float(gap), options.get("edits"), options.get("looks"))
        return {"pieces": pieces, "total": sum(p["end"] - p["start"] for p in pieces)}

    def voice_gain(self, selection: dict, gap: float, options: dict | None = None):
        try:
            return {"gain": state.project.voice_gain(selection, float(gap), options)}
        except Exception as err:  # noqa: BLE001
            return {"error": friendly(err)}

    def captions(self, selection: dict, gap: float, options: dict | None = None):
        return state.project.captions(selection, float(gap), options)

    def caption_setup(self):
        return {"fonts": {k: f"fonts/{v[0]}" for k, v in captions.FONTS.items()}, "metrics": captions.font_metrics(),
                "styles": captions.STYLES}

    def looks(self):
        return looks.labels()

    def mix_looks(self, durations: list, seed: int = 0, faces: list | None = None, matched: bool = False):
        return looks.mix([float(d) for d in durations], int(seed), [bool(f) for f in faces] if faces else None,
                         two=bool(matched))

    def take_range(self, line: int, take: int, gap: float):
        return state.project.take_range(int(line), int(take), float(gap))

    def export(self, selection: dict, gap: float, options: dict | None = None):
        if state.busy or not state.project:
            return
        state.busy = True

        def work():
            try:
                out = state.project.export(selection, float(gap), options or {},
                                           lambda frac: js("exportProgress", frac))
                state.last_export = out
                extra = out.with_name(f"{out.stem} (upright){out.suffix}")
                js("exported", str(out), str(extra) if (options or {}).get("upright") and extra.exists() else "")
            except Exception as e:  # noqa: BLE001
                js("error", friendly(e))
            finally:
                state.busy = False

        threading.Thread(target=work, daemon=True).start()

    def show_in_folder(self, path: str):
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])

    def open_file(self, path: str):
        os.startfile(os.path.normpath(path))  # noqa: S606 - opens the user's own exported video

    # ---- updates ----
    def about(self):
        return {"version": __version__}

    def check_update(self):
        """Ask GitHub for the newest version (only the version list is fetched)."""
        try:
            info = update.check()
        except Exception:  # noqa: BLE001 - no internet, GitHub busy, ...
            return {"current": __version__, "error": True}
        state.update_info = info if info.get("newer") else None
        return {k: info.get(k) for k in ("current", "latest", "newer", "size")}

    def update_now(self):
        info = state.update_info
        if not info or state.busy:
            return False
        state.busy = True
        state.update_stop.clear()

        def work():
            try:
                path = update.download(info, lambda got, size: js("updateProgress", got, size), state.update_stop)
                if not update.can_install():  # the developer copy: checked, but it can't replace itself
                    js("updateDownloaded", str(path))
                    return
                try:
                    update.install(path)
                except Exception:  # noqa: BLE001
                    js("updateFailed", "The update was downloaded but couldn't be started. "
                                       "Use Download it myself to install it by hand.")
                    return
                js("updateInstalling")
                threading.Timer(1.5, lambda: window and window.destroy()).start()
            except update.Cancelled:
                js("updateCancelled")
            except Exception as e:  # noqa: BLE001
                js("updateFailed", str(e) if isinstance(e, RuntimeError) else
                   "The update couldn't be downloaded. Check your internet and try again.")
            finally:
                state.busy = False

        threading.Thread(target=work, daemon=True).start()
        return True

    def cancel_update(self):
        state.update_stop.set()

    def open_update_page(self):
        page = (state.update_info or {}).get("page") or update.RELEASES_PAGE
        if not page.startswith(update.RELEASES_PAGE):
            page = update.RELEASES_PAGE
        os.startfile(page)  # noqa: S606 - this app's own GitHub releases page


def set_window_icon(win: webview.Window) -> None:
    """Show the scissors in the window's corner and on the taskbar (the packaged app gets it anyway)."""
    try:
        import clr  # noqa: F401  (part of the window library on Windows)
        from System import Action
        from System.Drawing import Icon
        form = win.native
        form.Invoke(Action(lambda: setattr(form, "Icon", Icon(str(ASSETS / "icon.ico")))))
    except Exception:  # noqa: BLE001 - only cosmetic
        pass


# ---------- the little icon by the clock (system tray) ----------
def bring_to_front():
    if window:
        window.restore()
        window.show()
        window.on_top = True
        window.on_top = False


def start_tray():
    try:
        import pystray
        from PIL import Image
    except ImportError:
        return None

    def open_video(icon, item):
        bring_to_front()
        path = Api().pick_file()
        if path:
            js("fileChosen", path)

    def show_last(icon, item):
        if state.last_export and state.last_export.exists():
            Api().show_in_folder(str(state.last_export))

    def quit_app(icon, item):
        icon.stop()
        if window:
            window.destroy()

    menu = pystray.Menu(
        pystray.MenuItem("Show Take Cutter", lambda icon, item: bring_to_front(), default=True),
        pystray.MenuItem("Open a video…", open_video),
        pystray.MenuItem("Show my last finished video", show_last,
                         enabled=lambda item: bool(state.last_export and state.last_export.exists())),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit Take Cutter", quit_app),
    )
    icon = pystray.Icon("TakeCutter", Image.open(ASSETS / "tray.png"), "Take Cutter", menu)
    icon.run_detached()
    return icon


def on_loaded(win: webview.Window):
    def on_drop(e):
        files = e.get("dataTransfer", {}).get("files", [])
        path = files[0].get("pywebviewFullPath") if files else None
        if path:
            js("fileChosen", path)
        else:
            js("error", "That didn't look like a video file. Try the Choose a video button instead.")

    set_window_icon(win)

    def look_for_update():  # quietly, once per start; nothing happens unless you click Update
        update.tidy()
        try:
            saved.tidy()   # keep the saved work of recent videos only
        except OSError:
            pass
        found = Api().check_update()
        if found.get("newer"):
            js("updateReady", found)

    threading.Thread(target=look_for_update, daemon=True).start()
    doc = win.dom.document
    doc.events.dragenter += DOMEventHandler(lambda e: None, True, True)
    doc.events.dragover += DOMEventHandler(lambda e: None, True, True, debounce=500)
    doc.events.drop += DOMEventHandler(on_drop, True, True)
    if len(sys.argv) > 1 and Path(sys.argv[1]).is_file():  # "Open with Take Cutter"
        js("fileChosen", str(Path(sys.argv[1]).resolve()))


def serve() -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/{TOKEN}/"


def serve_for_test() -> str:
    """Serve the screen to an ordinary browser, for the automatic screen test."""
    global test_events
    test_events = []
    return serve()[1] + "?test"


def self_check(video: str, report: str) -> None:
    """Hidden check for the packaged app: listen to a video and export it, no window.
    "Take Cutter.exe" --self-check <video> <report.json>"""
    import json
    import time
    t0 = time.time()
    os.environ["TAKE_CUTTER_SAVE_DIR"] = tempfile.mkdtemp(prefix="takecutter-check-")  # not your real saved work
    try:
        project = Project(video)
        project.analyse()
        again = Project(video)   # opening it again uses what was heard the first time
        again.analyse()
        reopened = again.reopened and [l.takes[l.chosen].text for l in again.lines] == \
            [l.takes[l.chosen].text for l in project.lines]
        sel = project.default_selection()
        base = project.pieces(sel, 0.06)
        # aim at the middle if no face is seen, so every look really gets drawn
        mix = looks.mix([p["end"] - p["start"] for p in base], 0)
        clip_looks = {p["key"]: {"look": n, "face": [0.5, 0.4]} for p, n in zip(base, mix)}
        options = {"looks": clip_looks, "voice": True, "upright": True,
                   "captions": {"on": True, "style": "pop", "font": "Anton"}}
        out = project.export(sel, 0.06, options, target=Path(report).with_suffix(".mp4"))
        upright = out.with_name(f"{out.stem} (upright){out.suffix}")
        result = {"ok": True, "lines": [l["takes"][l["chosen"]]["text"] if l["chosen"] is not None else None
                                        for l in project.to_json()["lines"]],
                  "export": str(out), "upright": str(upright) if upright.exists() else None,
                  "srt": out.with_suffix(".srt").exists(), "faces_found": len(project.faces),
                  "fonts": sorted(captions.font_metrics()), "looks": mix, "reopened_from_save": reopened,
                  "seconds": round(time.time() - t0, 1)}
    except Exception:  # noqa: BLE001
        result = {"ok": False, "error": traceback.format_exc()}
    Path(report).write_text(json.dumps(result, indent=1), encoding="utf-8")


def main():
    global window
    if len(sys.argv) == 4 and sys.argv[1] == "--self-check":
        return self_check(sys.argv[2], sys.argv[3])
    if os.name == "nt":  # group the taskbar button under Take Cutter, not Python
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("TakeCutter.App")
    server, url = serve()
    window = webview.create_window("Take Cutter", url, js_api=Api(), width=1280, height=900,
                                   min_size=(1000, 700), background_color="#f6f4ef")
    window.events.loaded += lambda: on_loaded(window)
    tray = start_tray()
    webview.start()
    # the window was closed (or Quit was chosen): tidy up
    exporter.cancel()
    if tray:
        tray.stop()
    server.shutdown()
    for temp in (state.preview_wav, state.preview):
        if temp:
            temp.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
