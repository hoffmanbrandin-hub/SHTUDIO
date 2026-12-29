"""Make a bundle: every file changed since a git commit, as one text file that can be carried to the PC
(through the claude.ai project) and written there with apply_bundle.py. For when the PC can't `git pull`.

    python tools/bundle.py                 changes since the tag pc-baseline  -> bundle.txt
    python tools/bundle.py <ref> <out>     changes since <ref>

Format: '===== FILE: <path> =====' then the file's exact text plus one separator newline; '===== DELETE: <path> ====='
for files that were removed. Binary files (fonts, pictures) are listed but must be copied another way."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def git(*a):
    return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, check=True).stdout


def main():
    ref = sys.argv[1] if len(sys.argv) > 1 else "pc-baseline"
    out = Path(sys.argv[2] if len(sys.argv) > 2 else ROOT / "bundle.txt")
    head = git("rev-parse", "--short", "HEAD").strip()
    changes = [l.split("\t") for l in git("diff", "--name-status", "--no-renames", ref, "HEAD").splitlines()]
    parts, binary = [], []
    for st, path in changes:
        if st == "D":
            parts.append(f"===== DELETE: {path} =====\n")
            continue
        try:
            with open(ROOT / path, encoding="utf-8", newline="") as fh:  # (keeps Windows line endings, e.g. .bat files)
                text = fh.read()
        except UnicodeDecodeError:
            binary.append(path)
            continue
        parts.append(f"===== FILE: {path} =====\n{text}\n")  # (one separator newline, always: apply removes exactly it)
    hdr = (f"# Shtudio bundle: changes from {ref} to {head} ({len(parts)} files). Paths are relative to B:\\Vidgrab.\n"
           f"# Apply on the PC: python apply_bundle.py <this file>   (writes every file in full, deletes the DELETE ones)\n")
    if binary:
        hdr += "# Binary files not included (copy them separately): " + ", ".join(binary) + "\n"
    out.write_text(hdr + "\n" + "".join(parts), "utf-8", newline="")
    print(f"{out}: {len(parts)} files, {out.stat().st_size // 1024} KB" + (f", {len(binary)} binary skipped" if binary else ""))


if __name__ == "__main__":
    main()
