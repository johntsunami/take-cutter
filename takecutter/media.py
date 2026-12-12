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
READABLE_AUDIO = {"aac", "alac", "mp3", "opus", "vorbis", "flac", "ac3", "eac3",
                  "pcm_s16le", "pcm_s16be", "pcm_s24le", "pcm_s24be", "pcm_f32le", "pcm_f32be"}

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
    audios = [s for s in info["streams"] if s["codec_type"] == "audio"]
    # Newer iPhones can add a "spatial audio" track next to the normal one: use one we can read.
    audio = next((s for s in audios if s.get("codec_name") in READABLE_AUDIO), audios[0] if audios else None)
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
        "audio_index": audios.index(audio),
        "sample_rate": int(audio.get("sample_rate") or 48000),
        "hdr": transfer in ("smpte2084", "arib-std-b67"),
    }


EVEN_OUT = "dynaudnorm=f=200:g=15:p=0.9:m=20"  # lifts quiet words so the listener hears them


def load_audio(path: str | Path, audio_index: int = 0, even: bool = False) -> np.ndarray:
    """The sound as 16 kHz mono numbers between -1 and 1.
    even=True evens out loud and quiet parts: only for listening, never for finding silences."""
    out = subprocess.run(
        [tool("ffmpeg"), "-v", "error", "-i", str(path), "-map", f"0:a:{audio_index}", "-ac", "1",
         *(["-af", EVEN_OUT] if even else []), "-ar", str(SAMPLE_RATE), "-f", "f32le", "-"],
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


def make_preview(path: str | Path, info: dict, target: Path, progress=None) -> Path:
    """A small, quick-to-play copy of the video, only for previewing inside the app.

    Used when the window can't show the original (for example iPhone HEVC videos on a PC
    without HEVC support). The export always uses the original file.
    """
    chain = "scale='if(gt(iw,ih),960,-2)':'if(gt(iw,ih),-2,960)'"
    if info.get("hdr"):  # HDR would look dull and grey on a normal screen: tone it down
        chain += (",zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,"
                  "zscale=t=bt709:m=bt709:r=tv")
    chain += ",format=yuv420p"
    cmd = [tool("ffmpeg"), "-y", "-v", "error", "-nostats", "-hwaccel", "auto", "-i", str(path),
           "-map", "0:v:0", "-map", f"0:a:{info.get('audio_index', 0)}", "-vf", chain,
           # a keyframe every half second, so jumping between clips is instant
           "-c:v", "libx264", "-preset", "ultrafast", "-crf", "26", "-g", "15",
           "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", "-progress", "pipe:1", str(target)]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            creationflags=NO_WINDOW)
    for line in proc.stdout:
        if line.startswith("out_time_us=") and progress and info["duration"]:
            try:
                progress(min(0.99, int(line.split("=")[1]) / 1e6 / info["duration"]))
            except ValueError:
                pass
    if proc.wait() != 0:
        raise RuntimeError("The preview copy couldn't be made: " + proc.stderr.read().strip()[-300:])
    return target
