"""Make a short test recording with a known answer.

A Windows voice reads some lines with pauses, a false start, a repeated
sentence and a quiet practice run. Because we place every line ourselves,
we know exactly where each one starts and ends, so tests can check that the
app's cuts land in the right places.

Writes <out>.mp4 and <out>.truth.json.
Usage:  python tools/make_test_video.py  out/test_take.mp4
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np

RATE = 22050

# (line id, text, loudness change in dB, speaking-speed change, pause after in seconds, keep?)
SCRIPT = [
    ("intro", "Welcome to this short video about growing tomatoes at home.", 0, 0, 4.0, True),
    ("sun", "The most important thing", 0, 0, 1.5, False),  # false start
    ("sun", "The most important thing is plenty of sunlight every single day.", 0, 0, 2.0, False),
    ("sun", "The most important thing is plenty of sunlight every day.", 0, 0, 5.0, True),
    ("water", "Water them deeply twice a week.", -16, 2, 2.0, False),  # quiet practice run
    ("water", "Water them deeply twice a week, early in the morning.", 0, 0, 3.0, True),
    ("outro", "Thanks for watching, and happy gardening.", 0, 0, 2.0, True),
]
LEAD_IN = 1.5

PS_SPEAK = r"""
param([string]$Text, [int]$Rate, [string]$Out)
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.SelectVoice('Microsoft David Desktop')
$s.Rate = $Rate
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(22050, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
$s.SetOutputToWaveFile($Out, $fmt)
$s.Speak($Text)
$s.Dispose()
"""


def speak(text: str, rate: int, workdir: Path, n: int) -> np.ndarray:
    ps1 = workdir / "speak.ps1"
    ps1.write_text(PS_SPEAK, encoding="utf-8")
    out = workdir / f"line{n}.wav"
    subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1),
         "-Text", text, "-Rate", str(rate), "-Out", str(out)],
        check=True, capture_output=True,
    )
    with wave.open(str(out)) as w:
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    # trim the voice's own leading/trailing silence so we know exactly where speech is
    loud = np.flatnonzero(np.abs(data) > 0.01)
    return data[loud[0]: loud[-1] + 1]


def build(out_mp4: Path) -> dict:
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(7)
    pieces: list[np.ndarray] = [np.zeros(int(LEAD_IN * RATE), np.float32)]
    t = LEAD_IN
    truth = []
    with tempfile.TemporaryDirectory() as tmp:
        for n, (line_id, text, gain_db, rate, pause, keep) in enumerate(SCRIPT):
            audio = speak(text, rate, Path(tmp), n) * (10 ** (gain_db / 20))
            dur = len(audio) / RATE
            truth.append({"line": line_id, "text": text, "start": round(t, 3),
                          "end": round(t + dur, 3), "keep": keep})
            pieces += [audio, np.zeros(int(pause * RATE), np.float32)]
            t += dur + int(pause * RATE) / RATE
    track = np.concatenate(pieces)
    track += rng.normal(0, 10 ** (-60 / 20), len(track)).astype(np.float32)  # faint room hiss
    wav = out_mp4.with_suffix(".wav")
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(track, -1, 1) * 32767).astype(np.int16).tobytes())
    duration = len(track) / RATE
    # a moving test picture with a running clock, so jumps are visible on screen
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error",
         "-f", "lavfi", "-i", f"testsrc=size=1280x720:rate=30:duration={duration:.3f}",
         "-i", str(wav), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
         "-shortest", str(out_mp4)],
        check=True,
    )
    wav.unlink()
    info = {"duration": round(duration, 3), "lines": truth}
    out_mp4.with_suffix(".truth.json").write_text(json.dumps(info, indent=2))
    return info


if __name__ == "__main__":
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "out/test_take.mp4")
    print(json.dumps(build(target), indent=2))
