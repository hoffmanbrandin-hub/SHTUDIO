"""Layer effects and the look settings with several layers selected (14-effects-window.js, 06): one change reaches them
all, in one undo step, and what differs between the layers says so."""
import asyncio

from conftest import post


def _run(server, body, n=18):
    """body(pg, ev, layers, pick, undo) on a page with n drawn strokes, all selected, Layer effects open."""
    _, r = post(server, "/api/new_scene", {"name": "Word", "width": 1280, "height": 720})

    async def main():
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1500, "height": 950})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            await pg.goto(f"{server}/static/studio.html?folder={r['folder']}&grab={r['grab']}")
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            ev = pg.evaluate
            await pg.keyboard.press("p")
            box = await pg.locator("#cv").bounding_box()
            for i in range(n):
                x, y = box["x"] + box["width"] * (0.12 + i * 0.04), box["y"] + box["height"] * 0.4
                await pg.mouse.move(x, y)
                await pg.mouse.down()
                await pg.mouse.move(x + 16, y + 40, steps=3)
                await pg.mouse.up()
            await pg.keyboard.press("v")
            layers = lambda: ev("window.studioTest.layers()")  # noqa: E731
            ids = [L["id"] for L in await layers()]
            assert len(ids) == n

            async def pick(which):
                await ev("ids => window.studioTest.selectMany(ids)", [ids[i] for i in which])

            async def undo(before):
                """One Ctrl+Z takes all of it back; then it's put back with Redo."""
                now = await layers()
                assert now != before
                await pg.keyboard.press("Control+z")
                assert await layers() == before
                await pg.keyboard.press("Control+Shift+z")
                assert await layers() == now

            await pick(range(n))
            await pg.keyboard.press("Shift+F3")
            await body(pg, ev, layers, pick, undo)
            assert not errs, errs
            await b.close()

    asyncio.run(main())


def _all(Ls, type_, p):
    return [next(f for f in L["filters"] if f["type"] == type_)[p] for L in Ls]


async def _drag_slider(pg, slider, to):
    bb = await slider.bounding_box()
    y = bb["y"] + bb["height"] / 2
    await pg.mouse.move(bb["x"] + 4, y)
    await pg.mouse.down()
    await pg.mouse.move(bb["x"] + bb["width"] * to, y, steps=8)
    await pg.mouse.up()


def test_add_change_and_remove_on_18_strokes(server):
    async def body(pg, ev, layers, pick, undo):
        win = pg.locator('.win[data-win="effects"]')
        assert "18 layers" in await win.locator(".win-t").inner_text()
        # add
        before = await layers()
        await win.locator('[data-pick="glow.0"] input').check()
        Ls = await layers()
        assert all([f["type"] for f in L["filters"]] == ["glow"] for L in Ls)
        assert len({L["filters"][0]["id"] for L in Ls}) == 18  # (each its own)
        await undo(before)
        # a slider drag, a colour
        before = await layers()
        await _drag_slider(pg, win.locator('.row:has([data-fx$=".size"]) .sl'), 0.5)
        sizes = _all(await layers(), "glow", "size")
        assert len(set(sizes)) == 1 and 4 < sizes[0] < 6, sizes
        await undo(before)
        before = await layers()
        await win.locator("[data-fxc]").fill("#ff8800")
        assert set(_all(await layers(), "glow", "color")) == {"#ff8800"}
        await undo(before)
        # off and on again: the settings stay
        before = await layers()
        await win.locator('[data-pick="glow.0"] input').uncheck()
        assert not any(_all(await layers(), "glow", "on")) and "Turned off" in await win.locator(".fxpart").inner_text()
        await undo(before)
        await win.locator('[data-pick="glow.0"] input').check()
        assert _all(await layers(), "glow", "size") == sizes
        # order: a second effect, moved to run first
        await win.locator('[data-pick="blur.0"] input').check()
        before = await layers()
        await win.locator('[data-fxgo="-1"]').click()
        assert all([f["type"] for f in L["filters"]] == ["blur", "glow"] for L in await layers())
        assert await win.locator('[data-fxgo="-1"]').is_disabled()
        await undo(before)
        # a keyframe on every layer; then a change at another time keys them all there
        before = await layers()
        await win.locator('[data-key$=".radius"]').click()
        await undo(before)
        await ev("window.studioTest.seek(1)")
        await win.locator('[data-fx$=".radius"]').fill("3")
        await pg.keyboard.press("Enter")
        for L in await layers():
            assert [[k[0], k[1]] for k in L["keys"][f"fx.{L['filters'][0]['id']}.radius"]] == [[0, 0.3], [1, 3]]
        # reset: default settings, no keyframes
        before = await layers()
        await win.locator("[data-fxreset]").click()
        assert all(L["filters"][0]["radius"] == 0.3 and not [k for k in L["keys"] if k.startswith("fx.")] for L in await layers())
        await undo(before)
        # remove (its keyframes go too)
        before = await layers()
        await win.locator("[data-fxrm]").click()
        assert all([f["type"] for f in L["filters"]] == ["glow"] and not [k for k in L["keys"] if k.startswith("fx.")] for L in await layers())
        await undo(before)

    _run(server, body)


