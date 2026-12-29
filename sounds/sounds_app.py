"""Shtudio Sounds: a local sound-effect library (like MyInstants / Splice, but your own files).

    python sounds_app.py            -> opens http://127.0.0.1:8768 in its own window
    python sounds_app.py --tab      -> in a normal browser tab
"""
import argparse
import json
import mimetypes
import os
import subprocess
import sys
import tempfile
import threading
import webbrowser
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

import sounds

WEB = Path(__file__).resolve().parent / "web"
STATIC_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
                ".svg": "image/svg+xml"}
AUDIO_TYPES = {".mp3": "audio/mpeg", ".wav": "audio/wav", ".ogg": "audio/ogg", ".opus": "audio/ogg", ".flac": "audio/flac",
               ".m4a": "audio/mp4", ".aac": "audio/aac", ".aif": "audio/aiff", ".aiff": "audio/aiff", ".wma": "audio/x-ms-wma"}
WAVE_RATE = 100  # the big waveform: values per second
_waves = OrderedDict()  # key -> peaks (the last 64 sounds looked at)
_waves_lock = threading.Lock()
_wave_slots = threading.Semaphore(2)


def spawn(cmd, **kw):
    """Start a helper program (file manager, browser window) without waiting for it, and wait for it in the
    background instead: on Linux / Mac a finished program nobody waits for stays behind as a zombie process,
    one more for every click."""
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
    if hasattr(p, "wait"):  # (tests stand in a fake Popen)
        threading.Thread(target=p.wait, daemon=True, name="reap-helper").start()
    return p


def reveal(path):
    """Show a file selected in Explorer / Finder (to drag it into CapCut from there)."""
    path = str(path)
    if sys.platform.startswith("win"):
        spawn(["explorer", "/select,", path])  # noqa: S607
    elif sys.platform == "darwin":
        spawn(["open", "-R", path])  # noqa: S607
    else:
        spawn(["xdg-open", str(Path(path).parent)])  # noqa: S607


