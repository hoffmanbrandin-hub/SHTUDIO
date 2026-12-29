"""The graph panel (web/studio-src/24-graph.js): keys + ease curves like After Effects' Graph Editor.
Mounted on its own (no window manager) and inside a real pop-out window."""
import asyncio

from conftest import post

COUNT_LISTENERS = """
// listeners added to the graph panel's own nodes (the Studio's footage loading adds its own as the playhead moves)
window.__adds = 0;
const add = EventTarget.prototype.addEventListener;
EventTarget.prototype.addEventListener = function (...a) {
  if (this.closest && this.closest(".gr")) window.__adds++;
  return add.apply(this, a);
};
"""


async def _open(p, server, folder, grab):
    b = await p.chromium.launch()
    pg = await b.new_page(viewport={"width": 1600, "height": 1000})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("console", lambda m: m.type == "error" and errs.append(m.text))
    pg.on("dialog", lambda d: asyncio.ensure_future(d.accept()))
    await pg.add_init_script(COUNT_LISTENERS)
    await pg.goto(f"{server}/static/studio.html?folder={folder}&grab={grab}")
    await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
    return b, pg, errs


async def _stroke(pg):
    """A text layer (made through the Studio's own edit(), so it doesn't depend on the page layout)."""
    lid = await pg.evaluate("""() => { let id; window.studioTest.edit((S, { newId }) => { id = newId(); S.layers.push({
        id, name: "label", type: "text", visible: true, follow_camera: false, keys: {}, rest: {}, text: "GG",
        font: "Montserrat-ExtraBold.ttf", color: "#ffffff", shear: 0, box_pct: [38, 46, 62, 54], anchor: [50, 50],
        draw: { start: 0, end: 0.5, ease: "linear", mode: "write" } }); }); return id; }""")
    await pg.evaluate("id => window.studioTest.select(id)", lid)
    return lid


async def _frame(pg):
    await pg.evaluate("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")


