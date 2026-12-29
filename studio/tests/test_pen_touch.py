"""Pen tablets and touch screens (web/studio-src/26-pen-touch.js, with 02 / 04 / 22): tablet pressure through the
pressure curve, the eraser end, the side (barrel) button, palm rejection, two-finger pinch / pan (frame, timeline),
long-press right-click, every menu by tap, windows moved and resized by a finger, and smooth long strokes."""
import asyncio

from conftest import post


def test_pen_and_touch(server):
    _, r = post(server, "/api/new_scene", {"name": "Pen", "width": 1920, "height": 1080})
    url = f"{server}/static/studio.html?folder={r['folder']}&grab={r['grab']}"

    async def main():
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            b = await p.chromium.launch()
            ctx = await b.new_context(viewport={"width": 1366, "height": 768}, has_touch=True)
            pg = await ctx.new_page()
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.on("console", lambda m: m.type == "error" and "Failed to load resource" not in m.text and errs.append(m.text))
            pg.on("dialog", lambda d: asyncio.ensure_future(d.accept()))
            await pg.goto(url)
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            ev = pg.evaluate
            cdp = await ctx.new_cdp_session(pg)
            layers = lambda: ev("window.studioTest.layers()")  # noqa: E731
            box = await pg.locator("#cv").bounding_box()
            cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2

            async def pen(kind, x, y, force=0.5, button="left", buttons=1):
                await cdp.send("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "pointerType": "pen", "force": force,
                                                            "button": button if kind != "mouseMoved" else ("none" if not buttons else button),
                                                            "buttons": buttons, "clickCount": 1 if kind != "mouseMoved" else 0, "tiltX": 10})

            async def touch(kind, pts):
                await cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [{"x": x, "y": y, "id": i} for i, x, y in pts]})

            async def tap(x, y):
                await touch("touchStart", [(0, x, y)])
                await touch("touchEnd", [])

            # ---- a pen stroke: pressure from the tablet makes the line thicker and thinner
            await pg.keyboard.press("p")
            await pen("mousePressed", cx - 200, cy, 0.1)
            for i in range(1, 80):
                await pen("mouseMoved", cx - 200 + i * 5, cy + (i % 7), 0.1 + 0.8 * (i / 80))
            await pen("mouseReleased", cx + 200, cy, 0.0, buttons=0)
            L = await layers()
            assert len(L) == 1
            prs = [q[2] for q in L[0]["points"]]
            assert all(v is not None for v in prs) and max(prs) - min(prs) > 0.5, prs[:10]
            assert "pen pressure" in await pg.locator("#p-pressure").text_content()
            assert await ev("window.studioTest.penTouch().penSeen")
            # a hovering pen shows the brush's size as a ring
            await pen("mouseMoved", cx, cy - 100, 0, buttons=0)
            assert "svg" in await ev("document.getElementById('cv').style.cursor")

            # ---- the pressure curve (Help ▸ Pen & touch): Firm needs more pressure for the same weight
            await ev("window.studioTest.openPenTouch()")
            assert (await ev("window.studioTest.wins()"))["pentouch"] == "float"
            win = pg.locator('.win[data-win="pentouch"]')
            await win.locator("[data-pt=preset]").select_option("1.8")
            assert (await ev("window.studioTest.penTouch()"))["curve"] == 1.8
            await pen("mousePressed", cx - 100, cy + 80, 0.5)
            for i in range(1, 20):
                await pen("mouseMoved", cx - 100 + i * 8, cy + 80, 0.5)
            await pen("mouseReleased", cx + 60, cy + 80, 0, buttons=0)
            prs = [q[2] for q in (await layers())[-1]["points"]]
            assert all(abs(v - 0.5 ** 1.8) < 0.02 for v in prs), prs[:5]
            await win.locator("[data-pt=preset]").select_option("1")
            # the test pad shows what the pen sends
            pad = await win.locator(".pt-pad canvas").bounding_box()
            await pen("mousePressed", pad["x"] + 20, pad["y"] + 30, 0.7)
            await pen("mouseMoved", pad["x"] + 60, pad["y"] + 40, 0.7)
            await pen("mouseReleased", pad["x"] + 60, pad["y"] + 40, 0, buttons=0)
            assert "pen pressure 0.70" in await win.locator(".pt-pad span").text_content()
            assert len(await layers()) == 2  # (the pad doesn't draw on the scene)
            await win.locator('[data-wa="close"]').click()

            # ---- the eraser end deletes the line it touches (one undo step)
            pts = await ev("window.studioTest.stagePoints('stroke 1')")
            sx, sy = await ev("([x, y]) => window.studioTest.toScreen(x / 1920 * 100, y / 1080 * 100)", pts[len(pts) // 2])
            await ev("""([x, y]) => { const cv = document.getElementById('cv');
                const f = (t, b) => cv.dispatchEvent(new PointerEvent(t, {pointerId: 31, pointerType: 'pen', clientX: x, clientY: y, button: t === 'pointermove' ? -1 : 5, buttons: b, pressure: 0.5, bubbles: true, cancelable: true}));
                f('pointerdown', 32); f('pointermove', 32); f('pointerup', 0); }""", [sx, sy])
            assert [M["name"] for M in await layers()] == ["stroke 2"]
            await pg.keyboard.press("Control+z")
            assert len(await layers()) == 2

            # ---- the side (barrel) button: the right-click menu by default, the colour picker if chosen
            await pen("mousePressed", cx, cy - 150, 0.3, button="right", buttons=2)
            await pen("mouseReleased", cx, cy - 150, 0, button="right", buttons=0)
            await pg.wait_for_timeout(50)
            assert await pg.locator(".ctxm").count() == 1
            await pg.keyboard.press("Escape")
            assert await pg.locator(".ctxm").count() == 0
            await ev("localStorage.setItem('vg-pt-barrel', 'eyedrop')")

            # ---- long strokes stay cheap: the picture under the stroke is cached, samples only queue a redraw
            ms = await ev("""async () => { const cv = document.getElementById('cv'), r = cv.getBoundingClientRect();
                const mk = (t, x, y, pr, b) => { const o = {pointerId: 41, pointerType: 'pen', clientX: x, clientY: y, pressure: pr, buttons: b, button: t === 'pointermove' ? -1 : 0, bubbles: true, cancelable: true};
                  return new PointerEvent(t, {...o, coalescedEvents: [new PointerEvent(t, o)]}); };
                const x0 = r.left + r.width / 2, y0 = r.top + r.height / 2, times = [];
                cv.dispatchEvent(mk('pointerdown', x0, y0, 0.3, 1));
                for (let i = 0; i < 2000; i++) { const a = i / 60, R = 30 + i * 0.08, t0 = performance.now();
                  cv.dispatchEvent(mk('pointermove', x0 + Math.cos(a) * R, y0 + Math.sin(a) * R * 0.6, 0.2 + 0.6 * Math.abs(Math.sin(i / 40)), 1));
                  times.push(performance.now() - t0); if (i % 200 === 0) await new Promise(q => requestAnimationFrame(q)); }
                const f0 = performance.now(); window.studioTest.drawnTrackBoxes(); const frame = performance.now() - f0;
                cv.dispatchEvent(mk('pointerup', x0, y0, 0, 0)); times.sort((a, b) => a - b);
                return [times[1000], times[1900], frame]; }""")
            assert ms[0] < 1 and ms[1] < 2 and ms[2] < 30, ms
            assert len((await layers())[-1]["points"]) > 1500

            # ---- two fingers pinch-zoom the frame and never draw
            await pg.wait_for_timeout(700)  # (touches right after the pen was near are taken for a palm)
            n = len(await layers())
            z0 = await pg.locator("#zoom").text_content()
            await touch("touchStart", [(1, cx - 40, cy)])
            await touch("touchStart", [(1, cx - 40, cy), (2, cx + 40, cy)])
            for k in range(1, 8):
                await touch("touchMove", [(1, cx - 40 - k * 15, cy), (2, cx + 40 + k * 15, cy)])
            await touch("touchEnd", [])
            await pg.wait_for_timeout(50)
            z1 = await pg.locator("#zoom").text_content()
            assert int(z1.rstrip("%")) > int(z0.rstrip("%")) * 1.5, (z0, z1)
            assert len(await layers()) == n
            await pg.keyboard.press("0")  # (fit again)
            # the same in a long session (undo full at 200 steps): what the first finger dragged still goes back
            await ev("for (let i = 0; i < 210; i++) studioTest.edit((S) => (S.layers[0].name = 'n' + i))")
            await pg.keyboard.press("v")
            was = await layers()
            x, y = await ev("(() => { const q = studioTest.quad(studioTest.layers()[0].id); return studioTest.toScreen((q[0][0] + q[2][0]) / 2 / 19.2, (q[0][1] + q[2][1]) / 2 / 10.8); })()")
            await touch("touchStart", [(1, x, y)])
            for k in range(1, 6):
                await touch("touchMove", [(1, x + k * 8, y)])
            assert await layers() != was
            await touch("touchStart", [(1, x + 40, y), (2, x + 90, y + 60)])
            await touch("touchEnd", [])
            assert await layers() == was
            await pg.keyboard.press("p")
            await pg.keyboard.press("0")

            # ---- palm rejection: a palm on the frame while the pen draws does nothing
            await pen("mousePressed", cx - 150, cy + 120, 0.4)
            await touch("touchStart", [(5, cx + 100, cy + 50)])
            for i in range(1, 15):
                await pen("mouseMoved", cx - 150 + i * 10, cy + 120, 0.4)
                await touch("touchMove", [(5, cx + 100 + i * 4, cy + 50 + i * 3)])
            await touch("touchEnd", [])
            await pen("mouseReleased", cx, cy + 120, 0, buttons=0)
            assert len(await layers()) == n + 1
            assert await pg.locator("#zoom").text_content() == z0

            # ---- with a pen in use, one finger on the frame with the Pen tool moves the view (doesn't draw)
            await pg.wait_for_timeout(700)  # (the pen has left)
            await touch("touchStart", [(6, cx, cy)])
            for i in range(1, 6):
                await touch("touchMove", [(6, cx + i * 10, cy + i * 5)])
            await touch("touchEnd", [])
            assert len(await layers()) == n + 1
            await pg.keyboard.press("0")

            # ---- long-press = right-click (the Select tool on a layer, and a timeline row)
            await pg.keyboard.press("v")
            await touch("touchStart", [(7, sx, sy)])
            await pg.wait_for_timeout(650)
            assert await pg.locator(".ctxm").count() == 1
            await touch("touchEnd", [])
            await pg.wait_for_timeout(50)
            assert await pg.locator(".ctxm").count() == 1  # (lifting the finger doesn't close it or click under it)
            await pg.keyboard.press("Escape")
            assert await pg.locator(".ctxm").count() == 0
            row = await pg.locator("#tl-rows .trow[data-id] .nm").first.bounding_box()
            await touch("touchStart", [(8, row["x"] + 120, row["y"] + row["height"] / 2)])
            await pg.wait_for_timeout(650)
            await touch("touchEnd", [])
            assert await pg.locator(".ctxm").count() == 1
            await pg.keyboard.press("Escape")

            # ---- every menu opens by tap, a tap on another title switches to it, an item runs by tap
            titles = await pg.locator("#menus .mt").all()
            assert len(titles) >= 6
            for t in titles:
                bb = await t.bounding_box()
                await tap(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2)
                assert await pg.locator("#menus .menu.open").count() == 1, await t.text_content()
                assert await pg.locator("#menus .menu.open .mt").text_content() == await t.text_content()
            await tap(box["x"] + 30, box["y"] + box["height"] - 30)
            assert await pg.locator("#menus .menu.open").count() == 0
            assert await ev("document.body.classList.contains('touch')")  # (bigger targets once a finger is used)
            h = await pg.locator("#menus .mt", has_text="Help").bounding_box()
            await tap(h["x"] + 10, h["y"] + h["height"] / 2)
            it = await pg.locator("#menus .menu.open .mi", has_text="Pen & touch").bounding_box()
            assert it["height"] >= 40
            await tap(it["x"] + 30, it["y"] + it["height"] / 2)
            assert (await ev("window.studioTest.wins()"))["pentouch"] == "float"

            # ---- a floating window: dragged by its title bar and resized from its corner with a finger
            wb = await win.bounding_box()
            hx, hy = wb["x"] + 80, wb["y"] + 15
            await touch("touchStart", [(9, hx, hy)])
            for i in range(1, 6):
                await touch("touchMove", [(9, hx - i * 20, hy - i * 10)])
            await touch("touchEnd", [])
            wb2 = await win.bounding_box()
            assert abs(wb2["x"] - (wb["x"] - 100)) < 3 and abs(wb2["y"] - (wb["y"] - 50)) < 3, (wb, wb2)
            ex, ey = wb2["x"] + wb2["width"] - 12, wb2["y"] + wb2["height"] - 12  # (the corner's grab zone is bigger for a finger)
            print("AT", await ev("([x, y]) => { const e = document.elementFromPoint(x, y); const z = document.querySelector('.win[data-win=pentouch] [data-rz=se]'); return [e.className, e.dataset.rz, JSON.stringify(z.getBoundingClientRect())]; }", [ex, ey]))
            await touch("touchStart", [(10, ex, ey)])
            for i in range(1, 6):
                await touch("touchMove", [(10, ex - i * 10, ey - i * 8)])
            await touch("touchEnd", [])
            wb3 = await win.bounding_box()
            assert abs(wb3["width"] - (wb2["width"] - 50)) < 3 and abs(wb3["height"] - (wb2["height"] - 40)) < 3, (wb2, wb3)
            assert await ev("Object.values(window.studioTest.pointersHeld()).every((v) => !v)"), await ev("window.studioTest.pointersHeld()")
            await win.locator('[data-wa="close"]').click()

            # ---- the timeline: two fingers pinch time and slide along it
            await ev("window.studioTest.select(null)")
            ru = await pg.locator("#ruler").bounding_box()
            tx, ty = ru["x"] + ru["width"] / 2, ru["y"] + 60
            span0 = await ev("document.querySelector('#ruler').textContent")
            await touch("touchStart", [(11, tx - 30, ty)])
            await touch("touchStart", [(11, tx - 30, ty), (12, tx + 30, ty)])
            for k in range(1, 8):
                await touch("touchMove", [(11, tx - 30 - k * 20, ty), (12, tx + 30 + k * 20, ty)])
            await touch("touchEnd", [])
            assert await ev("document.querySelector('#ruler').textContent") != span0
            assert len(await layers()) == n + 1

            # ---- the side button as a colour picker
            await pg.reload()
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            await pg.keyboard.press("p")
            c0 = await pg.locator("#p-color").input_value()
            await pen("mousePressed", box["x"] + 30, box["y"] + 40, 0.3, button="right", buttons=2)
            await pen("mouseReleased", box["x"] + 30, box["y"] + 40, 0, button="right", buttons=0)
            assert await pg.locator(".ctxm").count() == 0 and await pg.locator("#p-color").input_value() != c0

            # ---- nothing piles up after many gestures
            async def counts():
                await cdp.send("HeapProfiler.collectGarbage")
                await pg.wait_for_timeout(100)
                c = await cdp.send("Memory.getDOMCounters")
                return c["jsEventListeners"]

            async def gestures():
                await touch("touchStart", [(1, cx - 40, cy)])
                await touch("touchStart", [(1, cx - 40, cy), (2, cx + 40, cy)])
                await touch("touchMove", [(1, cx - 60, cy), (2, cx + 60, cy)])
                await touch("touchEnd", [])
                await touch("touchStart", [(3, box["x"] + 30, box["y"] + box["height"] - 30)])
                await pg.wait_for_timeout(550)
                await touch("touchEnd", [])
                await pg.keyboard.press("Escape")

            await gestures()
            l0 = await counts()
            for _ in range(6):
                await gestures()
            l1 = await counts()
            assert l1 - l0 < 10, (l0, l1)
            assert not errs, errs
            await b.close()

    asyncio.run(main())
