#!/usr/bin/env python3
"""
capcut.py - write VidGrab output straight into CapCut desktop projects (tested on CapCut 9.2, Windows).

    # new project = copy of one of yours + a styled caption track built from an SRT
    python capcut.py captions --srt my.srt --style style.json --name "1121 captions"

    # caption style measured from a reference video (needs its 🧠 deep breakdown)
    python capcut.py style --video-folder "<VidGrab library>/<video folder>" --out style.json

CapCut keeps each project as plain JSON (draft_content.json, mirrored in template-2.tmp and
Timelines/<id>/). We never edit your original project: every write goes into a new project folder
seeded from an existing one, so CapCut's own version markers stay valid.
"""
import argparse
import copy
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from common import capcut_template, new_id  # noqa: F401  (re-exported: presets.py imports it from here)

US = 1_000_000  # CapCut times are microseconds
HERE = Path(__file__).resolve().parent
TEXT_TEMPLATE = HERE / "capcut_text_template.json"
DEFAULT_SEED = "1122"  # a small empty project: copies stay tiny


def drafts_dir():
    """CapCut's project folder (override with VIDGRAB_CAPCUT_DRAFTS)."""
    env = os.environ.get("VIDGRAB_CAPCUT_DRAFTS")
    if env:
        return Path(env)
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local) / "CapCut" / "User Data" / "Projects" / "com.lveditor.draft"


def seed_project(name=None):
    """The CapCut project new ones are copied from (it's only read, never changed): the chosen / default one, or
    else the smallest project CapCut has. A clear message if CapCut has none (or isn't installed)."""
    d = drafts_dir()
    want = d / (name or os.environ.get("VIDGRAB_CAPCUT_SEED") or DEFAULT_SEED)
    if (want / "draft_content.json").is_file():
        return want
    if name:
        raise ValueError(f"CapCut project “{name}” wasn't found in {d}.")
    have = [p for p in d.glob("*") if (p / "draft_content.json").is_file()] if d.is_dir() else []
    if not have:
        raise ValueError("CapCut's projects weren't found. Open CapCut, make one empty project (New project, then "
                         "close it), and try again." + ("" if d.is_dir() else f" (Looked in {d}.)"))
    return min(have, key=lambda p: (p / "draft_content.json").stat().st_size)


# ------------------------------------------------------------------ project io
def content_files(proj):
    proj = Path(proj)
    files = [proj / "draft_content.json", proj / "template-2.tmp"]
    files += list((proj / "Timelines").glob("*/draft_content.json")) + list((proj / "Timelines").glob("*/template-2.tmp"))
    return [f for f in files if f.exists()]


def timeline_files(proj, tid):
    """The files holding the timeline `tid`: a project with several timelines keeps each in Timelines/<id>, and the
    project's own copy (beside draft_meta_info.json) is its main one. The others are left alone."""
    files, t = content_files(proj), Path(proj) / "Timelines"
    if not (t / str(tid)).is_dir():  # (one timeline under another name: as before)
        return files
    return [f for f in files if f.parent.parent != t or f.parent.name == tid]


def load(proj):
    return json.loads((Path(proj) / "draft_content.json").read_text(encoding="utf-8"))


def save(proj, d):
    """Write the timeline to every copy CapCut reads (root, template-2.tmp, Timelines mirror)."""
    raw = json.dumps(d, ensure_ascii=False, separators=(",", ":"))
    for f in timeline_files(proj, d.get("id")):
        tmp = f.with_name(f.name + ".shtudio")  # (whole or not at all: this can be a project with hours in it)
        tmp.write_text(raw, encoding="utf-8")
        os.replace(tmp, f)


# ------------------------------------------------------------------ adding to a project that's already there
def _running():
    """Is CapCut open? (A crash can leave a project's .locked file behind, so the file alone doesn't say.)"""
    if os.name != "nt":
        return True
    try:
        r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq CapCut.exe", "/NH"], capture_output=True, text=True, timeout=10,
                           stdin=subprocess.DEVNULL, creationflags=0x08000000)
        return "capcut.exe" in r.stdout.lower()
    except (OSError, subprocess.SubprocessError):
        return True


