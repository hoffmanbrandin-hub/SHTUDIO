"""Windows (22-windows.js): every panel docks left / right, floats, or pops out into its own browser window; the
Window menu and keys open them; the layout is remembered; nothing piles up after many open / close / pop cycles."""
import asyncio

from conftest import post
from test_shots import _video

WINDOWS = {"settings": "F2", "effects": "Shift+F3", "tracking": "F7", "shots": "F8", "export": "Control+m"}


def test_windows(server, tmp_path):
    folder = tmp_path / "lib" / "Run (my video)"
    folder.mkdir(parents=True)
    _video(folder / "run.mp4", secs=4, tone=False)
    _, r = post(server, "/api/studio_open", {"folder": folder.name})
    url = f"{server}/static/studio.html?folder={folder.name}&grab={r['grab']}"

    async def main():
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            b = await p.chromium.launch()
            ctx = await b.new_context(viewport={"width": 1366, "height": 768})
            pg = await ctx.new_page()
            errs = []
            watch = lambda page: (page.on("pageerror", lambda e: errs.append(str(e))),  # noqa: E731
                                  page.on("console", lambda m: m.type == "error" and "Failed to load resource" not in m.text and errs.append(m.text)))
            watch(pg)
            ctx.on("page", watch)
            # (failed requests, except the made-up test tracker's data, which the server rightly doesn't have)
            ctx.on("response", lambda r: r.status >= 400 and "track_result" not in (r.request.post_data or "") and errs.append(f"http {r.status} {r.url}"))
            pg.on("dialog", lambda d: asyncio.ensure_future(d.accept()))
            await pg.goto(url)
            ev = pg.evaluate
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            wins = lambda: ev("window.studioTest.wins()")  # noqa: E731
            W = lambda i: pg.locator(f'.win[data-win="{i}"]')  # noqa: E731

            # ---- default layout: Settings docked on the right (the tool settings + properties in it), the rest closed
            st = await wins()
            assert st == {"settings": "right", "effects": "hidden", "tracking": "hidden", "shots": "hidden", "export": "hidden", "fx": "hidden", "graph": "hidden"}, st
            assert await ev("document.querySelector('.win[data-win=settings]').parentElement.id") == "side"
            assert await ev("!!document.querySelector('.win[data-win=settings] #optbar') && !!document.querySelector('.win[data-win=settings] #props')")
            assert await pg.locator("#winbtns button").count() >= 4

            # ---- a layer to work on
            await pg.keyboard.press("p")
            await pg.mouse.move(500, 250)
            await pg.mouse.down()
            await pg.mouse.move(640, 300, steps=5)
            await pg.mouse.up()
            await pg.keyboard.press("v")
            lid = await ev("window.studioTest.layers()[0].id")
            await ev("id => window.studioTest.select(id)", lid)

            # ---- each window's key opens it and closes it again
            for wid, key in WINDOWS.items():
                was = (await wins())[wid]
                await pg.mouse.click(700, 140)  # (the keyboard back on the workspace)
                await ev("id => window.studioTest.select(id)", lid)
                await pg.keyboard.press(key)
                await pg.wait_for_timeout(150)
                now = (await wins())[wid]
                assert (now == "hidden") == (was != "hidden"), (wid, was, now)
                await pg.keyboard.press(key)
                await pg.wait_for_timeout(150)
                assert (await wins())[wid] == was, wid
            # the Window menu: every window, a tick when open, Reset window layout
            await pg.locator('#menus .mt', has_text="Window").dispatch_event("pointerdown")
            items = await pg.locator('#menus .menu.open .mi:visible').all_text_contents()
            assert any("Settings" in t and "F2" in t for t in items) and any("Reset window layout" in t for t in items), items
            assert await pg.locator('#menus .menu.open .mi.chk', has_text="Settings").count() == 1
            await pg.locator('#menus .menu.open .mi', has_text="Tracking").click()
            assert (await wins())["tracking"] == "right"

            # ---- float, drag, resize, keep inside the window; dock left / right; split; fold; Esc
            await pg.click("#b-export")
            await pg.wait_for_function("document.querySelectorAll('#ex-formats input').length > 0")
            assert (await wins())["export"] == "float"
            assert await ev("document.getElementById('ex-dest').value.length > 0")
            bx = await W("export").bounding_box()
            await pg.mouse.move(bx["x"] + 60, bx["y"] + 12)
            await pg.mouse.down()
            await pg.mouse.move(bx["x"] - 40, bx["y"] + 72, steps=4)
            await pg.mouse.up()
            b2 = await W("export").bounding_box()
            assert abs(b2["x"] - (bx["x"] - 100)) < 3 and abs(b2["y"] - (bx["y"] + 60)) < 3, (bx, b2)
            se = W("export").locator('.win-rz[data-rz="se"]')
            sb = await se.bounding_box()
            await pg.mouse.move(sb["x"] + 6, sb["y"] + 6)
            await pg.mouse.down()
            await pg.mouse.move(sb["x"] + 56, sb["y"] + 36, steps=4)
            await pg.mouse.up()
            b3 = await W("export").bounding_box()
            assert abs(b3["width"] - b2["width"] - 50) < 3 and abs(b3["height"] - b2["height"] - 30) < 3, (b2, b3)
            # dragged far off: it stays inside the page
            await pg.mouse.move(b3["x"] + 60, b3["y"] + 12)
            await pg.mouse.down()
            await pg.mouse.move(3000, 2000, steps=3)
            await pg.mouse.up()
            b4 = await W("export").bounding_box()
            assert b4["x"] + b4["width"] <= 1366 + 1 and b4["y"] + b4["height"] <= 768 + 1, b4
            # Esc closes the floating window clicked last (and keeps the selection)
            await ev("id => window.studioTest.select(id)", lid)
            await W("export").locator(".win-t").click()
            await pg.keyboard.press("Escape")
            assert (await wins())["export"] == "hidden"
            assert await ev("window.studioTest.scene().layers.length") == 1
            # dock left: the left column opens; the frame gets narrower
            cv0 = (await pg.locator("#viewport").bounding_box())["width"]
            await pg.keyboard.press("F7")  # (Tracking closed)
            await pg.keyboard.press("F7")
            await W("tracking").locator('[data-wa="left"]').click()
            assert (await wins())["tracking"] == "left"
            assert await ev("document.body.classList.contains('dl-on') && document.querySelector('.win[data-win=tracking]').parentElement.id === 'dock-l'")
            await pg.wait_for_timeout(100)
            assert (await pg.locator("#viewport").bounding_box())["width"] < cv0 - 150
            # two docked on the right: a split line between them, dragging it shares the height
            await W("tracking").locator('[data-wa="right"]').click()
            await pg.keyboard.press("Shift+F3")
            await W("effects").locator('[data-wa="right"]').click()
            assert await pg.locator("#side > .win-split").count() == 2
            sp = pg.locator("#side > .win-split").last
            h0 = (await W("effects").bounding_box())["height"]
            sb = await sp.bounding_box()
            await pg.mouse.move(sb["x"] + 40, sb["y"] + 2)
            await pg.mouse.down()
            await pg.mouse.move(sb["x"] + 40, sb["y"] - 40, steps=4)
            await pg.mouse.up()
            assert abs((await W("effects").bounding_box())["height"] - h0 - 40) < 4
            # the ▸ on a docked header folds it; a click on the folded header unfolds it
            await W("effects").locator(".win-fold").click()
            assert await W("effects").evaluate("e => e.classList.contains('shut')")
            assert (await W("effects").bounding_box())["height"] < 40
            await W("effects").locator(".win-t").click()
            assert not await W("effects").evaluate("e => e.classList.contains('shut')")
            await pg.wait_for_timeout(600)  # (not a double-click)
            # double-click a docked header: it floats; again: back in its dock
            await W("effects").locator(".win-t").dblclick()
            assert (await wins())["effects"] == "float"
            await W("effects").locator(".win-h").dblclick(position={"x": 200, "y": 10})
            assert (await wins())["effects"] == "right"
            # Tab hides the docks (the frame gets the room), a floating window stays
            await pg.click("#b-export")
            await pg.mouse.click(700, 140)
            await pg.keyboard.press("Tab")
            assert not await pg.is_visible("#side") and await W("export").is_visible()
            await pg.keyboard.press("Tab")
            assert await pg.is_visible("#side")

            # ---- reload keeps the layout
            before = await wins()
            await pg.keyboard.press("Control+s")
            await pg.wait_for_function("document.getElementById('b-save').textContent === 'Saved'")
            await pg.reload()
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            assert await wins() == before
            await ev("id => window.studioTest.select(id)", lid)

            # ---- pop out each window; work it there; keys there reach the Studio; closing brings it back
            async def pop(wid):
                async with ctx.expect_page() as info:
                    await W(wid).locator('[data-wa="pop"]').click()
                pp = await info.value
                await pp.wait_for_selector(f'.win[data-win="{wid}"]')
                assert (await wins())[wid] == "popped"
                assert await W(wid).count() == 0  # (moved, not copied)
                return pp

            # pop-ups blocked: a message says how to allow them, and the window stays where it was
            await ev("() => { window._open = window.open; window.open = () => null; }")
            await W("settings").locator('[data-wa="pop"]').click()
            assert "allow pop-ups" in (await pg.text_content("#toast")).lower() or "Allow pop-ups" in await pg.text_content("#toast")
            assert (await wins())["settings"] == "right" and await W("settings").is_visible()
            await ev("() => { window.open = window._open; }")

            prev = (await wins())["settings"]
            await ev("() => { window.sz = []; window.studioTest.watchSize(document.getElementById('props'), (r) => window.sz.push(r.width)); }")
            await pg.wait_for_function("window.sz.length > 0")
            pp = await pop("settings")
            # a size watcher on the panel keeps working in its own window (a page's ResizeObserver can't see there)
            await pp.set_viewport_size({"width": 520, "height": 420})
            await pg.wait_for_function("window.sz.length && window.sz.at(-1) > 480")
            await ev("id => window.studioTest.select(id)", lid)
            op = pp.locator("#props input[id$='opacity'], #props input[data-prop='opacity']").first
            if not await op.count():
                op = pp.locator("#props input[type=number]").first
            await op.fill("0.5")
            await op.dispatch_event("change")
            n_undo = (await ev("window.studioTest.history()"))["undo"]
            assert n_undo >= 1
            # the panel's look came along (its stylesheet), and it sized to its own window
            assert await pp.evaluate("getComputedStyle(document.querySelector('.win-h')).display") == "flex"
            # keys pressed in the popped-out window: Ctrl+Z undoes in the Studio; typing in a field doesn't
            await pp.locator(".win-h .win-t").click()
            await pp.keyboard.press("Control+z")
            await pg.wait_for_timeout(100)
            assert (await ev("window.studioTest.history()"))["undo"] == n_undo - 1
            await pp.locator(".win-h .win-t").click()
            await pp.keyboard.press("Space")
            await pg.wait_for_function("window.studioTest.playing()")
            await pp.keyboard.press("Space")
            await pg.wait_for_function("!window.studioTest.playing()")
            inp = pp.locator("#props input[type=number]").first
            await inp.click()
            await pp.keyboard.press("p")  # (typed into the field: no tool change)
            assert await ev("document.body.dataset.tool") == "select"
            # the tool's settings follow the tool there too (the page's body classes are mirrored)
            await pg.keyboard.press("p")
            await pp.wait_for_selector("#penbar", state="visible")
            await pg.keyboard.press("v")
            # a curve popup opens in the popped-out window
            await pg.keyboard.press("p")
            await pp.locator("#optbar .curvebtn").first.click()
            await pp.wait_for_selector(".curvepop")
            await pp.keyboard.press("Escape")
            assert await pp.locator(".curvepop").count() == 0
            await pg.keyboard.press("v")
            await pp.close()
            await pg.wait_for_function("window.studioTest.wins().settings !== 'popped'")
            assert (await wins())["settings"] == prev
            assert await W("settings").locator("#props").count() == 1

            # Track tool with the Tracking window popped out: its buttons work there; the tracker list opens one
            await ev("id => window.studioTest.addSlipTracker(id)", lid)
            pp = await pop("tracking")
            await pp.wait_for_selector(".trk-row")
            assert "1 slip" in await pp.locator(".trk-row").first.text_content()
            await pp.locator(".trk-row").first.click()
            assert await ev("document.body.dataset.tool") == "track"
            assert await pp.is_visible("#trackbar") and await pp.locator(".trk-row.on").count() == 1
            await pp.click("#tp-cancel")
            assert await ev("document.body.dataset.tool") == "select"
            await pp.close()
            await pg.wait_for_function("window.studioTest.wins().tracking !== 'popped'")

            # Export popped out: its fields filled, Cancel closes it (and the browser window)
            await pg.click("#b-export")
            pp = await pop("export")
            assert await pp.evaluate("document.getElementById('ex-dest').value.length > 0")
            assert await pp.locator("#ex-formats input").count() > 0
            async with pp.expect_event("close"):
                await pp.locator("#ex-cancel").evaluate("(b) => setTimeout(() => b.click())")
            assert (await wins())["export"] == "hidden"

            # Layer effects and Shots: pop out, tick an effect there, close with the window's own ✕
            if (await wins())["effects"] == "hidden":
                await pg.keyboard.press("Shift+F3")
            pp = await pop("effects")
            await pp.locator("[data-fxtype]").first.check()
            assert len((await ev("window.studioTest.layers()"))[0].get("filters") or []) == 1
            async with pp.expect_event("close"):
                await pp.locator('[data-wa="close"]').evaluate("(b) => setTimeout(() => b.click())")
            assert (await wins())["effects"] == "hidden"
            await pg.keyboard.press("F8")
            await pg.wait_for_function("document.getElementById('sh-name').value.length > 0")
            pp = await pop("shots")
            assert await pp.locator("#sh-name").input_value()
            # a popped-out window comes back floating after a reload (browsers won't reopen it without a click)
            await pg.reload()
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            assert (await wins())["shots"] == "float"
            assert await W("shots").is_visible()

            # ---- many open / close / dock / pop cycles: nothing piles up (DOM nodes, listeners)
            cdp = await ctx.new_cdp_session(pg)

            async def counts():
                await cdp.send("HeapProfiler.collectGarbage")
                await pg.wait_for_timeout(200)
                c = await cdp.send("Memory.getDOMCounters")
                return c["nodes"], c["jsEventListeners"]

            async def cycle(i):
                await pg.keyboard.press("F8")
                await pg.keyboard.press("Shift+F3")
                await pg.keyboard.press("Shift+F3")
                await W("tracking").locator('[data-wa="left"]').click()
                await W("tracking").locator('[data-wa="float"]').click()
                await W("tracking").locator('[data-wa="right"]').click()
                if i % 5 == 0:
                    pp = await pop("tracking")
                    await pp.close()
                    await pg.wait_for_function("window.studioTest.wins().tracking !== 'popped'")
                await pg.keyboard.press("F8")

            for i in range(5):
                await cycle(i)
            n0, l0 = await counts()
            for i in range(50):
                await cycle(i)
            n1, l1 = await counts()
            assert n1 - n0 < 300 and l1 - l0 < 20, (n0, n1, l0, l1)

            # ---- Reset window layout
            await pg.locator('#menus .mt', has_text="Window").dispatch_event("pointerdown")
            await pg.locator('#menus .menu.open .mi', has_text="Reset window layout").click()
            assert await wins() == {"settings": "right", "effects": "hidden", "tracking": "hidden", "shots": "hidden", "export": "hidden", "fx": "hidden", "graph": "hidden"}
            assert not [e for e in errs if "favicon" not in e], errs
            await b.close()

    asyncio.run(main())


