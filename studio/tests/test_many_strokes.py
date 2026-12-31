"""Lots of strokes on one wall: drawn together they look the same as one by one (preview and render), far quicker, and
Combine turns them into one timeline row that opens again (Playwright)."""
import asyncio

import pytest

from conftest import post

pytest.importorskip("playwright.async_api")
from playwright.async_api import async_playwright  # noqa: E402

MAKE = """(n) => studioTest.edit((S) => {
  S.duration = 3; S.auto_length = false;
  const plane = Array.from({ length: 91 }, (_, i) => { const d = i / 10; return [20 + d, 20 + d, 80 + d, 22 - d, 76 + d, 80 - d, 24 - d, 74, 1]; });
  S.tracks = [{ id: 'w', name: 'Wall', mode: 'surface', start: 0, end: 3, ref: 0, corners: [[20, 20], [80, 22], [76, 80], [24, 74]], box: [0, 0, 9, 9], quality: Array(91).fill(1), plane }];
  S.layers = Array.from({ length: n }, (_, i) => ({
    id: 's' + i, name: 'stroke ' + i, type: 'stroke', visible: true, color: ['#ff5050', '#50ff50', '#5080ff'][i % 3], width_pct: 0.8, keys: {}, rest: i % 7 ? {} : { opacity: 0.5 },
    draw: { start: i * 0.02, end: i * 0.02 + 0.3, ease: 'out', mode: 'draw' }, follow: 'w', follow_ref: 0, ...(i % 5 ? {} : { glow: { radius_pct: 0.6, strength: 0.8 } }),
    points: Array.from({ length: 20 }, (_, k) => [25 + (i % 12) * 4 + k / 8, 25 + Math.floor(i / 12) * 9 + 5 * Math.sin(k / 4), null, null]) }));
  S.layers[5].out = 2; S.layers[9].follow_ref = 1; S.layers[14].rest = { tx: 30 };
})"""


def test_many_strokes_on_a_wall(server):
    _, r = post(server, "/api/new_scene", {"name": "Many", "width": 960, "height": 540, "fps": 30})

    async def main():
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1500, "height": 950})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            ev = pg.evaluate
            await pg.goto(f"{server}/static/studio.html?folder={r['folder']}&grab={r['grab']}")
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            await ev(MAKE, 60)
            for t in (0.5, 1.2, 1.9, 2.0, 2.7):  # drawing on, after an end point, all done (kept picture, warped again)
                await ev(f"studioTest.seek({t})")
                for _ in range(3):
                    d = await ev("studioTest.staleDiff()")
                assert d["n"] < 400 and d["max"] < 30, (t, d)  # (soft edges only)
                off = await ev(f"""(async () => {{ const a = await studioTest.alpha({t}), b = await studioTest.alpha({t}, true);
                    let far = 0, sum = 0; for (let i = 0; i < a.length; i++) {{ sum += b[i]; if (Math.abs(a[i] - b[i]) > 24) far++; }} return [far, sum / 255]; }})()""")
                assert off[1] > 500 and off[0] < 60, (t, off)
            # an edit shows straight away
            await ev("studioTest.edit((S) => (S.layers[20].color = '#ffffff'))")
            assert (await ev("studioTest.staleDiff()"))["n"] < 400

            # Combine: one row, everything still there
            rows = "document.querySelectorAll('#tl-rows .trow[data-id]').length"
            before = await ev("studioTest.layers()")
            assert await ev(rows) == 60
            await pg.keyboard.press("v")
            await pg.keyboard.press("Control+a")
            await pg.click("#sb-combine")
            assert await ev(rows) == 1 and await pg.inner_text("#tl-rows .folded .lname") == "Drawing 1"
            assert [L["id"] for L in await ev("studioTest.layers()")] == [L["id"] for L in before]
            await pg.click("#tl-rows .folded [data-eye]")
            assert all(L["visible"] is False for L in await ev("studioTest.layers()"))
            await pg.click("#tl-rows .folded [data-eye]")
            assert all(L["visible"] for L in await ev("studioTest.layers()"))
            box = await pg.locator("#tl-rows .folded .bar").bounding_box()  # drag the row's bar: all of them move in time
            await pg.mouse.move(box["x"] + box["width"] / 2, box["y"] + 4)
            await pg.mouse.down()
            await pg.mouse.move(box["x"] + box["width"] / 2 + 60, box["y"] + 4, steps=4)
            await pg.mouse.up()
            moved = await ev("studioTest.layers()")
            d = moved[0]["draw"]["start"] - before[0]["draw"]["start"]
            assert d > 0.05 and all(abs(m["draw"]["start"] - o["draw"]["start"] - d) < 0.04 for m, o in zip(moved, before))
            await pg.keyboard.press("Control+z")
            # its right end: the whole drawing takes longer, each stroke keeps its place in it
            async def pull(sel, dx):
                h = await pg.locator(sel).bounding_box()
                x, y = h["x"] + h["width"] / 2, h["y"] + h["height"] / 2
                await pg.mouse.move(x, y)
                await pg.mouse.down()
                await pg.mouse.move(x + dx, y, steps=6)
                await pg.mouse.up()
                return await ev("studioTest.layers()")
            long = await pull("#tl-rows .folded .h.r", 90)
            k = long[-1]["draw"]["end"] / before[-1]["draw"]["end"]
            assert k > 1.05 and all(abs(m["draw"]["start"] - o["draw"]["start"] * k) < 0.06 and m["follow_ref"] == o["follow_ref"] for m, o in zip(long, before))
            await pg.keyboard.press("Control+z")
            # rename the row, save, open it again after a reload
            await pg.locator("#tl-rows .folded .lname").dblclick()
            await pg.keyboard.type("Logo")
            await pg.keyboard.press("Enter")
            assert await pg.inner_text("#tl-rows .folded .lname") == "Logo"
            await pg.keyboard.press("Control+s")
            await pg.wait_for_timeout(700)
            await pg.reload()
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            assert await ev(rows) == 1 and await pg.inner_text("#tl-rows .folded .lname") == "Logo"
            await pg.click("#tl-rows .folded [data-fold]")
            assert await ev(rows) == 60

            # a bar squeezed down to nothing can still be stretched again, from either end
            await ev("studioTest.edit((S) => { S.layers = [S.layers[8]]; S.layers[0].draw.start = S.layers[0].draw.end = 1; delete S.layers[0].group; })")
            L = (await pull("#tl-rows .bar .h.r", 80))[0]["draw"]
            assert L["start"] == 1 and L["end"] > 1.1, L
            await pull("#tl-rows .bar .h.r", -400)
            L = (await pull("#tl-rows .bar .h.l", -80))[0]["draw"]
            assert L["start"] < 0.95 and L["end"] == 1, L
            assert not errs, errs
            await b.close()

    asyncio.run(main())


