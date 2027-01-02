"""The sound library: sound effects and music beds in folders you choose, indexed once (length + a small waveform)
and then searched instantly by name, pack, tag and favourite. Freesound.org search downloads a sound's preview
with its licence, so the credits a CC-BY sound needs can be copied into a video description.

Everything is kept in <library>/Sounds/.sounds.json; the sound files themselves are never changed or moved."""
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import wave
import zipfile
from concurrent.futures import ThreadPoolExecutor
from array import array
from pathlib import Path

AUDIO_EXT = {".wav", ".mp3", ".ogg", ".flac", ".m4a", ".aac", ".opus", ".aif", ".aiff", ".wma"}
SOUNDS_DIR = "Sounds"
DB_NAME = ".sounds.json"
THUMB = 48  # waveform points in the list (the big waveform is fetched when a sound is picked)
FREESOUND = "https://freesound.org/apiv2"
MAX_SOUND_MB = 200  # bigger "sounds" are long recordings: skipped
_lock = threading.RLock()       # guards the db dicts (the scan thread adds to them while requests read them)
_scan_lock = threading.Lock()   # one scan at a time


def safe_name(name, limit=80):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", str(name)).strip(" .")
    return name[:limit] or "sound"


class Library:
    """One library: its own folder (<library>/Sounds) plus any folders you add (Splice, downloaded packs...)."""

    def __init__(self, library):
        self.root = Path(library) / SOUNDS_DIR
        self.root.mkdir(parents=True, exist_ok=True)
        self.db_file = self.root / DB_NAME
        self.db = self._load()
        # (an upload or Freesound download cut off when the app was closed mid-way)
        for f in [*self.root.glob("tmp*.part"), *(self.root / "Freesound").glob("*.part")]:
            try:
                f.unlink(missing_ok=True)
            except OSError:  # (another copy of the app still writing it)
                pass

    # ---- storage
    def _load(self):
        try:
            d = json.loads(self.db_file.read_text("utf-8"))
        except (OSError, ValueError):
            d = {}
        if not isinstance(d, dict):  # (a damaged file that still reads as JSON)
            d = {}
        for k, kind in (("folders", list), ("files", dict), ("tags", dict), ("fav", list), ("info", dict), ("settings", dict)):
            if not isinstance(d.get(k, kind()), kind):
                d.pop(k)
        d.setdefault("folders", [])
        d.setdefault("files", {})  # key -> {dur, peaks, mtime, size, folder, rel}
        d.setdefault("tags", {})  # key -> [tags]
        d.setdefault("fav", [])
        d.setdefault("info", {})  # key -> {source, url, license, author}  (sounds from Freesound)
        d.setdefault("settings", {})
        return d

    def save(self):
        with _lock:
            tmp = self.db_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.db, separators=(",", ":")), "utf-8")
            for attempt in range(20):  # (Windows: antivirus or a backup tool can hold the file for a moment)
                try:
                    os.replace(tmp, self.db_file)
                    return
                except PermissionError:
                    if attempt == 19:
                        raise
                    time.sleep(0.05)

    def folders(self):
        """Every folder that is searched: the library's own first."""
        return [str(self.root)] + [f for f in self.db["folders"] if Path(f).is_dir()]

    def add_folder(self, path):
        try:
            p = Path(path).expanduser()
            ok = bool(path) and p.is_dir()
            p = str(p.resolve()) if ok else ""
        except (OSError, ValueError, RuntimeError):
            ok = False
        if not ok:
            raise ValueError(f"No folder at {str(path)[:200]}: paste the path from Explorer's address bar.")
        with _lock:
            if p == str(self.root.resolve()) or p in self.db["folders"]:
                return self.folders()
            self.db["folders"].append(p)
        self.save()
        return self.folders()

    def remove_folder(self, path):
        with _lock:
            self.db["folders"] = [f for f in self.db["folders"] if f != path]
            for k in [k for k, v in self.db["files"].items() if v["folder"] == path]:
                self.db["files"].pop(k, None)
        self.save()
        return self.folders()

    # ---- scanning
    def file_of(self, key):
        v = self.db["files"].get(key)
        if not v:
            return None
        f = Path(v["folder"]) / v["rel"]
        return f if f.is_file() and v["folder"] in self.folders() else None

    def scan(self, on_progress=None):
        """Index new or changed sound files (length + small waveform); forget ones that are gone. Quick when
        nothing changed: only the file list and sizes are read. One scan at a time (a second call waits)."""
        with _scan_lock:
            return self._scan(on_progress)

    def _scan(self, on_progress):
        have_ff = bool(shutil.which("ffmpeg"))
        seen, todo = set(), []
        for folder in self.folders():
            base = Path(folder)
            for dirpath, dirnames, files in os.walk(base):
                dirnames[:] = [d for d in dirnames if not d.startswith(".")]
                for name in files:
                    f = Path(dirpath) / name
                    if f.suffix.lower() not in AUDIO_EXT or name.startswith("."):
                        continue
                    try:
                        st = f.stat()
                    except OSError:
                        continue
                    if st.st_size > MAX_SOUND_MB << 20 or st.st_size == 0:
                        continue
                    rel = f.relative_to(base).as_posix()
                    key = f"{len(folder)}:{folder}|{rel}"  # unique, and stable across scans
                    seen.add(key)
                    old = self.db["files"].get(key)
                    if (not old or old["mtime"] != int(st.st_mtime) or old["size"] != st.st_size
                            or (have_ff and not old.get("ff", True))):  # (read before ffmpeg was installed: read again)
                        todo.append((key, folder, rel, f, st))
        with _lock:
            for k in [k for k in self.db["files"] if k not in seen]:
                self.db["files"].pop(k)
        # .wav files are read in Python (quick); other kinds start one ffmpeg each, so a few run side by side
        with ThreadPoolExecutor(max_workers=max(1, min(4, os.cpu_count() or 2))) as pool:
            for i, ((key, folder, rel, f, st), pk) in enumerate(zip(todo, pool.map(lambda t: peaks(t[3], THUMB_RATE), todo))):
                dur = len(pk) / THUMB_RATE if pk else 0.0
                with _lock:
                    self.db["files"][key] = {"folder": folder, "rel": rel, "mtime": int(st.st_mtime), "size": st.st_size,
                                             "dur": round(dur, 2), "peaks": thumb(pk), "added": int(time.time()),
                                             "ff": have_ff or bool(pk)}
                if on_progress:
                    on_progress(i + 1, len(todo))
                if i % 500 == 499:  # (saved now and then, so a closed app keeps most of a long first scan)
                    self.save()
        self.save()
        return {"new": len(todo), "total": len(self.db["files"])}

    # ---- listing + search
    def item(self, key, favs=None):
        v = self.db["files"][key]
        rel = v["rel"]
        name = rel.rsplit("/", 1)[-1]
        stem, dot, ext = name.rpartition(".")
        return {"key": key, "name": stem if dot else name, "ext": ext.lower() if dot else "", "pack": _pack(v), "dur": v["dur"],
                "peaks": v["peaks"], "tags": self.db["tags"].get(key, []),
                "fav": key in (favs if favs is not None else set(self.db["fav"])),
                "added": v.get("added", 0), "info": self.db["info"].get(key)}

    def _files(self):
        """A copy of the index to read from (the scan thread may be adding to it)."""
        with _lock:
            return list(self.db["files"].items())

    def search(self, q="", pack=None, tag=None, fav=False, max_dur=None, sort="name", limit=500):
        """Every word of q has to appear in the name, pack, folder path or tags (any order, any case; - and _ count
        as spaces, in the sound's name and in what you type)."""
        words = _norm(q).split()
        with _lock:
            favs, tags = set(self.db["fav"]), dict(self.db["tags"])
        hits = []
        for key, v in self._files():  # (only what's needed to filter + sort: the full rows are made for the shown ones)
            if fav and key not in favs:
                continue
            if max_dur and v["dur"] > max_dur:
                continue
            pk = _pack(v)
            if pack and pk != pack:
                continue
            tg = tags.get(key, ())
            if tag and tag not in tg:
                continue
            if words:
                hay = _norm(f"{pk} {v['rel']} {' '.join(tg)}")
                if not all(w in hay for w in words):
                    continue
            hits.append((key, v))
        keyf = {"length": lambda h: h[1]["dur"], "new": lambda h: -h[1].get("added", 0)}.get(
            sort, lambda h: _stem(h[1]["rel"]).lower())
        hits.sort(key=keyf)
        with _lock:
            out = [self.item(k, favs) for k, _ in hits[:limit] if k in self.db["files"]]
        return {"sounds": out, "count": len(hits)}

    def overview(self):
        """Packs and tags with how many sounds each has (the side bar)."""
        packs, tags = {}, {}
        files = self._files()
        with _lock:
            tag_map, favs = dict(self.db["tags"]), set(self.db["fav"])
        for key, v in files:
            pk = _pack(v)
            packs[pk] = packs.get(pk, 0) + 1
            for t in tag_map.get(key, ()):
                tags[t] = tags.get(t, 0) + 1
        keys = {k for k, _ in files}
        return {"packs": dict(sorted(packs.items(), key=lambda p: p[0].lower())),
                "tags": dict(sorted(tags.items())), "total": len(files),
                "favs": len(favs & keys),
                "folders": self.folders(), "freesound": bool(self.db["settings"].get("freesound_key")),
                "ffmpeg": _have_ffmpeg()}

    # ---- favourites + tags (under the lock: two windows of the app can change them at the same moment)
    def set_fav(self, key, on):
        with _lock:
            favs = [k for k in self.db["fav"] if k != key]
            if on and key in self.db["files"]:
                favs.append(key)
            self.db["fav"] = favs
        self.save()

    def set_tags(self, key, tags=None, add=(), remove=()):
        """Replace a sound's tags (tags=[...]), or add / remove some: adding and removing work on the tags it has now,
        so a second window showing older tags doesn't undo the first window's."""
        tidy = lambda ts: {re.sub(r"\s+", " ", str(t)).strip().lower()[:24] for t in ts} - {""}  # noqa: E731
        with _lock:
            have = set(self.db["tags"].get(key, [])) if tags is None else tidy(tags)
            clean = sorted((have | tidy(add)) - tidy(remove))[:20]
            if clean:
                self.db["tags"][key] = clean
            else:
                self.db["tags"].pop(key, None)
        self.save()
        return clean

    # ---- adding sounds
    def import_file(self, src_name, data_path, pack="Dropped"):
        """A sound file or a .zip pack dropped on the app: copied into the library's own folder."""
        ext = Path(src_name).suffix.lower()
        pack_dir = self.root / safe_name(pack, 60)
        if ext == ".zip":
            dest = self.root / safe_name(Path(src_name).stem, 60)
            n = 0
            if not zipfile.is_zipfile(data_path):
                raise ValueError("That .zip is damaged or isn't really a zip (try downloading it again).")
            with zipfile.ZipFile(data_path) as z:
                for zi in z.infolist():
                    p = Path(zi.filename)
                    if zi.is_dir() or p.suffix.lower() not in AUDIO_EXT or any(s in ("..", "__MACOSX") or s.startswith(".") for s in p.parts):
                        continue
                    out = dest.joinpath(*[safe_name(s) for s in p.parts])
                    out.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(zi) as fi, open(out, "wb") as fo:
                        while chunk := fi.read(1 << 20):
                            fo.write(chunk)
                    n += 1
            if not n:
                raise ValueError("No sounds in that zip.")
            return n
        if ext not in AUDIO_EXT:
            raise ValueError(f"Not a sound file ({', '.join(sorted(AUDIO_EXT))}, or a .zip of them).")
        pack_dir.mkdir(parents=True, exist_ok=True)
        out = _unused(pack_dir / f"{safe_name(Path(src_name).stem)}{ext}")
        os.replace(data_path, out)
        return 1

    def credits(self, keys=None):
        """Credit lines for Freesound sounds (CC-BY needs one in the video description). keys=None: all of them."""
        lines = []
        for key, inf in self.db["info"].items():
            if keys is not None and key not in keys or key not in self.db["files"]:
                continue
            if inf.get("license_short") == "CC0":
                continue  # CC0: no credit needed
            lines.append(f"\"{inf['name']}\" by {inf['author']} ({inf['url']}), {inf['license_short']}")
        return sorted(set(lines))

    # ---- Freesound
    def freesound_search(self, q, page=1, max_dur=None, api=FREESOUND):
        key = self.db["settings"].get("freesound_key")
        if not key:
            raise ValueError("Add your free Freesound API key first (Freesound ▸ Change key).")
        params = {"query": q, "page": page, "page_size": 30, "token": key,
                  "fields": "id,name,duration,license,username,previews,tags,url,num_downloads,avg_rating"}
        if max_dur:  # (only when there is one: Freesound answers 400 "Invalid filter" to an empty filter=)
            params["filter"] = "duration:[0 TO %g]" % max_dur
        url = f"{api}/search/?{urllib.parse.urlencode(params)}"
        d = _get_json(url)
        out = []
        for r in d.get("results", []):
            out.append({"id": r["id"], "name": r["name"], "dur": round(r.get("duration", 0), 2), "author": r.get("username", ""),
                        "license": r.get("license", ""), "license_short": license_short(r.get("license", "")),
                        "url": r.get("url", ""), "tags": (r.get("tags") or [])[:8], "downloads": r.get("num_downloads", 0),
                        "preview": (r.get("previews") or {}).get("preview-hq-mp3", "")})
        return {"results": out, "count": d.get("count", 0), "more": bool(d.get("next"))}

    def freesound_save(self, r):
        """Save a Freesound result's high-quality preview (MP3) into Sounds/Freesound, with its licence."""
        if not str(r.get("preview", "")).startswith(("https://", "http://127.0.0.1", "http://localhost")):
            raise ValueError("Not a Freesound preview link.")
        try:
            sid = int(r["id"])
        except (KeyError, TypeError, ValueError, OverflowError):
            raise ValueError("That Freesound result has no id.") from None
        r = dict(r, name=str(r.get("name") or f"sound {sid}"), id=sid)
        d = self.root / "Freesound"
        d.mkdir(parents=True, exist_ok=True)
        out = d / f"{safe_name(Path(r['name']).stem, 70)} - {int(r['id'])}.mp3"
        if not out.is_file():
            # (its own temp name: two windows saving the same sound at once would write into one file together)
            tmp = out.with_name(f"{out.stem}.{os.getpid()}-{threading.get_ident()}.part")
            try:
                with urllib.request.urlopen(r["preview"], timeout=60) as resp, open(tmp, "wb") as f:  # noqa: S310
                    while chunk := resp.read(1 << 16):
                        f.write(chunk)
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                tmp.unlink(missing_ok=True)
                raise ValueError("Couldn't download that sound from Freesound: check the internet connection.") from exc
            try:
                os.replace(tmp, out)
            except OSError:  # (Windows: the other window's copy is already in place and open)
                tmp.unlink(missing_ok=True)
                if not out.is_file():
                    raise
        folder = str(self.root)
        key = f"{len(folder)}:{folder}|{out.relative_to(self.root).as_posix()}"
        with _lock:
            self.db["info"][key] = {"source": "freesound", "id": int(r["id"]), "name": r["name"], "author": r.get("author", ""),
                                    "url": r.get("url", ""), "license": r.get("license", ""),
                                    "license_short": license_short(r.get("license", ""))}
        extra = [t for t in (r.get("tags") or []) if isinstance(t, str)][:6] if isinstance(r.get("tags"), list) else []
        self.set_tags(key, add=extra)
        self.index_file(out)
        return key

    def index_file(self, f):
        """Index one file in the library's own folder now (without waiting for a whole scan)."""
        folder = str(self.root)
        st = f.stat()
        pk = peaks(f, THUMB_RATE)
        key = f"{len(folder)}:{folder}|{f.relative_to(self.root).as_posix()}"
        with _lock:
            self.db["files"][key] = {"folder": folder, "rel": f.relative_to(self.root).as_posix(), "mtime": int(st.st_mtime),
                                     "size": st.st_size, "dur": round(len(pk) / THUMB_RATE, 2) if pk else 0.0,
                                     "peaks": thumb(pk), "added": int(time.time()), "ff": bool(shutil.which("ffmpeg"))}
        self.save()
        return key


