"""Studio -> CapCut: a scene becomes a CapCut project (shot + native image clips with keyframes + one overlay).
(Slimmed from the old presets module: only what the Studio uses.)"""
import cv2  # noqa: E402  (image sizes for pop-ins)
import numpy as np  # noqa: E402
import copy
import json
import shutil
import subprocess
from pathlib import Path
import capcut
from common import capcut_template, imread
from capcut import US, new_id


HERE = Path(__file__).resolve().parent


VIDEO_TEMPLATE = HERE / "capcut_video_template.json"


PHOTO_TEMPLATE = HERE / "capcut_photo_template.json"


PROPS = {"scale": "KFTypeScaleX", "x": "KFTypePositionX", "y": "KFTypePositionY",
         "rotation": "KFTypeRotation", "alpha": "KFTypeAlpha"}


SOURCE_TIMED = ("video", "audio")


def apply_preset(seg, track_type, preset, at=0.0, stretch=1.0):
    """Write a preset onto one CapCut clip as native keyframes (replaces those properties' keyframes)."""
    clip = seg.setdefault("clip", {})
    base = {"scale": (clip.get("scale") or {}).get("x", 1.0) or 1.0,
            "x": (clip.get("transform") or {}).get("x", 0.0), "y": (clip.get("transform") or {}).get("y", 0.0),
            "rotation": clip.get("rotation", 0.0)}
    origin = (seg.get("source_timerange") or {}).get("start", 0) if track_type in SOURCE_TIMED else 0
    dur = seg["target_timerange"]["duration"]
    kept = [k for k in seg.get("common_keyframes", []) if k["property_type"] not in [PROPS[p] for p in preset["keys"]]]
    for p, keys in preset["keys"].items():
        lst = []
        for t, v in keys:
            off = int(round((at + t * stretch) * US))
            if off > dur:
                continue
            val = base["scale"] * v if p == "scale" else base[p] + v if p in ("x", "y", "rotation") else v
            lst.append({"id": new_id(), "curveType": "Line", "time_offset": origin + off,
                        "left_control": {"x": 0.0, "y": 0.0}, "right_control": {"x": 0.0, "y": 0.0},
                        "values": [val], "string_value": "", "graphID": ""})
        if lst:
            kept.append({"id": new_id(), "material_id": "", "property_type": PROPS[p], "keyframe_list": lst})
    seg["common_keyframes"] = kept
    if "scale" in preset["keys"]:
        seg["uniform_scale"] = {"on": True, "value": 1.0}
    return seg


def probe_duration(path):
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                           capture_output=True, text=True, timeout=20)
        return float(r.stdout.strip())
    except Exception:  # noqa: BLE001
        return None


def _upper_track(d, at, dur, above):
    """A track Shtudio made for an earlier shot that's free at this moment, so ten shots don't make ten overlay tracks.
    above: only tracks over this one (a shot's pictures stay in their order)."""
    paths = {m["id"]: str(m.get("path") or "") for v in d["materials"].values() if isinstance(v, list)
             for m in v if isinstance(m, dict) and "id" in m}
    main = capcut.main_track(d)
    a, b = int(round(at * US)), int(round((at + dur) * US))
    for i, t in enumerate(d["tracks"]):
        if i <= above or t is main or t["type"] != "video" or not t["segments"]:
            continue
        if all("/grabs/" in paths.get(s["material_id"], "").replace("\\", "/") for s in t["segments"]) and all(
                capcut.seg_end(s) <= a or s["target_timerange"]["start"] >= b for s in t["segments"]):
            return t
    return None


