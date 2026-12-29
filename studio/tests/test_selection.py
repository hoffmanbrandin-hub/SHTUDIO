"""Canvas selection, timing of new layers and timeline snapping, as a user does it (Playwright + Chromium)."""
import asyncio
import json

import pytest

from conftest import post

pytest.importorskip("playwright.async_api")
from playwright.async_api import async_playwright  # noqa: E402


def test_select_move_time_snap(server):
    post(server, "/api/new_scene", {"name": "Sel", "width": 1920, "height": 1080})
    url = f"{server}/static/studio.html?folder=Sel%20(studio)&grab=scene"

    async def main():
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1600, "height": 1000})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            await pg.goto(url)
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            await pg.evaluate("localStorage.clear()")
            layers = lambda: pg.evaluate("window.studioTest.layers()")
            nsel = lambda: pg.evaluate("document.querySelectorAll('#tl-rows .trow.sel[data-id]').length")

            async def drag(a, c, mods=()):
                for m in mods:
                    await pg.keyboard.down(m)
                await pg.mouse.move(*a)
                await pg.mouse.down()
                await pg.mouse.move(*c, steps=8)
                await pg.mouse.up()
                for m in mods:
                    await pg.keyboard.up(m)

            async def tc(t):
                await pg.click("#tc"); await pg.keyboard.press("Control+a"); await pg.keyboard.type(str(t)); await pg.keyboard.press("Enter")

            # a long diagonal stroke first (its bounding box covers the others), then three short ones, at 1 s
            await pg.keyboard.press("p")
            await drag((300, 560), (1300, 150))
            await tc(1)
            for y in (260, 330, 400):
                await drag((420, y), (560, y + 10))
            Ls = await layers()
            assert len(Ls) == 4
            assert Ls[0]["draw"]["start"] == 0 and all(L["draw"]["start"] == pytest.approx(1) for L in Ls[1:]), \
                "new drawings start at the playhead"

            # Ctrl+drag with the pen = box select (no new stroke), even starting inside the diagonal's box
            await drag((600, 240), (400, 430), ("Control",))
            assert len(await layers()) == 4, "Ctrl+drag with the pen doesn't paint"
            assert await nsel() == 3, await nsel()

            # drag one of them (Ctrl held, as people do): all three move, the diagonal doesn't
            before = await layers()
            await drag((490, 334), (490, 394), ("Control",))
            after = await layers()
            moved = [json.dumps(x) != json.dumps(y) for x, y in zip(before, after)]
            assert moved == [False, True, True, True], moved
            assert len(after) == 4 and await nsel() == 3

            # select tool: Ctrl+A, then drag one: everything moves
            await pg.keyboard.press("v")
            await pg.keyboard.press("Control+a")
            before = await layers()
            await drag((490, 394), (520, 394))
            after = await layers()
            assert all(json.dumps(x) != json.dumps(y) for x, y in zip(before, after)), [(x.get("anchor"), y.get("anchor")) for x, y in zip(before, after)]

            # a click on empty space inside the diagonal's box (away from its line) selects nothing
            await pg.mouse.click(820, 300)
            assert await nsel() == 0

            # timeline: a bar dragged near another layer's start snaps onto it (Alt: free)
            await tc(0)
            bars = await pg.evaluate("[...document.querySelectorAll('#tl-rows .bar')].map(b => {const r=b.getBoundingClientRect(); return [b.dataset.id, r.left, r.top + r.height/2, r.width]})")
            ids = {L["id"]: L for L in await layers()}
            diag = next(bb for bb in bars if ids[bb[0]]["draw"]["start"] == 0)
            other = next(bb for bb in bars if bb[0] != diag[0])
            await drag((diag[1] + diag[3] / 2, diag[2]), (other[1] + diag[3] / 2 - 5, diag[2]))  # lands 5 px short
            snapped = {L["id"]: L for L in await layers()}[diag[0]]["draw"]["start"]
            assert snapped == pytest.approx(1, abs=1e-6), snapped
            assert not errs, errs
            await b.close()

    asyncio.run(main())


