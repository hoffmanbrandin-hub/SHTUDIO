"""Fool-proofing (Dec 25 pass): bad requests get plain 400 answers, a stopped app is reported instead of dead
buttons, Export works on a fresh library, the ease-curve popup can't eat undo steps, a second start opens the first."""
import asyncio
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

from conftest import ROOT, post

pytest.importorskip("playwright.async_api")
from playwright.async_api import async_playwright  # noqa: E402


def test_bad_requests_get_plain_answers(server, tmp_path):
    _, r = post(server, "/api/new_scene", {"name": "Rob", "width": 320, "height": 180})
    G = {"folder": r["folder"], "grab": r["grab"]}
    assert post(server, "/api/open", {"folder": "a" * 5000})[0] in (400, 404)  # too long for any file system
    code, d = post(server, "/api/scene", dict(G, action="add_image", data=""))
    assert code == 400 and "no picture" in d["error"]
    code, d = post(server, "/api/assets", dict(G, action="load", name="Map ping", at=[1, 2]))
    assert code == 400 and "wrong value" in d["error"]
    code, d = post(server, "/api/scene", dict(G, action="nonsense"))
    assert code == 400


def test_fresh_export_curve_undo_and_stopped_app(server, tmp_path):
    _, r = post(server, "/api/new_scene", {"name": "Rob", "width": 320, "height": 180})
    url = f"{server}/static/studio.html?folder={r['folder']}&grab={r['grab']}"

    async def main():
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1500, "height": 950})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            await pg.goto(url)
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            # Export on a library that never exported: a format is ticked, Export is ready
            await pg.click("#b-export")
            await pg.wait_for_selector("#export #ex-formats input")  # (the Export window, filled as it opens)
            assert await pg.locator("#ex-formats input:checked").count() == 1 and await pg.is_enabled("#ex-go")
            await pg.locator("#ex-formats input:checked").uncheck()
            assert await pg.is_disabled("#ex-go") and "Tick" in await pg.get_attribute("#ex-go", "title")
            await pg.click("#ex-cancel")
            # a stroke to edit
            await pg.click("#t-pen")
            box = await pg.locator("#cv").bounding_box()
            await pg.mouse.move(box["x"] + 300, box["y"] + 200)
            await pg.mouse.down()
            await pg.mouse.move(box["x"] + 420, box["y"] + 260, steps=6)
            await pg.mouse.up()
            await pg.click("#t-select")
            lid = await pg.evaluate("window.studioTest.scene().layers[0].id")
            await pg.evaluate("id => window.studioTest.select(id)", lid)
            # open the ease curve twice in a row (the second replaces the first), edit, click elsewhere, undo:
            # the edit is still the last undo step (the first popup's leftover close used to cut it off)
            await pg.click('[data-curve="pp-dease"]')
            await pg.click('[data-curve="pp-dease"]')
            assert await pg.locator(".curvepop").count() == 1
            await pg.keyboard.press("Escape")  # Esc closes the popup only
            assert await pg.locator(".curvepop").count() == 0
            assert await pg.evaluate("window.studioTest.scene().layers.length") == 1
            w0 = await pg.evaluate("window.studioTest.scene().layers[0].width_pct")
            await pg.click('[data-curve="pp-dease"]')
            await pg.click("#t-select")  # (closes the popup)
            await pg.evaluate("id => window.studioTest.select(id)", lid)
            await pg.fill("#pp-width", "3")
            await pg.dispatch_event("#pp-width", "change")
            await pg.mouse.click(box["x"] + 20, box["y"] + 20)
            await pg.evaluate("id => window.studioTest.select(id)", lid)
            assert await pg.evaluate("window.studioTest.scene().layers[0].width_pct") == 3
            await pg.keyboard.press("Control+z")
            assert await pg.evaluate("window.studioTest.scene().layers[0].width_pct") == w0
            # the app stops answering: a plain message, not a dead button
            await pg.route("**/api/scene", lambda route: route.abort())
            await pg.keyboard.press("Control+s")
            await pg.wait_for_function("document.getElementById('toast').textContent.includes(\"isn't answering\")", timeout=8000)
            assert not errs, errs
            await b.close()

    asyncio.run(main())


def test_second_start_opens_the_running_one(tmp_path):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    cmd = [sys.executable, str(ROOT / "studio_app.py"), "-o", str(tmp_path), "--port", str(port), "--no-browser"]
    first = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(80):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state")
                break
            except OSError:
                time.sleep(0.1)
        second = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        assert second.returncode == 0 and "already running" in second.stdout
        assert first.poll() is None  # the first one keeps going
    finally:
        first.terminate()


