"""Shtudio Sort on fake Deadlock clips: a top bar of 12 portraits with yours highlighted."""
import os
import zlib
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import clipsort  # noqa: E402

W, H = 1280, 720
HEROES = ["Haze", "Abrams", "Seven", "Vindicta", "Lash", "Pocket", "Mirage", "Ivy", "Dynamo", "Kelvin", "Wraith", "Yamato", "Paige"]
CAL = {"rows": [{"box": [0.25, 0.01, 0.45, 0.075], "count": 6}, {"box": [0.55, 0.01, 0.75, 0.075], "count": 6}]}


def art(name, size=64):
    """A made-up portrait per hero (its own colours and shapes)."""
    rng = np.random.default_rng(zlib.crc32(name.encode()) if name != "skin" else 99)
    im = np.full((size, size, 3), rng.integers(30, 200, 3), np.uint8)
    for _ in range(5):
        c = tuple(int(v) for v in rng.integers(0, 255, 3))
        p = tuple(int(v) for v in rng.integers(0, size, 2))
        cv2.circle(im, p, int(rng.integers(size // 8, size // 3)), c, -1, cv2.LINE_AA)
    cv2.rectangle(im, tuple(int(v) for v in rng.integers(0, size, 2)), tuple(int(v) for v in rng.integers(0, size, 2)),
                  tuple(int(v) for v in rng.integers(0, 255, 3)), -1)
    return im


def frame(mine, team, hud=True, seed=0):
    rng = np.random.default_rng(seed)
    fr = cv2.GaussianBlur(rng.integers(0, 255, (H, W, 3), dtype=np.uint8), (0, 0), 6)
    if not hud:
        return fr
    for i, (x0, y0, x1, y1) in enumerate(clipsort.slot_boxes(CAL, W, H)):
        name = team[i]
        w, h = x1 - x0 - 2, y1 - y0 - 2
        fr[y0 + 1:y1 - 1, x0 + 1:x1 - 1] = cv2.resize(art(name), (w, h), interpolation=cv2.INTER_AREA)
        col = (40, 200, 255) if i == mine else (60, 60, 60)
        cv2.rectangle(fr, (x0 + 1, y0 + 1), (x1 - 2, y1 - 2), col, 4)
    return fr


def make_clip(path, mine_name, seed, hud=True):
    rng = np.random.default_rng(seed)
    others = [h for h in HEROES if h != mine_name]
    rng.shuffle(others)
    slot = int(rng.integers(0, 12))
    team = others[:12]
    team.insert(slot, mine_name)
    vw = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (W, H))
    for t in range(20):
        vw.write(frame(slot, team, hud, seed * 100 + t))
    vw.release()


@pytest.fixture
def world(tmp_path):
    lib = tmp_path / "lib"
    icons = lib / ".vidgrab-kit" / "heroes"
    icons.mkdir(parents=True)
    for h in HEROES:  # (wiki style: round with see-through corners, named like the wiki's files)
        im = cv2.cvtColor(art(h, 96), cv2.COLOR_BGR2BGRA)
        mask = np.zeros((96, 96), np.uint8)
        cv2.circle(mask, (48, 48), 48, 255, -1)
        im[:, :, 3] = mask
        cv2.imwrite(str(icons / f"{h} MM.png"), im)
    cv2.imwrite(str(icons / "Map Walker.png"), art("walker"))  # (not a hero: ignored)
    clips = tmp_path / "Medal" / "Clips" / "Deadlock"
    clips.mkdir(parents=True)
    make_clip(clips / "haze 1.mp4", "Haze", 1)
    make_clip(clips / "haze 2.mp4", "Haze", 2)
    make_clip(clips / "abrams.mp4", "Abrams", 3)
    make_clip(clips / "menu.mp4", "Haze", 4, hud=False)
    HEROES.append("skin")  # (a modded look nobody has an icon for)
    make_clip(clips / "skin 1.mp4", "skin", 5)
    make_clip(clips / "skin 2.mp4", "skin", 6)
    HEROES.remove("skin")
    return tmp_path, clips, tmp_path / "Clips by hero", lib


def folders(out):
    return {d.name: sorted(p.name for p in d.iterdir() if p.suffix == ".mp4") for d in out.iterdir() if d.is_dir() and d.name != ".shtudio-sort"}


def test_hero_names():
    assert clipsort.hero_name("Haze MM") == "Haze"
    assert clipsort.hero_name("Minimap Mo and Krill") == "Mo and Krill"
    assert clipsort.hero_name("Map Walker") is None


def test_finds_your_portrait():
    team = HEROES[:12]
    crop, clear = clipsort.find_mine(frame(4, team), CAL)
    ref = clipsort.slot_boxes(CAL, W, H)[4]
    assert crop is not None and crop.shape[:2] == (ref[3] - ref[1], ref[2] - ref[0])
    assert clipsort.find_mine(frame(0, team, hud=False), CAL)[0] is None


def test_sorts_learns_and_undoes(world):
    tmp, clips, out, lib = world
    clipsort.run(clips, out, CAL, lib, log=lambda *_: None)
    f = folders(out)
    assert f["Haze"] == ["haze 1.mp4", "haze 2.mp4"]
    assert f["Abrams"] == ["abrams.mp4"]
    assert f[clipsort.NO_HUD] == ["menu.mp4"]
    assert f["_New look 1"] == ["skin 1.mp4", "skin 2.mp4"] and (out / "_New look 1" / "look.png").is_file()
    assert os.path.samefile(out / "Haze" / "haze 1.mp4", clips / "haze 1.mp4")  # (a link, not a copy)
    assert (out / "report.html").is_file()

    # you name the new look; a new clip of it goes straight there
    (out / "_New look 1").rename(out / "Haze (maid skin)")
    HEROES.append("skin")
    make_clip(clips / "skin 3.mp4", "skin", 7)
    HEROES.remove("skin")
    clipsort.run(clips, out, CAL, lib, log=lambda *_: None)
    assert folders(out)["Haze (maid skin)"] == ["skin 1.mp4", "skin 2.mp4", "skin 3.mp4"]

    # a deleted link stays deleted
    (out / "Abrams" / "abrams.mp4").unlink()
    clipsort.run(clips, out, CAL, lib, log=lambda *_: None)
    assert folders(out)["Abrams"] == []

    clipsort.undo(out, log=lambda *_: None)
    assert not folders(out) and all((clips / n).is_file() for n in ("haze 1.mp4", "skin 3.mp4"))


def test_without_icons_it_groups_and_learns(world):
    tmp, clips, out, lib = world
    clipsort.run(clips, out, CAL, tmp / "nolib", log=lambda *_: None)
    f = folders(out)
    groups = sorted(v for k, v in f.items() if k.startswith("_New look"))
    assert groups == [["abrams.mp4"], ["haze 1.mp4", "haze 2.mp4"], ["skin 1.mp4", "skin 2.mp4"]]


def test_dry_run_changes_nothing(world):
    tmp, clips, out, lib = world
    out.mkdir()
    (out / "x").mkdir()
    clipsort.run(clips, out, CAL, lib, dry=True, log=lambda *_: None)
    assert folders(out) == {"x": []}