def test_timeline_box_select_and_group_drag(server, tmp_path):
    import shutil
    import subprocess
    if not shutil.which("ffmpeg"):
        pytest.skip("needs ffmpeg")
    _, r = post(server, "/api/new_scene", {"name": "TL", "width": 1920, "height": 1080})
    song = tmp_path / "beat.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=220:d=8", str(song)], check=True)
    url = f"{server}/static/studio.html?folder=TL%20(studio)&grab=scene"

    async def main():
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1600, "height": 1000})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            await pg.goto(url)
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            layers = lambda: pg.evaluate("window.studioTest.layers()")
            nsel = lambda: pg.evaluate("document.querySelectorAll('#tl-rows .trow.sel[data-id]').length")

            async def drag(a, c, mods=()):
                for m in mods:
                    await pg.keyboard.down(m)
                await pg.mouse.move(*a)
                await pg.mouse.down()
                await pg.mouse.move(*c, steps=8)
                await pg.mouse.up()
                for m in mods:
                    await pg.keyboard.up(m)

            # three ordinary pen drawings (Animation Assist is off: three separate layers)
            await pg.keyboard.press("p")
            assert not await pg.is_checked("#p-assist")
            for y in (260, 330, 400):
                await drag((420, y), (560, y + 10))
            assert [L["type"] for L in await layers()] == ["stroke"] * 3
            # a song (the + button's file picker)
            async with pg.expect_file_chooser() as fc:
                await pg.click("#a-music")
            await (await fc.value).set_files(str(song))
            await pg.wait_for_function("!document.getElementById('a-hint') || document.getElementById('a-hint').hidden")

            bars = lambda: pg.evaluate("[...document.querySelectorAll('#tl-rows .bar')].map(b => {const r=b.getBoundingClientRect(); return [b.dataset.id, r.left + r.width/2, r.top + r.height/2]})")
            bs = await bars()
            wave = await pg.evaluate("(() => {const r=document.getElementById('wave').getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]})()")
            # Ctrl+box starting ON a bar, over all three rows and the song row
            top = min(wave[1], min(y for _, _, y in bs)) - 2
            await drag((bs[0][1] - 20, top + 4), (bs[0][1] + 60, max(y for _, _, y in bs) + 6), ("Control",))
            assert await nsel() == 3, await nsel()
            assert await pg.evaluate("document.getElementById('tl-audio').classList.contains('sel')")

            # drag one bar (Ctrl still held): all three move by the same time, and the song with them
            s0 = [L["draw"]["start"] for L in await layers()]
            song0 = await pg.evaluate("window.studioTest.audio().music.start_at")
            await drag((bs[1][1], bs[1][2]), (bs[1][1] + 60, bs[1][2]), ("Control",))
            song1 = await pg.evaluate("window.studioTest.audio().music.start_at")
            s1 = [L["draw"]["start"] for L in await layers()]
            assert all(a == pytest.approx(s1[0] - s0[0]) for a in [y - x for x, y in zip(s0, s1)]), (s0, s1)
            assert s1[0] > s0[0]
            assert song1 == pytest.approx(song0 - (s1[0] - s0[0]), abs=1e-3), "the song moved with them (comes in later)"

            # Ctrl+click two bars one by one, then drag: both move
            await pg.mouse.click(1500, bs[0][2])  # empty lane: clears
            assert await nsel() == 0
            bs = await bars()
            for bid, x, y in bs[:2]:
                await pg.keyboard.down("Control")
                await pg.mouse.click(x, y)
                await pg.keyboard.up("Control")
            assert await nsel() == 2
            before = {L["id"]: L["draw"]["start"] for L in await layers()}
            await drag((bs[0][1], bs[0][2]), (bs[0][1] + 60, bs[0][2]), ("Control",))
            after = {L["id"]: L["draw"]["start"] for L in await layers()}
            moved = {k for k in before if before[k] != after[k]}
            assert moved == {bs[0][0], bs[1][0]}, (before, after)
            assert not errs, errs
            await b.close()

    asyncio.run(main())


