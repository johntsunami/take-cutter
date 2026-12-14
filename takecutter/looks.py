"""Camera moves ("looks") for each clip: how close it's zoomed, and how that changes over the clip.

Zooms aim at the speaker's face: the face stays where it is on screen while the picture grows around
it, like a camera zooming in. The window's preview (zoomAt in ui/app.js) and the export (filter()
below) both use the numbers resolve() gives, so what you see is what you get.
"""
from __future__ import annotations

import random

# name: (label, start zoom, end zoom, seconds to get there (None = the whole clip), easing)
# The zoom that isn't 1.0 is the look's "depth": you can change it (resolve's choice["depth"]).
LOOKS = {
    "none":    ("As filmed", 1.0, 1.0, 0, "none"),
    "slight":  ("Slight close-up", 1.08, 1.08, 0, "none"),
    "close":   ("Close-up", 1.18, 1.18, 0, "none"),
    "side":    ("Off-centre close-up (switches sides)", 1.25, 1.25, 0, "none"),
    "side_l":  ("Off-centre, face on the left", 1.25, 1.25, 0, "none"),
    "side_r":  ("Off-centre, face on the right", 1.25, 1.25, 0, "none"),
    "push":    ("Slow push-in", 1.0, 1.10, None, "inout"),
    "pull":    ("Slow pull-out", 1.10, 1.0, None, "inout"),
    "punch":   ("Push in, then hold", 1.0, 1.15, 0.6, "out"),
    "popout":  ("Pull out, then hold", 1.15, 1.0, 0.6, "out"),
    "jump":    ("Jump closer halfway", 1.0, 1.18, 0.001, "lin"),
    "breathe": ("Push in and back out", 1.0, 1.10, None, "inout"),
    "drift_r": ("Slow drift right", 1.15, 1.15, None, "inout"),
    "drift_l": ("Slow drift left", 1.15, 1.15, None, "inout"),
    "drift_u": ("Slow drift up", 1.15, 1.15, None, "inout"),
    "drift_d": ("Slow drift down", 1.15, 1.15, None, "inout"),
}
DRIFT = {"drift_r": (0.1, 0.9, None), "drift_l": (0.9, 0.1, None),   # where the view slides from/to
         "drift_u": (None, 0.9, 0.1), "drift_d": (None, 0.1, 0.9)}
MIN_DEPTH, MAX_DEPTH = 1.02, 2.0
DEFAULT_FACE = (0.5, 0.38)


def labels() -> list[dict]:
    return [{"name": k, "label": v[0]} for k, v in LOOKS.items()]


def resolve(choice: dict | None, face: tuple[float, float] | None, duration: float, side_left: bool) -> dict:
    """The exact camera move for one clip.

    choice: {"look": name, "depth": 1.3} (depth optional) or {"look": "custom", "zoom": 1.3};
    face: where the face is (fractions).
    Returns {name, label, z0, z1, ramp (s), ease, delay (s), back, ax, ay, ax1, ay1, depth}.
    ax/ay: the point that stays put while zooming, as fractions of the picture (0,0 = top left);
    a drift slides it from ax/ay to ax1/ay1. back: the move goes there and comes back again.
    """
    choice = choice or {}
    name = choice.get("look", "none")
    if name != "custom" and name not in LOOKS:
        name = "none"
    fx, fy = face or DEFAULT_FACE
    delay, back = 0.0, False
    if name == "custom":
        z = min(MAX_DEPTH, max(1.0, float(choice.get("zoom", 1.0))))
        label, z0, z1, ramp, ease = f"Zoom {round(z * 100)}%", z, z, 0, "none"
    else:
        label, z0, z1, ramp, ease = LOOKS[name]
        if choice.get("depth") and name != "none":
            d = min(MAX_DEPTH, max(MIN_DEPTH, float(choice["depth"])))
            z0, z1 = (d if z0 != 1.0 else 1.0), (d if z1 != 1.0 else 1.0)
            label = f"{label} {round(d * 100)}%"
        if ramp is None:
            ramp = max(0.1, duration)
        if name == "jump":
            delay = duration / 2
        if name == "breathe":
            back = True
    ax, ay = fx, fy
    if name in ("side", "side_l", "side_r"):
        # put the face about a third of the way in from one side, like a second camera angle
        left = side_left if name == "side" else name == "side_r"
        target = 2 / 3 if left else 1 / 3
        ax = (fx - target / z0) / (1 - 1 / z0)
    ax1, ay1 = ax, ay
    if name in DRIFT:
        h0, h1, v = DRIFT[name][0], DRIFT[name][1], DRIFT[name][2]
        if h0 is not None:
            ax, ax1 = h0, h1
        else:
            ay, ay1 = h1, v
    clamp = lambda v: min(1.0, max(0.0, v))
    return {"name": name, "label": label, "z0": z0, "z1": z1, "ramp": ramp, "ease": ease,
            "delay": delay, "back": back, "ax": clamp(ax), "ay": clamp(ay), "ax1": clamp(ax1),
            "ay1": clamp(ay1), "depth": max(z0, z1)}