def test_a_pen_drags_in_a_popped_out_window(server):
    """A drag follows the pointer that started it: a pen first used in the popped-out window was taken for another one."""
    _, r = post(server, "/api/new_scene", {"name": "PenPop", "width": 640, "height": 360})

    async def main():
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            b = await p.chromium.launch()
            ctx = await b.new_context(viewport={"width": 1366, "height": 768})
            pg = await ctx.new_page()
            await pg.goto(f"{server}/static/studio.html?folder={r['folder']}&grab={r['grab']}")
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            await pg.evaluate("""() => { studioTest.edit((S) => S.layers.push({ id: "t1", name: "a", type: "text", visible: true, keys: {}, rest: {}, text: "GG",
                font: "Montserrat-ExtraBold.ttf", color: "#ffffff", box_pct: [38, 46, 62, 54], anchor: [50, 50], draw: { start: 0, end: 0.5, ease: "linear", mode: "write" } }));
                studioTest.select("t1"); }""")
            await pg.mouse.click(700, 5)  # (the mouse was the last pointer in the main window)
            await pg.evaluate("studioTest.select('t1')")
            async with ctx.expect_page() as info:
                await pg.click('[data-win="settings"] [data-wa="pop"]')
            pop = await info.value
            await pop.wait_for_selector("#pp-de")
            await pop.evaluate("""() => {
                const lab = document.querySelector(".row:has(> #pp-de) > span:first-child"), q = lab.getBoundingClientRect();
                const go = (type, dx, buttons) => (lab.isConnected ? lab : document.body).dispatchEvent(new PointerEvent(type, { pointerId: 77, pointerType: "pen",
                    isPrimary: true, bubbles: true, cancelable: true, button: type === "pointermove" ? -1 : 0, buttons, clientX: q.x + 4 + dx, clientY: q.y + 4 }));
                go("pointerdown", 0, 1); go("pointermove", 60, 1); go("pointerup", 60, 0); }""")
            assert await pg.evaluate("studioTest.layers()[0].draw.end") > 0.6
            await b.close()

    asyncio.run(main())