def test_unfinished_preview_never_smears_over_another_camera(server):
    """Paused before a drawing starts, on a camera where its wall is right beside or behind the lens: no 40% preview of
    it stretched over the picture. On its own camera, just before it starts, the preview is there."""
    _, r = post(server, "/api/new_scene", {"name": "Cams", "width": 960, "height": 540, "fps": 30})
    make = """() => studioTest.edit((S) => {
      S.duration = 3; S.auto_length = false;
      const own = [30, 30, 70, 30, 70, 70, 30, 70, 1], beside = [-900, -700, 2400, -1500, 3000, 2600, -1200, 1900, 1], behind = [30, 30, 70, 32, 72, 70, 28, 71, -1];
      S.tracks = [{ id: 'w', name: 'Wall', mode: 'surface', start: 0, end: 3, ref: 2, corners: [[30, 30], [70, 30], [70, 70], [30, 70]], box: [0, 0, 9, 9], quality: Array(91).fill(1),
        plane: Array.from({ length: 91 }, (_, i) => (i < 15 ? beside : i < 30 ? behind : own)) }];
      S.layers = [0, 1, 2].map((i) => ({ id: 's' + i, name: 's' + i, type: 'stroke', visible: true, color: '#ffffff', width_pct: 3, keys: {}, rest: {}, follow: 'w', follow_ref: 2,
        draw: { start: 2, end: 2.4, ease: 'out', mode: 'draw' }, points: [[35, 40 + i * 8, null, null], [65, 40 + i * 8, null, null]] }));
    })"""
    seen = """(t) => { studioTest.seek(t); const c = [...document.querySelectorAll('#viewport canvas')].sort((a, b) => b.width - a.width)[0], o = document.getElementById('o-ghost');
      const px = () => c.getContext('2d').getImageData(0, 0, c.width, c.height).data; o.checked = false; o.onchange(); const a = px(); o.checked = true; o.onchange(); const b = px();
      let n = 0; for (let i = 0; i < a.length; i += 4) if (Math.abs(a[i] - b[i]) + Math.abs(a[i + 3] - b[i + 3]) > 20) n++; return n / (a.length / 4); }"""

    async def main():
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1500, "height": 950})
            await pg.goto(f"{server}/static/studio.html?folder={r['folder']}&grab={r['grab']}")
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            await pg.evaluate(make)
            got = [await pg.evaluate(seen, t) for t in (0.2, 0.7, 1.5)]
            assert got[0] == 0 and got[1] == 0 and 0.005 < got[2] < 0.1, got
            await b.close()

    asyncio.run(main())
