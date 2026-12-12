"""Where exactly to cut.

Whisper's word times can be off by a tenth of a second or so, so we also look
at the real loudness of the sound: a cut is never placed while the voice is
still sounding, and the "breathing room" is added around the real speech.
"""
from __future__ import annotations

import numpy as np

from .media import HOP

MAX_REACH_BACK = 0.4     # how far before Whisper's first word speech may really start
MAX_REACH_FORWARD = 0.6  # how far after Whisper's last word the voice may still be sounding
MAX_TRIM = 0.2          # how far inside Whisper's times the voice may really start or stop


def speech_threshold(db: np.ndarray) -> float:
    """Loudness above which we treat the sound as voice, worked out from this recording."""
    noise = float(np.percentile(db, 10))
    speech = float(np.percentile(db, 95))
    return noise + 0.25 * (speech - noise)


def _idx(t: float, n: int) -> int:
    return int(min(max(round(t / HOP), 0), n - 1))


def speech_edges(start: float, end: float, db: np.ndarray, th: float,
                 lo: float, hi: float) -> tuple[float, float]:
    """Widen [start, end] to where the voice really begins and ends, staying inside [lo, hi]."""
    n = len(db)
    i = _idx(start, n)
    if db[i] <= th:
        # Whisper started early: move on to where the voice actually begins (but not far)
        stop = _idx(min(end, start + MAX_TRIM), n)
        while i < stop and db[i] <= th:
            i += 1
        if db[i] <= th:
            i = _idx(start, n)
    stop = _idx(max(lo, start - MAX_REACH_BACK), n)
    while i > stop and db[i - 1] > th:
        i -= 1
    j = _idx(end, n)
    if db[j - 1] <= th:
        # Whisper ended late: move back to where the voice actually stops (but not far)
        stop = _idx(max(start, end - MAX_TRIM), n)
        while j > stop and db[j - 1] <= th:
            j -= 1
        if db[j - 1] <= th:
            j = _idx(end, n)
    stop = _idx(min(hi, end + MAX_REACH_FORWARD), n)
    while j < stop and db[j] > th:
        j += 1
    return i * HOP, j * HOP


def plan_pieces(spans: list[tuple[float, float, list[int]]], all_speech: list[tuple[float, float]],
                db: np.ndarray, gap: float, duration: float, fps: float) -> list[dict]:
    """spans: (start, end, line ids) of each kept stretch of speech, from Whisper's words.
    all_speech: (start, end) of every utterance, kept or not, so we never take a bite out of a neighbour.
    gap: the pause, in seconds, to leave between one kept sentence and the next. Half goes after
    a sentence and half before the next one. A pause is never made longer than it really was.
    Returns pieces [{start, end, lines}] in time order, with no overlaps."""
    th = speech_threshold(db)
    others = sorted(all_speech)
    half = gap / 2
    pieces = []
    for start, end, line_ids in sorted(spans):
        prev_end = max((e for s, e in others if e <= start + 1e-6 and s < start - 1e-6), default=0.0)
        next_start = min((s for s, e in others if s >= end - 1e-6 and e > end + 1e-6), default=duration)
        on, off = speech_edges(start, end, db, th, prev_end, next_start)
        # never reach further than halfway towards a neighbouring bit of speech
        lo = max(0.0, (prev_end + on) / 2) if prev_end else 0.0
        hi = min(duration, (off + next_start) / 2) if next_start < duration else duration
        a, b = max(lo, on - half), min(hi, off + half)
        # line up with picture frames so sound and picture stay together (nearest frame,
        # but never into the voice itself)
        a2, b2 = round(a * fps) / fps, round(b * fps) / fps
        a = a2 if a2 <= on else np.floor(a * fps + 1e-6) / fps
        b = b2 if b2 >= off else np.ceil(b * fps - 1e-6) / fps
        b = min(duration, b)
        pieces.append({"start": round(float(a), 4), "end": round(float(b), 4), "lines": list(line_ids)})
    merged: list[dict] = []
    for p in pieces:
        if merged and p["start"] <= merged[-1]["end"] + 0.05:
            merged[-1]["end"] = max(merged[-1]["end"], p["end"])
            merged[-1]["lines"] += p["lines"]
        else:
            merged.append(p)
    return merged
