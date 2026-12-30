"""Deadlock Dolly takes: draw on surfaces using Dolly's exact camera, no optical tracking.

A Dolly take with depth (Export ▸ Depth master + EXR sequence) has:
  <take>/depth/camera.json   the camera the game actually rendered with, every frame
  <take>/depth/exr/00000000.exr …   float distance per pixel (camera-axis game units), one file per frame

With a take linked to a scene, a Surface tracker is "placed" instead of tracked: the depth inside its 4 corners
(at the frame you placed it) gives the real wall / floor plane in the game world, the corners are pinned on that
plane, and every frame they're projected through that frame's camera. No drift, nothing to lose when a hero
runs in front, and it's instant. The result has the same shape as vision.track_surface's, so pinning, perspective
and rendering work exactly as for a tracked surface.

Conventions (Dolly docs/CAMERA_BUNDLE.md, format version 1): both matrices are row-major; `view` (world -> view)
is applied to a ROW vector [x y z 1]·V, `projection` (view -> clip) to a COLUMN vector P·[v 1]. Pixels:
x = (ndc_x + 1)/2·width, y = (1 - ndc_y)/2·height, in the depth master's size (we work in % of the frame, so a
different colour size with the same shape doesn't matter).
"""
import json
import os
import struct
import zlib
from pathlib import Path

import numpy as np

_EXR_MAGIC = 20000630


class DollyError(ValueError):
    pass


# ------------------------------------------------------------------ files
def find_bundle(path):
    """camera.json from a take folder, its depth folder, or the file itself."""
    p = Path(str(path or "").strip().strip('"')).expanduser()
    for c in (p, p / "camera.json", p / "depth" / "camera.json"):
        if c.is_file() and c.name == "camera.json":
            return c
    raise DollyError("No Dolly camera there. Pick the take's folder (the one with depth\\camera.json inside). "
                     "Export the take with Depth master ticked.")


def load(path):
    """-> {"file", "frames", "width", "height", "complete", "exr", "views": (n,4,4) or None per frame,
    "proj": (n,4,4)}. Records without a view (projection-only) are None."""
    f = find_bundle(path)
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DollyError(f"Couldn't read {f.name}: {exc}") from exc
    if d.get("format") != "deadlock-dolly-camera" or d.get("version") != 1:
        raise DollyError("That camera.json isn't a Dolly camera (format version 1).")
    recs = sorted(d.get("records") or [], key=lambda r: int(r.get("frame", 0)))
    if not recs:
        raise DollyError("The Dolly camera has no frames (was the take finished?).")
    n = int(recs[-1]["frame"]) + 1
    views = [None] * n
    proj = np.zeros((n, 4, 4))
    have = np.zeros(n, bool)
    for r in recs:
        i = int(r["frame"])
        if not 0 <= i < n or len(r.get("projection") or []) != 16:
            continue
        proj[i] = np.float64(r["projection"]).reshape(4, 4)
        have[i] = True
        if r.get("state") == "complete" and len(r.get("view") or []) == 16:
            views[i] = np.float64(r["view"]).reshape(4, 4)
    for i in range(1, n):  # (gaps: hold the last frame)
        if not have[i]:
            proj[i], views[i] = proj[i - 1], views[i] if views[i] is not None else views[i - 1]
    exr = f.parent / "exr"
    return {"file": f, "frames": n, "width": int(d["width"]), "height": int(d["height"]),
            "complete": bool(d.get("complete")), "exr": exr if exr.is_dir() else None, "views": views, "proj": proj}


