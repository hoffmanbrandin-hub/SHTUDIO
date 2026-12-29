"""End-to-end checks of the Dec 26 page features (edit, dock, workflow, preview cache), for the bugs an audit found:
the work area past the end of a shorter scene, keys pressed mid-drag, Shift+W trimming in the Simple tool set, the
small-sheet spotlight preview's soft rim at the frame edge, the Track tool's hidden buttons with Tab, and surface
trackers listed as "not tracked yet" in Stick to. Plus a stale-cache sweep: the preview with its cache always matches
the same frame drawn without it."""
import asyncio
import math
import subprocess

from conftest import post


def _surface(n=300):
    cs = [[20, 20], [35, 20], [35, 40], [20, 40]]
    plane = [[v + (3 * math.sin(f / 30) if j % 2 == 0 else 0) for p in cs for j, v in enumerate(p)] for f in range(n)]
    return {"id": "surf", "name": "wall", "mode": "surface", "corners": cs, "ref": 0, "start": 0, "end": n / 30,
            "box": [20, 20, 35, 40], "anchors": {}, "plane": plane, "quality": [0.9] * n}


def _ring(cx, cy, rx, ry, n=32):
    return [[round(cx + rx * math.cos(2 * math.pi * k / n), 3), round(cy + ry * math.sin(2 * math.pi * k / n), 3), None, None] for k in range(n + 1)]


def _layers():
    box = [[5, 5, None, None], [95, 5, None, None], [95, 95, None, None], [5, 95, None, None], [5, 5, None, None]]
    glow = [{"id": "g0", "type": "glow", "size": 0.6, "strength": 2, "color": "#00e5ff", "on": True}]
    return [
        {"id": "bg", "type": "stroke", "name": "bg", "points": box, "closed": True, "fill": "#ffffff", "crisp": True, "color": "#ffffff",
         "width_pct": 0.2, "anchor": [50, 50], "keys": {}},
        {"id": "ln", "type": "stroke", "name": "line", "points": _ring(70, 60, 8, 10), "color": "#ff3300", "width_pct": 0.6,
         "anchor": [70, 60], "keys": {"x": [[1, 70], [2, 75]]}, "draw": {"start": 0, "end": 0.3}, "filters": glow},
        {"id": "tx", "type": "text", "name": "txt", "text": "HELLO", "box_pct": [30, 70, 60, 85], "anchor": [45, 77], "keys": {},
         "draw": {"start": 0, "end": 0.5, "mode": "lpop"}, "exit": {"mode": "pop", "dur": 0.5}},
        {"id": "sp", "type": "stroke", "name": "spot", "points": _ring(27, 30, 5, 8), "closed": True, "noline": True, "crisp": True,
         "color": "#000000", "width_pct": 0.2, "anchor": [27, 30], "spot": {"dark": 0.6, "feather_pct": 3}, "keys": {},
         "draw": {"start": 0, "end": 0.3}, "follow": "surf", "follow_ref": 0},
        {"id": "sp2", "type": "stroke", "name": "spot 2", "points": _ring(60, 30, 6, 9), "closed": True, "noline": True, "crisp": True,
         "color": "#000000", "width_pct": 0.2, "anchor": [60, 30], "spot": {"dark": 0.5, "feather_pct": 4}, "keys": {},
         "draw": {"start": 0, "end": 0.3}},
    ]


