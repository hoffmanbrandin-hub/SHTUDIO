"""Dec 26 editing batch: layer cut / copy / paste (also into another shot), split, trim start / end, spotlight."""
import asyncio

import presets
import scene
from conftest import post


def test_scene_keeps_in_and_spot(tmp_path):
    sc = scene.clean({"width": 640, "height": 360, "layers": [
        {"id": "a", "type": "stroke", "points": [[1, 1, 0.5, None], [9, 9, 0.5, None]], "closed": True, "in": 0.5, "out": 2,
         "spot": {"dark": 3, "feather_pct": -1}},
        {"id": "b", "type": "text", "text": "x", "box_pct": [1, 1, 2, 2], "spot": {"dark": 0.5}}]}, tmp_path)
    a, b = sc["layers"]
    assert a["in"] == 0.5 and a["spot"] == {"dark": 1, "feather_pct": 0} and "spot" not in b
    L = {"draw": {"start": 1, "end": 2}, "in": 1.5, "keys": {}}
    scene._shift_layer(L, 1)
    assert L["in"] == 2.5
    native, baked = presets.capcut_split({"layers": [{"id": "i", "type": "image", "visible": True, "src": "x.png", "keys": {}, "rest": {}, "in": 1}]})
    assert not native and baked  # (a trimmed start: the overlay cuts it exactly)


def test_bring_files(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    (a / "scene_assets" / "clip1").mkdir(parents=True)
    (a / "scene_assets" / "p.png").write_bytes(b"png")
    (a / "scene_assets" / "clip1" / "0001.png").write_bytes(b"f")
    (tmp_path / "secret.txt").write_text("no")
    b.mkdir()
    n = scene.bring_files(a, b, ["scene_assets/p.png", "scene_assets/clip1", "../secret.txt", "missing.png"])
    assert n == 2 and (b / "scene_assets" / "p.png").read_bytes() == b"png" and (b / "scene_assets" / "clip1" / "0001.png").exists()
    assert not (b.parent / "secret.txt").read_text() == "" and not (b / "secret.txt").exists()


def test_editing_in_the_studio(server, tmp_path):
    _, r1 = post(server, "/api/new_scene", {"name": "One", "width": 640, "height": 360})
    _, r2 = post(server, "/api/new_scene", {"name": "Two", "width": 640, "height": 360})

    async def main():
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1600, "height": 1000})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.on("dialog", lambda d: asyncio.ensure_future(d.accept()))
            await pg.goto(f"{server}/static/studio.html?folder={r1['folder']}&grab={r1['grab']}")
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            ev = pg.evaluate
            sc = lambda: ev("window.studioTest.scene()")  # noqa: E731

            async def stroke(a, c):
                await pg.mouse.move(*a)
                await pg.mouse.down()
                await pg.mouse.move(*c, steps=6)
                await pg.mouse.up()
            await pg.keyboard.press("p")
            await stroke((600, 300), (700, 320))
            await pg.keyboard.press("v")
            lid = (await sc())["layers"][0]["id"]
            await ev("id => window.studioTest.select(id)", lid)
            # trim: Q at 0.4 hides it before 0.4, W at 2 ends it
            await ev("window.studioTest.seek(0.4)")
            await pg.keyboard.press("q")
            await ev("window.studioTest.seek(2)")
            await pg.keyboard.press("w")
            L = (await sc())["layers"][0]
            assert L["in"] == 0.4 and L["out"] == 2
            assert await pg.locator(".lane .cuthead").count() == 1
            # split at 1: two layers, the first ends at 1, the second starts at 1 and keeps the end
            await ev("window.studioTest.seek(1)")
            await pg.keyboard.press("Control+Shift+d")
            a, c = (await sc())["layers"]
            assert a["out"] == 1 and c["in"] == 1 and c["out"] == 2 and c["id"] != a["id"]
            await pg.keyboard.press("Control+z")
            assert len((await sc())["layers"]) == 1
            await ev("id => window.studioTest.select(id)", lid)
            # cut / paste here at 1.5 (the timing moves with the playhead)
            await pg.keyboard.press("Control+x")
            assert not (await sc())["layers"]
            await ev("window.studioTest.seek(1.5)")
            await pg.keyboard.press("Control+v")
            await pg.wait_for_function("window.studioTest.scene().layers.length === 1")
            P = (await sc())["layers"][0]
            assert P["id"] != lid and abs(P["draw"]["start"] - 1.5) < 0.02 and abs(P["in"] - (0.4 + 1.5 - L["draw"]["start"])) < 0.02
            # copy, then paste into the other shot
            await pg.keyboard.press("Control+a")
            await pg.keyboard.press("Control+c")
            await pg.keyboard.press("Control+s")
            await pg.wait_for_timeout(300)
            await pg.goto(f"{server}/static/studio.html?folder={r2['folder']}&grab={r2['grab']}")
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            await ev("window.studioTest.seek(0)")
            await pg.keyboard.press("Control+v")
            await pg.wait_for_function("window.studioTest.scene().layers.length === 1")
            # spotlight: everything outside it gets darker (on a white picture that fills the frame)
            import cv2
            import numpy as np
            png = tmp_path / "white.png"
            cv2.imwrite(str(png), np.full((360, 640, 3), 255, np.uint8))
            await pg.set_input_files("#f-image", str(png))
            await pg.wait_for_function("window.studioTest.scene().layers.length === 2", timeout=15000)
            px = lambda fx, fy: ev("""([fx, fy]) => { const c = document.getElementById('cv'), g = c.getContext('2d');  // noqa: E731
                const r = c.getBoundingClientRect(), k = c.width / r.width, [x, y] = window.studioTest.toScreen(fx * 100, fy * 100);
                const d = g.getImageData(Math.round((x - r.left) * k), Math.round((y - r.top) * k), 1, 1).data;
                return d[0] + d[1] + d[2]; }""", [fx, fy])
            img = (await sc())["layers"][-1]["id"]
            await ev("window.studioTest.seek(1.5)")
            await pg.wait_for_timeout(150)
            bx = await ev("id => window.studioTest.box(id)", img)
            ox, oy = (bx[0] + 6) / 640, (bx[1] + bx[3]) / 720  # (box in scene px: its left edge, half way down)
            before = [await px(ox, oy), await px(0.5, 0.5)]
            await ev("window.studioTest.seek(1)")
            await pg.click("#menus .mt:text-is('Effects')")
            await pg.click("#menus .menu.open .mi:has-text('Spotlight')")
            S = (await sc())["layers"][-1]
            assert S["spot"]["dark"] > 0 and S["closed"]
            await ev("window.studioTest.seek(1.5)")
            await pg.wait_for_timeout(150)
            after = [await px(ox, oy), await px(0.5, 0.5)]
            assert before[0] > 300 and after[0] < before[0] * 0.5 and after[1] > before[1] - 30, (before, after)  # dark outside, clear inside
            assert not errs, errs
            await b.close()
    asyncio.run(main())