class Handler(BaseHTTPRequestHandler):
    lib: sounds.Library = None
    scanning = {"running": False, "done": 0, "total": 0, "result": None}

    def log_message(self, *a):
        pass

    # ---- plumbing
    def _send(self, body, ctype, code=200, headers=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, d, code=200):
        self._send(json.dumps(d).encode(), "application/json", code)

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
        except Exception as exc:  # noqa: BLE001 - always answer, never leave the page waiting
            self._fail(exc)

    def do_POST(self):
        if not self._host_ok():
            return
        if not self._same_origin():
            return self._json({"error": "Not allowed"}, 403)
        try:
            self._post()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except ValueError as exc:
            self._json({"error": str(exc)}, 400)
        except Exception as exc:  # noqa: BLE001
            self._fail(exc)

    def _fail(self, exc):
        import traceback
        traceback.print_exc()
        bad = isinstance(exc, (TypeError, KeyError, AttributeError, OverflowError))
        try:
            self._json({"error": f"That request had a missing or wrong value ({exc})." if bad else f"Something went wrong: {exc}"},
                       400 if bad else 500)
        except OSError:
            pass

    # ---- GET
    def _get(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/" or u.path.startswith("/static/"):
            name = "sounds.html" if u.path == "/" else unquote(u.path[len("/static/"):])
            f = (WEB / name).resolve()
            if f.parent != WEB or f.suffix not in STATIC_TYPES or not f.is_file():
                return self.send_error(404)
            return self._send(f.read_bytes(), STATIC_TYPES[f.suffix])
        if u.path == "/api/overview":
            return self._json(dict(self.lib.overview(), scanning=self.scanning))
        if u.path == "/api/search":
            try:
                mx = float(q.get("max") or 0)
            except ValueError:
                mx = 0
            return self._json(self.lib.search(q.get("q", ""), q.get("pack") or None, q.get("tag") or None,
                                              q.get("fav") == "1", mx if mx > 0 else None, q.get("sort", "name")))
        if u.path == "/api/wave":
            f = self.lib.file_of(q.get("key", ""))
            if not f:
                return self._json({"error": "That sound is gone."}, 404)
            return self._json({"rate": WAVE_RATE, "peaks": wave_of(q["key"], f)})
        if u.path == "/api/file":  # (the desktop app drags the real file into CapCut)
            f = self.lib.file_of(q.get("key", ""))
            return self._json({"path": str(f)}) if f else self._json({"error": "That sound is gone."}, 404)
        if u.path == "/audio":
            f = self.lib.file_of(q.get("key", ""))
            if not f:
                return self.send_error(404)
            return self._file(f, download=q.get("dl") == "1")
        self.send_error(404)

    def _file(self, f, download=False):
        """A sound file, with byte ranges (the browser seeks in it when you click the waveform)."""
        size = f.stat().st_size
        ctype = AUDIO_TYPES.get(f.suffix.lower()) or mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        start, end = 0, size - 1
        rng = self.headers.get("Range", "")
        code = 200
        if rng.startswith("bytes="):
            a, _, b = rng[6:].split(",")[0].partition("-")
            try:
                start = int(a) if a else max(0, size - int(b))
                end = min(int(b), size - 1) if a and b else size - 1
            except ValueError:
                start, end = 0, size - 1
            if start >= size or start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            code = 206
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if download:
            self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(f.name)}")
        self.end_headers()
        with open(f, "rb") as fh:
            fh.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = fh.read(min(left, 1 << 16))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    # ---- POST
    def _post(self):
        u = urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        if u.path == "/api/upload":
            return self._upload(parse_qs(u.query).get("name", ["sound.wav"])[0], length)
        if u.path != "/api/action":
            return self.send_error(404)
        d = json.loads(self.rfile.read(length) or b"{}")
        if not isinstance(d, dict):
            raise ValueError("Expected a JSON object.")
        lib, a = self.lib, d.get("action")
        if a == "scan":
            return self._json(self._scan())
        if a == "fav":
            lib.set_fav(str(d.get("key", "")), bool(d.get("on")))
            return self._json({"ok": True})
        if a == "tags":  # {tags: [...]} replaces them; {add: [...]} / {remove: [...]} change the ones it has now
            lists = {}
            for f in ("tags", "add", "remove"):
                v = d.get(f)
                if v is not None and not isinstance(v, list):
                    raise ValueError("Tags should be a list.")
                lists[f] = [t for t in v or [] if isinstance(t, (str, int, float))]
            return self._json({"tags": lib.set_tags(str(d.get("key", "")), lists["tags"] if "tags" in d else None,
                                                    lists["add"], lists["remove"])})
        if a == "add_folder":
            lib.add_folder(str(d.get("path") or "").strip().strip('"'))
            return self._json(self._scan())
        if a == "remove_folder":
            return self._json({"folders": lib.remove_folder(str(d.get("path") or ""))})
        if a == "reveal":
            f = lib.file_of(str(d.get("key") or ""))
            if not f:
                raise ValueError("That sound is gone.")
            reveal(f)
            return self._json({"ok": True, "path": str(f)})
        if a == "open_library":
            reveal(lib.root / sounds.DB_NAME)
            return self._json({"ok": True, "path": str(lib.root)})
        if a == "settings":
            key = str(d.get("freesound_key", "")).strip()
            with sounds._lock:
                if key:
                    lib.db["settings"]["freesound_key"] = key
                else:
                    lib.db["settings"].pop("freesound_key", None)
            lib.save()
            return self._json({"ok": True})
        if a == "credits":
            keys = d.get("keys")
            return self._json({"lines": lib.credits([str(k) for k in keys] if isinstance(keys, list) else None)})
        if a == "freesound_search":
            mx = d.get("max")
            return self._json(lib.freesound_search(str(d.get("q") or ""), _int(d.get("page"), 1, 1, 100),
                                                   float(mx) if isinstance(mx, (int, float)) and 0 < mx < 3600 else None,
                                                   api=getattr(self, "freesound_api", sounds.FREESOUND)))
        if a == "freesound_save":
            if not isinstance(d.get("result"), dict):
                raise ValueError("Nothing to save.")
            key = lib.freesound_save(d["result"])
            return self._json({"key": key, "sound": lib.item(key)})
        self._json({"error": "unknown action"}, 400)

    def _scan(self):
        return {"scanning": start_scan(self.lib, self.scanning)}

    def _upload(self, name, length):
        """Sound files and .zip packs dropped on the window: copied into the library's own folder."""
        if length <= 0 or length > 2 << 30:
            self.rfile.read(min(max(length, 0), 1 << 20))
            raise ValueError("That file is empty or too big.")
        fd, tmp = tempfile.mkstemp(dir=self.lib.root, suffix=".part")
        try:
            with os.fdopen(fd, "wb") as f:
                left = length
                while left:
                    chunk = self.rfile.read(min(left, 1 << 20))
                    if not chunk:
                        raise ValueError("The upload stopped part-way.")
                    f.write(chunk)
                    left -= len(chunk)
            n = self.lib.import_file(Path(name).name, tmp)
        finally:
            Path(tmp).unlink(missing_ok=True)
        start_scan(self.lib, self.scanning)  # (in the background: a big pack takes a while to read)
        return self._json({"added": n, "scanning": True})


