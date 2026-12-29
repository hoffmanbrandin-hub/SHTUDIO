"""Usability pass: every action has one home (no duplicate menu items or shortcuts), the shortcuts sheet comes from the
menus without repeats, everything fits on a laptop screen (1366x768), filled buttons stay readable, and a blank scene
has no footage-only controls (Playwright)."""
import asyncio

import pytest

from conftest import post
from test_shots import _video

pytest.importorskip("playwright.async_api")
from playwright.async_api import async_playwright  # noqa: E402

# contrast of an element's text against its own background colour (WCAG)
CONTRAST_JS = """(el) => {
  const p = (c) => c.match(/[\\d.]+/g).map(Number);
  const lum = (c) => { const [r, g, b] = p(c).slice(0, 3).map((v) => (v /= 255) <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const cs = getComputedStyle(el), a = lum(cs.color), b = lum(cs.backgroundColor);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}"""


def test_menus_shortcuts_and_laptop_layout(server, tmp_path):
    folder = tmp_path / "lib" / "Run"
    folder.mkdir(parents=True)
    _video(folder / "run.mp4", secs=4)
    grab = post(server, "/api/studio_open", {"folder": "Run"})[1]["grab"]
    _, blank = post(server, "/api/new_scene", {"name": "Blank", "width": 1080, "height": 1920})

    async def main():
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1366, "height": 768})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            await pg.goto(f"{server}/static/studio.html?folder=Run&grab={grab}")
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            await pg.evaluate("localStorage.setItem('vg-fulltools', '1')")
            await pg.reload()
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            await pg.wait_for_timeout(300)

            # one home per action: no label twice across the menu bar, no shortcut on two items
            menus = await pg.evaluate("""[...document.querySelectorAll('#menus .menu')].map((m) => [m.querySelector('.mt').textContent,
                [...m.querySelectorAll('.mi')].map((b) => [b.children[0].textContent, b.children[1].textContent])])""")
            tops = [m[0] for m in menus]
            assert tops == ["File", "Edit", "Layer", "Animation", "Effects", "Camera", "View", "Window", "Help"], tops
            labels = [lab for _, items in menus for lab, _ in items]
            assert len(labels) == len(set(labels)), [x for x in labels if labels.count(x) > 1]
            keys = [k for _, items in menus for _, k in items if k]
            assert len(keys) == len(set(keys)), [x for x in keys if keys.count(x) > 1]

            # each open menu fits on the screen, and the menu bar doesn't run into the buttons on the right
            for top in tops:
                await pg.locator("#menus .mt", has_text=top).first.dispatch_event("pointerdown")
                box = await pg.locator("#menus .menu.open .mlist").bounding_box()
                assert box["y"] + box["height"] <= 768 and box["x"] + box["width"] <= 1366, (top, box)
                await pg.keyboard.press("Escape")
            menus_r = await pg.locator("#menus").bounding_box()
            acts_l = (await pg.locator("#menubar .acts").bounding_box())["x"]
            assert menus_r["x"] + menus_r["width"] < acts_l

            # the play controls, every tool and the timeline all show on a laptop screen, without overlapping
            play = await pg.locator("#b-play").bounding_box()
            tl = await pg.locator("#timeline").bounding_box()
            assert play and play["y"] + play["height"] <= tl["y"], (play, tl)
            last_tool = await pg.locator("#b-image").bounding_box()
            assert last_tool["y"] + last_tool["height"] <= tl["y"], last_tool
            vp = await pg.locator("#viewport").bounding_box()
            assert vp["height"] >= 300, vp

            # the shortcuts sheet: no row twice, and it scrolls down (nothing cut off to the side)
            await pg.keyboard.press("Control+/")
            rows = await pg.evaluate("[...document.querySelectorAll('#keys-list .kr')].map((r) => r.textContent)")
            assert len(rows) > 40 and len(rows) == len(set(rows)), [x for x in rows if rows.count(x) > 1]
            assert await pg.evaluate("(() => { const e = document.getElementById('keys-list'); return e.scrollWidth <= e.clientWidth + 1; })()")
            await pg.click("#keys-close")

            # What's new keeps the latest few in view, older ones folded
            n = await pg.evaluate("document.querySelectorAll('#whatsnew .wn > p').length")
            assert 1 <= n <= 5, n

            # filled blue buttons are readable (4.5:1)
            for sel in ("#b-render", "#ss-capcut"):
                assert await pg.locator(sel).evaluate(CONTRAST_JS) >= 4.5, sel

            # a blank scene: no footage toggle, no Dim, no Show footage / Shot strip in View
            await pg.goto(f"{server}/static/studio.html?folder={blank['folder']}&grab={blank['grab']}")
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            assert not await pg.locator("#o-bg").is_visible() and not await pg.locator("#o-dim").is_visible()
            await pg.locator("#menus .mt", has_text="View").first.dispatch_event("pointerdown")
            shown = await pg.evaluate("[...document.querySelectorAll('#menus .menu.open .mi:not([hidden]) span:first-child')].map((s) => s.textContent)")
            assert "Show footage" not in shown and "Shot strip" not in shown and "Onion skin" in shown, shown
            assert not errs, errs
            await b.close()

    asyncio.run(main())
