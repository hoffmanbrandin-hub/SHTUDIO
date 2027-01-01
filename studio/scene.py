#!/usr/bin/env python3
"""
scene.py - Studio scenes: the saved data (layers + keyframes + styles), checked and versioned.

A scene lives next to its grab: <grab>/scene.json. The Studio page edits it and also draws every frame of a
render (one drawing engine, in the browser: see web/studio.js and renderer.py). Python keeps the scene's data
honest (clean), saves versions, measures tracks and waveforms, and has the keyframe maths CapCut export and the
font builder need (layer_state, ease, value_at, transform_fn), cross-checked with web/studio-core.mjs.

In-betweening is parametric (keyframes + easing): nothing between two keys is measured, so nothing jitters.
"""
import hashlib
import json
import os
from datetime import datetime, timedelta
import math
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path

import cv2
import numpy as np

from common import imread, imwrite, new_id as _new_id

HERE = Path(__file__).resolve().parent

# ------------------------------------------------------------------ easing (the in-between feel)
def _back(t, s=1.9):  # ~12% overshoot that settles (same as studio-core.mjs)
    t -= 1
    return t * t * ((s + 1) * t + s) + 1


def _elastic(t):  # a damped spring: overshoot ~25%, about 2 wobbles
    if t <= 0 or t >= 1:
        return 0.0 if t <= 0 else 1.0
    return 1 - math.exp(-6 * t) * math.cos(4.5 * math.pi * t)


def _bounce(t):
    n, d = 7.5625, 2.75
    if t < 1 / d:
        return n * t * t
    if t < 2 / d:
        t -= 1.5 / d
        return n * t * t + 0.75
    if t < 2.5 / d:
        t -= 2.25 / d
        return n * t * t + 0.9375
    t -= 2.625 / d
    return n * t * t + 0.984375


EASES = {
    "linear": lambda t: t,
    "in": lambda t: t ** 4,
    "out": lambda t: 1 - (1 - t) ** 4,
    "inout": lambda t: 4 * t * t * t if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2,
    "back": _back,          # overshoot then settle = "pop"
    "elastic": _elastic,    # springy wobble
    "bounce": _bounce,
    "hold": lambda t: 0.0 if t < 1 else 1.0,
}


def parse_curve(name):
    """A custom ease from the curve editor: "cb:x1,y1,x2,y2" (a CSS-style cubic-bezier). None if it isn't one."""
    if not isinstance(name, str) or not name.startswith("cb:"):
        return None
    try:
        x1, y1, x2, y2 = (float(v) for v in name[3:].split(","))
    except ValueError:
        return None
    if not all(math.isfinite(v) for v in (x1, y1, x2, y2)):
        return None
    return (min(1.0, max(0.0, x1)), min(3.0, max(-2.0, y1)), min(1.0, max(0.0, x2)), min(3.0, max(-2.0, y2)))


def _bezier(x1, y1, x2, y2, t):
    # same steps as studio-core.mjs: find u where x(u) = t by halving, then y(u)
    def b(a, c, u):
        return 3 * a * u * (1 - u) ** 2 + 3 * c * u * u * (1 - u) + u ** 3
    lo, hi = 0.0, 1.0
    for _ in range(40):
        mid = (lo + hi) / 2
        if b(x1, x2, mid) < t:
            lo = mid
        else:
            hi = mid
    return b(y1, y2, (lo + hi) / 2)


_ease_names = {}  # ease text -> its cleaned name (every key of a big scene has one, and they repeat a lot)


def ease_name(v, default="linear"):
    """Keep a known ease name or a valid custom curve (normalised), else the default."""
    if isinstance(v, str) and len(v) < 80:
        k = (v, default)
        hit = _ease_names.get(k)
        if hit is None:
            if len(_ease_names) > 2000:  # (made-up names can't grow it forever)
                _ease_names.clear()
            hit = _ease_names[k] = _ease_name(v, default)
        return hit
    return _ease_name(v, default)


def _ease_name(v, default):
    c = parse_curve(v)
    if c:
        return "cb:" + ",".join(f"{x:.3f}".rstrip("0").rstrip(".") or "0" for x in c)
    return v if isinstance(v, str) and v in EASES else default


def ease(name, t):
    t = min(1.0, max(0.0, t))
    c = parse_curve(name)
    if c:
        return _bezier(*c, t)
    return EASES.get(name or "linear", EASES["linear"])(t)


def value_at(keys, t, default):
    """Keyframed value at time t: hold before the first / after the last key, eased in between."""
    if not keys:
        return default
    keys = sorted(keys, key=lambda k: k[0])
    if t <= keys[0][0]:
        return keys[0][1]
    for a, b in zip(keys, keys[1:]):
        if t <= b[0]:
            f = (t - a[0]) / max(b[0] - a[0], 1e-9)
            e = b[2] if len(b) > 2 else "linear"
            return a[1] + (b[1] - a[1]) * ease(e, f)
    return keys[-1][1]


def layer_state(layer, t):
    """Where a layer is at time t. A property with keyframes follows them; one without uses its rest value."""
    k = layer.get("keys") or {}
    rest = layer.get("rest") or {}
    ax, ay = layer.get("anchor", [50, 50])
    return {"x": value_at(k.get("x"), t, ax), "y": value_at(k.get("y"), t, ay),
            "scale": value_at(k.get("scale"), t, rest.get("scale", 1.0)), "rot": value_at(k.get("rot"), t, rest.get("rot", 0.0)),
            "opacity": value_at(k.get("opacity"), t, rest.get("opacity", 1.0)),
            "sx": value_at(k.get("sx"), t, rest.get("sx", 1.0)), "sy": value_at(k.get("sy"), t, rest.get("sy", 1.0)),
            "kx": value_at(k.get("kx"), t, rest.get("kx", 0.0)), "ky": value_at(k.get("ky"), t, rest.get("ky", 0.0)),
            "tx": value_at(k.get("tx"), t, rest.get("tx", 0.0)), "ty": value_at(k.get("ty"), t, rest.get("ty", 0.0))}


def local_mat(st):
    """(a, b, c, d) = rotate · skew · (scale × stretch); same as studio-core.mjs localMat."""
    sx, sy = st["scale"] * st.get("sx", 1.0), st["scale"] * st.get("sy", 1.0)
    tx, ty = math.tan(math.radians(st.get("kx", 0.0))), math.tan(math.radians(st.get("ky", 0.0)))
    c, s = math.cos(math.radians(st["rot"])), math.sin(math.radians(st["rot"]))
    k00, k01, k10, k11 = sx, tx * sy, ty * sx, sy
    return c * k00 - s * k10, c * k01 - s * k11, s * k00 + c * k10, s * k01 + c * k11


# ------------------------------------------------------------------ geometry helpers
def new_id():
    return _new_id()[:8].lower()


def transform_fn(layer, st, W, H):
    """Point in frame-% (rest pose) -> pixel position at this moment (scale/stretch/skew/rotate about the anchor)."""
    ax, ay = layer.get("anchor", [50, 50])
    a, b, c, d = local_mat(st)
    px, py = st["x"] / 100 * W, st["y"] / 100 * H

    def f(x, y):
        dx, dy = (x - ax) / 100 * W, (y - ay) / 100 * H
        return px + a * dx + b * dy, py + c * dx + d * dy
    return f


# ------------------------------------------------------------------ stroke outlines (the font builder)


def freehand_outline(pts, size, has_pressure):
    try:
        from perfect_freehand import get_stroke
    except ImportError:
        return None
    if len(pts) < 2:
        return None
    pp = [(p[0], p[1], p[2]) for p in pts] if has_pressure else [(p[0], p[1]) for p in pts]
    out = get_stroke(pp, size=size * 1.1, thinning=0.55 if has_pressure else 0.4, smoothing=0.6, streamline=0.4,
                     simulate_pressure=not has_pressure, taper_start=size, taper_end=size)
    return np.array(out, np.float32) if len(out) >= 3 else None


# ------------------------------------------------------------------ import from VidGrab's measurements


LAYER_TYPES = ("stroke", "image", "text", "flip")  # flip: a hand-drawn flipbook (Animation Assist)
MAX_FRAMES = 600
CAM_FX_PROPS = {"x": (-300, 300), "y": (-300, 300), "scale": (0.1, 10), "rot": (-360, 360)}
KEY_PROPS = ("x", "y", "scale", "rot", "opacity", "sx", "sy", "kx", "ky", "tx", "ty")  # tx/ty: 3D tilt °
MAX_LAYERS, MAX_POINTS, MAX_KEYS = 400, 20000, 2000


def _num(v, lo=-1e6, hi=1e6, default=0.0):
    # (called hundreds of thousands of times per save on big scenes, so written without min()/max() calls; the
    # result is exactly what min(hi, max(lo, v)) gives, including handing back lo / hi themselves at the edges)
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    if v != v:  # NaN
        return default
    if not v > lo:
        v = lo
    return v if v < hi else hi


def _rounded(vals, lo, hi, nd, width=None):
    """round(_num(v, lo, hi), nd) for every number in a long list (width=None) or a list of rows (each cut to
    `width`), exactly as that gives it, but done with numpy: surface trackers save 8 numbers per frame and rounding
    them one by one took most of a big scene's save. None if the list isn't plain numbers (then do it the slow way).
    Numbers numpy could round differently are done by round() itself: those at or past lo / hi (they come back as
    lo / hi), NaN, and the rare ones sitting right on a rounding tie."""
    try:
        a = np.asarray(vals)
    except (ValueError, TypeError):  # (rows of different lengths)
        return None
    if a.dtype.kind not in "biuf" or a.ndim != (1 if width is None else 2) or not a.size:
        return None
    if width is not None:
        a = a[:, :width]
    src = a
    a = a.astype(np.float64)
    y = a * 10.0 ** nd
    with np.errstate(invalid="ignore"):
        # n / 10**nd is the double nearest that decimal, which is just what round() returns, so only picking n
        # matters: rint gets it right unless y is within float error of a half (checked by hand below)
        slow = ~((a > lo) & (a < hi)) | (np.abs(y - np.floor(y) - 0.5) < 1e-6)
    out = (np.rint(y) / 10.0 ** nd).tolist()
    if slow.any():
        for idx in zip(*np.nonzero(slow)):
            v = round(_num(src[idx].item(), lo, hi), nd)
            if width is None:
                out[idx[0]] = v
            else:
                out[idx[0]][idx[1]] = v
    return out


def _pick(v, allowed, default):
    """v if it's one of the allowed names, else default (also safe when v is a list or dict)."""
    return v if isinstance(v, str) and v in allowed else default


def _colour(v, default="#ffffff"):
    """A "#rrggbb" colour, or default."""
    v = str(v or "")
    return v if re.fullmatch(r"#[0-9a-fA-F]{6}", v) else default


def _dict(v):
    return v if isinstance(v, dict) else {}


def _nums(v, n, default, lo=-1000, hi=1000):
    """Exactly n numbers from v (a list from the page), padding with `default` if it's short or not a list."""
    v = list(v) if isinstance(v, (list, tuple)) else []
    return [_num(v[i], lo, hi, default[i]) if i < len(v) else default[i] for i in range(n)]


def _clean_audio(a, grab_dir):
    """Sound settings: footage volume, and an optional music track (a file in this grab's scene_assets)."""
    a = _dict(a)
    out = {"footage_gain": _num(a.get("footage_gain"), 0, 2, 1.0), "music": None,
           "fade_in": _num(a.get("fade_in"), 0, 10, 0.0), "fade_out": _num(a.get("fade_out"), 0, 10, 0.0)}
    m = _dict(a.get("music"))
    if m.get("src"):
        src = (Path(grab_dir) / str(m["src"])).resolve()
        if Path(grab_dir).resolve() in src.parents and src.suffix.lower() in AUDIO_EXT:
            out["music"] = {"src": src.relative_to(Path(grab_dir).resolve()).as_posix(), "name": str(m.get("name") or src.stem)[:80],
                            "start_at": _num(m.get("start_at"), -600, 36000), "gain": _num(m.get("gain"), 0, 2, 0.8)}
    return out


MAX_TRACKS = 30


EXIT_MODES = ("fade", "pop", "drop", "slide", "rise", "undraw")
LOOP_MODES = ("float", "pulse", "wiggle", "sway", "spin")


def _safe_id(v):
    """An id that is safe in a file name (tracker results are saved as tracks/<id>.json)."""
    return re.sub(r"[^A-Za-z0-9_-]", "", str(v or ""))[:16]


