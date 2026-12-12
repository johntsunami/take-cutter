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


def fix_stray_words(words: list[dict], db: np.ndarray, th: float) -> list[dict]:
    """The listener sometimes stamps the first word after a long pause too early, in the silence
    ("This ... whole possession" with "This" placed 6 s before the voice starts). A word that lies
    mostly in silence is moved to where the voice next starts, just before the following word."""
    n = len(db)
    out = [dict(w) for w in words]
    for k, w in enumerate(out):
        a, b = _idx(w["start"], n), max(_idx(w["end"], n), _idx(w["start"], n) + 1)
        # mostly silent, and not the last word of a sentence (those can trail off quietly)
        if a >= n or (db[a:b] >= th).mean() >= 0.4 or w["word"].strip()[-1:] in ".?!":
            continue
        nxt = out[k + 1] if k + 1 < len(out) else None
        if nxt is None:
            continue
        # where the voice of the next word starts: walk back from it through the sound
        j = _idx(nxt["start"], n)
        ahead = np.nonzero(db[j:j + 30] >= th)[0]
        if not len(ahead):
            continue
        j += int(ahead[0])
        while j > b and db[j - 1] >= th:
            j -= 1
        onset = j * HOP
        if j <= b or onset > nxt["start"] + 0.05:
            continue
        length = min(w["end"] - w["start"], max(0.05, nxt["start"] - onset))
        w["start"], w["end"] = round(onset, 3), round(min(nxt["start"], onset + length), 3)
    return out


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


LONG_SILENCE = 1.2  # silence this long inside a kept stretch is dead air, not a natural pause


def split_dead_air(spans, db: np.ndarray, th: float):
    """Split kept stretches where you went quiet for LONG_SILENCE or more (e.g. you said a word,
    stopped to think, then carried on). Each part then gets the usual pause, so dead air is
    shortened; normal short pauses inside a sentence are left alone."""
    out = []
    for start, end, ids in spans:
        a = start
        for s, e in quiet_runs(db, th, start, end):
            if e - s >= LONG_SILENCE and s > a + 0.15 and e < end - 0.15:
                out.append((a, s, ids))
                a = e
        out.append((a, end, ids))
    return out


def apply_edits(pieces: list[dict], removed: list, splits: list, fps: float, min_len: float = 0.12) -> list[dict]:
    """Your own changes on the timeline, in the original video's seconds:
    removed - stretches cut out by trimming a clip's edge or deleting part of a clip;
    splits  - places where a clip is split in two.
    Every clip gets a key ("first line:part") that stays the same while you edit around it."""
    removed = sorted((float(a), float(b)) for a, b in removed or [] if b > a)
    splits = sorted(float(t) for t in splits or [])
    out = []
    for p in pieces:
        parts = [(p["start"], p["end"])]
        for a, b in removed:
            nxt = []
            for s, e in parts:
                if b <= s or a >= e:
                    nxt.append((s, e))
                    continue
                if a > s:
                    nxt.append((s, a))
                if b < e:
                    nxt.append((b, e))
            parts = nxt
        cut = []
        for s, e in parts:
            for t in splits:
                if s + min_len <= t <= e - min_len:
                    cut.append((s, t))
                    s = t
            cut.append((s, e))
        cut = [(round(round(s * fps) / fps, 4), round(round(e * fps) / fps, 4)) for s, e in cut]
        cut = [(s, e) for s, e in cut if e - s >= min_len]
        whole = len(cut) == 1 and abs(cut[0][0] - p["start"]) < 1e-3 and abs(cut[0][1] - p["end"]) < 1e-3
        for k, (s, e) in enumerate(cut):
            out.append({"start": s, "end": e, "lines": p["lines"], "whole": whole,
                        "base": [p["start"], p["end"]], "key": f"{p['lines'][0]}:{k}"})
    # "whole" (deleting it removes its lines from the list) only if no other clip shares a line
    uses: dict = {}
    for p in out:
        for line in p["lines"]:
            uses[line] = uses.get(line, 0) + 1
    for p in out:
        p["whole"] = p["whole"] and all(uses[line] == 1 for line in p["lines"])
    return out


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
    for start, end, line_ids in split_dead_air(sorted(spans), db, th):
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
