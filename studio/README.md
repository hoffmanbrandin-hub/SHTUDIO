# Shtudio

The main app (it was called VidGrab Studio). Draw and animate over your footage or a blank canvas:
- pen with pressure and QuickShape, text, pictures, GIFs and clips;
- keyframes with a curve editor, Record motion, styles, mattes, groups and skew;
- surface tracking ("Draw on it"), Deadlock Dolly takes and Heroes from Dolly;
- freeze frames and shots;
- the callout pack and Deadlock icons;
- sound, autosave and versions;
- export (transparent .mov, green screen, .webm, PNG frames, or a finished video), straight into CapCut, and handwriting font sheets.

- **Start:** double-click `start-shtudio.bat` in the main folder: it starts Shtudio, Shtudio Sounds and Shtudio Scout together and opens the launcher (your projects) at http://127.0.0.1:8766. `start-windows.bat` in this folder still starts Shtudio on its own. Add `--tab` for a normal browser tab.
- **Launcher:** your projects with a picture of each, **New from video**, **New blank** (Widescreen / Shorts / Square / 4K), **Font sheet**, search, and buttons that open Sounds and Scout in their own windows. Each project opens in its own window.
- **Exports:** go to `Videos\Shtudio exports` until you pick a folder (an existing `Videos\VidGrab animations` folder keeps being used).
- **Library:** the shared `Downloads\VidGrab` folder (change it with `-o <folder>`).
- **One drawing engine:** the page draws the preview *and* every frame of a render. The app only encodes those frames with ffmpeg (`renderer.py`), so a render is exactly what the preview showed. For the finished video, the app adds the footage itself, frame-exact. Keep Shtudio open while it renders.
- **Code map:**
  - `web/studio-src/*.js`: the page's script in ordered parts, served joined as `/static/studio.js`. A file called `web/studio.js` on disk is an old leftover and can be deleted.
  - `web/studio-core.mjs`: keyframe maths.
  - `scene.py`: scene data, cleaning, versions, shots, tracking jobs.
  - `vision.py`: trackers.
  - `renderer.py`: frames to files.
  - `dolly.py`: Dolly takes.
  - `presets.py` and `capcut.py`: CapCut projects.
  - `kit.py` and `kitfetch.py`: the callout pack and Deadlock icons.
  - `fontsheet.py`: fonts.
  - `web/index.html`, `app.js`, `app.css`: the launcher.
  - `../shtudio.py`: starts all three apps in one window.
- **Tests:** `python -m pytest -q`. They need `pip install -r requirements-dev.txt` and `python -m playwright install chromium`.
