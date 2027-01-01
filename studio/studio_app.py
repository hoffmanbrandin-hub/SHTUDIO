"""
Shtudio (was VidGrab Studio) - draw and animate over your footage or a blank canvas, export transparent overlays or send to CapCut.
(App 2 of 3: the Downloader and the Captions tool are separate apps.)

  python studio_app.py      # opens http://127.0.0.1:8766

Animations live in the same library folder as the Downloader's videos (Downloads\\VidGrab), so any downloaded
or added video can be animated over.
"""
import argparse
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import renderer  # frames from the page -> ffmpeg

try:
    import presets  # Studio -> CapCut
except Exception:  # noqa: BLE001
    presets = None

HERE = Path(__file__).resolve().parent
WEB = HERE / "web"


def studio_js():
    """The Studio page's script: web/studio-src/*.js joined in order (one module, so they share everything)."""
    return "".join(f.read_text(encoding="utf-8") for f in sorted((WEB / "studio-src").glob("*.js"))).encode("utf-8")
STATIC_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
                ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8",
                ".json": "application/json; charset=utf-8"}
ASSET_DIRS = [HERE / "studio", HERE / "fonts"]
ASSET_TYPES = {**STATIC_TYPES, ".ttf": "font/ttf", ".otf": "font/otf"}
HAS_FFMPEG = shutil.which("ffmpeg") is not None
VIDEO_EXT = {".mp4", ".webm", ".mkv", ".mov", ".m4a", ".mp3", ".opus"}
STUDIO_GRAB = "studio"  # grabs/studio: the Studio on a whole video (it plays the file)
STUDIO_MAX = 120.0      # seconds of footage the Studio works on
JOBS = {}
JOBS_LOCK = threading.Lock()
BUSY = set()  # scenes with a render / export running


