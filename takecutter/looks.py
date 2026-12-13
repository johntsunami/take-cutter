"""Camera moves ("looks") for each clip: how close it's zoomed, and how that changes over the clip.

Zooms aim at the speaker's face: the face stays where it is on screen while the picture grows around
it, like a camera zooming in. The window's preview (zoomAt in ui/app.js) and the export (filter()
below) both use the numbers resolve() gives, so what you see is what you get.
"""
from __future__ import annotations

import random

# name: (label, start zoom, end zoom, seconds to get there (None = the whole clip), easing)
LOOKS = {
    "none":   ("As filmed", 1.0, 1.0, 0, "none"),
    "slight": ("Slight close-up", 1.08, 1.08, 0, "none"),
    "close":  ("Close-up", 1.18, 1.18, 0, "none"),
    "push":   ("Slow push-in", 1.0, 1.10, None, "inout"),
    "pull":   ("Slow pull-out", 1.10, 1.0, None, "inout"),
    "punch":  ("Push in, then hold", 1.0, 1.15, 0.6, "out"),
    "side":   ("Off-centre close-up", 1.25, 1.25, 0, "none"),
}
DEFAULT_FACE = (0.5, 0.38)


def labels() -> list[dict]:
    return [{"name": k, "label": v[0]} for k, v in LOOKS.items()]


def resolve(choice: dict | None, face: tuple[float, float] | None, duration: float, side_left: bool) -> dict:
    """The exact camera move for one clip.

    choice: {"look": name} or {"look": "custom", "zoom": 1.3}; face: where the face is (fractions).
    Returns {name, label, z0, z1, ramp (s), ease, ax, ay}. ax/ay: the point that stays put while
    zooming, as fractions of the picture (0,0 = top left).
    """
    choice = choice or {}
    name = choice.get("look", "none")
    fx, fy = face or DEFAULT_FACE
    if name == "custom":
        z = min(2.0, max(1.0, float(choice.get("zoom", 1.0))))
        label, z0, z1, ramp, ease = f"Zoom {round(z * 100)}%", z, z, 0, "none"
    else:
        label, z0, z1, ramp, ease = LOOKS.get(name, LOOKS["none"])
        if ramp is None:
            ramp = max(0.1, duration)
    ax, ay = fx, fy
    if name == "side":
        # put the face about a third of the way in from one side, like a second camera angle
        target = 2 / 3 if side_left else 1 / 3
        ax = (fx - target / z0) / (1 - 1 / z0)
    return {"name": name, "label": label, "z0": z0, "z1": z1, "ramp": ramp, "ease": ease,
            "ax": min(1.0, max(0.0, ax)), "ay": min(1.0, max(0.0, ay))}


def zoom_at(spec: dict, t: float) -> float:
    """How far zoomed in, t seconds into the clip."""
    if spec["z0"] == spec["z1"] or spec["ramp"] <= 0:
        return spec["z1"]
    u = min(1.0, max(0.0, t / spec["ramp"]))
    e = u * u * (3 - 2 * u) if spec["ease"] == "inout" else 1 - (1 - u) ** 2 if spec["ease"] == "out" else u
    return spec["z0"] + (spec["z1"] - spec["z0"]) * e


def is_plain(spec: dict) -> bool:
    return spec["z0"] == 1.0 and spec["z1"] == 1.0


def filter(spec: dict, w: int, h: int, fps: float) -> str:
    """FFmpeg filters that film this clip's camera move (after trim, before joining the clips).

    Still zooms: crop the part that's shown and scale it back up. Moving zooms: 'perspective',
    which places the picture with sub-pixel accuracy every frame, so the move is smooth
    (FFmpeg's zoompan wobbles by a pixel or two)."""
    ax, ay = spec["ax"], spec["ay"]
    if spec["z0"] == spec["z1"] or spec["ramp"] <= 0:
        z = spec["z1"]
        cw, ch = w / z, h / z
        x, y = ax * (w - cw), ay * (h - ch)
        return (f"crop=w={cw:.3f}:h={ch:.3f}:x={x:.3f}:y={y:.3f}:exact=1,"
                f"scale={w}:{h}:flags=lanczos")
    # perspective counts frames from 1 ("in"), so frame 1 is time 0
    u = f"min(1,max(0,(in-1)/{fps * spec['ramp']:.4f}))"
    if spec["ease"] == "inout":
        e = f"({u}*{u}*(3-2*{u}))"
    elif spec["ease"] == "out":
        e = f"(1-(1-{u})*(1-{u}))"
    else:
        e = u
    z = f"({spec['z0']}+({spec['z1'] - spec['z0']:.5f})*{e})"
    cw, ch = f"(W/{z})", f"(H/{z})"
    x0, y0 = f"({ax:.5f}*(W-{cw}))", f"({ay:.5f}*(H-{ch}))"
    x1, y1 = f"({x0}+{cw})", f"({y0}+{ch})"
    pts = [(x0, y0), (x1, y0), (x0, y1), (x1, y1)]
    args = ":".join(f"x{i}='{px}':y{i}='{py}'" for i, (px, py) in enumerate(pts))
    return f"perspective={args}:sense=source:interpolation=cubic:eval=frame"


def mix(durations: list[float], seed: int = 0, faces: list[bool] | None = None, two: bool = False) -> list[str]:
    """A look for every clip so the video feels edited by hand: a wide shot first, never the same
    look twice in a row, a wide shot at least every third clip, slow moves on long clips and
    punch-ins on short ones. Clips where no face was seen stay as filmed (a zoom there would only
    show a shirt or a wall). The same seed always gives the same mix ("Shuffle" changes the seed).

    two=True ("Keep zooms matched"): only two framings, as filmed and one close-up ("close"; the
    window sets its zoom). Never two close-ups in a row, at most two wide shots in a row."""
    rng = random.Random(seed)
    out: list[str] = []
    if two:
        for i in range(len(durations)):
            if i == 0 or (faces is not None and not faces[i]):
                out.append("none")
            elif out[-1] != "none":
                out.append("none")
            elif len(out) >= 2 and out[-2] == "none":
                out.append("close")
            else:
                out.append("close" if rng.random() < 0.75 else "none")
        return out
    for i, d in enumerate(durations):
        prev = out[-1] if out else None
        run = 0
        for name in reversed(out):
            if name == "none":
                break
            run += 1
        if i == 0 or (faces is not None and not faces[i]):
            pick = "none"
        elif run >= 2:
            pick = "none"
        elif d > 6:
            pick = rng.choice([n for n in ("push", "pull", "punch") if n != prev])
        elif d < 2.5:
            pick = rng.choice([n for n in ("close", "slight", "punch") if n != prev])
        else:
            pick = rng.choice([n for n in ("close", "slight", "punch", "side", "push", "none") if n != prev])
        out.append(pick)
    return out
