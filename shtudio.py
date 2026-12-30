"""Shtudio: start all three apps in one window and open the launcher (your projects).

    python shtudio.py              Shtudio (8766) + Shtudio Sounds (8768) + Shtudio Scout (8769), then the launcher
    python shtudio.py --tab        the launcher in a normal browser tab
    python shtudio.py -o <folder>  another library folder

Each app is the same server its own start-windows.bat runs, just in one process (one black window to close). Started
twice, it opens the launcher that's already running. If Sounds or Scout can't start (say it's already running on its
own), Shtudio still starts and the launcher says so on that app's button."""
import argparse
import os
import sys
import threading
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
for app in ("scout", "sounds", "studio"):  # each app imports its own modules by name (scene, sounds, scout...)
    sys.path.insert(0, str(ROOT / app))

import studio_app  # noqa: E402

LIBRARY = Path.home() / "Downloads" / "VidGrab"  # (the library keeps its old folder name: your projects are in it)


def answers(url):
    """Whether something answers at url (an app that's already running on its own)."""
    try:
        with urllib.request.urlopen(url, timeout=2):
            return True
    except Exception:  # noqa: BLE001 - any failure means no
        return False


def start_sounds(out, port):
    import sounds
    import sounds_app
    sounds_app.Handler.lib = sounds.Library(out)
    server = sounds_app.AppServer(("127.0.0.1", port), sounds_app.Handler)
    sounds_app.start_scan(sounds_app.Handler.lib, sounds_app.Handler.scanning)  # pick up sounds added since last time
    return server, f"sounds: {sounds_app.Handler.lib.root}"


def start_scout(out, port):
    import scout
    import scout_app
    scout_app.Handler.store = scout.Store(out)
    server = scout_app.AppServer(("127.0.0.1", port), scout_app.Handler)
    return server, f"scans: {scout_app.Handler.store.dir}"


def watch_parent():
    """Stop when the desktop app closes our stdin (it quit or crashed). The pipe is moved out of the way first and
    stdin becomes "nothing": ffmpeg looks at its stdin for key presses, and on Windows that waits for ever while we're
    reading the same pipe, so ffmpeg sent its last frame but never ended (tracking sat at 99%)."""
    pipe = os.dup(0)
    nul = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nul, 0)  # (also what every program we start gets)
    os.close(nul)

    def wait():
        while os.read(pipe, 1024):
            pass
        import tempfile, time, faulthandler
        lf = open(os.path.join(tempfile.gettempdir(), "quit.log"), "a")
        lf.write(f"{int(time.time()*1000) % 1000000} py EOF, exiting; threads={[t.name for t in threading.enumerate()]}\n"); lf.flush()
        os._exit(0)
    threading.Thread(target=wait, daemon=True).start()


def main():
    ap = argparse.ArgumentParser(description="Shtudio: all three apps in one window")
    ap.add_argument("-o", "--out", default=str(LIBRARY), help="library folder")
    ap.add_argument("--port", type=int, default=8766, help="Shtudio's port (Sounds and Scout use the next ones: 8768, 8769)")
    ap.add_argument("--sounds-port", type=int, default=None)
    ap.add_argument("--scout-port", type=int, default=None)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--tab", action="store_true", help="open the launcher in a normal browser tab")
    ap.add_argument("--quit-with-parent", action="store_true", help="stop when stdin closes (the desktop app starts it this way)")
    args = ap.parse_args()
    if args.quit_with_parent:
        watch_parent()
    out = Path(args.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    ports = {"sounds": args.sounds_port or args.port + 2, "scout": args.scout_port or args.port + 3}
    url = f"http://127.0.0.1:{args.port}"

    studio_app.Handler.out_dir = out
    try:
        server = studio_app.AppServer(("127.0.0.1", args.port), studio_app.Handler)
    except OSError:  # started twice (double-clicked again): just show the one that's already running
        print(f"Shtudio is already running at {url}: opening it. (Close this window.)")
        if not args.no_browser:
            studio_app.open_window(url, out, args.tab)
        return

    servers, apps = [server], {}
    for name, start, title in (("sounds", start_sounds, "Shtudio Sounds"), ("scout", start_scout, "Shtudio Scout")):
        app_url = f"http://127.0.0.1:{ports[name]}/"
        apps[name] = {"url": app_url}
        try:
            s, where = start(out, ports[name])
        except OSError as exc:
            if answers(app_url):  # its own start-windows.bat is running it: the launcher's button opens that one
                print(f"{title} is already running at {app_url} (started on its own): using that one.")
            else:
                apps[name]["error"] = f"port {ports[name]} is taken by another program ({exc.strerror or exc})."
                print(f"[!] {title} didn't start: {apps[name]['error']}")
            continue
        except Exception as exc:  # noqa: BLE001 - one app failing must not stop the others
            apps[name]["error"] = str(exc) or exc.__class__.__name__
            print(f"[!] {title} didn't start: {apps[name]['error']}")
            continue
        servers.append(s)
        threading.Thread(target=s.serve_forever, daemon=True, name=f"{name}-server").start()
        print(f"{title} running at {app_url}  ({where})")
    studio_app.Handler.apps = apps

    print(f"Shtudio running at {url}  (library: {out})\nKeep this window open while you use Shtudio. Press Ctrl+C to stop.")
    if not args.no_browser:
        threading.Timer(0.6, lambda: studio_app.open_window(url, out, args.tab)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nBye!")
    finally:
        for s in servers[1:]:
            s.shutdown()


if __name__ == "__main__":
    main()
