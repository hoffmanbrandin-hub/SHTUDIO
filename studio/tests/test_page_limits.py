"""Limits of the Studio page (Dec 26): slow effects come from the preview cache while they hold still, the cache never
shows a stale picture, and a long session's undo history stays capped.

Timings here are headless Chromium without a graphics card (software drawing), so only ratios are checked."""
import asyncio
import math

from conftest import post


def _stroke(i, **extra):
    cx, cy = 15 + (i * 37) % 70, 15 + (i * 53) % 70
    pts = [[round(cx + 6 * math.cos(k / 5 + i) + k * 0.2, 3), round(cy + 5 * math.sin(k / 4 + i), 3), None, None] for k in range(30)]
    return {"id": f"s{i}", "type": "stroke", "name": f"stroke {i}", "points": pts, "color": "#33ddff", "width_pct": 0.6,
            "anchor": [cx, cy], "keys": {}, "draw": {"start": 0, "end": 0.3, "ease": "out", "mode": "draw"}, **extra}


def _spot(i):
    n = 32
    pts = [[round(25 + i * 10 + 8 * math.cos(2 * math.pi * k / n), 3), round(50 + 14 * math.sin(2 * math.pi * k / n), 3), None, None] for k in range(n + 1)]
    return {"id": f"p{i}", "type": "stroke", "name": f"spot {i}", "points": pts, "closed": True, "noline": True, "crisp": True,
            "color": "#000000", "width_pct": 0.2, "anchor": [25 + i * 10, 50], "spot": {"dark": 0.3, "feather_pct": 3},
            "keys": {}, "draw": {"start": 0, "end": 0.3, "ease": "out", "mode": "draw"}}


FX = [{"type": "glow", "size": 0.6, "strength": 2, "color": "#00e5ff"},
      {"type": "shadow", "x": 0.4, "y": 0.4, "blur": 0.4, "opacity": 0.6, "color": "#000000"},
      {"type": "blur", "radius": 0.3}]


def _surface(n=600):
    cs = [[20, 20], [35, 20], [35, 40], [20, 40]]
    plane = [[v + (math.sin(f / 30) if j % 2 == 0 else 0) for p in cs for j, v in enumerate(p)] for f in range(n)]
    return {"id": "surf", "name": "wall", "mode": "surface", "corners": cs, "ref": 0, "start": 0, "end": n / 30,
            "box": [20, 20, 35, 40], "anchors": {}, "plane": plane, "quality": [0.9] * n}


def test_effects_cache_and_long_session(server):
    _, r = post(server, "/api/new_scene", {"name": "Limits", "width": 1920, "height": 1080})
    folder, grab = r["folder"], r["grab"]
    layers = [_stroke(i, filters=[{**FX[i % 3], "id": f"f{i}", "on": True}]) for i in range(9)] + [_spot(i) for i in range(3)]
    layers.append(_stroke(20, follow="surf", follow_ref=0))  # pinned to the surface: warped every frame
    scene = {"width": 1920, "height": 1080, "fps": 30, "duration": 10, "layers": layers, "tracks": [_surface()]}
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
            await pg.wait_for_function("window.studioTest && window.studioTest.ready() && studioTest.layers().length === 13")
            ev = pg.evaluate
            await ev("document.fonts.ready")
            px = "(() => { const c = document.getElementById('cv'); return Array.from(c.getContext('2d').getImageData(0, 0, c.width, c.height).data); })()"

            # the same picture with and without the cache (still layers, after their draw-on)
            await ev("studioTest.cacheOff(true), studioTest.seek(2)")
            plain = await ev(px)
            slow = (await ev("studioTest.drawBench(3, 2)"))["med"]
            await ev("studioTest.cacheOff(false), studioTest.drawBench(2, 2)")
            assert (await ev("studioTest.cache()"))["layers"] >= 12  # every still layer is cached (not the pinned one)
            quick = (await ev("studioTest.drawBench(5, 2)"))["med"]
            await ev("studioTest.seek(2), studioTest.drawBench(1, 2)")
            cached = await ev(px)
            off = sum(abs(a - b) > 8 for a, b in zip(plain, cached))
            assert off < len(plain) * 0.002, off  # (only rounding at soft edges)
            assert quick * 3 < slow, (quick, slow)

            # an edit is never hidden by the cache: recolouring a glowing line changes the picture
            await ev("studioTest.edit((S) => { S.layers[0].color = '#ff0000'; S.layers[0].filters[0].color = '#ff0000'; })")
            await ev("studioTest.drawBench(2, 2)")
            assert await ev(px) != cached
            # a moving layer is drawn fresh: keys make it move, so it leaves the cache
            n0 = (await ev("studioTest.cache()"))["layers"]
            await ev("studioTest.edit((S) => { S.layers[1].keys = { x: [[0, 20], [5, 80]] }; })")
            await ev("studioTest.drawBench(2, 2)")
            assert (await ev("studioTest.cache()"))["layers"] == n0 - 1

            # long session: 250 edits (move, recolour, add, delete) + undo / redo; the history stays capped at 200 steps
            # and the tracker's frame data is shared between steps, not copied into each one
            await ev("""(() => { for (let i = 0; i < 250; i++) studioTest.edit((S, h) => {
                const L = S.layers[i % S.layers.length], k = i % 4;
                if (k === 0) L.anchor = [(L.anchor || [50, 50])[0] + 0.1, (L.anchor || [50, 50])[1]];
                else if (k === 1) L.color = '#' + ((i * 2654435761) % 16777216).toString(16).padStart(6, '0');
                else if (k === 2) S.layers.push({ ...JSON.parse(JSON.stringify(L)), id: h.newId(), follow: undefined });
                else if (S.layers.length > 5) S.layers.splice(S.layers.length - 2, 1);
            }, { quiet: true }); })()""")
            h = await ev("studioTest.history()")
            assert h["undo"] == 200 and h["heavy"] <= 4, h
            await ev("(() => { for (let i = 0; i < 120; i++) studioTest.undo(); for (let i = 0; i < 60; i++) studioTest.redo(); })()")
            h = await ev("studioTest.history()")
            assert h["undo"] == 140 and h["redo"] == 60 and h["heavy"] <= 4, h
            assert (await ev("studioTest.saveCost()"))["ms"] < 200
            assert errs == []
            await b.close()

    asyncio.run(main())