def add_video(d, path, src_start, src_dur, at=0.0, width=1920, height=1080, media_dur=None, new_track=False,
              template=None, above=None):
    """above (a track number, adding to a project that has things in it): on a free Shtudio track over it, or a new
    one over the other pictures but under the text."""
    tpl = capcut_template(template or VIDEO_TEMPLATE)
    track = None if new_track else capcut.main_track(d)
    shared = _upper_track(d, at, src_dur, above) if new_track and above is not None else None
    vids = [t for t in d["tracks"] if t["type"] == "video"]
    top = max([s.get("render_index", 0) for t in (vids if above is not None else d["tracks"]) for s in t["segments"]] + [0])
    if shared:
        track, top = shared, shared["segments"][-1].get("render_index", 1) - 1
    elif track is None:
        track = dict(copy.deepcopy(tpl["track"]), id=new_id(), segments=[])
        if new_track and above is not None:
            track["flag"] = 2  # (as CapCut marks its overlay tracks)
            d["tracks"].insert(1 + max((i for i, t in enumerate(d["tracks"]) if t["type"] == "video"), default=-1), track)
        elif new_track:
            d["tracks"].append(track)  # above everything so far
        else:
            d["tracks"].insert(0, track)
    ids = {}
    for e in tpl["extras"]:
        m = dict(copy.deepcopy(e["material"]), id=new_id())
        ids[e["material"]["id"]] = m["id"]
        d["materials"].setdefault(e["list"], []).append(m)
    mat = copy.deepcopy(tpl["material"])
    p = str(path).replace("\\", "/")
    mat.update(id=new_id(), path=p, material_name=Path(p).name, width=width, height=height,
               duration=int(round((media_dur or (src_start + src_dur)) * US)), local_material_id=new_id().lower())
    d["materials"].setdefault(tpl["material_list"], []).append(mat)
    seg = copy.deepcopy(tpl["segment"])
    seg.update(id=new_id(), material_id=mat["id"], extra_material_refs=[ids[r] for r in seg["extra_material_refs"]],
               source_timerange={"start": int(round(src_start * US)), "duration": int(round(src_dur * US))},
               target_timerange={"start": int(round(at * US)), "duration": int(round(src_dur * US))},
               common_keyframes=[], keyframe_refs=[], render_index=(top + 1) if new_track else 0)
    seg["clip"] = dict(seg["clip"], scale={"x": 1.0, "y": 1.0}, transform={"x": 0.0, "y": 0.0}, rotation=0.0)
    track["segments"].append(seg)
    if above is not None:
        track["segments"].sort(key=lambda s: s["target_timerange"]["start"])
        for i, t in enumerate(d["tracks"]):  # (each clip says which track it's on, by number)
            for s in t["segments"]:
                s["track_render_index"] = i
    d["duration"] = max(d.get("duration", 0), int(round((at + src_dur) * US)))
    return seg


def _stills(video, wanted, fps=None):
    """Freeze-frame pictures {png: seconds}. One already made from this same video (same name = same moment, and
    newer than the video) is used again; the rest are made two at a time (each one is a seek + decode: ten freezes
    took ~7 s one after another on a 1080p60 recording)."""
    from concurrent.futures import ThreadPoolExecutor
    vt = Path(video).stat().st_mtime
    todo = {png: t for png, t in wanted.items() if not (png.is_file() and png.stat().st_size and png.stat().st_mtime >= vt)}
    if not todo:
        return
    with ThreadPoolExecutor(max_workers=2) as ex:
        for f in [ex.submit(_still, video, t, png, fps) for png, t in todo.items()]:
            f.result()  # (the first error is raised, as before)


def _still(video, t, png, fps=None):
    """The video's frame at t seconds as a PNG (a freeze frame's held picture): the same frame the Studio shows,
    floor(t * fps) (ffmpeg's -ss gives the first frame at or after the time, so seek a quarter frame before it)."""
    if fps:
        import scene as scene_mod
        t = max(0.0, (scene_mod.shown_frame(t * fps) - 0.25) / fps)
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.4f}", "-i", str(video), "-frames:v", "1", str(png)],
                       capture_output=True, text=True, timeout=120)
    if r.returncode or not Path(png).is_file():
        raise RuntimeError(f"Couldn't grab the freeze frame at {t:.2f}s: {(r.stderr or '')[-200:]}")