def test_every_way_of_moving_many_at_once(server):
    """Keyframes, timeline bars and canvas strokes: box-select or Ctrl+click several, then drag one (Ctrl held or not):
    they all move together, every time."""
    _, r = post(server, "/api/new_scene", {"name": "Many", "width": 1920, "height": 1080})

    def L(i, y):
        return {"type": "stroke", "id": f"s{i}", "name": f"stroke {i}", "crisp": True, "width_pct": 1,
                "points": [[20, y, None, None], [40, y, None, None]], "anchor": [30, y],
                "draw": {"start": 0.2, "end": 0.8, "ease": "linear", "mode": "draw"},
                "keys": {"x": [[1.0, 30, "linear"], [2.0, 60, "linear"]]}}
    code, _ = post(server, "/api/scene", {**r, "action": "save", "scene": {"fps": 30, "duration": 4, "width": 1920, "height": 1080,
                                                                            "layers": [L(1, 20), L(2, 40), L(3, 60)]}})
    assert code == 200
    url = f"{server}/static/studio.html?folder=Many%20(studio)&grab=scene"

    async def main():
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1600, "height": 1000})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            await pg.goto(url)
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            keyt = lambda: pg.evaluate("window.studioTest.layers().map(L => L.keys.x.map(k => k[0]))")
            starts = lambda: pg.evaluate("window.studioTest.layers().map(L => L.draw.start)")
            dias = lambda: pg.evaluate("[...document.querySelectorAll('#tl-rows .dia[data-id]')].map(d => {const r=d.getBoundingClientRect(); return [d.dataset.id, +d.dataset.t, r.left + r.width/2, r.top + r.height/2]})")

            async def drag(a, c, mods=()):
                for m in mods:
                    await pg.keyboard.down(m)
                await pg.mouse.move(*a)
                await pg.mouse.down()
                await pg.mouse.move(*c, steps=8)
                await pg.mouse.up()
                for m in mods:
                    await pg.keyboard.up(m)

            async def ctrl_click(x, y):
                await pg.keyboard.down("Control")
                await pg.mouse.click(x, y)
                await pg.keyboard.up("Control")

            async def clear():
                await pg.keyboard.press("Escape")
                await pg.mouse.click(1550, (await dias())[0][3])  # empty lane space

            def moved_all(before, after):
                d = [round(a - b_, 4) for bb, aa in zip(before, after) for b_, a in zip(bb, aa)]
                return len(set(d)) == 1 and d[0] != 0, d

            # 1. Ctrl+box over all 6 keyframes, then Ctrl+drag one of them
            ds = await dias()
            xs, ys = [d[2] for d in ds], [d[3] for d in ds]
            await drag((min(xs) - 15, min(ys) - 10), (max(xs) + 15, max(ys) + 10), ("Control",))
            k0 = await keyt()
            await drag((ds[0][2], ds[0][3]), (ds[0][2] + 50, ds[0][3]), ("Control",))
            ok, d = moved_all(k0, await keyt())
            assert ok, ("ctrl-box + ctrl-drag keyframes", d)

            # 2. the same selection, dragged without Ctrl
            ds = await dias()
            k0 = await keyt()
            await drag((ds[2][2], ds[2][3]), (ds[2][2] - 30, ds[2][3]))
            ok, d = moved_all(k0, await keyt())
            assert ok, ("plain drag keyframes", d)

            # 3. Ctrl+click one keyframe in each layer, then drag one: those three move, the others stay
            await clear()
            ds = await dias()
            firsts = {}
            for lid, t, x, y in ds:
                firsts.setdefault(lid, (t, x, y))
            for t, x, y in firsts.values():
                await ctrl_click(x, y)
            k0 = await keyt()
            t, x, y = list(firsts.values())[1]
            await drag((x, y), (x + 40, y), ("Control",))
            k1 = await keyt()
            assert all(a[0] != b_[0] and a[1] == b_[1] for a, b_ in zip(k1, k0)), (k0, k1)

            # 4. bars: Ctrl+click each bar, then drag one with Ctrl held
            await clear()
            bars = await pg.evaluate("[...document.querySelectorAll('#tl-rows .bar')].map(b => {const r=b.getBoundingClientRect(); return [r.left + r.width/2, r.top + r.height/2]})")
            for x, y in bars:
                await ctrl_click(x, y)
            s0 = await starts()
            await drag(bars[0], (bars[0][0] + 40, bars[0][1]), ("Control",))
            s1 = await starts()
            assert len({round(b_ - a, 4) for a, b_ in zip(s0, s1)}) == 1 and s1[0] != s0[0], (s0, s1)

            # 5. canvas: Ctrl+click each stroke, then drag one (Ctrl held): all three move
            await pg.keyboard.press("v")
            await pg.keyboard.press("Escape")
            pts = await pg.evaluate("['stroke 1','stroke 2','stroke 3'].map(n => window.studioTest.screenPoints(n)[0])")
            for x, y in pts:
                await ctrl_click(x + 20, y)
            a0 = await pg.evaluate("window.studioTest.layers().map(L => JSON.stringify([L.points, L.keys]))")
            await drag((pts[1][0] + 20, pts[1][1]), (pts[1][0] + 20, pts[1][1] + 40), ("Control",))
            a1 = await pg.evaluate("window.studioTest.layers().map(L => JSON.stringify([L.points, L.keys]))")
            assert all(b_ != a for a, b_ in zip(a0, a1)), (a0, a1)
            assert not errs, errs
            await b.close()

    asyncio.run(main())