def _int(v, default, lo, hi):
    """A whole number from the page, kept in range (anything odd: the default)."""
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError, OverflowError):
        return default


def wave_of(key, f):
    """The big waveform of one sound (the last 64 are kept). At most two are worked out at once: arrowing quickly
    through a list asks for one per row, and each can start an ffmpeg."""
    with _waves_lock:
        if key in _waves:
            _waves.move_to_end(key)
            return _waves[key]
    with _wave_slots:
        pk = sounds.peaks(f, WAVE_RATE)
    with _waves_lock:
        _waves[key] = pk
        while len(_waves) > 64:
            _waves.popitem(last=False)
    return pk


_scan_state_lock = threading.Lock()


def start_scan(lib, st):
    """Index the folders in the background (the first scan of a big Splice folder takes a while). Two windows (or a
    drop + a click) asking at the same moment start one scan, plus one more pass if it was already running."""
    with _scan_state_lock:
        if st["running"]:
            st["again"] = True  # (a folder or files added during a scan: scan once more when this one ends)
            return st
        st.update(running=True, done=0, total=0, result=None, again=False)

    def run():
        try:
            while True:
                st["result"] = lib.scan(lambda i, n: st.update(done=i, total=n))
                with _scan_state_lock:
                    if not st.pop("again", False):
                        st["running"] = False
                        break
        except Exception as exc:  # noqa: BLE001 (shown in the side bar instead of a scan that seems to run forever)
            st["result"] = {"error": str(exc)}
            raise
        finally:
            with _scan_state_lock:
                st["running"] = False
    threading.Thread(target=run, daemon=True).start()
    return st


def app_browser():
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
    exe = None if tab else app_browser()
    if not exe:
        return webbrowser.open(url)
    profile = Path(out_dir) / ".sounds-window"
    spawn([exe, f"--app={url}", f"--user-data-dir={profile}", "--window-size=1100,800",
           "--no-first-run", "--no-default-browser-check"])


class AppServer(ThreadingHTTPServer):
    # Windows' SO_REUSEADDR lets a second copy share the port (requests then go to either): there, a second start
    # must fail instead, so it can open the copy that's already running
    allow_reuse_address = os.name != "nt"


def main():
    ap = argparse.ArgumentParser(description="Shtudio Sounds")
    ap.add_argument("-o", "--out", default=str(Path.home() / "Downloads" / "VidGrab"), help="library folder")
    ap.add_argument("--port", type=int, default=8768)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--tab", action="store_true")
    args = ap.parse_args()
    out = Path(args.out).expanduser()
    Handler.lib = sounds.Library(out)
    try:
        server = AppServer(("127.0.0.1", args.port), Handler)
    except OSError:  # started twice (double-clicked again): just show the one that's already running
        url = f"http://127.0.0.1:{args.port}"
        print(f"Shtudio Sounds is already running at {url}: opening it. (Close this window.)")
        if not args.no_browser:
            open_window(url, out, args.tab)
        return
    url = f"http://127.0.0.1:{args.port}"
    print(f"Shtudio Sounds running at {url}  (sounds: {Handler.lib.root})\nPress Ctrl+C to stop.")
    start_scan(Handler.lib, Handler.scanning)  # pick up sounds added since last time
    if not args.no_browser:
        threading.Timer(0.6, lambda: open_window(url, out, args.tab)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nBye!")


if __name__ == "__main__":
    main()