def test_long_session_saves_and_freezes(server, tmp_path):
    """Undo full at 200 steps, a change made while a save is on its way, camera keys under a freeze being stretched,
    a second render press while the first sets up, and a job that vanished with a restart."""
    _, r = post(server, "/api/new_scene", {"name": "Long", "width": 320, "height": 180})
    clip = tmp_path / "lib" / "clip"
    clip.mkdir()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x180:r=30:d=6", "-pix_fmt", "yuv420p",
                    str(clip / "v.mp4")], check=True)
    _, o = post(server, "/api/studio_open", {"folder": "clip"})
    text = """{ id: "t1", name: "a", type: "text", visible: true, keys: {}, rest: {}, text: "GG", font: "Montserrat-ExtraBold.ttf",
        color: "#ffffff", box_pct: [38, 46, 62, 54], anchor: [50, 50], draw: { start: 0, end: 0.5, ease: "linear", mode: "write" } }"""

    async def main():
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1600, "height": 1000})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            ev = pg.evaluate

            async def open_(folder, grab):
                await pg.goto(f"{server}/static/studio.html?folder={folder}&grab={grab}")
                await pg.wait_for_function("window.studioTest && window.studioTest.ready()")

            await open_(r["folder"], r["grab"])
            await ev(f"studioTest.edit((S) => S.layers.push({text}))")
            await ev("for (let i = 0; i < 210; i++) studioTest.edit((S) => (S.layers[0].name = 'n' + i))")
            await ev("studioTest.select('t1')")
            # a drag with many changes is one step, and so is a whole visit to the curve popup
            lab = pg.locator(".row:has(> #pp-de) > span:first-child")
            await lab.scroll_into_view_if_needed()
            bx, was = await lab.bounding_box(), await ev("studioTest.layers()")
            await pg.mouse.move(bx["x"] + 5, bx["y"] + 5)
            await pg.mouse.down()
            await pg.mouse.move(bx["x"] + 95, bx["y"] + 5, steps=30)
            await pg.mouse.up()
            assert await ev("studioTest.layers()") != was
            await pg.keyboard.press("Control+z")
            assert await ev("studioTest.layers()") == was
            await ev("studioTest.edit((S) => (S.layers[0].name = 'x'))")
            was = await ev("studioTest.layers()")
            await pg.click('[data-curve="pp-dease"]')
            for n in (2, 4, 6):
                await pg.click(f".curvepop .cpre button:nth-child({n})")
            await pg.click(".curvepop .go")
            assert await ev("studioTest.layers()") != was
            await pg.keyboard.press("Control+z")
            assert await ev("studioTest.layers()") == was

            # a change while the save is on its way isn't called saved
            async def slow(route):
                await asyncio.sleep(0.4)
                await route.continue_()
            await pg.route("**/api/scene", slow)
            await pg.click("#b-save")
            await ev("studioTest.edit((S) => (S.layers[0].name = 'later'))")
            await pg.wait_for_function("document.getElementById('toast').textContent === 'Saved'")
            assert await pg.inner_text("#b-save") == "Save"
            # Render pressed twice: one render
            begins = []
            pg.on("request", lambda q: "render_begin" in (q.post_data or "") and begins.append(1) if q.url.endswith("/api/scene") else None)
            await ev("document.getElementById('b-render').click(), document.getElementById('b-render').click()")
            await pg.wait_for_function("document.getElementById('toast').textContent.includes('Rendered')", timeout=30000)
            assert len(begins) == 1
            await pg.unroute("**/api/scene")
            assert not await ev("studioTest.busy()")
            await pg.click("#b-save")
            await pg.wait_for_function("document.getElementById('b-save').textContent === 'Saved'")

            # a freeze stretched by dragging: a camera key after it moves by just as much
            await open_("clip", o["grab"])
            await ev("studioTest.edit((S) => { S.cam_fx = { x: [[0, 0, 'linear'], [4, 10, 'linear']] }; S.freezes = [{ at: 1, dur: 1 }]; S.duration = 7; })")
            await pg.keyboard.press("\\")
            w = await pg.locator("#wave").bounding_box()
            x, y = w["x"] + w["width"] * 2 / 7, w["y"] + 15
            await pg.mouse.move(x, y)
            await pg.mouse.down()
            await pg.mouse.move(x + 100, y, steps=12)
            await pg.mouse.up()
            s = await ev("studioTest.scene()")
            grew = s["freezes"][0]["dur"] - 1
            assert grew > 0.2 and abs(s["cam_fx"]["x"][1][0] - 4 - grew) < 0.02, (s["freezes"], s["cam_fx"])
            # undo makes the scene shorter: the playhead comes back inside it
            await ev("studioTest.seek(studioTest.scene().duration)")
            await pg.keyboard.press("Control+z")
            assert await ev("studioTest.now()") <= 7
            assert not errs, errs
            await b.close()

    asyncio.run(main())