def _progress(spec: dict, t: float) -> float:
    """0 at the start of the move, 1 at its end (for "back" moves: 1 halfway, 0 again at the end)."""
    ramp = spec["ramp"]
    if ramp <= 0:
        return 1.0
    u = min(1.0, max(0.0, (t - spec.get("delay", 0.0)) / ramp))
    if spec.get("back"):
        u = 1 - abs(2 * u - 1)
    ease = spec["ease"]
    return u * u * (3 - 2 * u) if ease == "inout" else 1 - (1 - u) ** 2 if ease == "out" else u


def is_still(spec: dict) -> bool:
    return (spec["z0"] == spec["z1"] or spec["ramp"] <= 0) and spec.get("ax1", spec["ax"]) == spec["ax"] \
        and spec.get("ay1", spec["ay"]) == spec["ay"]


def anchor_at(spec: dict, t: float) -> tuple[float, float]:
    """The point that stays put (it slides for a drift), t seconds into the clip."""
    if is_still(spec):
        return spec["ax"], spec["ay"]
    e = _progress(spec, t)
    return (spec["ax"] + (spec.get("ax1", spec["ax"]) - spec["ax"]) * e,
            spec["ay"] + (spec.get("ay1", spec["ay"]) - spec["ay"]) * e)


def zoom_at(spec: dict, t: float) -> float:
    """How far zoomed in, t seconds into the clip."""
    if spec["z0"] == spec["z1"] or spec["ramp"] <= 0:
        return spec["z1"]
    return spec["z0"] + (spec["z1"] - spec["z0"]) * _progress(spec, t)


def is_plain(spec: dict) -> bool:
    return spec["z0"] == 1.0 and spec["z1"] == 1.0


def filter(spec: dict, w: int, h: int, fps: float) -> str:
    """FFmpeg filters that film this clip's camera move (after trim, before joining the clips).

    Still zooms: crop the part that's shown and scale it back up. Moving zooms: 'perspective',
    which places the picture with sub-pixel accuracy every frame, so the move is smooth
    (FFmpeg's zoompan wobbles by a pixel or two)."""
    ax, ay = spec["ax"], spec["ay"]
    if is_still(spec):
        z = spec["z1"]
        cw, ch = w / z, h / z
        x, y = ax * (w - cw), ay * (h - ch)
        return (f"crop=w={cw:.3f}:h={ch:.3f}:x={x:.3f}:y={y:.3f}:exact=1,"
                f"scale={w}:{h}:flags=lanczos")
    # perspective counts frames from 1 ("in"), so frame 1 is time 0
    u = f"min(1,max(0,(in-1-{fps * spec.get('delay', 0.0):.4f})/{fps * spec['ramp']:.4f}))"
    if spec.get("back"):
        u = f"(1-abs(2*{u}-1))"
    if spec["ease"] == "inout":
        e = f"({u}*{u}*(3-2*{u}))"
    elif spec["ease"] == "out":
        e = f"(1-(1-{u})*(1-{u}))"
    else:
        e = u
    z = f"({spec['z0']}+({spec['z1'] - spec['z0']:.5f})*{e})"
    cw, ch = f"(W/{z})", f"(H/{z})"
    axe = f"{ax:.5f}" if spec.get("ax1", ax) == ax else f"({ax:.5f}+({spec['ax1'] - ax:.5f})*{e})"
    aye = f"{ay:.5f}" if spec.get("ay1", ay) == ay else f"({ay:.5f}+({spec['ay1'] - ay:.5f})*{e})"
    x0, y0 = f"({axe}*(W-{cw}))", f"({aye}*(H-{ch}))"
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
