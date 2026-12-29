"""A full walk through the Studio as a user would: every tool, shapes, lines, point editing, filters, keyframes,
curve editor, copy/paste, Record motion, every menu item, guides, panels, 40 undos/redos, save + reload, and a
render. Slow (about a minute); needs Playwright + Chromium (skipped without them)."""
import asyncio
import json
import math

import pytest

from conftest import post

pytest.importorskip("playwright.async_api")
from playwright.async_api import async_playwright  # noqa: E402


def test_walkthrough(server):
    _, r = post(server, "/api/new_scene", {"name": "QA", "width": 1920, "height": 1080})
    url = f"{server}/static/studio.html?folder=QA%20(studio)&grab=scene"
    results = []

    def ok(name, cond, extra=""):
        results.append((name, bool(cond), extra))

    async def main():
        async with async_playwright() as p:
            b = await p.chromium.launch(); pg = await b.new_page(viewport={"width":1600,"height":1000})
            errs=[]; pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.on("dialog", lambda d: asyncio.ensure_future(d.accept("Renamed")))
            await pg.goto(url); await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            await pg.evaluate("localStorage.clear()")
            nlayers = lambda: pg.evaluate("document.querySelectorAll('#tl-rows .trow[data-id]').length")
            async def tc(t):
                await pg.click("#tc"); await pg.keyboard.press("Control+a"); await pg.keyboard.type(str(t)); await pg.keyboard.press("Enter")
            async def drag(a, b, steps=6, mods=()):
                await pg.mouse.move(*a); await pg.mouse.down()
                for m in mods: await pg.keyboard.down(m)
                await pg.mouse.move(*b, steps=steps)
                await pg.mouse.up()
                for m in mods: await pg.keyboard.up(m)
            # --- pen + QuickShape
            await pg.keyboard.press("p")
            await pg.mouse.move(400, 300); await pg.mouse.down()
            for i in range(1, 46):
                a = i/40*2*math.pi; await pg.mouse.move(340 + 60*math.cos(a), 300 + 55*math.sin(a))
            await pg.wait_for_timeout(750); qs = await pg.text_content("#p-pressure"); await pg.mouse.up()
            ok("pen + QuickShape circle", "circle" in qs or "ellipse" in qs, qs)
            await drag((500, 500), (650, 560), 10)
            ok("pen freehand stroke", await nlayers() == 2, await nlayers())
            # --- shapes
            await pg.keyboard.press("u")
            for kind, a, bb in [("rect", (700, 200), (820, 280)), ("ellipse", (850, 200), (950, 290)), ("polygon", (980, 200), (1060, 280)),
                                ("star", (700, 320), (800, 420)), ("line", (850, 330), (950, 400)), ("arrow", (980, 330), (1080, 380))]:
                await pg.select_option("#s-kind", kind); await drag(a, bb)
            ok("shape tool: 6 shapes", await nlayers() == 8, await nlayers())
            await pg.check("#s-fill"); await pg.select_option("#s-kind", "rect"); await drag((700, 450), (780, 520), mods=("Shift",))
            # --- line tool
            await pg.keyboard.press("l"); await pg.select_option("#l-arrow", "both")
            for pt in [(850, 450), (900, 520), (900, 520), (950, 450)]: await pg.mouse.click(*pt)  # 2nd line joins the 1st
            for pt in [(1000, 450), (1080, 450), (1080, 450), (1040, 520), (1040, 520), (1000, 450)]: await pg.mouse.click(*pt)
            ok("line tool: lines join, both ends close", await nlayers() == 11, await nlayers())
            closed = await pg.evaluate("window.studioTest.layers().filter(L => L.closed && L.name === 'line').length")
            ok("joined ends make a closed shape", closed == 1, closed)
            await pg.mouse.click(1100, 600); await pg.keyboard.press("v")
            ok("switching tool drops a half-placed line", await nlayers() == 11, await nlayers())
            await pg.keyboard.press("l"); await pg.mouse.click(1100, 600); await pg.mouse.click(1150, 640); await pg.keyboard.press("v")
            # --- save + reload: everything survives the Python clean
            await pg.keyboard.press("Control+s"); await pg.wait_for_timeout(500)
            before = await pg.evaluate("JSON.stringify(window.studioTest.layers())")
            await pg.reload(); await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            after = await pg.evaluate("JSON.stringify(window.studioTest.layers())")
            lb, la = json.loads(before), json.loads(after)
            keys = ["type", "crisp", "closed", "fill", "noline", "arrow", "dash"]
            ok("save/reload keeps shapes", len(lb) == len(la) and all({k: x.get(k) for k in keys} == {k: y.get(k) for k in keys} for x, y in zip(lb, la)),
               [(x.get("name"), {k: x.get(k) for k in keys}) for x, y in zip(lb, la) if {k: x.get(k) for k in keys} != {k: y.get(k) for k in keys}][:3])
            await tc(2)
            # --- filters: every type on the star, each frame renders
            star = await pg.evaluate("window.studioTest.layers().findIndex(L => L.name === 'star')")
            n = await nlayers()
            await pg.click(f"#tl-rows .trow:nth-child({n - star}) .nm .lname")
            types = await pg.evaluate("Object.keys(window.studioTest.FX)")
            for t in types: await pg.select_option("#fx-add", t); await pg.wait_for_timeout(30)
            fl = await pg.evaluate("window.studioTest.layers().find(L => L.name === 'star').filters.length")
            ok("all filter types added", fl == len(types), f"{fl}/{len(types)}")
            a = await pg.evaluate("window.studioTest.alpha(2).then(a => a.filter(v => v > 0).length)")
            ok("frame with every filter renders", a > 1000, a)
            # keyframe a filter setting, scrub its label, change order, toggle, delete
            await pg.click("[data-key^='fx.']"); await tc(2.5)
            first = await pg.query_selector("#props [data-fx]"); fid = await first.get_attribute("id")
            await pg.fill(f"#{fid}", "0.9"); await pg.press(f"#{fid}", "Enter")
            k = await pg.evaluate("Object.keys(window.studioTest.layers().find(L => L.name === 'star').keys).filter(k => k.startsWith('fx.')).length")
            ok("filter setting keyframed", k >= 1, k)
            lab = pg.locator(f"#props .row:has(#{fid}) > span").first; await lab.scroll_into_view_if_needed(); bb = await lab.bounding_box()
            await drag((bb["x"] + 10, bb["y"] + 8), (bb["x"] + 60, bb["y"] + 8))
            await pg.click("[data-fxmove='1,-1']"); await pg.click("[data-fxon]"); await pg.click("[data-fxdel]")
            fl2 = await pg.evaluate("window.studioTest.layers().find(L => L.name === 'star').filters.length")
            ok("filter reorder/toggle/delete", fl2 == len(types) - 1, fl2)
            # --- Edit points: warp, Alt+add, delete
            await pg.keyboard.press("a")
            star0 = await pg.evaluate("window.studioTest.layers().find(L => L.name === 'star').points")
            pts0 = len(star0)
            P = await pg.evaluate("window.studioTest.screenPoints('star')")
            await pg.fill("#d-warp", "10"); await pg.dispatch_event("#d-warp", "input")
            await drag(tuple(P[1]), (P[1][0] + 40, P[1][1] - 20))
            moved = await pg.evaluate("window.studioTest.layers().find(L => L.name === 'star').points")
            ok("warp moves the point and its neighbours", sum(1 for a, b in zip(moved, star0) if a[:2] != b[:2]) >= 2)
            P = await pg.evaluate("window.studioTest.screenPoints('star')")
            mid = [(P[5][0] + P[6][0]) / 2, (P[5][1] + P[6][1]) / 2]
            await pg.keyboard.down("Alt"); await pg.mouse.click(*mid); await pg.keyboard.up("Alt")
            pts1 = await pg.evaluate("window.studioTest.layers().find(L => L.name === 'star').points.length")
            ok("Alt+click adds a point", pts1 == pts0 + 1, (pts0, pts1))
            await pg.keyboard.press("Delete")
            pts2 = await pg.evaluate("window.studioTest.layers().find(L => L.name === 'star').points.length")
            ok("Delete removes the point, not the layer", pts2 == pts0 and await nlayers() == n, (pts2, await nlayers()))
            for _ in range(3): await pg.keyboard.press("Control+z")
            await pg.keyboard.press("Delete")
            ok("Delete after undo is safe (no stale point; deletes the layer like Illustrator)", not errs)
            # --- select tool: marquee, group, transform handles, snapping guides, context menus
            await pg.keyboard.press("v"); await drag((300, 150), (1100, 560))
            ok("marquee select", "layers selected" in (await pg.text_content("#sb-sel")))
            await pg.keyboard.press("Control+g"); await pg.keyboard.press("Control+Shift+g")
            await pg.keyboard.press("Escape")
            await pg.mouse.click(760, 240, button="right"); m = await pg.query_selector_all(".ctxm .mi")
            ok("right-click layer menu", len(m) > 8, len(m)); await pg.click(".ctxm .mi:has-text('Rename')")
            ok("rename via menu", any(L["name"] == "Renamed" for L in await pg.evaluate("window.studioTest.layers()")))
            cvb = await (await pg.query_selector("#cv")).bounding_box()
            await pg.mouse.click(cvb["x"] + cvb["width"] - 40, cvb["y"] + cvb["height"] - 40, button="right"); ok("right-click empty canvas", len(await pg.query_selector_all(".ctxm .mi")) > 3)
            await pg.keyboard.press("Escape"); await pg.mouse.click(5, 990)
            # --- keyframes, curve editor, copy/paste, record motion, motion path
            await pg.click("#tl-rows .trow:nth-child(1) .nm .lname"); await tc(0)
            await pg.click('[data-key="x"]'); await tc(1)
            # (the panel redraws for the new time a moment later: wait for it, or the fill lands in the old field)
            await pg.wait_for_function("[...document.querySelectorAll('h3')].some(h => h.textContent.includes('at 1.00s'))")
            await pg.fill("#pp-x", "30"); await pg.press("#pp-x", "Enter")
            await pg.click('[data-curve="pp-kease"]'); await pg.click(".curvepop button:has-text('Overshoot')"); await pg.click(".curvepop button:has-text('Done')")
            ok("curve ease applied", "cb:" in await pg.input_value("#pp-kease"))
            await pg.keyboard.press("Control+c"); await pg.click("#tl-rows .trow:nth-child(2) .nm .lname"); await tc(1.5); await pg.keyboard.press("Control+v")
            ok("copy/paste keyframes", len(await pg.query_selector_all("#tl-rows .trow:nth-child(2) .dia")) >= 2)
            await tc(0); await pg.keyboard.press("r")
            P2 = await pg.evaluate("window.studioTest.screenPoints(window.studioTest.layers().at(-2).name)")
            c = P2[len(P2)//2]; await pg.mouse.move(*c); await pg.mouse.down()
            for i in range(20):
                await pg.mouse.move(c[0] + i*4, c[1] + 10*math.sin(i/3)); await pg.wait_for_timeout(25)
                if i % 6 == 0: print("   rec tc", await pg.text_content("#tc"))
            await pg.mouse.up(); await pg.wait_for_timeout(200)
            ok("record motion", "Recorded" in (await pg.text_content("#toast")), (await pg.text_content("#toast"))[:60])
            # --- menus: every item that doesn't leave the page or open a file picker
            skip = ("Close", "Place picture", "Add music", "Export", "Send to CapCut", "Render", "Versions", "Hide / show panels")
            count = 0
            for mi in range(6):  # File, Edit, Layer, Animation, Effects, View
                items = await pg.evaluate(f"[...document.querySelectorAll('#menus .menu:nth-child({mi+1}) .mi:not([hidden]) span:first-child')].map(s => s.textContent)")
                for name in items:
                    if name.startswith(skip): continue
                    await pg.click(f"#menus .menu:nth-child({mi+1}) .mt")
                    await pg.click(f"#menus .menu.open .mi:has-text('{name}')"); count += 1
                    if await pg.is_visible("#keys"): await pg.click("#keys-close")
                    await pg.wait_for_timeout(50)
                    await pg.evaluate("document.querySelectorAll('dialog[open]').forEach(d => d.close())")  # e.g. Effects ▸ Assets
            ok("every menu item runs", not errs, f"{count} items")
            # --- timeline bar, rulers/guides, panel folding, resize
            th = await (await pg.query_selector("#tl-thumb")).bounding_box()
            await drag((th["x"] + th["width"] - 3, th["y"] + 4), (th["x"] + th["width"] / 2, th["y"] + 4))
            await pg.dblclick("#tl-scroll")
            cv = await (await pg.query_selector("#cv")).bounding_box()
            await drag((cv["x"] + 300, cv["y"] + 6), (cv["x"] + 300, cv["y"] + 200))
            ok("guide from ruler", '"y":[' in (await pg.evaluate("localStorage.getItem('vg-guides:QA (studio)/scene')") or ""))
            await pg.click("#props h3.fold >> nth=0"); await pg.click("#props h3.fold >> nth=0")
            sv = await (await pg.query_selector("#split-v")).bounding_box(); await drag((sv["x"] + 200, sv["y"] + 2), (sv["x"] + 200, sv["y"] - 60))
            # --- undo everything back, redo forward: no errors
            for _ in range(40): await pg.keyboard.press("Control+z")
            for _ in range(40): await pg.keyboard.press("Control+Shift+z")
            ok("40 undos / redos", not errs)
            # --- a real render of the whole thing (filters, shapes, arrows, boil, grain)
            await pg.click("#b-render")
            for _ in range(400):
                await pg.wait_for_timeout(250); tx = await pg.text_content("#toast")
                if "Rendered" in tx or "⚠" in tx: break
            ok("render everything", "Rendered" in tx, tx[:80])
            ok("no page errors at all", not errs, errs[:3])
            await b.close()

    try:
        asyncio.run(main())
    except Exception as exc:  # noqa: BLE001
        if "Executable doesn't exist" in str(exc):
            pytest.skip("no Chromium for Playwright")
        raise
    failed = [f"{n} ({x})" for n, good, x in results if not good]
    assert not failed, failed
    assert len(results) >= 25
