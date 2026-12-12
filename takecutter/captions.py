"""Captions: your words on the video, timed to when you say them.

The same layout numbers go to the preview in the window (ui/app.js draws them with the same fonts)
and to the export, which burns them in with FFmpeg's libass. A plain .srt subtitle file is saved
next to the finished video as well, for uploading to YouTube.
"""
from __future__ import annotations

import re
import shutil
import struct
from pathlib import Path

from .media import app_root

FONT_DIR = app_root() / "takecutter" / "ui" / "fonts"
# label: (file, the name libass knows it by)
FONTS = {
    "Poppins ExtraBold": ("Poppins-ExtraBold.ttf", "Poppins ExtraBold"),
    "Poppins SemiBold": ("Poppins-SemiBold.ttf", "Poppins SemiBold"),
    "Anton": ("Anton-Regular.ttf", "Anton"),
    "Bebas Neue": ("BebasNeue-Regular.ttf", "Bebas Neue"),
    "Archivo Black": ("ArchivoBlack-Regular.ttf", "Archivo Black"),
    "Lilita One": ("LilitaOne-Regular.ttf", "Lilita One"),
    "DM Serif Display": ("DMSerifDisplay-Regular.ttf", "DM Serif Display"),
}
STYLES = {
    # Bold pop: big, outlined, a few words at a time, the word being said lights up (TikTok style)
    "pop": {"font": "Poppins ExtraBold", "size": 10.0, "color": "#FFFFFF", "highlight": "#FFE234",
            "outline": "#000000", "words": 3, "position": "lower", "upper": True, "box": False},
    # Clean: the whole sentence on a soft dark box
    "clean": {"font": "Poppins SemiBold", "size": 6.5, "color": "#FFFFFF", "highlight": "#FFFFFF",
              "outline": "#000000", "words": 0, "position": "bottom", "upper": False, "box": True},
    # Minimal: smaller text near the bottom with a light shadow
    "minimal": {"font": "Poppins SemiBold", "size": 5.2, "color": "#FFFFFF", "highlight": "#FFFFFF",
                "outline": "#000000", "words": 0, "position": "bottom", "upper": False, "box": False},
}
MAX_WORDS = 8        # "full lines" still split long sentences, so captions never fill the screen
BREAK_GAP = 0.5      # a pause this long starts a new caption
HOLD = 0.35          # keep a caption up this long after its last word (unless the next one starts)


def options(opts: dict | None) -> dict:
    """The full caption settings: a style's defaults with your own changes on top."""
    opts = dict(opts or {})
    out = dict(STYLES.get(opts.get("style", "pop"), STYLES["pop"]))
    out.update({k: v for k, v in opts.items() if v is not None})
    out["style"] = opts.get("style", "pop")
    if out["font"] not in FONTS:
        out["font"] = STYLES["pop"]["font"]
    return out


def font_metrics() -> dict:
    """For each font, the CSS font-size that gives the same letter height as libass at size 1.

    libass sizes a font by its Windows line height (usWinAscent + usWinDescent); CSS sizes by the
    em square. Read both from the font files so the preview's letters match the export's."""
    out = {}
    for label, (file, _) in FONTS.items():
        data = (FONT_DIR / file).read_bytes()
        tables = {}
        for i in range(struct.unpack(">H", data[4:6])[0]):
            tag, _, offset, _ = struct.unpack(">4sIII", data[12 + 16 * i: 28 + 16 * i])
            tables[tag] = offset
        upem = struct.unpack(">H", data[tables[b"head"] + 18: tables[b"head"] + 20])[0]
        os2 = tables[b"OS/2"]
        win_asc, win_desc = struct.unpack(">HH", data[os2 + 74: os2 + 78])
        out[label] = {"em": upem / (win_asc + win_desc), "ascent": win_asc / (win_asc + win_desc)}
    return out


def clean_word(text: str) -> str:
    text = text.strip()
    return "I" + text[1:] if re.fullmatch(r"i(['’].*)?[,.?!]?", text) else text


