"""Round 10: trackers no longer stick on screen, they can be opened by clicking and deleted, old area tracks can be
selected and deleted, Edit ▸ Delete all trackers, File ▸ Start over, and the Simple / Full tool set (Playwright)."""
import asyncio

import pytest

from conftest import post
from test_track_ui import W, H, _footage

pytest.importorskip("playwright.async_api")
from playwright.async_api import async_playwright  # noqa: E402


def test_trackers_select_delete_reset_simple(server, tmp_path):
    _, r = post(server, "/api/new_scene", {"name": "R10", "width": W, "height": H})
    _footage(tmp_path / "lib" / r["folder"] / "grabs" / r["grab"])
    url = f"{server}/static/studio.html?folder={r['folder']}&grab={r['grab']}"

    async def main():
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1600, "height": 1000})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.on("dialog", lambda d: asyncio.ensure_future(d.accept()))
            await pg.goto(url)
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            sc = lambda: pg.evaluate("window.studioTest.scene()")

            async def stroke(a, c):
                await pg.mouse.move(*a)
                await pg.mouse.down()
                await pg.mouse.move(*c, steps=6)
                await pg.mouse.up()

            async def menu(top, item):
                await pg.click(f'#menus .mt:text-is("{top}")')
                await pg.click(f'#menus .menu.open .mi:has-text("{item}")')

            # Simple tool set by default: no Liquify, no Animation Assist, no Camera menu, Shift+W does nothing
            assert not await pg.is_visible("#t-liquify")
            await pg.keyboard.press("p")
            assert not await pg.is_visible("#p-assist")
            assert await pg.locator('#menus .mt:text-is("Camera")').count() == 0
            await pg.keyboard.press("Shift+W")
            assert "Liquify" not in await pg.text_content("#opt-tool")

            # a stroke pinned to a surface tracker
            await stroke((600, 300), (700, 320))
            await pg.keyboard.press("v")
            await pg.keyboard.press("Control+a")
            await pg.keyboard.press("m")
            await stroke((540, 260), (760, 420))
            await pg.click("#tp-go")
            await pg.wait_for_function("document.getElementById('toast').textContent.includes('Tracked')", timeout=60000)
            k = (await sc())["tracks"][0]
            pts = await pg.evaluate("window.studioTest.trackPts()")
            mid = (sum(q[0] for q in pts) / 4, sum(q[1] for q in pts) / 4)
            await pg.click("#tp-cancel")

            # back in Select: the tracker isn't painted on the frame any more (the old stuck orange box)
            await pg.keyboard.press("Escape")
            assert await pg.evaluate("window.studioTest.drawnTrackBoxes()") == []

            # Track tool with nothing selected: a click on the tracker opens it, Delete removes it, Ctrl+Z restores it
            await pg.keyboard.press("m")
            assert await pg.input_value("#tp-tracker") == ""
            await pg.mouse.click(*mid)
            assert await pg.input_value("#tp-tracker") == k["id"] and await pg.is_visible("#tp-del")
            await pg.keyboard.press("Delete")
            s = await sc()
            assert s["tracks"] == [] and len(s["layers"]) == 1 and not s["layers"][0].get("follow")
            await pg.keyboard.press("Escape")
            await pg.keyboard.press("Control+z")
            assert len((await sc())["tracks"]) == 1

            # an old area track (from an older scene): its timeline row selects it, Delete removes it
            await pg.evaluate("window.studioTest.addOldArea()")
            await pg.click("#tl-rows .trow.track .nm")
            old = [t for t in (await sc())["tracks"] if t["name"] == "area 1"][0]
            assert await pg.evaluate("window.studioTest.drawnTrackBoxes()") == [old["id"]]
            await pg.keyboard.press("Delete")
            assert [t["id"] for t in (await sc())["tracks"]] == [k["id"]]

            # Edit ▸ Delete all trackers
            await pg.evaluate("window.studioTest.addOldArea()")
            await menu("Layer", "Delete all trackers")
            assert (await sc())["tracks"] == []

            # File ▸ Start over: empty scene on the same footage; Ctrl+Z brings it back
            await menu("File", "Start over")
            assert (await sc())["layers"] == []
            await pg.keyboard.press("Control+z")
            assert len((await sc())["layers"]) == 1

            # View ▸ Full tool set brings the extras back (and is remembered)
            await menu("View", "Full tool set")
            assert await pg.is_visible("#t-liquify")
            assert await pg.locator('#menus .mt:text-is("Camera")').count() == 1
            await pg.keyboard.press("Shift+W")
            assert "Liquify" in await pg.text_content("#opt-tool")
            assert await pg.evaluate("localStorage.getItem('vg-fulltools')") == "1"
            assert not errs, errs
            await b.close()

    asyncio.run(main())
