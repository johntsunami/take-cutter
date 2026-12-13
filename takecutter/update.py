"""Updates: ask GitHub whether there's a newer Take Cutter, and install it when you click Update.

Only a version list is fetched. Nothing about you or your videos is ever sent.
A download is only used if it comes from this app's own GitHub releases page and its
SHA-256 fingerprint matches the one GitHub lists for that file.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from . import __version__

REPO = "johntsunami/take-cutter"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
# The automatic tests point this at a little local server instead of GitHub.
FEED = os.environ.get("TAKE_CUTTER_UPDATE_FEED") or f"https://api.github.com/repos/{REPO}/releases?per_page=20"
HEADERS = {"User-Agent": "TakeCutter-updater", "Accept": "application/vnd.github+json"}
FOLDER = Path(tempfile.gettempdir()) / "TakeCutter-update"


def parse(text: str) -> tuple[int, ...] | None:
    """'v0.2.0' or '0.2.0' -> (0, 2, 0); anything else -> None."""
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", (text or "").strip())
    return tuple(int(x) for x in m.groups()) if m else None


def allowed(url: str) -> bool:
    """Only files from this app's own releases (or, in the tests, from the test server)."""
    if os.environ.get("TAKE_CUTTER_UPDATE_FEED"):
        feed = urlsplit(FEED)
        u = urlsplit(url)
        return (u.scheme, u.netloc) == (feed.scheme, feed.netloc)
    return url.startswith(f"https://github.com/{REPO}/releases/download/")


def check(timeout: float = 8) -> dict:
    """What's the newest version? Raises if GitHub can't be reached."""
    with urllib.request.urlopen(urllib.request.Request(FEED, headers=HEADERS), timeout=timeout) as r:
        releases = json.load(r)
    best = None
    for rel in releases:
        ver = parse(rel.get("tag_name", ""))
        if rel.get("draft") or not ver:
            continue
        name = "Take-Cutter-Setup-{}.{}.{}.exe".format(*ver)
        asset = next((a for a in rel.get("assets", []) if a.get("name") == name), None)
        if not asset or not allowed(asset.get("browser_download_url", "")):
            continue
        digest = asset.get("digest") or ""
        if not digest.startswith("sha256:"):
            continue  # can't confirm the file, so it's never offered
        if best is None or ver > best["ver"]:
            best = {"ver": ver, "url": asset["browser_download_url"], "size": int(asset["size"]),
                    "sha256": digest[7:].lower(), "page": rel.get("html_url") or RELEASES_PAGE}
    current = parse(__version__)
    if not best:
        return {"current": __version__, "latest": None, "newer": False}
    return {"current": __version__, "latest": "{}.{}.{}".format(*best["ver"]),
            "newer": best["ver"] > current, "url": best["url"], "size": best["size"],
            "sha256": best["sha256"], "page": best["page"]}


class Cancelled(Exception):
    pass


def download(info: dict, progress: Callable[[int, int], None] | None = None,
             stop: threading.Event | None = None) -> Path:
    """Download the installer and check its fingerprint. Returns where it was saved."""
    url, size, want = info["url"], int(info["size"]), info["sha256"]
    if not allowed(url):
        raise RuntimeError("That update didn't come from Take Cutter's own download page, so it wasn't used.")
    FOLDER.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(FOLDER).free < size * 1.2 + 200e6:
        raise RuntimeError(f"There isn't enough free space on this computer for the update "
                           f"(it needs about {size / 1e9 * 1.2:.1f} GB). Free some space and try again.")
    target = FOLDER / Path(urlsplit(url).path).name
    part = target.with_suffix(".part")
    sha, got = hashlib.sha256(), 0
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": HEADERS["User-Agent"]}),
                                    timeout=30) as r, open(part, "wb") as f:
            while True:
                if stop is not None and stop.is_set():
                    raise Cancelled()
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                sha.update(chunk)
                got += len(chunk)
                if progress:
                    progress(got, size)
        if got != size or sha.hexdigest() != want:
            raise RuntimeError("The update didn't download correctly (it doesn't match the original). "
                               "Nothing was changed. Please try again.")
        part.replace(target)
        return target
    finally:
        part.unlink(missing_ok=True)


def can_install() -> bool:
    """Only the installed app updates itself (not the developer copy run with Python)."""
    return bool(getattr(sys, "frozen", False)) and os.name == "nt"


LOG = FOLDER / "update-log.txt"  # the installer's own log, kept in case an update goes wrong


def _encoded(script: str) -> str:
    """A PowerShell script as -EncodedCommand text (so no quoting can go wrong)."""
    return base64.b64encode(script.encode("utf-16-le")).decode()


def _quote(text) -> str:
    return "'" + str(text).replace("'", "''") + "'"


def install(installer: Path) -> None:
    """Hand the update to a small helper that waits until Take Cutter has closed, then runs the
    installer over the folder this copy runs from (it opens Take Cutter again at the end).

    Windows closes everything the app started when the app closes, so the helper is started by
    Windows itself (its process service), not by the app. Raises if the helper couldn't be started;
    the caller should close the window only after this returns."""
    app_dir = Path(sys.executable).resolve().parent
    args = " ".join(["/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS",
                     f'/DIR="{app_dir}"', "/UPDATE=1", f'/LOG="{LOG}"'])
    helper = (f"Wait-Process -Id {os.getpid()} -Timeout 120 -ErrorAction SilentlyContinue; "
              f"Start-Process -FilePath {_quote(installer)} -ArgumentList {_quote(args)}")
    command = ("powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden "
               f"-EncodedCommand {_encoded(helper)}")
    starter = ("$hide = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ShowWindow=[uint16]0}; "
               "$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create "
               f"-Arguments @{{CommandLine={_quote(command)}; ProcessStartupInformation=$hide}}; "
               "if ($r.ReturnValue -ne 0) { exit 1 }")
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                    "-EncodedCommand", _encoded(starter)],
                   check=True, timeout=60, capture_output=True,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def tidy() -> None:
    """Remove installers left from an earlier update (the log is kept; a file in use is skipped)."""
    if FOLDER.is_dir():
        for f in [*FOLDER.glob("*.exe"), *FOLDER.glob("*.part")]:
            try:
                f.unlink()
            except OSError:
                pass
