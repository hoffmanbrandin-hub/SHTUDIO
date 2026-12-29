"""Animation Assist, StreamLine, Liquify, ColorDrop and the Camera menu, used as a person would (Playwright)."""
import asyncio

import pytest

from conftest import post

pytest.importorskip("playwright.async_api")


def test_assist_liquify_colordrop_ui(server):
    pa = pytest.importorskip("playwright.async_api")
    post(server, "/api/new_scene", {"name": "PC", "width": 1920, "height": 1080})
    url = f"{server}/static/studio.html?folder=PC%20(studio)&grab=scene"

    async def main():
        async with pa.async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1600, "height": 1000})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            await pg.goto(url)
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            await pg.evaluate("localStorage.setItem('vg-fulltools', '1')")  # Liquify / Assist / Camera: the Full tool set
            await pg.reload()
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            layers = lambda: pg.evaluate("window.studioTest.layers()")

            async def stroke(a, c, steps=10):
                await pg.mouse.move(*a)
                await pg.mouse.down()
                await pg.mouse.move(*c, steps=steps)
                await pg.mouse.up()

            # Animation Assist: two drawings, one frame slot apart, in one flipbook layer
            await pg.keyboard.press("p")
            await pg.check("#p-assist")
            await stroke((400, 300), (500, 320))
            await pg.keyboard.press(".")
            await stroke((420, 300), (520, 340))
            await stroke((420, 360), (520, 380))
            Ls = await layers()
            assert len(Ls) == 1 and Ls[0]["type"] == "flip", Ls
            fr = Ls[0]["frames"]
            assert len(fr) == 2 and fr[1]["t"] == pytest.approx(2 / 30, abs=1e-3) and len(fr[1]["strokes"]) == 2
            assert "frame 2 of 2" in await pg.text_content("#p-fr")
            await pg.click("#p-nextf")
            await pg.click("#p-dupf")
            assert len((await layers())[0]["frames"]) == 3, "duplicate frame copies the previous drawing"
            await pg.uncheck("#p-assist")
            # Layer ▸ Break flipbook into drawings: 1 + 2 + 2 strokes become 5 ordinary pen layers
            await pg.click('text="Layer"')
            await pg.click("text=Break flipbook into drawings")
            Ls = await layers()
            assert [L["type"] for L in Ls] == ["stroke"] * 5 and Ls[1]["draw"]["start"] == pytest.approx(2 / 30, abs=1e-3)

            # StreamLine on: a zig-zag stroke comes out smoother (shorter) than the same one with it off
            async def zigzag(y):
                await pg.mouse.move(300, y)
                await pg.mouse.down()
                for i in range(1, 30):
                    await pg.mouse.move(300 + i * 8, y + (12 if i % 2 else -12))
                await pg.mouse.up()
            await zigzag(550)
            await pg.evaluate("document.getElementById('p-stream').value = 80")
            await zigzag(600)
            raw, smooth = [L for L in await layers() if L["type"] == "stroke"][-2:]
            span = lambda L: max(q[1] for q in L["points"]) - min(q[1] for q in L["points"])
            assert span(smooth) < span(raw) * 0.6, (span(smooth), span(raw))

            # Liquify: push the straight line's middle down; its points move
            await pg.keyboard.press("l")
            await pg.mouse.click(700, 500)
            await pg.mouse.click(1000, 500)
            await pg.keyboard.press("Shift+W")
            await pg.keyboard.press("Escape")
            before = (await layers())[-1]["points"]
            await stroke((850, 495), (850, 560), steps=12)
            after = (await layers())[-1]
            assert len(after["points"]) > len(before), "the 2-point line got enough points to bend"
            assert max(q[1] for q in after["points"]) > max(q[1] for q in before) + 1, "pushed down"

            # ColorDrop: the swatch's colour dropped on a closed shape fills it
            await pg.keyboard.press("u")
            await stroke((1100, 300), (1200, 400))
            await pg.evaluate("""() => {
              document.getElementById('p-color').value = '#ff00aa';
              const dt = new DataTransfer(); dt.setData('text/x-vg-color', '#ff00aa');
              const cv = document.getElementById('cv'), r = cv.getBoundingClientRect();
              for (const type of ['dragover', 'drop'])
                cv.dispatchEvent(new DragEvent(type, {dataTransfer: dt, clientX: 1150, clientY: 350, bubbles: true, cancelable: true}));
            }""")
            assert (await layers())[-1].get("fill") == "#ff00aa"

            # Camera menu: a preset adds camera keyframes and a timeline row
            await pg.click('text="Camera"')
            await pg.click("text=Zoom punch")
            assert await pg.evaluate("document.querySelectorAll('.camrow .cdia').length") == 3
            assert not errs, errs
            await b.close()

    asyncio.run(main())
