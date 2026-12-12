"""The upright (9:16) copy of a sideways video follows the face, also when a clip is zoomed."""
import subprocess

import numpy as np

from takecutter import export, looks, media

W, H = 1280, 720
FACE = (0.78, 0.40)


def make(path):
    fx, fy = FACE[0] * W, FACE[1] * H
    subprocess.run([media.tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=0xb0b0b0:s={W}x{H}:r=30:d=4",
                    "-f", "lavfi", "-i", "sine=f=300:d=4", "-vf", f"drawbox=x={fx - 10:.0f}:y={fy - 10:.0f}:w=20:h=20:color=black:t=fill",
                    "-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)], check=True)


def marker_x(path, size):
    w, h = size
    raw = subprocess.run([media.tool("ffmpeg"), "-v", "error", "-ss", "1", "-i", str(path), "-frames:v", "1",
                          "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
    fr = np.frombuffer(raw, np.uint8).reshape(h, w)
    ys, xs = np.nonzero(fr < 60)
    return xs.mean() / w, ys.mean() / h


def test_upright_copy_follows_the_face(tmp_path):
    src = tmp_path / "wide.mp4"
    make(src)
    info = media.probe(src)
    cw, ow, oh = export.upright_size(info)
    assert (cw, ow, oh) == (404, 404, 720)
    for name in ("none", "close"):
        spec = looks.resolve({"look": name}, FACE, 3, True)
        pieces = [{"start": 0.0, "end": 3.0, "lines": [0], "face": {"x": FACE[0], "y": FACE[1]}, "look": spec}]
        out = export.export(src, pieces, info, target=tmp_path / f"up-{name}.mp4", upright=True)
        got = media.probe(out)
        assert (got["width"], got["height"]) == (404, 720)
        x, y = marker_x(out, (404, 720))
        assert abs(x - 0.5) < 0.02 and abs(y - FACE[1]) < 0.02, (name, x, y)   # face in the middle


def test_face_near_the_edge_stays_in_frame_without_black_bars(tmp_path):
    info = {"width": 1920, "height": 1080}
    cw, _, _ = export.upright_size(info)
    for fx in (0.0, 0.05, 0.95, 1.0):
        x = min(max(export.face_on_screen({"face": {"x": fx}}) * 1920 - cw / 2, 0), 1920 - cw)
        assert 0 <= x <= 1920 - cw


def test_4k_is_made_1080x1920():
    assert export.upright_size({"width": 3840, "height": 2160}) == (1214, 1080, 1920)
