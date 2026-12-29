"""The Shtudio launcher (the Studio's home page, like CapCut's project picker) and shtudio.py, which starts all three
apps in one process: project pictures and sizes, the old export folder kept, Sounds / Scout buttons, new projects."""
import asyncio
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from conftest import post
from test_shots import _video
from test_usability import CONTRAST_JS

REPO = Path(__file__).resolve().parents[2]


def get(url):
    return urllib.request.urlopen(url, timeout=10)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def test_projects_have_pictures_and_sizes(server, tmp_path):
    lib = tmp_path / "lib"
    folder = lib / "Run (my video)"
    folder.mkdir()
    _video(folder / "run.mp4", secs=2, tone=False)
    post(server, "/api/new_scene", {"name": "Tall", "width": 1080, "height": 1920})
    os.utime(folder, (1, 1))  # (oldest: its picture being made mustn't move it up the list)
    page = get(server + "/").read()
    assert b"<title>Shtudio</title>" in page and b"New from video" in page and b"Shtudio Sounds" in page
    st = json.loads(get(server + "/api/state").read())
    assert set(st["apps"]) == {"sounds", "scout"} and st["apps"]["sounds"]["url"].endswith(":8768/")
    tall = next(i for i in st["library"] if i["folder"] == "Tall (studio)")
    assert (tall["scenes"][0]["w"], tall["scenes"][0]["h"]) == (1080, 1920)  # (read from the top of scene.json)
    order = [i["folder"] for i in st["library"]]

    r = get(f"{server}/api/thumb?folder={urllib.parse.quote(folder.name)}")
    assert r.headers["Content-Type"] == "image/jpeg" and r.read()[:2] == b"\xff\xd8"
    thumbs = list((lib / ".shtudio-thumbs").glob("*.jpg"))
    assert len(thumbs) == 1 and not list(folder.glob("*.jpg"))  # made once, outside the project folder
    get(f"{server}/api/thumb?folder={urllib.parse.quote(folder.name)}")
    assert list((lib / ".shtudio-thumbs").glob("*.jpg")) == thumbs  # (the second ask reuses it)
    st = json.loads(get(server + "/api/state").read())
    assert [i["folder"] for i in st["library"]] == order  # same order; the thumbnail folder isn't a project
    for bad in ("Tall%20(studio)", "Clip%20%5Bx%5D", "..%2F..", "", "nope"):  # blank, not a real video, outside, none
        try:
            get(f"{server}/api/thumb?folder={bad}")
            raise AssertionError(bad)
        except urllib.error.HTTPError as e:
            assert e.code == 404, bad


def test_export_folder_keeps_the_old_one(tmp_path, monkeypatch):
    import studio_app
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    (tmp_path / "Videos").mkdir()
    assert studio_app.default_export_dir() == tmp_path / "Videos" / "Shtudio exports"
    (tmp_path / "Videos" / "VidGrab animations").mkdir()
    assert studio_app.default_export_dir() == tmp_path / "Videos" / "VidGrab animations"


