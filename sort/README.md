# Shtudio Sort

Your Deadlock clips sorted into one folder per hero, so you can grab every Haze clip for a Haze video.

## Use it
1. Double-click **Sort clips.bat** (or drag your clips folder onto it).
2. The first time:
   - It asks for your clips folder (Medal's) and remembers it.
   - A window opens to mark the top bar once. Pick a clip, slide to a moment in a match, drag a box over each team's portraits, click your highlighted one, then Save.
3. It reads each clip at 15 %, 50 % and 85 % and finds your highlighted portrait. The hero folders show up in **Clips by hero**, next to your clips folder, and `report.html` there shows what it saw.

## Teaching it (mods, new heroes)
- **Named a look:** a look it doesn't know goes to `_New look 1`, `_New look 2`… with a `look.png` of the portrait. Rename the folder (`Haze`, `Haze (maid skin)`) and run Sort again. From then on, that look goes there.
- **Fixed a mistake:** drag a clip that's in the wrong folder to the right one. The next run learns from it.
- **Deleted a link:** it stays deleted.
- **`_Check these`:** the frames disagreed. `report.html` shows its guess.
- **`_No top bar found`:** menus, replays, the death screen, or other games.

## Safe for Medal
- Your clips are never moved. Each hero folder holds a **hard link**: it looks like a normal file and takes no extra space.
- On a different drive than the clips, it copies instead.
- `--undo` removes all the links. The looks you taught it are kept.

## Options
`python clipsort.py [folder] [-o hero-folders] [--dry-run] [--calibrate] [--undo] [--no-icons]`

- **Hero icons:** it uses the wiki hero icons from Studio's Assets ▸ Deadlock icons. If they aren't downloaded yet, it downloads them itself.
- **Calibration and folders:** kept in `~/.shtudio-sort.json`.
- **What it learned:** kept in `Clips by hero/.shtudio-sort/`.
- **Tests:** `python -m pytest -q tests` (fake clips with a 12-portrait top bar).