def projects():
    """CapCut's projects, last edited first: [{id (its folder), name, modified, duration, open, cover}]."""
    d, out, running = drafts_dir(), [], None
    for p in d.glob("*") if d.is_dir() else []:
        f = p / "draft_content.json"
        if p.name.startswith(".") or not f.is_file():
            continue
        try:
            meta = json.loads((p / "draft_meta_info.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta = {}
        locked = (p / ".locked").exists()
        if locked and running is None:
            running = _running()
        out.append({"id": p.name, "name": meta.get("draft_name") or p.name, "modified": f.stat().st_mtime,
                    "duration": (meta.get("tm_duration") or 0) / US, "open": bool(locked and running),
                    "cover": (p / "draft_cover.jpg").is_file()})
    return sorted(out, key=lambda x: -x["modified"])


def project_dir(pid):
    """A project's folder from the id projects() gave. Only a folder right inside CapCut's own."""
    d = drafts_dir()
    p = d / str(pid or "")
    if not pid or Path(str(pid)).name != str(pid) or str(pid).startswith(".") or not (p / "draft_content.json").is_file():
        raise ValueError(f"The CapCut project “{pid}” isn't there any more. Pick another one.")
    return p


def check_free(proj):
    """CapCut writes its own copy over ours when it closes a project, so an open one can't be added to."""
    if (Path(proj) / ".locked").exists() and _running():
        raise ValueError(f"“{Path(proj).name}” is open in CapCut. Go back to CapCut's home screen (that closes the project), then send again.")


def open_timeline(proj):
    """An existing project's main timeline, ready to add to, or a clear message."""
    check_free(proj)
    try:
        d = load(proj)
        if not isinstance(d["tracks"], list) or not isinstance(d["materials"], dict):
            raise ValueError
    except (OSError, ValueError, KeyError, TypeError):
        raise ValueError(f"Couldn't read the CapCut project “{Path(proj).name}”, so nothing was changed. Pick another one.") from None
    return d


def main_track(d):
    return next((t for t in d["tracks"] if t["type"] == "video"), None)


def seg_end(s):
    return s["target_timerange"]["start"] + s["target_timerange"]["duration"]


def main_end(d):
    """Where the next shot goes (microseconds): right after the last clip on the main track."""
    t = main_track(d)
    return max([seg_end(s) for s in t["segments"]] + [0]) if t else 0


def backup(proj, root, keep=5):
    """A copy of the project's timeline files before they're added to -> the copy's folder."""
    proj = Path(proj)
    base = Path(root) / proj.name
    b = base / f"{time.strftime('%Y%m%d-%H%M%S')}-{new_id()[:4]}"
    for f in [*content_files(proj), proj / "draft_meta_info.json"]:
        if f.is_file():
            to = b / f.relative_to(proj)
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, to)
    for old in sorted(base.iterdir())[:-keep]:
        shutil.rmtree(old, ignore_errors=True)
    return b


def restore(proj, b):
    """Put a backup back (Undo right after sending). Refused once the project was changed in CapCut since."""
    proj, b = Path(proj), Path(b)
    check_free(proj)
    mark = b / "after.json"
    now = (proj / "draft_content.json").stat().st_mtime_ns
    if not mark.is_file() or json.loads(mark.read_text(encoding="utf-8")).get("mtime") != now:
        raise ValueError("The project was changed in CapCut since, so it was left alone. Delete the clips there instead.")
    for f in b.rglob("*"):
        if f.is_file() and f != mark:
            shutil.copy2(f, proj / f.relative_to(b))


def added(proj, d, b=None):
    """After adding: the project's date and length (CapCut's list), and what Undo checks for."""
    f = Path(proj) / "draft_meta_info.json"
    try:
        meta = json.loads(f.read_text(encoding="utf-8"))
        meta.update(tm_draft_modified=int(time.time() * US), tm_duration=d.get("duration", 0))
        f.write_text(json.dumps(meta, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    except (OSError, ValueError):
        pass  # (only the list's date and length)
    if b:
        (Path(b) / "after.json").write_text(json.dumps({"mtime": (Path(proj) / "draft_content.json").stat().st_mtime_ns}), encoding="utf-8")

def claim_name(folder, name):
    """`name`, or `name 2`, `name 3`... whichever isn't a project in `folder` yet (never overwrite one). The folder
    is made right away, so two exports at the same moment (two windows, a double-click) can't both pick the same name: making a folder either works or says it's already there, in one
    step. Returns the name; the empty folder is then filled by copy_project(..., claimed=True)."""
    folder, n, cand = Path(folder), 2, name
    folder.mkdir(parents=True, exist_ok=True)
    while True:
        try:
            (folder / cand).mkdir()
            return cand
        except FileExistsError:
            cand, n = f"{name} {n}", n + 1


def copy_project(seed, out, name, claimed=False):
    """New CapCut project folder from an existing one: new draft id + name, no .bak files.
    claimed: `out` is an empty folder made by claim_name (it's filled in, not refused)."""
    seed, out = Path(seed), Path(out)
    if out.exists() and not (claimed and out.is_dir() and not any(out.iterdir())):
        raise FileExistsError(f"{out} already exists")
    shutil.copytree(seed, out, dirs_exist_ok=claimed,
                    ignore=shutil.ignore_patterns("*.bak", "vidgrab-*.json", "Resources", "matting", "smart_crop", "qr_upload"))
    meta_f = out / "draft_meta_info.json"
    meta = json.loads(meta_f.read_text(encoding="utf-8"))
    now = int(time.time() * US)
    root = meta.get("draft_root_path") or str(out.parent)
    meta.update(draft_id=new_id(), draft_name=name, draft_fold_path=(root.replace("\\", "/") + "/" + name),
                tm_draft_create=now, tm_draft_modified=now)
    meta_f.write_text(json.dumps(meta, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return out


# ------------------------------------------------------------------ srt
def parse_srt(text):
    out = []
    for block in re.split(r"\n\s*\n", text.replace("\r", "").strip()):
        m = re.search(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)", block)
        if not m:
            continue
        g = [int(x) for x in m.groups()]
        a = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000
        b = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000
        body = " ".join(line.strip() for line in block[m.end():].strip().splitlines() if line.strip())
        body = re.sub(r"<[^>]+>", "", body)
        if body and b > a:
            out.append((a, b, body))
    return out


def rechunk(captions, max_words):
    """Split long SRT lines into short-form caption pages of <= max_words, timing split by characters."""
    if not max_words:
        return captions
    out = []
    for a, b, text in captions:
        words = text.split()
        pages = [words[i:i + max_words] for i in range(0, len(words), max_words)]
        total = sum(len(" ".join(p)) for p in pages) or 1
        t = a
        for p in pages:
            dur = (b - a) * len(" ".join(p)) / total
            out.append((t, t + dur, " ".join(p)))
            t += dur
    return out


# ------------------------------------------------------------------ style
DEFAULT_STYLE = {
    "name": "default",
    "text_color": "#ffffff",
    "stroke_color": "#000000", "stroke_width": 0.08,      # CapCut units (0 = none, ~0.15 = very thick)
    "box": False, "box_color": "#000000", "box_alpha": 1.0, "box_radius": 0.2,
    "shadow": False,
    "size": 12.0,                                          # CapCut font size
    "y": -0.35,                                            # vertical position: +1 top, 0 centre, -1 bottom
    "uppercase": False,
    "max_words": 3,                                        # short-form pages
    "pop": True,                                           # scale 30% -> 115% -> 100% over 0.2 s
    "font": None,                                          # {"path":..., "resource_id":..., "title":...} or None = keep seed font
}


def hex_rgb01(h):
    h = h.lstrip("#")
    return [round(int(h[i:i + 2], 16) / 255, 4) for i in (0, 2, 4)]


def style_from_deep(video_folder, kind=None, contains=None):
    """Caption style measured by rea-video (🧠 deep breakdown) + VidGrab's analyzer (position, words)."""
    folder = Path(video_folder)
    pack = json.loads((folder / "deep" / "packaging" / "timeline.json").read_text(encoding="utf-8"))
    items = [t for t in pack.get("text", []) if t.get("style")]
    real = [t for t in items if len(re.findall(r"[A-Za-z0-9]", str(t.get("text", "")))) >= 3]
    items = real or items  # skip OCR junk like single symbols
    if contains:
        items = [t for t in items if contains.lower() in str(t.get("text", "")).lower()] or items
    if kind:
        items = [t for t in items if t.get("kind") == kind] or items
    else:  # prefer real subtitles, then the most common kind
        subs = [t for t in items if t.get("kind") == "subtitle"]
        items = subs or items
    if not items:
        raise ValueError("No measured text styles in this deep breakdown.")
    pick = max(items, key=lambda t: float(t.get("t1", 0) or 0) - float(t.get("t0", 0) or 0))  # longest on screen
    st = pick["style"]
    s = dict(DEFAULT_STYLE)
    s.update(name=f"{folder.name} · {pick.get('kind')} '{str(pick.get('text', ''))[:20]}'",
             text_color=st.get("fill", "#ffffff"),
             stroke_color=st.get("stroke", "#000000"),
             stroke_width=round(min(0.15, max(0.0, float(st.get("stroke_ratio", 0.04)) * 2.2)), 3),
             box=bool(st.get("box")), box_color=st.get("box_color", "#000000"))
    bbox = pick.get("bbox")
    if bbox and len(bbox) == 4:
        cy = bbox[1] + bbox[3] / 2  # rea-video boxes are [x, y, width, height], normalized
        s["y"] = round(max(-0.9, min(0.9, (0.5 - cy) * 2)), 3)
    rep = folder / "analysis" / "report.json"
    if rep.exists():
        r = json.loads(rep.read_text(encoding="utf-8"))
        cs = (r.get("onscreen") or {}).get("style") or {}
        if cs.get("words_per_text_block"):
            s["max_words"] = max(1, round(cs["words_per_text_block"]))
        if cs.get("uppercase_ratio") is not None:
            s["uppercase"] = cs["uppercase_ratio"] > 0.7
    s["source"] = {"text": pick.get("text"), "kind": pick.get("kind"), "anim_in": pick.get("anim_in"),
                   "weight": st.get("weight"), "note": "font not identified yet: keeps the project's font unless 'font' is set"}
    return s


# ------------------------------------------------------------------ captions
def _template_text(d):
    """CapCut's text format: from a text clip in the project if there is one, else the built-in template."""
    for t in d["tracks"]:
        if t["type"] == "text" and t["segments"]:
            seg = t["segments"][0]
            mat = next(m for m in d["materials"]["texts"] if m["id"] == seg["material_id"])
            return t, seg, mat
    tpl = capcut_template(TEXT_TEMPLATE)
    return tpl["track"], tpl["segment"], tpl["material"]


def set_canvas(d, ratio="9:16"):
    """Empty seed projects start at 16:9 'original'; shorts need 9:16."""
    sizes = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080), "4:5": (1080, 1350)}
    if ratio in sizes:
        w, h = sizes[ratio]
        d["canvas_config"] = dict(d.get("canvas_config") or {}, ratio=ratio, width=w, height=h)


def add_captions(d, captions, style, track_name="Shtudio captions"):
    """Append a caption track: one native CapCut text clip per caption, styled, optional pop-in keyframes."""
    t_track, t_seg, t_mat = _template_text(d)
    font = style.get("font") or {"path": t_mat.get("font_path"), "resource_id": t_mat.get("font_resource_id"),
                                 "title": (t_mat.get("fonts") or [{}])[0].get("title", "")}
    top = max([s.get("render_index", 0) for t in d["tracks"] for s in t["segments"]] + [14000])
    track = {k: copy.deepcopy(v) for k, v in t_track.items() if k != "segments"}
    track.update(id=new_id(), name=track_name, is_default_name=False, segments=[])
    d["materials"].setdefault("texts", [])
    for a, b, text in captions:
        if style.get("uppercase"):
            text = text.upper()
        mat = copy.deepcopy(t_mat)
        mid = new_id()
        stroke = [{"content": {"render_type": "solid", "solid": {"color": hex_rgb01(style["stroke_color"])}},
                   "width": style["stroke_width"], "mode": 0}] if style.get("stroke_width", 0) > 0 else []
        content = {"text": text, "styles": [{
            "fill": {"content": {"render_type": "solid", "solid": {"color": hex_rgb01(style["text_color"])}}},
            "font": {"path": font.get("path") or "", "id": font.get("resource_id") or ""},
            "strokes": stroke, "size": style["size"], "useLetterColor": True, "range": [0, len(text)]}]}
        mat.update(
            id=mid, content=json.dumps(content, ensure_ascii=False, separators=(",", ":")),
            text_color=style["text_color"], border_color=style["stroke_color"], border_width=style["stroke_width"],
            font_size=style["size"], font_path=font.get("path") or mat.get("font_path"),
            font_resource_id=font.get("resource_id") or mat.get("font_resource_id"),
            has_shadow=bool(style.get("shadow")), name="", recognize_text="", base_content="",
            background_style=1 if style.get("box") else 0, background_color=style["box_color"],
            background_alpha=style["box_alpha"] if style.get("box") else 1.0,
            background_round_radius=style.get("box_radius", 0.0),
            words={"start_time": [], "end_time": [], "text": []},
            current_words={"start_time": [], "end_time": [], "text": []})
        if mat.get("fonts"):
            mat["fonts"] = [dict(mat["fonts"][0], id=new_id(), path=font.get("path") or mat["fonts"][0].get("path"),
                                 resource_id=font.get("resource_id") or mat["fonts"][0].get("resource_id"),
                                 effect_id=font.get("resource_id") or mat["fonts"][0].get("effect_id"),
                                 title=font.get("title") or mat["fonts"][0].get("title"))]
        d["materials"]["texts"].append(mat)

        seg = copy.deepcopy(t_seg)
        start, dur = int(round(a * US)), int(round((b - a) * US))
        seg.update(id=new_id(), material_id=mid, extra_material_refs=[], render_index=top + 1,
                   target_timerange={"start": start, "duration": dur}, common_keyframes=[], keyframe_refs=[])
        seg["clip"] = dict(seg.get("clip") or {}, scale={"x": 1.0, "y": 1.0}, rotation=0.0,
                           transform={"x": 0.0, "y": style["y"]}, alpha=1.0)
        seg["uniform_scale"] = {"on": True, "value": 1.0}
        if style.get("pop") and dur > 250000:
            kf = lambda t, v: {"id": new_id(), "curveType": "Line", "time_offset": t,  # noqa: E731
                               "left_control": {"x": 0.0, "y": 0.0}, "right_control": {"x": 0.0, "y": 0.0},
                               "values": [v], "string_value": "", "graphID": ""}
            seg["common_keyframes"] = [{"id": new_id(), "material_id": "", "property_type": "KFTypeScaleX",
                                        "keyframe_list": [kf(0, 0.3), kf(100000, 1.15), kf(200000, 1.0)]}]
        track["segments"].append(seg)
    d["tracks"].append(track)
    end = max(int(round(b * US)) for _, b, _ in captions)
    d["duration"] = max(d.get("duration", 0), end)
    return len(track["segments"])


def make_caption_project(seed, srt_text, style, name, out_dir=None, ratio="9:16"):
    seed = Path(seed or seed_project())
    if not (seed / "draft_content.json").exists():
        raise FileNotFoundError(f"CapCut seed project not found: {seed}")
    out = copy_project(seed, Path(out_dir or seed.parent) / name, name)
    d = load(out)
    if not d.get("tracks") and ratio:
        set_canvas(d, ratio)
    caps = rechunk(parse_srt(srt_text), style.get("max_words"))
    if not caps:
        shutil.rmtree(out)
        raise ValueError("No captions found in the SRT.")
    n = add_captions(d, caps, style)
    save(out, d)
    return out, n


# ------------------------------------------------------------------ cli
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("captions")
    c.add_argument("--project", help="CapCut project folder to copy (default: project 1122; yours stays untouched)")
    c.add_argument("--ratio", default="9:16", help="canvas for an empty seed: 9:16, 16:9, 1:1, 4:5")
    c.add_argument("--srt", required=True)
    c.add_argument("--style", help="style.json (default: white text, black outline, pop-in)")
    c.add_argument("--name", required=True, help="name of the new CapCut project")
    s = sub.add_parser("style")
    s.add_argument("--video-folder", required=True)
    s.add_argument("--kind")
    s.add_argument("--contains")
    s.add_argument("--out", default="style.json")
    a = ap.parse_args()
    if a.cmd == "captions":
        style = dict(DEFAULT_STYLE, **(json.loads(Path(a.style).read_text(encoding="utf-8")) if a.style else {}))
        out, n = make_caption_project(a.project, Path(a.srt).read_text(encoding="utf-8-sig"), style, a.name, ratio=a.ratio)
        print(f"{n} captions -> {out}\nClose and reopen CapCut to see '{a.name}'.")
    else:
        st = style_from_deep(a.video_folder, a.kind, a.contains)
        Path(a.out).write_text(json.dumps(st, indent=1), encoding="utf-8")
        print(json.dumps(st, indent=1))


if __name__ == "__main__":
    sys.exit(main())