def _clean_tracks(tracks):
    """Lock-on tracks: a box (in % of the frame, at its start), when it starts and ends, and its measured motion."""
    out = []
    for k in (tracks if isinstance(tracks, list) else [])[:MAX_TRACKS]:
        if not isinstance(k, dict):
            continue
        start = _num(k.get("start"), 0, 600)
        c = {"id": _safe_id(k.get("id")) or new_id()[:16], "name": str(k.get("name") or "track")[:60],
             "box": _nums(k.get("box"), 4, [40, 40, 60, 60], -50, 150), "start": start,
             "end": max(start, _num(k.get("end"), 0, 600, start + 1)), "motion": _clean_camera(k.get("motion"))}
        cs = k.get("corners")
        if k.get("mode") == "surface" and isinstance(cs, list) and len(cs) == 4:  # a surface (4 corners, perspective)
            c.update(mode="surface", corners=[_nums(p, 2, [50, 50], -50, 150) for p in cs])
            c["ref"] = min(c["end"], max(start, _num(k.get("ref"), 0, 600, start)))
            an = _dict(k.get("anchors"))
            c["anchors"] = {str(int(_num(f, 0, 100000))): [_nums(p, 2, [50, 50], -50, 150) for p in v]
                            for f, v in list(an.items())[:200] if isinstance(v, list) and len(v) == 4}
            pl = k.get("plane")
            if isinstance(pl, list):
                # (4 corners, plus the side on Dolly surfaces; a corner beside the camera is a long way off the frame)
                c["plane"] = _rounded(pl[:30 * 60 * 10], -1e6, 1e6, 4, 9) or [
                    [round(_num(v, -1e6, 1e6), 4) for v in (f if isinstance(f, list) else [])[:9]] for f in pl[:30 * 60 * 10]]
                if not all(len(f) in (8, 9) for f in c["plane"]):
                    c["plane"] = []
            q = k.get("quality")
            if isinstance(q, list):
                c["quality"] = _rounded(q[:30 * 60 * 10], 0, 1, 3) or [round(_num(v, 0, 1), 3) for v in q[:30 * 60 * 10]]
            fr = _dict(k.get("front"))  # what's in front of it, frame by frame (see behind_job)
            if re.fullmatch(r"scene_assets/behind-[0-9a-f]{12}", str(fr.get("dir") or "")):
                a = int(_num(fr.get("from"), 0, 1e6))
                c["front"] = {"dir": fr["dir"], "from": a, "to": int(_num(fr.get("to"), a, 1e6, a)), "fps": _num(fr.get("fps"), 1, 480, 60)}
        pts = k.get("points")
        if isinstance(pts, list) and 1 <= len(pts) <= 2 and c.get("mode") != "surface":  # anchor points (a layer's own track): where, and when
            c["points"] = [_nums(p, 2, [50, 50], -50, 150) for p in pts]
            c["ref"] = min(c["end"], max(start, _num(k.get("ref"), 0, 600, start)))
            c["feature_pct"] = _num(k.get("feature_pct"), 0.5, 15, 3.0)
            if k.get("owner"):
                c["owner"] = re.sub(r"[^A-Za-z0-9_-]", "", str(k["owner"]))[:16]
        out.append(c)
    return out


def _clean_camera(cam):
    """The measured camera track: four equal-length lists of numbers, or nothing."""
    names = ("zoom_pct", "rot_deg", "x_pct", "y_pct")
    if not isinstance(cam, dict) or not all(isinstance(cam.get(k), list) for k in names):
        return None
    n = len(cam["zoom_pct"])
    if not 0 < n <= 100_000 or any(len(cam[k]) != n for k in names):
        return None
    out = {k: [v if type(v) is float and -1e5 < v < 1e5 else _num(v, -1e5, 1e5, 100.0 if k == "zoom_pct" else 0.0)
               for v in cam[k]] for k in names}
    out["zoom_pct"] = [max(1.0, v) for v in out["zoom_pct"]]
    return out


MAX_LENGTH = 120.0  # the Studio timeline runs up to 2 minutes


def auto_duration(scene):
    """Automatic length: just after the last thing that moves or draws (0.5 s of hold), 1 s to 2 min."""
    last = 0.0
    for L in scene.get("layers") or []:
        d = L.get("draw") or {}
        last = max(last, d.get("start", 0), d.get("end", 0))
        for ks in (L.get("keys") or {}).values():
            last = max([last] + [k[0] for k in ks])
        if d.get("mode") == "measured":
            last = max([last] + [p[3] for p in L.get("points") or [] if p[3] is not None])
        if L.get("out") is not None:
            last = max(last, L["out"] - 0.5)  # runs until a layer's end point
        for f in L.get("frames") or []:  # flipbook frames
            last = max(last, f["t"] + (L.get("hold") or 2) / (scene.get("fps") or 30))
    return round(min(MAX_LENGTH, max(1.0, last + 0.5)), 3)


FILTERS = json.loads((Path(__file__).resolve().parent / "web" / "filters.json").read_text(encoding="utf-8"))


def _clean_filters(fs):
    """A layer's filter stack (types and settings from web/filters.json), in order, at most 12."""
    out, seen = [], set()
    for f in fs if isinstance(fs, list) else []:
        if not isinstance(f, dict) or f.get("type") not in FILTERS:
            continue
        fid = re.sub(r"[^A-Za-z0-9]", "", str(f.get("id") or ""))[:12] or new_id()[:8]
        if fid in seen:
            fid = new_id()[:8]
        seen.add(fid)
        c = {"id": fid, "type": f["type"], "on": f.get("on") is not False}
        for p_, spec in FILTERS[f["type"]]["params"].items():
            if spec.get("type") == "color":
                c[p_] = _colour(f.get(p_), spec["def"])
            else:
                c[p_] = _num(f.get(p_), spec["min"], spec["max"], spec["def"])
        out.append(c)
    return out[:12]


def _clean_points(ps, times=False):
    """Stroke points [x, y, pressure|None, time|None] (the time is only kept for strokes, not flipbook frames).
    Big drawings have tens of thousands of points, so plain in-range numbers skip _num (same result, less work)."""
    out = []
    num, add, flt = _num, out.append, float
    for q in (ps if isinstance(ps, list) else [])[:MAX_POINTS]:
        if type(q) is not list and not isinstance(q, (list, tuple)):
            continue
        n = len(q)
        if n < 2:
            continue
        x, y = q[0], q[1]
        if type(x) is not flt or not -1000 < x < 1000:
            x = num(x, -1000, 1000)
        if type(y) is not flt or not -1000 < y < 1000:
            y = num(y, -1000, 1000)
        p = q[2] if n > 2 else None
        if p is not None and (type(p) is not flt or not 0 < p < 1):
            p = num(p, 0, 1, 0.5)
        t = q[3] if times and n > 3 else None
        if t is not None and (type(t) is not flt or not 0 < t < 600):
            t = num(t, 0, 600)
        add([x, y, p, t])
    return out


def _clean_frames(frames):
    """A flipbook's frames: [{t, strokes: [{points, color, width_pct, crisp?, closed?, fill?, dash?}]}], by time."""
    out = {}
    for f in (frames if isinstance(frames, list) else [])[:MAX_FRAMES]:
        if not isinstance(f, dict):
            continue
        strokes = []
        for s in (f.get("strokes") if isinstance(f.get("strokes"), list) else [])[:200]:
            if not isinstance(s, dict):
                continue
            pts = _clean_points(s.get("points"))
            if len(pts) < 2:
                continue
            c = {"points": pts, "color": _colour(s.get("color")), "width_pct": _num(s.get("width_pct"), 0.01, 50, 0.4)}
            for flag in ("crisp", "closed"):
                if s.get(flag) is True:
                    c[flag] = True
            if _colour(s.get("fill"), None):
                c["fill"] = _colour(s["fill"])
            if s.get("dash") in ("dashed", "dotted"):
                c["dash"] = s["dash"]
            strokes.append(c)
        t = round(_num(f.get("t"), 0, 600), 4)
        if strokes:
            out.setdefault(t, {"t": t, "strokes": []})["strokes"].extend(strokes)
    return [out[t] for t in sorted(out)]


def _clean_keys(ks, tlo=0, thi=600, lo=-1e6, hi=1e6, most=MAX_KEYS):
    """Keyframes [time, value, ease], sorted by time. The same result as cleaning each number with _num and each
    ease with ease_name, with a quick path for plain in-range numbers and repeated eases (big scenes have
    hundreds of thousands of keys)."""
    out = []
    num, names, flt = _num, _ease_names, float
    for k in (ks if isinstance(ks, list) else [])[:most]:
        if type(k) is not list and not isinstance(k, (list, tuple)):
            continue
        n = len(k)
        if n < 2:
            continue
        t, v = k[0], k[1]
        if type(t) is not flt or not tlo < t < thi:
            t = num(t, tlo, thi)
        if type(v) is not flt or not lo < v < hi:
            v = num(v, lo, hi)
        e = k[2] if n > 2 else None
        e = names.get((e, "linear")) or ease_name(e) if type(e) is str else ease_name(e)
        out.append([t, v, e])
    out.sort(key=lambda k: k[0])
    return out


def _clean_cam_fx(k):
    """Camera moves (Camera menu): keyframes for x / y (% of the frame), scale and rot (degrees)."""
    k = _dict(k)
    out = {}
    for prop, (lo, hi) in CAM_FX_PROPS.items():
        ks = k.get(prop)
        ks = _clean_keys(ks, lo=lo, hi=hi)
        if ks:
            out[prop] = ks
    return out or None


def _clean_freezes(fz):
    """Freeze frames: [{"at": scene seconds, "dur": seconds}], sorted and not overlapping (the footage holds the
    frame at `at` for `dur`, then carries on)."""
    out, end = [], -1.0
    for f in sorted((f for f in (fz if isinstance(fz, list) else [])[:50] if isinstance(f, dict)),
                    key=lambda f: _num(f.get("at"), 0, 600, 0)):
        at, dur = round(_num(f.get("at"), 0, 600, 0), 4), round(_num(f.get("dur"), 0.04, 60, 1), 4)
        if at >= end - 1e-6:
            out.append({"at": at, "dur": dur})
            end = at + dur
    return out


# ---- Speed (time remap): S.retime = {"splits": [footage s], "speeds": [x], "eases": ["hold" | "ramp"], "rate": n}
# The footage is cut into sections at `splits` (seconds from the shot's In, usually a Dolly take's camera keys);
# section i plays at speeds[i] times the recorded footage (0.5 = half speed, twice as long). eases[j] is how the
# speed changes at split j: "hold" jumps, "ramp" glides over a short stretch either side. `rate` (optional, only
# shown in the Speed window) is the take's export speed: game seconds per footage second.
# Times: scene time -> (freezes) -> "retimed" time -> (speed) -> footage time. The same sums as retimeSegs() in the page.
RAMP_MAX = 0.5  # a ramp is at most this long either side of its split (footage seconds)


def _clean_retime(rt):
    rt = _dict(rt)
    splits = [round(_num(v, 0.01, 600, 0), 4) for v in (rt.get("splits") if isinstance(rt.get("splits"), list) else [])[:200]
              if isinstance(v, (int, float))]
    sp = rt.get("speeds") if isinstance(rt.get("speeds"), list) else []
    es = rt.get("eases") if isinstance(rt.get("eases"), list) else []
    if len(sp) != len(splits) + 1 or not all(isinstance(v, (int, float)) for v in sp):
        return None
    if any(b - a < 0.04 for a, b in zip(splits, splits[1:])):
        return None  # (out of order, or two splits on one frame)
    speeds = [round(_num(v, 0.05, 16, 1), 4) for v in sp]
    eases = [e if e in ("hold", "ramp") else "hold" for e in (list(es) + ["hold"] * len(splits))[:len(splits)]]
    if all(abs(v - 1) < 1e-9 for v in speeds):
        return None  # (everything at the recorded speed: no remap)
    out = {"splits": splits, "speeds": speeds, "eases": eases}
    if isinstance(rt.get("rate"), (int, float)) and 0.01 <= rt["rate"] <= 10:
        out["rate"] = round(float(rt["rate"]), 6)
    return out


def _retime_segs(rt):
    """The remap as pieces [a, b, qa, qb, Ra] in footage seconds: q = 1/speed (seconds shown per footage second)
    goes straight from qa to qb over the piece; Ra = retimed seconds at a."""
    sp, es = rt["splits"], rt["eases"]
    q = [1.0 / v for v in rt["speeds"]]
    segs, cur = [], 0.0
    for j, s in enumerate(sp):
        prev = s - (sp[j - 1] if j else 0.0)
        nxt = (sp[j + 1] - s) if j + 1 < len(sp) else 1e9
        w = min(RAMP_MAX, 0.25 * prev, 0.25 * nxt) if es[j] == "ramp" else 0.0
        if s - w > cur:
            segs.append([cur, s - w, q[j], q[j]])
        if w > 0:
            segs.append([s - w, s + w, q[j], q[j + 1]])
        cur = s + w
    segs.append([cur, math.inf, q[-1], q[-1]])
    r = 0.0
    for g in segs:
        g.append(r)
        if g[1] < math.inf:
            r += (g[1] - g[0]) * (g[2] + g[3]) / 2
    return segs


def retimed(scene, f):
    """Footage seconds -> retimed seconds (without freezes)."""
    rt = scene.get("retime")
    if not rt:
        return f
    segs = _retime_segs(rt)
    if f <= 0:
        return f * segs[0][2]
    for a, b, qa, qb, ra in segs:
        if f <= b:
            d = f - a
            return ra + qa * d + ((qb - qa) * d * d / (2 * (b - a)) if b < math.inf and b > a else 0.0)
    return f


