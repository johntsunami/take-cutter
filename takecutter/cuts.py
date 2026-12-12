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


MIN_SILENCE = 0.1    # a quiet stretch this long is a real break between two bits of speech
LOOK_INSIDE = 0.35   # Whisper's time can be this far inside the real break...
LOOK_OUTSIDE = 0.6   # ...or this far outside it


def quiet_runs(db: np.ndarray, th: float, a: float, b: float) -> list[tuple[float, float]]:
    """Quiet stretches (at least MIN_SILENCE long) that touch the window [a, b], at full length."""
    n = len(db)
    quiet = db <= th
    i, end = _idx(a, n), _idx(b, n)
    runs = []
    while i <= end:
        if quiet[i]:
            s = i
            while s > 0 and quiet[s - 1]:
                s -= 1
            e = i
            while e < n - 1 and quiet[e + 1]:
                e += 1
            if (e - s + 1) * HOP >= MIN_SILENCE:
                runs.append((s * HOP, (e + 1) * HOP))
            i = e + 1
        else:
            i += 1
    return runs


def _nearest(runs, t):
    def dist(r):
        return 0.0 if r[0] <= t <= r[1] else min(abs(t - r[0]), abs(t - r[1]))
    return min(runs, key=dist) if runs else None


def real_break_before(start: float, end: float, db: np.ndarray, th: float):
    """The real silence just before this speech: (where it starts, where the voice begins)."""
    r = _nearest(quiet_runs(db, th, start - LOOK_OUTSIDE, min(end, start + LOOK_INSIDE)), start)
    return r if r and r[1] < end - 0.05 else None


def real_break_after(start: float, end: float, db: np.ndarray, th: float):
    """The real silence just after this speech: (where the voice stops, where the silence ends)."""
    r = _nearest(quiet_runs(db, th, max(start, end - LOOK_INSIDE), end + LOOK_OUTSIDE), end)
    return r if r and r[0] > start + 0.05 else None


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
        # Whisper's times can be off right where you restart a sentence, so use the real
        # silence in the sound when there is one close by.
        before = real_break_before(start, end, db, th)
        if before:
            lo, on = (before[0] if before[0] > 0 else 0.0), before[1]
        after = real_break_after(start, end, db, th)
        if after:
            off, hi = after[0], min(duration, after[1])
        a, b = max(lo, on - half), min(hi, off + half)
        # line up with picture frames so sound and picture stay together (nearest frame,
        # but never into the voice itself)
        a2, b2 = round(a * fps) / fps, round(b * fps) / fps
        a = a2 if lo - 1e-6 <= a2 <= on else (np.ceil(a * fps - 1e-6) / fps if a2 < lo else np.floor(a * fps + 1e-6) / fps)
        b = b2 if off <= b2 <= hi + 1e-6 else (np.floor(b * fps + 1e-6) / fps if b2 > hi else np.ceil(b * fps - 1e-6) / fps)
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
