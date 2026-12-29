"""Shtudio Sort: sort your Deadlock clips into one folder per hero, by the portrait highlighted in the top bar.

    python clipsort.py                     sort the clips folder you set last time (asks the first time)
    python clipsort.py "D:\\Medal\\Clips"    sort this folder (remembered for next time)
    python clipsort.py --dry-run           only show what would happen
    python clipsort.py --calibrate         mark the top bar again (after changing resolution or HUD size)
    python clipsort.py --undo              remove every hero folder link this made (your clips aren't touched)

How it works
  * Each clip is read at 15 %, 50 % and 85 % (two more frames if those disagree). In each frame the top bar's
    portraits are cut out (where you marked them once with calibrate.py), the highlighted one (yours) is found,
    and it's compared with the looks it knows: the hero icons from the Deadlock wiki (the same ones Studio's
    Assets ▸ Deadlock icons uses) plus every look you've taught it.
  * Your clips are never moved or copied. Each hero folder gets a *hard link* to the clip: it shows up like a
    normal file, takes no extra space, and Medal keeps its library as it was. (On another drive it copies instead.)
  * A look it doesn't know (a mod skin, a new hero) goes into "_New look 1", "_New look 2"... with a look.png
    showing the portrait. Rename that folder ("Haze (maid skin)") and it learns: next time that look goes there.
  * A clip in the wrong folder: drag it to the right one. Next run learns from that too.
  * Deleted a link? It stays deleted (it won't be put back).

Everything it knows lives in <hero folders>/.shtudio-sort/ (looks you taught it, the clip list, the cache)."""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "studio"))  # (Studio's kitfetch + common: the same icons, the same safe imread)
try:
    import kitfetch
    from common import imread, imwrite
except ImportError:  # (run on its own: plain OpenCV)
    kitfetch = None
    imread = lambda p, f=1: cv2.imdecode(np.fromfile(str(p), np.uint8), f)  # noqa: E731
    imwrite = lambda p, im, params=(): cv2.imencode(Path(p).suffix, im, list(params))[1].tofile(str(p)) or True  # noqa: E731

VIDEO = {".mp4", ".mkv", ".mov", ".webm", ".avi"}
SETTINGS = Path.home() / ".shtudio-sort.json"
LIBRARY = Path.home() / "Downloads" / "VidGrab"  # (Shtudio's library: the icons are in <library>/.vidgrab-kit/heroes)
META = ".shtudio-sort"
FRACS = (0.15, 0.5, 0.85)
MORE = (0.3, 0.7)
SURE = 0.30     # a look closer than this is that hero
GROUP = 0.24    # unknown portraits closer than this to each other are the same new look
NO_HUD = "_No top bar found"
UNSURE = "_Check these"


# ---------------------------------------------------------------- settings / calibration
def load_settings():
    try:
        return json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_settings(s):
    tmp = SETTINGS.with_name(SETTINGS.name + ".part")
    tmp.write_text(json.dumps(s, indent=1), encoding="utf-8")
    tmp.replace(SETTINGS)


def slot_boxes(cal, w, h):
    """The portrait boxes in pixels [(x0, y0, x1, y1)] from the calibration (rows as fractions of the frame)."""
    out = []
    for row in cal["rows"]:
        x0, y0, x1, y1 = row["box"]
        n = int(row["count"])
        cw = (x1 - x0) / n
        for i in range(n):
            out.append((int(round((x0 + i * cw) * w)), int(round(y0 * h)), int(round((x0 + (i + 1) * cw) * w)), int(round(y1 * h))))
    return out


def ring_and_inner(crop):
    """(outer ring pixels, inner picture) of a portrait crop: the ring is where the highlight shows."""
    h, w = crop.shape[:2]
    m = max(2, int(min(h, w) * 0.14))
    mask = np.ones((h, w), bool)
    mask[m:h - m, m:w - m] = False
    return crop[mask], crop[m:h - m, m:w - m]


