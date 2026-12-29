# {NAME}

**Free, local tools for making gameplay videos: hand-drawn callouts that stick to the game world, a sound-effect library, and a YouTube idea scout.** Built for Deadlock, and it works with any footage.

<!-- demo GIF: docs/demo.gif (drawing on a wall that stays put while the camera moves) -->

Everything runs on your own PC, in its own window, with no account, upload or subscription. Each app is a small
Python program with a browser-based interface.

| App | What it does | Start |
|---|---|---|
| **{NAME}** | Draw and animate over your clips: pen with pressure, text, pictures, keyframes, styles. Track a surface (a wall, the floor, a sign) and your drawings stick to it in perspective. Freeze frames, shots, and export to a transparent overlay, a finished video, or straight into a CapCut project. | `start-shtudio.bat` (all three) or `studio/start-windows.bat` |
| **{NAME} Sounds** | Your own sound-effect library, like Splice for your files: instant search, packs, tags, favourites, waveforms, previews as you arrow through the list, and Freesound search that keeps each sound's licence. | `sounds/start-windows.bat` |
| **{NAME} Scout** | What's working in your niche on YouTube right now: views per day, outliers compared with each channel's normal, and the title words, lengths and upload times the winners share. | `scout/start-windows.bat` |

## Install (Windows)
1. Install **Python 3.10+** from python.org. Tick **"Add python.exe to PATH"** on the installer's first screen.
2. Install **ffmpeg**: open PowerShell and run `winget install ffmpeg` ({NAME} and {NAME} Sounds use it).
3. Download this repo (Code ▸ Download ZIP), unzip it, and double-click `start-shtudio.bat`: it starts all three apps and opens the launcher
   (your projects; Sounds and Scout open from it in their own windows). The first start installs the packages (about 80 MB)
   into a private folder. Each app's own `start-windows.bat` still starts it alone.

The apps open in Chrome or Edge app mode, which gives them their own window. Add `--tab` to use a normal tab.
They share one library folder (`Downloads\VidGrab` by default; change it with `-o <folder>`).

Mac and Linux: run `python shtudio.py` (all three), or `python studio_app.py` (after `pip install -r studio/requirements.txt`),
`python sounds_app.py` or `python scout_app.py` in the app's folder.

## {NAME} highlights
- **Surface tracking:** mark four corners of a wall or floor. {NAME} follows them through the clip in perspective, and anything you draw on that surface sticks to it.
- **Deadlock Dolly takes:** link a take exported by [Deadlock Dolly](https://github.com/cravvnn/deadlock-dolly) (camera + depth). Surfaces are then placed with the game's own camera, which is exact and needs no tracking. **Heroes from Dolly** puts an outline or glow on the heroes, or draws them in front of your callouts so a drawing goes behind whoever walks past.
- **Freeze frames** (`F`): hold the footage for a callout, then carry on.
- **Callout pack and Deadlock icons:** circles, arrows, underlines, map pings, counting damage numbers and labels. Hero, item and ability icons are downloaded once from the Deadlock wiki, so no game art ships here.
- **Export:** a transparent overlay (.mov, .webm or PNG frames), a finished video, or a CapCut project with the overlay and freezes already laid out.

## Development
- Each app has its tests: `cd studio && python -m pytest -q`, and the same for `sounds` and `scout`. Studio tests need `pip install -r studio/requirements-dev.txt` and `python -m playwright install chromium`.
- Code map: `shtudio.py` (starts all three), `studio/studio_app.py` (server), `scene.py` (scene data, shots, tracking jobs), `vision.py` (trackers),
  `renderer.py` (frames to files), `dolly.py`, `capcut.py` / `presets.py`, and `web/studio-src/` (the page, in ordered parts).
- See [CONTRIBUTING.md](CONTRIBUTING.md). Contributions are welcome. Please keep it light.

## Licence
MIT. See [LICENSE](LICENSE). Fonts and other bundled parts have their own licences, listed in [THIRD-PARTY.md](THIRD-PARTY.md).
Deadlock is a trademark of Valve Corporation. This is a fan-made tool and is not affiliated with Valve.