def test_graph_panel(server, tmp_path):
    _, r = post(server, "/api/new_scene", {"name": "Graph", "width": 640, "height": 360})

    async def main():
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            b, pg, errs = await _open(p, server, r["folder"], r["grab"])
            ev = pg.evaluate
            keys = lambda prop="x": ev(f"(window.studioTest.scene().layers[0].keys || {{}})['{prop}'] || []")  # noqa: E731
            await ev("window.studioTest.graphMount()")
            await _frame(pg)
            assert "Select a layer" in await pg.inner_text("#graph-test .gr-msg")
            await _stroke(pg)
            await ev("window.studioTest.graphRefresh()")
            await _frame(pg)
            st = await ev("window.studioTest.graphState()")
            assert st["prop"] in ("x", "draw"), st  # (a pen stroke draws on: its Draw on row has keys)
            await ev("window.studioTest.graphPick('x')")
            await _frame(pg)
            assert "diamond" in await pg.inner_text("#graph-test .gr-msg")
            assert await pg.locator("#graph-test .gr-row").count() >= 5
            # ◆ on X: a key at the playhead (0:00)
            await ev("window.studioTest.seek(0)")
            await pg.click("#graph-test [data-gk=x]")
            assert len(await keys()) == 1
            # a second key at 1 s: type a value into the X number (a key, since X has keys now)
            await ev("window.studioTest.seek(1)")
            await ev("window.studioTest.graphRefresh()")
            await _frame(pg)
            await pg.click("#graph-test [data-gv=x]")
            await pg.fill("#graph-test [data-gv=x] input", "70")
            await pg.keyboard.press("Enter")
            ks = await keys()
            assert len(ks) == 2 and abs(ks[1][0] - 1) < 1e-6 and abs(ks[1][1] - 70) < 1e-6
            await pg.click("#graph-test [data-gfit]")
            await _frame(pg)
            # the ruler seeks
            x, _ = await ev("window.studioTest.graphPx(0.5, 0)")
            top = await ev("document.querySelector('#graph-test .gr-base').getBoundingClientRect().top")
            await pg.mouse.click(x, top + 6)
            assert abs(await ev("window.studioTest.now()") - 0.5) < 0.05
            # drag the 1 s key later and higher: whole frames, one undo step
            kx, ky = await ev("window.studioTest.graphKeyXY('x', 1)")
            tx, _ = await ev("window.studioTest.graphPx(1.5, 0)")
            await pg.mouse.move(kx, ky)
            await pg.mouse.down()
            await pg.mouse.move(tx, ky - 30, steps=5)
            await pg.mouse.up()
            ks = await keys()
            fps = (await ev("window.studioTest.scene()"))["fps"]
            assert abs(ks[1][0] - 1.5) < 0.1 and abs(ks[1][0] * fps - round(ks[1][0] * fps)) < 1e-6
            assert ks[1][1] > 70
            await pg.keyboard.press("Control+z")
            ks = await keys()
            assert abs(ks[1][0] - 1) < 1e-6 and abs(ks[1][1] - 70) < 1e-6
            await pg.keyboard.press("Control+Shift+z")
            moved = (await keys())[1][0]
            # click the curve between the keys: its two handles show; dragging one gives a cubic-bezier ease
            await ev("window.studioTest.graphRefresh()")
            await _frame(pg)
            mid = moved / 2
            v = await ev(f"window.studioTest.keyLook(window.studioTest.scene().layers[0].id, {mid}).x")
            cx, cy = await ev(f"window.studioTest.graphPx({mid}, {v})")
            await pg.mouse.click(cx, cy)
            await _frame(pg)
            hs = await ev("window.studioTest.graphHandles()")
            assert hs, await ev("window.studioTest.graphState()")
            await pg.mouse.move(*hs[0])
            await pg.mouse.down()
            await pg.mouse.move(hs[0][0] + 40, hs[0][1] - 20, steps=4)
            await pg.mouse.up()
            e = (await keys())[1][2]
            assert e.startswith("cb:") and len(e[3:].split(",")) == 4
            await pg.keyboard.press("Control+z")
            assert (await keys())[1][2] == "inout"
            # presets + F9 easy ease on the selected key
            await pg.click("#graph-test [data-gfit]")
            await _frame(pg)
            kx, ky = await ev(f"window.studioTest.graphKeyXY('x', {moved})")
            await pg.mouse.click(kx, ky)
            await pg.click("#graph-test [data-gease=bounce]")
            assert (await keys())[1][2] == "bounce", [kx, ky, moved, await keys(), await ev("window.studioTest.graphState()")]
            await pg.click("#graph-test [data-geasy]")
            assert (await keys())[1][2] == "inout"
            # speed graph toggle draws without errors
            await pg.click("#graph-test [data-gmode=speed]")
            await _frame(pg)
            assert (await ev("window.studioTest.graphState()"))["mode"] == "speed"
            await pg.click("#graph-test [data-gmode=value]")
            # no DOM or listener growth over 100 refreshes (playhead moving each time)
            await ev("window.studioTest.graphRefresh()")
            await _frame(pg)
            n0 = (await ev("window.studioTest.graphState()"))["nodes"]
            a0 = await ev("window.__adds")
            await ev("""async () => { for (let i = 0; i < 100; i++) { window.studioTest.seek((i % 30) / 30);
                window.studioTest.graphRefresh(); await new Promise(r => requestAnimationFrame(r)); } }""")
            assert (await ev("window.studioTest.graphState()"))["nodes"] == n0
            assert await ev("window.__adds") == a0
            # box-select both keys, Delete (in the panel): both go
            box = await ev("(() => { const r = document.querySelector('#graph-test .gr-base').getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })()")
            await pg.mouse.move(box[0] + 3, box[1] + 22)
            await pg.mouse.down()
            await pg.mouse.move(box[0] + box[2] - 3, box[1] + box[3] - 3, steps=4)
            await pg.mouse.up()
            assert len((await ev("window.studioTest.graphState()"))["keys"]) == 2
            await pg.keyboard.press("Delete")
            assert await keys() == []
            await pg.keyboard.press("Control+z")
            assert len(await keys()) == 2
            await pg.screenshot(path="/tmp/graph/graph.png")
            assert not errs, errs
            await b.close()

    asyncio.run(main())


