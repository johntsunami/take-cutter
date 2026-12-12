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
SNAP = 0.06              # look this far either side for the quietest spot to cut at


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


def _quietest(t: float, lo: float, hi: float, db: np.ndarray) -> float:
    a, b = max(lo, t - SNAP), min(hi, t + SNAP)
    if b <= a:
        return min(max(t, lo), hi)
    ia, ib = _idx(a, len(db)), _idx(b, len(db))
    if ib <= ia:
        return t
    k = ia + int(np.argmin(db[ia: ib + 1]))
    return min(max(k * HOP, lo), hi)


def plan_pieces(spans: list[tuple[float, float, int]], all_speech: list[tuple[float, float]],
                db: np.ndarray, padding: float, duration: float, fps: float) -> list[dict]:
    """spans: (start, end, line id) of each kept take, from Whisper's words.
    all_speech: (start, end) of every utterance, kept or not, so we never take a bite out of a neighbour.
    Returns pieces [{start, end, lines}] in time order, with no overlaps."""
    th = speech_threshold(db)
    others = sorted(all_speech)
    pieces = []
    for start, end, line_id in sorted(spans):
        prev_end = max((e for s, e in others if e <= start + 1e-6 and s < start - 1e-6), default=0.0)
        next_start = min((s for s, e in others if s >= end - 1e-6 and e > end + 1e-6), default=duration)
        on, off = speech_edges(start, end, db, th, prev_end, next_start)
        # never reach further than halfway towards a neighbouring bit of speech
        lo = max(0.0, (prev_end + on) / 2) if prev_end else 0.0
        hi = min(duration, (off + next_start) / 2) if next_start < duration else duration
        a = _quietest(max(lo, on - padding), lo, on, db)
        b = _quietest(min(hi, off + padding), off, hi, db)
        # line up with picture frames so sound and picture stay together
        a = np.floor(a * fps + 1e-6) / fps
        b = min(duration, np.ceil(b * fps - 1e-6) / fps)
        pieces.append({"start": round(float(a), 4), "end": round(float(b), 4), "lines": [line_id]})
    merged: list[dict] = []
    for p in pieces:
        if merged and p["start"] <= merged[-1]["end"] + 0.05:
            merged[-1]["end"] = max(merged[-1]["end"], p["end"])
            merged[-1]["lines"] += p["lines"]
        else:
            merged.append(p)
    return merged
