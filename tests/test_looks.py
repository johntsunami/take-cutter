"""Camera moves: the export zooms exactly as looks.zoom_at() says (which the preview also uses),
aimed at the face, smoothly, with no black edges."""
import re
import subprocess

import numpy as np
import pytest

from takecutter import export, looks, media

W, H, FPS = 640, 360, 30
FACE = (0.62, 0.40)            # where the "face" is, as fractions
BOX = [(-80, -50), (80, -50), (-80, 50), (80, 50)]   # four markers around it, in pixels


@pytest.fixture(scope="module")
def source(tmp_path_factory):
    path = tmp_path_factory.mktemp("looks") / "markers.mp4"
    fx, fy = FACE[0] * W, FACE[1] * H
    boxes = ",".join(f"drawbox=x={fx + dx - 4:.0f}:y={fy + dy - 4:.0f}:w=8:h=8:color=black:t=fill" for dx, dy in BOX)
    subprocess.run([media.tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=0xb0b0b0:s={W}x{H}:r={FPS}:d=4",
                    "-f", "lavfi", "-i", "sine=f=300:d=4", "-vf", boxes, "-c:v", "libx264", "-crf", "12",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)], check=True)
    return path


def frames(path, n_expected):
    raw = subprocess.run([media.tool("ffmpeg"), "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                         capture_output=True, check=True).stdout
    out = np.frombuffer(raw, np.uint8).reshape(-1, H, W)
    assert abs(len(out) - n_expected) <= 1
    return out


def measure(frame):
    """Marker centres (to a fraction of a pixel, weighted by darkness) -> (zoom, centre point)."""
    dark = np.clip(176.0 - frame.astype(float), 0, None)
    dark[dark < 20] = 0
    ys, xs = np.mgrid[0:H, 0:W]
    pts = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            m = dark * (((xs - W * FACE[0]) * sx > 0) & ((ys - H * FACE[1]) * sy > 0))
            pts.append(((xs * m).sum() / m.sum(), (ys * m).sum() / m.sum()))
    pts = np.array(pts)
    spread = (pts[:, 0].max() - pts[:, 0].min()) / 160
    return spread, pts.mean(axis=0)


@pytest.mark.parametrize("name", ["slight", "close", "push", "pull", "punch", "custom"])
def test_export_zoom_matches_the_look(source, tmp_path, name):
    info = media.probe(source)
    dur = 3.0
    spec = looks.resolve({"look": name, "zoom": 1.3}, FACE, dur, True)
    pieces = [{"start": 0.5, "end": 0.5 + dur, "lines": [0], "look": spec}]
    out = export.export(source, pieces, info, target=tmp_path / f"{name}.mp4")
    fr = frames(out, round(dur * FPS))
    zooms = []
    for k in range(len(fr)):            # every frame: so no jitter or jumps anywhere
        z, c = measure(fr[k])
        want = looks.zoom_at(spec, k / FPS)
        assert abs(z - want) / want < 0.003, (name, k, z, want)
        # the face stays where it was on screen
        assert abs(c[0] - FACE[0] * W) < 0.75 and abs(c[1] - FACE[1] * H) < 0.75, (name, k, c)
        zooms.append(z)
    # no black edges: the picture's corners are still the grey background
    assert fr[:, [0, -1]][:, :, [0, -1]].min() > 150
    # and it really moves (or really holds) as the look says
    assert abs(zooms[-1] - spec["z1"]) < 0.004 and abs(zooms[0] - spec["z0"]) < 0.004


def test_off_centre_moves_the_face_aside_without_black_edges():
    for fx in (0.3, 0.5, 0.7):
        for left in (True, False):
            spec = looks.resolve({"look": "side"}, (fx, 0.4), 3, side_left=left)
            z = spec["z1"]
            assert 0 <= spec["ax"] <= 1                       # never past the picture's edge
            x0 = spec["ax"] * (1 - 1 / z)
            on_screen = (fx - x0) * z
            want = 2 / 3 if left else 1 / 3
            best = min(max(want, (fx - (1 - 1 / z)) * z), fx * z)   # as close as the picture allows
            assert abs(on_screen - best) < 0.01, (fx, left, on_screen, best)


def test_mix_varies_and_starts_wide():
    got = looks.mix([3, 2, 7, 4, 1.5, 5, 3, 8, 2, 4])
    assert got[0] == "none"
    assert all(a != b for a, b in zip(got, got[1:]))
    run = 0
    for g in got:
        run = 0 if g == "none" else run + 1
        assert run <= 2
    assert looks.mix([3] * 10, seed=1) != looks.mix([3] * 10, seed=2)
    assert looks.mix([3] * 10, seed=5) == looks.mix([3] * 10, seed=5)


def test_mix_leaves_clips_without_a_face_as_filmed():
    faces = [True, False, False, True, True, False, True]
    got = looks.mix([3] * 7, seed=3, faces=faces)
    assert all(g == "none" for g, f in zip(got, faces) if not f)
    assert any(g != "none" for g in got)


def test_matched_mix_uses_only_wide_and_one_close_up():
    for seed in range(6):
        got = looks.mix([3, 2, 7, 4, 1.5, 5, 3, 8, 2, 4, 6, 3], seed=seed, two=True)
        assert set(got) <= {"none", "close"} and got[0] == "none"
        assert "close" in got
        assert not any(a == b == "close" for a, b in zip(got, got[1:]))            # never two close-ups in a row
        assert not any(a == b == c == "none" for a, b, c in zip(got, got[1:], got[2:]))  # wide at most twice
    faces = [True, False, True, False, True]
    got = looks.mix([3] * 5, seed=1, faces=faces, two=True)
    assert all(g == "none" for g, f in zip(got, faces) if not f)


def test_zoom_goes_up_to_200_percent_without_black_edges():
    spec = looks.resolve({"look": "custom", "zoom": 2.0}, (0.9, 0.1), 3.0, False)
    assert spec["z1"] == 2.0 and spec["label"] == "Zoom 200%"
    assert looks.resolve({"look": "custom", "zoom": 3.0}, None, 3.0, False)["z1"] == 2.0   # no further than 200%
    f = looks.filter(spec, 1920, 1080, 30)
    w, h, x, y = (float(v) for v in re.findall(r"[whxy]=([\d.]+)", f)[:4])
    assert (w, h) == (960, 540) and 0 <= x <= 1920 - w and 0 <= y <= 1080 - h
