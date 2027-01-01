"""What's stuck to the footage uses the very video frame on screen: paused, playing and in the browser's own render, also
with Speed sections and a shot that starts between two frames. A frame off shakes against a shaky camera."""
import asyncio
import json
import subprocess

import numpy as np
import pytest

from conftest import post

pytest.importorskip("playwright.async_api")
from playwright.async_api import async_playwright  # noqa: E402

SHAKE = lambda n: ((n * 37) % 23) * 12.0  # noqa: E731  (px: neighbouring frames are far apart)

SET = """([dx, retime, n]) => studioTest.edit((S) => {
  const X = (v, d) => v + (d / S.width) * 100;
  S.tracks = [{ id: 'w', name: 'Wall', mode: 'surface', start: 0, end: n / 60, ref: 0, corners: [[30, 55], [50, 55], [50, 95], [30, 95]].map(([x, y]) => [X(x, dx[0]), y]), box: [0, 0, 9, 9],
    quality: dx.map(() => 1), plane: dx.map((d) => [X(30, d), 55, X(50, d), 55, X(50, d), 95, X(30, d), 95, 1]) }];
  S.layers = [{ id: 's', name: 's', type: 'stroke', visible: true, color: '#ff0000', width_pct: 3, keys: {}, rest: {}, follow: 'w', follow_ref: 0,
    draw: { start: 0, end: 0, mode: 'none' }, points: [[X(40, dx[0]), 62, null, null], [X(40, dx[0]), 88, null, null]] }];
  if (retime) S.retime = retime;
})"""
# how far apart the bar in the picture and the drawing stuck to it are, in scene px
GAP = """window.gap = () => {
  const c = [...document.querySelectorAll('#viewport canvas')].sort((a, b) => b.width - a.width)[0], dp = devicePixelRatio, r = c.getBoundingClientRect();
  const [x0, y0] = studioTest.toScreen(0, 25), [x1, y1] = studioTest.toScreen(100, 75), S = 960 / ((x1 - x0) * dp);
  const mid = (y, hit) => { const w = Math.round((x1 - x0) * dp), d = c.getContext('2d').getImageData(Math.round((x0 - r.left) * dp), Math.round((y - r.top) * dp), w, 1).data;
    let s = 0, n = 0; for (let i = 0; i < w; i++) if (hit(d[i * 4], d[i * 4 + 1])) (s += i), n++; return n ? s / n : NaN; };
  return (mid(y0, (a, g) => a > 150 && g > 150) - mid(y1, (a, g) => a > 150 && g < 90)) * S; };"""


@pytest.mark.parametrize("start,retime", [
    (0.5, None), (0.5123, None), (0.5, {"splits": [0.3, 0.7], "speeds": [1.04, 0.83, 1], "eases": ["hold", "hold"]})])
def test_pinned_drawings_use_the_frame_on_screen(server, tmp_path, start, retime):
    folder = tmp_path / "lib" / "Shake (my video)"
    folder.mkdir(parents=True)
    N, W, H = 200, 960, 540
    raw = np.zeros((N, H, W), np.uint8)
    for n in range(N):
        x = int(384 + SHAKE(n))
        raw[n, :H // 2, x - 20:x + 20] = 255
    f = folder / "shake.mp4"  # (VP9: the test browser has no H.264; same container and timing as a recording)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}", "-r", "60", "-i", "-", "-pix_fmt", "yuv420p",
                    "-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8", "-b:v", "3M", "-g", "20", str(f)], input=raw.tobytes(), check=True)
    _, r = post(server, "/api/studio_open", {"folder": folder.name})
    gj = folder / "grabs" / r["grab"] / "grab.json"
    m = json.loads(gj.read_text())
    m["start"] = start
    gj.write_text(json.dumps(m))
    first = int(start * 60 + 0.5)
    dx = [SHAKE(min(N - 1, first + i)) for i in range(int((N / 60 - start) * 60))]

    async def main():
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1500, "height": 950})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            ev = pg.evaluate
            await pg.goto(f"{server}/static/studio.html?folder={folder.name}&grab={r['grab']}")
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            await ev(SET, [dx, retime, len(dx)])
            await ev(GAP)
            await ev("studioTest.select(null)")
            bad = []
            for i in list(range(1, 24)) + list(range(60, 84)):
                await ev(f"studioTest.seek({i}/60)")
                for _ in range(40):  # (a slow machine shows the frame later; a wrong one stays wrong)
                    await pg.wait_for_timeout(50)
                    g = await ev("gap()")
                    if abs(g) < 4:
                        break
                if not abs(g) < 4:
                    bad.append((i, round(g, 1)))
            print("paused", bad)
            assert not bad, bad
            await ev("studioTest.seek(0.1)")
            await pg.keyboard.press("Space")
            gaps = await ev("""new Promise((ok) => { const out = []; const f = () => { out.push(gap()); out.length < 60 ? requestAnimationFrame(f) : ok(out); }; requestAnimationFrame(f); })""")
            await pg.keyboard.press("Space")
            off = [round(g, 1) for g in gaps if not abs(g) < 4]
            print("playing", len(gaps), off)
            assert len(off) <= 5, off  # (a frame or two while the player starts)
            assert not errs, errs
            await b.close()

    asyncio.run(main())
