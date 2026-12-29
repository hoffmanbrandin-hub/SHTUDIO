"""Write a Shtudio bundle (made by tools/bundle.py, or the claude.ai project doc studio-pending-bundle.txt saved as a
file) onto this folder: every file in full, plus the deletions it lists. Then run the quick tests.

    python apply_bundle.py bundle.txt            (from B:\\Vidgrab)
    python apply_bundle.py bundle.txt --check    (only show what would change)"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MARK = re.compile(r"^===== (FILE|DELETE): (.+?) =====\r?\n", re.M)


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    with open(sys.argv[1], encoding="utf-8", newline="") as fh:  # (keeps Windows line endings, e.g. .bat files)
        text = fh.read()
    check = "--check" in sys.argv
    marks = list(MARK.finditer(text))
    if not marks:
        sys.exit("[X] No '===== FILE: ... =====' lines in that file: is it a bundle?")
    wrote = deleted = same = 0
    for i, m in enumerate(marks):
        kind, rel = m.group(1), m.group(2).strip().replace("\\", "/")
        dst = (ROOT / rel).resolve()
        if ROOT != dst and ROOT not in dst.parents:
            sys.exit(f"[X] {rel} points outside this folder: refusing")
        if kind == "DELETE":
            if dst.exists():
                print(f"  delete {rel}")
                if not check:
                    dst.unlink()
                deleted += 1
            continue
        body = text[m.end(): marks[i + 1].start() if i + 1 < len(marks) else len(text)]
        crlf_doc = m.group(0).endswith("\r\n")  # (the whole bundle got Windows line endings, e.g. saved from Notepad)
        if crlf_doc and body.endswith("\r\n"):
            body = body[:-2]
        elif body.endswith("\n"):
            body = body[:-1]  # the separator newline tools/bundle.py adds after every file
        if dst.is_file() and open(dst, encoding="utf-8", errors="replace", newline="").read() == body:
            same += 1
            continue
        print(f"  write  {rel}")
        if not check:
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(body, "utf-8", newline="")
        wrote += 1
    print(f"{'Would write' if check else 'Wrote'} {wrote} files, {'would delete' if check else 'deleted'} {deleted}, {same} already up to date.")
    if not check and (wrote or deleted):
        venv = ROOT / "studio" / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
        py = str(venv) if venv.exists() else sys.executable  # (the apps' own Python has numpy, OpenCV... for the tests)
        sys.exit(subprocess.call([py, str(ROOT / "run_tests.py")]))


if __name__ == "__main__":
    main()
