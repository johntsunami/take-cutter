"""One loaded video: listen once, then plan pieces and export as often as needed."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from . import cuts, export, media, takes, transcribe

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

    def analyse(self, script: str | None = None, progress: Progress | None = None) -> None:
        say = progress or (lambda msg, frac: None)
        say("Opening the video…", 0.0)
        self.info = media.probe(self.path)
        say("Reading the sound…", 0.02)
        self.audio = media.load_audio(self.path, self.info["audio_index"])
        self.db = media.loudness(self.audio)
        say("Loading the listening model…", 0.05)
        transcribe.model()
        words = transcribe.transcribe(self.audio, lambda f: say("Listening to what you said…", 0.05 + 0.93 * f))
        say("Finding retakes…", 0.99)
        self.lines = takes.analyse(words, script)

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

    def pieces(self, selection: dict, gap: float) -> list[dict]:
        return cuts.plan_pieces(self._spans(selection), self._all_speech(), self.db, gap,
                                self.info["duration"], self.info["fps"])

    def take_range(self, line_id: int, take: int, gap: float) -> dict:
        t = self.lines[line_id].takes[take]
        return cuts.plan_pieces([(t.start, t.end, [line_id])], self._all_speech(), self.db, gap,
                                self.info["duration"], self.info["fps"])[0]

    def export(self, selection: dict, gap: float, zoom: bool,
               progress: Callable[[float], None] | None = None, target: Path | None = None) -> Path:
        return export.export(self.path, self.pieces(selection, gap), self.info, zoom, progress, target)
