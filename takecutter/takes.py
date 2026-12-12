"""Turn a list of timed words into lines and takes, and pick which take to keep.

Words are dicts: {"word": str, "start": float, "end": float, "prob": float}.

- An *utterance* is a run of words without a long pause or a sentence end.
- A *line* is one thing you meant to say. Each utterance that says (part of)
  the same thing again is another *take* of that line.
- For each line we keep the last complete take.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

PAUSE_SPLIT = 0.7         # seconds of silence that always starts a new utterance
SAME_LINE = 0.6           # how alike two takes must be to count as the same line
LOOKBACK_LINES = 4        # compare with this many recent lines
LOOKBACK_SECONDS = 120.0  # ...said within this many seconds
SENTENCE_PAUSE = 1.2      # a pause this short, not after a full stop, is part of the sentence
COMPLETE_SHARE = 0.8      # a take is "complete" if it has 80% of the longest take's words


def tokens(text: str) -> list[str]:
    return [t for t in re.sub(r"[^a-z0-9' ]+", " ", text.lower()).replace("'", "").split() if t]


@dataclass
class Utterance:
    id: int
    words: list[dict]

    @property
    def start(self) -> float:
        return self.words[0]["start"]

    @property
    def end(self) -> float:
        return self.words[-1]["end"]

    @property
    def text(self) -> str:
        return " ".join(w["word"].strip() for w in self.words).strip()

    @property
    def toks(self) -> list[str]:
        return tokens(self.text)

    @property
    def prob(self) -> float:
        return sum(w.get("prob", 1.0) for w in self.words) / len(self.words)


@dataclass
class Line:
    id: int
    takes: list[Utterance] = field(default_factory=list)
    script_index: int | None = None
    chosen: int = 0            # index into takes
    unsure: list[str] = field(default_factory=list)  # plain-language reasons
    match_scores: list[float] = field(default_factory=list)  # how alike each extra take was

    @property
    def end(self) -> float:
        return self.takes[-1].end


RESTART_MATCH = 0.7       # how closely a quick restart must repeat the abandoned attempt


def _word_token(w: dict) -> str:
    return "".join(tokens(w["word"]))


def split_restarts(words: list[dict]) -> list[list[dict]]:
    """Split where you stopped and started a sentence again with hardly any pause.

    "today I want to talk about tomatoes and | today I want to talk about growing tomatoes"
    The second attempt starts with the same word as the first and mostly repeats it.
    A phrase that just happens to come up twice doesn't count, because what follows differs.
    """
    t = [_word_token(w) for w in words]
    out, seg, j = [], 0, 1
    while j < len(words):
        best, best_i = 0.0, None
        for i in range(seg, j):
            if not t[i] or t[i] != t[j]:
                continue
            n = j - i
            if n == 1:
                score = 1.0 if j + 1 < len(words) else 0.0  # "so, so that's all" (a stutter)
            else:
                score = SequenceMatcher(None, t[i:j], t[j:j + n], autojunk=False).ratio()
            if score > best:
                best, best_i = score, i
        if best_i is not None and best >= RESTART_MATCH:
            if best_i > seg:
                out.append(words[seg:best_i])
            out.append(words[best_i:j])
            seg = j
        j += 1
    out.append(words[seg:])
    return [part for part in out if part]


def split_utterances(words: list[dict]) -> list[Utterance]:
    utts: list[Utterance] = []
    current: list[dict] = []
    for w in words:
        if not w["word"].strip():
            continue
        if current:
            gap = w["start"] - current[-1]["end"]
            sentence_end = current[-1]["word"].strip()[-1:] in ".?!"
            if gap >= PAUSE_SPLIT or sentence_end:
                utts.append(Utterance(len(utts), current))
                current = []
        current.append(w)
    if current:
        utts.append(Utterance(len(utts), current))
    pieces = [part for u in utts for part in split_restarts(u.words)]
    return [Utterance(i, ws) for i, ws in enumerate(p for p in pieces if tokens(" ".join(w["word"] for w in p)))]


def similarity(a: list[str], b: list[str]) -> float:
    """0..1: how likely it is that a and b are takes of the same line."""
    if not a or not b:
        return 0.0
    score = SequenceMatcher(None, a, b, autojunk=False).ratio()
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    if len(short) >= 2 and len(short) < len(long_):
        # a false start or a shorter practice run is the beginning of the full line
        prefix = SequenceMatcher(None, short, long_[: len(short)], autojunk=False).ratio()
        score = max(score, prefix)
    if len(short) >= 4 and len(short) < len(long_):
        # a shorter version that still contains most of the words in order
        m = SequenceMatcher(None, short, long_, autojunk=False)
        covered = sum(b.size for b in m.get_matching_blocks()) / len(short)
        score = max(score, 0.85 * covered)
    return score


def script_sentences(script: str) -> list[list[str]]:
    parts = re.split(r"(?<=[.?!])\s+|\n+", script or "")
    return [t for t in (tokens(p) for p in parts) if t]


def best_script_match(toks: list[str], sentences: list[list[str]]) -> int | None:
    best, best_i = 0.0, None
    for i, s in enumerate(sentences):
        sc = similarity(toks, s)
        if sc > best:
            best, best_i = sc, i
    return best_i if best >= SAME_LINE else None


def group_into_lines(utts: list[Utterance], script: str | None = None) -> list[Line]:
    sentences = script_sentences(script) if script else []
    lines: list[Line] = []
    for u in utts:
        u_script = best_script_match(u.toks, sentences) if sentences else None
        best_score, best_line = 0.0, None
        for line in lines[-LOOKBACK_LINES:]:
            if u.start - line.end > LOOKBACK_SECONDS:
                continue
            score = max(similarity(u.toks, t.toks) for t in line.takes)
            # a single-word false start ("The...") right before the real line
            if (len(line.takes) == 1 and len(line.takes[0].toks) == 1 and line is lines[-1]
                    and u.toks[0] == line.takes[0].toks[0] and u.start - line.end < 3.0):
                score = max(score, 0.8)
            if sentences and u_script is not None and line.script_index is not None:
                score = 0.95 if u_script == line.script_index else min(score, 0.3)
            if score > best_score:
                best_score, best_line = score, line
        if best_line is not None and best_score >= SAME_LINE:
            best_line.takes.append(u)
            best_line.match_scores.append(best_score)
            if best_line.script_index is None:
                best_line.script_index = u_script
        else:
            lines.append(Line(len(lines), [u], u_script))
    for line in lines:
        pick_take(line)
    return lines


def pick_take(line: Line) -> None:
    longest = max(len(t.toks) for t in line.takes)
    complete = [i for i, t in enumerate(line.takes) if len(t.toks) >= COMPLETE_SHARE * longest]
    line.chosen = complete[-1]
    reasons = []
    if line.chosen != len(line.takes) - 1:
        reasons.append("The last take looked cut short, so an earlier take was picked.")
    chosen = line.takes[line.chosen]
    others = [line.takes[i] for i in complete if i != line.chosen]
    if any(similarity(chosen.toks, t.toks) < 0.85 for t in others):
        reasons.append("These takes are worded quite differently. Check they really are the same line.")
    for i, t in enumerate(line.takes):
        if i != line.chosen and len(t.toks) == 1 and line.takes[line.chosen].toks[:1] == t.toks:
            reasons.append(f'A repeated "{t.text.strip(",.")}" at the start was taken out. '
                           "If you said it twice on purpose, check this.")
            break
    if line.takes[line.chosen].prob < 0.6:
        reasons.append("Some words in this line were hard to make out.")
    line.unsure = reasons


def analyse(words: list[dict], script: str | None = None) -> list[Line]:
    return group_into_lines(split_utterances(words), script)


def same_sentence(a: Utterance, b: Utterance) -> bool:
    """Is b the rest of the sentence a started (a short pause, and a didn't end the sentence)?"""
    return a.words[-1]["word"].strip()[-1:] not in ".?!" and b.start - a.end <= SENTENCE_PAUSE


def kept_spans(kept: list[tuple[Utterance, int]], all_utts: list[Utterance]) -> list[tuple[float, float, list[int]]]:
    """Join kept takes that are really one sentence, so the pause inside it is never shortened.
    kept: (take, line id) pairs. Returns (start, end, line ids) in time order."""
    order = {id(u): i for i, u in enumerate(sorted(all_utts, key=lambda u: u.start))}
    spans: list[tuple[float, float, list[int]]] = []
    prev: Utterance | None = None
    for u, line_id in sorted(kept, key=lambda k: k[0].start):
        if prev is not None and order[id(u)] == order[id(prev)] + 1 and same_sentence(prev, u):
            s, _, ids = spans[-1]
            spans[-1] = (s, u.end, ids + [line_id])
        else:
            spans.append((u.start, u.end, [line_id]))
        prev = u
    return spans
