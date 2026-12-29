"""Dec 26 workspace: shot strip (status + pictures), context dock, selection bar, tracker slip ticks, Tab hides panels."""
import asyncio
import json

import scene
from conftest import post
from test_shots import _video


def test_shot_status(tmp_path):
    g = tmp_path / "g"
    g.mkdir()
    (g / "grab.json").write_text(json.dumps({"mode": "video"}))
    assert scene.shot_status(g)["status"] == "raw"
    (g / "scene.json").write_text(json.dumps({"layers": [], "tracks": [{"id": "s", "plane": [[0] * 8]}]}))
    assert scene.shot_status(g)["status"] == "tracked"
    (g / "scene.json").write_text(json.dumps({"layers": [{"id": "a"}]}))
    assert scene.shot_status(g)["status"] == "animating"
    import time
    assert scene.shot_status(g, {"capcut_at": time.time()})["status"] == "capcut"
    assert scene.shot_status(g, {"capcut_at": time.time() - 60})["status"] == "changed"


def test_workspace_in_the_studio(server, tmp_path):
    folder = tmp_path / "lib" / "Run (my video)"
    folder.mkdir(parents=True)
    _video(folder / "run.mp4", secs=20, tone=False)
    _, r = post(server, "/api/studio_open", {"folder": folder.name})
    g = r["grab"]
    post(server, "/api/scene", {"folder": folder.name, "grab": g, "action": "shot_new", "start": 12, "end": 18})

    async def main():
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1600, "height": 1000})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.on("dialog", lambda d: asyncio.ensure_future(d.accept()))
            await pg.goto(f"{server}/static/studio.html?folder={folder.name}&grab={g}")
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            ev = pg.evaluate
            sc = lambda: ev("window.studioTest.scene()")  # noqa: E731
            # the shot strip: both shots, this one current, pictures made, statuses
            await pg.wait_for_selector("#shotstrip .shot.cur", timeout=15000)
            assert await pg.locator("#shotstrip .shot[data-grab]").count() == 2
            assert await pg.locator("#shotstrip .shot.cur .st.raw").count() == 1
            await pg.wait_for_function("[...document.querySelectorAll('#shotstrip img')].every(i => i.complete && i.naturalWidth > 0) && document.querySelectorAll('#shotstrip img').length === 2")
            # the tool's settings sit at the top of the right panel
            assert await ev("document.getElementById('optbar').closest('.win').dataset.win") == "settings"
            assert await ev("document.getElementById('optbar').closest('.win').parentElement.id") == "side"
            await pg.keyboard.press("p")
            assert await pg.is_visible("#penbar")
            # a stroke: the selection bar shows over it, and its Exit sets the exit
            await pg.mouse.move(700, 450)
            await pg.mouse.down()
            await pg.mouse.move(820, 480, steps=6)
            await pg.mouse.up()
            await pg.keyboard.press("v")
            lid = (await sc())["layers"][0]["id"]
            await ev("id => window.studioTest.select(id)", lid)
            await pg.wait_for_selector("#selbar:not([hidden])")
            await pg.select_option("#sb-exit", "pop")
            assert (await sc())["layers"][0]["exit"]["mode"] == "pop"
            # a tracker with a slip, the stroke pinned to it: an orange tick on its row; clicking it opens the tracker
            await ev("id => window.studioTest.addSlipTracker(id)", lid)
            assert await pg.locator(".lane .slip").count() == 1
            t = float(await pg.get_attribute(".lane .slip", "data-t"))
            assert abs(t - 1.0) < 0.05
            await pg.locator(".lane .slip").click()
            assert abs(await ev("window.studioTest.now()") - t) < 0.02
            assert await pg.is_visible("#trackbar")
            await pg.keyboard.press("v")
            assert not errs, errs
            # save: the shot becomes "animating"
            await pg.keyboard.press("Control+s")
            await pg.wait_for_selector("#shotstrip .shot.cur .st.animating", timeout=10000)
            # Tab hides the panels, again shows them
            await pg.keyboard.press("Tab")
            assert not await pg.is_visible("#side") and not await pg.is_visible("#shotstrip")
            await pg.keyboard.press("Tab")
            assert await pg.is_visible("#side")
            # Next shot opens shot 2
            await pg.click("#ss-next")
            await pg.wait_for_function("location.search.indexOf('shot-') > 0", timeout=10000)
            await pg.wait_for_selector("#shotstrip .shot.cur", timeout=15000)
            assert not errs, errs
            await b.close()
    asyncio.run(main())
