"""Find where the speaker's face is in the picture, so zooms aim at it.

Looks at one picture every couple of seconds with a tiny face finder (about 1 MB), which runs on
this computer with onnxruntime (already part of the app for the listening step).
All positions are fractions of the picture as it's shown: x 0 = left edge, 1 = right edge.
"""
from __future__ import annotations

import re
import subprocess
import threading
from functools import lru_cache

import numpy as np

from .media import NO_WINDOW, app_root, tool

W, H = 320, 240                  # what the face finder looks at
EVERY = 2.0                      # seconds between looks
MIN_SCORE = 0.7
DEFAULT = (0.5, 0.38)            # no face found: middle, a bit high (where faces usually are)


@lru_cache(maxsize=1)
def _session():
    import onnxruntime as ort
    opts = ort.SessionOptions()
    opts.log_severity_level = 3   # the model file is older; its harmless warnings aren't useful
    opts.intra_op_num_threads = 2
    path = app_root() / "takecutter" / "assets" / "face" / "version-RFB-320.onnx"
    return ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])


def find(picture: np.ndarray) -> tuple[float, float, float] | None:
    """The biggest clear face in a 320x240 RGB picture: (centre x, centre y, height), as fractions
    of that picture, or None."""
    x = (picture.astype(np.float32) - 127.0) / 128.0
    x = x.transpose(2, 0, 1)[None]
    scores, boxes = _session().run(None, {"input": x})
    scores, boxes = scores[0, :, 1], boxes[0]
    keep = scores > MIN_SCORE
    if not keep.any():
        return None
    boxes = boxes[keep]
    areas = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
    x1, y1, x2, y2 = boxes[int(np.argmax(areas))]
    return float((x1 + x2) / 2), float((y1 + y2) / 2), float(y2 - y1)


def track(path, info: dict, progress=None) -> list[tuple[float, float, float, float]]:
    """Where the face is over time: a list of (time, x, y, height) in fractions of the shown picture.

    Only the key pictures are decoded, so this is quick even for long 4K videos.
    """
    dw, dh = info["width"], info["height"]
    scale = min(W / dw, H / dh)
    sw, sh = max(2, round(dw * scale / 2) * 2), max(2, round(dh * scale / 2) * 2)
    ox, oy = (W - sw) // 2, (H - sh) // 2
    # key pictures only (quick to decode), at least EVERY seconds apart; showinfo reports each one's time
    vf = (f"select='isnan(prev_selected_t)+gte(t-prev_selected_t\\,{EVERY})',showinfo,"
          f"scale={sw}:{sh}:flags=area,pad={W}:{H}:{ox}:{oy}:black,format=rgb24")
    cmd = [tool("ffmpeg"), "-hide_banner", "-nostats", "-skip_frame", "nokey", "-i", str(path),
           "-map", "0:v:0", "-vf", vf, "-fps_mode", "passthrough", "-f", "rawvideo", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
    times: list[float] = []

    def read_times():
        for line in proc.stderr:
            m = re.search(rb"pts_time:\s*([-\d.]+)", line)
            if m:
                times.append(float(m.group(1)))

    reader = threading.Thread(target=read_times, daemon=True)
    reader.start()
    seen, size = [], W * H * 3
    while True:
        buf = proc.stdout.read(size)
        if len(buf) < size:
            break
        seen.append(find(np.frombuffer(buf, np.uint8).reshape(H, W, 3)))
        if progress and times:
            progress(min(1.0, times[-1] / max(1.0, info["duration"])))
    proc.wait()
    reader.join()
    found = []
    for t, f in zip(times, seen):
        if f:
            fx, fy, fh = f
            found.append((t, (fx * W - ox) / sw, (fy * H - oy) / sh, fh * H / sh))
    return found


def point(found: list, start: float, end: float) -> tuple[float, float] | None:
    """Where the face is during start..end (the middle of what was seen), or None if never seen."""
    near = [(x, y) for t, x, y, _ in found if start - EVERY <= t <= end + EVERY]
    if not near:  # use the closest look in time, if it's not too far away
        close = sorted(found, key=lambda f: min(abs(f[0] - start), abs(f[0] - end)))
        if close and min(abs(close[0][0] - start), abs(close[0][0] - end)) <= 2.5:
            near = [(close[0][1], close[0][2])]
    if not near:
        return None
    xs, ys = zip(*near)
    return float(np.median(xs)), float(np.median(ys))