def test_page_features_end_to_end(server):
    _, r = post(server, "/api/new_scene", {"name": "Audit", "width": 1280, "height": 720})
    folder, grab = r["folder"], r["grab"]
    scene = {"width": 1280, "height": 720, "fps": 30, "duration": 8, "layers": _layers(), "tracks": [_surface()]}
    st, r = post(server, "/api/scene", {"folder": folder, "grab": grab, "action": "save", "scene": scene})
    assert st == 200 and not r.get("error"), r

    async def main():
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1400, "height": 900})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            await pg.goto(f"{server}/static/studio.html?folder={folder}&grab={grab}")
            await pg.wait_for_function("window.studioTest && window.studioTest.ready() && studioTest.layers().length === 5")
            ev = pg.evaluate
            await ev("document.fonts.ready")

            # stale-cache sweep: after each kind of change, the cached preview is the plain one (the pinned spotlight is
            # drawn on a small sheet: it matches too now, with no dark rim around the frame)
            await ev("studioTest.seek(3), studioTest.drawBench(3, 3)")
            steps = [
                "studioTest.edit(S => { S.layers[1].color = '#00ff00'; S.layers[1].filters[0].color = '#ff00ff'; })",
                "studioTest.undo()", "studioTest.redo()", "studioTest.seek(1.5)", "studioTest.seek(3)", "studioTest.seek(7.8)",
                "studioTest.seek(3)", "studioTest.edit(S => S.layers[2].text = 'BYE')", "studioTest.edit(S => S.layers[4].spot.dark = 0.9)",
                "studioTest.edit(S => S.duration = 7)", "studioTest.seek(6.8)", "studioTest.edit(S => S.layers[1].out = 5)",
                "studioTest.edit(S => S.layers[2].in = 4)", "studioTest.seek(4.5)", "studioTest.undo()",
            ]
            for js in steps:
                await ev(js)
                d = await ev("studioTest.staleDiff()")
                assert d["n"] == 0, (js, d)
            await pg.keyboard.press("Tab")
            await pg.wait_for_timeout(200)
            assert (await ev("studioTest.staleDiff()"))["n"] == 0
            await pg.keyboard.press("Tab")
            await pg.wait_for_timeout(200)

            # Stick to lists a tracked surface as tracked, and follows a renamed tracker
            await ev("studioTest.seek(3), studioTest.select('sp2')")
            opts = await ev("[...document.querySelectorAll('#sb-follow option')].map(o => o.textContent)")
            assert "⌖ wall" in opts, opts
            await ev("studioTest.edit(S => S.tracks[0].name = 'door')")
            opts = await ev("[...document.querySelectorAll('#sb-follow option')].map(o => o.textContent)")
            assert "⌖ door" in opts, opts

            # Shift+W in the Simple tool set: no Liquify, and never a trim by mistake
            await ev("studioTest.seek(5), studioTest.select('sp2')")
            await pg.keyboard.press("Shift+W")
            assert "out" not in (await ev("studioTest.layers()"))[4]

            # keys mid-drag wait for the drop: Q / W / N and Tab change nothing while a layer is dragged, and one
            # Ctrl+Z puts the layer back where it was
            await ev("studioTest.seek(4), studioTest.select('tx')")
            before = (await ev("studioTest.layers()"))[2]
            a = await ev("studioTest.toScreen(45, 77)")
            await pg.mouse.move(*a)
            await pg.mouse.down()
            await pg.mouse.move(a[0] + 30, a[1] + 10, steps=4)
            for k in ("q", "w", "n", "Tab"):
                await pg.keyboard.press(k)
            await pg.mouse.move(a[0] + 60, a[1] + 20, steps=4)
            await pg.mouse.up()
            sc = await ev("studioTest.scene()")
            L = sc["layers"][2]
            assert L.get("in") is None and L.get("out") is None and not sc.get("markers"), L
            assert L != before  # (it was moved)
            assert not await ev("document.body.classList.contains('nopanels')")
            await pg.keyboard.press("Control+z")
            assert (await ev("studioTest.layers()"))[2] == before

            # a work area left past the end (the scene got shorter): playback stays inside the scene
            await ev("studioTest.seek(5)")
            await pg.keyboard.press("i")
            await ev("studioTest.seek(6.5)")
            await pg.keyboard.press("o")
            assert await ev("studioTest.work()") == [5, 6.5]
            await ev("studioTest.edit(S => S.duration = 4), studioTest.seek(1)")
            await pg.keyboard.press("Space")
            await pg.wait_for_function("studioTest.now() > 1.2", timeout=10000)  # (it plays: from 1, not from 5)
            await pg.wait_for_timeout(200)
            now = await ev("studioTest.now()")
            await pg.keyboard.press("Space")
            assert now <= 4, now
            assert errs == [], errs
            await b.close()

    asyncio.run(main())


