"""Your work is kept: a video opened again comes back without listening again."""
import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from make_test_video import build  # noqa: E402
from takecutter import saved, transcribe  # noqa: E402
from takecutter.project import Project  # noqa: E402


@pytest.fixture()
def save_dir(tmp_path, monkeypatch):
    folder = tmp_path / "saved"
    monkeypatch.setenv("TAKE_CUTTER_SAVE_DIR", str(folder))
    return folder


def test_opening_again_skips_listening_and_gives_the_same_lines(tmp_path, save_dir, monkeypatch):
    video = tmp_path / "talk.mp4"
    build(video)
    first = Project(video)
    first.analyse()
    assert not first.reopened
    assert (save_dir / f"{first.id}-listen.json").is_file()

    def no_listening(*a, **k):
        raise AssertionError("it listened again")
    monkeypatch.setattr(transcribe, "transcribe", no_listening)
    again = Project(video)
    t0 = time.time()
    again.analyse()
    assert again.reopened and time.time() - t0 < 10
    assert [(l.id, l.chosen, [t.text for t in l.takes]) for l in again.lines] == \
        [(l.id, l.chosen, [t.text for t in l.takes]) for l in first.lines]
    assert again.faces == [list(f) for f in first.faces]

    # an edit is kept and comes back with the video
    saved.save_edit(again.id, {"id": again.id, "gap": 0.3, "sel": {"1": {"kept": False, "take": 0}}})
    back = again.to_json()["saved_edit"]
    assert back["gap"] == 0.3 and back["sel"]["1"]["kept"] is False and back["saved_at"] > 0

    # a different script (names) means listening again; so does a changed file
    with pytest.raises(AssertionError, match="listened again"):
        Project(video).analyse("Olympiacos, Panathinaikos")
    st = video.stat()
    os.utime(video, (st.st_atime, st.st_mtime + 60))
    with pytest.raises(AssertionError, match="listened again"):
        Project(video).analyse()


def test_a_broken_save_file_is_ignored(tmp_path, save_dir):
    video = tmp_path / "v.mp4"
    video.write_bytes(b"x" * 100)
    vid = saved.video_id(video)
    save_dir.mkdir(parents=True)
    (save_dir / f"{vid}-listen.json").write_text("{not json", encoding="utf-8")
    (save_dir / f"{vid}-edit.json").write_text("", encoding="utf-8")
    assert saved.load_listen(vid, None) is None and saved.load_edit(vid) is None


def test_old_work_is_cleared_out(save_dir):
    save_dir.mkdir(parents=True)
    now = time.time()
    for k in range(50):
        for kind in ("listen.json", "edit.json", "preview.mp4"):
            f = save_dir / f"{k:016x}-{kind}"
            f.write_text("{}", encoding="utf-8")
            os.utime(f, (now - k * 100, now - k * 100))   # video 0 is the newest
    saved.tidy()
    left = {f.name.split("-")[0] for f in save_dir.iterdir()}
    assert left == {f"{k:016x}" for k in range(saved.KEEP)}
    previews = sorted(f.name for f in save_dir.glob("*-preview.mp4"))
    assert previews == [f"{k:016x}-preview.mp4" for k in range(saved.KEEP_PREVIEWS)]


def test_saving_is_all_or_nothing(save_dir):
    saved.save_edit("abc", {"gap": 0.06})
    saved.save_edit("abc", {"gap": 0.07})
    assert saved.load_edit("abc")["gap"] == 0.07
    assert not list(save_dir.glob("*.tmp"))