def test_stretch_many_draw_ons_at_once(server):
    """Several strokes selected: dragging any one bar's start or Done end changes ALL of them by the same amount;
    'Finish all at the playhead' ends them all there."""
    _, r = post(server, "/api/new_scene", {"name": "Str", "width": 1920, "height": 1080})

    def L(i, t):
        return {"type": "stroke", "id": f"s{i}", "name": f"stroke {i}", "crisp": True, "width_pct": 1,
                "points": [[20, 20 * i, None, None], [40, 20 * i, None, None]], "anchor": [30, 20 * i],
                "draw": {"start": t, "end": t + 0.6, "ease": "linear", "mode": "draw"}}
    post(server, "/api/scene", {**r, "action": "save", "scene": {"fps": 30, "duration": 4, "width": 1920, "height": 1080,
                                                               "layers": [L(1, 0.5), L(2, 1.0), L(3, 1.5)]}})
    url = f"{server}/static/studio.html?folder=Str%20(studio)&grab=scene"

    async def main():
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1600, "height": 1000})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            await pg.goto(url)
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            draws = lambda: pg.evaluate("window.studioTest.layers().map(L => [L.draw.start, L.draw.end])")
            handles = lambda side: pg.evaluate(f"[...document.querySelectorAll('#tl-rows .bar .h.{side}')].map(h => {{const r=h.getBoundingClientRect(); return [r.left + r.width/2, r.top + r.height/2]}})")
            bars = await pg.evaluate("[...document.querySelectorAll('#tl-rows .bar')].map(b => {const r=b.getBoundingClientRect(); return [r.left + r.width/2, r.top + r.height/2]})")
            for x, y in bars:
                await pg.keyboard.down("Control")
                await pg.mouse.click(x, y)
                await pg.keyboard.up("Control")
            assert await pg.evaluate("document.querySelectorAll('#tl-rows .trow.sel[data-id]').length") == 3

            async def drag(a, dx, mods=()):
                for m in mods:
                    await pg.keyboard.down(m)
                await pg.mouse.move(*a)
                await pg.mouse.down()
                await pg.mouse.move(a[0] + dx, a[1], steps=8)
                await pg.mouse.up()
                for m in mods:
                    await pg.keyboard.up(m)

            d0 = await draws()
            await drag((await handles("r"))[1], 80)  # stretch one Done end (no Ctrl)
            d1 = await draws()
            de = {round(b_[1] - a[1], 4) for a, b_ in zip(d0, d1)}
            assert len(de) == 1 and de.pop() > 0 and all(a[0] == b_[0] for a, b_ in zip(d0, d1)), (d0, d1)
            await drag((await handles("l"))[0], 30, ("Control",))  # move one start later (Ctrl held)
            d2 = await draws()
            ds = {round(b_[0] - a[0], 4) for a, b_ in zip(d1, d2)}
            assert len(ds) == 1 and ds.pop() > 0, (d1, d2)
            assert await pg.evaluate("document.querySelectorAll('#tl-rows .trow.sel[data-id]').length") == 3, "still all selected"
            # Finish all at the playhead
            await pg.click("#tc"); await pg.keyboard.press("Control+a"); await pg.keyboard.type("3"); await pg.keyboard.press("Enter")
            await pg.click("#mu-done")
            assert [e for _, e in await draws()] == [3, 3, 3]
            assert not errs, errs
            await b.close()

    asyncio.run(main())
