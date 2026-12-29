"""Collect what the installed app needs next to it, into desktop/runtime (Windows, run by the GitHub workflow):

    python   python.org's small "embeddable" Python plus the packages in studio/requirements.txt
    ffmpeg   ffmpeg + ffprobe (BtbN's GPL build: x264, VP9, ProRes)
    app      shtudio.py and the three apps, without tests

    python build_runtime.py             everything (use the same Python version as PY below)
    python build_runtime.py --app-only  just the apps (after a code change)"""
import io
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

PY = "3.13.9"
PYTHON = f"https://www.python.org/ftp/python/{PY}/python-{PY}-embed-amd64.zip"
FFMPEG = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl-shared.zip"
HERE = Path(__file__).resolve().parent
ROOT, OUT = HERE.parent, HERE / "runtime"
SKIP = shutil.ignore_patterns("__pycache__", "*.pyc", ".venv", "tests", "tools", "design", ".gitignore", "*.bat",
                              "requirements*.txt", ".*-window")


def fetch(url):
    print("  " + url, flush=True)
    with urllib.request.urlopen(url, timeout=120) as r:
        return zipfile.ZipFile(io.BytesIO(r.read()))


def fresh(name):
    d = OUT / name
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    return d


def apps():
    d = fresh("app")
    shutil.copy2(ROOT / "shtudio.py", d)
    for name in ("studio", "sounds", "scout"):
        shutil.copytree(ROOT / name, d / name, ignore=SKIP)


def python():
    if sys.version_info[:2] != tuple(map(int, PY.split(".")[:2])):
        sys.exit(f"[X] Run this with Python {PY[:4]}: the packages have to match the bundled Python.")
    d = fresh("python")
    fetch(PYTHON).extractall(d)
    pth = next(d.glob("python*._pth"))  # which folders it looks for packages in
    pth.write_text(pth.read_text() + "\nLib\\site-packages\n")
    subprocess.run([sys.executable, "-m", "pip", "install", "--no-compile", "--only-binary=:all:", "--target",
                    str(d / "Lib" / "site-packages"), "-r", str(ROOT / "studio" / "requirements.txt")], check=True)


def ffmpeg():
    d = fresh("ffmpeg") / "bin"
    d.mkdir()
    z = fetch(FFMPEG)
    for n in z.namelist():
        name = n.rsplit("/", 1)[-1]
        if "/bin/" in n and name and name != "ffplay.exe":
            (d / name).write_bytes(z.read(n))
        elif name == "LICENSE.txt":
            (d.parent / name).write_bytes(z.read(n))


if __name__ == "__main__":
    apps()
    if "--app-only" not in sys.argv:
        python()
        ffmpeg()
    print(f"[ok] {OUT}: {sum(f.stat().st_size for f in OUT.rglob('*') if f.is_file()) / 1e6:.0f} MB")
