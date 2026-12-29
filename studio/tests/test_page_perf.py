"""Leaks, cross-tool errors and per-frame work in the Studio page (Dec 26 bug / speed pass).

Each check repeats an action many times and compares counts the browser keeps (listeners on the window, DOM
nodes, page layouts), so a leak shows as a count that grows with the number of repeats."""
import asyncio

from conftest import post


async def _listeners(cdp, target="window"):
    o = await cdp.send("Runtime.evaluate", {"expression": target})
    return len((await cdp.send("DOMDebugger.getEventListeners", {"objectId": o["result"]["objectId"]}))["listeners"])


async def _metrics(cdp):
    return {m["name"]: m["value"] for m in (await cdp.send("Performance.getMetrics"))["metrics"]}


def test_page_leaks_and_cross_tool_errors(server):
    _, r = post(server, "/api/new_scene", {"name": "Perf", "width": 1080, "height": 1920})

    async def main():
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1600, "height": 1000})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.on("dialog", lambda d: asyncio.ensure_future(d.accept()))
            await pg.goto(f"{server}/static/studio.html?folder={r['folder']}&grab={r['grab']}")
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            cdp = await pg.context.new_cdp_session(pg)
            await cdp.send("Performance.enable")
            ev, K, M = pg.evaluate, pg.keyboard, pg.mouse
            # a few strokes to work on
            await K.press("p")
            for i in range(4):
                x, y = 600 + i * 70, 300
                await M.move(x, y)
                await M.down()
                await M.move(x + 40, y + 20, steps=4)
                await M.up()
            await K.press("v")
            layers = lambda: ev("studioTest.layers()")  # noqa: E731
            ids = [L["id"] for L in await layers()]
            assert len(ids) == 4

            # right-click menu, closed every way (outside click, Esc, an item): no listener or menu left behind
            await M.click(620, 310, button="right")
            await K.press("Escape")
            w0 = await _listeners(cdp)
            for i in range(15):
                await M.click(620, 310, button="right")
                if i % 3 == 0:
                    await M.click(100, 950)
                elif i % 3 == 1:
                    await K.press("Escape")
                else:
                    await pg.locator(".ctxm button", has_text="Bring forward").click()
            assert await ev("document.querySelectorAll('.ctxm').length") == 0
            assert await _listeners(cdp) == w0

            # the ease-curve popup opened and closed at once (Esc before its click-outside listener was added)
            await ev("id => studioTest.select(id)", ids[0])
            w0 = await _listeners(cdp)
            for _ in range(10):
                await ev("document.querySelector('[data-curve]').click(); dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}))")
            await pg.wait_for_timeout(50)
            assert await ev("document.querySelectorAll('.curvepop').length") == 0
            assert await _listeners(cdp) == w0

            # Ctrl+Z and Delete while dragging a layer wait for the drag: no errors, the layer moved and is still there
            await ev("id => studioTest.select(id)", ids[0])
            x0 = (await ev("id => studioTest.box(id)", ids[0]))[0]
            await M.move(620, 310)
            await M.down()
            await M.move(660, 330, steps=3)
            await K.press("Control+z")
            await K.press("Delete")
            await M.move(700, 340, steps=3)
            await M.up()
            assert not errs, errs
            assert len(await layers()) == 4
            assert (await ev("id => studioTest.box(id)", ids[0]))[0] > x0 + 20
            await K.press("Control+z")  # (and once let go, they work again)
            assert abs((await ev("id => studioTest.box(id)", ids[0]))[0] - x0) < 1

            # keys pressed while a window is open over the page stay in it (Delete used to delete the layers behind)
            await K.press("Control+a")
            await ev("document.getElementById('keys').showModal()")
            await K.press("Delete")
            await K.press("p")
            assert len(await layers()) == 4 and await ev("document.body.dataset.tool") == "select"
            await K.press("Escape")

            # stop + play in the same frame: one frame loop, not one more per restart
            rate = await ev("""async () => {
              const raf = window.requestAnimationFrame; let n = 0;
              window.requestAnimationFrame = (f) => (n++, raf(f));
              const B = document.getElementById('b-play'), wait = (ms) => new Promise((ok) => setTimeout(ok, ms));
              B.click(); await wait(200); n = 0; await wait(500); const one = n;
              for (let i = 0; i < 4; i++) (B.click(), B.click());
              await wait(200); n = 0; await wait(500); const after = n;
              B.click(); window.requestAnimationFrame = raf; return [one, after]; }""")
            assert rate[1] < rate[0] * 1.6, rate

            # draw() no longer forces a page layout (the selection bar's size and place were read every frame), and a
            # scrub frame lays the page out about once (the timeline's width and the panel's scroll were read mid-rebuild)
            await ev("id => studioTest.select(id)", ids[1])
            a = await _metrics(cdp)
            await ev("() => { for (let i = 0; i < 30; i++) studioTest.drawnTrackBoxes(); }")
            c = await _metrics(cdp)
            assert (c["LayoutCount"] - a["LayoutCount"]) / 30 < 0.5
            a = await _metrics(cdp)
            await ev("async () => { for (let i = 0; i < 30; i++) { studioTest.seek((i % 15) / 10); await new Promise((ok) => requestAnimationFrame(ok)); } }")
            c = await _metrics(cdp)
            assert (c["LayoutCount"] - a["LayoutCount"]) / 30 < 2.5
            assert not errs, errs
            await b.close()

    asyncio.run(main())
