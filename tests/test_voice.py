"""'Clear, even voice': the export lands at -14 LUFS with peaks no higher than -1 dB, whether the
recording was quiet or loud; without the switch the sound is left as it was."""
import re
import subprocess

import pytest

from takecutter import export, media

DUR = 8


def loudness(path):
    err = subprocess.run([media.tool("ffmpeg"), "-hide_banner", "-nostats", "-i", str(path), "-map", "0:a:0",
                          "-af", "ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True).stderr
    summary = err[err.rindex("Summary:"):]
    i = float(re.search(r"I:\s+(-?[\d.]+) LUFS", summary).group(1))
    peak = float(re.search(r"Peak:\s+(-?[\d.]+) dBFS", summary).group(1))
    return i, peak


@pytest.fixture(scope="module", params=[0.03, 0.6], ids=["quiet", "loud"])
def recording(request, tmp_path_factory):
    """A voice-like sound (a buzzy tone that goes up and down in loudness) with some hum and hiss."""
    vol = request.param
    path = tmp_path_factory.mktemp("voice") / "talk.mp4"
    speech = (f"aevalsrc='{vol}*(0.6+0.4*sin(2*PI*1.7*t))*(gt(sin(2*PI*0.6*t),-0.3))*"
              f"(sin(2*PI*180*t)+0.5*sin(2*PI*360*t)+0.3*sin(2*PI*720*t))"
              f"+0.02*sin(2*PI*50*t)+0.004*(random(0)-0.5)':s=48000:d={DUR}")
    subprocess.run([media.tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=gray:s=320x240:r=30:d={DUR}",
                    "-f", "lavfi", "-i", speech, "-c:v", "libx264", "-c:a", "aac", "-b:a", "256k", "-shortest", str(path)],
                   check=True)
    return path


def test_clear_voice_reaches_the_target(recording, tmp_path):
    info = media.probe(recording)
    pieces = [{"start": 0.5, "end": 3.5, "lines": [0]}, {"start": 4.0, "end": 7.5, "lines": [1]}]
    before, _ = loudness(recording)
    plain = export.export(recording, pieces, info, target=tmp_path / "plain.mp4")
    clear = export.export(recording, pieces, info, target=tmp_path / "clear.mp4", clear_voice=True)
    i_plain, _ = loudness(plain)
    i, peak = loudness(clear)
    assert abs(i_plain - before) < 1.5           # switch off: sound left as it was
    assert abs(i - (-14)) <= 1.0, i              # switch on: -14 LUFS
    assert peak <= -0.5, peak                     # and no peaks above about -1 dB
    assert abs(media.probe(clear)["duration"] - 6.5) < 0.1
