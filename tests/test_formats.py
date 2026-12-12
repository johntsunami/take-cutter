"""Upright (phone) and sideways videos, 4K at 60 frames a second, and HDR: the export must keep
the size, the way up, the frame rate and the colour type of the original."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from make_test_video import build, make_variant  # noqa: E402
from takecutter import media  # noqa: E402
from takecutter.project import Project  # noqa: E402


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    folder = tmp_path_factory.mktemp("formats")
    video = folder / "base.mp4"
    info = build(video)
    return folder, video, info["duration"]


@pytest.mark.parametrize("kind, shown, fps", [
    ("upright", (720, 1280), 30),
    ("sideways", (720, 1280), 30),
    ("4k60", (3840, 2160), 60),
    ("hdr", (1920, 1080), 30),
    ("iphone", (1080, 1920), 30),
])
def test_export_keeps_shape_size_frame_rate_and_colour(base, kind, shown, fps):
    folder, base_video, duration = base
    source = make_variant(kind, base_video, duration, folder)
    src = media.probe(source)
    assert (src["width"], src["height"]) == shown, src
    if kind in ("hdr", "iphone"):
        assert src["color"].get("color_transfer") == "arib-std-b67", src  # a proper HDR test video

    project = Project(source)
    project.analyse()
    assert len(project.lines) == 4
    out = project.export(project.default_selection(), 0.5, {"zoom": True})  # zoom: the tricky path
    got = media.probe(out)

    assert (got["width"], got["height"]) == shown, got          # same size, same way up
    assert got["rotation"] == 0                                  # turned for real, no note needed
    assert abs(got["fps"] - fps) < 0.5, got["fps"]               # same frame rate
    expected = sum(p["end"] - p["start"] for p in project.pieces(project.default_selection(), 0.5))
    assert abs(got["duration"] - expected) < 0.15
    if kind in ("hdr", "iphone"):                                # HDR stays HDR
        assert got["ten_bit"] and got["pix_fmt"] == "yuv420p10le"
        assert got["color"].get("color_transfer") == "arib-std-b67"
        assert got["color"].get("color_primaries") == "bt2020"
        assert got["vcodec"] == "hevc"
    else:
        assert got["vcodec"] == "h264" and not got["ten_bit"]


def test_preview_copy_for_iphone_video(base):
    """The small copy the window plays when it can't show the original: normal colours, upright,
    same length, quick to jump around in."""
    folder, base_video, duration = base
    source = make_variant("iphone", base_video, duration, folder)
    info = media.probe(source)
    copy = media.make_preview(source, info, folder / "preview.mp4")
    got = media.probe(copy)
    assert got["vcodec"] == "h264" and got["pix_fmt"] == "yuv420p" and not got["hdr"]
    assert (got["width"], got["height"]) == (540, 960)      # upright, small
    assert abs(got["duration"] - info["duration"]) < 0.1
