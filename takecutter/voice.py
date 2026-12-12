"""'Clear, even voice': less rumble and hiss, loud and soft parts evened out, and the overall
loudness that YouTube, TikTok and Instagram aim for (-14 LUFS, peaks no higher than -1 dB).

The loudness is set in two passes: first measure the finished sound, then apply exactly the
change needed (FFmpeg's loudnorm, the usual way to do this).
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from .media import NO_WINDOW, tool

TARGET = -14.0      # LUFS
PEAK = -1.0         # dB true peak
# rumble below 80 Hz, gentle hiss removal, then a soft compressor (evens out loud and quiet words)
CLEAN = ("highpass=f=80,afftdn=nr=10:nf=-40,"
         "acompressor=threshold=-20dB:ratio=3:attack=10:release=200:makeup=2")
# the same compressor settings, for the preview in the window (Web Audio)
PREVIEW = {"highpass": 80, "threshold": -20, "ratio": 3, "attack": 0.010, "release": 0.200, "makeup": 2}


def _audio_graph(pieces: list[dict], audio_index: int, tail: str) -> str:
    n = len(pieces)
    parts = [f"[0:a:{audio_index}]asplit={n}" + "".join(f"[a{i}]" for i in range(n))]
    for i, p in enumerate(pieces):
        parts.append(f"[a{i}]atrim=start={p['start']:.4f}:end={p['end']:.4f},asetpts=PTS-STARTPTS[ao{i}]")
    parts.append("".join(f"[ao{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1,{tail}[out]")
    return ";\n".join(parts)


def measure(source: str | Path, pieces: list[dict], info: dict, tmp: Path) -> dict:
    """Loudness of the finished sound after cleaning (loudnorm's first pass)."""
    script = Path(tmp) / "voice.txt"
    script.write_text(_audio_graph(pieces, info.get("audio_index", 0),
                                   f"{CLEAN},loudnorm=I={TARGET}:TP={PEAK}:LRA=11:print_format=json"),
                      encoding="utf-8")
    out = subprocess.run([tool("ffmpeg"), "-hide_banner", "-nostats", "-i", str(source), "-/filter_complex", str(script),
                          "-map", "[out]", "-f", "null", "-"], capture_output=True, text=True, creationflags=NO_WINDOW)
    found = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", out.stderr)
    if out.returncode != 0 or not found:
        raise RuntimeError("Measuring the sound failed.\n\n" + out.stderr.strip()[-600:])
    return json.loads(found.group(0))


def chain(measured: dict, sample_rate: int) -> str:
    """The filters for the export (loudnorm's second pass, using the measurement)."""
    m = measured
    return (f"{CLEAN},loudnorm=I={TARGET}:TP={PEAK}:LRA=11:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
            f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:"
            f"linear=true,aresample={sample_rate}")


def preview_gain(source: str | Path, pieces: list[dict], info: dict, tmp: Path) -> float:
    """How much louder (dB) the preview should play after its compressor, to match the export."""
    m = measure(source, pieces, info, tmp)
    return round(TARGET - float(m["input_i"]), 2)
