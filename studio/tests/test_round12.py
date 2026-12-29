"""Round 12 in the browser, on a real video scene: freeze frames (F), the Shot panel (trim, sound, new shot) and
✎ Draw on it (drawings pinned to a surface on any frame stay put)."""
import asyncio
import json

import pytest

from conftest import post
from test_shots import _video

pytest.importorskip("playwright.async_api")
from playwright.async_api import async_playwright  # noqa: E402


def test_freeze_shots_and_draw_on_surface(server, tmp_path):
    folder = tmp_path / "lib" / "Run (my video)"
    folder.mkdir(parents=True)
    _video(folder / "run.mp4", secs=12)
    _, r = post(server, "/api/studio_open", {"folder": folder.name})
    url = f"{server}/static/studio.html?folder={folder.name}&grab={r['grab']}"

    async def main():
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1600, "height": 1000})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.on("dialog", lambda d: asyncio.ensure_future(d.accept()))
            await pg.goto(url)
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            ev = pg.evaluate
            sc = lambda: ev("window.studioTest.scene()")  # noqa: E731
            await pg.wait_for_function("document.getElementById('where').textContent.includes('Shot 1')")
            d0 = (await sc())["duration"]

            # a stroke at 3 s, then a 2 s freeze at 1 s: the stroke moves to 5 s with its footage, the shot gets longer
            await ev("window.studioTest.seek(3)")
            await pg.keyboard.press("p")
            await pg.mouse.move(600, 300)
            await pg.mouse.down()
            await pg.mouse.move(700, 330, steps=5)
            await pg.mouse.up()
            await pg.keyboard.press("v")
            t_stroke = (await sc())["layers"][0]["draw"]["start"]
            await ev("window.studioTest.seek(1)")
            await pg.keyboard.press("f")
            s = await sc()
            assert s["freezes"] == [{"at": 1, "dur": 2}] and abs(s["duration"] - (d0 + 2)) < 1e-6
            assert abs(s["layers"][0]["draw"]["start"] - (t_stroke + 2)) < 1e-6
            assert await ev("window.studioTest.footT(2.5)") == 1 and await ev("window.studioTest.footT(4)") == 2
            await ev("window.studioTest.seek(2.5)")
            await pg.wait_for_function("Math.abs(window.studioTest.videoTime() - 1) < 0.05")  # the held frame
            await pg.keyboard.press("Control+z")
            assert "freezes" not in await sc()

            # the Shot panel: sound settings, then trim the In to 2 s (the stroke at 3 s moves to 1 s)
            await pg.click("#where")
            await pg.wait_for_function("document.getElementById('sh-in').value && !!document.getElementById('shotdlg').offsetParent")  # (the Shots window, filled)
            await pg.fill("#sh-fout", "0.5")
            await pg.dispatch_event("#sh-fout", "change")
            assert (await sc())["audio"]["fade_out"] == 0.5
            await pg.fill("#sh-in", "0:02.00")
            await pg.fill("#sh-out", "8")  # (leaves room for a second shot after it)
            await pg.fill("#sh-name", "Bridge run")
            async with pg.expect_navigation(wait_until="commit"):
                await pg.click("#sh-apply")
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            await pg.wait_for_function("document.getElementById('where').textContent.includes('Bridge run')")
            s = await sc()
            assert abs(s["layers"][0]["draw"]["start"] - (t_stroke - 2)) < 1e-6 and s["audio"]["fade_out"] == 0.5
            meta = json.loads((folder / "grabs" / r["grab"] / "grab.json").read_text())
            assert meta["start"] == 2 and meta["end"] == 8 and meta["name"] == "Bridge run"
            assert abs(s["duration"] - 6) < 1e-6

            # a second shot from where this one ends
            await pg.click("#where")
            async with pg.expect_navigation(wait_until="commit"):
                await pg.click("#sh-new")
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            await pg.wait_for_function("document.getElementById('where').textContent.includes('Shot 2')")
            assert (await sc())["layers"] == []
            assert not errs, errs
            await b.close()

    asyncio.run(main())
