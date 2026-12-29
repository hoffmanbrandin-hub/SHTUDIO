"""Shtudio Scout (was Idea Scout): what's working in your niche on YouTube right now (YouTube Data API; nothing is downloaded).

    python scout_app.py            -> opens http://127.0.0.1:8769 in its own window
"""
import argparse
import json
import os
import subprocess
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

import scout

WEB = Path(__file__).resolve().parent / "web"
STATIC_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8"}


class Handler(BaseHTTPRequestHandler):
    store: scout.Store = None
    api = scout.API
    job = {"running": False, "say": "", "error": None, "file": None}
    _lock = threading.Lock()

    def log_message(self, *a):
        pass

    def _send(self, body, ctype, code=200, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, d, code=200):
        self._send(json.dumps(d).encode(), "application/json", code)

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
        u = urlparse(self.path)
        try:
            if u.path == "/" or u.path.startswith("/static/"):
                name = "scout.html" if u.path == "/" else unquote(u.path[len("/static/"):])
                f = (WEB / name).resolve()
                if f.parent != WEB or f.suffix not in STATIC_TYPES or not f.is_file():
                    return self.send_error(404)
                return self._send(f.read_bytes(), STATIC_TYPES[f.suffix])
            if u.path == "/api/state":
                st = self.store
                s = dict(st.d["settings"])
                has_key = bool(s.pop("key", ""))
                return self._json({"settings": s, "has_key": has_key, "quota": st.quota(), "quota_max": scout.DAILY_QUOTA,
                                   "scans": st.scans(), "ideas": st.d["ideas"], "job": self.job, "heroes": len(st.heroes())})
            self.send_error(404)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:  # noqa: BLE001 - always answer, never leave the page waiting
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

    def do_POST(self):
        if not self._host_ok():
            return
        origin = self.headers.get("Origin")
        if origin and urlparse(origin).netloc != self.headers.get("Host"):
            return self._json({"error": "Not allowed"}, 403)
        try:
            d = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            if not isinstance(d, dict):
                raise ValueError("Expected a JSON object.")
            self._action(d)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except ValueError as exc:
            self._json({"error": str(exc)}, 400)
        except Exception as exc:  # noqa: BLE001
            self._fail(exc)

    def _action(self, d):
        st, a = self.store, d.get("action")
        if a == "settings":
            with st.lock:  # (a scan saving the quota at the same moment)
                s = st.d["settings"]
                if "key" in d:
                    s["key"] = str(d["key"]).strip()
                if d.get("query") is not None:
                    s["query"] = str(d["query"]).strip()[:100] or "deadlock"
                if d.get("days") is not None:
                    s["days"] = _int(d["days"], s.get("days", 30), 1, 365)
                if d.get("pages") is not None:
                    s["pages"] = _int(d["pages"], s.get("pages", 3), 1, 6)
                if d.get("baselines") is not None:
                    s["baselines"] = bool(d["baselines"])
                st.save()
            return self._json({"ok": True})
        if a == "scan":
            return self._json(self._start_scan())
        if a == "load":
            return self._json(st.load_scan(str(d.get("file") or "")))
        if a == "patterns":
            res = st.load_scan(str(d.get("file") or ""))
            vs = res["videos"]
            if d.get("kind") == "long":
                vs = [v for v in vs if v["secs"] >= 240]
            elif d.get("kind") == "short":
                vs = [v for v in vs if v["secs"] < 240]
            score = d.get("score") if d.get("score") in ("x_normal", "x_subs", "per_day") else "x_normal"
            return self._json(scout.patterns(vs, st.heroes(), _int(d.get("tz"), 0, -840, 840), score))
        if a == "idea":
            v = d.get("video")
            if not isinstance(v, dict) or not isinstance(v.get("id"), str):
                raise ValueError("No video given.")
            note = d.get("note")
            return self._json({"ideas": st.set_idea(v, bool(d.get("on", True)), str(note)[:2000] if note is not None else None)})
        if a == "csv":
            body = scout.csv_text(st.load_scan(str(d.get("file") or ""))["videos"]).encode("utf-8-sig")
            return self._send(body, "text/csv; charset=utf-8", extra={"Content-Disposition": 'attachment; filename="scout.csv"'})
        self._json({"error": "unknown action"}, 400)

    def _start_scan(self):
        st, job = self.store, self.job
        with self._lock:
            if job["running"]:
                return {"job": job}
            s = st.d["settings"]
            if not s.get("key"):
                raise scout.ScoutError("Add your free YouTube Data API key first (the YouTube key button, top right).")
            need = scout.scan_cost(s["pages"], s.get("baselines", True))
            if st.quota() + need > scout.DAILY_QUOTA:
                raise scout.ScoutError(f"This scan needs about {need} units and only {scout.DAILY_QUOTA - st.quota()} are left today "
                                       "(resets at midnight Pacific). Try fewer pages.")
            job.update(running=True, say="Starting…", error=None, file=None)

        def run():
            try:
                yt = scout.YouTube(s["key"], self.api, ledger=st.spend)
                res = scout.scan(yt, s["query"], s["days"], s["pages"], s["baselines"],
                                 on_progress=lambda m: job.update(say=m))
                job["file"] = st.save_scan(res)
                job["say"] = f"Done: {len(res['videos'])} videos, {res['units']} units." + (
                    f" Today's quota ran out, so it stopped early ({' and '.join(res['cut'])})." if res.get("cut") else "")
            except scout.ScoutError as exc:
                job["error"] = str(exc)
            except Exception as exc:  # noqa: BLE001 (shown to the user instead of a silent dead scan)
                job["error"] = f"Scan failed: {exc}"
            finally:
                st.save()
                job["running"] = False
        threading.Thread(target=run, daemon=True).start()
        return {"job": job}


def _int(v, default, lo, hi):
    """A whole number from the page, kept in range (anything odd: the default)."""
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError, OverflowError):
        return default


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
    subprocess.Popen([exe, f"--app={url}", f"--user-data-dir={Path(out_dir) / '.scout-window'}", "--window-size=1300,850",
                      "--no-first-run", "--no-default-browser-check"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class AppServer(ThreadingHTTPServer):
    # Windows' SO_REUSEADDR lets a second copy share the port (requests then go to either): there, a second start
    # must fail instead, so it can open the copy that's already running
    allow_reuse_address = os.name != "nt"


def main():
    ap = argparse.ArgumentParser(description="Shtudio Scout")
    ap.add_argument("-o", "--out", default=str(Path.home() / "Downloads" / "VidGrab"), help="library folder")
    ap.add_argument("--port", type=int, default=8769)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--tab", action="store_true")
    args = ap.parse_args()
    out = Path(args.out).expanduser()
    Handler.store = scout.Store(out)
    try:
        server = AppServer(("127.0.0.1", args.port), Handler)
    except OSError:  # started twice (double-clicked again): just show the one that's already running
        url = f"http://127.0.0.1:{args.port}"
        print(f"Shtudio Scout is already running at {url}: opening it. (Close this window.)")
        if not args.no_browser:
            open_window(url, out, args.tab)
        return
    url = f"http://127.0.0.1:{args.port}"
    print(f"Shtudio Scout running at {url}  (scans: {Handler.store.dir})\nPress Ctrl+C to stop.")
    if not args.no_browser:
        threading.Timer(0.6, lambda: open_window(url, out, args.tab)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nBye!")


if __name__ == "__main__":
    main()