def read_depth(path):
    """One of Dolly's depth frames: (h, w) float32 distances, top-down (inf = sky). Dolly writes a
    scanline EXR with a single FLOAT channel "Z": ZIP16 now, uncompressed before 0.9 (OpenCV reads that channel as
    zeros, so it's read here directly)."""
    data = Path(path).read_bytes()
    if len(data) < 12 or struct.unpack_from("<i", data, 0)[0] != _EXR_MAGIC:
        raise DollyError(f"{Path(path).name} isn't an EXR file.")
    off, attrs = 8, {}
    while data[off] != 0:
        e = data.index(b"\0", off)
        name = data[off:e].decode("ascii", "replace")
        e2 = data.index(b"\0", e + 1)
        size = struct.unpack_from("<i", data, e2 + 1)[0]
        attrs[name] = data[e2 + 5:e2 + 5 + size]
        off = e2 + 5 + size
    off += 1
    ch = attrs.get("channels", b"")
    per = {0: 1, 2: 1, 3: 16}.get(attrs.get("compression", b"\x01")[0])  # rows in a block: none / ZIPS / ZIP16
    if not per or ch[:2] != b"Z\0" or struct.unpack_from("<i", ch, 2)[0] != 2:
        raise DollyError("That depth EXR isn't Dolly's format (one float Z channel, ZIP16, ZIPS or uncompressed).")
    x0, y0, x1, y1 = struct.unpack("<4i", attrs["dataWindow"])
    w, h = x1 - x0 + 1, y1 - y0 + 1
    out = np.empty((h, w), np.float32)
    try:
        for o in np.frombuffer(data, "<u8", -(-h // per), off):
            y, size = struct.unpack_from("<2i", data, int(o))
            y -= y0
            rows = min(per, h - y)
            raw = data[int(o) + 8:int(o) + 8 + size]
            if size < rows * w * 4:  # zipped (a block that wouldn't shrink is stored as it is)
                d = np.frombuffer(zlib.decompress(raw), np.uint8).copy()
                d[1:] -= 128  # each byte is the step from the one before...
                d = np.cumsum(d, dtype=np.uint8)
                raw = np.empty_like(d)  # ...with the even bytes first, then the odd ones
                half = (len(d) + 1) // 2
                raw[::2], raw[1::2] = d[:half], d[half:]
            out[y:y + rows] = np.frombuffer(raw, "<f4", rows * w).reshape(rows, w)
    except (struct.error, ValueError, zlib.error) as exc:
        raise DollyError(f"{Path(path).name} is damaged or cut off.") from exc
    return out


# ------------------------------------------------------------------ camera maths
def unproject(view, P, px, py, dist, W, H):
    """Pixels (arrays, depth-master px) at camera-axis distances -> world points (n, 3)."""
    px, py, dist = (np.asarray(v, np.float64).ravel() for v in (px, py, dist))
    nx, ny = px / W * 2 - 1, 1 - py / H * 2
    fwd_sign = -1.0  # Dolly: forward = -(view column 2), so a point `dist` ahead has view z = -dist
    vz = fwd_sign * dist
    w = P[3, 2] * vz + P[3, 3]
    A = P[:2, :2]
    rhs = np.stack([nx * w - P[0, 2] * vz - P[0, 3], ny * w - P[1, 2] * vz - P[1, 3]])
    vx, vy = np.linalg.solve(A, rhs)
    v = np.stack([vx, vy, vz, np.ones_like(vx)], 1)  # row vectors in view space
    wp = v @ np.linalg.inv(view)
    return wp[:, :3] / wp[:, 3:4]


def project(view, P, pts, W, H):
    """World points (n, 3) -> pixels (n, 2) and whether each is in front of the camera."""
    pts = np.asarray(pts, np.float64)
    v = np.hstack([pts, np.ones((len(pts), 1))]) @ view
    v = v / v[:, 3:4]
    c = v @ P.T
    ok = c[:, 3] > 1e-9
    cw = np.where(ok, c[:, 3], 1.0)
    return np.stack([(c[:, 0] / cw + 1) / 2 * W, (1 - c[:, 1] / cw) / 2 * H], 1), ok


def fit_plane(pts, iters=200, seed=0):
    """Robust plane through 3D points (RANSAC, then least squares on the agreeing ones) -> (point, unit normal).
    People, props and edges caught inside the box are outvoted by the surface itself."""
    pts = pts[np.all(np.isfinite(pts), 1)]
    if len(pts) < 30:
        raise DollyError("Not enough depth on that surface (is it sky, or very far away?). Pick a closer surface.")
    rng = np.random.default_rng(seed)
    spread = np.linalg.norm(pts - np.median(pts, 0), axis=1)
    tol = max(0.5, 0.015 * float(np.median(spread)))  # game units (~inches): small, and grows with big surfaces
    best, best_n = None, -1
    for _ in range(iters):
        a, b, c = pts[rng.choice(len(pts), 3, replace=False)]
        n = np.cross(b - a, c - a)
        ln = np.linalg.norm(n)
        if ln < 1e-9:
            continue
        n /= ln
        inl = np.abs((pts - a) @ n) < tol
        if inl.sum() > best_n:
            best, best_n = inl, int(inl.sum())
    if best is None or best_n < 0.35 * len(pts):
        raise DollyError("That area isn't flat enough to pin to. Box in just the wall / floor / sign.")
    q = pts[best]
    c = q.mean(0)
    n = np.linalg.svd(q - c, full_matrices=False)[2][-1]
    return c, n / np.linalg.norm(n), best_n / len(pts)


def _ray_plane(view, P, px, py, W, H, c, n):
    a = unproject(view, P, [px], [py], [1.0], W, H)[0]
    b = unproject(view, P, [px], [py], [2.0], W, H)[0]
    d = b - a
    den = float(d @ n)
    if abs(den) < 1e-9:
        raise DollyError("A corner is looking along the surface (edge-on). Move the corners onto the surface.")
    s = float((c - a) @ n) / den
    if s < -1.0:
        raise DollyError("A corner is off the surface (behind the camera). Keep all 4 corners on the surface.")
    return a + s * d


# ------------------------------------------------------------------ the tracker
def place_surface(take, corners_pct, ref_frame, frame_of, n, on_progress=None):
    """A Surface tracker from the Dolly camera.
    take: load()'s result; corners_pct: 4 corners [x%, y%] in the tracker's reference frame; ref_frame: the
    tracker's frame index (0..n-1) where they were placed; frame_of(i): Dolly frame for tracker frame i.
    -> {"corners": [[x1, y1, … x4, y4 in %, side] per frame], "quality": [...], "lost": frames with no camera, "dolly": {...}}"""
    W, H, views, P = take["width"], take["height"], take["views"], take["proj"]
    last = take["frames"] - 1
    fr = min(max(0, frame_of(ref_frame)), last)
    V0 = views[fr]
    if V0 is None:
        raise DollyError("Dolly has no full camera for that frame (projection-only). Place it on another frame.")
    if not take["exr"]:
        raise DollyError("This take has no depth EXRs. Re-export it in Dolly with Depth master + EXR sequence (float) ticked.")
    exr = take["exr"] / f"{fr:08d}.exr"
    if not exr.is_file():
        raise DollyError(f"Depth frame {exr.name} is missing from the take.")
    Z = read_depth(exr)
    if Z.shape != (H, W):
        raise DollyError("The depth frames don't match camera.json's size.")
    C = np.float64(corners_pct).reshape(4, 2) / 100 * [W, H]
    # depth pixels inside the box (pulled in 12% from the corners, so the edges / whatever is next to it don't count)
    mid = C.mean(0)
    inner = mid + (C - mid) * 0.88
    x0, y0 = np.floor(inner.min(0)).astype(int)
    x1, y1 = np.ceil(inner.max(0)).astype(int)
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W - 1, x1), min(H - 1, y1)
    if x1 - x0 < 3 or y1 - y0 < 3:
        raise DollyError("That surface is too small: make the 4 corners further apart.")
    ys, xs = np.mgrid[y0:y1 + 1, x0:x1 + 1]
    xs, ys = xs.ravel() + 0.5, ys.ravel() + 0.5
    inside = _in_quad(xs, ys, inner)
    xs, ys = xs[inside], ys[inside]
    if len(xs) > 6000:
        pick = np.random.default_rng(1).choice(len(xs), 6000, replace=False)
        xs, ys = xs[pick], ys[pick]
    d = Z[ys.astype(int), xs.astype(int)]
    ok = np.isfinite(d) & (d > 0)
    pts = unproject(V0, P[fr], xs[ok], ys[ok], d[ok], W, H)
    c, nrm, agree = fit_plane(pts)
    world = np.array([_ray_plane(V0, P[fr], x, y, W, H, c, nrm) for x, y in C])
    # Where the camera turns away, some corners end up behind it. The maths still holds (they project "through" the
    # lens), so the part of the surface in view stays exact: it only needs to know which side the first corner is on
    # (the 9th number: 1 = in front, -1 = behind). The page leaves out whatever is behind the camera.
    corners, quality, lost = [], [], 0
    held = [round(float(v), 4) for v in (C / [W, H] * 100).ravel()] + [1]
    wh = np.hstack([world, np.ones((4, 1))])
    for i in range(n):
        f = min(max(0, frame_of(i)), last)
        V = views[f] if views[f] is not None else None
        if V is not None:
            p = wh @ V @ P[f].T
            cw = np.where(np.abs(p[:, 3]) < 0.05, np.where(p[:, 3] < 0, -0.05, 0.05), p[:, 3])  # (not right at the lens)
            pct = np.stack([(p[:, 0] / cw + 1) * 50, (1 - p[:, 1] / cw) * 50], 1)
            held = [round(float(v), 4) for v in pct.ravel()] + [1 if cw[0] > 0 else -1]
            quality.append(1.0)
        else:  # (no full camera for this frame: hold the last one)
            lost += 1
            quality.append(0.0)
        corners.append(held)
        if on_progress and i % 200 == 0:
            on_progress(i / max(1, n))
    return {"corners": corners, "quality": quality, "lost": lost,
            "dolly": {"plane_fit": round(agree, 3), "frame": fr, "world": world.round(3).tolist()}}


def _in_quad(xs, ys, q):
    """Points inside a convex-or-not quad (even-odd rule)."""
    inside = np.zeros(len(xs), bool)
    for i in range(4):
        (xa, ya), (xb, yb) = q[i], q[(i + 1) % 4]
        cross = (ya > ys) != (yb > ys)
        with np.errstate(divide="ignore", invalid="ignore"):
            xint = (xb - xa) * (ys - ya) / (yb - ya) + xa
        inside ^= cross & (xs < xint)
    return inside


def link_info(path):
    """What the Studio shows when you link a take (and the folder it keeps)."""
    t = load(path)
    take_dir = t["file"].parent.parent if t["file"].parent.name == "depth" else t["file"].parent
    return {"dir": str(take_dir), "frames": t["frames"], "width": t["width"], "height": t["height"],
            "exr": t["exr"] is not None, "complete": t["complete"]}


def take_roots():
    """Where Dolly saves takes on this PC, and Videos."""
    h = Path.home()
    docs = [h / "Documents", *sorted(h.glob("OneDrive*/Documents"))]
    return [p for p in [*(d / "DeadlockDolly" for d in docs), h / "Videos"] if p.is_dir()]


SIDE_VIDEO = ("depth", "player", "world", "mask", "matte", "normal")  # a take's extra layers, not its picture
VIDEO = (".mp4", ".mov", ".mkv", ".webm")


def _picture(d, frames=0):
    """The take's own recording in a folder: not its depth / players layer, and with as many frames as the camera."""
    vids = [f for f in sorted(Path(d).iterdir()) if f.is_file() and f.suffix.lower() in VIDEO and not f.name.startswith(".")]
    main = [f for f in vids if not any(w in f.stem.lower() for w in SIDE_VIDEO)] or vids
    if len(main) > 1 and frames:
        import cv2

        def off(f):
            cap = cv2.VideoCapture(str(f))
            n = cap.get(cv2.CAP_PROP_FRAME_COUNT)
            cap.release()
            return abs(n - frames) if n > 0 else 1e9
        near = {f: off(f) for f in main}
        main = [f for f in main if near[f] <= min(near.values()) + 2]
    d = Path(d)
    return max(main, key=lambda f: (f.stem.lower() == d.name.lower(), f.stat().st_size), default=None)


def takes_in(path, depth=3, limit=5000):
    """What's in a folder you import: the take itself (its video + depth/camera.json), or every take inside it.
    -> [{"dir", "name", "video", "info": link_info() or None (just a video), "time"}], newest first."""
    d = Path(str(path or "").strip().strip('"')).expanduser()
    if not str(path or "").strip() or not d.is_absolute() or not d.exists():
        raise DollyError("That folder isn't there. Pick the take's folder.")
    if d.is_file():
        d = d.parent
    if d.name.lower() in ("exr", "depth") and not (d / "depth").is_dir():  # (picked one of the take's own folders)
        d = d.parent.parent if d.name.lower() == "exr" else d.parent
    out, todo, seen, plain = [], [(d, 0)], 0, None
    while todo and seen < limit:
        p, lv = todo.pop(0)
        seen += 1
        try:
            subs = [Path(x.path) for x in os.scandir(p) if x.is_dir(follow_symlinks=False)]
            cam = next((c for c in (p / "depth" / "camera.json", p / "camera.json") if c.is_file()), None)
            info = None
            if cam:
                try:
                    info = link_info(p)
                except DollyError:  # (a take that was cut off: its video still opens)
                    pass
            v = _picture(p, info["frames"] if info else 0) if cam or p == d else None
        except OSError:
            continue
        if cam and v:
            out.append({"dir": str(p), "name": p.name, "video": str(v), "info": info, "time": v.stat().st_mtime})
            continue
        if v:
            plain = {"dir": str(p), "name": p.name, "video": str(v), "info": None, "time": v.stat().st_mtime}
        if lv < depth:
            todo += [(s, lv + 1) for s in sorted(subs) if s.name.lower() not in ("exr", "world", "depth") and not s.name.startswith(".")]
    out.sort(key=lambda t: -t["time"])
    if not out and plain:
        out = [plain]
    if not out:
        raise DollyError("No video in that folder. Pick the take's folder: the one with its .mp4 and a depth folder.")
    return out


def _ends(f):
    with open(f, "rb") as h:
        a = h.read(65536)
        h.seek(max(0, f.stat().st_size - 65536))
        return a + h.read()


def find_take(video, roots=None, depth=5, limit=20000):
    """The Dolly take this video came from: the same file (size and content) next to a depth/camera.json, in Dolly's
    own folder or Videos. -> link_info(), or None. Only folder listings are read, so it takes well under a second."""
    video = Path(video)
    try:
        size = video.stat().st_size
    except OSError:
        return None
    todo, seen = [(r, 0) for r in (roots if roots is not None else take_roots())], 0
    while todo and seen < limit:
        d, lv = todo.pop(0)
        try:
            items = list(os.scandir(d))
        except OSError:
            continue
        names = {x.name for x in items}
        for x in items:
            seen += 1
            try:
                if x.is_dir(follow_symlinks=False):
                    if lv < depth and x.name not in ("exr", "world", "node_modules") and not x.name.startswith("."):
                        todo.append((Path(x.path), lv + 1))
                elif "depth" in names and x.name.lower().endswith((".mp4", ".mov", ".mkv")) and x.stat().st_size == size:
                    if (Path(d) / "depth" / "camera.json").is_file() and _ends(Path(x.path)) == _ends(video):
                        return link_info(d)
            except (OSError, DollyError):
                continue
    return None


def camera_cuts(path, vfps, vstart=0.0):
    """Hard cuts in the take's camera (one frame to the next it jumps far more than it was moving): footage seconds."""
    t = load(path)
    pos, look, fr = [], [], []
    for i, v in enumerate(t["views"]):
        if v is not None:
            V = np.asarray(v, float)
            pos.append(-V[:3, :3].T @ V[:3, 3] if abs(V[3, 3] - 1) < 1e-6 and np.allclose(V[3, :3], 0) else -V[:3, :3] @ V[3, :3])
            look.append(V[:3, :3])
            fr.append(i)
    if len(fr) < 3:
        return []
    step = np.linalg.norm(np.diff(np.array(pos), axis=0), axis=1)
    R = np.array(look)
    turn = np.degrees(np.arccos(np.clip((np.einsum("nij,nij->n", R[1:], R[:-1]) - 1) / 2, -1, 1)))
    out = []
    for i in range(len(step)):
        near = [j for j in range(max(0, i - 4), min(len(step), i + 5)) if j != i]
        ms, mt = float(np.median(step[near])), float(np.median(turn[near]))
        if (step[i] > 15 and step[i] > 4 * ms + 5) or (turn[i] > 5 and turn[i] > 4 * mt + 2):
            out.append(round(fr[i + 1] / vfps - vstart, 4))
    return out


# ------------------------------------------------------------------ timing (the Speed window)
def _project_keys(take_dir, span=0):
    """Camera key times (replay seconds) from the take's Dolly project, if one was saved with it:
    project/<name>.dolly.json (Export ▸ Save project copy), a .dolly.json beside it, or a shot.json that is a
    project (a .dlypack's). -> (times, file name) or ([], None). The native timing sidecar (shot.json /
    <video>.shot.json, format deadlock-dolly-shot) has no camera keys, so it's skipped."""
    d = Path(take_dir)
    cands = sorted((d / "project").glob("*.dolly.json")) + sorted(d.glob("*.dolly.json")) + [d / "shot.json"]
    # Dolly keeps the project next to its takes, under any name: the one whose last key is where the take ends
    beside = []
    for f in sorted(d.parent.glob("*.json"))[:40] if span else []:
        try:
            p = json.loads(f.read_text(encoding="utf-8")) if f.stat().st_size < 5e6 else None
            if p.get("format") == "deadlock-dolly":
                ks = [float(k["time"]) for k in p["keyframes"]]
                off = abs((max(ks) - min(ks)) - span)
                if off < max(0.25, 0.02 * span):
                    beside.append((off, f))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    for f in cands + [f for _, f in sorted(beside)]:
        try:
            p = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(p, dict) or p.get("format") != "deadlock-dolly" or not isinstance(p.get("keyframes"), list):
            continue
        start = float(p.get("start_tick") or 0) / float(p.get("tick_rate") or 64)
        ts = sorted(float(k["time"]) for k in p["keyframes"] if isinstance(k, dict) and isinstance(k.get("time"), (int, float)))
        if ts:
            return [start + t for t in ts], ts, f.name
    return [], [], None


def timing(path, vfps, vstart=0.0):
    """Where the take's camera keys land in the footage, and its export speed.
    -> {"rate": game seconds per video second (0.5 = exported at half speed) or None, "cams": [{"t": footage s from
    the shot's In, "label"}], "source": where the keys came from ("" = none found: cuts found in the camera instead)}"""
    t = load(path)
    d = json.loads(t["file"].read_text(encoding="utf-8"))
    recs = sorted((r for r in d.get("records") or [] if isinstance(r.get("replay_time"), (int, float))),
                  key=lambda r: int(r.get("frame", 0)))
    out = {"rate": None, "cams": [], "source": ""}
    if len(recs) < 2:
        return out
    fr = np.array([int(r["frame"]) for r in recs], float)
    rt = np.maximum.accumulate(np.array([float(r["replay_time"]) for r in recs]))
    span = (fr[-1] - fr[0]) / vfps
    if span > 0 and rt[-1] > rt[0]:
        rate = float((rt[-1] - rt[0]) / span)
        out["rate"] = round(rate, 4) if 0.01 <= rate <= 10 else None
    take_dir = t["file"].parent.parent if t["file"].parent.name == "depth" else t["file"].parent
    keys_abs, keys_rel, src = _project_keys(take_dir, float(rt[-1] - rt[0]))
    if keys_abs:
        # the camera's replay_time may count from the demo's start or from the shot's: use whichever fits
        for ks in (keys_abs, keys_rel, [k - keys_rel[0] + rt[0] for k in keys_rel]):
            inside = [k for k in ks if rt[0] - 0.05 <= k <= rt[-1] + 0.05]
            if len(inside) >= max(1, len(ks) // 2):
                break
        for i, k in enumerate(ks):
            if rt[0] - 0.05 <= k <= rt[-1] + 0.05:
                f = float(np.interp(k, rt, fr)) if rt[-1] > rt[0] else fr[0]
                out["cams"].append({"t": round(f / vfps - vstart, 4), "label": f"Cam {i + 1}"})
        out["source"] = src
        return out
    # no project: hard cuts in the camera path (a jump far bigger than its usual step) are the camera changes
    pos = np.array([r.get("position") or [0, 0, 0] for r in recs], float)
    step = np.linalg.norm(np.diff(pos, axis=0), axis=1)
    med = float(np.median(step)) if len(step) else 0
    n = 1
    for i in np.flatnonzero(step > max(50.0, 20 * med)):
        n += 1
        out["cams"].append({"t": round(fr[i + 1] / vfps - vstart, 4), "label": f"Cut {n}"})
    return out


# ------------------------------------------------------------------ going behind (what's in front of a surface)
# Each frame, a pixel is in front of the surface when what's there stands out from the surface's plane, towards the
# camera. The result is a small picture per video frame (opaque where something is in front) that the page cuts out of
# the drawings pinned to that surface. Read from the EXR frames (exact), or depth.mov if some are gone (~9-unit steps).
DEPTH_MAX = 8192.0  # depth.mov: 0..8192 units over the video range (64..940 of 1023); sky is at the top
FRONT_W = 1280


def surface_plane(view, P, world, W, H):
    """The surface's plane as this frame's camera sees it: (a, b, c, k). 1 / the distance to it is a straight ramp
    across the picture, a·x + b·y + c (depth-master px); k is how far the camera is from the plane. None: edge-on."""
    w = np.hstack([np.asarray(world, np.float64), np.ones((len(world), 1))]) @ view
    v = w[:, :3] / w[:, 3:4]
    mid = v.mean(0)
    n = np.linalg.svd(v - mid)[2][2]
    k = float(n @ mid)
    if abs(k) < 1e-6:
        return None
    # a ray through pixel (x, y) at camera distance z is z·r(x, y), with r a straight ramp too: n·(z·r) = k
    q = [n @ _ray(P, x, y, W, H) / k for x, y in ((0, 0), (W, 0), (0, H))]
    return (q[1] - q[0]) / W, (q[2] - q[0]) / H, q[0], abs(k)


def _ray(P, x, y, W, H):
    """The view-space point at camera distance 1 seen at pixel (x, y)."""
    return unproject(np.eye(4), P, [x], [y], [1.0], W, H)[0]


def stands_out(z, plane):
    """How far what's at each pixel stands out from the plane, towards the camera (game units; z: float32 distances)."""
    h, w = z.shape
    a, b, c, k = plane
    ramp = (np.arange(w, dtype=np.float32) + 0.5) * np.float32(a) + (np.arange(h, dtype=np.float32)[:, None] + 0.5) * np.float32(b) + np.float32(c)
    z = np.where(np.isfinite(z) & (ramp > 1e-6), z, np.float32(1e9))  # (ramp <= 0: the plane isn't there)
    return ((1 - z * np.maximum(ramp, 1e-6)) * np.float32(k)).astype(np.float32)


def bumps(take, world, frame, corners_pct):
    """How rough the surface itself is inside its corners (bricks, trim): things have to stand out more than this."""
    W, H = take["width"], take["height"]
    f = take["exr"] / f"{frame:08d}.exr" if take["exr"] else None
    pl = surface_plane(take["views"][frame], take["proj"][frame], world, W, H) if take["views"][frame] is not None else None
    if not f or not f.is_file() or not pl:
        return 6.0
    q = np.float64(corners_pct).reshape(4, 2) / 100 * [W, H]
    d = stands_out(read_depth(f), pl)
    ys, xs = np.mgrid[0:H:4, 0:W:4]
    d = d[::4, ::4].ravel()[_in_quad(xs.ravel(), ys.ravel(), q)]
    d = d[np.abs(d) < 12]
    return float(np.clip(np.percentile(d, 95) + 2, 4, 14)) if len(d) > 50 else 6.0


def _front_picture(z, plane, start, out_w):
    """What stands out more than `start` units, as a see-through picture out_w wide."""
    import cv2
    m = cv2.convertScaleAbs(cv2.max(stands_out(z, plane) - start, 0.0), alpha=255 / 3.0)
    m = cv2.resize(cv2.medianBlur(m, 3), (out_w, round(z.shape[0] * out_w / z.shape[1])), interpolation=cv2.INTER_AREA)
    return cv2.merge([m * 0, m * 0, m * 0, m])


def _mov_depth(take, f0, f1):
    """(frame, distances) for frames f0..f1 from depth.mov, sky = inf."""
    import subprocess
    mov, W, H = take["file"].parent / "depth.mov", take["width"], take["height"]
    if not mov.is_file():
        raise DollyError("This take's depth frames are gone. Export it again in Dolly with Depth master and EXR sequence ticked.")
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,avg_frame_rate",
                        "-of", "csv=p=0", str(mov)], stdin=subprocess.DEVNULL, capture_output=True, text=True).stdout.strip().split(",")
    if len(r) < 3 or [int(r[0]), int(r[1])] != [W, H]:
        raise DollyError("The take's depth.mov doesn't match its camera. Export the take again.")
    a, _, b = r[2].partition("/")
    fps = float(a) / float(b or 1)
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", *(["-ss", f"{(f0 - 0.4) / fps:.6f}"] if f0 else []), "-i", str(mov),
                          "-frames:v", str(f1 - f0 + 1), "-vf", "extractplanes=y", "-pix_fmt", "gray10le", "-f", "rawvideo", "-"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    lut = ((np.arange(1024, dtype=np.float32) - 64) * (DEPTH_MAX / 876)).clip(0)
    lut[938:] = np.inf
    try:
        for f in range(f0, f1 + 1):
            buf = p.stdout.read(W * H * 2)
            if len(buf) < W * H * 2:
                break
            yield f, lut[np.frombuffer(buf, "<u2").reshape(H, W) & 1023]
    finally:
        p.kill()
        p.stdout.close()
        p.wait()


