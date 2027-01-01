"""Deadlock icons for the Studio, fetched on your PC from the community wiki (deadlock.wiki).

Nothing from the game is shipped with the Studio: this downloads the wiki's hero, item, ability and rank icons into
your library folder (<library>/.vidgrab-kit/<set>/<Name>.png) for your own videos. Files you already have are
skipped, so running it again only picks up new heroes / items."""
import http.client
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

WIKI = "https://deadlock.wiki/api.php"
KIT_DIR = ".vidgrab-kit"
SETS = {  # folder -> the wiki's file category
    "heroes": "Minimap icons",        # round hero icons (and a few map icons)
    "hero cards": "Hero card images",
    "items": "Item icons",
    "abilities": "Ability icons",
    "ranks": "Rank badges",
}
# The ranks since July 30, 2026, lowest first. The category also holds the old badges and names (Alchemist, Arcanist,
# Archon…) as "Rank X Badge.png": only the .webp ones are in the game now.
RANKS = ["Initiate", "Seeker", "Acolyte", "Sentinel", "Mystic", "Ritualist", "Emissary", "Oracle", "Phantom", "Ascendant", "Eternus"]
RANK_FILES = {f"Rank {n} Badge.webp": f"{i:02d} {n}.png" for i, n in enumerate(RANKS, 1)}  # (numbered: they list in order)
UA = "Shtudio/1.0 (personal video editing; icon fetch)"
MAX_BYTES = 4 * 1024 * 1024  # an icon bigger than this is skipped


def _get(url, timeout=30, tries=4):
    """The body of url. A body cut off mid-way (dropped connection) is an error, not a smaller file; "too many
    requests" waits and tries again."""
    for attempt in range(tries):
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = r.read(MAX_BYTES + 1)
                want = r.headers.get("Content-Length")
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 503) and attempt < tries - 1:
                wait = exc.headers.get("Retry-After", "")
                time.sleep(min(30.0, float(wait)) if wait.replace(".", "", 1).isdigit() else 2.0 * (attempt + 1))
                continue
            raise
        except http.client.HTTPException as exc:  # (cut off part-way when the wiki sends it in chunks: no length to check)
            raise OSError(f"download cut off ({exc!r})") from exc
        if want and want.isdigit() and len(data) < int(want) and len(data) <= MAX_BYTES:
            raise OSError(f"download cut off ({len(data)} of {want} bytes)")
        return data
    raise OSError("the wiki kept saying it's busy")


def list_files(category, wiki=WIKI):
    """[(name, url)] of the image files in a wiki category (follows the API's paging)."""
    out, cont = [], {}
    while True:
        q = {"action": "query", "generator": "categorymembers", "gcmtitle": f"Category:{category}", "gcmtype": "file",
             "gcmlimit": "200", "prop": "imageinfo", "iiprop": "url|mime", "format": "json", **cont}
        d = json.loads(_get(f"{wiki}?{urllib.parse.urlencode(q)}"))
        if "error" in d:
            raise ValueError(f"the wiki said: {(d['error'] or {}).get('info') or d['error']}")
        for p in (d.get("query") or {}).get("pages", {}).values():
            info = (p.get("imageinfo") or [{}])[0]
            if info.get("url") and str(info.get("mime", "")).startswith("image/"):
                out.append((p["title"].split(":", 1)[-1], info["url"]))
        if "continue" not in d:
            return sorted(out)
        cont = dict(d["continue"])  # (MediaWiki: send the whole "continue" object back, as given)


def safe_name(name):
    stem = re.sub(r"[^\w .()'-]", "", Path(name).stem).strip()[:60] or "icon"
    ext = Path(name).suffix.lower() if Path(name).suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") else ".png"
    return stem + ext


def _png(data):
    """The same picture as a PNG, see-through parts kept (the wiki has the rank badges as WebP, CapCut wants PNG)."""
    import cv2
    import numpy as np
    im = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    if im is None:
        raise ValueError("not a picture")
    return cv2.imencode(".png", im)[1].tobytes()


def fetch(library, sets=None, wiki=WIKI, on_progress=None, pause=0.05):
    """Download the icon sets into the library. -> {"new": n, "have": n, "failed": n}"""
    root = Path(library) / KIT_DIR
    plan = []
    for folder in sets or SETS:
        files = list_files(SETS[folder], wiki)
        if folder == "ranks":
            files = [(RANK_FILES[n], u) for n, u in files if n in RANK_FILES]
        plan += [(folder, n, u) for n, u in files]
    new = have = failed = 0
    for i, (folder, name, url) in enumerate(plan):
        d = root / folder
        d.mkdir(parents=True, exist_ok=True)
        f = d / safe_name(name)
        if f.is_file() and f.stat().st_size > 0:
            have += 1
        else:
            try:
                data = _get(url)
                if len(data) > MAX_BYTES:
                    raise ValueError("too big")
                if folder == "ranks":
                    data = _png(data)
                part = f.with_name(f.name + ".part")
                part.write_bytes(data)
                part.replace(f)  # (only a complete download gets the real name)
                new += 1
                time.sleep(pause)  # (gentle on the wiki)
            except (OSError, ValueError):
                failed += 1
        if on_progress and i % 10 == 0:
            on_progress((i + 1) / len(plan))
    (root / "about.txt").write_text("Icons from the Deadlock community wiki (deadlock.wiki), downloaded by "
                                    "Shtudio for personal use. Deadlock and its art belong to Valve.\n", encoding="utf-8")
    return {"new": new, "have": have, "failed": failed}


def listing(library):
    """What's downloaded: {set: [file names]} (empty if nothing yet)."""
    root = Path(library) / KIT_DIR
    return {s: sorted(p.name for p in (root / s).glob("*") if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"))
            for s in SETS if (root / s).is_dir()}


def icon_path(library, folder, name):
    """The downloaded icon's file, or None (only inside the kit folder)."""
    if folder not in SETS:
        return None
    root = (Path(library) / KIT_DIR / folder).resolve()
    f = (root / name).resolve()
    return f if f.parent == root and f.is_file() else None
