"""The whole thing on a recording the app makes itself, where we know the right answer.

The recording (see tools/make_test_video.py) has: an intro line, a false start,
two full takes of the "sunlight" line, a quiet practice run of the "water" line,
the full "water" line, and an outro, with long silences in between.
"""
import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from make_test_video import QUICK_SCRIPT, build  # noqa: E402
from takecutter import media, transcribe  # noqa: E402
from takecutter.project import Project  # noqa: E402
from takecutter.takes import similarity, tokens  # noqa: E402

GAP = 0.06  # the default pause between sentences
PAD = GAP / 2


@pytest.fixture(scope="module")
def recording(tmp_path_factory):
    video = tmp_path_factory.mktemp("rec") / "test_take.mp4"
    truth = build(video)
    project = Project(video)
    project.analyse()
    return video, truth, project


def overlap(a0, a1, b0, b1):
    return max(0.0, min(a1, b1) - max(a0, b0))


def test_finds_four_lines_and_keeps_the_right_takes(recording):
    _, truth, project = recording
    want = [l["text"] for l in truth["lines"] if l["keep"]]
    got = [line.takes[line.chosen].text for line in project.lines]
    assert len(got) == 4, got
    for g, w in zip(got, want):
        assert similarity(tokens(g), tokens(w)) > 0.9, (g, w)
    assert [len(line.takes) for line in project.lines] == [1, 3, 2, 1]


@pytest.mark.parametrize("gap", [0.01, GAP, 0.5])
def test_cuts_land_in_the_right_places(recording, gap):
    _, truth, project = recording
    pieces = project.pieces(project.default_selection(), gap)
    # half the pause goes either side of a line (less a little for lining up with picture frames);
    # at the tightest settings the cut may sit right on the first sound, but never inside it
    breath = max(0.0, min(0.1, gap / 2) - 0.012)
    for line in truth["lines"]:
        covered = sum(overlap(p["start"], p["end"], line["start"], line["end"]) for p in pieces)
        if line["keep"]:
            # the whole line is in, with its share of breath either side (even at the tightest setting)
            assert any(p["start"] <= line["start"] - breath and p["end"] >= line["end"] + breath
                       for p in pieces), (line, pieces)
        else:
            assert covered == 0, (line, pieces)
    # never cut in the middle of a line
    for p in pieces:
        for edge in (p["start"], p["end"]):
            assert not any(l["start"] < edge < l["end"] for l in truth["lines"]), (edge, pieces)
    # the long silences are gone: only speech plus breathing room is left
    speech = sum(l["end"] - l["start"] for l in truth["lines"] if l["keep"])
    total = sum(p["end"] - p["start"] for p in pieces)
    assert speech < total < speech + 4 * (gap + 0.15), (speech, total)


@pytest.mark.parametrize("gap_ms", [60, 300, 500, 800, 1200])
def test_pause_between_sentences_matches_the_setting(recording, gap_ms):
    """The silence you hear between one kept line and the next is what the slider says."""
    _, truth, project = recording
    gap = gap_ms / 1000
    pieces = project.pieces(project.default_selection(), gap)
    kept = [l for l in truth["lines"] if l["keep"]]
    assert len(pieces) == len(kept)
    for i in range(len(kept) - 1):
        heard = (pieces[i]["end"] - kept[i]["end"]) + (kept[i + 1]["start"] - pieces[i + 1]["start"])
        # within about one picture frame (1/30 s) either side
        assert abs(heard - gap) < 0.07, (gap_ms, i, round(heard, 3))


def test_switching_take_and_removing_a_line(recording):
    _, truth, project = recording
    sel = project.default_selection()
    sel[1] = {"kept": True, "take": 1}  # the "every single day" take instead
    sel[3] = {"kept": False, "take": 0}  # drop the outro
    pieces = project.pieces(sel, GAP)
    single_day, outro = truth["lines"][2], truth["lines"][6]
    assert any(p["start"] <= single_day["start"] and p["end"] >= single_day["end"] for p in pieces)
    assert all(overlap(p["start"], p["end"], outro["start"], outro["end"]) == 0 for p in pieces)


@pytest.mark.parametrize("zoom", [False, True])
def test_export_makes_the_right_video_and_leaves_original_alone(recording, zoom, tmp_path):
    video, _, project = recording
    before = hashlib.sha256(video.read_bytes()).hexdigest()
    sel = project.default_selection()
    out = project.export(sel, GAP, zoom, target=tmp_path / f"cut_{zoom}.mp4")
    assert hashlib.sha256(video.read_bytes()).hexdigest() == before
    expected = sum(p["end"] - p["start"] for p in project.pieces(sel, GAP))
    info = media.probe(out)
    assert abs(info["duration"] - expected) < 0.15, (info["duration"], expected)
    assert (info["width"], info["height"]) == (1280, 720)
    # listen to the result: each kept line once, dropped takes gone
    heard = " ".join(w["word"] for w in transcribe.transcribe(media.load_audio(out)))
    t = " ".join(tokens(heard))
    assert t.count("the most important thing") == 1, heard
    assert "single" not in t, heard
    assert t.count("water them deeply") == 1, heard
    for phrase in ("welcome to this short video", "early in the morning", "happy gardening"):
        assert phrase in t, heard


@pytest.fixture(scope="module")
def quick(tmp_path_factory):
    """Stumbles followed by a restart after only 0.15-0.4 s, and two sentences said close together."""
    video = tmp_path_factory.mktemp("quick") / "quick.mp4"
    truth = build(video, QUICK_SCRIPT)
    project = Project(video)
    project.analyse()
    return truth, project


def test_quick_restarts_are_cut_and_proper_takes_kept(quick):
    truth, project = quick
    pieces = project.pieces(project.default_selection(), GAP)
    for line in truth["lines"]:
        covered = sum(overlap(p["start"], p["end"], line["start"], line["end"]) for p in pieces)
        if line["keep"]:
            assert covered == pytest.approx(line["end"] - line["start"], abs=0.001), line
        else:
            assert covered == 0, (line, pieces)
    # the short natural pauses between real sentences are left alone (never shortened or cut out)
    soil, drain = truth["lines"][2], truth["lines"][3]
    assert any(p["start"] <= soil["start"] and p["end"] >= drain["end"] for p in pieces)