def raw_t(scene, r):
    """Retimed seconds -> footage seconds (the inverse of retimed)."""
    rt = scene.get("retime")
    if not rt:
        return r
    segs = _retime_segs(rt)
    if r <= 0:
        return r / segs[0][2]
    for a, b, qa, qb, ra in segs:
        rb = ra + (b - a) * (qa + qb) / 2 if b < math.inf else math.inf
        if r <= rb:
            c, A = r - ra, ((qb - qa) / (2 * (b - a)) if b < math.inf and b > a else 0.0)
            return a + 2 * c / (qa + math.sqrt(max(0.0, qa * qa + 4 * A * c)))
    return r


def speed_at(scene, f):
    """How fast the footage plays at footage second f (1 = as recorded)."""
    rt = scene.get("retime")
    if not rt:
        return 1.0
    for a, b, qa, qb, _ in _retime_segs(rt):
        if f <= b:
            return 1.0 / (qa + (qb - qa) * (max(f, a) - a) / (b - a) if b < math.inf and b > a else qa)
    return 1.0


def shown_frame(x):
    """The video frame on screen at x (seconds x frame rate), as the page counts it (seenT, 01-state-maths.js). A hair
    under a whole number is that number: a shot's start is kept to 4 decimals."""
    return int(math.floor(x + 0.02))


def foot_t(scene, t):
    """Scene seconds -> footage seconds (from the shot's start), through any freeze frames and the Speed remap
    (see footT in the page)."""
    off = 0.0
    for f in scene.get("freezes") or []:
        if t <= f["at"]:
            break
        if t < f["at"] + f["dur"]:
            return raw_t(scene, f["at"] - off)
        off += f["dur"]
    return raw_t(scene, t - off)


def scene_t(scene, ft):
    """Footage seconds -> the first scene moment showing them (the inverse of foot_t)."""
    ft = retimed(scene, ft)
    off = 0.0
    for f in scene.get("freezes") or []:
        if f["at"] - off >= ft - 1e-9:
            break
        off += f["dur"]
    return ft + off


def clean(scene, grab_dir):
    """Check a scene sent from the Studio page before it is saved or rendered.
    Unknown fields are dropped, numbers are clamped, and image files must sit inside the grab folder."""
    if not isinstance(scene, dict) or not isinstance(scene.get("layers"), list):
        raise ValueError("not a scene")
    if len(scene["layers"]) > MAX_LAYERS:
        raise ValueError(f"too many layers (max {MAX_LAYERS})")
    grab_dir = Path(grab_dir).resolve()
    out = {"version": 1, "width": int(_num(scene.get("width"), 16, 8192, 1920)),
           "height": int(_num(scene.get("height"), 16, 8192, 1080)),
           "fps": _num(scene.get("fps"), 1, 240, 30), "duration": _num(scene.get("duration"), 0.1, 600, 3),
           "camera": _clean_camera(scene.get("camera")), "layers": [],
           "audio": _clean_audio(scene.get("audio"), grab_dir), "auto_length": scene.get("auto_length") is True,
           "tracks": _clean_tracks(scene.get("tracks"))}
    if _clean_cam_fx(scene.get("cam_fx")):
        out["cam_fx"] = _clean_cam_fx(scene.get("cam_fx"))
    mk = []  # timeline markers (yours, and the song's beats): scene time + a label
    for m in (scene.get("markers") if isinstance(scene.get("markers"), list) else [])[:2000]:
        if isinstance(m, dict) and isinstance(m.get("t"), (int, float)):
            c = {"t": round(_num(m["t"], 0, 600), 4), "label": str(m.get("label") or "")[:40]}
            if m.get("beat"):
                c["beat"] = 2 if m["beat"] == 2 else 1  # (2 = the first beat of a bar)
            mk.append(c)
    if mk:
        out["markers"] = sorted(mk, key=lambda m: m["t"])
    folds = {re.sub(r"[^A-Za-z0-9_-]", "", str(g))[:16]: str(n)[:80] for g, n in list(_dict(scene.get("folds")).items())[:500]}
    if folds:  # groups shown as one row on the timeline: {group: its name}
        out["folds"] = folds
    dl = scene.get("dolly")  # a linked Deadlock Dolly take: Surface trackers use its camera (dolly.py)
    if isinstance(dl, dict) and isinstance(dl.get("dir"), str) and dl["dir"].strip():
        out["dolly"] = {"dir": dl["dir"].strip()[:500], "frames": int(_num(dl.get("frames"), 0, 10 ** 7, 0)),
                        "name": str(dl.get("name") or "")[:120]}
    fz = _clean_freezes(scene.get("freezes"))
    if fz:
        out["freezes"] = fz
    rt = _clean_retime(scene.get("retime"))
    if rt:
        out["retime"] = rt
    track_ids = {k["id"] for k in out["tracks"]}
    for L in scene["layers"]:
        if not isinstance(L, dict) or _pick(L.get("type"), LAYER_TYPES, None) is None:
            continue
        follow = L.get("follow") or ("camera" if L.get("follow_camera") else None)
        follow = follow if follow == "camera" or (isinstance(follow, str) and follow in track_ids) else None
        c = {"id": str(L.get("id") or new_id())[:16], "name": str(L.get("name") or L["type"])[:80], "type": L["type"],
             "visible": bool(L.get("visible", True)), "follow": follow, "follow_camera": follow == "camera",
             "anchor": _nums(L.get("anchor"), 2, [50, 50])}
        if L.get("locked"):
            c["locked"] = True
        if L.get("out") is not None:
            c["out"] = _num(L.get("out"), 0, 600)
        if L.get("in") is not None:  # trimmed start (Q / split): hidden before this
            c["in"] = _num(L.get("in"), 0, 600)
        sp = _dict(L.get("spot"))  # spotlight: darkens everything outside this shape
        if L.get("spot") and L.get("type") == "stroke":
            c["spot"] = {"dark": round(_num(sp.get("dark"), 0, 1, 0.65), 3), "feather_pct": round(_num(sp.get("feather_pct"), 0, 20, 3), 3)}
        if L.get("type") == "stroke" and L.get("matte"):
            c["matte"] = True
            c["feather_pct"] = _num(L.get("feather_pct"), 0, 10, 0.0)
        if L.get("group"):
            c["group"] = re.sub(r"[^A-Za-z0-9_-]", "", str(L["group"]))[:16] or None
        if L.get("clip"):  # clipping mask: shows only inside the layer below
            cl = _dict(L["clip"])
            c["clip"] = {"feather_pct": _num(cl.get("feather_pct"), 0, 10, 0.0), "invert": cl.get("invert") is True}
        if L.get("mblur"):
            c["mblur"] = {"shutter": _num(_dict(L["mblur"]).get("shutter"), 0.1, 2, 0.5)}
        ex = _dict(L.get("exit"))  # exit animation before the layer ends (no keyframes)
        if ex.get("mode") in EXIT_MODES:
            c["exit"] = {"mode": ex["mode"], "dur": round(_num(ex.get("dur"), 0.05, 5, 0.5), 3)}
        lp = _dict(L.get("loopfx"))  # looping motion (no keyframes)
        if lp.get("mode") in LOOP_MODES:
            c["loopfx"] = {"mode": lp["mode"], "amt": round(_num(lp.get("amt"), 0.1, 10, 1), 3),
                           "speed": round(_num(lp.get("speed"), 0.05, 5, 1), 3)}
            if lp.get("seed"):  # (a split's second part keeps the first part's wiggle)
                c["loopfx"]["seed"] = str(lp["seed"])[:40]
        if L.get("follow_ref") is not None:  # the moment it was pinned to a surface tracker (it looks as it did then)
            c["follow_ref"] = round(_num(L["follow_ref"], 0, 600), 4)
        if L.get("behind") is True:  # goes behind whatever is in front of the surface it's pinned to
            c["behind"] = True
        q = L.get("follow_quad")  # pinned at a moment that's now in another shot: where the surface's corners were then
        if isinstance(q, list) and len(q) == 8 and all(isinstance(v, (int, float)) for v in q):
            c["follow_quad"] = [round(_num(v, -1e6, 1e6), 4) for v in q]
        if L.get("parent") and isinstance(L.get("parent_m"), list) and len(L["parent_m"]) == 6:
            c["parent"] = re.sub(r"[^A-Za-z0-9_-]", "", str(L["parent"]))[:16]
            c["parent_m"] = [_num(v, -1e6, 1e6) for v in L["parent_m"]]
        fx = _clean_filters(L.get("filters"))
        if fx:
            c["filters"] = fx
        keys = {}
        fx_keys = [f"fx.{f['id']}.{p_}" for f in fx for p_, spec in FILTERS[f["type"]]["params"].items() if spec.get("type") != "color"]
        for prop in (*KEY_PROPS, *fx_keys):
            ks = _dict(L.get("keys")).get(prop)
            ks = _clean_keys(ks)
            if ks:
                keys[prop] = ks
        c["keys"] = keys
        rest = _dict(L.get("rest"))
        lim = {"scale": (0, 50), "rot": (-3600, 3600), "opacity": (0, 1), "sx": (-50, 50), "sy": (-50, 50),
               "kx": (-85, 85), "ky": (-85, 85), "tx": (-85, 85), "ty": (-85, 85)}
        c["rest"] = {p_: _num(rest[p_], *lim[p_]) for p_ in lim if p_ in rest}
        if isinstance(L.get("draw"), dict):
            d = L["draw"]
            c["draw"] = {"start": _num(d.get("start"), 0, 600), "end": _num(d.get("end"), 0, 600),
                         "ease": ease_name(d.get("ease")),
                         "mode": _pick(d.get("mode"), ("draw", "measured", "write", "wipe", "fade", "brush", "pop", "sketch", "trace",
                                                                 "lpop", "lrise", "ltype"), "draw")}
            if _colour(d.get("color"), None):
                c["draw"]["color"] = _colour(d.get("color"))
        if L.get("glow"):
            g = _dict(L["glow"])
            c["glow"] = {"radius_pct": _num(g.get("radius_pct"), 0.05, 20, 1.0), "strength": _num(g.get("strength"), 0, 3, 0.8)}
            if _colour(g.get("color"), None):
                c["glow"]["color"] = _colour(g.get("color"))
        if "color" in L:
            c["color"] = _colour(L.get("color"))
        if L["type"] == "flip":
            c.update(frames=_clean_frames(L.get("frames")), hold=int(_num(L.get("hold"), 1, 12, 2)), loop=L.get("loop") is True)
        elif L["type"] == "stroke":
            pts = _clean_points(L.get("points"), times=True)
            c.update(points=pts, width_pct=_num(L.get("width_pct"), 0.01, 50, 0.4),
                     dash=_pick(L.get("dash"), ("solid", "dashed", "dotted"), "solid"))
            for flag in ("crisp", "closed", "noline"):  # shape / Line-tool lines
                if L.get(flag) is True:
                    c[flag] = True
            if _colour(L.get("fill"), None):
                c["fill"] = _colour(L["fill"])
            if L.get("arrow") in ("start", "end", "both"):
                c["arrow"] = L["arrow"]
        elif L["type"] == "image":
            src = (grab_dir / str(L.get("src") or "")).resolve()
            if grab_dir not in src.parents or src.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
                continue
            c.update(src=src.relative_to(grab_dir).as_posix(), w_pct=_num(L.get("w_pct"), 0.1, 1000, 20))
            q = L.get("seq")
            if isinstance(q, dict):  # an animated GIF / video clip: its frame folder (see add_media)
                sd = (grab_dir / str(q.get("dir") or "")).resolve()
                ext = q.get("ext") if q.get("ext") in ("png", "jpg") else None
                if ext and (grab_dir / "scene_assets").resolve() in sd.parents and sd.is_dir():
                    c["seq"] = {"dir": sd.relative_to(grab_dir).as_posix(), "n": int(_num(q.get("n"), 1, 100000, 1)),
                                "fps": _num(q.get("fps"), 1, 120, 15), "ext": ext, "loop": bool(q.get("loop", True)),
                                "speed": _num(q.get("speed"), 0.1, 10, 1)}
                    if q.get("foot") is True:  # follows the footage frame by frame (a Dolly take's heroes)
                        c["seq"]["foot"] = True
        else:
            font = Path(str(L.get("font") or "Montserrat-ExtraBold.ttf")).name
            c.update(text=str(L.get("text") or "")[:500], font=font, shear=_num(L.get("shear"), -1, 1),
                     box_pct=_nums(L.get("box_pct"), 4, [40, 45, 60, 55], -100, 200))
            if isinstance(L.get("count"), dict):  # count up: "{n}" counts from -> to over the draw-on
                cn = L["count"]
                c["count"] = {"from": _num(cn.get("from"), -1e9, 1e9, 0), "to": _num(cn.get("to"), -1e9, 1e9, 100),
                              "decimals": int(_num(cn.get("decimals"), 0, 3, 0))}
        out["layers"].append(c)
    if out["auto_length"]:
        out["duration"] = auto_duration(out)
    return out


