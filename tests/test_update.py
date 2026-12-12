"""The updater: finds the newest release, only trusts this app's own files, and checks the fingerprint."""
import hashlib
import importlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

FAKE = b"pretend installer " * 50_000  # ~900 KB


def release(ver, url, data=FAKE, draft=False, digest=True, name=None):
    return {"tag_name": f"v{ver}", "draft": draft, "prerelease": True, "html_url": f"https://github.com/johntsunami/take-cutter/releases/tag/v{ver}",
            "assets": [{"name": name or f"Take-Cutter-Setup-{ver}.exe", "size": len(data),
                        "browser_download_url": url,
                        **({"digest": "sha256:" + hashlib.sha256(data).hexdigest()} if digest else {})}]}


@pytest.fixture
def server(monkeypatch):
    routes = {}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            body = routes.get(self.path)
            if body is None:
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    monkeypatch.setenv("TAKE_CUTTER_UPDATE_FEED", base + "/releases")
    from takecutter import update
    update = importlib.reload(update)
    yield update, base, routes
    srv.shutdown()


def test_versions_are_read_and_compared():
    from takecutter import update
    assert update.parse("v0.10.2") == (0, 10, 2) > update.parse("0.9.9")
    assert update.parse("latest") is None and update.parse("v1.2") is None


def test_picks_the_newest_trusted_release(server, monkeypatch):
    update, base, routes = server
    monkeypatch.setattr(update, "__version__", "0.3.0")
    routes["/releases"] = json.dumps([
        release("0.9.0", base + "/f/9.exe", draft=True),                       # draft: not offered
        release("0.8.0", "https://evil.example/Take-Cutter-Setup-0.8.0.exe"),  # not from our page
        release("0.7.0", base + "/f/7.exe", digest=False),                     # can't be checked
        release("0.6.0", base + "/f/6.exe", name="Other.exe"),                 # not our installer
        release("0.4.1", base + "/f/41.exe"),
        release("0.3.0", base + "/f/30.exe"),
    ]).encode()
    info = update.check()
    assert info["newer"] and info["latest"] == "0.4.1" and info["url"].endswith("/f/41.exe")


def test_up_to_date(server, monkeypatch):
    update, base, routes = server
    monkeypatch.setattr(update, "__version__", "0.4.1")
    routes["/releases"] = json.dumps([release("0.4.1", base + "/f/41.exe"), release("0.3.0", base + "/f/30.exe")]).encode()
    assert update.check()["newer"] is False


def test_download_checks_the_fingerprint(server, monkeypatch, tmp_path):
    update, base, routes = server
    monkeypatch.setattr(update, "FOLDER", tmp_path)
    monkeypatch.setattr(update, "__version__", "0.3.0")
    routes["/f/41.exe"] = FAKE
    routes["/releases"] = json.dumps([release("0.4.1", base + "/f/41.exe")]).encode()
    seen = []
    path = update.download(update.check(), lambda got, size: seen.append((got, size)))
    assert path.read_bytes() == FAKE and seen[-1] == (len(FAKE), len(FAKE))

    routes["/f/41.exe"] = FAKE[:-1] + b"X"  # swapped or damaged on the way
    path.unlink()
    with pytest.raises(RuntimeError, match="doesn't match"):
        update.download(update.check())
    assert not list(tmp_path.iterdir())  # nothing half-downloaded is left behind


def test_refuses_files_from_elsewhere_and_can_be_cancelled(server, monkeypatch, tmp_path):
    update, base, routes = server
    monkeypatch.setattr(update, "FOLDER", tmp_path)
    with pytest.raises(RuntimeError, match="own download page"):
        update.download({"url": "https://evil.example/x.exe", "size": 10, "sha256": "0" * 64})
    routes["/f/41.exe"] = FAKE
    stop = threading.Event()
    stop.set()
    with pytest.raises(update.Cancelled):
        update.download({"url": base + "/f/41.exe", "size": len(FAKE), "sha256": hashlib.sha256(FAKE).hexdigest()}, stop=stop)


def test_real_github_page_rule(monkeypatch):
    monkeypatch.delenv("TAKE_CUTTER_UPDATE_FEED", raising=False)
    from takecutter import update
    update = importlib.reload(update)
    assert update.allowed("https://github.com/johntsunami/take-cutter/releases/download/v0.3.0/Take-Cutter-Setup-0.3.0.exe")
    assert not update.allowed("https://github.com/someone-else/take-cutter/releases/download/v9/x.exe")
    assert not update.allowed("http://github.com/johntsunami/take-cutter/releases/download/v0.3.0/x.exe")
