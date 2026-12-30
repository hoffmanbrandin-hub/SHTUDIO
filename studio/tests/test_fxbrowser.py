"""Assets window (23-fxbrowser.js): tabs, search, favourites / recent, apply by double-click / Enter / drag onto
the frame (one undo step each), dimmed items without a selection, inside a popped-out window, and no leaks."""
import asyncio
import shutil
from pathlib import Path

from conftest import post
from test_shots import _video

FOOTAGE = Path("/tmp/footage/smooth.mp4")


def _studio(server, tmp_path):
    folder = tmp_path / "lib" / "Run (my video)"
    folder.mkdir(parents=True)
    if FOOTAGE.exists():
        shutil.copy(FOOTAGE, folder / "run.mp4")
    else:
        _video(folder / "run.mp4", secs=6, tone=False)
    _, r = post(server, "/api/studio_open", {"folder": folder.name})
    return f"{server}/static/studio.html?folder={folder.name}&grab={r['grab']}"


async def _open(p, url):
    b = await p.chromium.launch()
    ctx = await b.new_context(viewport={"width": 1600, "height": 1000})
    pg = await ctx.new_page()
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("console", lambda m: m.type == "error" and errs.append(m.text))
    pg.on("dialog", lambda d: asyncio.ensure_future(d.accept()))
    await pg.goto(url)
    await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
    await pg.keyboard.press("0")  # fit the whole frame in view, whatever the panel layout
    return b, ctx, pg, errs


async def _stroke(pg):
    # (on the frame wherever the layout put it: 60%,20% -> 80%,28%, clear of the middle where new text goes)
    a = await pg.evaluate("window.studioTest.toScreen(60, 20)")
    z = await pg.evaluate("window.studioTest.toScreen(80, 28)")
    await pg.keyboard.press("p")
    await pg.mouse.move(*a)
    await pg.mouse.down()
    await pg.mouse.move(*z, steps=6)
    await pg.mouse.up()
    await pg.keyboard.press("v")


async def _mount(pg):
    """The browser in a fixed box beside the frame (on whichever side has room), as the window manager would."""
    await pg.evaluate("""() => {
        const r = document.getElementById('cv').getBoundingClientRect();
        let d = document.getElementById('fxb-test');
        if (!d) (d = document.createElement('div')), (d.id = 'fxb-test'), document.body.appendChild(d);
        const side = r.left > 330 ? 'left:2px' : 'right:2px';
        d.style.cssText = `position:fixed;${side};top:60px;width:320px;height:560px;z-index:999;border:1px solid #000`;
        window.studioTest.fxMount(d);
    }""")