def ring_color(crop):
    ring, _ = ring_and_inner(crop)
    lab = cv2.cvtColor(ring.reshape(-1, 1, 3), cv2.COLOR_BGR2LAB).reshape(-1, 3).astype(np.float32)
    return np.median(lab, 0)


def find_mine(frame, cal):
    """The highlighted portrait in this frame -> (crop, how clear 0..1) or (None, 0) when there's no clear one
    (no top bar: menus, death screen, a replay, another game)."""
    h, w = frame.shape[:2]
    crops = [frame[y0:y1, x0:x1] for x0, y0, x1, y1 in slot_boxes(cal, w, h)]
    crops = [c for c in crops if c.size and min(c.shape[:2]) >= 8]
    if len(crops) < 2:
        return None, 0.0
    rings = np.array([ring_color(c) for c in crops])
    if cal.get("hl") is not None:  # (marked in calibrate: the highlight's colour vs a plain portrait's)
        hl, base = np.array(cal["hl"], np.float32), np.array(cal["base"], np.float32)
        score = np.linalg.norm(rings - base, axis=1) - np.linalg.norm(rings - hl, axis=1)
    else:  # (not marked: the ring that stands out most from the rest)
        med = np.median(rings, 0)
        score = np.linalg.norm(rings - med, axis=1)
    order = np.argsort(score)[::-1]
    best, second = score[order[0]], score[order[1]]
    spread = np.linalg.norm(np.array(cal.get("hl", rings.max(0))) - np.array(cal.get("base", rings.min(0)))) or 1.0
    clear = float(np.clip((best - max(second, 0)) / spread, 0, 1))
    if best <= 0 or clear < 0.25:
        return None, clear
    return crops[order[0]], clear


# ---------------------------------------------------------------- what a portrait looks like
def _square(img):
    """An icon as a BGR picture on a dark background (wiki icons are round with see-through corners)."""
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    if img.shape[2] == 4:
        a = img[:, :, 3:4].astype(np.float32) / 255
        img = (img[:, :, :3].astype(np.float32) * a + 25 * (1 - a)).astype(np.uint8)
    return img


def features(img):
    """(colour histogram, normalised shape picture) of a portrait, inner part only (no highlight ring)."""
    img = _square(img)
    _, inner = ring_and_inner(img) if min(img.shape[:2]) >= 16 else (None, img)
    c = cv2.resize(inner, (28, 28), interpolation=cv2.INTER_AREA)
    c = c[3:25, 3:25]  # (round portraits: the middle carries the face)
    hsv = cv2.cvtColor(c, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1], None, [18, 6], [0, 180, 0, 256])
    cv2.normalize(hist, hist, 1, 0, cv2.NORM_L1)
    g = cv2.cvtColor(c, cv2.COLOR_BGR2GRAY).astype(np.float32)
    g = (g - g.mean()) / (g.std() + 1e-3)
    return hist.astype(np.float32), g.ravel()


def distance(a, b):
    """0 = same look, 1 = nothing alike."""
    hist = cv2.compareHist(a[0], b[0], cv2.HISTCMP_BHATTACHARYYA)
    ncc = float((a[1] * b[1]).mean())
    return 0.5 * hist + 0.5 * (1 - ncc) / 2


