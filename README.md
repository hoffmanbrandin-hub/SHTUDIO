# Shtudio

Draw and animate over your clips, plus **Sounds** (your sound library), **Scout** (what's working on YouTube) and
**Sort** (Deadlock clips into hero folders).

- **Use it:** install the newest `Shtudio-Setup-….exe` from Releases. Python and ffmpeg are inside it.
- **Run the code instead:** `start-shtudio.bat` (needs Python and ffmpeg).
- **Tests:** `python run_tests.py full`. They also run on GitHub for every push.
- **Desktop app:** `desktop/` is a thin Electron window around the same apps. A new version: `git tag v1.0.1 && git push --tags`;
  GitHub builds the installer, tries it out and adds it to Releases.
- **Code maps:** `studio/README.md`, `sounds/README.md`, `scout/README.md`, `sort/README.md`.
