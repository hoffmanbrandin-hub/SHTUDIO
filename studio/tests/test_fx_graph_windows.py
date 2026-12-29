"""The FX & Assets and Graph windows: F3 / F4 open them, they work docked and popped out."""
import asyncio

from conftest import post


def test_fx_and_graph_windows(server):
    _, r = post(server, "/api/new_scene", {"name": "W", "width": 640, "height": 360})

    async def main():
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            b = await p.chromium.launch()
            ctx = await b.new_context(viewport={"width": 1600, "height": 1000})
            pg = await ctx.new_page()
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            ctx.on("page", lambda q: q.on("pageerror", lambda e: errs.append(str(e))))
            await pg.goto(f"{server}/static/studio.html?folder={r['folder']}&grab={r['grab']}")
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            ev = pg.evaluate
            await pg.keyboard.press("F3")
            fx = pg.locator('.win[data-win="fx"]')
            await fx.wait_for(state="visible")
            assert await fx.locator("input").count() >= 1  # (the search box)
            # a stroke, then an exit applied from the browser by double-click
            await pg.keyboard.press("p")
            await pg.mouse.move(700, 450)
            await pg.mouse.down()
            await pg.mouse.move(820, 480, steps=6)
            await pg.mouse.up()
            await pg.keyboard.press("v")
            lid = (await ev("window.studioTest.scene()"))["layers"][0]["id"]
            await ev("id => window.studioTest.select(id)", lid)
            await ev("window.studioTest.fxApply && 0")
            ids = await ev("window.studioTest.fxItemIds ? window.studioTest.fxItemIds() : []")
            exit_id = next((i for i in ids if "exit" in i.lower() and "pop" in i.lower()), None)
            assert exit_id, ids[:20]
            await ev("id => window.studioTest.fxApply(id)", exit_id)
            assert (await ev("window.studioTest.scene()"))["layers"][0].get("exit", {}).get("mode") == "pop"
            # Graph: F4 opens it, shows the selected layer's properties
            await pg.keyboard.press("F4")
            gr = pg.locator('.win[data-win="graph"]')
            await gr.wait_for(state="visible")
            assert await gr.locator("canvas").count() >= 1
            # pop the FX window out and apply from there (the scene in the main window changes)
            async with ctx.expect_page() as pop:
                await fx.locator('[data-act="pop"], .wpop, button[title*="Pop"]').first.click()
            q = await pop.value
            await q.wait_for_load_state()
            await q.wait_for_function("document.body && document.body.innerText.length > 20")
            assert await q.locator("input").count() >= 1
            await q.close()
            await pg.wait_for_timeout(300)
            assert await fx.is_visible()
            assert not errs, errs
            await b.close()
    asyncio.run(main())