def add_asset(grab_dir, name, data_url):
    """Save an image the user added in the Studio (e.g. painted in Krita) into the grab's scene_assets folder."""
    import base64
    raw = str(data_url).split(",", 1)[-1]
    try:
        blob = base64.b64decode(raw, validate=True)
    except ValueError as exc:
        raise ValueError("couldn't read that image") from exc
    if not blob:
        raise ValueError("no picture was sent")
    if len(blob) > 40 << 20:
        raise ValueError("image is over 40 MB")
    try:
        im = cv2.imdecode(np.frombuffer(blob, np.uint8), cv2.IMREAD_UNCHANGED)
    except cv2.error:
        im = None
    if im is None:
        raise ValueError("that file isn't an image Shtudio can read")
    stem = "".join(ch for ch in Path(str(name)).stem if ch.isalnum() or ch in "-_")[:40] or "image"
    d = Path(grab_dir) / "scene_assets"
    d.mkdir(exist_ok=True)
    f = d / f"{stem}-{new_id()}.png"
    imwrite(str(f), im)
    return f"scene_assets/{f.name}"


# ---------------------------------------------------------------- pictures, GIFs and video clips dropped in
PICTURE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
ANIM_EXT = {".gif"}
CLIP_EXT = {".mp4", ".mov", ".webm", ".mkv", ".m4v", ".avi"}
MEDIA_EXT = PICTURE_EXT | ANIM_EXT | CLIP_EXT
SEQ_MAX_SECONDS = 60  # longer clips are cut here (they become frames, which use disk + memory)
SEQ_MAX_SIDE = 1280   # video clips are scaled down to this long side


def _rate(txt, default=15.0):
    try:
        a, b = (txt.strip().splitlines() or ["0/1"])[0].split("/")
        r = float(a) / float(b)
        return r if 1 <= r <= 120 else default
    except (ValueError, ZeroDivisionError):
        return default


def add_media(grab_dir, path, name):
    """A dropped / picked file -> an image layer's fields. Still pictures become one PNG; animated GIFs and video
    clips become a numbered frame sequence (scene_assets/<name>-<id>/0001.png …) that the page shows frame by frame,
    so previews and renders stay exact. Returns {"src", "seq"?, "duration"?}. The file at path is used up."""
    path = Path(path)
    ext = Path(str(name)).suffix.lower()
    stem = "".join(ch for ch in Path(str(name)).stem if ch.isalnum() or ch in "-_")[:40] or "media"
    d = Path(grab_dir) / "scene_assets"
    d.mkdir(exist_ok=True)
    try:
        if ext in PICTURE_EXT:
            im = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_UNCHANGED)
            if im is None:
                raise ValueError("that file isn't a picture Shtudio can read")
            f = d / f"{stem}-{new_id()}.png"
            imwrite(str(f), im)
            return {"src": f"scene_assets/{f.name}"}
        if ext not in ANIM_EXT | CLIP_EXT:
            raise ValueError(f"Drop a picture, GIF or video ({', '.join(sorted(MEDIA_EXT))}).")
        clip = ext in CLIP_EXT
        # GIF frame delays vary: sample at its average rate (or 15). Clips keep theirs. Both capped at 30 fps.
        fps = min(30.0, _rate(_probe(path, "stream=avg_frame_rate"), 30.0 if clip else 15.0))
        fps = round(fps, 3)
        out = d / f"{stem}-{new_id()}"
        out.mkdir()
        fext = "jpg" if clip else "png"
        vf = f"fps={fps}" + (f",scale='if(gt(iw,ih),min({SEQ_MAX_SIDE},iw),-2)':'if(gt(iw,ih),-2,min({SEQ_MAX_SIDE},ih))'" if clip else "")
        cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(path), "-t", str(SEQ_MAX_SECONDS), "-an", "-vf", vf]
        cmd += ["-q:v", "3"] if clip else ["-pix_fmt", "rgba"]
        cmd += [str(out / f"%04d.{fext}")]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        n = len(list(out.glob(f"*.{fext}")))
        if r.returncode or not n:
            shutil.rmtree(out, ignore_errors=True)
            raise ValueError("couldn't read that " + ("video" if clip else "GIF") + (": " + r.stderr[-200:] if r.stderr else ""))
        rel = f"scene_assets/{out.name}"
        res = {"src": f"{rel}/0001.{fext}"}
        if n > 1:
            res["seq"] = {"dir": rel, "n": n, "fps": fps, "ext": fext, "loop": not clip}
            res["duration"] = round(n / fps, 3)
        return res
    finally:
        path.unlink(missing_ok=True)


# ---------------------------------------------------------------- heroes from a Dolly take's Players layer
HERO_MODES = ("outline", "glow", "front")
HERO_MAX_W = 1920  # frames are made at most this wide (outlines stay crisp, disk stays sane)


def _hex_bgr(c):
    c = str(c or "#ffffff").lstrip("#")
    try:
        r, g, b = int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    except (ValueError, IndexError):
        r = g = b = 255
    return b, g, r


def hero_frames(alpha, rgb, mode, color, width, glow):
    """One frame of a hero layer (BGRA, uint8) from the Players matte (alpha) and colour (rgb, BGR).
    outline: a solid line around every hero (outside them); glow: a soft halo; front: the heroes themselves
    (put above the drawings, so drawings pass behind them)."""
    h, w = alpha.shape
    if mode == "front":
        return np.dstack([rgb, alpha])
    out = np.zeros((h, w, 4), np.uint8)
    out[..., :3] = _hex_bgr(color)
    a = np.zeros((h, w), np.uint8)
    if mode == "outline" and width > 0:
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * width + 1, 2 * width + 1))
        a = cv2.subtract(cv2.dilate(alpha, k), alpha)  # the ring just outside the hero
    if mode == "glow" and glow <= 0:
        glow = 24.0
    if glow > 0:  # outline: an extra soft halo; glow: the halo is the whole effect
        r = max(1, int(round(glow / 4)))  # blurred at quarter size: wide glows stay cheap
        small = cv2.resize(alpha, (max(1, w // 4), max(1, h // 4)), interpolation=cv2.INTER_AREA)
        small = cv2.GaussianBlur(small, (0, 0), r)
        halo = cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR)
        halo = cv2.convertScaleAbs(halo, alpha=2.2 if mode == "glow" else 1.4)
        a = cv2.max(a, cv2.subtract(halo, alpha))  # never over the hero itself
    out[..., 3] = a
    return out


def hero_layer(grab_dir, take_dir, mode, color="#ffffff", width=6, glow=0, on_progress=None):
    """A Dolly take's players/players.mov -> a footage-synced frame sequence (scene_assets/hero-<mode>-<id>/),
    one frame per video frame from the start of the take. Returns an image layer's {src, seq, w_pct}."""
    if mode not in HERO_MODES:
        raise ValueError("Pick outline, glow or heroes in front.")
    mov = Path(take_dir) / "players" / "players.mov"
    if not mov.is_file():
        raise ValueError("This Dolly take has no Players layer. Export it again in Dolly with Players ticked.")
    info = _probe(mov, "stream=width,height,avg_frame_rate,nb_frames").strip().splitlines()[0].split(",")
    W, H, fps = int(info[0]), int(info[1]), _rate(info[2], 60.0)
    total = int(info[3]) if len(info) > 3 and info[3].isdigit() else 0
    if W > HERO_MAX_W:
        W, H = HERO_MAX_W, int(round(H * HERO_MAX_W / W / 2) * 2)
    width = int(_num(width, 0, 60, 6)) * W // 1920 or (1 if width else 0)  # px at 1920 wide, scaled to the frames
    glow = _num(glow, 0, 200, 0) * W / 1920
    d = Path(grab_dir) / "scene_assets" / f"hero-{mode}-{new_id()}"
    d.mkdir(parents=True)
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(mov), "-vf", f"scale={W}:{H}", "-pix_fmt", "bgra",
                          "-f", "rawvideo", "-"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    n, size = 0, W * H * 4
    try:
        while True:
            buf = p.stdout.read(size)
            if len(buf) < size:
                break
            fr = np.frombuffer(buf, np.uint8).reshape(H, W, 4)
            img = hero_frames(np.ascontiguousarray(fr[..., 3]), np.ascontiguousarray(fr[..., :3]), mode, color, width, glow)
            n += 1
            imwrite(str(d / f"{n:04d}.png"), img, [cv2.IMWRITE_PNG_COMPRESSION, 1])
            if on_progress and n % 15 == 0:
                on_progress(min(0.99, n / total) if total else 0.5)
    except BaseException:  # (a full drive mid-way: no half-made frames folder left in the scene)
        n = 0
        raise
    finally:
        p.stdout.close()
        err = p.stderr.read().decode(errors="ignore")
        p.stderr.close()
        p.wait()
        if not n:
            shutil.rmtree(d, ignore_errors=True)
    if not n:
        shutil.rmtree(d, ignore_errors=True)
        raise ValueError("Couldn't read the Players layer: " + err[-200:])
    rel = f"scene_assets/{d.name}"
    return {"src": f"{rel}/0001.png", "w_pct": 100,
            "seq": {"dir": rel, "n": n, "fps": round(fps, 3), "ext": "png", "loop": False, "foot": True}}


# ---------------------------------------------------------------- sound (a timing guide in the Studio)
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus"}


_file_cache, _file_cache_lock = {}, threading.Lock()
FILE_CACHE_MAX = 400  # remembered answers about files (oldest dropped past this, so it can't grow forever)


def file_key(path):
    """What a file looks like right now (size + modified time), or None if it isn't there."""
    try:
        st = os.stat(path)
    except (OSError, ValueError):
        return None
    return st.st_size, st.st_mtime_ns


def cached(kind, path, fn, *extra):
    """fn() remembered for this file until it changes (size / modified time): the shot strip, waveforms and
    "has sound?" ask about the same big files on every page load, focus and save. Nothing is kept for a missing
    file, and errors aren't kept either."""
    key = file_key(path)
    if key is None:
        return fn()
    ck = (kind, str(path), extra)
    with _file_cache_lock:
        hit = _file_cache.get(ck)
    if hit and hit[0] == key:
        return hit[1]
    val = fn()
    with _file_cache_lock:
        _file_cache.pop(ck, None)
        _file_cache[ck] = (key, val)  # (dicts keep insertion order: the first ones are the oldest)
        while len(_file_cache) > FILE_CACHE_MAX:
            _file_cache.pop(next(iter(_file_cache)))
    return val


def _probe(path, entries):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", entries, "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, timeout=30)
    return out.stdout


def has_audio(path):
    return cached("has_audio", path, lambda: "audio" in _probe(path, "stream=codec_type"))


def media_duration(path):
    try:
        return float(_probe(path, "format=duration").strip().splitlines()[0])
    except (ValueError, IndexError):
        return 0.0


def peaks(path, start=0.0, dur=None, rate=50):
    """Loudness outline of a file's sound: `rate` values per second, 0..1 (the waveform on the timeline).
    Remembered until the file changes (the page asks again on every load and song change)."""
    return list(cached("peaks", path, lambda: _peaks(path, start, dur, rate), round(start, 4), dur and round(dur, 4), rate))


def _peaks(path, start, dur, rate):
    sr = 4000
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{max(0.0, start):.3f}", "-i", str(path)]
    if dur:
        cmd += ["-t", f"{dur:.3f}"]
    cmd += ["-vn", "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"]
    raw = subprocess.run(cmd, capture_output=True, timeout=120).stdout
    a = np.abs(np.frombuffer(raw, np.int16).astype(np.float32)) / 32768
    step = sr // rate
    n = len(a) // step
    if not n:
        return []
    p = a[: n * step].reshape(n, step).max(axis=1)
    p = p / max(float(p.max()), 1e-6)
    return [round(float(v), 3) for v in p]


def footage_source(grab_dir):
    """The grab's source video and where the grab starts in it, if it has sound."""
    g = Path(grab_dir)
    meta = _read(g / "grab.json") or {}
    src = g.parent.parent / str(meta.get("video") or "")
    if not meta.get("video") or not src.is_file() or not has_audio(src):
        return None
    return {"file": src.name, "start": float(meta.get("start") or 0)}


def waveforms(grab_dir, scene):
    """Waveforms for the Studio timeline: the footage's sound under the grab, and the whole music track."""
    g = Path(grab_dir)
    out = {"footage": None, "music": None}
    fs = footage_source(g)
    if fs:
        out["footage"] = dict(fs, rate=50, peaks=peaks(g.parent.parent / fs["file"], fs["start"],
                                                    max(scene["duration"], foot_t(scene, scene["duration"]))))  # (sped up: more footage)
    m = (scene.get("audio") or {}).get("music")
    if m and (g / m["src"]).is_file():
        out["music"] = {"src": m["src"], "rate": 20, "peaks": peaks(g / m["src"], rate=20)}
    return out


# ---------------------------------------------------------------- lock-on tracking
TRACK_W = 640  # tracking works on a 640-wide copy of the footage (fast, and plenty for following an area)


def footage_frames(grab_dir, scene, start, end, width=None):
    """Grey frames of the footage from `start` to `end` seconds (scene time), 640 wide (or `width`), one per
    scene frame."""
    TRACK_W = int(width or globals()["TRACK_W"])
    g = Path(grab_dir)
    fps = scene["fps"]
    i0, i1 = int(round(start * fps)), int(round(end * fps))
    frames = sorted(g.glob("f_*.png"))
    if frames:
        for i in range(i0, min(i1, len(frames) - 1) + 1):
            im = imread(str(frames[i]), cv2.IMREAD_GRAYSCALE)
            yield cv2.resize(im, (TRACK_W, int(round(im.shape[0] * TRACK_W / im.shape[1] / 2) * 2)), interpolation=cv2.INTER_AREA)
        return
    v = video_footage(g)
    if not v:
        raise ValueError("Tracking needs footage behind the scene.")
    src = g.parent.parent / v["file"]
    h = int(round(scene["height"] * TRACK_W / scene["width"] / 2) * 2)
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{v['start'] + start:.3f}", "-i", str(src),
           "-vf", f"fps={fps},scale={TRACK_W}:{h},format=gray", "-frames:v", str(i1 - i0 + 1), "-f", "rawvideo", "-"]
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        for _ in range(i1 - i0 + 1):
            raw = p.stdout.read(TRACK_W * h)
            if len(raw) < TRACK_W * h:
                break
            yield np.frombuffer(raw, np.uint8).reshape(h, TRACK_W)
    finally:  # (stopped early: end ffmpeg rather than wait for it to finish decoding)
        if p.poll() is None:
            p.kill()
        p.stdout.close()
        p.wait()