def _start(lib, port, *extra):
    return subprocess.Popen([sys.executable, str(REPO / "shtudio.py"), "-o", str(lib), "--port", str(port), "--no-browser", *extra],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def _wait(url, secs=15):
    for _ in range(secs * 10):
        try:
            return get(url).read()
        except OSError:
            time.sleep(0.1)
    raise AssertionError(f"nothing at {url}")


def test_one_launch_starts_all_three(tmp_path):
    lib, port, sp, cp = tmp_path / "lib", free_port(), free_port(), free_port()
    p = _start(lib, port, "--sounds-port", str(sp), "--scout-port", str(cp))
    try:
        st = json.loads(_wait(f"http://127.0.0.1:{port}/api/state"))
        assert st["apps"] == {"sounds": {"url": f"http://127.0.0.1:{sp}/"}, "scout": {"url": f"http://127.0.0.1:{cp}/"}}
        assert b"Shtudio Sounds" in _wait(f"http://127.0.0.1:{sp}/") and b"Shtudio Scout" in _wait(f"http://127.0.0.1:{cp}/")
        # started again: opens the one that's running and stops (no second copy on the same port)
        again = _start(lib, port, "--sounds-port", str(sp), "--scout-port", str(cp))
        out = again.communicate(timeout=20)[0]
        assert again.returncode == 0 and "already running" in out, out
    finally:
        p.terminate()
        p.wait(10)


def test_an_app_that_cant_start_is_reported(tmp_path):
    lib, port, sp, cp = tmp_path / "lib", free_port(), free_port(), free_port()
    hog = socket.socket()  # another program holding Sounds' port (and not answering web requests)
    hog.bind(("127.0.0.1", sp))
    hog.listen(1)
    p = _start(lib, port, "--sounds-port", str(sp), "--scout-port", str(cp))
    try:
        st = json.loads(_wait(f"http://127.0.0.1:{port}/api/state"))
        assert "taken" in st["apps"]["sounds"]["error"] and "error" not in st["apps"]["scout"]
        assert _wait(f"http://127.0.0.1:{cp}/")  # the others still run
    finally:
        p.terminate()
        p.wait(10)
        hog.close()


def test_launcher_page(tmp_path):
    """The launcher in a browser: pictures, search + filter, new from a video and blank (each in its own window),
    Sounds / Scout in their own windows, and a plain message when one isn't running."""
    lib, port, sp, cp = tmp_path / "lib", free_port(), free_port(), free_port()
    (lib / "Old clip (my video)").mkdir(parents=True)
    _video(lib / "Old clip (my video)" / "old.mp4", secs=2, tone=False)
    vid = tmp_path / "new clip.mp4"
    _video(vid, secs=2, tone=False)
    p = _start(lib, port, "--sounds-port", str(sp), "--scout-port", str(cp))
    base = f"http://127.0.0.1:{port}"

    async def main():
        from playwright.async_api import async_playwright
        async with async_playwright() as pw:
            b = await pw.chromium.launch()
            ctx = await b.new_context(viewport={"width": 1366, "height": 768})
            errs = []
            watch = lambda page: (page.on("pageerror", lambda e: errs.append(str(e))),  # noqa: E731
                                  page.on("console", lambda m: m.type == "error" and "Failed to load resource" not in m.text and errs.append(m.text)))
            ctx.on("page", watch)
            pg = await ctx.new_page()
            await pg.goto(base + "/")
            await pg.wait_for_function("(() => { const i = document.querySelector('.proj img'); return i && i.complete && i.naturalWidth > 0; })()")
            for sel in (".tile.big", "#nav a.on", "#kind .on"):
                assert await pg.locator(sel).evaluate(CONTRAST_JS) >= 4.5, sel
            await pg.wait_for_function("!document.querySelector('#app-sounds').classList.contains('down')")

            # Sounds and Scout: each in its own window
            for app, title in (("sounds", "Shtudio Sounds"), ("scout", "Shtudio Scout")):
                async with ctx.expect_page() as info:
                    await pg.click(f"#app-{app}")
                w = await info.value
                await w.wait_for_url(f"http://127.0.0.1:{sp if app == 'sounds' else cp}/")  # (opens blank, then goes there)
                await w.wait_for_load_state()
                assert await w.title() == title
                await w.close()

            # blank: name it, it opens in its own window
            pg.once("dialog", lambda d: asyncio.ensure_future(d.accept("Square one")))
            async with ctx.expect_page() as info:
                await pg.click(".tile[data-size='1080x1080']")
            w = await info.value
            await w.wait_for_function("window.studioTest && window.studioTest.ready()")
            assert "Square%20one" in w.url and await w.title() == "Square one (studio) · Shtudio"
            await w.close()

            # opened twice: the same window (also when the name holds a ' , which the browser writes as %27)
            n = len(ctx.pages)
            for _ in range(2):
                await pg.evaluate("openStudio(\"Hoff's clip\", 'studio')")
                await pg.wait_for_timeout(600)
            assert len(ctx.pages) == n + 1
            await ctx.pages[-1].close()

            # new from a video: pick it, it's added and opens in its own window
            async with ctx.expect_page() as info:
                async with pg.expect_file_chooser() as fc:
                    await pg.click("#upbtn")
                await (await fc.value).set_files(str(vid))
            w = await info.value
            await w.wait_for_url("**/studio.html?folder=new%20clip*", timeout=30000)
            await w.wait_for_function("window.studioTest && window.studioTest.ready()")
            await w.close()

            # search + filter
            await pg.wait_for_function("document.querySelectorAll('.proj').length === 3")
            await pg.fill("#q", "square")
            assert await pg.locator(".proj").count() == 1
            await pg.fill("#q", "")
            await pg.click("#kind [data-kind='video']")
            assert await pg.locator(".proj").count() == 2 and "2 of 3" in await pg.text_content("#count")
            await pg.click("#kind [data-kind='']")

            # an app that isn't running: a plain message, no empty window left behind
            p.terminate()
            p.wait(10)
            n = len(ctx.pages)
            await pg.click("#app-scout")
            await pg.wait_for_selector("#appmsg:not([hidden])")
            assert "Shtudio Scout isn't running" in await pg.text_content("#appmsg") and len(ctx.pages) == n
            await b.close()
            assert not errs, errs

    try:
        asyncio.run(main())
    finally:
        p.terminate()
        p.wait(10)


def test_windows_left_open_come_back_filled(server):
    """FX & Assets and Graph left open: after a reload (or opening another project) they're filled in, not empty."""
    _, r = post(server, "/api/new_scene", {"name": "Re", "width": 640, "height": 360})
    url = f"{server}/static/studio.html?folder={urllib.parse.quote(r['folder'])}&grab={r['grab']}"

    async def main():
        from playwright.async_api import async_playwright
        async with async_playwright() as pw:
            b = await pw.chromium.launch()
            pg = await (await b.new_context(viewport={"width": 1366, "height": 768})).new_page()
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            await pg.goto(url)
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            await pg.keyboard.press("F3")
            await pg.keyboard.press("F4")
            await pg.reload()
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            st = await pg.evaluate("window.studioTest.wins()")
            assert st["fx"] == "left" and st["graph"] == "float", st
            assert await pg.locator('.win[data-win="fx"] .win-b *').count() > 20
            assert await pg.locator('.win[data-win="graph"] .win-b *').count() > 20
            await b.close()
            assert not errs, errs

    asyncio.run(main())