def front_frames(take, world, f0, f1, out_dir, start=6.0, on_progress=None, width=FRONT_W):
    """What's in front of a surface (world: its 4 corners in the game) for video frames f0..f1, as
    <out_dir>/<frame, 6 digits>.png (see-through but for what's in front). -> how many frames were written."""
    import cv2
    from concurrent.futures import ThreadPoolExecutor
    from common import imwrite
    f0, f1 = max(0, f0), min(take["frames"] - 1, f1)
    W, H = take["width"], take["height"]
    exr = [take["exr"] / f"{f:08d}.exr" if take["exr"] else None for f in range(f0, f1 + 1)]
    exact = all(p and p.is_file() for p in exr)
    if not exact:
        start = max(start, 11.0)  # (depth.mov's steps)

    def one(f, z):
        V = take["views"][f]
        plane = surface_plane(V, take["proj"][f], world, W, H) if V is not None else None
        if plane:
            pic = _front_picture(z if exact is False else read_depth(z), plane, start, width)
        else:
            pic = np.zeros((round(H * width / W), width, 4), np.uint8)
        imwrite(str(Path(out_dir) / f"{f:06d}.png"), pic, [cv2.IMWRITE_PNG_COMPRESSION, 3])

    n, waiting = 0, []
    workers = max(2, min(6, (os.cpu_count() or 4) - 1))
    with ThreadPoolExecutor(workers) as pool:
        try:
            for f, z in zip(range(f0, f1 + 1), exr) if exact else _mov_depth(take, f0, f1):
                waiting.append(pool.submit(one, f, z))
                if len(waiting) > workers + 2:  # (never more than a few big frames in memory)
                    waiting.pop(0).result()
                n += 1
                if on_progress and n % 10 == 0:
                    on_progress(n / max(1, f1 - f0 + 1))
            for w in waiting:
                w.result()
        except BaseException:
            for w in waiting:
                w.cancel()
            raise
    return n