def add_image(d, png, at, dur, cx_pct, cy_pct, width_frac, img_w, img_h, above=None):
    """A PNG as an image clip on its own track: centred at (cx, cy)% of the canvas, width_frac of canvas width.
    CapCut fits an image to the canvas at scale 1, so scale = wanted width / fitted width."""
    W, H = d["canvas_config"]["width"], d["canvas_config"]["height"]
    seg = add_video(d, png, 0.0, dur, at=at, width=img_w, height=img_h, media_dur=10800.0, new_track=True,
                    template=PHOTO_TEMPLATE, above=above)
    fit = min(W / img_w, H / img_h)
    s = (width_frac * W) / (img_w * fit)
    seg["clip"].update(scale={"x": s, "y": s}, transform={"x": round((cx_pct - 50) / 50, 4), "y": round((50 - cy_pct) / 50, 4)})
    return seg


def _sampled(keys, t0, t1, fps, fn):
    """Times to write CapCut keyframes at: every key, plus every 2nd frame where the ease isn't linear.
    CapCut keyframes here are straight lines, so curves like "pop" are drawn as many short lines."""
    ts = {t0, t1}
    ks = sorted(keys, key=lambda k: k[0])
    for a, b in zip(ks, ks[1:]):
        ts.update((a[0], b[0]))
        if (b[2] if len(b) > 2 else "linear") != "linear":
            ts.update(np.arange(a[0], b[0], 2 / fps).tolist())
            if b[2] == "hold":
                ts.add(b[0] - 0.5 / fps)
    if ks:
        ts.add(ks[0][0])
    return [(round(t - t0, 4), fn(t)) for t in sorted(ts) if t0 <= t <= t1]


def _image_keys(L, start, dur, fps, rs, rr):
    """A Studio image layer's keyframes as CapCut ones, relative to the clip (which starts at `start`)."""
    import scene as scene_mod
    k = L.get("keys") or {}
    dr = L.get("draw") or {}
    ax, ay = L.get("anchor", [50, 50])

    def st(t):
        return scene_mod.layer_state(L, t)

    keys = {}
    if k.get("x") or k.get("y"):  # position keys are offsets from the clip's own position
        both = (k.get("x") or []) + (k.get("y") or [])
        keys["x"] = _sampled(both, start, dur, fps, lambda t: round((st(t)["x"] - ax) / 50, 4))
        keys["y"] = _sampled(both, start, dur, fps, lambda t: round(-(st(t)["y"] - ay) / 50, 4))
    if k.get("scale"):
        keys["scale"] = _sampled(k["scale"], start, dur, fps, lambda t: round(st(t)["scale"] / rs, 4))
    if k.get("rot"):
        keys["rotation"] = _sampled(k["rot"], start, dur, fps, lambda t: round(st(t)["rot"] - rr, 3))
    fade = dr.get("end", 0) > dr.get("start", 0)
    if k.get("opacity") or fade:
        def alpha(t):
            f = scene_mod.ease(dr.get("ease", "linear"), (t - dr["start"]) / (dr["end"] - dr["start"])) if fade else 1.0
            return round(st(t)["opacity"] * f, 4)
        ak = list(k.get("opacity") or [])
        if fade:
            ak += [[dr["start"], 0, "linear"], [dr["end"], 1, dr.get("ease", "linear")]]
        keys["alpha"] = _sampled(ak, start, dur, fps, alpha)
    return keys


def overlay_path(grab_dir, stamp=None):
    """Where the drawn layers' overlay goes. Each CapCut export gets its own file (stamp): every project points at
    its overlay, so a later export mustn't overwrite an earlier one (or fail because CapCut has it open)."""
    return Path(grab_dir) / "scene" / "capcut" / (f"overlay-alpha-{stamp}.mov" if stamp else "overlay-alpha.mov")


def same_shape(sc, d):
    """Is the project's frame the shape of this shot's? (An empty one takes the shot's shape.)"""
    c = d.get("canvas_config") or {}
    return not any(t["segments"] for t in d["tracks"]) or abs(
        sc["width"] / sc["height"] - (c.get("width") or 16) / (c.get("height") or 9)) < 0.01