def _split(phrase: list[dict], limit: int, balanced: bool) -> list[list[dict]]:
    """Cut a phrase into parts of at most `limit` words, as evenly as possible (so no lone word is
    left at the end). For whole sentences, prefer to cut just after a comma."""
    n = -(-len(phrase) // limit)
    if n <= 1:
        return [phrase]
    parts, start = [], 0
    for k in range(1, n):
        cut = round(k * len(phrase) / n)
        if balanced:   # a comma within two words of the even cut is a nicer place
            near = [c for c in range(max(start + 1, cut - 2), min(len(phrase), cut + 3))
                    if phrase[c - 1]["text"][-1:] == "," and c - start <= limit + 1]
            if near:
                cut = min(near, key=lambda c: abs(c - cut))
        parts.append(phrase[start:cut])
        start = cut
    parts.append(phrase[start:])
    return [p for p in parts if p]


def chunk(words: list[dict], per: int, limit: int = MAX_WORDS) -> list[dict]:
    """Group timed words into captions. per: words at a time (0 = whole sentences, cut into even
    parts of up to `limit` words). A caption also ends at a sentence end, a pause, or a cut."""
    phrases, cur = [], []
    for w in words:
        if cur:
            prev = cur[-1]
            if (w["start"] - prev["end"] > BREAK_GAP or w.get("piece") != prev.get("piece")
                    or prev["text"][-1:] in ".?!"):
                phrases.append(cur)
                cur = []
        cur.append(w)
    if cur:
        phrases.append(cur)
    events = [part for ph in phrases for part in _split(ph, per if per > 0 else limit, per == 0)]
    out = []
    for k, ws in enumerate(events):
        nxt = events[k + 1][0]["start"] if k + 1 < len(events) else None
        end = ws[-1]["end"] + HOLD
        if nxt is not None:
            end = min(end, nxt)
        out.append({"start": ws[0]["start"], "end": max(end, ws[-1]["end"]), "words": ws,
                    "text": " ".join(w["text"] for w in ws)})
    return out


def show_text(text: str, opt: dict) -> str:
    if opt.get("upper"):
        text = text.upper()
        text = re.sub(r"[,.;:]+(?=\s|$)", "", text)   # big captions look cleaner without commas and full stops
    return text


def layout(opt: dict, w: int, h: int) -> dict:
    """Sizes in pixels of the finished video, shared by the preview and the export."""
    short = min(w, h)
    size = opt["size"] / 100 * short
    upright = h > w
    margin_v = {"top": 0.08, "middle": 0.0, "lower": 0.27 if upright else 0.16,
                "bottom": 0.14 if upright else 0.06}[opt["position"]] * h
    return {"size": round(size, 1), "outline": round(size * (0.09 if not opt["box"] else 0.22), 1),
            "shadow": round(size * 0.05, 1) if opt["style"] == "minimal" else 0,
            "margin_h": round(w * 0.06), "margin_v": round(margin_v),
            "align": {"top": 8, "middle": 5}.get(opt["position"], 2)}


def _colour(hex_rgb: str, alpha: int = 0, dim: float = 1.0) -> str:
    r, g, b = (int(hex_rgb.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    r, g, b = (round(c * dim) for c in (r, g, b))
    return f"&H{alpha:02X}{b:02X}{g:02X}{r:02X}"


def _time(t: float) -> str:
    cs = max(0, round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "(").replace("}", ")")


def ass(events: list[dict], opt: dict, w: int, h: int, hdr: str = "") -> str:
    """The captions as an .ass subtitle file for libass.

    hdr: the video's transfer ("arib-std-b67" = HLG, "smpte2084" = PQ). In HDR, full white would be
    the brightest the screen can do, so captions use normal "paper white" instead."""
    dim = {"arib-std-b67": 0.75, "smpte2084": 0.58}.get(hdr, 1.0)
    lay = layout(opt, w, h)
    text_c, hi_c = _colour(opt["color"], dim=dim), _colour(opt["highlight"], dim=dim)
    outline_c = _colour(opt["outline"], dim=dim)
    back_c = _colour(opt["outline"], alpha=0x60, dim=dim) if opt["box"] else _colour("#000000", alpha=0x80)
    style = (f"Style: TC,{FONTS[opt['font']][1]},{lay['size']},{text_c},{text_c},{outline_c},{back_c},0,0,0,0,100,100,0,0,"
             f"{3 if opt['box'] else 1},{lay['outline']},{lay['shadow']},{lay['align']},{lay['margin_h']},{lay['margin_h']},"
             f"{lay['margin_v']},1")
    lines = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}", "WrapStyle: 0",
             "ScaledBorderAndShadow: yes", "YCbCr Matrix: None", "",
             "[V4+ Styles]",
             "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
             "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
             "MarginL, MarginR, MarginV, Encoding", style, "",
             "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    light = opt["highlight"].lower() != opt["color"].lower() and len(events) and any(len(e["words"]) > 1 for e in events)
    for e in events:
        words = [_escape(show_text(w["text"], opt)) for w in e["words"]]
        if not light or len(words) == 1:
            if light:   # one word: it's the word being said
                lines.append(f"Dialogue: 0,{_time(e['start'])},{_time(e['end'])},TC,,0,0,0,,{{\\1c{hi_c}}}{words[0]}")
            else:
                lines.append(f"Dialogue: 0,{_time(e['start'])},{_time(e['end'])},TC,,0,0,0,,{' '.join(words)}")
            continue
        # one line per word: the same caption, with the word being said in the highlight colour
        for k, w in enumerate(e["words"]):
            a = e["start"] if k == 0 else w["start"]
            b = e["words"][k + 1]["start"] if k + 1 < len(e["words"]) else e["end"]
            if b <= a:
                continue
            text = " ".join(f"{{\\1c{hi_c}}}{t}{{\\1c{text_c}}}" if j == k else t for j, t in enumerate(words))
            lines.append(f"Dialogue: 0,{_time(a)},{_time(b)},TC,,0,0,0,,{text}")
    return "\n".join(lines) + "\n"


def srt(words: list[dict]) -> str:
    """A plain subtitle file (whole phrases), for uploading to YouTube."""
    def stamp(t):
        ms = max(0, round(t * 1000))
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"
    out = []
    for k, e in enumerate(chunk(words, 0, limit=14), 1):
        out.append(f"{k}\n{stamp(e['start'])} --> {stamp(e['end'])}\n{e['text']}\n")
    return "\n".join(out)


def copy_fonts(folder: Path) -> Path:
    target = Path(folder) / "fonts"
    target.mkdir(exist_ok=True)
    for file, _ in FONTS.values():
        shutil.copy2(FONT_DIR / file, target / file)
    return target


def fix_words(words: list[dict], new_text: str) -> list[dict]:
    """Your corrected wording for a line. Same number of words: each keeps its own timing.
    Otherwise the line's time is shared out between the new words."""
    new = new_text.split()
    if not new or not words:
        return words
    if len(new) == len(words):
        return [{**w, "word": " " + t} for w, t in zip(words, new)]
    a, b = words[0]["start"], words[-1]["end"]
    step = (b - a) / len(new)
    return [{"word": " " + t, "start": a + k * step, "end": a + (k + 1) * step, "prob": 1.0} for k, t in enumerate(new)]
