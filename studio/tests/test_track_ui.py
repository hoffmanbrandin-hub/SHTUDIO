"""Track to footage, Remove background, Turn into shapes and Assets, used through the Studio page (Playwright)."""
import asyncio

import cv2
import numpy as np
import pytest

from conftest import post

pytest.importorskip("playwright.async_api")
from playwright.async_api import async_playwright  # noqa: E402

W, H, N, STEP = 640, 360, 40, 4  # footage: the picture slides 4 px right per frame


def _footage(g):
    rng = np.random.default_rng(3)
    big = cv2.GaussianBlur((rng.random((H, W * 2, 3)) * 255).astype(np.uint8), (0, 0), 3)
    for i in range(N):
        cv2.imwrite(str(g / f"f_{i:05d}.png"), np.ascontiguousarray(big[:, W - STEP * i: 2 * W - STEP * i]))


def test_track_picture_tools_and_assets(server, tmp_path):
    _, r = post(server, "/api/new_scene", {"name": "Trk", "width": W, "height": H})
    g = tmp_path / "lib" / r["folder"] / "grabs" / r["grab"]
    _footage(g)
    pic = np.full((80, 80, 3), 255, np.uint8)
    cv2.circle(pic, (40, 40), 30, (0, 0, 220), -1)
    cv2.imwrite(str(tmp_path / "dot.png"), pic)
    url = f"{server}/static/studio.html?folder={r['folder']}&grab={r['grab']}"

    async def main():
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1600, "height": 1000})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.on("dialog", lambda d: asyncio.ensure_future(d.accept("Dot ping")))
            await pg.goto(url)
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            layers = lambda: pg.evaluate("window.studioTest.layers()")

            async def stroke(a, c):
                await pg.mouse.move(*a)
                await pg.mouse.down()
                await pg.mouse.move(*c, steps=6)
                await pg.mouse.up()

            async def goto(t):
                await pg.click("#tc"); await pg.keyboard.press("Control+a"); await pg.keyboard.type(str(t)); await pg.keyboard.press("Enter")

            # two strokes on the "wall", both selected, M: drag a box over the wall (a surface tracker), Track
            await pg.keyboard.press("p")
            await stroke((600, 300), (700, 320))
            await stroke((600, 360), (700, 380))
            await pg.keyboard.press("v")
            await pg.keyboard.press("Control+a")
            await pg.keyboard.press("m")
            assert await pg.is_visible("#trackbar") and await pg.input_value("#tp-mode") == "surface"
            await stroke((540, 260), (760, 420))  # the box = 4 corners
            assert await pg.is_enabled("#tp-go")
            await pg.click("#tp-go")
            await pg.wait_for_function("document.getElementById('toast').textContent.includes('Tracked')", timeout=60000)
            sc = await pg.evaluate("window.studioTest.scene()")
            k = sc["tracks"][0]
            assert k["mode"] == "surface" and len(k["plane"]) >= 31 and all(L["follow"] == k["id"] for L in sc["layers"])
            assert await pg.evaluate("document.querySelectorAll('#tl-rows .trow.track').length") == 0, "no separate track row"
            # the footage slides 4 px per frame: after 1 s (30 frames) both strokes have moved 120 px with it
            x0 = [(await pg.evaluate(f"window.studioTest.stagePoints('stroke {i}')"))[0][0] for i in (1, 2)]
            await goto(1)
            x1 = [(await pg.evaluate(f"window.studioTest.stagePoints('stroke {i}')"))[0][0] for i in (1, 2)]
            for a_, b_ in zip(x0, x1):
                assert b_ - a_ == pytest.approx(STEP * 30, abs=1.0), (x0, x1)

            # editing the tracker: M with a pinned layer selected opens it; dragging a corner = a fix
            await pg.keyboard.press("Escape")
            await pg.evaluate(f"window.studioTest.select('{sc['layers'][0]['id']}')")
            await pg.keyboard.press("m")
            assert await pg.input_value("#tp-tracker") == k["id"]
            pts = await pg.evaluate("window.studioTest.trackPts()")
            await stroke(pts[0], (pts[0][0] + 6, pts[0][1] + 6))
            assert "fix" in (await pg.text_content("#tp-go"))
            await pg.click("#tp-cancel")

            # a 1-point tracker for a third stroke
            await goto(0)
            await pg.keyboard.press("p")
            await stroke((300, 500), (360, 520))
            await pg.keyboard.press("v")
            await pg.evaluate("window.studioTest.select(window.studioTest.layers().at(-1).id)")
            await pg.keyboard.press("m")
            await pg.select_option("#tp-tracker", "")
            await pg.select_option("#tp-mode", "one")
            await pg.mouse.click(330, 510)
            await pg.click("#tp-go")
            await pg.wait_for_function("window.studioTest.scene().tracks.length === 2 && !!window.studioTest.scene().tracks[1].motion", timeout=60000)
            await pg.wait_for_function("window.studioTest.layers().at(-1).follow === window.studioTest.scene().tracks[1].id")
            m = (await pg.evaluate("window.studioTest.scene().tracks"))[1]["motion"]
            assert m["x_pct"][30] == pytest.approx(STEP * 30 / W * 100, abs=0.4)
            await pg.click("#tp-cancel")

            # a picture: remove its white background, then turn it into shapes
            await pg.set_input_files("#f-image", str(tmp_path / "dot.png"))
            await pg.wait_for_function("window.studioTest.layers().some(L => L.type === 'image')")
            img = [L for L in await layers() if L["type"] == "image"][0]
            # 3D tilt (Tilt Y 40°): the picture's outline becomes a trapezoid in perspective (one side shorter)
            await pg.evaluate(f"window.studioTest.select('{img['id']}')")
            await pg.fill("#pp-ty", "40")
            await pg.press("#pp-ty", "Enter")
            q = await pg.evaluate(f"window.studioTest.quad('{img['id']}')")
            left, right = abs(q[3][1] - q[0][1]), abs(q[2][1] - q[1][1])
            assert min(left, right) < max(left, right) * 0.9, (left, right)
            await pg.fill("#pp-ty", "0")
            await pg.press("#pp-ty", "Enter")
            await pg.evaluate(f"window.studioTest.select('{img['id']}')")
            await pg.evaluate(f"window.studioTest.openBg('{img['id']}')")
            await pg.click("#bg-go")
            await pg.wait_for_function("window.studioTest.layers().some(L => L.type === 'image' && L.src.includes('-nobg'))")
            await pg.evaluate(f"window.studioTest.openVec('{img['id']}')")
            await pg.click("#vec-go")
            await pg.wait_for_function("window.studioTest.layers().some(L => L.name.includes('shape'))")
            Ls = await layers()
            shapes = [L for L in Ls if "shape" in L["name"]]
            assert shapes and all(S["closed"] and S["fill"] and S["group"] == shapes[0]["group"] for S in shapes)
            assert [L for L in Ls if L["type"] == "image"][0]["visible"] is False

            # save the shapes as an asset, insert it again at 1 s
            await pg.evaluate("window.studioTest.saveAsset()")
            await pg.wait_for_function("document.getElementById('toast').textContent.includes('Saved')")
            await pg.click("#tc"); await pg.keyboard.press("Control+a"); await pg.keyboard.type("1"); await pg.keyboard.press("Enter")
            await pg.evaluate("window.studioTest.openAssets()")
            mine = pg.locator('.win[data-win="fx"] .fxb-list [data-id="asset:Dot ping"]')
            await mine.dblclick()
            await pg.wait_for_function(f"window.studioTest.layers().length === {len(Ls) + len(shapes)}")
            new = (await layers())[-len(shapes):]
            assert min(L["draw"]["start"] for L in new) == pytest.approx(1)
            # and delete it from the list (your own ones only)
            assert await pg.locator('.win[data-win="fx"] .del').count() == 1
            await mine.hover()
            await mine.locator(".del").click()
            await mine.wait_for(state="detached")
            assert not errs, errs
            await b.close()

    asyncio.run(main())
