"""One command for every app's tests.

    python run_tests.py            quick: everything that doesn't drive a browser, all apps, in parallel (~10 s)
    python run_tests.py full       every test, all apps, in parallel (~1-2 min)
    python run_tests.py robot      the click-everything robot on the Studio (~15 min)
    python run_tests.py full studio      (any mode, one app: studio / sounds / scout / sort)

Parallel runs need pytest-xdist (in studio/requirements-dev.txt); without it the tests just run one at a time."""
import importlib.util
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APPS = ["studio", "sounds", "scout", "sort"]


def main():
    args = sys.argv[1:]
    mode = next((a for a in args if a in ("quick", "full", "robot")), "quick")
    apps = [a for a in args if a in APPS] or APPS
    if not importlib.util.find_spec("pytest"):  # (a PC without the test tools: the update itself is done)
        print("Tests skipped: pytest isn't installed for this Python (fine for everyday use).")
        return 0
    if mode == "robot":
        return subprocess.call([sys.executable, "tools/click_everything.py"], cwd=ROOT / "studio")
    par = ["-n", str(min(4, os.cpu_count() or 2))] if importlib.util.find_spec("xdist") else []
    sel = ["-m", "not ui"] if mode == "quick" else []
    failed, t0 = [], time.time()
    for app in apps:
        d = ROOT / app
        if not (d / "tests").is_dir():
            continue
        print(f"--- {app} ({mode})", flush=True)
        # Sounds and Scout are small: one process each is faster than starting workers
        extra = par if app == "studio" else []
        if subprocess.call([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *sel, *extra, "tests"], cwd=d):
            failed.append(app)
    print(f"=== {time.time() - t0:.0f} s: " + (f"FAILED in {', '.join(failed)}" if failed else "all passed"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