def capcut_split(sc, shape=True):
    """Which layers can be native CapCut image clips, and which have to be drawn into the overlay.
    shape=False: the project has another shape (16:9 shots in a 9:16 video), so everything goes in the overlay, which
    sits exactly on the footage however CapCut fits it."""
    visible = [L for L in sc["layers"] if L.get("visible", True)]
    def bent(L):  # stretch / skew have no CapCut equivalent: those images go in the overlay
        r, k = L.get("rest") or {}, L.get("keys") or {}
        if L.get("out") is not None or L.get("in") is not None:  # trimmed: keep it in the overlay, which cuts it exactly
            return True
        dr = L.get("draw") or {}  # popped / painted / sketched / traced on: CapCut's clip could only fade in
        if dr.get("mode") in ("pop", "brush", "sketch", "trace") and dr.get("end", 0) > dr.get("start", 0):
            return True
        if L.get("filters"):  # filters only exist in the Studio's drawing
            return True
        # animated pictures (GIF / clip frames), parenting, glow, clipping, motion blur: Studio-only too
        if (L.get("seq") or L.get("parent") or L.get("glow") or L.get("clip") or L.get("mblur") or L.get("outline")
                or L.get("exit") or L.get("loopfx")):  # (exit + loop motions are Studio-only too)
            return True
        return any(k.get(p) for p in ("sx", "sy", "kx", "ky", "tx", "ty")) or any(
            abs(r.get(p, d) - d) > 1e-6 for p, d in (("sx", 1), ("sy", 1), ("kx", 0), ("ky", 0), ("tx", 0), ("ty", 0)))
    any_matte = any(L.get("matte") for L in visible)  # a matte cuts the overlay, so everything has to be in it
    native = [] if any_matte or not shape else [L for L in visible if L["type"] == "image" and not L.get("follow")
                                   and not L.get("follow_camera") and not bent(L)]
    baked = [L for L in visible if L not in native]
    return native, baked


def scene_to_capcut(grab_dir, sc=None, name=None, seed=None, out_dir=None, overlay_t0=None, overlay=None,
                    into=None, shape=True):
    """🎬 Studio scene -> new CapCut project, or (into: a project's folder) after the last clip of one you have. Bottom: the original shot (if the scene sits on footage).
    Image layers that don't ride the camera become native CapCut image clips with real keyframes (editable in CapCut).
    Everything else (pen strokes, text, camera-following images) is one transparent overlay track."""
    import scene as scene_mod
    grab_dir = Path(grab_dir)
    sc = sc or scene_mod.load(grab_dir)
    if not sc:
        raise ValueError("Save the scene first.")
    native, baked = capcut_split(sc, shape)
    # the Studio page renders the drawn layers to grab/scene/capcut/overlay-alpha.mov first (see overlay_path)
    overlay = Path(overlay) if overlay else overlay_path(grab_dir)
    if baked and (overlay_t0 is None or not overlay.is_file()):
        raise ValueError("The drawn layers weren't rendered first.")
    if into:
        d = capcut.open_timeline(into)
        if shape and not same_shape(sc, d):
            raise ValueError("The CapCut project's size changed while this was drawing. Send it again.")
        made = _fill_project(grab_dir, sc, Path(into), native, baked, overlay, overlay_t0, add_to=d)
        return Path(into), made
    vf = grab_dir.parent.parent
    name = name or f"{vf.name.split(' [')[0][:28]} {grab_dir.name} studio"
    seed = Path(seed or capcut.seed_project())
    dest = Path(out_dir or seed.parent)
    name = capcut.claim_name(dest, name)  # (made at once: two exports together can't both take one name)
    out = dest / name
    try:
        capcut.copy_project(seed, out, name, claimed=True)
        made = _fill_project(grab_dir, sc, out, native, baked, overlay, overlay_t0)
    except BaseException:  # (a half-made project would show up in CapCut's list, broken: take it away again)
        shutil.rmtree(out, ignore_errors=True)
        raise
    return out, made


