"""Heroes from a Dolly take's Players layer (ProRes 4444 alpha): outline, glow and heroes-in-front layers that
follow the footage frame by frame (through freeze frames too)."""
import asyncio
import subprocess

import cv2
import numpy as np
import pytest

import scene
from conftest import post

W, H, N, FPS = 320, 180, 30, 30


def _players(take):
    """A take's players/players.mov: a 'hero' (a filled circle) crossing the frame, everything else transparent."""
    (take / "players").mkdir(parents=True)
    frames = []
    for i in range(N):
        f = np.zeros((H, W, 4), np.uint8)
        cv2.circle(f, (40 + i * 8, 90), 25, (40, 80, 200, 255), -1)
        frames.append(f)
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{W}x{H}", "-r", str(FPS),
                          "-i", "-", "-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le",
                          str(take / "players" / "players.mov")], stdin=subprocess.PIPE)
    p.stdin.write(b"".join(f.tobytes() for f in frames))
    p.stdin.close()
    p.wait()


def test_hero_layers(tmp_path):
    take = tmp_path / "Shot"
    _players(take)
    g = tmp_path / "g"
    g.mkdir()
    for mode in ("outline", "glow", "front"):
        r = scene.hero_layer(g, take, mode, color="#ff0000", width=24, glow=0)  # (24 px at 1920 wide = 4 px here)
        q = r["seq"]
        assert q["n"] == N and q["foot"] and q["fps"] == FPS and r["w_pct"] == 100
        im = cv2.imread(str(g / q["dir"] / "0011.png"), cv2.IMREAD_UNCHANGED)  # frame 10: hero at x = 120
        assert im.shape == (H, W, 4)
        a = im[..., 3]
        if mode == "front":
            assert a[90, 120] > 200 and a[90, 200] == 0 and abs(int(im[90, 120, 2]) - 200) < 20  # the hero itself
        else:
            assert a[90, 120] < 30, "nothing drawn over the hero"
            ring = int(a[90, 146:151].max())
            assert ring > 120 and a[90, 300] < 10, (mode, ring)  # just outside the hero (edge at x = 145); nothing far away
            assert tuple(im[90, 147, :3]) == (0, 0, 255)
    with pytest.raises(ValueError, match="Players"):
        scene.hero_layer(g, tmp_path, "outline")
    sc = scene.clean({"layers": [{"id": "h", "type": "image", "src": r["src"], "seq": r["seq"], "w_pct": 100}]}, g)
    assert sc["layers"][0]["seq"]["foot"] is True


def test_heroes_in_the_studio(server, tmp_path):
    """Layer ▸ Heroes from Dolly makes the layer; its frame follows the footage, and holds during a freeze."""
    from test_dolly import _take
    pytest.importorskip("playwright.async_api")
    from playwright.async_api import async_playwright
    take = _take(tmp_path)
    _players(take)
    _, r = post(server, "/api/new_scene", {"name": "Hero", "width": W, "height": H, "fps": FPS})
    g = tmp_path / "lib" / r["folder"] / "grabs" / r["grab"]
    for i in range(N):
        cv2.imwrite(str(g / f"f_{i:05d}.png"), np.full((H, W, 3), 90, np.uint8))
    url = f"{server}/static/studio.html?folder={r['folder']}&grab={r['grab']}"

    async def main():
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1400, "height": 900})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.on("dialog", lambda d: asyncio.ensure_future(d.accept(str(take)) if d.type == "prompt" else d.accept()))
            await pg.goto(url)
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            await pg.click('#menus .mt:text-is("File")')
            await pg.click('#menus .menu.open .mi:has-text("Dolly take")')
            await pg.wait_for_function("document.getElementById('toast').textContent.includes('Linked Dolly take')")
            await pg.click('#menus .mt:text-is("Effects")')
            await pg.click('#menus .menu.open .mi:has-text("Heroes from Dolly")')
            await pg.select_option("#hr-mode", "front")
            assert await pg.is_hidden("#hr-width-row")
            await pg.click("#hr-go")
            await pg.wait_for_function("document.getElementById('toast').textContent.includes('Heroes in front added')", timeout=60000)
            L = (await pg.evaluate("window.studioTest.scene()"))["layers"][-1]
            assert L["name"] == "Heroes in front" and L["seq"]["foot"] and L["seq"]["n"] == N
            idx = lambda t: pg.evaluate(f"window.studioTest.seqIndex({t})")  # noqa: E731
            assert await idx(0.5) == 15
            await pg.evaluate("window.studioTest.seek(0.3)")
            await pg.keyboard.press("f")  # freeze 2 s at 0.3 s: the heroes hold on frame 9
            assert await idx(1.5) == 9 and await idx(2.2) == 9 and await idx(2.5) == 15  # (freeze: 0.3–2.3 s)
            assert not errs, errs
            await b.close()

    asyncio.run(main())