def test_fx_browser(server, tmp_path):
    url = _studio(server, tmp_path)

    async def main():
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            b, ctx, pg, errs = await _open(p, url)
            ev = pg.evaluate
            sc = lambda: ev("window.studioTest.scene()")  # noqa: E731
            await _mount(pg)
            fx = pg.locator("#fxb-test")
            await fx.locator(".fxb-tab").first.wait_for()
            assert await fx.locator(".fxb-tab").count() == 6
            assert not await fx.locator(".fxb-tab[data-tab=effects], .fxb-tab[data-tab=plugins]").count()
            # Callouts: the built-in pack is listed (from the app, not hard-coded)
            await fx.locator(".fxb-tab[data-tab=callouts]").click()
            await fx.locator('.fxb-list [data-id="asset:Circle it"]').wait_for()
            # every tab is built from the Studio's own data
            ids = await ev("window.studioTest.fxItemIds()")
            for want in ["exit:pop", "loop:wiggle", "cam:Zoom punch", "text:lpop", "text:count", "spot", "hero:outline", "style:Pop in"]:
                assert want in ids, want
            assert not [i for i in ids if i.startswith("fx")]  # (effects live in Layer effects)
            # nothing selected: exits are dimmed with a hint, and double-clicking one just explains
            await fx.locator(".fxb-tab[data-tab=motion]").click()
            pop = fx.locator('.fxb-list [data-id="exit:pop"]')
            assert "off" in await pop.get_attribute("class")
            assert "Select a layer" in await pop.get_attribute("title")
            await pop.dblclick()
            assert not (await sc())["layers"]
            # a stroke, selected: the exit applies with one undo step
            await _stroke(pg)
            lid = (await sc())["layers"][0]["id"]
            await ev("id => window.studioTest.select(id)", lid)
            await ev("window.studioTest.fxRefresh()")
            assert "off" not in await pop.get_attribute("class")
            await pop.hover()
            assert "Applies to:" in await fx.locator(".fxb-info").inner_text()
            await pop.dblclick()
            assert (await sc())["layers"][0]["exit"]["mode"] == "pop"
            await pg.keyboard.press("Control+z")
            assert "exit" not in (await sc())["layers"][0]
            # keyboard: arrows move through items, Enter applies (the arrows don't step the playhead meanwhile)
            t0 = await ev("window.studioTest.now()")
            await pop.click()
            await pg.keyboard.press("ArrowDown")  # pop -> drop
            await pg.keyboard.press("Enter")
            assert (await sc())["layers"][0]["exit"]["mode"] == "drop"
            assert await ev("window.studioTest.now()") == t0
            # / focuses the search; it searches every tab (a style from the Styles tab here)
            await pg.keyboard.press("/")
            assert await ev("document.activeElement.classList.contains('fxb-q')")
            await pg.keyboard.type("dotted")
            await fx.locator('.fxb-list [data-id="style:Dotted"]').wait_for()
            assert await fx.locator(".fxb-list [data-id]").count() == 1
            await pg.keyboard.press("Enter")  # (the first hit)
            assert (await sc())["layers"][0]["dash"] == "dotted"
            await pg.keyboard.press("Escape")
            assert await fx.locator(".fxb-q").input_value() == ""
            # recent row + favourites (kept in browser storage)
            await fx.locator('.fxb-rows [data-id="style:Dotted"]').wait_for()
            await fx.locator(".fxb-tab[data-tab=styles]").click()
            await fx.locator('.fxb-list [data-id="style:Wiggle"]').hover()
            await fx.locator('.fxb-list [data-id="style:Wiggle"] .st').click()
            assert await ev("JSON.parse(localStorage.getItem('vg-fx-fav'))") == ["style:Wiggle"]
            assert await fx.locator('.fxb-rows [data-id="style:Wiggle"]').count() == 1
            # a callout: added as new layers (one undo step) at the playhead
            n0 = len((await sc())["layers"])
            await fx.locator(".fxb-tab[data-tab=callouts]").click()
            await fx.locator('.fxb-list [data-id="asset:X mark"]').hover()
            await fx.locator(".fxb-info svg polyline").first.wait_for()  # its little picture
            await fx.locator('.fxb-list [data-id="asset:X mark"]').dblclick()
            await pg.wait_for_function(f"window.studioTest.scene().layers.length === {n0 + 2}")
            await pg.keyboard.press("Control+z")
            assert len((await sc())["layers"]) == n0
            # text: with no text selected it makes a new text layer in the chosen mode
            await ev("window.studioTest.selectMany([])")
            await fx.locator(".fxb-tab[data-tab=text]").click()
            await fx.locator('.fxb-list [data-id="text:lrise"]').dblclick()
            L = (await sc())["layers"][-1]
            assert L["type"] == "text" and L["draw"]["mode"] == "lrise"
            await fx.locator('.fxb-list [data-id="text:count"]').dblclick()  # (on the selected text now)
            L = (await sc())["layers"][-1]
            assert L["count"]["to"] == 1000 and "{n}" in L["text"]
            # drag onto the frame: a spotlight lands where it's dropped
            await ev("window.studioTest.selectMany([])")  # (the floating selection bar would be in the way)
            await fx.locator(".fxb-tab[data-tab=spot]").click()
            to = await ev("window.studioTest.toScreen(25, 30)")
            await fx.locator('.fxb-list [data-id="spot"]').drag_to(pg.locator("#cv"), target_position=await ev(
                "([x, y]) => { const r = document.getElementById('cv').getBoundingClientRect(); return {x: x - r.left, y: y - r.top}; }", to))
            L = (await sc())["layers"][-1]
            assert L.get("spot") and abs(L["anchor"][0] - 25) < 1.5 and abs(L["anchor"][1] - 30) < 1.5, L["anchor"]
            # dropped on a layer, an exit applies to that layer (the stroke, clear of the text over its middle)
            await ev("window.studioTest.selectMany([])")
            await fx.locator(".fxb-tab[data-tab=motion]").click()
            await fx.locator('.fxb-list [data-id="exit:fade"]').drag_to(pg.locator("#cv"), target_position=await ev(
                "() => { const [x, y] = window.studioTest.toScreen(70, 24); const r = document.getElementById('cv').getBoundingClientRect(); return {x: x - r.left, y: y - r.top}; }"))
            assert (await sc())["layers"][0]["exit"]["mode"] == "fade"
            # heroes need a linked Dolly take: dimmed with the reason
            await fx.locator(".fxb-tab[data-tab=spot]").click()
            assert "off" in await fx.locator('.fxb-list [data-id="hero:glow"]').get_attribute("class")
            assert "off" not in await fx.locator('.fxb-list [data-id="spot"]').get_attribute("class")  # (makes its own layer)
            # icons: none downloaded here -> the download button
            await fx.locator(".fxb-tab[data-tab=icons]").click()
            await fx.locator("[data-act=icons-fetch]").first.wait_for()
            await fx.locator(".fxb-tab[data-tab=motion]").click()
            Path("/tmp/fxbrowser").mkdir(exist_ok=True)
            await pg.screenshot(path="/tmp/fxbrowser/fxbrowser.png")
            await fx.screenshot(path="/tmp/fxbrowser/panel.png")

            # no leaks: building / refreshing 50 times leaves the same DOM and listeners
            cdp = await ctx.new_cdp_session(pg)

            async def counters():
                await cdp.send("HeapProfiler.collectGarbage")
                return await cdp.send("Memory.getDOMCounters")

            await _mount(pg)
            await ev("window.studioTest.fxRefresh()")
            c0 = await counters()
            await ev("const d = document.getElementById('fxb-test'); for (let i = 0; i < 50; i++) { window.studioTest.fxMount(d); window.studioTest.fxRefresh(); }")
            await ev("for (let i = 0; i < 50; i++) window.studioTest.fxRefresh()")
            c1 = await counters()
            assert c1["jsEventListeners"] <= c0["jsEventListeners"] + 5, (c0, c1)
            assert c1["nodes"] <= c0["nodes"] + 200, (c0, c1)
            assert await ev("window.studioTest.fxMounts()") == 1
            assert not errs, errs
            await b.close()

    asyncio.run(main())


