"""One loaded video: listen once, then plan pieces and export as often as needed."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

import base64
import threading

import numpy as np

from . import captions, cuts, export, face, looks, media, saved, takes, transcribe, voice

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
        self.id: str | None = None   # for saving your work (see saved.py)
        self.reopened = False        # True when what was heard last time was used again

    def analyse(self, script: str | None = None, progress: Progress | None = None) -> None:
        say = progress or (lambda msg, frac: None)
        say("Opening the video…", 0.0)
        self.info = media.probe(self.path)
        say("Reading the sound…", 0.02)
        self.audio = media.load_audio(self.path, self.info["audio_index"])
        self.db = media.loudness(self.audio)
        try:
            self.id = saved.video_id(self.path)
            heard = saved.load_listen(self.id, script)
        except OSError:
            heard = None
        if heard:  # opened before: no need to listen again
            say("Opening your saved work…", 0.5)
            self.faces = heard.get("faces") or []
            self.lines = takes.analyse(heard["words"], script)
            self.reopened = True
            return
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
        if self.id:
            try:
                saved.save_listen(self.id, script, words, self.faces)
            except OSError:
                pass  # can't save (disk full?): it still works, it just listens again next time

    def to_json(self) -> dict:
        return {
            "file": str(self.path),
            "name": self.path.name,
            "duration": self.info["duration"],
            "width": self.info["width"],
            "height": self.info["height"],
            "id": self.id,
            "reopened": self.reopened,
            "saved_edit": saved.load_edit(self.id) if self.id else None,
            "wave": self.wave(),
            "wave_step": self.WAVE_STEP,
            "lines": [{
                "id": line.id,
                "chosen": line.chosen,
                "unsure": line.unsure,
                "takes": [{"text": tidy(t.text), "start": t.start, "end": t.end} for t in line.takes],
            } for line in self.lines],
        }

    WAVE_STEP = 0.02  # seconds per point of the sound wave the timeline draws

    def wave(self) -> str:
        """How loud the sound is every 20 ms, as 0-255 (quiet room = 0, loudest speech = 255), packed
        as base64 for the timeline. Built from the loudness the app already measured."""
        if self.db is None or not len(self.db):
            return ""
        per = max(1, round(self.WAVE_STEP / media.HOP))
        db = self.db[: len(self.db) // per * per].reshape(-1, per).max(axis=1)
        # close to how loud it really is (not decibels, which make the gaps between words look
        # nearly as tall as the words), a little lifted so soft words still show
        hi = np.percentile(self.db, 99.7)
        level = np.clip(10 ** ((db - hi) / 28), 0, 1)
        return base64.b64encode((level * 255).round().astype(np.uint8).tobytes()).decode("ascii")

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
        cap = None
        if (options.get("captions") or {}).get("on"):
            opt = captions.options(options["captions"])
            words = self.caption_words(selection, pieces, options.get("fixes"))
            cap = {"options": opt, "events": captions.chunk(words, int(opt["words"])), "srt": captions.srt(words)}
        upright = bool(options.get("upright")) and self.info["width"] > self.info["height"]
        part = (lambda f: progress(f / 2)) if (upright and progress) else progress
        out = export.export(self.path, pieces, self.info, part, target,
                            clear_voice=bool(options.get("voice")), captions=cap)
        if upright:  # a 9:16 copy for TikTok, Shorts and Reels, next to the finished video
            extra = out.with_name(f"{out.stem} (upright){out.suffix}")
            export.export(self.path, pieces, self.info, (lambda f: progress(0.5 + f / 2)) if progress else None,
                          extra, clear_voice=bool(options.get("voice")), captions=cap, upright=True)
        return out

    def caption_words(self, selection: dict, pieces: list[dict], fixes: dict | None = None) -> list[dict]:
        """Every word that's in the finished video, with its time in the finished video.
        fixes: {"line id:take": your corrected wording}."""
        fixes = fixes or {}
        source_words = []
        for line in self.lines:
            sel = selection.get(line.id) or selection.get(str(line.id)) or {"kept": True, "take": line.chosen}
            if not sel["kept"]:
                continue
            ws = line.takes[int(sel["take"])].words
            fix = fixes.get(f"{line.id}:{int(sel['take'])}")
            if fix:
                ws = captions.fix_words(ws, fix)
            source_words += ws
        out, offset = [], 0.0
        starts = []
        for p in pieces:
            starts.append(offset)
            offset += p["end"] - p["start"]
        for w in sorted(source_words, key=lambda w: w["start"]):
            mid = (w["start"] + w["end"]) / 2
            for k, p in enumerate(pieces):
                if p["start"] <= mid < p["end"]:
                    a = starts[k] + max(w["start"], p["start"]) - p["start"]
                    b = starts[k] + min(w["end"], p["end"]) - p["start"]
                    text = captions.clean_word(w["word"])
                    if text:
                        out.append({"text": text, "start": round(a, 3), "end": round(max(b, a + 0.05), 3), "piece": k})
                    break
        return sorted(out, key=lambda w: w["start"])

    def captions(self, selection: dict, gap: float, options: dict | None = None) -> dict:
        """The captions for the preview: timed captions and the layout, as the export will draw them."""
        options = options or {}
        opt = captions.options(options.get("captions"))
        pieces = self.pieces(selection, gap, options.get("edits"))
        words = self.caption_words(selection, pieces, options.get("fixes"))
        w, h = self.info["width"] // 2 * 2, self.info["height"] // 2 * 2
        return {"events": captions.chunk(words, int(opt["words"])), "options": opt,
                "layout": captions.layout(opt, w, h), "width": w, "height": h}

    def voice_gain(self, selection: dict, gap: float, options: dict | None = None) -> float:
        """For the preview of 'clear, even voice': how many dB louder to play it."""
        import tempfile
        options = options or {}
        pieces = self.pieces(selection, gap, options.get("edits"))
        with tempfile.TemporaryDirectory() as tmp:
            return voice.preview_gain(self.path, pieces, self.info, tmp)
