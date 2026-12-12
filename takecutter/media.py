"""Reading videos with FFmpeg: facts about the file, and its sound as numbers."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16000
HOP = 0.01  # loudness is measured every 10 ms

# don't flash a black console window for every FFmpeg call in the packaged app
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def app_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def tool(name: str) -> str:
    bundled = app_root() / "ffmpeg" / f"{name}.exe"
    if bundled.exists():
        return str(bundled)
    found = shutil.which(name)
    if not found:
        raise RuntimeError(f"{name} was not found. The app's files may be incomplete; try reinstalling.")
    return found


def probe(path: str | Path) -> dict:
    out = subprocess.run(
        [tool("ffprobe"), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, creationflags=NO_WINDOW,
    )
    if out.returncode != 0:
        raise RuntimeError("This file couldn't be opened as a video.")
    info = json.loads(out.stdout)
    video = next((s for s in info["streams"] if s["codec_type"] == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    audio = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    if video is None:
        raise RuntimeError("This file has no picture. Please choose a video file.")
    if audio is None:
        raise RuntimeError("This video has no sound, so there is nothing to listen to.")
    # Phones often store an upright video sideways with a "turn it" note. FFmpeg turns the
    # picture while cutting, so work with the size as it is shown, not as it is stored.
    rotation = 0
    for side in video.get("side_data_list", []):
        if "rotation" in side:
            rotation = int(float(side["rotation"]))
    rotation = rotation or int(video.get("tags", {}).get("rotate", 0) or 0)
    width, height = int(video["width"]), int(video["height"])
    if abs(rotation) % 180 == 90:
        width, height = height, width
    pix_fmt = video.get("pix_fmt", "yuv420p")
    transfer = video.get("color_transfer", "")
    rate = video.get("avg_frame_rate") or video.get("r_frame_rate") or "30/1"
    fps = float(Fraction(rate)) if rate != "0/0" else 30.0
    sar = video.get("sample_aspect_ratio", "1:1")
    return {
        "duration": float(info["format"].get("duration") or video.get("duration") or 0),
        "fps": fps or 30.0,
        "width": width,
        "height": height,
        "rotation": rotation,
        "pix_fmt": pix_fmt,
        # 10-bit colour or HDR (e.g. iPhone "HDR video") needs a 10-bit export to keep its look
        "ten_bit": "10" in pix_fmt or "12" in pix_fmt or transfer in ("smpte2084", "arib-std-b67"),
        "color": {k: video[k] for k in ("color_primaries", "color_transfer", "color_space", "color_range")
                  if video.get(k) and video[k] != "unknown"},
        "sar": sar if sar not in ("0:1", "N/A") else "1:1",
        "vcodec": video.get("codec_name"),
    }


def load_audio(path: str | Path) -> np.ndarray:
    """The sound as 16 kHz mono numbers between -1 and 1."""
    out = subprocess.run(
        [tool("ffmpeg"), "-v", "error", "-i", str(path), "-map", "0:a:0", "-ac", "1",
         "-ar", str(SAMPLE_RATE), "-f", "f32le", "-"],
        capture_output=True, creationflags=NO_WINDOW,
    )
    if out.returncode != 0:
        raise RuntimeError("The sound in this video couldn't be read.")
    return np.frombuffer(out.stdout, dtype=np.float32)


def loudness(audio: np.ndarray) -> np.ndarray:
    """Loudness in dB for every 10 ms slice."""
    hop = int(SAMPLE_RATE * HOP)
    n = len(audio) // hop
    frames = audio[: n * hop].reshape(n, hop)
    rms = np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1))
    return 20 * np.log10(rms + 1e-9)


def write_preview_wav(audio: np.ndarray, target: Path) -> None:
    """A plain sound file, used for playback if the video itself won't play in the window."""
    import wave
    with wave.open(str(target), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