def safe_name(name, limit=60):
    """A name that is safe as a folder/file name on Windows, Mac and Linux."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", str(name)).strip(" .")
    return name[:limit] or "untitled"


CAPCUT_LOCK = threading.Lock()  # (one shot added to a CapCut project at a time)
CAPCUT_BACKUPS = ".shtudio-capcut-backups"  # in the library: a project as it was before shots were added to it


def spawn(cmd, **kw):
    """Start a helper program (file manager, browser window) without waiting for it, and wait for it in the
    background instead: on Linux / Mac a finished program nobody waits for stays behind as a zombie process,
    one more for every click."""
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
    if hasattr(p, "wait"):  # (tests stand in a fake Popen)
        threading.Thread(target=p.wait, daemon=True, name="reap-helper").start()
    return p


def open_in_file_manager(path):
    path = str(path)
    if sys.platform.startswith("win"):
        os.startfile(path)  # noqa: S606
    elif sys.platform == "darwin":
        spawn(["open", path])
    else:
        spawn(["xdg-open", path])


def probe_media(path):
    """fps, length and size of a video. Remembered until the file changes (the shot strip asks on every page load,
    save and window focus)."""
    import scene
    return dict(scene.cached("probe_media", path, lambda: _probe_media(path)))


def _probe_media(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=avg_frame_rate,width,height,duration:format=duration", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True).stdout
    d = json.loads(out)
    st = (d.get("streams") or [{}])[0]
    try:
        num, den = (st.get("avg_frame_rate") or "30/1").split("/")
        fps = float(num) / float(den) if float(den) else 30.0
    except ValueError:
        fps = 30.0
    dur = None
    for v in ((d.get("format") or {}).get("duration"), st.get("duration")):  # (browser .webm files often have neither)
        try:
            dur = float(v)
            break
        except (TypeError, ValueError):
            pass
    if not dur or dur <= 0:
        raise ValueError("Couldn't tell how long that video is (browser recordings often don't say). "
                         "Re-save it as .mp4 (CapCut, HandBrake or OBS's Remux) and add it again.")
    return {"fps": round(fps, 3), "duration": dur,
            "width": st.get("width"), "height": st.get("height")}


def studio_on_video(folder):
    """Set up grabs/studio for a library video (once) and return its name. The Studio plays the video file
    itself as the footage, so nothing is extracted: works for long recordings without filling the drive."""
    folder = Path(folder)
    media = next((p for p in sorted(folder.iterdir()) if p.is_file() and p.suffix.lower() in VIDEO_EXT), None)
    if not media:
        raise ValueError("No video in this folder.")
    info = probe_media(media)
    if not info.get("width"):
        raise ValueError("That file has no picture (sound only).")
    g = folder / "grabs" / STUDIO_GRAB
    if not (g / "grab.json").exists():
        g.mkdir(parents=True, exist_ok=True)
        (g / "grab.json").write_text(json.dumps({
            "video": media.name, "start": 0.0, "end": round(min(info["duration"], STUDIO_MAX), 3),
            "fps": info["fps"], "width": info["width"], "height": info["height"], "mode": "video",
            "note": "Studio footage is played from the video file; no frame images."}, indent=1), encoding="utf-8")
    return {"grab": STUDIO_GRAB, "trimmed": info["duration"] > STUDIO_MAX}


def import_take(out_dir, path):
    """Import a folder: a Dolly take becomes a project on its own video with its camera and depth already linked. The
    video is hard-linked when it's on the same drive (no waiting, no extra space), else copied; the depth frames stay
    where they are. A folder with several takes -> {"takes": [...]} for the page to ask which."""
    import dolly
    import scene
    takes = dolly.takes_in(path)
    if len(takes) > 1:
        return {"takes": [{"dir": t["dir"], "name": t["name"], "time": t["time"], "frames": (t["info"] or {}).get("frames")} for t in takes[:60]]}
    t, info = takes[0], takes[0]["info"]
    src = Path(t["video"])
    stem = safe_name(t["name"] or src.stem)
    n, folder = 2, Path(out_dir) / f"{stem} (my video)"
    while folder.exists():
        folder, n = Path(out_dir) / f"{stem} (my video {n})", n + 1
    folder.mkdir(parents=True)
    dst = folder / f"{stem}{src.suffix.lower()}"
    try:
        try:
            os.link(src, dst)
        except OSError:
            shutil.copy2(src, dst)
        r = studio_on_video(folder)
        g = folder / "grabs" / r["grab"]
        if info:
            sc = scene.blank(g)
            sc["dolly"] = {"dir": info["dir"], "frames": info["frames"], "name": t["name"]}
            scene.save(g, scene.clean(sc, g))
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    notes = []
    if not info:
        notes.append("No Dolly camera in that folder, so surfaces will follow the picture. Export the take with Depth master ticked for exact walls.")
    else:
        if not info["exr"]:
            notes.append("The camera is there but not the depth frames: export it again with EXR sequence (float) ticked to place surfaces.")
        frames = round(probe_media(dst)["duration"] * float((scene._read(g / "grab.json") or {}).get("fps") or 0))
        if abs(frames - info["frames"]) > 2:
            notes.append(f"The camera has {info['frames']} frames but the video has about {frames}, so walls may be off. Use the take's uncut video.")
    if r["trimmed"]:
        notes.append(f"It opens on the first {STUDIO_MAX:.0f} s.")
    return {"folder": folder.name, **r, "name": t["name"], "linked": bool(info), "note": " ".join(notes)}


def settings_file(out_dir):
    return Path(out_dir) / ".vidgrab-settings.json"


def load_settings(out_dir):
    try:
        return json.loads(settings_file(out_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_settings(out_dir, **changes):
    """Change some settings (whole-file swap, one change at a time: two windows exporting together could leave a
    half-written settings file, which reads back as no settings at all)."""
    import scene
    with scene._folder_lock(out_dir):
        st = dict(load_settings(out_dir), **changes)
        scene._write(settings_file(out_dir), st)
    return st


def default_export_dir():
    """Where exports go until you pick a folder: "Shtudio exports" in Videos, or the old "VidGrab animations" folder
    if you already have one (it keeps being used, so earlier exports and new ones stay together)."""
    videos = Path.home() / "Videos"
    base = videos if videos.is_dir() else Path.home()
    old = base / "VidGrab animations"
    return old if old.is_dir() else base / "Shtudio exports"


def export_target(text):
    """The folder you typed for exports: must be a full path (like C:\\Users\\you\\Videos\\Animations)."""
    p = Path(os.path.expandvars(str(text or "").strip().strip('"'))).expanduser()
    if not str(text or "").strip() or not p.is_absolute():
        raise ValueError("Type the full folder path, e.g. C:\\Users\\you\\Videos\\Shtudio exports")
    if p.exists() and not p.is_dir():
        raise ValueError("That path is a file, not a folder.")
    return p


def one_at_a_time(key, fn):
    """Wrap a job so only one runs per key (a grab folder): a double-click can't start two renders
    writing the same files. Returns None if one is already running."""
    with JOBS_LOCK:
        if key in BUSY:
            return None
        BUSY.add(key)

    def run(job):
        try:
            return fn(job)
        finally:
            with JOBS_LOCK:
                BUSY.discard(key)
    return run


JOBS_KEEP = 40  # finished jobs kept for the page's list; older ones are dropped (the list grew forever before)


def background_job(title, fn):
    job_id = uuid.uuid4().hex[:8]
    with JOBS_LOCK:
        done = sorted((j for j in JOBS.values() if j["status"] in ("done", "error")), key=lambda j: j["created"])
        for j in done[:max(0, len(done) - JOBS_KEEP)]:
            JOBS.pop(j["id"], None)
        JOBS[job_id] = {"id": job_id, "url": "", "title": title, "quality": "", "status": "downloading",
                        "stage": "starting", "percent": None, "speed": None, "eta": None, "error": None,
                        "created": time.time()}
    job = JOBS[job_id]

    def work():
        try:
            msg = fn(job)
            job.update(status="done", stage=msg or "done", percent=100)
        except subprocess.CalledProcessError as exc:
            job.update(status="error", stage="error", error=(exc.stderr or b"").decode(errors="ignore")[-600:] or str(exc))
        except Exception as exc:  # noqa: BLE001
            job.update(status="error", stage="error", error=str(exc))
    threading.Thread(target=work, daemon=True).start()
    return job_id


def _no_tracks(sc):
    """The page's scene without its trackers, for asks that only need its length and sound (waveform, beats):
    long trackers are megabytes of numbers, and checking them all took most of the time."""
    return dict(sc, tracks=[]) if isinstance(sc, dict) else sc


def build_font_job(gdir, data):
    """Studio 🔤 Build font: sheet -> .ttf (+ install on Windows) -> a caption look ready to use."""
    import fontsheet
    if not fontsheet.is_sheet(gdir):
        raise ValueError("This isn't a font sheet. Start one with Font sheet in the Shtudio launcher.")
    try:
        weight = max(1.0, min(5.0, float(data.get("weight") or 2)))
    except (TypeError, ValueError):
        weight = 2.0
    r = fontsheet.build_font(gdir, str(data.get("family") or "My Handwriting"), weight)
    notes = [f"Font '{r['family']}' built: {len(r['found'])} characters + {r['variants']} extra letter versions."]
    if r["missing"]:
        miss = r["missing"]
        notes.append(f"Not written yet: {' '.join(miss[:30])}{' …' if len(miss) > 30 else ''} (those show as boxes).")
    try:
        fontsheet.install_font(r["path"], r["family"])
        notes.append("Installed on this PC (restart CapCut to see it in its font list).")
    except Exception as exc:  # noqa: BLE001  (not Windows, or blocked: the file still works through the look)
        notes.append(f"Not installed automatically ({str(exc)[:80]}); double-click the .ttf → Install.")
    try:
        open_in_file_manager(Path(r["path"]).parent)
    except Exception:  # noqa: BLE001
        pass
    return {"ok": True, "message": " ".join(notes), "font": r["path"]}


_LIB_CACHE = {}  # folder -> (key, entry): the home page asks every 3 s, so unchanged folders aren't listed again
_LIB_LOCK = threading.Lock()


_SCENE_SIZE = re.compile(rb'^\{\s*"version":[^,]*,\s*"width":\s*(\d+),\s*"height":\s*(\d+)')


def _grab_size(g):
    """{w, h} of a scene (the launcher draws a blank project at its shape), or {}: from grab.json (a video's), else the
    top of scene.json (a blank one's size is written first there; only the first bytes are read, not the whole scene)."""
    try:
        meta = json.loads((g / "grab.json").read_text(encoding="utf-8"))
        return {"w": int(meta["width"]), "h": int(meta["height"])}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        with open(g / "scene.json", "rb") as fh:
            m = _SCENE_SIZE.match(fh.read(256))
    except OSError:
        return {}
    return {"w": int(m.group(1)), "h": int(m.group(2))} if m else {}


def _lib_entry(f):
    g = f / "grabs"
    gd = sorted(x for x in g.iterdir() if x.is_dir()) if g.is_dir() else []
    key = (f.stat().st_mtime_ns, g.stat().st_mtime_ns if gd else 0, tuple((x.name, x.stat().st_mtime_ns) for x in gd))
    with _LIB_LOCK:
        hit = _LIB_CACHE.get(f)
    if hit and hit[0] == key:
        return hit[1]
    media = next((x.name for x in sorted(f.iterdir()) if x.is_file() and x.suffix.lower() in VIDEO_EXT
                  and not x.name.endswith(".part")), None)
    scenes = [dict(_grab_size(x), grab=x.name, font=(x / "fontsheet.json").exists(), saved=round((x / "scene.json").stat().st_mtime))
              for x in gd if (x / "scene.json").exists()]
    entry = {"folder": f.name, "media": media, "scenes": scenes} if media or scenes else None
    with _LIB_LOCK:
        if len(_LIB_CACHE) > 500:
            _LIB_CACHE.clear()
        _LIB_CACHE[f] = (key, entry)
    return entry


def library(out_dir, limit=120):
    """Newest first: every folder with a video and/or Studio scenes (animations, font sheets)."""
    out_dir = Path(out_dir)
    if not out_dir.exists():
        return []
    def when(p):
        try:
            return p.stat().st_mtime
        except OSError:  # (deleted or moved just now)
            return 0.0
    items = []
    folders = (p for p in out_dir.iterdir() if p.is_dir() and not p.name.startswith("."))  # (.studio-window, .shtudio-thumbs...)
    for f in sorted(folders, key=when, reverse=True)[:limit]:
        try:
            e = _lib_entry(f)
        except OSError:  # (a folder being moved or deleted right now)
            continue
        if e:
            items.append(e)
    return items


THUMB_DIR = ".shtudio-thumbs"  # in the library folder: the launcher's project pictures (made once per video)
_PROJ_THUMB_SEM = threading.Semaphore(2)  # the launcher asks for many at once: two ffmpegs at a time, not twenty
_PROJ_THUMB_FAILED = set()


def project_thumb(out_dir, folder):
    """A small picture of a project for the launcher (path, or None): a shot's own picture if the shot strip made one,
    else the video's first frame, made once into <library>/.shtudio-thumbs (not into the project folder, so making it
    doesn't move the project to the top of the recent list)."""
    import hashlib
    import scene
    shot = folder / "grabs" / STUDIO_GRAB / "thumb.jpg"
    if shot.is_file():
        return shot
    media = next((x for x in sorted(folder.iterdir()) if x.is_file() and x.suffix.lower() in VIDEO_EXT
                  and x.suffix.lower() not in (".m4a", ".mp3", ".opus") and not x.name.endswith(".part")), None)
    if media is None or not HAS_FFMPEG:
        return None
    key = hashlib.sha1(repr((folder.name, media.name, scene.file_key(media))).encode()).hexdigest()[:20]
    out = Path(out_dir) / THUMB_DIR / f"{key}.jpg"
    if out.is_file():
        return out
    with _THUMB_LOCK:
        if key in _PROJ_THUMB_FAILED:
            return None
    with _PROJ_THUMB_SEM:
        if out.is_file():  # (made by another request while this one waited)
            return out
        out.parent.mkdir(exist_ok=True)
        tmp = out.with_name(f"{key}.{threading.get_ident()}.tmp.jpg")
        try:
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "0.05", "-i", str(media), "-frames:v", "1",
                            "-vf", "scale=320:-2", "-q:v", "5", str(tmp)], capture_output=True, timeout=30)
            if tmp.is_file() and tmp.stat().st_size:
                os.replace(tmp, out)
        except (subprocess.TimeoutExpired, OSError):
            pass
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
    if out.is_file():
        return out
    with _THUMB_LOCK:
        _PROJ_THUMB_FAILED.add(key)
    return None