def track_job(grab_dir, scene, track_id, on_progress=None):
    """Track one of the scene's tracks and save the result next to the scene (the page picks it up)."""
    tr = next((k for k in scene.get("tracks") or [] if k["id"] == track_id), None)
    if not tr or _safe_id(track_id) != track_id:
        raise ValueError("That track isn't in the scene (save first).")
    n = int(round((tr["end"] - tr["start"]) * scene["fps"])) + 1
    d = Path(grab_dir) / "tracks"
    d.mkdir(exist_ok=True)
    if tr.get("mode") == "surface" and scene.get("dolly"):  # a Dolly take: exact camera, placed not tracked
        import dolly
        take = dolly.load(scene["dolly"]["dir"])
        meta = _read(Path(grab_dir) / "grab.json") or {}
        vfps, vstart = float(meta.get("fps") or scene["fps"]), float(meta.get("start") or 0)
        ref = int(round((tr["ref"] - tr["start"]) * scene["fps"]))
        res = dolly.place_surface(take, tr["corners"], ref,
                                  lambda i: int(round((vstart + tr["start"] + i / scene["fps"]) * vfps)), n, on_progress)
        _write(d / f"{track_id}.json", {**res, "corners_ref": tr["corners"], "start": tr["start"], "end": tr["end"]})
        return len(res["corners"])
    if tr.get("mode") == "surface":  # a surface: 4 corners, perspective (frames streamed, tracked at 960 wide)
        import vision
        if n > 30 * 60 * 5:
            raise ValueError("That's over 5 minutes to track: shorten the tracker's time first.")
        ref = int(round((tr["ref"] - tr["start"]) * scene["fps"]))
        anchors = {int(f) - int(round(tr["start"] * scene["fps"])): v for f, v in (tr.get("anchors") or {}).items()}
        res = vision.track_surface(footage_frames(grab_dir, scene, tr["start"], tr["end"], vision.SURFACE_W),
                                   tr["corners"], ref, anchors, on_progress, n)
        _write(d / f"{track_id}.json", {**res, "corners_ref": tr["corners"], "start": tr["start"], "end": tr["end"]})
        return len(res["corners"])
    if tr.get("points"):  # anchor points: follow each point (forward and back from where they were placed)
        import vision
        if n > 30 * 60 * 3:
            raise ValueError("That's over 3 minutes to track: shorten the layer first.")
        ref = int(round((tr["ref"] - tr["start"]) * scene["fps"]))
        res = vision.track_points(footage_frames(grab_dir, scene, tr["start"], tr["end"]), tr["points"], ref,
                                  tr.get("feature_pct", 3.0), on_progress)
        _write(d / f"{track_id}.json", {**res, "points": tr["points"], "start": tr["start"], "end": tr["end"]})
        return len(res["motion"]["x_pct"])
    raise ValueError("Old area trackers can't track again: make a new one with the Track tool (M).")


def behind_job(grab_dir, scene, track_id, on_progress=None):
    """What passes in front of a surface, from the linked Dolly take's depth: one small see-through picture per video
    frame in scene_assets/behind-<id>/, named by the video's own frame numbers (so splits and trims keep working).
    The same surface over the same frames is only made once. -> the tracker's "front" {dir, from, to, fps}."""
    import dolly
    tr = next((k for k in scene.get("tracks") or [] if k["id"] == track_id and k.get("mode") == "surface"), None)
    if not tr:
        raise ValueError("That surface isn't in the scene any more.")
    if not scene.get("dolly"):
        raise ValueError("Going behind things needs the take's depth: link the Dolly take first (File ▸ Link a Dolly take).")
    grab_dir = Path(grab_dir)
    take = dolly.load(scene["dolly"]["dir"])
    meta = _read(grab_dir / "grab.json") or {}
    vfps, vstart = float(meta.get("fps") or scene["fps"]), float(meta.get("start") or 0)
    frame = lambda t: min(take["frames"] - 1, max(0, int(round((vstart + t) * vfps))))  # noqa: E731
    ref, a, b = frame(tr["ref"]), frame(tr["start"]), frame(tr["end"])
    W, H = take["width"], take["height"]
    # where it is in the game: as last placed, if that's still where its corners are now; else worked out again
    world = _dict(_dict(_read(grab_dir / "tracks" / f"{_safe_id(track_id)}.json")).get("dolly")).get("world")
    if world and take["views"][ref] is not None:
        px, front = dolly.project(take["views"][ref], take["proj"][ref], world, W, H)
        if not all(front) or abs(px / [W, H] * 100 - tr["corners"]).max() > 0.5:
            world = None
    if not world:
        world = dolly.place_surface(take, tr["corners"], 0, lambda i: ref, 1)["dolly"]["world"]
    start = round(dolly.bumps(take, world, ref, tr["corners"]), 1)
    key = json.dumps([str(scene["dolly"]["dir"]), [[round(v, 1) for v in p] for p in world], a, b, start, 1])
    d = grab_dir / "scene_assets" / f"behind-{hashlib.sha1(key.encode()).hexdigest()[:12]}"
    if not (d / "done").is_file():
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
        try:
            b = a + dolly.front_frames(take, world, a, b, d, start, on_progress) - 1
            (d / "done").write_text(str(b), encoding="utf-8")
        except BaseException:  # (stopped, or the drive is full: nothing half-made left)
            shutil.rmtree(d, ignore_errors=True)
            raise
    return {"dir": f"scene_assets/{d.name}", "from": a, "to": int((d / "done").read_text(encoding="utf-8")), "fps": vfps}


# ---------------------------------------------------------------- your own styles (shared by every scene)
STYLE_FILE = ".vidgrab-styles.json"  # in the library folder
STYLE_PROPS = ("x", "y", "scale", "rot", "opacity", "sx", "sy", "kx", "ky", "tx", "ty")


def clean_style(st):
    """A saved style: motion keys relative to when the layer starts (x/y as offsets), draw timing, and the look."""
    st = _dict(st)
    keys = {}
    for prop in STYLE_PROPS:
        ks = _dict(st.get("keys")).get(prop)
        ks = [[_num(k[0], 0, 60), _num(k[1], -1e4, 1e4), ease_name(k[2] if len(k) > 2 else None)]
              for k in (ks if isinstance(ks, list) else [])[:400] if isinstance(k, (list, tuple)) and len(k) >= 2]
        if ks:
            keys[prop] = sorted(ks, key=lambda k: k[0])
    out = {"keys": keys}
    d = _dict(st.get("draw"))
    if d:
        out["draw"] = {"at": _num(d.get("at"), 0, 60), "dur": _num(d.get("dur"), 0, 60), "ease": ease_name(d.get("ease")),
                       "mode": _pick(d.get("mode"), ("draw", "write", "wipe", "fade", "lpop", "lrise", "ltype"), "draw")}
    if st.get("glow"):
        g = _dict(st["glow"])
        out["glow"] = {"radius_pct": _num(g.get("radius_pct"), 0.05, 20, 0.8), "strength": _num(g.get("strength"), 0, 3, 0.9)}
    if st.get("dash") in ("solid", "dashed", "dotted"):
        out["dash"] = st["dash"]
    return out


# ---------------------------------------------------------------- your own assets (shared by every scene)
ASSET_DIR = ".vidgrab-assets"  # in the library folder: <name>.json + the pictures they use


def _asset_name(name):
    name = re.sub(r'[\\/:*?"<>|]', "", str(name or "")).strip()[:40]
    if not name:
        raise ValueError("Give the asset a name.")
    return name


def list_assets(library):
    """Your saved assets, then the built-in callout pack (kit.py: read-only)."""
    import kit
    d = Path(library) / ASSET_DIR
    out = []
    for f in sorted(d.glob("*.json")) if d.is_dir() else []:
        a = _read(f) or {}
        out.append({"name": f.stem, "layers": len(a.get("layers") or []), "length": a.get("length", 0)})
    mine = {a["name"] for a in out}
    for name, Ls in kit.kit().items():
        if name not in mine:
            out.append({"name": name, "layers": len(Ls), "builtin": True,
                        "length": round(max(_layer_end(L) for L in Ls), 2)})
    return out


def _layer_end(L):
    ts = [L["draw"]["end"]] if L.get("draw") else []
    ts += [k[0] for ks in (L.get("keys") or {}).values() for k in ks]
    return max(ts) if ts else 0.0


def save_asset(library, grab_dir, name, layers):
    """Save layers (their look and animation) as a reusable asset. Times are stored from 0 (the earliest start);
    pictures they use are copied in, so the asset works in any scene."""
    name = _asset_name(name)
    sc = clean({"layers": layers, "fps": 30, "duration": 600}, grab_dir)
    Ls = sc["layers"]
    if not Ls:
        raise ValueError("Select the layers to save first.")
    d = Path(library) / ASSET_DIR
    d.mkdir(parents=True, exist_ok=True)
    pics = d / "pictures"
    t0 = min(_layer_start(L) for L in Ls)
    for L in Ls:
        _shift_layer(L, -t0)
        for key in ("src",):
            if L.get(key):
                src = Path(grab_dir) / L[key]
                if src.is_file():
                    pics.mkdir(exist_ok=True)
                    shutil.copy2(src, pics / src.name)
                    L[key] = f"pictures/{src.name}"
        if L.get("seq"):  # a GIF / clip: its frames come along too
            sd = Path(grab_dir) / L["seq"]["dir"]
            if sd.is_dir():
                shutil.copytree(sd, pics / sd.name, dirs_exist_ok=True)
                L["seq"]["dir"] = f"pictures/{sd.name}"
                L["src"] = f"pictures/{sd.name}/{Path(L['src']).name}"
        L.pop("follow", None), L.pop("follow_camera", None)
        L.pop("parent", None), L.pop("parent_m", None)
    length = max(auto_duration({"fps": 30, "layers": Ls}) - 0.5, 0)
    _write(d / f"{name}.json", {"layers": Ls, "length": round(length, 3)})
    return list_assets(library)


LAYER_PICTURE_EXT = (".png", ".jpg", ".jpeg", ".webp")  # what an image layer's src can be (see clean)


def _no_links(d, names):
    """copytree's ignore: leave out links (one inside a shot could point anywhere on the computer)."""
    return [n for n in names if os.path.islink(os.path.join(d, n))]


def bring_files(from_dir, grab_dir, files):
    """Copy pasted layers' pictures (files or GIF / clip frame folders) from another shot into this one, at the same
    place, so the pasted layers' paths keep working. Only what a layer can point at, inside the other shot's folder:
    pictures, and frame folders in scene_assets/ (never the shot's own files: scene.json, grab.json, trackers).
    A picture outside scene_assets/ that this shot already has (its own footage frames) is never replaced.
    Returns the count."""
    src_root, dst_root = Path(from_dir).resolve(), Path(grab_dir).resolve()
    assets = src_root / "scene_assets"
    n = 0
    for rel in list(files if isinstance(files, list) else [])[:500]:
        rel = str(rel or "")
        try:
            s = (src_root / rel).resolve()
            d = (dst_root / rel).resolve()
            if src_root not in s.parents or dst_root not in d.parents or not s.exists():
                continue
            if s.is_dir():
                if assets not in s.parents:
                    continue
                d.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(s, d, dirs_exist_ok=True, ignore=_no_links)
            elif s.suffix.lower() in LAYER_PICTURE_EXT:
                if d.exists() and assets not in s.parents and d.stat().st_size != s.stat().st_size:
                    continue  # (this shot's own picture of the same name)
                if not d.exists() or d.stat().st_size != s.stat().st_size:
                    d.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(s, d)
            else:
                continue
        except (OSError, ValueError, shutil.Error):  # (one that can't be copied doesn't stop the rest)
            continue
        n += 1
    return n