def test_layers_that_differ(server):
    async def body(pg, ev, layers, pick, undo):
        win = pg.locator('.win[data-win="effects"]')
        glow = win.locator('[data-pick="glow.0"]')
        size, bar = win.locator('[data-fx$=".size"]'), win.locator('.row:has([data-fx$=".size"]) .sl')
        await pick(range(5))
        await glow.locator("input").check()
        await size.fill("2")
        await pg.keyboard.press("Enter")
        # on 5 of 18: marked, and one click puts it on the rest with the same settings
        await pick(range(18))
        assert await glow.locator(".fxn").inner_text() == "on 5 of 18"
        assert await glow.locator("input").evaluate("c => c.indeterminate")
        assert await size.input_value() == "2"
        before = await layers()
        await win.locator("[data-fxall]").click()
        assert _all(await layers(), "glow", "size") == [2] * 18
        assert await glow.locator(".fxn").count() == 0 and await glow.locator("input").is_checked()
        await undo(before)
        # ticking the half-ticked box does the same
        await pg.keyboard.press("Control+z")
        await glow.locator("input").click()
        assert _all(await layers(), "glow", "size") == [2] * 18
        # one layer different: mixed; dragging the slider to 0 sets them all (0 is a change here too)
        await pick([3])
        await size.fill("7")
        await pg.keyboard.press("Enter")
        await win.locator("[data-fxc]").fill("#112233")
        await pick(range(18))
        assert await size.input_value() == "" and await size.get_attribute("placeholder") == "mixed"
        before = await layers()
        await _drag_slider(pg, bar, -0.2)
        assert _all(await layers(), "glow", "size") == [0] * 18
        await undo(before)
        # a colour that differs: "mixed" gives them all the one shown
        before = await layers()
        await win.locator("[data-fxsame]").click()
        assert set(_all(await layers(), "glow", "color")) == {"#ffffff"}
        assert await win.locator("[data-fxsame]").count() == 0
        await undo(before)
        # locked layers are left alone
        await pick([0])
        await pg.keyboard.press("Control+l")
        await pick(range(18))
        assert "17 layers" in await win.locator(".win-t").inner_text()
        await size.fill("1")
        await pg.keyboard.press("Enter")
        assert _all(await layers(), "glow", "size") == [0] + [1] * 17

    _run(server, body)


def test_same_effect_twice_and_one_layer(server):
    """Effects are matched by type and count: the 2nd Blur goes with the 2nd Blur, wherever it sits in the order."""
    async def body(pg, ev, layers, pick, undo):
        win = pg.locator('.win[data-win="effects"]')
        for i, types in enumerate([["blur", "glow", "blur"], ["glow", "blur"], []]):
            await pick([i])
            for t in types:
                await pg.select_option("#fx-add", t)
        await pick([0])
        # one layer: its name, no extras (order and Remove are in Settings), one row per type
        assert await win.locator(".win-t").inner_text() == f"Layer effects · {(await layers())[0]['name']}"
        assert await win.locator(".fxhd, .fxpart, .fxn").count() == 0
        assert await win.locator('[data-fxtype="blur"]').count() == 1
        await pick(range(3))
        assert await win.locator('[data-pick="blur.1"]').inner_text() == "Blur 2\non 1 of 3"
        await win.locator('[data-pick="blur.1"] span').first.click()
        await win.locator('[data-fx$=".radius"]').fill("4")
        await pg.keyboard.press("Enter")
        blurs = lambda Ls: [[f["radius"] for f in L.get("filters", []) if f["type"] == "blur"] for L in Ls]  # noqa: E731
        assert blurs(await layers()) == [[0.3, 4], [0.3], []]
        before = await layers()
        await win.locator("[data-fxall]").click()
        assert blurs(await layers()) == [[0.3, 4]] * 3  # (the last one needed the 1st as well)
        await undo(before)
        await win.locator('[data-pick="blur.0"] span').first.click()
        await win.locator("[data-fxrm]").click()
        assert blurs(await layers()) == [[4], [4], [4]]

    _run(server, body, n=3)


def test_look_settings_reach_every_selected_stroke(server):
    async def body(pg, ev, layers, pick, undo):
        await pick([1])
        await pg.locator("#pp-width").fill("2")
        await pg.keyboard.press("Enter")
        await pg.locator("#pp-color").fill("#00ff00")
        await pick(range(4))
        assert await pg.locator("#mu-width").get_attribute("placeholder") == "mixed"
        for act, prop, want in [
            (lambda: pg.locator("#mu-colorall").click(), lambda L: L["color"], "#ffffff"),
            (lambda: _drag_slider(pg, pg.locator('#props .sl[data-for="mu-width"]'), 1), lambda L: L["width_pct"], 5),
            (lambda: _drag_slider(pg, pg.locator('#props .sl[data-for="mu-opacity"]'), 0.5), lambda L: L["rest"]["opacity"], 0.5),
        ]:
            before = await layers()
            await pg.locator("#mu-opacity").scroll_into_view_if_needed()
            await act()
            assert {prop(L) for L in await layers()} == {want}
            await undo(before)

    _run(server, body, n=4)
