"""Make the finished video from the kept pieces. The original file is only read."""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path
from typing import Callable

from . import captions as caps
from . import looks, voice
from .media import NO_WINDOW, tool
_running: dict = {}  # the export in progress, so quitting the app can stop it cleanly


def cancel() -> None:
    """Stop an export in progress and remove its half-made file."""
    proc, target = _running.get("proc"), _running.get("target")
    if proc and proc.poll() is None:
        proc.kill()
        proc.wait()
        if target:
            Path(target).unlink(missing_ok=True)


def output_path(source: Path) -> Path:
    candidate = source.with_name(f"{source.stem} - cut{source.suffix}")
    n = 2
    while candidate.exists():
        candidate = source.with_name(f"{source.stem} - cut ({n}){source.suffix}")
        n += 1
    return candidate


def video_settings(info: dict) -> list[str]:
    """Encoder settings that keep the original's look: same size and frame rate, very high quality.

    Ordinary videos: H.264, which plays everywhere. 10-bit or HDR videos (e.g. iPhone HDR):
    10-bit HEVC with the same colour information, so bright HDR footage doesn't turn dull.
    """
    if info.get("ten_bit"):
        out = ["-c:v", "libx265", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p10le",
               "-tag:v", "hvc1", "-x265-params", "log-level=error"]
    else:
        out = ["-c:v", "libx264", "-crf", "17", "-preset", "medium", "-pix_fmt", "yuv420p"]
    names = {"color_primaries": "-color_primaries", "color_transfer": "-color_trc",
             "color_space": "-colorspace", "color_range": "-color_range"}
    for key, value in info.get("color", {}).items():
        out += [names[key], value]
    return out + ["-fps_mode", "passthrough"]


def upright_size(info: dict) -> tuple[int, int, int]:
    """For the upright (9:16) copy of a sideways video: (crop width, output width, output height).
    The full height is kept; it's only made smaller (to 1080x1920) if it's bigger than that."""
    h = info["height"] // 2 * 2
    cw = int(h * 9 / 16) // 2 * 2   # rounded down to an even number (the window does the same)
    return (cw, 1080, 1920) if h > 1920 else (cw, cw, h)


def face_on_screen(p: dict) -> float:
    """Where the face is across the picture (0-1) after the clip's zoom."""
    look, fx = p.get("look"), (p.get("face") or {}).get("x", 0.5)
    if not look or looks.is_plain(look):
        return fx
    z = look["depth"] if look.get("ax1", look["ax"]) != look["ax"] else look["z1"]
    ax = (look["ax"] + look.get("ax1", look["ax"])) / 2     # a drift: aim at the middle of it
    return (fx - ax * (1 - 1 / z)) * z


def filter_graph(pieces: list[dict], info: dict, audio_tail: str | None = None, video_tail: str | None = None,
                 upright: bool = False) -> str:
    n = len(pieces)
    w, h = info["width"] // 2 * 2, info["height"] // 2 * 2
    sar = info["sar"].replace(":", "/")
    parts = [f"[0:v:0]split={n}" + "".join(f"[v{i}]" for i in range(n)),
             f"[0:a:{info.get('audio_index', 0)}]asplit={n}" + "".join(f"[a{i}]" for i in range(n))]
    for i, p in enumerate(pieces):
        v = f"[v{i}]trim=start={p['start']:.4f}:end={p['end']:.4f},setpts=PTS-STARTPTS"
        look = p.get("look")
        if look and not looks.is_plain(look):
            v += f",{looks.filter(look, w, h, info['fps'])},setsar={sar}"
        elif (w, h) != (info["width"], info["height"]):
            v += f",scale={w}:{h},setsar={sar}"
        if upright:  # a 9:16 window around the face
            cw, ow, oh = upright_size(info)
            x = min(max(face_on_screen(p) * w - cw / 2, 0), w - cw)
            v += f",crop={cw}:{h}:{round(x)}:0" + (f",scale={ow}:{oh}:flags=lanczos" if (ow, oh) != (cw, h) else "") + ",setsar=1"
        parts.append(v + f"[vo{i}]")
        parts.append(f"[a{i}]atrim=start={p['start']:.4f}:end={p['end']:.4f},asetpts=PTS-STARTPTS[ao{i}]")
    v_out = "[cv]" if video_tail else "[outv]"
    a_out = "[joined]" if audio_tail else "[outa]"
    parts.append("".join(f"[vo{i}][ao{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1{v_out}{a_out}")
    if video_tail:  # e.g. the captions, drawn on the joined-up picture (after any zoom, so they stay put)
        parts.append(f"[cv]{video_tail}[outv]")
    if audio_tail:  # e.g. the clear-voice filters, on the joined-up sound
        parts.append(f"[joined]{audio_tail}[outa]")
    return ";\n".join(parts)


def export(source: str | Path, pieces: list[dict], info: dict,
           progress: Callable[[float], None] | None = None, target: Path | None = None,
           clear_voice: bool = False, captions: dict | None = None, upright: bool = False) -> Path:
    """captions: {"options", "events", "srt"} (see captions.py) to burn in captions and save an .srt."""
    source = Path(source).resolve()
    if not pieces:
        raise RuntimeError("Nothing is kept, so there is nothing to export.")
    target = Path(target).resolve() if target else output_path(source)
    if target.resolve() == source.resolve():
        raise RuntimeError("Refusing to write over the original video.")
    total = sum(p["end"] - p["start"] for p in pieces)
    with tempfile.TemporaryDirectory() as tmp:
        tail = None
        if clear_voice:
            if progress:
                progress(0.0)
            measured = voice.measure(source, pieces, info, Path(tmp))
            tail = voice.chain(measured, int(info.get("sample_rate") or 48000))
        vtail = None
        if captions:
            w, h = info["width"] // 2 * 2, info["height"] // 2 * 2
            if upright:
                _, w, h = upright_size(info)
            hdr = info.get("color", {}).get("color_transfer", "") if info.get("hdr") else ""
            (Path(tmp) / "captions.ass").write_text(caps.ass(captions["events"], captions["options"], w, h, hdr),
                                                     encoding="utf-8")
            caps.copy_fonts(Path(tmp))
            vtail = "ass=captions.ass:fontsdir=fonts"
        script = Path(tmp) / "pieces.txt"
        script.write_text(filter_graph(pieces, info, tail, vtail, upright), encoding="utf-8")
        cmd = [tool("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-nostats",
               "-i", str(source), "-/filter_complex", str(script),
               "-map", "[outv]", "-map", "[outa]",
               *video_settings(info),
               "-c:a", "aac", "-b:a", "256k",
               "-map_metadata", "0", "-movflags", "+faststart",
               "-progress", "pipe:1", str(target)]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                creationflags=NO_WINDOW, cwd=tmp)
        _running.update(proc=proc, target=target)
        for line in proc.stdout:
            if line.startswith("out_time_us=") and progress and total:
                try:
                    progress(min(0.99, int(line.split("=")[1]) / 1e6 / total))
                except ValueError:
                    pass
        err = proc.stderr.read()
        code = proc.wait()
        _running.clear()
        if code != 0:
            target.unlink(missing_ok=True)
            raise RuntimeError("Making the finished video failed.\n\n" + err.strip()[-800:])
    if captions and captions.get("srt") and not upright:
        target.with_suffix(".srt").write_text(captions["srt"], encoding="utf-8")
    if progress:
        progress(1.0)
    return target