def test_track_tool_brings_back_hidden_panels(server, tmp_path):
    folder = tmp_path / "lib" / "Run (my video)"
    folder.mkdir(parents=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=4", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", str(folder / "run.mp4")], check=True)
    _, r = post(server, "/api/studio_open", {"folder": folder.name})

    async def main():
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1400, "height": 900})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            await pg.goto(f"{server}/static/studio.html?folder={folder.name}&grab={r['grab']}")
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            await pg.wait_for_function("!document.getElementById('shotstrip').hidden")
            await pg.keyboard.press("Tab")
            assert await pg.evaluate("document.body.classList.contains('nopanels')")
            await pg.keyboard.press("m")  # the Track tool: its buttons are in the panel, so the panels come back
            assert not await pg.evaluate("document.body.classList.contains('nopanels')")
            assert await pg.locator("#trackbar").is_visible()
            assert errs == [], errs
            await b.close()

    asyncio.run(main())


def test_pinned_layer_stays_on_screen_zoomed_in(server):
    # a surface that slides across the frame: the layer pinned at its start is far from its flat spot by the end
    n = 300
    cs = [[20, 20], [35, 20], [35, 40], [20, 40]]
    plane = [[v + (50 * f / n if j % 2 == 0 else 0) for p in cs for j, v in enumerate(p)] for f in range(n)]
    track = {"id": "surf", "name": "wall", "mode": "surface", "corners": cs, "ref": 0, "start": 0, "end": n / 30,
             "box": [20, 20, 35, 40], "anchors": {}, "plane": plane, "quality": [0.9] * n}
    box = [[22, 22, None, None], [33, 22, None, None], [33, 38, None, None], [22, 38, None, None], [22, 22, None, None]]
    pin = {"id": "pin", "type": "stroke", "name": "pin", "points": box, "closed": True, "fill": "#ff0000", "crisp": True,
           "color": "#ff0000", "width_pct": 0.3, "anchor": [27, 30], "keys": {}, "follow": "surf", "follow_ref": 0}
    _, r = post(server, "/api/new_scene", {"name": "Zoom", "width": 1280, "height": 720})
    st, res = post(server, "/api/scene", {"folder": r["folder"], "grab": r["grab"], "action": "save",
                                          "scene": {"width": 1280, "height": 720, "fps": 30, "duration": 10, "layers": [pin], "tracks": [track]}})
    assert st == 200 and not res.get("error"), res

    async def main():
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1400, "height": 900})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            await pg.goto(f"{server}/static/studio.html?folder={r['folder']}&grab={r['grab']}")
            await pg.wait_for_function("window.studioTest && window.studioTest.ready() && studioTest.layers().length === 1")
            red = """(() => { const c = document.getElementById('cv'), d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
                let n = 0; for (let i = 0; i < d.length; i += 4) n += d[i] > 200 && d[i + 1] < 60 && d[i + 2] < 60; return n; })()"""
            await pg.evaluate("studioTest.seek(9)")
            assert await pg.evaluate(red) > 1000
            q = await pg.evaluate("studioTest.quad('pin')")  # (scene px) -> the page point over its middle
            cx, cy = (q[0][0] + q[2][0]) / 2 / 1280 * 100, (q[0][1] + q[2][1]) / 2 / 720 * 100
            await pg.mouse.move(*await pg.evaluate(f"studioTest.toScreen({cx}, {cy})"))
            await pg.mouse.wheel(0, -924)  # zoom 4x on it: its flat spot (where it was pinned) is now off the canvas
            await pg.wait_for_timeout(200)
            await pg.evaluate("studioTest.seek(9)")
            assert await pg.evaluate(red) > 20000
            assert errs == [], errs
            await b.close()

    asyncio.run(main())
