"""One loaded video: listen once, then plan pieces and export as often as needed."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

import threading

from . import cuts, export, face, looks, media, takes, transcribe, voice

Progress = Callable[[str, float], None]


def tidy(text: str) -> str:
    """Make Whisper's text read nicely: capital first letter, no dangling comma."""
    text = text.strip().rstrip(",;:-")
    return text[:1].upper() + text[1:]


class Project:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.info: dict = {}
        self.lines: list[takes.Line] = []
        self.db = None
        self.audio = None
        self.faces: list = []   # where the face is over time (see face.track)

    def analyse(self, script: str | None = None, progress: Progress | None = None) -> None:
        say = progress or (lambda msg, frac: None)
        say("Opening the video…", 0.0)
        self.info = media.probe(self.path)
        say("Reading the sound…", 0.02)
        self.audio = media.load_audio(self.path, self.info["audio_index"])
        self.db = media.loudness(self.audio)
        # find the face at the same time as listening (it's quick, and on its own thread)
        def find_faces():
            try:
                self.faces = face.track(self.path, self.info)
            except Exception:  # noqa: BLE001 - no face found just means zooms aim at the middle
                self.faces = []
        finder = threading.Thread(target=find_faces, daemon=True)
        finder.start()
        say("Loading the listening model…", 0.05)
        transcribe.model()
        clear = media.load_audio(self.path, self.info["audio_index"], even=True)
        words = transcribe.transcribe(clear, lambda f: say("Listening to what you said…", 0.05 + 0.93 * f), script)
        del clear
        say("Finding retakes…", 0.99)
        words = cuts.fix_stray_words(words, self.db, cuts.speech_threshold(self.db))
        self.lines = takes.analyse(words, script)
        finder.join()

    def to_json(self) -> dict:
        return {
            "file": str(self.path),
            "name": self.path.name,
            "duration": self.info["duration"],
            "lines": [{
                "id": line.id,
                "chosen": line.chosen,
                "unsure": line.unsure,
                "takes": [{"text": tidy(t.text), "start": t.start, "end": t.end} for t in line.takes],
            } for line in self.lines],
        }

    def default_selection(self) -> dict[int, dict]:
        return {line.id: {"kept": True, "take": line.chosen} for line in self.lines}

    def _spans(self, selection: dict) -> list[tuple[float, float, list[int]]]:
        kept = []
        for line in self.lines:
            sel = selection.get(line.id) or selection.get(str(line.id)) or {"kept": True, "take": line.chosen}
            if sel["kept"]:
                kept.append((line.takes[int(sel["take"])], line.id))
        return takes.kept_spans(kept, [t for line in self.lines for t in line.takes])

    def _all_speech(self) -> list[tuple[float, float]]:
        return [(t.start, t.end) for line in self.lines for t in line.takes]

    def pieces(self, selection: dict, gap: float, edits: dict | None = None,
               clip_looks: dict | None = None) -> list[dict]:
        """The clips of the finished video, each with its camera move ("look").
        clip_looks: {clip key: {"look": name, "zoom": 1.3, "face": [x, y]}}; "face" is where you
        clicked to aim the zooms, otherwise the face the app found during this clip is used."""
        base = cuts.plan_pieces(self._spans(selection), self._all_speech(), self.db, gap,
                                self.info["duration"], self.info["fps"])
        edits = edits or {}
        out = cuts.apply_edits(base, edits.get("removed"), edits.get("splits"), self.info["fps"])
        clip_looks = clip_looks or {}
        for p in out:
            choice = clip_looks.get(p["key"]) or {}
            found = face.point(self.faces, p["start"], p["end"])
            aim = tuple(choice["face"]) if choice.get("face") else found
            p["face"] = {"x": (aim or looks.DEFAULT_FACE)[0], "y": (aim or looks.DEFAULT_FACE)[1],
                         "how": "you" if choice.get("face") else "found" if found else "guess"}
            p["look"] = looks.resolve(choice, aim, p["end"] - p["start"], int(p["key"].split(":")[0]) % 2 == 0)
        return out

    def take_range(self, line_id: int, take: int, gap: float) -> dict:
        t = self.lines[line_id].takes[take]
        return cuts.plan_pieces([(t.start, t.end, [line_id])], self._all_speech(), self.db, gap,
                                self.info["duration"], self.info["fps"])[0]

    def export(self, selection: dict, gap: float, options: dict | bool | None = None,
               progress: Callable[[float], None] | None = None, target: Path | None = None) -> Path:
        """options: {"edits": {"removed": [...], "splits": [...]}, "zoom": bool}.
        (A plain True/False still means "slight zoom on every other clip".)"""
        if not isinstance(options, dict):
            options = {"zoom": bool(options)}
        clip_looks = options.get("looks")
        if options.get("zoom") and not clip_looks:  # the old "slight zoom on every other clip"
            keys = [p["key"] for p in self.pieces(selection, gap, options.get("edits"))]
            clip_looks = {k: {"look": "slight"} for k in keys[1::2]}
        pieces = self.pieces(selection, gap, options.get("edits"), clip_looks)
        return export.export(self.path, pieces, self.info, progress, target,
                             clear_voice=bool(options.get("voice")))

    def voice_gain(self, selection: dict, gap: float, options: dict | None = None) -> float:
        """For the preview of 'clear, even voice': how many dB louder to play it."""
        import tempfile
        options = options or {}
        pieces = self.pieces(selection, gap, options.get("edits"))
        with tempfile.TemporaryDirectory() as tmp:
            return voice.preview_gain(self.path, pieces, self.info, tmp)
