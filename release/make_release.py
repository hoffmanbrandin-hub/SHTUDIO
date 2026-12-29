"""Build the public repo folder from the apps in B:\\Vidgrab (Shtudio, Shtudio Sounds, Shtudio Scout).

    python make_release.py            -> release\\out\\<repo>  (clean copy, personal data scrubbed, tests run)
    python make_release.py --no-tests

Never edits the apps themselves. Change NAME / AUTHOR / REPO below once the app has its name: every
README, the LICENSE and the window titles pick it up. Then `git init` in the out folder (or let --git do it)."""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

NAME = "Shtudio"          # the app's public name
AUTHOR = "hoffmvn"        # copyright holder shown in LICENSE (a handle is fine)
REPO = "shtudio"          # GitHub repo name: github.com/<user>/<REPO>
YEAR = "2026"

HERE = Path(__file__).resolve().parent          # B:\Vidgrab\release
ROOT = HERE.parent                              # B:\Vidgrab
APPS = ["studio", "sounds", "scout"]
ROOT_FILES = ["shtudio.py", "start-shtudio.bat"]  # files next to the app folders that ship too
SKIP_DIRS = {"__pycache__", ".pytest_cache", ".venv", ".git", "node_modules", ".studio-window", ".sounds-window", ".scout-window"}
SKIP_FILES = {"studio-pending-bundle.txt", "studio.js"}  # studio/web/studio.js is a stale leftover (never served)
SKIP_EXT = {".pyc", ".log", ".tmp-test"}

# personal data that must never be published: (pattern, replacement), applied to every text file
SCRUB = [
    (r"[A-Za-z]:(/|\\\\|\\)Users\1brand\1", r"C:\1Users\1you\1"),       # Windows user folder, any slash style
    (r"E:/YOUTUBE!/MEDALCLIPS/Clips/Deadlock/MedalTVDeadlock\d+\.mp4", "C:/Users/you/Videos/clip.mp4"),
    (r"MedalTVDeadlock\d+", "clip"),
    (r"Iron Golem\.png", "picture.png"),
    (r"Iron Golem", "picture"),
    (r'"device_id"\s*:\s*"[0-9a-f]{32}"', '"device_id":"00000000000000000000000000000000"'),
    (r"@hoffclips", "@yourchannel"),
]
# after scrubbing, none of these may be left anywhere (the build fails if one is)
FORBIDDEN = [r"Users[/\\]+brand", r"f4457ec2b4972f79323a854f9aab58ae", r"MEDALCLIPS", r"hoffclips"]
TEXT_EXT = {".py", ".js", ".mjs", ".html", ".css", ".json", ".md", ".txt", ".bat", ".tmp", ".yml", ".toml", ".cfg", ""}


def is_text(f):
    if f.suffix.lower() not in TEXT_EXT:
        return False
    try:
        f.read_text("utf-8")
        return True
    except (UnicodeDecodeError, OSError):
        return False


def scrub(text):
    for pat, rep in SCRUB:
        text = re.sub(pat, rep, text)
    return text


def copy_app(src, dst):
    for dirpath, dirnames, files in os.walk(src):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        rel = Path(dirpath).relative_to(src)
        for name in files:
            f = Path(dirpath) / name
            if name in SKIP_FILES or f.suffix.lower() in SKIP_EXT:
                continue
            out = dst / rel / name
            out.parent.mkdir(parents=True, exist_ok=True)
            if is_text(f):
                t = f.read_text("utf-8")
                out.write_text(scrub(t), "utf-8", newline="")
            else:
                shutil.copy2(f, out)


def fill(text):
    return text.replace("{NAME}", NAME).replace("{AUTHOR}", AUTHOR).replace("{REPO}", REPO).replace("{YEAR}", YEAR)


def check(out):
    """No personal data, no Valve art, no font without a licence, every JSON still valid."""
    problems = []
    for f in out.rglob("*"):
        if not f.is_file() or ".git" in f.parts:
            continue
        rel = f.relative_to(out).as_posix()
        if is_text(f):
            t = f.read_text("utf-8")
            for pat in FORBIDDEN:
                if re.search(pat, t):
                    problems.append(f"personal data left ({pat}): {rel}")
            if f.suffix == ".json" and t.strip():  # (CapCut writes some empty .json files)
                try:
                    json.loads(t)
                except ValueError as exc:
                    problems.append(f"broken JSON after scrubbing: {rel} ({exc})")
        if f.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".mov", ".vpk", ".exr"} and "fixtures" not in f.parts:
            problems.append(f"media file in the repo (Valve art / footage must not ship): {rel}")
        if f.suffix.lower() in {".ttf", ".otf"}:
            lic = f.parent / "FONT-LICENSES.txt"
            if not lic.is_file() or f.stem.split("-")[0].lower() not in re.sub(r"\s", "", lic.read_text("utf-8")).lower():
                problems.append(f"font without a licence line in FONT-LICENSES.txt: {rel}")
    for need in ["LICENSE", "README.md", "THIRD-PARTY.md", "studio/fonts/OFL.txt", "studio/fonts/Apache-2.0.txt"]:
        if not (out / need).is_file():
            problems.append(f"missing {need}")
    return problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-tests", action="store_true")
    ap.add_argument("--git", action="store_true", help="git init + first commit in the out folder")
    ap.add_argument("--root", default=str(ROOT), help="folder holding studio, sounds, scout")
    ap.add_argument("--out", default=str(HERE / "out"))
    a = ap.parse_args()
    root, out = Path(a.root), Path(a.out) / REPO
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for app in APPS:
        if not (root / app).is_dir():
            sys.exit(f"[X] {root / app} not found")
        copy_app(root / app, out / app)
    for name in ROOT_FILES:  # the one-click start for all three apps
        if (root / name).is_file():
            (out / name).write_text(scrub((root / name).read_text("utf-8")), "utf-8", newline="")
    # repo files (README, LICENSE, ...) with the name filled in
    for f in (HERE / "repo-files").rglob("*"):
        if f.is_file():
            dst = out / f.relative_to(HERE / "repo-files")
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(fill(f.read_text("utf-8")), "utf-8", newline="")
    problems = check(out)
    if problems:
        print("[X] Not ready to publish:\n  " + "\n  ".join(problems))
        sys.exit(1)
    print(f"[ok] {out}: clean (no personal paths or IDs, no media, every font licensed)")
    if not a.no_tests:
        for app in APPS:
            print(f"--- tests: {app}")
            r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=out / app)
            if r.returncode:
                sys.exit(f"[X] {app} tests failed in the release copy")
        for d in out.rglob("__pycache__"):
            shutil.rmtree(d, ignore_errors=True)
    if a.git:
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=out, check=True)
        subprocess.run(["git", "add", "-A"], cwd=out, check=True)
        subprocess.run(["git", "commit", "-q", "-m", f"{NAME}: first public release"], cwd=out, check=True)
        print("[ok] git repo made. Push: create an empty repo on GitHub, then\n"
              f"     git remote add origin https://github.com/<you>/{REPO}.git && git push -u origin main")
    print(f"Done. Look through {out} before publishing.")


if __name__ == "__main__":
    main()