def test_idle_playback_undo_and_folded_panels(server):
    """Nothing runs while idle, playing doesn't turn every layer into text each frame (but shows edits made while it
    plays), folded panels aren't rebuilt while scrubbing, big undo steps are capped, a render gives its sheets back."""
    _, r = post(server, "/api/new_scene", {"name": "Idle", "width": 1920, "height": 1080})
    folder, grab = r["folder"], r["grab"]
    scene = {"width": 1920, "height": 1080, "fps": 30, "duration": 0.5, "tracks": [], "layers": [_stroke(i) for i in range(12)]}
    scene["layers"][3]["matte"] = True  # (drawn on a full-size sheet in a render)
    st, r = post(server, "/api/scene", {"folder": folder, "grab": grab, "action": "save", "scene": scene})
    assert st == 200 and not r.get("error"), r
    count = """window.N = { raf: 0, text: 0, cvs: [] };
      { const raf = requestAnimationFrame, js = JSON.stringify, ce = document.createElement;
        window.requestAnimationFrame = (f) => (N.raf++, raf(f));
        JSON.stringify = (v, ...a) => (v && v.points && N.text++, js(v, ...a));
        document.createElement = function (t, o) { const e = ce.call(this, t, o); t === 'canvas' && N.cvs.push(e); return e; }; }"""

    async def main():
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1400, "height": 900})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            await pg.add_init_script(count)
            await pg.goto(f"{server}/static/studio.html?folder={folder}&grab={grab}")
            await pg.wait_for_function("window.studioTest && window.studioTest.ready() && studioTest.layers().length === 12")
            ev = pg.evaluate
            await pg.wait_for_timeout(1500)
            await ev("N.raf = 0")
            await pg.wait_for_timeout(1500)
            assert await ev("N.raf") == 0  # idle: no frame loop

            # playing: each still layer is turned into text once, not once a frame; an edit meanwhile still shows
            await ev("studioTest.edit((S) => { S.layers[0].keys = { x: [[0, 20], [60, 80]] }; })")
            got = await ev("""async () => { const wait = (ms) => new Promise((ok) => setTimeout(ok, ms)), B = document.getElementById('b-play');
              studioTest.seek(1); B.click(); await wait(300); N.text = N.raf = 0; await wait(700);
              const out = [N.text, N.raf];
              studioTest.edit((S) => { S.layers[5].color = '#ff0000'; }, { quiet: true });
              await wait(300); out.push(studioTest.staleDiff().n); B.click(); return out; }""")
            assert got[1] > 5 and got[0] < got[1] * 3, got  # (11 a frame before)
            assert got[2] == 0, got

            # scrubbing with Settings folded doesn't rebuild it; unfolding shows the playhead's values
            await ev("studioTest.select('s0')")
            fold = "document.querySelector('[data-win=settings] [data-wa=fold]').click()"
            await ev(fold)
            n = await ev("""async () => { let n = 0; const o = new MutationObserver((m) => (n += m.length));
              o.observe(document.getElementById('props'), { childList: true, subtree: true });
              for (let i = 0; i < 10; i++) { studioTest.seek(i / 5); await new Promise((ok) => requestAnimationFrame(ok)); }
              await new Promise((ok) => setTimeout(ok, 50)); o.disconnect(); return n; }""")
            assert n == 0
            html = "document.getElementById('props').innerHTML"
            await ev(fold)
            shown = await ev(html)
            await ev("studioTest.select('s0')")
            assert shown == await ev(html)
            # a folded window that's floated opens (it was an empty title bar)
            await ev(fold)
            await ev("document.querySelector('[data-win=settings] [data-wa=float]').click()")
            assert await ev("document.querySelector('[data-win=settings] .win-b').offsetHeight") > 100

            # the full-size sheets a render draws on are given back
            await ev("document.getElementById('b-render').click()")
            await pg.wait_for_function("studioTest.busy()")
            await pg.wait_for_function("!studioTest.busy()", timeout=60000)
            assert await ev("N.cvs.filter((c) => c.width === 1920).length") == 0

            # 1.6 million characters a step: the oldest steps go before the history takes hundreds of MB
            await ev("studioTest.edit((S) => { S.layers[0].text = 'x'.repeat(1.6e6); })")
            await ev("(() => { for (let i = 0; i < 90; i++) studioTest.edit((S) => { S.layers[0].width_pct = 0.4 + i / 1000; }, { quiet: true }); })()")
            h = await ev("studioTest.history()")
            assert 20 <= h["undo"] < 70 and h["chars"] < 105e6, h
            await ev("studioTest.undo()")
            assert (await ev("studioTest.history()"))["undo"] == h["undo"] - 1
            assert errs == []
            await b.close()

    asyncio.run(main())