class Looks:
    """Every look it knows: name -> [features]. From the wiki icons and from what you taught it."""

    def __init__(self, out, library=LIBRARY):
        self.dir = Path(out) / META / "looks"
        self.known = {}
        icons = Path(library) / ".vidgrab-kit" / "heroes"
        for f in sorted(icons.glob("*.png")) if icons.is_dir() else []:
            name = hero_name(f.stem)
            if name:
                im = imread(f, cv2.IMREAD_UNCHANGED)
                if im is not None:
                    self.known.setdefault(name, []).append(features(im))
        for d in sorted(self.dir.glob("*")) if self.dir.is_dir() else []:
            for f in d.glob("*.png"):
                im = imread(f)
                if im is not None:
                    self.known.setdefault(d.name, []).append(features(im))

    def teach(self, name, crop_png):
        """Remember this portrait (a file in the cache) as `name`."""
        if not crop_png.is_file():
            return
        d = self.dir / safe_folder(name)
        d.mkdir(parents=True, exist_ok=True)
        dst = d / crop_png.name
        if not dst.exists():
            shutil.copyfile(crop_png, dst)
            im = imread(dst)
            if im is not None:
                self.known.setdefault(d.name, []).append(features(im))

    def best(self, f):
        """(name, distance) of the closest look, or (None, 1)."""
        best = (None, 1.0)
        for name, fs in self.known.items():
            d = min(distance(f, g) for g in fs)
            if d < best[1]:
                best = (name, d)
        return best


def hero_name(stem):
    """'Haze MM' / 'Minimap Haze' / 'Haze_icon' -> 'Haze'; map icons (not heroes) -> None."""
    s = re.sub(r"(?i)\b(minimap|mm|icon|small|hero|png)\b", " ", stem.replace("_", " "))
    s = re.sub(r"\s+", " ", s).strip()
    if not s or re.search(r"(?i)\b(map|objective|walker|patron|shrine|urn|crate|statue|zipline|vent|rejuv|midboss|guardian|troop|base)\b", s):
        return None
    return s.title() if s.islower() else s


def safe_folder(name):
    return re.sub(r'[<>:"/\\|?*]', "", name).strip(" .")[:60] or "Unnamed"


# ---------------------------------------------------------------- reading clips
def read_frames(path, fracs):
    """{frac: BGR frame} (OpenCV first; ffmpeg for files OpenCV can't open, like non-English names on Windows)."""
    out = {}
    cap = cv2.VideoCapture(str(path))
    n = cap.get(cv2.CAP_PROP_FRAME_COUNT) if cap.isOpened() else 0
    if n > 0:
        for f in fracs:
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(n * f))
            ok, fr = cap.read()
            if ok and fr is not None:
                out[f] = fr
    cap.release()
    if len(out) < len(fracs) and shutil.which("ffmpeg"):
        dur = _duration(path)
        for f in fracs:
            if f in out or not dur:
                continue
            p = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{dur * f:.2f}", "-i", str(path), "-frames:v", "1",
                                "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True, timeout=60)
            if p.stdout:
                im = cv2.imdecode(np.frombuffer(p.stdout, np.uint8), 1)
                if im is not None:
                    out[f] = im
    return out


def _duration(path):
    if not shutil.which("ffprobe"):
        return 0
    p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True, timeout=30)
    try:
        return float(p.stdout.strip())
    except ValueError:
        return 0


def clip_key(path):
    st = path.stat()
    return hashlib.sha1(f"{path.name}|{st.st_size}|{int(st.st_mtime)}".encode()).hexdigest()[:16]


def read_clip(path, cal, cache_dir):
    """Cut out your portrait from 3 (or 5) frames -> list of portrait files in the cache."""
    key = clip_key(path)
    got = []
    for fracs in (FRACS, MORE):
        for f, fr in read_frames(path, fracs).items():
            crop, clear = find_mine(fr, cal)
            if crop is not None:
                p = cache_dir / f"{key}-{int(f * 100):02d}.png"
                imwrite(p, crop)
                got.append(str(p))
        if len(got) >= 2:
            break
    return got