def _fill_project(grab_dir, sc, out, native, baked, overlay, overlay_t0, add_to=None):
    import scene as scene_mod
    W, H, fps, dur = sc["width"], sc["height"], sc["fps"], sc["duration"]
    vf = grab_dir.parent.parent
    d = add_to or capcut.load(out)
    base = capcut.main_end(d) / US if add_to else 0.0  # (after the last clip on the main track)
    above = 0 if add_to else None
    if not add_to or not any(t["segments"] for t in d["tracks"]):
        capcut.set_canvas(d, "16:9" if W > H else "9:16" if H > W else "1:1")
    made, mine = [], set()
    gj = grab_dir / "grab.json"
    if gj.exists():
        meta = json.loads(gj.read_text(encoding="utf-8"))
        src, start = vf / meta.get("video", ""), meta.get("start", 0)
        if src.is_file() and sc.get("retime"):  # a Speed remap: CapCut gets the retimed footage, start to end
            src, start = scene_mod.export_footage(grab_dir, sc)
        if src.is_file() and sc.get("freezes"):
            # freeze frames: the shot is cut into runs, with a still of the held frame in each freeze (CapCut plays
            # it exactly as the Studio does, so the overlay stays on its footage)
            stills = grab_dir / "scene" / "capcut" / "freezes"
            stills.mkdir(parents=True, exist_ok=True)
            mdur = probe_duration(src)
            parts = scene_mod.footage_parts(sc)
            tag = f"{src.stem}-" if sc.get("retime") else ""  # (the retimed clip's stills are its own)
            pngs = {i: stills / f"still-{i:02d}-{tag}{start + p['foot']:.3f}s.png" for i, p in enumerate(parts) if p["kind"] != "run"}
            _stills(src, {pngs[i]: start + parts[i]["foot"] for i in pngs}, meta.get("fps"))
            for i, p in enumerate(parts):
                if p["kind"] == "run":
                    add_video(d, src.resolve(), start + p["foot"], p["len"], at=base + p["at"], width=meta["width"],
                              height=meta["height"], media_dur=mdur)
                else:
                    png = pngs[i]
                    add_video(d, png.resolve(), 0.0, p["len"], at=base + p["at"], width=meta["width"], height=meta["height"],
                              media_dur=10800.0, template=PHOTO_TEMPLATE)
            n = len(sc["freezes"])
            made.append(f"shot: {src.name} @ {start:.2f}s with {n} freeze frame{'s' * (n != 1)}")
        elif src.is_file():
            add_video(d, src.resolve(), start, dur, at=base, width=meta["width"], height=meta["height"],
                      media_dur=probe_duration(src))
            made.append(f"shot: {src.name} @ {start:.2f}s" + (" (sped up / slowed down: Speed window)" if sc.get("retime") else ""))
    if baked:
        t0 = overlay_t0
        ov = add_video(d, overlay.resolve(), 0.0, dur - t0, at=base + t0, width=W, height=H,
                  media_dur=dur - t0, new_track=True, above=above)  # the overlay starts at its first drawing
        mine.add(ov["id"])
        made.append(f"overlay: {len(baked)} drawn layer{'s' * (len(baked) != 1)}" + (f" @ {t0:.2f}s" if t0 else ""))
    for L in native:
        png = (grab_dir / L["src"]).resolve()
        im = imread(str(png), cv2.IMREAD_UNCHANGED)
        if im is None:
            continue
        ih, iw = im.shape[:2]
        dr = L.get("draw") or {}
        start = min(max(0.0, dr.get("start", 0.0)), dur - 0.05)
        rest = L.get("rest") or {}
        ax, ay = L.get("anchor", [50, 50])
        rs, rr = rest.get("scale", 1.0) or 1.0, rest.get("rot", 0.0)
        if add_to:  # (over this shot's overlay and its earlier pictures)
            above = max((i for i, t in enumerate(d["tracks"]) if any(s["id"] in mine for s in t["segments"])), default=0)
        seg = add_image(d, png, base + start, dur - start, ax, ay, L.get("w_pct", 20) / 100 * rs, iw, ih, above=above)
        mine.add(seg["id"])
        seg["clip"]["rotation"] = rr
        seg["clip"]["alpha"] = rest.get("opacity", 1.0)
        keys = _image_keys(L, start, dur, fps, rs, rr)
        if keys:
            apply_preset(seg, "video", {"keys": keys})
        made.append(f"image: {L.get('name')} {start:.2f}s{', ' + '/'.join(keys) if keys else ''}")
    capcut.save(out, d)
    return made
