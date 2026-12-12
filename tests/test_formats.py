"""Upright (phone) and sideways videos, 4K at 60 frames a second, and HDR: the export must keep
the size, the way up, the frame rate and the colour type of the original."""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from make_test_video import build  # noqa: E402
from takecutter import media  # noqa: E402
from takecutter.project import Project  # noqa: E402


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    folder = tmp_path_factory.mktemp("formats")
    video = folder / "base.mp4"
    info = build(video)
    return folder, video, info["duration"]


def make(kind, folder, base_video, duration):
    """A test video of the given kind, with the same speech as the base recording."""
    out = folder / f"{kind}.{'mov' if kind == 'hdr' else 'mp4'}"
    picture = {
        "upright": ("testsrc=size=720x1280:rate=30", ["-c:v", "libx264", "-pix_fmt", "yuv420p"]),
        "4k60": ("testsrc=size=3840x2160:rate=60", ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]),
        "hdr": ("testsrc2=size=1920x1080:rate=30,format=yuv420p10le,"
                "setparams=color_primaries=bt2020:color_trc=arib-std-b67:colorspace=bt2020nc",
                ["-c:v", "libx265", "-preset", "ultrafast", "-pix_fmt", "yuv420p10le", "-tag:v", "hvc1",
                 "-x265-params", "log-level=error", "-color_primaries", "bt2020",
                 "-color_trc", "arib-std-b67", "-colorspace", "bt2020nc"]),
    }
    if kind == "sideways":
        # stored 1280x720 with a note saying "turn it upright", like most phones
        ffmpeg("-display_rotation", "90", "-i", str(base_video), "-c", "copy", str(out))
        return out
    src, enc = picture[kind]
    src = src.replace(":rate=", f":duration={duration:.3f}:rate=")
    ffmpeg("-f", "lavfi", "-i", src, "-i", str(base_video),
           "-map", "0:v", "-map", "1:a", *enc, "-c:a", "copy", "-shortest", str(out))
    return out


@pytest.mark.parametrize("kind, shown, fps", [
    ("upright", (720, 1280), 30),
    ("sideways", (720, 1280), 30),
    ("4k60", (3840, 2160), 60),
    ("hdr", (1920, 1080), 30),
])
def test_export_keeps_shape_size_frame_rate_and_colour(base, kind, shown, fps):
    folder, base_video, duration = base
    source = make(kind, folder, base_video, duration)
    src = media.probe(source)
    assert (src["width"], src["height"]) == shown, src
    if kind == "hdr":
        assert src["color"].get("color_transfer") == "arib-std-b67", src  # a proper HDR test video

    project = Project(source)
    project.analyse()
    assert len(project.lines) == 4
    out = project.export(project.default_selection(), 0.5, zoom=True)  # zoom: the tricky path
    got = media.probe(out)

    assert (got["width"], got["height"]) == shown, got          # same size, same way up
    assert got["rotation"] == 0                                  # turned for real, no note needed
    assert abs(got["fps"] - fps) < 0.5, got["fps"]               # same frame rate
    expected = sum(p["end"] - p["start"] for p in project.pieces(project.default_selection(), 0.5))
    assert abs(got["duration"] - expected) < 0.15
    if kind == "hdr":                                            # HDR stays HDR
        assert got["ten_bit"] and got["pix_fmt"] == "yuv420p10le"
        assert got["color"].get("color_transfer") == "arib-std-b67"
        assert got["color"].get("color_primaries") == "bt2020"
        assert got["vcodec"] == "hevc"
    else:
        assert got["vcodec"] == "h264" and not got["ten_bit"]