_THUMB_FAILED, _THUMB_LOCK = set(), threading.Lock()  # shot pictures that couldn't be made: (grab, grab.json time, video)


class Handler(BaseHTTPRequestHandler):
    out_dir = Path.home() / "Downloads" / "VidGrab"  # (the library keeps its old folder name: your projects are there)
    # the other Shtudio apps, for the launcher's buttons: shtudio.py fills in whether each one started (and why not)
    apps = {"sounds": {"url": "http://127.0.0.1:8768/"}, "scout": {"url": "http://127.0.0.1:8769/"}}

    def log_message(self, *args):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _inside(self, *parts):
        """A path inside the library, or None (outside it, or a name no file system accepts)."""
        root = self.out_dir.resolve()
        try:
            target = root.joinpath(*[str(p) for p in parts]).resolve()
            target.exists()  # (raises on names the OS can't take, e.g. too long)
        except (OSError, ValueError):
            return None
        return target if (target == root or root in target.parents) else None

    def _same_origin(self):
        origin = self.headers.get("Origin")
        return origin is None or urlparse(origin).netloc == self.headers.get("Host")

    def _host_ok(self):
        """Only answer requests addressed to this computer: a web page using "DNS rebinding" (its own domain pointed
        at 127.0.0.1) would arrive with its own name as Host, and is refused."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
        if host in ("127.0.0.1", "localhost", "::1"):
            return True
        self.send_error(403, "Only for this computer")
        return False

    def do_GET(self):
        if not self._host_ok():
            return
        try:
            self._get()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:  # noqa: BLE001 - a plain answer, not a dropped connection (the page polls these)
            import traceback
            traceback.print_exc()
            try:
                self._json({"error": f"Something went wrong: {exc}"}, 500)
            except OSError:
                pass

    def _send(self, body, ctype, cache="no-cache"):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", cache)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _get(self):
        path = urlparse(self.path).path
        if path == "/static/studio.js":  # one module, kept as ordered parts (see web/studio-src/01-state-maths.js)
            self._send(studio_js(), STATIC_TYPES[".js"])
        elif path == "/" or path.startswith("/static/"):
            name = "index.html" if path == "/" else unquote(path[len("/static/"):])
            f = (WEB / name).resolve()
            if f.parent != WEB or f.suffix not in STATIC_TYPES or not f.is_file():
                return self.send_error(404)
            self._send(f.read_bytes(), STATIC_TYPES[f.suffix])
        elif path.startswith("/assets/"):
            name = unquote(path[len("/assets/"):])
            f = next((d / name for d in ASSET_DIRS if (d / name).resolve().parent == d and (d / name).is_file()), None)
            if f is None or f.suffix not in ASSET_TYPES:
                return self.send_error(404)
            self._send(f.read_bytes(), ASSET_TYPES[f.suffix], "max-age=3600")
        elif path == "/api/state":
            with JOBS_LOCK:
                # (copies: a job's thread can add a field while the list is being turned into JSON)
                jobs = [dict(j) for j in sorted(JOBS.values(), key=lambda j: j["created"], reverse=True)]
            self._json({"jobs": jobs, "ffmpeg": HAS_FFMPEG, "out_dir": str(self.out_dir), "library": library(self.out_dir),
                        "apps": self.apps})
        elif path == "/api/thumb":  # a project's picture for the launcher
            q = parse_qs(urlparse(self.path).query)
            folder = self._inside((q.get("folder") or [""])[0])
            f = project_thumb(self.out_dir, folder) if folder and folder != self.out_dir.resolve() and folder.is_dir() else None
            if f is None:
                return self.send_error(404)
            self._send(f.read_bytes(), "image/jpeg", "max-age=60")
        elif path == "/api/capcut_cover":  # a CapCut project's picture, for the "Send to CapCut" list
            try:
                f = presets.capcut.project_dir((parse_qs(urlparse(self.path).query).get("id") or [""])[0]) / "draft_cover.jpg"
                self._send(f.read_bytes(), "image/jpeg", "max-age=60")
            except (OSError, ValueError, AttributeError):
                self.send_error(404)
        elif path.startswith("/kit/"):  # a downloaded Deadlock icon (thumbnails in the Assets panel)
            import kitfetch
            parts = unquote(path[len("/kit/"):]).split("/", 1)
            f = kitfetch.icon_path(self.out_dir, *parts) if len(parts) == 2 else None
            if f is None:
                return self.send_error(404)
            img = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}.get(f.suffix.lower(), "image/png")
            self._send(f.read_bytes(), img, "max-age=86400")
        elif path.startswith("/files/"):
            self._serve_file(unquote(path[len("/files/"):]))
        else:
            self.send_error(404)

    def do_POST(self):
        if not self._host_ok():
            return
        try:
            self._post()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:  # noqa: BLE001 - one bad request must never take the page down silently
            import traceback
            traceback.print_exc()
            # a missing / wrong-type value in the request: the page's fault, say so plainly (still logged above)
            bad = isinstance(exc, (TypeError, KeyError, AttributeError, OverflowError)) or getattr(exc, "errno", 0) == 36
            msg = f"That request had a missing or wrong value ({exc})." if bad else f"Something went wrong: {exc}"
            if isinstance(exc, FileNotFoundError) and str(getattr(exc, "filename", "")).lower() in ("ffmpeg", "ffprobe"):
                bad, msg = False, ("ffmpeg isn't installed, so videos and sound can't be read or made. Fix: open PowerShell, "
                                   "run  winget install ffmpeg , then close and restart Shtudio.")
            try:
                self._json({"error": msg}, 400 if bad else 500)
            except OSError:
                pass

    def _receive(self, dst, length, limit=8 << 30):
        """Stream a raw upload body to dst in chunks (videos can be gigabytes). Raises on a cut-off upload."""
        if length <= 0 or length > limit:
            raise OSError("That file is empty or too big.")
        left = length
        with open(dst, "wb") as f:
            while left:
                chunk = self.rfile.read(min(left, 1 << 20))
                if not chunk:
                    raise ConnectionError("The upload stopped part-way.")
                f.write(chunk)
                left -= len(chunk)

    def _shot_thumbs(self, folder, video, shots):
        """A small picture of each shot's first frame (made once, again when the shot is trimmed), for the shot strip.
        One that couldn't be made isn't tried again on every call (the strip asks often, and each try can take
        seconds): only once the shot changes (its grab.json) or the video does."""
        if not HAS_FFMPEG:
            return
        import scene
        from concurrent.futures import ThreadPoolExecutor
        vkey = scene.file_key(video)

        def make(s):
            g = folder / "grabs" / s["grab"]
            t, meta = g / "thumb.jpg", g / "grab.json"
            try:
                mt = meta.stat().st_mtime_ns
            except OSError:
                return
            if t.exists() and t.stat().st_mtime_ns >= mt:
                return
            fkey = (str(g), mt, vkey)
            with _THUMB_LOCK:
                if fkey in _THUMB_FAILED:
                    s["thumb"] = False
                    return
            # made under its own name, then swapped in: a timed-out ffmpeg can't leave half a picture that then
            # counts as made, and two windows asking at once don't write into the same file
            tmp = g / f"thumb.{threading.get_ident()}.tmp.jpg"
            try:
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{s['start'] + 0.05:.3f}", "-i", str(video), "-frames:v", "1",
                                "-vf", "scale=240:-2", "-q:v", "5", str(tmp)], capture_output=True, timeout=30)
                if tmp.is_file() and tmp.stat().st_size:
                    os.replace(tmp, t)
            except (subprocess.TimeoutExpired, OSError):
                pass  # (Windows: the page is reading the old picture right now; next time)
            finally:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
            s["thumb"] = t.exists() and t.stat().st_mtime_ns >= mt
            if not s["thumb"]:
                with _THUMB_LOCK:
                    if len(_THUMB_FAILED) > 2000:
                        _THUMB_FAILED.clear()
                    _THUMB_FAILED.add(fkey)
        # a few at a time (each is one seek + decode: 40 new shots took ~13 s one after another at 1080p60)
        with ThreadPoolExecutor(max_workers=3) as ex:
            list(ex.map(make, shots))

    def _shots(self, gdir, action, data):
        """Shots: several Studio scenes on one video, each its own footage range (In / Out) and its own overlays."""
        import scene
        meta = scene._read(gdir / "grab.json") or {}
        if meta.get("mode") != "video":
            raise ValueError("Shots work on a project made from a video (New from video in the launcher).")
        folder = gdir.parent.parent
        vlen = probe_media(folder / meta["video"])["duration"]

        def span(a, b):
            a = max(0.0, min(float(a), vlen - 0.1))
            b = max(a + 0.1, min(float(b), vlen, a + STUDIO_MAX))
            return round(a, 3), round(b, 3)

        if action == "shot_order":
            order = data.get("order")
            if not isinstance(order, list) or not all(isinstance(g, str) for g in order):
                raise ValueError("That isn't a list of shots.")
            scene.order_shots(folder, order)
            return {"shots": scene.list_shots(folder, gdir.name)}
        if action == "shot_new":
            a, b = span(data.get("start", meta.get("end", 0)), data.get("end", float(data.get("start", meta.get("end", 0))) + 10))
            n = len(scene.list_shots(folder)) + 1
            g = folder / "grabs" / f"shot-{scene.new_id()[:6]}"
            g.mkdir(parents=True)
            name = str(data.get("name") or f"Shot {n}")[:60]
            scene._write(g / "grab.json", {**{k: meta[k] for k in ("video", "fps", "width", "height", "mode")},
                                           "start": a, "end": b, "name": name})  # (whole, never half-written)
            return {"grab": g.name, "shots": scene.list_shots(folder, g.name)}
        if action == "shot_cuts":  # where the picture cuts: from the Dolly camera, else from the picture itself
            d = (data.get("scene") or {}).get("dolly")
            a, b = float(meta.get("start") or 0), float(meta.get("end") or 0)
            if d:
                import dolly
                cuts = dolly.camera_cuts(d["dir"], float(meta.get("fps") or 60))
            else:
                import vision
                cuts = vision.picture_cuts(folder / meta["video"], a, b)
            return {"cuts": [c for c in cuts if a + 0.1 <= c <= b - 0.1]}
        if action == "shot_split":
            with JOBS_LOCK:
                busy = str(gdir) in BUSY
            if busy or renderer.session_for(gdir):
                raise ValueError("This shot is rendering or tracking: wait for it to finish, then split.")
            at = data.get("at") if isinstance(data.get("at"), list) else [data.get("at")]
            if not at or not all(isinstance(t, (int, float)) for t in at):
                raise ValueError("Type the time to split at, like 4.6 (seconds).")
            with scene._folder_lock(gdir):
                sc = scene.clean(data["scene"], gdir) if data.get("scene") else scene.load(gdir) or scene.blank(gdir)
                made = scene.split_shot(gdir, sc, at)
            return {"made": made, "shots": scene.list_shots(folder, gdir.name)}
        if action == "shot_trim":
            # a render or tracker running on this shot works from its old In / Out (its frames, sound and tracker
            # results would land in the wrong place): wait for it
            with JOBS_LOCK:
                busy = str(gdir) in BUSY
            if busy or renderer.session_for(gdir):
                raise ValueError("This shot is rendering or tracking: wait for it to finish, then trim.")
            with scene._folder_lock(gdir):  # (one change to grab.json at a time: CapCut's mark, another window)
                meta = scene._read(gdir / "grab.json") or meta
                a, b = span(data.get("start", meta["start"]), data.get("end", meta["end"]))
                sc = scene.load(gdir) or scene.blank(gdir)
                if data.get("scene"):
                    sc = scene.clean(data["scene"], gdir)  # (the page's latest, so nothing unsaved is lost)
                sc = scene.shift_footage(gdir, sc, a - float(meta.get("start") or 0), b - a)
                scene.save(gdir, scene.clean(sc, gdir))
                meta.update(start=a, end=b)
                if data.get("name"):
                    meta["name"] = str(data["name"])[:60]
                scene._write(gdir / "grab.json", meta)
            return {"start": a, "end": b, "shots": scene.list_shots(folder, gdir.name)}
        shots = scene.list_shots(folder, gdir.name)
        try:
            self._shot_thumbs(folder, folder / meta["video"], shots)
        except (OSError, subprocess.SubprocessError):
            pass  # (no pictures: the strip shows names only)
        return {"shots": shots, "video_length": round(vlen, 3), "max": STUDIO_MAX}

    def _render_begin(self, gdir, data):
        """Set up the files for a render, an export or a CapCut overlay; the page then sends the frames."""
        import scene
        kind = data.get("kind")
        sc = scene.clean(data.get("scene"), gdir)
        scene.save(gdir, sc)
        layers = None
        if kind == "render":
            outputs = renderer.render_outputs(gdir)
            after = lambda: f"scene rendered → grabs/{gdir.name}/scene"  # noqa: E731
        elif kind == "export":
            dest = export_target(data.get("dest"))
            formats = [f for f in (data.get("formats") or []) if isinstance(f, str) and f in scene.EXPORT_FORMATS]
            if "final" in formats and len(formats) > 1:
                raise ValueError("The finished video is exported on its own (the page sends it with the footage drawn in).")
            # (the name says where the file starts: a finished video always runs the whole shot, from 0)
            t0 = 0.0 if "final" in formats else scene.content_start(sc)
            outputs = renderer.export_outputs(dest, safe_name(data.get("name") or "animation"), formats, t0)
            try:
                save_settings(self.out_dir, export_dir=str(dest), export_formats=formats)
            except OSError:
                pass  # (only remembers the choice for next time: never a reason to stop the export)
            def after():
                note = ""
                if "final" in outputs and scene.add_shot_sound(gdir, sc, outputs["final"]):
                    note = " (with the shot's sound)"
                return f"exported to {dest}: " + ", ".join(Path(o).name for o in outputs.values()) + note
        elif kind == "capcut":
            if not presets:
                raise ValueError("The CapCut writer isn't available.")
            into, shape = None, True
            if data.get("into"):  # a project you already have (checked now, before drawing anything)
                into = presets.capcut.project_dir(data["into"])
                shape = presets.same_shape(sc, presets.capcut.open_timeline(into))
            else:
                presets.capcut.seed_project()  # (no CapCut projects to start from)
            native, baked = presets.capcut_split(sc, shape)

            def build(overlay_t0=None, overlay=None):
                with CAPCUT_LOCK:
                    kept = None
                    if into and data.get("backup", True):
                        kept = presets.capcut.backup(into, self.out_dir / CAPCUT_BACKUPS)
                    elif into and data.get("kept"):  # (the next shot of "Send all": Undo takes all of them out)
                        kept = self.out_dir / CAPCUT_BACKUPS / into.name / Path(str(data["kept"])).name
                        kept = kept if kept.is_dir() else None
                    out, made = presets.scene_to_capcut(gdir, sc, name=safe_name(data["name"]) if data.get("name") else None,
                                                        overlay_t0=overlay_t0, overlay=overlay, into=into, shape=shape)
                    if into:
                        presets.capcut.added(out, presets.capcut.load(out), kept)
                _mark_capcut(gdir)
                return {"message": (f"Added to “{out.name}” in CapCut" if into else f"CapCut project “{out.name}”") + " · " + " · ".join(made),
                        "project": out.name, "backup": kept.name if kept else None}
            if not baked:  # nothing to draw: build the project straight away
                return build()
            # (its own file per export, even two in the same second: an earlier project keeps pointing at its own)
            outputs = {"mov": presets.overlay_path(gdir, time.strftime("%Y%m%d-%H%M%S-") + scene.new_id()[:4])}
            outputs["mov"].parent.mkdir(parents=True, exist_ok=True)
            layers = {L["id"] for L in baked}
        else:
            raise ValueError("Unknown render.")
        sid, sess = renderer.begin(gdir, sc, outputs, layers)
        if kind == "capcut":
            def after_capcut():
                sess.extra = build(sess.t0, outputs["mov"])
                return sess.extra["message"]
            sess.after = after_capcut
        else:
            sess.after = after
        return {"sid": sid, "t0": sess.t0, "n": sess.n, "layers": sess.layer_ids, "scene": sc,
                "composite": bool(getattr(sess, "composite", None))}

    def _post(self):
        if not self._same_origin():
            return self.send_error(403)
        length = int(self.headers.get("Content-Length") or 0)
        path = urlparse(self.path).path
        if path == "/api/frames":  # raw frames from the page's renderer
            sid = parse_qs(urlparse(self.path).query).get("sid", [""])[0]
            sess = renderer.SESSIONS.get(sid)
            if not sess:
                return self._json({"error": "That render isn't running any more."}, 404)
            try:
                return self._json({"done": sess.write(self.rfile.read(length))})
            except renderer.EncoderError as exc:  # (stop now, and take the half-written files away)
                if renderer.take(sid):
                    sess.cancel()
                return self._json({"error": f"The export stopped: {exc}"}, 500)
        if path == "/api/upload":  # raw file body, not JSON
            return self._upload(length)
        if path == "/api/upload_music":
            return self._upload_music(length)
        if path == "/api/upload_media":
            return self._upload_media(length)
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except (json.JSONDecodeError, UnicodeDecodeError):
            return self._json({"error": "bad json"}, 400)
        if not isinstance(data, dict):
            return self._json({"error": "bad json (expected an object)"}, 400)
        if path == "/api/open":
            target = self._inside(data.get("folder", ""))
            if not target or not target.exists():
                return self._json({"error": "not found"}, 404)
            open_in_file_manager(target)
            self._json({"ok": True})
        elif path == "/api/clear":
            with JOBS_LOCK:
                for k in [k for k, j in JOBS.items() if j["status"] in ("done", "error")]:
                    del JOBS[k]
            self._json({"ok": True})
        elif path == "/api/new_scene":
            import scene
            name = safe_name(data.get("name") or "My animation")
            folder = self.out_dir / f"{name} (studio)"
            n = 2
            while folder.exists():
                folder = self.out_dir / f"{name} (studio {n})"
                n += 1
            gdir = folder / "grabs" / "scene"
            gdir.mkdir(parents=True)
            sc = scene.clean({"width": data.get("width"), "height": data.get("height"), "fps": data.get("fps"),
                              "auto_length": True, "layers": []}, gdir)
            scene.save(gdir, sc)
            return self._json({"folder": folder.name, "grab": gdir.name})
        elif path == "/api/new_fontsheet":
            import fontsheet
            import scene
            name = safe_name(data.get("name") or "My Handwriting")
            folder = self.out_dir / f"{name} (font sheet)"
            n = 2
            while folder.exists():
                folder = self.out_dir / f"{name} (font sheet {n})"
                n += 1
            gdir = folder / "grabs" / "scene"
            gdir.mkdir(parents=True)
            scene.save(gdir, scene.clean(fontsheet.new_sheet(gdir), gdir))
            return self._json({"folder": folder.name, "grab": gdir.name})
        elif path == "/api/import_folder":
            import dolly
            try:
                return self._json(import_take(self.out_dir, data.get("path")))
            except (dolly.DollyError, ValueError, OSError, subprocess.SubprocessError) as exc:
                return self._json({"error": str(exc)}, 400)
        elif path == "/api/studio_open":
            folder = self._inside(data.get("folder", ""))
            if not folder or folder == self.out_dir.resolve() or not folder.is_dir():
                return self._json({"error": "not found"}, 404)
            try:
                return self._json(studio_on_video(folder))
            except (ValueError, subprocess.CalledProcessError) as exc:
                return self._json({"error": str(exc)}, 400)
        elif path == "/api/kit":
            import kitfetch
            action = data.get("action", "list")
            if action == "fetch":
                def fn(job):
                    job.update(stage="downloading Deadlock icons from deadlock.wiki", percent=0)
                    r = kitfetch.fetch(self.out_dir, on_progress=lambda f: job.update(percent=int(f * 100)))
                    job["result"] = r
                    return f"{r['new']} new icons ({r['have']} already here{f', {r_failed} failed' if (r_failed := r['failed']) else ''})"
                return self._json({"job": background_job("Deadlock icons", fn)})
            if action == "insert":  # an icon -> this scene's pictures (so the scene keeps working on its own)
                gdir = self._inside(data.get("folder", ""), "grabs", data.get("grab", ""))
                f = kitfetch.icon_path(self.out_dir, str(data.get("set") or ""), str(data.get("name") or ""))
                if not gdir or not f:
                    return self._json({"error": "That icon isn't there."}, 404)
                import scene
                d = gdir / "scene_assets"
                d.mkdir(exist_ok=True)
                dst = d / f"{f.stem[:40]}-{scene.new_id()[:6]}{f.suffix.lower()}"
                shutil.copy2(f, dst)
                return self._json({"src": f"scene_assets/{dst.name}"})
            return self._json({"sets": kitfetch.listing(self.out_dir)})
        elif path == "/api/assets":
            import scene
            action = data.get("action", "list")
            try:
                if action == "save":
                    gdir = self._inside(data.get("folder", ""), "grabs", data.get("grab", ""))
                    if not gdir:
                        return self._json({"error": "grab not found"}, 404)
                    return self._json({"assets": scene.save_asset(self.out_dir, gdir, data.get("name"), data.get("layers") or [])})
                if action == "load":
                    gdir = self._inside(data.get("folder", ""), "grabs", data.get("grab", ""))
                    if not gdir:
                        return self._json({"error": "grab not found"}, 404)
                    return self._json({"layers": scene.load_asset(self.out_dir, gdir, data.get("name"), float(data.get("at") or 0))})
                if action == "delete":
                    return self._json({"assets": scene.delete_asset(self.out_dir, data.get("name"))})
            except (ValueError, OSError) as exc:
                return self._json({"error": str(exc)}, 400)
            return self._json({"assets": scene.list_assets(self.out_dir)})
        elif path == "/api/styles":
            import scene
            action = data.get("action", "list")
            try:
                if action == "save":
                    return self._json({"styles": scene.save_style(self.out_dir, data.get("name"), data.get("style"))})
                if action == "delete":
                    return self._json({"styles": scene.delete_style(self.out_dir, data.get("name"))})
            except ValueError as exc:
                return self._json({"error": str(exc)}, 400)
            return self._json({"styles": scene.load_styles(self.out_dir)})
        elif path == "/api/scene":
            gdir = self._inside(data.get("folder", ""), "grabs", data.get("grab", ""))
            if not gdir or not gdir.is_dir():
                return self._json({"error": "grab not found"}, 404)
            import scene
            action = data.get("action", "load")
            try:
                if action == "load":
                    sc = scene.load(gdir)
                    v = scene.video_footage(gdir)
                    return self._json({"scene": sc or scene.blank(gdir), "saved": sc is not None,
                                       "frames": sum(1 for _ in gdir.glob("f_*.png")),
                                       "unsaved": scene.unsaved_work(gdir),
                                       "video": v and {**v, "fps": float((scene._read(gdir / "grab.json") or {}).get("fps") or 0)},
                                       "fontsheet": (gdir / "fontsheet.json").exists()})
                if action == "beats":  # the song's beats, for timeline markers
                    sc = scene.clean(_no_tracks(data.get("scene")), gdir)
                    m = (sc.get("audio") or {}).get("music")
                    if not m or not (gdir / m["src"]).is_file():
                        raise ValueError("Add a song first (the + on the sound row).")
                    import beats
                    song = gdir / m["src"]  # (remembered until the song file changes)
                    return self._json(scene.cached("beats", song, lambda: beats.beats(song)) or {"error": "No clear beat found in that song."})
                if action == "bring_files":  # pasted layers from another shot: their pictures come along
                    src = self._inside(data.get("from_folder", ""), "grabs", data.get("from_grab", ""))
                    if not src or not src.is_dir():
                        raise ValueError("The shot those layers were copied from isn't there any more.")
                    return self._json({"copied": scene.bring_files(src, gdir, data.get("files"))})
                if action == "waveform":
                    return self._json(scene.waveforms(gdir, scene.clean(_no_tracks(data.get("scene")), gdir)))
                if action == "autosave":
                    return self._json({"version": scene.autosave(gdir, scene.clean(data.get("scene"), gdir))})
                if action == "recover":
                    return self._json({"scene": scene.clean(scene._read(gdir / "scene.autosave.json"), gdir)})
                if action == "versions":
                    return self._json({"versions": scene.versions(gdir)})
                if action == "version":
                    return self._json({"scene": scene.clean(scene.version(gdir, data.get("id")), gdir)})
                if action == "save":
                    sc = scene.clean(data.get("scene"), gdir)
                    scene.save(gdir, sc)
                    return self._json({"ok": True})
                if action == "add_image":
                    return self._json({"src": scene.add_asset(gdir, data.get("name", "image"), data.get("data", ""))})
                if action == "export_settings":
                    st = load_settings(self.out_dir)
                    return self._json({"dest": st.get("export_dir") or str(default_export_dir()),
                                       "formats": st.get("export_formats") or ["mov"], "all": scene.EXPORT_FORMATS})
                if action == "build_font":
                    return self._json(build_font_job(gdir, data))
                if action == "open_export":
                    target = export_target(load_settings(self.out_dir).get("export_dir") or default_export_dir())
                    target.mkdir(parents=True, exist_ok=True)
                    open_in_file_manager(target)
                    return self._json({"ok": True})
                if action == "track":
                    sc = scene.clean(data.get("scene"), gdir)
                    tid = str(data.get("track") or "")
                    scene.save(gdir, sc)

                    def fn(job):
                        kind = next((("following the surface" if k.get("mode") == "surface" else "following the points" if k.get("points") else "following the area") for k in sc["tracks"] if k.get("id") == tid), "following the area")
                        job.update(stage=kind, percent=0)
                        def prog(f):
                            if job.get("cancel"):  # (Stop pressed: the tracker gives up at its next progress tick)
                                raise RuntimeError("Stopped.")
                            job.update(percent=int(f * 100))
                        n = scene.track_job(gdir, sc, tid, prog)
                        return f"tracked {n} frames"
                    run = one_at_a_time(str(gdir), fn)
                    if not run:
                        return self._json({"error": "Busy with this scene: wait for it to finish."}, 409)
                    return self._json({"job": background_job(f"Studio track {gdir.name}", run)})
                if action == "behind":  # what passes in front of a surface (drawings on it go behind that)
                    sc = scene.clean(data.get("scene"), gdir)
                    tid = str(data.get("track") or "")

                    def fn(job):
                        job.update(stage="reading the depth", percent=0)

                        def prog(f):
                            if job.get("cancel"):
                                raise RuntimeError("Stopped.")
                            job.update(percent=int(f * 100))
                        job["result"] = scene.behind_job(gdir, sc, tid, prog)
                        return "done"
                    run = one_at_a_time(str(gdir), fn)
                    if not run:
                        return self._json({"error": "Busy with this scene: wait for it to finish."}, 409)
                    return self._json({"job": background_job(f"Studio behind {gdir.name}", run)})
                if action == "hero_layer":  # a Dolly take's heroes as an outline / glow / in-front layer
                    sc = scene.clean(data.get("scene"), gdir)
                    if not sc.get("dolly"):
                        return self._json({"error": "Link the Dolly take first (File ▸ Dolly take)."}, 400)
                    take = sc["dolly"]["dir"]
                    args = {k: data.get(k) for k in ("mode", "color", "width", "glow")}

                    def fn(job):
                        job.update(stage="drawing the heroes' frames", percent=0)
                        job["result"] = scene.hero_layer(gdir, take, on_progress=lambda f: job.update(percent=int(f * 100)), **args)
                        return f"{job['result']['seq']['n']} frames"
                    return self._json({"job": background_job(f"Studio heroes {gdir.name}", fn)})
                if action in ("shots", "shot_new", "shot_trim", "shot_split", "shot_cuts", "shot_order"):
                    return self._json(self._shots(gdir, action, data))
                if action == "capcut_projects":
                    return self._json({"projects": presets.capcut.projects()})
                if action == "capcut_undo":  # right after adding to a project: put it back as it was
                    pdir = presets.capcut.project_dir(data.get("project"))
                    bdir = self.out_dir / CAPCUT_BACKUPS / pdir.name / Path(str(data.get("backup"))).name
                    if not bdir.is_dir():
                        raise ValueError("That backup isn't there any more.")
                    with CAPCUT_LOCK:
                        presets.capcut.restore(pdir, bdir)
                    return self._json({"ok": True})
                if action == "dolly_find":  # the take this project's video was copied from, if it's on this PC
                    import dolly
                    v = scene.video_footage(gdir)
                    info = dolly.find_take(gdir.parent.parent / v["file"]) if v else None
                    return self._json({**info, "name": Path(info["dir"]).name} if info else {"none": True})
                if action == "dolly_link":  # check a Dolly take before the page links it to the scene
                    import dolly
                    try:
                        info = dolly.link_info(data.get("path"))
                    except dolly.DollyError as exc:
                        return self._json({"error": str(exc)}, 400)
                    meta = scene._read(gdir / "grab.json") or {}
                    vf = round((float(meta.get("end") or 0) - float(meta.get("start") or 0)) * float(meta.get("fps") or 0))
                    note = ""
                    if not info["exr"]:
                        note = "No depth EXRs in this take: re-export with Depth master + EXR sequence (float) ticked to place surfaces."
                    elif vf and abs(vf - info["frames"]) > 2 and float(meta.get("start") or 0) == 0:
                        note = f"Heads up: the camera has {info['frames']} frames but this footage has about {vf}. Use the take's own video (Shot.mp4), untrimmed."
                    return self._json({**info, "name": Path(info["dir"]).name, "note": note})
                if action == "dolly_timing":  # the Speed window: where the linked take's camera keys land, its export speed
                    import dolly
                    if not (data.get("scene") or {}).get("dolly"):
                        return self._json({"error": "Link the Dolly take first (File ▸ Link a Dolly take)."}, 400)
                    meta = scene._read(gdir / "grab.json") or {}
                    try:
                        return self._json(dolly.timing(data["scene"]["dolly"]["dir"], float(meta.get("fps") or 60),
                                                       float(meta.get("start") or 0)))
                    except (dolly.DollyError, OSError, ValueError, KeyError) as exc:
                        return self._json({"error": str(exc)}, 400)
                if action == "track_cancel":  # stop a running track job (the tracker cleans up after itself)
                    job = JOBS.get(str(data.get("job") or ""))
                    if not job or not str(job.get("title", "")).startswith("Studio track"):
                        return self._json({"error": "No such tracking job."}, 404)
                    job["cancel"] = True
                    return self._json({"ok": True})
                if action == "track_result":
                    tid = "".join(ch for ch in str(data.get("track") or "") if ch.isalnum() or ch in "-_")
                    res = scene._read(gdir / "tracks" / f"{tid}.json")
                    if not res:
                        return self._json({"error": "No result for that track yet."}, 404)
                    if "corners" in res:  # a surface tracker
                        return self._json({"plane": res["corners"], "quality": res.get("quality"), "lost": res.get("lost")})
                    return self._json({"motion": scene._clean_camera(res.get("motion")), "paths": res.get("paths"),
                                       "lost": res.get("lost")})
                if action in ("vectorize", "remove_bg"):
                    import vision
                    try:
                        src = (gdir / str(data.get("src") or "")).resolve()
                        ok = gdir.resolve() in src.parents and src.is_file()
                    except (OSError, ValueError):  # (a name the drive can't take)
                        ok = False
                    if not ok:
                        return self._json({"error": "picture not found"}, 404)
                    if action == "vectorize":
                        return self._json({"shapes": vision.vectorize(src, int(data.get("colours") or 6), float(data.get("detail", 0.5)))})
                    out = gdir / "scene_assets" / f"{src.stem.split('-nobg')[0][:40]}-nobg-{scene.new_id()[:8]}.png"
                    out.parent.mkdir(exist_ok=True)
                    vision.remove_background(src, out, data.get("mode") or "auto", data.get("colour"),
                                             float(data.get("tolerance") or 30), float(data.get("soft") or 1.5))
                    return self._json({"src": f"scene_assets/{out.name}"})
                if action == "render_begin":
                    return self._json(self._render_begin(gdir, data))
                if action == "render_end":
                    sess = renderer.take(data.get("sid"))
                    if not sess:
                        return self._json({"error": "That render isn't running any more."}, 404)
                    try:
                        msg = sess.end()
                    except renderer.AfterStepError as exc:  # (the video exists: don't delete it)
                        return self._json({"error": str(exc)}, 500)
                    except Exception:
                        sess.cancel()
                        raise
                    return self._json({"message": msg, **getattr(sess, "extra", {})})
                if action == "render_cancel":
                    sess = renderer.take(data.get("sid"))
                    if sess:
                        sess.cancel()
                    return self._json({"ok": True})
            except ValueError as exc:
                return self._json({"error": str(exc)}, 400)
            return self._json({"error": "unknown action"}, 400)
        else:
            self.send_error(404)

    def _upload(self, length):
        """Your own recording into the library: its own folder, then grab frames / 🎬 studio as usual.
        Streamed to disk in 1 MB pieces, so a big file never has to fit in memory."""
        from urllib.parse import parse_qs
        name = Path(parse_qs(urlparse(self.path).query).get("name", ["video.mp4"])[0]).name
        ext = Path(name).suffix.lower()
        if ext not in VIDEO_EXT or length <= 0:
            self.rfile.read(min(length, 1 << 20))
            return self._json({"error": f"Shtudio takes {', '.join(sorted(VIDEO_EXT))} files."}, 400)
        stem = safe_name(Path(name).stem)
        folder = self.out_dir / f"{stem} (my video)"
        n = 2
        while folder.exists():
            folder = self.out_dir / f"{stem} (my video {n})"
            n += 1
        folder.mkdir(parents=True)
        dst = folder / f"{stem}{ext}"
        try:
            self._receive(dst, length)
        except (ConnectionError, OSError) as exc:
            shutil.rmtree(folder, ignore_errors=True)
            return self._json({"error": str(exc)}, 400)
        return self._json({"folder": folder.name, "media": dst.name})

    def _upload_music(self, length):
        """A song for the Studio's timeline (a timing guide; exports stay silent): into the grab's scene_assets."""
        from urllib.parse import parse_qs
        import scene
        q = parse_qs(urlparse(self.path).query)
        gdir = self._inside(q.get("folder", [""])[0], "grabs", q.get("grab", [""])[0])
        name = Path(q.get("name", ["music.mp3"])[0]).name
        ext = Path(name).suffix.lower()
        if not gdir or not gdir.is_dir() or ext not in scene.AUDIO_EXT or length <= 0:
            self.rfile.read(min(max(length, 0), 1 << 20))
            return self._json({"error": f"Pick a song file ({', '.join(sorted(scene.AUDIO_EXT))})."}, 400)
        d = gdir / "scene_assets"
        d.mkdir(exist_ok=True)
        dst = d / f"{safe_name(Path(name).stem, 40)}-{scene.new_id()}{ext}"
        try:
            self._receive(dst, length)
            if not scene.has_audio(dst):
                raise ValueError("no sound found in that file")
        except (ConnectionError, OSError, ValueError) as exc:
            dst.unlink(missing_ok=True)
            return self._json({"error": str(exc)}, 400)
        return self._json({"src": f"scene_assets/{dst.name}", "duration": scene.media_duration(dst)})

    def _upload_media(self, length):
        """A picture, GIF or video clip dropped on the Studio: becomes an image layer's file(s) (scene.add_media)."""
        from urllib.parse import parse_qs
        import scene
        q = parse_qs(urlparse(self.path).query)
        gdir = self._inside(q.get("folder", [""])[0], "grabs", q.get("grab", [""])[0])
        name = Path(q.get("name", ["image.png"])[0]).name
        ext = Path(name).suffix.lower()
        if not gdir or not gdir.is_dir() or ext not in scene.MEDIA_EXT or length <= 0:
            self.rfile.read(min(max(length, 0), 1 << 20))
            return self._json({"error": f"Drop a picture, GIF or video ({', '.join(sorted(scene.MEDIA_EXT))})."}, 400)
        tmp = gdir / f".upload-{scene.new_id()}{ext}"
        try:
            self._receive(tmp, length, limit=4 << 30)
            return self._json(scene.add_media(gdir, tmp, name))
        except (ConnectionError, OSError, ValueError, subprocess.SubprocessError) as exc:
            tmp.unlink(missing_ok=True)
            return self._json({"error": str(exc)}, 400)

    def _serve_file(self, rel):
        target = self._inside(rel)
        if not target or not target.is_file():
            return self.send_error(404)
        size = target.stat().st_size
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if target.suffix in (".txt", ".vtt", ".description", ".json", ".md"):
            ctype = "text/plain; charset=utf-8"
        start, end = 0, size - 1
        rng = self.headers.get("Range")
        m = re.match(r"bytes=(\d*)-(\d*)", rng or "")
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else size - 1
            else:
                start = max(0, size - int(m.group(2)))
            end = min(end, size - 1)
            if start > end:  # a range past the end of the file
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                return self.end_headers()
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        try:
            with open(target, "rb") as fh:
                fh.seek(start)
                remaining = end - start + 1
                while remaining > 0:
                    chunk = fh.read(min(1 << 20, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass


def app_browser():
    """Chrome or Edge on this PC (for the Studio's own window), or None."""
    import shutil
    if os.name != "nt":
        return shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("microsoft-edge")
    roots = [os.environ.get(k) for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
    for rel in (r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe"):
        for r in roots:
            if r and (Path(r) / rel).is_file():
                return str(Path(r) / rel)
    return None


def open_window(url, out_dir, tab=False):
    """The Studio in its own window: Chrome / Edge app mode (no tabs or address bar, its own taskbar entry and
    remembered size). A normal browser tab if neither is installed, or with --tab."""
    exe = None if tab else app_browser()
    if not exe:
        return webbrowser.open(url)
    profile = Path(out_dir) / ".studio-window"  # its own little profile: the window keeps its size and place
    spawn([exe, f"--app={url}", f"--user-data-dir={profile}", "--window-size=1600,950",
           "--no-first-run", "--no-default-browser-check"])


def _mark_capcut(gdir):
    """Note on the shot that it went to CapCut (the shot strip shows it, and "changed since" after a later save).
    Under the folder's write lock, like a trim's grab.json write, so neither loses the other's change."""
    import scene
    f, thumb = Path(gdir) / "grab.json", Path(gdir) / "thumb.jpg"
    try:
        with scene._folder_lock(gdir):
            meta = json.loads(f.read_text(encoding="utf-8"))
            fresh = thumb.exists() and thumb.stat().st_mtime >= f.stat().st_mtime
            meta["capcut_at"] = time.time()
            scene._write(f, meta)
            if fresh:  # (the shot's picture didn't change: keep it, rather than making it again on the next load)
                os.utime(thumb)
    except (OSError, ValueError):
        pass


class AppServer(ThreadingHTTPServer):
    # Windows' SO_REUSEADDR lets a second copy share the port (requests then go to either): there, a second start
    # must fail instead, so it can open the copy that's already running
    allow_reuse_address = os.name != "nt"


def main():
    ap = argparse.ArgumentParser(description="Shtudio")
    ap.add_argument("-o", "--out", default=str(Path.home() / "Downloads" / "VidGrab"), help="library folder")
    ap.add_argument("--port", type=int, default=8766)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--tab", action="store_true", help="open in a normal browser tab, not Shtudio's own window")
    args = ap.parse_args()
    out = Path(args.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    Handler.out_dir = out
    try:
        server = AppServer(("127.0.0.1", args.port), Handler)
    except OSError:  # started twice (double-clicked again): just show the one that's already running
        url = f"http://127.0.0.1:{args.port}"
        print(f"Shtudio is already running at {url}: opening it. (Close this window.)")
        if not args.no_browser:
            open_window(url, out, args.tab)
        return
    url = f"http://127.0.0.1:{args.port}"
    print(f"Shtudio running at {url}  (library: {out})\nPress Ctrl+C to stop.")
    if not args.no_browser:
        threading.Timer(0.6, lambda: open_window(url, out, args.tab)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nBye!")


if __name__ == "__main__":
    main()
