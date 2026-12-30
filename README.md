# Shtudio

Draw and animate over your clips, plus **Sounds** (your sound library), **Scout** (what's working on YouTube) and
**Sort** (Deadlock clips into hero folders).

- **Use it:** install the newest `Shtudio-Setup-….exe` from Releases. Python and ffmpeg are inside it.
- **Run the code instead:** `start-shtudio.bat` (needs Python and ffmpeg).
- **Tests:** `python run_tests.py full`. They also run on GitHub for every push.
- **Desktop app:** `desktop/` is a thin Electron window around the same apps. A new version: raise `version` in
  `desktop/package.json`, push, then Actions ▸ desktop ▸ Run workflow with **release** ticked. GitHub builds it, tries it out and
  adds it to Releases; installed copies update themselves from there (the repo has to be public for that).
- **Code maps:** `studio/README.md`, `sounds/README.md`, `scout/README.md`, `sort/README.md`.