def load_asset(library, grab_dir, name, at=0.0):
    """An asset's layers, ready to add to this scene at time `at` (its pictures copied into the scene)."""
    name = _asset_name(name)
    d = Path(library) / ASSET_DIR
    a = _read(d / f"{name}.json")
    if not a:
        import kit
        if name in kit.kit():  # a built-in callout (yours of the same name win)
            a = {"layers": kit.kit()[name]}
    if not a:
        raise ValueError("That asset isn't there any more.")
    dest = Path(grab_dir) / "scene_assets"
    dest.mkdir(exist_ok=True)
    Ls = a.get("layers") or []
    for L in Ls:
        _shift_layer(L, float(at))
        if L.get("seq"):
            sd = d / L["seq"]["dir"]
            if sd.is_dir():
                shutil.copytree(sd, dest / sd.name, dirs_exist_ok=True)
                L["seq"]["dir"] = f"scene_assets/{sd.name}"
                L["src"] = f"scene_assets/{sd.name}/{Path(L['src']).name}"
        elif L.get("src"):
            src = d / L["src"]
            if src.is_file():
                shutil.copy2(src, dest / src.name)
                L["src"] = f"scene_assets/{src.name}"
    return clean({"layers": Ls, "fps": 30, "duration": 600}, grab_dir)["layers"]


def delete_asset(library, name):
    f = Path(library) / ASSET_DIR / f"{_asset_name(name)}.json"
    if not f.is_file():
        import kit
        if _asset_name(name) in kit.kit():
            raise ValueError("That's a built-in callout: it can't be deleted (save your own version to replace it).")
    f.unlink(missing_ok=True)
    return list_assets(library)


def _layer_start(L):
    ts = [L["draw"]["start"]] if L.get("draw") else []
    ts += [k[0] for ks in (L.get("keys") or {}).values() for k in ks]
    ts += [f["t"] for f in L.get("frames") or []]
    return min(ts) if ts else 0.0


def _shift_layer(L, d):
    """Move a layer in time (draw-on, keyframes, flipbook frames, measured stroke timing, its end)."""
    r = lambda v: round(max(0.0, v + d), 4)  # noqa: E731
    if L.get("draw"):
        L["draw"]["start"], L["draw"]["end"] = r(L["draw"]["start"]), r(L["draw"]["end"])
    for ks in (L.get("keys") or {}).values():
        for k in ks:
            k[0] = r(k[0])
    for f in L.get("frames") or []:
        f["t"] = r(f["t"])
    for q in L.get("points") or []:
        if len(q) > 3 and q[3] is not None:
            q[3] = r(q[3])
    if L.get("out") is not None:
        L["out"] = r(L["out"])
    if L.get("in") is not None:
        L["in"] = r(L["in"])


def load_styles(library):
    return _dict(_read(Path(library) / STYLE_FILE))


def save_style(library, name, style):
    name = str(name or "").strip()[:40]
    if not name:
        raise ValueError("Give the style a name.")
    styles = load_styles(library)
    if len(styles) >= 300 and name not in styles:
        raise ValueError("That's 300 styles: delete some first.")
    styles[name] = clean_style(style)
    _write(Path(library) / STYLE_FILE, styles)
    return styles


def delete_style(library, name):
    styles = load_styles(library)
    styles.pop(str(name), None)
    _write(Path(library) / STYLE_FILE, styles)
    return styles


HISTORY = "scene_history"  # dated copies of the scene, newest last
KEEP_VERSIONS = 50
VERSION_RE = re.compile(r"^\d{8}-\d{6}-\d{3}(-\d+)?-(auto|save)\.json$")  # date-time-ms: names sort by time