def test_graph_in_popup(server, tmp_path):
    _, r = post(server, "/api/new_scene", {"name": "GraphPop", "width": 640, "height": 360})

    async def main():
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            b, pg, errs = await _open(p, server, r["folder"], r["grab"])
            ev = pg.evaluate
            # two X keys, made through the panel in the main window first
            await ev("window.studioTest.graphMount()")
            await _frame(pg)
            lid = await _stroke(pg)
            await ev("window.studioTest.seek(0)")
            await ev("window.studioTest.graphRefresh()")
            await _frame(pg)
            await pg.click("#graph-test [data-gk=x]")
            await ev("window.studioTest.seek(1)")
            await ev("window.studioTest.graphRefresh()")
            await _frame(pg)
            await pg.click("#graph-test [data-gv=x]")
            await pg.fill("#graph-test [data-gv=x] input", "80")
            await pg.keyboard.press("Enter")
            # a real pop-out: head styles copied, the panel mounted in its own document
            async with pg.expect_popup() as pop_info:
                await ev("""() => { const w = window.open('', 'g', 'width=900,height=360');
                    w.document.write('<!doctype html><html><head></head><body style="margin:0"></body></html>'); w.document.close();
                    for (const s of document.querySelectorAll('link[rel=stylesheet], style')) w.document.head.appendChild(w.document.importNode(s, true));
                    const d = w.document.createElement('div'); d.id = 'gpop'; d.style.cssText = 'width:880px;height:340px';
                    w.document.body.appendChild(d); window.__gwin = w; window.studioTest.graphMount(d); }""")
            pop = await pop_info.value
            await pop.set_viewport_size({"width": 900, "height": 360})
            await ev("window.studioTest.graphRefresh()")
            await pop.evaluate("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
            assert await pop.locator("#gpop .gr-row").count() >= 5
            assert await pop.evaluate("!!document.getElementById('graph-css')")
            assert await pop.evaluate("document.querySelector('#gpop .gr-base').width") > 100
            await pop.click("#gpop [data-gfit]")
            await pop.evaluate("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
            # drag the 1 s key in the pop-out (its coordinates are the pop-out's own)
            kx, ky = await ev("window.studioTest.graphKeyXY('x', 1)")
            tx, _ = await ev("window.studioTest.graphPx(1.4, 0)")
            await pop.mouse.move(kx, ky)
            await pop.mouse.down()
            await pop.mouse.move(tx, ky + 25, steps=5)
            await pop.mouse.up()
            ks = (await ev("window.studioTest.scene()"))["layers"][0]["keys"]["x"]
            assert abs(ks[1][0] - 1.4) < 0.1 and ks[1][1] < 80, ks
            # undo (from the main window): one step puts it back
            await pg.bring_to_front()
            await pg.keyboard.press("Control+z")
            ks = (await ev("window.studioTest.scene()"))["layers"][0]["keys"]["x"]
            assert abs(ks[1][0] - 1) < 1e-6 and abs(ks[1][1] - 80) < 1e-6, ks
            # Ctrl+Shift+Z inside the pop-out redoes it (the panel passes undo / redo on from its own window)
            await pop.bring_to_front()
            await pop.click("#gpop .gr-name")
            await pop.keyboard.press("Control+Shift+z")
            ks = (await ev("window.studioTest.scene()"))["layers"][0]["keys"]["x"]
            assert abs(ks[1][0] - 1.4) < 0.1, ks
            # the playhead follows in the pop-out; closing it leaves refreshGraph harmless
            await ev("window.studioTest.seek(0.5)")
            await ev("window.studioTest.graphRefresh()")
            await pop.screenshot(path="/tmp/graph/graph-popup.png")
            await ev("window.__gwin.close()")
            await ev("window.studioTest.graphRefresh()")
            await _frame(pg)
            assert lid
            assert not errs, errs
            await b.close()

    asyncio.run(main())


def test_a_dragged_key_stays_under_the_pointer(server):
    """The value range used to refit under the drag, so every pointer move threw the key further."""
    _, r = post(server, "/api/new_scene", {"name": "GraphDrag", "width": 640, "height": 360})

    async def main():
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            b, pg, errs = await _open(p, server, r["folder"], r["grab"])
            ev = pg.evaluate
            await _stroke(pg)
            await ev("window.studioTest.edit(S => (S.layers[0].keys.x = [[0, 0, 'linear'], [1, 50, 'linear']]))")
            await ev("window.studioTest.graphMount()")
            await _frame(pg)
            await ev("window.studioTest.graphPick('x')")
            await _frame(pg)
            (x, y), (_, to) = await ev("window.studioTest.graphKeyXY('x', 1)"), await ev("window.studioTest.graphPx(1, 54)")
            await pg.mouse.move(x, y)
            await pg.mouse.down()
            for i in range(1, 16):
                await pg.mouse.move(x, y + (to - y) * i / 15)
                await _frame(pg)
            await pg.mouse.up()
            v = (await ev("window.studioTest.scene().layers[0].keys.x"))[1][1]
            assert abs(v - 54) < 1, v
            assert not errs, errs
            await b.close()

    asyncio.run(main())