# ---------------------------------------------------------------- deciding
def decide(crops, looks):
    """(folder name or None, distance, sure?) from a clip's portraits: each frame votes for its closest look."""
    votes = {}
    for c in crops:
        im = imread(c)
        if im is None:
            continue
        name, d = looks.best(features(im))
        if name and d < SURE:
            votes.setdefault(name, []).append(d)
    if not votes:
        return None, 1.0, False
    name = max(votes, key=lambda k: (len(votes[k]), -min(votes[k])))
    sure = len(votes[name]) >= max(1, (len(crops) + 1) // 2) and len(votes) == 1
    return name, min(votes[name]), sure


def group_new(items, start=1, existing=()):
    """Clips nobody knows -> {"_New look N": [clip records]}, grouping portraits that look alike."""
    groups = []  # [(features of the first portrait, folder, [records])]
    for folder, f in existing:
        groups.append((f, folder, []))
    n = start
    for rec in items:
        im = imread(rec["crops"][len(rec["crops"]) // 2])
        f = features(im)
        best = min(groups, key=lambda g: distance(f, g[0]), default=None)
        if best is not None and distance(f, best[0]) < GROUP:
            best[2].append(rec)
        else:
            groups.append((f, f"_New look {n}", [rec]))
            n += 1
    return {folder: recs for _, folder, recs in groups if recs}


# ---------------------------------------------------------------- placing
def place(src, folder_dir, dry=False):
    """A hard link to src in folder_dir (a copy if it's another drive). -> (path, how)"""
    dst = folder_dir / src.name
    if dst.exists():
        return dst, "there"
    if dry:
        return dst, "would link"
    folder_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.link(src, dst)
        return dst, "link"
    except OSError:
        shutil.copy2(src, dst)
        return dst, "copy"


def same_file(a, b):
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def find_in(out, name, size):
    """Where a clip's link is now (you may have moved it to another hero folder) -> Path or None."""
    for d in out.iterdir():
        if d.is_dir() and d.name != META:
            p = d / name
            if p.is_file() and p.stat().st_size == size:
                return p
    return None


# ---------------------------------------------------------------- the run
def run(clips_dir, out, cal, library=LIBRARY, dry=False, log=print, workers=3):
    clips_dir, out = Path(clips_dir), Path(out)
    meta = out / META
    cache = meta / "portraits"
    cache.mkdir(parents=True, exist_ok=True)
    db_file = meta / "clips.json"
    try:
        db = json.loads(db_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        db = {}
    if not any(d.is_dir() and d.name != META for d in out.iterdir()):
        db = {}  # (no hero folders at all: start fresh rather than treat every clip as deleted)
    looks = Looks(out, library)
    if not looks.known:
        log("No hero icons yet: every hero starts as a \"_New look\" folder. Rename those folders and it learns them.")

    # 1) learn from what you changed since last time (renamed a folder, moved a clip, deleted a link)
    taught = 0
    for key, rec in db.items():
        if rec.get("removed") or not rec.get("folder"):
            continue
        now = find_in(out, rec["name"], rec["size"]) if out.is_dir() else None
        if now is None:
            rec["removed"] = True  # (you deleted it: leave it gone)
            continue
        if now.parent.name != rec["folder"]:
            rec["folder"], rec["by"] = now.parent.name, "you"
        if rec.get("by") == "you" and not rec["folder"].startswith("_") and not rec.get("taught"):
            for c in rec["crops"]:
                looks.teach(rec["folder"], Path(c))
            rec["taught"] = True
            taught += 1
    if taught:
        log(f"Learned from {taught} clip{'s' * (taught != 1)} you renamed or moved.")

    # 2) read the new clips
    todo = []
    for p in sorted(clips_dir.rglob("*")):
        if p.suffix.lower() in VIDEO and p.is_file() and out not in p.parents:
            key = clip_key(p)
            if key not in db:
                todo.append((key, p))
    log(f"{len(todo)} new clip{'s' * (len(todo) != 1)} to read ({len(db)} done before).")
    t0 = time.time()
    with ThreadPoolExecutor(workers) as ex:
        for i, ((key, p), crops) in enumerate(zip(todo, ex.map(lambda kp: read_clip(kp[1], cal, cache), todo))):
            db[key] = {"src": str(p), "name": p.name, "size": p.stat().st_size, "crops": crops}
            if (i + 1) % 10 == 0 or i + 1 == len(todo):
                log(f"  read {i + 1}/{len(todo)} ({time.time() - t0:.0f} s)")

    # 3) decide: known look -> its folder, unknown -> grouped new looks, no top bar -> its own folder
    new = [k for k, _ in todo]
    unknown, counts = [], {}
    for key in new:
        rec = db[key]
        if not rec["crops"]:
            rec["folder"] = NO_HUD
        else:
            name, d, sure = decide(rec["crops"], looks)
            if name is None:
                unknown.append(rec)
                continue
            rec["folder"], rec["dist"] = (name if sure else UNSURE), round(d, 3)
            rec["guess"] = name
        rec["by"] = "sort"
    if unknown:
        old_new = []  # (existing "_New look" folders keep collecting the same look)
        for d in sorted(out.glob("_New look *")) if out.is_dir() else []:
            lp = d / "look.png"
            if lp.is_file():
                old_new.append((d.name, features(imread(lp))))
        nums = [int(m.group(1)) for d in out.glob("_New look *") if (m := re.search(r"(\d+)$", d.name))] if out.is_dir() else []
        for folder, recs in group_new(unknown, max(nums, default=0) + 1, old_new).items():
            for rec in recs:
                rec["folder"], rec["by"] = folder, "sort"
            if not dry:
                (out / folder).mkdir(parents=True, exist_ok=True)
                lp = out / folder / "look.png"
                if not lp.exists():
                    im = imread(recs[0]["crops"][len(recs[0]["crops"]) // 2])
                    imwrite(lp, cv2.resize(im, (128, 128 * im.shape[0] // max(1, im.shape[1])), interpolation=cv2.INTER_CUBIC))

    # 4) put the links in
    for key in new:
        rec = db[key]
        dst, how = place(Path(rec["src"]), out / safe_folder(rec["folder"]), dry)
        rec["how"] = how
        counts[rec["folder"]] = counts.get(rec["folder"], 0) + 1
    if not dry:
        tmp = db_file.with_name("clips.json.part")
        tmp.write_text(json.dumps(db, indent=0), encoding="utf-8")
        tmp.replace(db_file)
        write_report(out, db)
    for folder in sorted(counts, key=lambda f: (f.startswith("_"), f.lower())):
        log(f"  {folder}: {counts[folder]}")
    return counts


def undo(out, log=print):
    """Remove the links this made. Only files that are the same file as a clip it read (or a copy it made)."""
    out = Path(out)
    db_file = out / META / "clips.json"
    try:
        db = json.loads(db_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return log("Nothing to undo here.")
    gone = 0
    for rec in db.values():
        now = find_in(out, rec["name"], rec["size"])
        if now and (same_file(now, rec["src"]) or rec.get("how") == "copy") and Path(rec["src"]).is_file():
            now.unlink()
            gone += 1
    for d in out.iterdir():
        if d.is_dir() and d.name != META:
            look = d / "look.png"
            if look.is_file() and len(list(d.iterdir())) == 1:
                look.unlink()
            try:
                d.rmdir()
            except OSError:
                pass
    db_file.unlink()
    log(f"Removed {gone} links. Your clips are where they were; the looks you taught it are kept.")


def write_report(out, db):
    """report.html: every folder with the portraits it saw, so you can check the sorting at a glance."""
    import base64
    from html import escape
    by = {}
    for rec in db.values():
        if not rec.get("removed") and rec.get("folder"):
            by.setdefault(rec["folder"], []).append(rec)
    rows = []
    for folder in sorted(by, key=lambda f: (f.startswith("_"), f.lower())):
        cells = []
        for rec in by[folder][:60]:
            img = ""
            if rec["crops"] and Path(rec["crops"][0]).is_file():
                img = f'<img src="data:image/png;base64,{base64.b64encode(Path(rec["crops"][0]).read_bytes()).decode()}">'
            note = f' · looks like {escape(rec["guess"])}?' if folder == UNSURE and rec.get("guess") else ""
            cells.append(f'<div class="c">{img}<span>{escape(rec["name"])}{note}</span></div>')
        more = f'<p class="m">and {len(by[folder]) - 60} more</p>' if len(by[folder]) > 60 else ""
        rows.append(f"<h2>{escape(folder)} <small>{len(by[folder])}</small></h2><div class=g>{''.join(cells)}</div>{more}")
    html = f"""<!doctype html><meta charset=utf-8><title>Shtudio Sort</title><style>
body{{background:#0a0b0a;color:#e6e6e6;font:14px system-ui;margin:24px}}h1{{color:#34c172}}h2{{margin:28px 0 8px}}
small{{color:#a3a3a3;font-weight:400}}.g{{display:flex;flex-wrap:wrap;gap:8px}}.c{{background:#1b1c1b;border:1px solid #3a3c3a;
border-radius:6px;padding:6px;width:120px}}.c img{{width:56px;height:56px;object-fit:cover;display:block;margin-bottom:4px}}
.c span{{font-size:11px;color:#a3a3a3;word-break:break-all}}p{{color:#a3a3a3}}</style>
<h1>Shtudio Sort</h1><p>Folders starting with _ need you: rename a <b>_New look</b> folder to the hero (or skin) and it learns it.
Drag a clip that's in the wrong folder to the right one. Then run Sort again.</p>{''.join(rows)}"""
    (out / "report.html").write_text(html, encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description="Sort Deadlock clips into hero folders")
    ap.add_argument("clips", nargs="?", help="your clips folder (Medal's); remembered")
    ap.add_argument("-o", "--out", help="where the hero folders go (default: 'Clips by hero' next to the clips folder)")
    ap.add_argument("--library", default=str(LIBRARY), help="Shtudio library (for the hero icons)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--undo", action="store_true")
    ap.add_argument("--calibrate", action="store_true", help="mark the top bar again (new resolution / HUD size)")
    ap.add_argument("--no-icons", action="store_true", help="don't download the hero icons")
    a = ap.parse_args()
    s = load_settings()
    clips = Path(a.clips or s.get("clips") or input("Your clips folder (drag it here, then Enter): ").strip().strip('"'))
    if not clips.is_dir():
        sys.exit(f"Can't find the folder {clips}")
    out = Path(a.out or s.get("out", {}).get(str(clips)) or clips.parent / "Clips by hero")
    s["clips"] = str(clips)
    s.setdefault("out", {})[str(clips)] = str(out)
    save_settings(s)
    if a.undo:
        return undo(out)
    cal = s.get("calibration")
    if not cal or a.calibrate:
        print("Mark the top bar once (a window opens)...")
        import calibrate
        calibrate.main(start=clips)
        cal = load_settings().get("calibration")
        if not cal:
            sys.exit("Not marked yet: run Sort clips again when you're ready.")
    icons = Path(a.library) / ".vidgrab-kit" / "heroes"
    if not a.no_icons and kitfetch and not (icons.is_dir() and any(icons.glob("*.png"))):
        print("Downloading the hero icons from the Deadlock wiki (once, a few seconds)...")
        try:
            kitfetch.fetch(a.library, sets=["heroes"])
        except Exception as exc:  # noqa: BLE001 - it works without them, it just learns from you instead
            print(f"  couldn't ({exc}); carrying on: name the new-look folders and it learns.")
    print(f"Sorting {clips}\n     -> {out}")
    run(clips, out, cal, a.library, a.dry_run)
    if not a.dry_run:
        print(f"Done. Check {out / 'report.html'}")
        if os.name == "nt":
            os.startfile(out)  # noqa: S606 - opens the folder in Explorer


if __name__ == "__main__":
    main()