def _read(f):
    try:
        return json.loads(Path(f).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


_write_locks, _locks_guard = {}, threading.Lock()


def _folder_lock(d):
    with _locks_guard:
        return _write_locks.setdefault(str(Path(d).resolve()).lower(), threading.RLock())


def _dump(data):
    return json.dumps(data, indent=1)


def _write(f, data, text=None):
    """Write to a temp file, then swap it in: a crash mid-write can't leave a half-written scene. One write at a time
    per folder (autosave + Save + a render can land together), each with its own temp file; Windows may hold the
    file for a moment (antivirus, another reader), so the swap is retried briefly. `text`: data already turned
    into JSON (big scenes are only turned into text once per save)."""
    f = Path(f)
    text = _dump(data) if text is None else text
    with _folder_lock(f.parent):
        tmp = f.with_name(f"{f.name}.{uuid.uuid4().hex[:8]}.tmp")
        try:
            tmp.write_text(text, encoding="utf-8")
        except OSError:  # (a full drive: don't leave the half-written temp file behind)
            tmp.unlink(missing_ok=True)
            raise
        for attempt in range(20):
            try:
                os.replace(tmp, f)
                return
            except PermissionError:
                if attempt == 19:
                    tmp.unlink(missing_ok=True)
                    raise
                time.sleep(0.05)


def load(grab_dir):
    f = Path(grab_dir) / "scene.json"
    return _read(f) if f.exists() else None


HEAVY_TRACK_KEYS = ("plane", "quality", "motion", "paths")  # per-frame tracker data: big, and rarely changes


def snapshot(grab_dir, scene, kind, text=None):
    """Keep a dated copy in scene_history/ (skipped if nothing changed since the last one). Keeps the newest 50.
    Tracker frame data is kept once in scene_history/data/ (named by its content) and the versions point to it, so
    50 versions of a tracker-heavy shot don't hold 50 copies of the same frames. Versions are written without the
    indenting scene.json has (a third of the size on disk for drawing-heavy scenes, and quicker to list)."""
    h = Path(grab_dir) / HISTORY
    h.mkdir(exist_ok=True)
    with _folder_lock(h):
        return _snapshot(h, _slim(h, scene), kind)


def _hdump(data):
    return json.dumps(data, separators=(",", ":"))


def _slim(h, scene):
    tracks = scene.get("tracks") if isinstance(scene.get("tracks"), list) else []
    if not any(isinstance(k, dict) and k.get(key) for k in tracks for key in HEAVY_TRACK_KEYS):
        return scene
    d = h / "data"
    d.mkdir(exist_ok=True)
    slim = []
    for k in tracks:
        if not isinstance(k, dict):
            slim.append(k)
            continue
        k = dict(k)
        for key in HEAVY_TRACK_KEYS:
            if k.get(key):
                t = json.dumps(k[key], separators=(",", ":"))
                ref = hashlib.sha1(t.encode()).hexdigest()[:24]
                f = d / f"{ref}.json"
                # (named by its content, so one that's there is the same data, unless the drive cut it short:
                # then it's written again; json.dumps text is plain ASCII, so its length is the file's size)
                if file_key(f) is None or file_key(f)[0] != len(t):
                    _write(f, None, t)
                k[key] = {"$data": ref}
        slim.append(k)
    return {**scene, "tracks": slim}


class MissingData(ValueError):
    pass


def _full(h, sc):
    """A version with its tracker data put back (versions from before the data folder are already whole). Data
    that's gone or damaged is refused with a plain message rather than handing back a tracker with no frames
    (restoring that would quietly wipe the tracker the next time the scene is saved)."""
    for k in sc.get("tracks") or []:
        if not isinstance(k, dict):
            continue
        for key in HEAVY_TRACK_KEYS:
            v = k.get(key)
            if isinstance(v, dict) and "$data" in v:
                ref = str(v["$data"])
                data = _read(h / "data" / f"{ref}.json") if re.fullmatch(r"[0-9a-f]{24}", ref) else None
                if data is None:
                    raise MissingData("This version's tracker data is missing or damaged (scene_history/data), so it "
                                      "can't be brought back whole: pick another version.")
                k[key] = data
    return sc


_version_info = {}  # version file -> (file_key, layer count): versions never change, so each is read once


def _version_layers(f):
    key = file_key(f)
    hit = _version_info.get(str(f))
    if hit and hit[0] == key:
        return hit[1]
    sc = _read(f)
    n = len(sc.get("layers") or []) if isinstance(sc, dict) and isinstance(sc.get("layers"), list) else 0
    if key:
        if len(_version_info) > 2000:  # (many shots over a long session: start over rather than grow forever)
            _version_info.clear()
        _version_info[str(f)] = (key, n)
    return n


def _snapshot(h, scene, kind):
    text = _hdump(scene)
    versions = sorted(h.glob("*.json"))
    if versions:  # (same text = same scene: comparing text is much quicker than reading a big scene back in)
        try:
            same = versions[-1].read_text(encoding="utf-8") == text
        except OSError:
            same = False
        if same:
            return versions[-1].name
    now = datetime.now()
    now = now.replace(microsecond=now.microsecond // 1000 * 1000)  # (names keep whole milliseconds)
    # names sort by time, so a new one must sort after the newest: two saves in the same millisecond (a "-2-" name
    # sorts before the first), or the clock going back an hour when summer time ends, would put it first (and the
    # next prune would delete it). Then it takes the newest's time plus a millisecond.
    for v in reversed(versions):
        try:
            last = datetime.strptime(v.name[:19], "%Y%m%d-%H%M%S-%f")
        except ValueError:
            continue
        if now <= last:
            now = last + timedelta(milliseconds=1)
        break
    stamp = now.strftime("%Y%m%d-%H%M%S-") + f"{now.microsecond // 1000:03d}"
    f, n = h / f"{stamp}-{kind}.json", 2
    while f.exists():
        f, n = h / f"{stamp}-{n}-{kind}.json", n + 1
    _write(f, scene, text)
    key = file_key(f)
    if key and isinstance(scene.get("layers"), list):  # (the Versions list needn't read it back in)
        _version_info[str(f)] = (key, len(scene["layers"]))
    old = sorted(h.glob("*.json"))[:-KEEP_VERSIONS]
    gone = set()
    for o in old:
        try:
            gone.update(_DATA_REF.findall(o.read_text(encoding="utf-8")))
        except OSError:
            pass
        o.unlink(missing_ok=True)
        _version_info.pop(str(o), None)
    if gone and (h / "data").is_dir():  # tracker data the removed versions used that no version points to now
        # (newest first: the data usually lives on in the latest versions, so this stops after a file or two)
        for v in sorted(h.glob("*.json"), reverse=True):
            try:
                gone.difference_update(_DATA_REF.findall(v.read_text(encoding="utf-8")))
            except OSError:
                return f.name  # (can't tell what's in use: keep everything)
            if not gone:
                break
        for ref in gone:
            (h / "data" / f"{ref}.json").unlink(missing_ok=True)
    return f.name


_DATA_REF = re.compile(r'"\$data":\s*"([0-9a-f]{24})"')


def save(grab_dir, scene):
    """Save the scene (and a version). Any autosave is now superseded."""
    text = _dump(scene)
    _write(Path(grab_dir) / "scene.json", scene, text)
    snapshot(grab_dir, scene, "save", text)
    (Path(grab_dir) / "scene.autosave.json").unlink(missing_ok=True)


def autosave(grab_dir, scene):
    """Unsaved work, kept safe: its own file (never overwrites what you saved) plus a version."""
    text = _dump(scene)
    _write(Path(grab_dir) / "scene.autosave.json", scene, text)
    return snapshot(grab_dir, scene, "auto", text)


def unsaved_work(grab_dir):
    """Autosaved work that's newer than the last save and different from it, or None."""
    g = Path(grab_dir)
    a, s = g / "scene.autosave.json", g / "scene.json"
    if not a.exists():
        return None
    if s.exists() and s.stat().st_mtime >= a.stat().st_mtime:
        return None
    sc = _read(a)  # (read once: scenes can be megabytes)
    if sc and s.exists() and sc == _read(s):
        return None
    return {"time": datetime.fromtimestamp(a.stat().st_mtime).isoformat(timespec="seconds"),
            "layers": len((sc or {}).get("layers") or [])} if sc else None


def versions(grab_dir):
    """Saved and autosaved versions, newest first."""
    out = []
    for f in sorted((Path(grab_dir) / HISTORY).glob("*.json"), reverse=True):
        if not VERSION_RE.match(f.name):
            continue
        try:
            when = datetime.strptime(f.name[:15], "%Y%m%d-%H%M%S")
        except ValueError:  # (a name that looks right but isn't a real date)
            continue
        out.append({"id": f.name, "time": when.isoformat(timespec="seconds"),
                    "kind": "autosave" if f.name.endswith("-auto.json") else "saved",
                    "layers": _version_layers(f)})
    return out


def version(grab_dir, vid):
    """One version's scene. vid must be a name from versions() (nothing else can be read this way)."""
    if not isinstance(vid, str) or not VERSION_RE.match(vid):
        raise ValueError("unknown version")
    h = Path(grab_dir) / HISTORY
    with _folder_lock(h):  # (a save landing now could drop the oldest version and its data mid-read)
        sc = _read(h / vid)
        if not isinstance(sc, dict):
            raise ValueError("that version is gone")
        return _full(h, sc)


def footage_parts(sc):
    """How the footage plays through the scene: [{"kind": "run" | "hold", "at": scene s, "len": s, "foot": footage s
    from the shot's start (retimed seconds with a Speed remap: see export_footage)}]. "hold" = a freeze frame
    (the footage held at `foot`). Used by the shot's sound and by
    the CapCut export, so both follow the freezes exactly like the page does."""
    dur, out, t, fl = float(sc["duration"]), [], 0.0, 0.0
    for f in sc.get("freezes") or []:
        if f["at"] > t + 1e-6:
            out.append({"kind": "run", "at": t, "len": f["at"] - t, "foot": fl})
            fl += f["at"] - t
        out.append({"kind": "hold", "at": f["at"], "len": f["dur"], "foot": fl})
        t = f["at"] + f["dur"]
    if dur > t + 1e-6:
        out.append({"kind": "run", "at": t, "len": dur - t, "foot": fl})
    return [p for p in out if p["len"] > 1e-3]


def _atempo(v):
    """ffmpeg's atempo takes 0.5..2 per step: chain steps for any speed (the pitch stays put)."""
    out = []
    while v < 0.5 - 1e-9:
        out.append("atempo=0.5")
        v /= 0.5
    while v > 2 + 1e-9:
        out.append("atempo=2")
        v /= 2
    return out + [f"atempo={v:.6f}"]


def retimed_clip(grab_dir, sc):
    """The shot's footage played through the Speed remap, as its own video (scene/retimed-<id>.mp4, made once per
    remap): every frame is the exact one the page shows; the game's sound is sped up / slowed down with its pitch
    kept (ramps in short steps). The CapCut project and the finished video's sound use it, so nothing drifts.
    -> (path, length in seconds), or None when the shot isn't a video."""
    v = video_footage(grab_dir)
    src = Path(grab_dir).parent.parent / v["file"] if v else None
    if not src or not src.is_file():
        return None
    meta = _read(Path(grab_dir) / "grab.json") or {}
    vfps, fps = float(meta.get("fps") or sc["fps"]), float(sc["fps"])
    W, H = int(meta.get("width") or sc["width"]), int(meta.get("height") or sc["height"])
    flen = v["end"] - v["start"]
    rlen = retimed(sc, flen)
    key = json.dumps([sc["retime"], v, fps, src.stat().st_mtime, W, H], sort_keys=True)
    out = Path(grab_dir) / "scene" / f"retimed-{hashlib.sha1(key.encode()).hexdigest()[:10]}.mp4"
    if out.is_file() and out.stat().st_size > 0:
        return out, rlen
    out.parent.mkdir(parents=True, exist_ok=True)
    for old in out.parent.glob("retimed-*.mp4"):  # (only the latest remap's clip is kept)
        old.unlink(missing_ok=True)
    # the sound: one piece per steady stretch, ramps in ~0.25 s steps, each sped with atempo
    chain, labels = [], []
    if has_audio(src):
        edges = []
        for a, b, qa, qb, _ in _retime_segs(sc["retime"]):
            b = min(b, flen)
            if b <= a:
                continue
            n = 1 if qa == qb else max(1, int(math.ceil((b - a) * (qa + qb) / 2 / 0.25)))
            edges += [(a + (b - a) * i / n, a + (b - a) * (i + 1) / n) for i in range(n)]
        for i, (a, b) in enumerate(edges):
            ln = retimed(sc, b) - retimed(sc, a)
            if ln < 1e-3:
                continue
            chain.append(f"[1:a]atrim=start={v['start'] + a:.4f}:end={v['start'] + b:.4f},asetpts=PTS-STARTPTS,"
                         + ",".join(_atempo((b - a) / ln)) + f",aresample=48000,aformat=channel_layouts=stereo[p{i}]")
            labels.append(f"[p{i}]")
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-"]
    if labels:
        chain.append(f"{''.join(labels)}concat=n={len(labels)}:v=0:a=1,apad[aout]")
        cmd += ["-i", str(src), "-filter_complex", ";".join(chain), "-map", "0:v", "-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]
    tmp = out.with_name(out.stem + ".part.mp4")
    cmd += ["-c:v", "libx264", "-crf", "16", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-t", f"{rlen:.4f}", str(tmp)]
    import renderer  # (its in-order decoder hands out the frame shown at each moment)
    foot = renderer._Footage(src, v["start"], vfps, W, H)
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for k in range(max(1, int(round(rlen * fps)))):
            fi = shown_frame((v["start"] + raw_t(sc, k / fps)) * vfps)
            proc.stdin.write(foot.get(fi).tobytes())
        proc.stdin.close()
    except (BrokenPipeError, OSError):
        pass
    finally:
        foot.close()
    err = proc.stderr.read().decode(errors="ignore")
    if proc.wait() or not tmp.is_file():
        tmp.unlink(missing_ok=True)
        raise RuntimeError("Making the sped-up / slowed-down footage failed: " + err[-300:])
    tmp.replace(out)
    return out, rlen


def export_footage(grab_dir, sc):
    """Where the shot's footage (and its sound) is read from for exports: (video file, start seconds in it). With a
    Speed remap that's the retimed clip from its start (footage_parts' "foot" is then in its time), else the video
    from the shot's In. None when the shot isn't a video."""
    if sc.get("retime"):
        c = retimed_clip(grab_dir, sc)
        return (c[0], 0.0) if c else None
    v = video_footage(grab_dir)
    src = Path(grab_dir).parent.parent / v["file"] if v else None
    return (src, v["start"]) if src and src.is_file() else None


def add_shot_sound(grab_dir, sc, mp4):
    """The finished video (footage + drawings) gets the shot's own sound: the footage audio from In to Out at the
    shot's volume, silent through freeze frames, with its fade in / out. (The song stays a timing guide.)"""
    fs = export_footage(grab_dir, sc)  # (with a Speed remap: the retimed clip, its sound already sped / slowed)
    src = fs[0] if fs else None
    if not src or not has_audio(src):
        return False
    v = {"start": fs[1]}
    a = sc.get("audio") or {}
    dur = float(sc["duration"])
    chain, labels = [], []
    for i, p in enumerate(footage_parts(sc)):
        kind, ln = p["kind"], p["len"]
        if kind == "run":
            s0 = v["start"] + p["foot"]
            chain.append(f"[1:a]atrim=start={s0:.4f}:end={s0 + ln:.4f},asetpts=PTS-STARTPTS,"
                         f"aresample=48000,aformat=channel_layouts=stereo[p{i}]")
        else:
            chain.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={ln:.4f}[p{i}]")
        labels.append(f"[p{i}]")
    if not labels:
        return False
    post = f"volume={a.get('footage_gain', 1):.3f}"
    if a.get("fade_in"):
        post += f",afade=t=in:st=0:d={min(a['fade_in'], dur):.3f}"
    if a.get("fade_out"):
        post += f",afade=t=out:st={max(0.0, dur - a['fade_out']):.3f}:d={min(a['fade_out'], dur):.3f}"
    chain.append(f"{''.join(labels)}concat=n={len(labels)}:v=0:a=1,{post}[aout]")
    tmp = Path(mp4).with_name(Path(mp4).stem + ".sound.mp4")
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(mp4), "-i", str(src), "-filter_complex", ";".join(chain),
                        "-map", "0:v", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-t", f"{dur:.4f}",
                        str(tmp)], capture_output=True, text=True)
    if r.returncode or not tmp.is_file():
        tmp.unlink(missing_ok=True)
        raise RuntimeError("Adding the sound failed: " + (r.stderr or "")[-300:])
    tmp.replace(mp4)
    return True


# ------------------------------------------------------------------ shots (one video, several Studio scenes)
def _slice_track_data(k, cut, stop=None, result_file=False):
    """Keep only frames cut..stop of a tracker's per-frame results (in the scene's tracker or its result file).
    ("corners" is per-frame only in a result file: in the scene it's the 4 corners the tracker was placed with.)"""
    for key in ("plane", "quality") + (("corners",) if result_file else ()):
        if isinstance(k.get(key), list):
            k[key] = k[key][cut:stop]
    m = k.get("motion")
    if isinstance(m, dict):
        k["motion"] = {n: v[cut:stop] for n, v in m.items() if isinstance(v, list)} or None
        if k["motion"] and not k["motion"].get("zoom_pct"):
            k["motion"] = None
    if isinstance(k.get("paths"), list):
        k["paths"] = [p[cut:stop] if isinstance(p, list) else p for p in k["paths"]]


def _hold_pins(sc, lo, hi):
    """Before the footage outside lo..hi is cut away: a surface tracker placed out there is described by its corners
    at the nearest kept frame, and a layer pinned out there remembers the surface as it was (follow_quad), so
    everything still looks exactly the same."""
    fps, tracks = sc["fps"], {k["id"]: k for k in sc.get("tracks") or [] if k.get("plane")}

    def quad(k, t):
        f = k["plane"][max(0, min(len(k["plane"]) - 1, int(round((t - k["start"]) * fps))))]
        return f[:8] if len(f) < 9 or f[8] > 0 else None  # (None: behind the camera then)

    for L in sc["layers"]:
        k = tracks.get(L.get("follow"))
        if k and not L.get("follow_quad"):
            r = foot_t(sc, L["follow_ref"]) if L.get("follow_ref") is not None else k.get("ref") or 0
            q = quad(k, r) if not lo - 1e-6 <= r <= hi + 1e-6 else None
            if q:
                L["follow_quad"] = list(q)
    for k in tracks.values():
        r = k.get("ref") or 0
        if not lo - 1e-6 <= r <= hi + 1e-6:
            r = min(max(r, lo, k["start"]), hi, k["end"])
            q = quad(k, r)
            if q:
                k["corners"], k["ref"] = [list(q[i:i + 2]) for i in (0, 2, 4, 6)], round(r, 4)


def cut_tail(grab_dir, sc, length):
    """The footage after `length` seconds taken off the end (a split's first part): freeze frames, Speed sections,
    markers and tracker results out there go too. Returns the scene (not saved)."""
    fps, end = sc["fps"], scene_t(sc, length)
    _hold_pins(sc, 0, length)
    off, fz = 0.0, []
    for f in sc.get("freezes") or []:
        if f["at"] - off < retimed(sc, length) - 1e-9:
            fz.append(f)
        off += f["dur"]
    sc["freezes"] = fz
    rt = sc.get("retime")
    if rt:
        n = sum(1 for x in rt["splits"] if x < length - 0.01)
        sc["retime"] = _clean_retime(dict(rt, splits=rt["splits"][:n], speeds=rt["speeds"][:n + 1], eases=rt["eases"][:n]))
        if not sc["retime"]:
            sc.pop("retime")
    if sc.get("markers"):
        sc["markers"] = [m for m in sc["markers"] if m.get("beat") or m["t"] < end - 1e-6]
    keep = []
    for k in sc.get("tracks") or []:
        f = Path(grab_dir) / "tracks" / f"{k['id']}.json"
        if k["start"] >= length:
            f.unlink(missing_ok=True)
            continue
        if k["end"] > length:
            k["end"] = round(length, 4)
            if k.get("ref") is not None:
                k["ref"] = min(k["ref"], k["end"])
            n = int(round((k["end"] - k["start"]) * fps)) + 1
            _slice_track_data(k, 0, n)
            if k.get("anchors"):
                k["anchors"] = {a: v for a, v in k["anchors"].items() if int(a) <= length * fps}
            res = _read(f)
            if isinstance(res, dict):
                res["end"] = k["end"]
                _slice_track_data(res, 0, n, result_file=True)
                _write(f, res)
        keep.append(k)
    sc["tracks"] = keep
    ids = {k["id"] for k in keep}
    for L in sc["layers"]:
        if L.get("follow") not in (None, "", "camera") and L["follow"] not in ids:
            L["follow"] = None
            L.pop("follow_ref", None), L.pop("follow_quad", None)
    sc["duration"] = round(retimed(sc, length) + sum(f["dur"] for f in fz), 4)
    return sc


def shot_part(grab_dir, sc, a, b, length):
    """Footage a..b of a shot `length` seconds long, as its own scene: only the layers that show in it (split shots).
    grab_dir is the part's own folder: its tracker results are cut to match. Returns the scene (not saved)."""
    ta, tb = scene_t(sc, a), scene_t(sc, b)
    last = b >= length - 1e-6

    def shows(L):
        start = L["in"] if L.get("in") is not None else (L.get("draw") or {}).get("start") or 0
        return (last or start < tb - 1e-6) and (a <= 0 or L.get("out") is None or L["out"] > ta + 1e-6)

    Ls = sc["layers"]
    keep = {L["id"] for L in Ls if L.get("matte") or shows(L)}
    for i in range(len(Ls) - 1, 0, -1):  # (what a kept layer is clipped to, or moves with, stays with it)
        if Ls[i]["id"] in keep and Ls[i].get("clip"):
            keep.add(Ls[i - 1]["id"])
    by = {L["id"]: L for L in Ls}
    for i in list(keep):
        while (i := by[i].get("parent")) in by and i not in keep:
            keep.add(i)
    sc["layers"] = [L for L in Ls if L["id"] in keep]
    if not last:
        cut_tail(grab_dir, sc, b)
    audio = sc.get("audio") or {}
    if a > 0:
        shift_footage(grab_dir, sc, a, b - a)
        audio["fade_in"] = 0
        if audio.get("music"):  # the song carries on from where the part before it left off, with its beats
            audio["music"]["start_at"] = round((audio["music"].get("start_at") or 0) + ta, 4)
        if sc.get("markers"):
            sc["markers"] = [m for m in (dict(m, t=round(m["t"] - ta, 4)) if m.get("beat") else m for m in sc["markers"]) if m["t"] >= 0]
    if not last:
        audio["fade_out"] = 0
        if sc.get("markers"):
            sc["markers"] = [m for m in sc["markers"] if m["t"] < sc["duration"]]
    return sc


NOT_IN_SPLIT = {"scene.json", "scene.autosave.json", "grab.json", "thumb.jpg", "scene", "scene_history"}  # (made again for each shot)


def split_shot(grab_dir, sc, times):
    """Cut a shot into several at these moments of the video (seconds in the video file). The shot keeps the first
    part; the others become new shots with their own copy of the layers, pictures and trackers that show in them.
    Returns the new shots' folder names."""
    gdir = Path(grab_dir)
    meta = _read(gdir / "grab.json") or {}
    s, e, fps = float(meta["start"]), float(meta["end"]), float(meta.get("fps") or sc["fps"])
    cuts = []
    for t in sorted({round(round((float(t) - s) * fps) / fps, 4) for t in times}):  # (on a frame)
        if t - (cuts[-1] if cuts else 0) >= 0.1 and e - s - t >= 0.1:
            cuts.append(t)
    if not cuts:
        raise ValueError("Pick a time inside the shot (at least 0.1 s from either end).")
    if len(cuts) > 60:
        raise ValueError("That's more than 60 cuts: split it in a few goes.")
    L = e - s
    edges = [0.0, *cuts, L]
    name = str(meta.get("name") or "")
    made = []
    try:
        for i in range(1, len(edges) - 1):  # the new shots first: grab.json last, so a half-made one is never a shot
            g = gdir.parent / f"shot-{new_id()[:6]}"
            made.append(g)
            shutil.copytree(gdir, g, ignore=lambda d, names: [n for n in names if (Path(d) == gdir and n in NOT_IN_SPLIT)
                                                              or Path(d, n).is_symlink()])
            part = shot_part(g, json.loads(json.dumps(sc)), edges[i], edges[i + 1], L)
            save(g, clean(part, g))
        first = shot_part(gdir, json.loads(json.dumps(sc)), 0, edges[1], L)
    except Exception:
        for g in made:
            shutil.rmtree(g, ignore_errors=True)
        raise
    save(gdir, clean(first, gdir))
    for i, g in enumerate(made, 1):
        m = {k: meta[k] for k in ("video", "fps", "width", "height", "mode") if k in meta}
        _write(g / "grab.json", {**m, "start": round(s + edges[i], 4), "end": round(s + edges[i + 1], 4),
                                 "name": f"{name} {i + 1}"[:60] if name else ""})
    _write(gdir / "grab.json", dict(meta, end=round(s + edges[1], 4)))
    return [g.name for g in made]


def shift_footage(grab_dir, sc, d, length):
    """The shot's In point moved `d` seconds later in the video (earlier if negative), and the footage is now
    `length` seconds: everything keeps its place on the footage. Layers, freeze frames and trackers move by -d;
    tracker results from before the new In are cut off (a tracker entirely before it is removed and its layers
    stay where they were). Returns the scene (not saved)."""
    fps = sc["fps"]
    # scene time moves by where footage `d` first shows (freezes in the cut-away part go with it); trackers and
    # footage move by d itself
    ts = scene_t(sc, d) if d > 0 else retimed(sc, d)
    if d > 0:
        _hold_pins(sc, d, float("inf"))
    rd = retimed(sc, d)
    fz, off = [], 0.0
    for f in sc.get("freezes") or []:
        held = f["at"] - off  # the (retimed) footage moment this freeze holds
        off += f["dur"]
        if held >= rd - 1e-9:
            fz.append({"at": round(f["at"] - ts, 4), "dur": f["dur"]})
    for L in sc["layers"]:
        _shift_layer(L, -ts)
        if L.get("follow_ref") is not None:
            L["follow_ref"] = round(max(0.0, L["follow_ref"] - ts), 4)
    sc["freezes"] = fz
    if not fz:
        sc.pop("freezes", None)
    rt = sc.get("retime")
    if rt:  # Speed sections stay on their footage: splits before the new In go (with the section they ended)
        sp, v, e = [round(x - d, 4) for x in rt["splits"]], list(rt["speeds"]), list(rt["eases"])
        while sp and sp[0] <= 0.01:
            sp.pop(0), v.pop(0), e.pop(0)
        sc["retime"] = _clean_retime(dict(rt, splits=sp, speeds=v, eases=e))
        if not sc["retime"]:
            sc.pop("retime")
    for ks in (sc.get("cam_fx") or {}).values():  # camera moves ride along with what they were lined up with
        for k in ks:
            k[0] = round(max(0.0, k[0] - ts), 4)
    # your markers move with the content; the song's beat markers stay with the song (it doesn't move)
    mk = [dict(m, t=round(m["t"] - ts, 4)) if not m.get("beat") else m for m in sc.get("markers") or []]
    mk = [m for m in mk if m["t"] >= 0]
    if mk:
        sc["markers"] = sorted(mk, key=lambda m: m["t"])
    else:
        sc.pop("markers", None)
    keep, gone = [], set()
    tdir = Path(grab_dir) / "tracks"
    for k in sc.get("tracks") or []:
        k["start"], k["end"] = round(k["start"] - d, 4), round(k["end"] - d, 4)
        if k.get("ref") is not None:
            k["ref"] = round(k["ref"] - d, 4)
        if k["end"] < 0:
            gone.add(k["id"])
            continue
        if k.get("anchors"):
            df = int(round(d * fps))
            k["anchors"] = {str(int(f) - df): v for f, v in k["anchors"].items() if int(f) - df >= 0}
        cut = int(round(-k["start"] * fps)) if k["start"] < 0 else 0
        if cut:
            _slice_track_data(k, cut)
            k["start"] = 0.0
        if k.get("ref") is not None:
            k["ref"] = min(k["end"], max(k["start"], k["ref"]))
        f = tdir / f"{k['id']}.json"
        res = _read(f)
        if isinstance(res, dict):  # the tracker's result file (point paths / corners) moves the same way
            res["start"], res["end"] = k["start"], k["end"]
            if cut:
                _slice_track_data(res, cut, result_file=True)
            _write(f, res)
        keep.append(k)
    sc["tracks"] = keep
    for L in sc["layers"]:
        if L.get("follow") in gone:
            L["follow"] = None
            L.pop("follow_ref", None), L.pop("follow_quad", None)
    sc["duration"] = round(retimed(sc, length) + sum(f["dur"] for f in sc.get("freezes") or []), 4)
    return sc


def list_shots(folder, current=None):
    """The Studio scenes made on this folder's video: [{grab, name, start, end, current}], in the order
    they were put in (grabs/shots.json), else by where they start."""
    out = []
    for g in sorted((Path(folder) / "grabs").glob("*/grab.json")):
        m = _read(g) or {}
        if m.get("mode") != "video":
            continue
        out.append({"grab": g.parent.name, "name": str(m.get("name") or ""), "start": float(m.get("start") or 0),
                    "end": float(m.get("end") or 0), "current": g.parent.name == current, **shot_status(g.parent, m)})
    out.sort(key=lambda s: (s["start"], s["grab"]))
    for i, s_ in enumerate(out, 1):
        s_["name"] = s_["name"] or f"Shot {i}"  # (numbered by time, so dragging one doesn't rename it)
    order = (_read(Path(folder) / "grabs" / "shots.json") or {}).get("order")
    if not isinstance(order, list):
        return out
    by = {s["grab"]: s for s in out}
    placed = [by.pop(g) for g in order if g in by]
    for s in out:  # (new since: right after the one it follows in the video, like the rest of a split)
        if s["grab"] in by:
            before = [k for k, x in enumerate(placed) if x["start"] <= s["start"]]
            k = max(before, key=lambda k: (placed[k]["start"], k)) + 1 if before else 0
            placed.insert(k, s)
    return placed


def order_shots(folder, order):
    """Keep the order the shots were dragged into (the strip, "Next shot" and "Send all" go by it)."""
    have = [s["grab"] for s in list_shots(folder)]
    order = list(dict.fromkeys(g for g in order if g in have))
    with _folder_lock(Path(folder) / "grabs"):
        _write(Path(folder) / "grabs" / "shots.json", {"order": order + [g for g in have if g not in order]})


def shot_status(grab_dir, meta=None):
    """Where a shot is in the routine, for the shot strip: raw → tracked → animating → in CapCut (or changed since)."""
    meta = meta if meta is not None else (_read(Path(grab_dir) / "grab.json") or {})
    f = Path(grab_dir) / "scene.json"
    key = file_key(f)
    layers, tracked = cached("shot_status", f, lambda: _scene_summary(f)) if key else (0, False)
    cut = meta.get("capcut_at")
    if cut and key and key[1] / 1e9 > cut + 2:
        status = "changed"
    else:
        status = "capcut" if cut else "animating" if layers else "tracked" if tracked else "raw"
    thumb = Path(grab_dir) / "thumb.jpg"
    return {"status": status, "layers": layers, "thumb": thumb.exists()}


def _scene_summary(f):
    """(layers, tracked?) of a saved scene: read once per change (scenes with long trackers are megabytes)."""
    sc = _read(f) or {}
    return (len(sc.get("layers") or []),
            any(k.get("motion") or k.get("plane") for k in sc.get("tracks") or [] if isinstance(k, dict)))


def video_footage(grab_dir):
    """For a Studio-on-video grab (grabs/studio): the video file and the part of it the Studio covers."""
    meta = _read(Path(grab_dir) / "grab.json") or {}
    if meta.get("mode") != "video" or not meta.get("video"):
        return None
    return {"file": meta["video"], "start": float(meta.get("start") or 0), "end": float(meta.get("end") or 0)}


def blank(grab_dir):
    g = Path(grab_dir)
    frames = sorted(g.glob("f_*.png"))
    meta = json.loads((g / "grab.json").read_text(encoding="utf-8")) if (g / "grab.json").exists() else {}
    im = imread(str(frames[0])) if frames else None
    H, W = (im.shape[:2] if im is not None else (1080, 1920))
    fps = float(meta.get("fps") or 30)
    if meta.get("mode") == "video":  # footage is the video file itself
        W, H = int(meta.get("width") or W), int(meta.get("height") or H)
        return {"version": 1, "width": W, "height": H, "fps": fps, "auto_length": False,
                "duration": round(float(meta["end"]) - float(meta.get("start") or 0), 3), "camera": None, "layers": []}
    cam = None
    mj = g / "brief" / "motion.json"
    if mj.exists():
        import drawon
        cam = drawon.smooth_camera(json.loads(mj.read_text(encoding="utf-8")).get("camera"), fps)
    return {"version": 1, "width": W, "height": H, "fps": fps, "duration": round(len(frames) / fps, 3) if frames else 3.0,
            "camera": cam, "layers": []}


# ------------------------------------------------------------------ outputs
EXPORT_FORMATS = {  # format -> what it's for (shown in the Studio's Export dialog)
    "mov": "Transparent .mov (ProRes 4444): CapCut, Premiere, Resolve, After Effects",
    "green": "Green-screen .mp4: any editor, remove the green with chroma key",
    "webm": "Transparent .webm (VP9): small files, plays in browsers",
    "png": "PNG sequence: one transparent image per frame, works everywhere",
    "final": "Finished video .mp4: the footage with your drawings and camera moves burned in, with the shot's sound",
}


def content_start(scene):
    """When the first visible drawing starts (its draw-on or first keyframe), on a whole frame. Outputs start here:
    a 3 s effect at 0:19 renders 3 s, not 22 (the file name / CapCut placement say where it goes)."""
    ts = []
    for L in scene.get("layers") or []:
        if not L.get("visible", True):
            continue
        t = [(L.get("draw") or {}).get("start", 0.0)] if L.get("draw") else []
        t += [ks[0][0] for ks in (L.get("keys") or {}).values() if ks]
        ts.append(min(t) if t else 0.0)
    fps = scene.get("fps", 30)
    t0 = max(0.0, min(ts)) if ts else 0.0
    return min(math.floor(t0 * fps + 1e-6) / fps, max(0.0, scene["duration"] - 1 / fps))


