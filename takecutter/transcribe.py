"""Listening: turn the sound into words with times, entirely on this computer."""
from __future__ import annotations

import os
import re
from typing import Callable

import numpy as np

from .media import SAMPLE_RATE, app_root

_model = None


def model():
    global _model
    if _model is None:
        from faster_whisper import WhisperModel
        path = app_root() / "models" / "small.en"
        if not (path / "model.bin").exists():
            raise RuntimeError("The listening model is missing. The app's files may be incomplete; try reinstalling.")
        _model = WhisperModel(str(path), device="cpu", compute_type="int8",
                              cpu_threads=max(1, (os.cpu_count() or 4) - 1))
    return _model


def names_in(script: str | None) -> str | None:
    """Words from a pasted script that the listener should expect: names and other capitalised
    words (at the start of a sentence only long ones, so "The" or "After" don't count)."""
    if not script:
        return None
    found: list[str] = []
    for m in re.finditer(r"(^|[.!?]\s+|\s)([A-Z][\w'-]+)", script.strip(), flags=re.M):
        starts_sentence = not m.group(1).isspace() or m.group(1) == ""
        w = m.group(2)
        if starts_sentence and len(w) < 7:
            continue
        if w not in found and w.lower() not in {"i", "i'm", "i'll", "i've", "i'd"}:
            found.append(w)
    return " ".join(found[:60]) or None


def transcribe(audio: np.ndarray, progress: Callable[[float], None] | None = None,
               script: str | None = None) -> list[dict]:
    duration = len(audio) / SAMPLE_RATE
    segments, _ = model().transcribe(
        audio,
        language="en",
        beam_size=5,
        word_timestamps=True,
        # Retakes repeat the same words; don't let earlier text steer the next guess,
        # or the repeat can get skipped.
        condition_on_previous_text=False,
        # Skip long silences so the model doesn't invent words in them.
        # Softly said words count as speech too (tested on a real recording: the default
        # setting dropped quiet names and endings).
        vad_filter=True,
        vad_parameters={"threshold": 0.25, "min_silence_duration_ms": 400, "speech_pad_ms": 200},
        hotwords=names_in(script),
    )
    words: list[dict] = []
    for seg in segments:
        for w in seg.words or []:
            words.append({"word": w.word.replace("\ufffd", ""), "start": round(w.start, 3), "end": round(w.end, 3),
                          "prob": round(w.probability, 3)})
        if progress and duration:
            progress(min(1.0, seg.end / duration))
    if progress:
        progress(1.0)
    return words