def _norm(s):
    return s.lower().replace("_", " ").replace("-", " ")


def _stem(rel):
    name = rel.rsplit("/", 1)[-1]
    return name.rpartition(".")[0] or name


def _pack(v):
    """A sound's pack: its first folder inside the searched folder (loose files: that folder's own name)."""
    rel = v["rel"]
    return rel.split("/", 1)[0] if "/" in rel else Path(v["folder"]).name


_ff = {"at": 0.0, "have": False}


def _have_ffmpeg():
    """Is ffmpeg installed? (Looked up at most every 10 s: the side bar asks often.)"""
    if time.time() - _ff["at"] > 10:
        _ff.update(at=time.time(), have=bool(shutil.which("ffmpeg")))
    return _ff["have"]


def license_short(url):
    u = (url or "").lower()
    if "publicdomain/zero" in u or "cc0" in u:
        return "CC0"
    if "by-nc" in u:
        return "CC BY-NC"
    if "sampling+" in u:
        return "Sampling+"
    if "/by/" in u or "attribution" in u:
        return "CC BY"
    return "see licence"


def _get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Shtudio-Sounds/1"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:  # noqa: S310
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise ValueError("Freesound refused the API key: check it (Freesound ▸ Change key).") from exc
        if exc.code == 429:
            raise ValueError("Freesound's limit for free keys is used up for now: try again in a minute.") from exc
        try:  # (it says what's wrong)
            why = str(json.loads(exc.read(4000).decode("utf-8")).get("detail") or "")[:200]
        except (ValueError, AttributeError, OSError):
            why = ""
        raise ValueError(f"Freesound said no ({exc.code}){': ' + why if why else ''}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise ValueError("Couldn't reach Freesound: check the internet connection.") from exc


def _unused(p):
    n = 2
    out = p
    while out.exists():
        out = p.with_name(f"{p.stem} ({n}){p.suffix}")
        n += 1
    return out


# ---------------------------------------------------------------- waveforms
THUMB_RATE = 25  # loudness values per second kept while scanning (the length comes from these too)
_SR = 2000


def _wav_samples(path, max_s):
    """A plain PCM .wav read straight from the file (no ffmpeg: about 20× quicker, and works without it), thinned to
    about _SR samples a second, loudest channel. None for anything else (float, 8-bit, compressed): ffmpeg reads those."""
    try:
        with wave.open(str(path), "rb") as w:
            ch, width, sr = w.getnchannels(), w.getsampwidth(), w.getframerate()
            if width not in (2, 3, 4) or not sr or not ch:
                return None
            stride = max(1, sr // _SR)
            left = min(w.getnframes(), int(max_s * sr))
            out = array("i")  # (wide enough for abs(-32768))
            while left > 0:
                raw = w.readframes(min(left, stride * 20000))  # (in pieces: a long recording isn't read in one go)
                if not raw:
                    break
                left -= len(raw) // (width * ch)
                if width != 2:  # 24/32-bit: keep the top two bytes of each sample (plenty for an outline)
                    b = bytearray(len(raw) // width * 2)
                    b[0::2], b[1::2] = raw[width - 2::width], raw[width - 1::width]
                    raw = b
                a = array("h")
                a.frombytes(bytes(raw[: len(raw) // (2 * ch) * 2 * ch]))
                if sys.byteorder == "big":
                    a.byteswap()
                if ch == 1:
                    out.extend(array("i", a[::stride]))
                else:
                    chans = [a[c::ch * stride] for c in range(ch)]
                    out.extend(max(map(abs, v)) for v in zip(*chans))
            return out, sr / stride
    except (OSError, EOFError, wave.Error, ValueError, RuntimeError, struct.error, MemoryError):
        return None  # (damaged files: the wave module raises all of these; ffmpeg gets its turn instead)


def peaks(path, rate=THUMB_RATE, max_s=600):
    """Loudness outline of a sound: `rate` values per second, 0..1. Decodes at a low sample rate (quick)."""
    got = _wav_samples(path, max_s) if str(path).lower().endswith(".wav") else None
    if got:
        a, sr = got
        step = max(1, round(sr / rate))
    else:
        try:
            raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-t", str(max_s), "-vn", "-ac", "1",
                                  "-ar", str(_SR), "-f", "s16le", "-"], capture_output=True, timeout=120).stdout
        except (OSError, subprocess.TimeoutExpired):
            return []
        a = array("h")
        a.frombytes(raw[: len(raw) // 2 * 2])
        step = max(1, _SR // rate)
    out = [max(map(abs, a[i:i + step]), default=0) / 32768 for i in range(0, len(a), step)]
    top = max(out, default=0)
    return [round(v / top, 3) for v in out] if top > 0 else out


def thumb(pk, n=THUMB):
    """Squeeze a waveform to n points (the loudest in each slice)."""
    if not pk:
        return []
    if len(pk) <= n:
        return [round(v, 2) for v in pk]
    return [round(max(pk[int(i * len(pk) / n): max(int(i * len(pk) / n) + 1, int((i + 1) * len(pk) / n))]), 2)
            for i in range(n)]