def test_fx_browser_in_a_popup(server, tmp_path):
    url = _studio(server, tmp_path)

    async def main():
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            b, ctx, pg, errs = await _open(p, url)
            sc = lambda: pg.evaluate("window.studioTest.scene()")  # noqa: E731
            await _stroke(pg)
            lid = (await sc())["layers"][0]["id"]
            await pg.evaluate("id => window.studioTest.select(id)", lid)
            async with ctx.expect_page() as info:
                await pg.evaluate("""() => {
                    const w = window.open('', 'fxpop', 'width=360,height=600');
                    for (const s of document.head.querySelectorAll('style, link[rel=stylesheet]')) w.document.head.appendChild(w.document.importNode(s, true));
                    const d = w.document.createElement('div');
                    d.style.cssText = 'position:fixed;inset:0';
                    w.document.body.appendChild(d);
                    window.studioTest.fxMount(d);
                }""")
            pop = await info.value
            perrs = []
            pop.on("pageerror", lambda e: perrs.append(str(e)))
            assert await pop.evaluate("!!document.getElementById('fxbrowser-css')")
            await pop.locator(".fxb-tab[data-tab=motion]").click()
            await pop.locator('.fxb-list [data-id="loop:float"]').dblclick()
            assert (await sc())["layers"][0]["loopfx"]["mode"] == "float"
            # keyboard inside the popup
            await pop.locator('.fxb-list [data-id="loop:float"]').click()
            await pop.keyboard.press("ArrowDown")
            await pop.keyboard.press("Enter")
            assert (await sc())["layers"][0]["loopfx"]["mode"] == "pulse"
            # a callout from the popup lands in the main scene
            await pop.locator(".fxb-tab[data-tab=callouts]").click()
            await pop.locator('.fxb-list [data-id="asset:Check mark"]').dblclick()
            await pg.wait_for_function("window.studioTest.scene().layers.length === 2")
            # the selection changing in the main window: the popup's dimming follows
            await pg.evaluate("window.studioTest.selectMany([]); window.studioTest.fxRefresh()")
            await pop.locator(".fxb-tab[data-tab=styles]").click()
            assert "off" in await pop.locator('.fxb-list [data-id="style:Wiggle"]').get_attribute("class")
            # closing the popup: refresh forgets it
            await pop.close()
            await pg.wait_for_function("(window.studioTest.fxRefresh(), window.studioTest.fxMounts() === 0)", timeout=5000)
            assert not errs and not perrs, (errs, perrs)
            await b.close()

    asyncio.run(main())


def test_old_effect_favourites_are_dropped(server, tmp_path):
    """Favourites / recent / the last tab from when effects were listed here: the dead ones go, the rest stay."""
    url = _studio(server, tmp_path)

    async def main():
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            b, ctx, pg, errs = await _open(p, url)
            await pg.evaluate("""() => {
                localStorage.setItem('vg-fx-fav', '["fx:blur", "exit:pop", "fxwin"]');
                localStorage.setItem('vg-fx-recent', '["fx:glow", "asset:Arrow"]');
                localStorage.setItem('vg-fx-tab', 'effects');
            }""")
            await pg.reload()
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            await pg.keyboard.press("F3")
            win = pg.locator('.win[data-win="fx"]')
            assert await win.locator(".win-t").inner_text() == "Assets"
            await win.locator('.fxb-list [data-id="asset:Circle it"]').wait_for()
            assert await win.locator(".fxb-tab.on").get_attribute("data-tab") == "callouts"
            chips = await win.locator(".fxb-rows [data-id]").evaluate_all("ns => ns.map(n => n.dataset.id)")
            assert chips == ["exit:pop", "asset:Arrow"]
            assert await pg.evaluate("[localStorage.getItem('vg-fx-fav'), localStorage.getItem('vg-fx-recent')]") == ['["exit:pop"]', '["asset:Arrow"]']
            # the Effects menu: Layer effects first, and Assets opens this window
            await win.locator('[data-wa="close"]').click()
            await pg.click('#menus .mt:text-is("Effects")')
            items = await pg.locator("#menus .menu.open .mi span:first-child").all_inner_texts()
            assert items[0] == "Layer effects…" and sum("Assets" in i for i in items) == 1
            await pg.locator("#menus .menu.open .mi", has_text="Assets").click()
            await win.wait_for(state="visible")
            assert not errs, errs
            await b.close()

    asyncio.run(main())
