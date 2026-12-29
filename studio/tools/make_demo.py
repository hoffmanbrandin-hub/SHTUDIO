"""The 10-second wall demo, made entirely through the Studio: generates brick-wall footage with a handheld-style camera
(pan, tilt, zoom), opens it in the Studio, draws an arrow + label on the wall, surface-tracks the wall and exports
the finished video.   python tools/make_demo.py [work folder]   (needs Playwright + Chromium + ffmpeg)"""
import sys

import cv2
import numpy as np
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "demo-out").resolve()
OUT.mkdir(parents=True, exist_ok=True)


def make_wall():
    rng = np.random.default_rng(7)
    TW, TH = 2600, 1600
    tex = np.zeros((TH, TW, 3), np.uint8); tex[:] = (150, 160, 165)                 # mortar (BGR)
    bw, bh, m = 120, 50, 8
    for r, y in enumerate(range(0, TH, bh)):
        off = (bw // 2) * (r % 2)
        for x in range(-off, TW, bw):
            base = np.array([40, 60, 150]) + rng.integers(-25, 25, 3)              # brick reds
            cv2.rectangle(tex, (x + m // 2, y + m // 2), (x + bw - m // 2, y + bh - m // 2), base.tolist(), -1)
    noise = cv2.GaussianBlur(rng.normal(0, 18, (TH, TW)).astype(np.float32), (0, 0), 1.2)
    grime = cv2.GaussianBlur(rng.normal(0, 1, (TH // 20, TW // 20)).astype(np.float32), (0, 0), 3)
    grime = cv2.resize(grime, (TW, TH)) * 22
    tex = np.clip(tex.astype(np.float32) + (noise + grime)[..., None], 0, 255).astype(np.uint8)
    # the target: an exit sign
    sx, sy = 1500, 620
    cv2.rectangle(tex, (sx, sy), (sx + 300, sy + 120), (40, 140, 30), -1)
    cv2.rectangle(tex, (sx, sy), (sx + 300, sy + 120), (230, 240, 230), 6)
    cv2.putText(tex, "EXIT", (sx + 45, sy + 92), cv2.FONT_HERSHEY_DUPLEX, 3.0, (240, 250, 240), 7, cv2.LINE_AA)
    cv2.imwrite(str(OUT / "texture.png"), tex)
    W, H, FPS, N = 1280, 720, 30, 300
    out = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", str(OUT / "wall.mp4")], stdin=subprocess.PIPE)
    dst = np.float32([[0, 0], [W, 0], [W, H], [0, H]])
    light = np.dstack([np.tile(np.linspace(0.8, 1.08, W, dtype=np.float32), (H, 1))] * 3)
    for i in range(N):
        t = i / (N - 1); e = 0.5 - 0.5 * np.cos(np.pi * t)                           # eased
        cx, cy = 1050 + 650 * e + 14 * np.sin(i * 0.21), 760 - 60 * e + 9 * np.sin(i * 0.17 + 1)
        half_w = 900 - 260 * e; half_h = half_w * H / W
        yaw = 0.22 * np.cos(np.pi * t)                                                 # keystone: one side nearer
        rot = 0.05 * np.sin(np.pi * t * 1.3)
        pts = []
        for sx_, sy_ in [(-1, -1), (1, -1), (1, 1), (-1, 1)]:
            k = 1 + yaw * sx_
            x, y = sx_ * half_w * k, sy_ * half_h * k
            pts.append([cx + x * np.cos(rot) - y * np.sin(rot), cy + x * np.sin(rot) + y * np.cos(rot)])
        Hm = cv2.getPerspectiveTransform(np.float32(pts), dst)
        f = cv2.warpPerspective(tex, Hm, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        f = np.clip(f.astype(np.float32) * light, 0, 255).astype(np.uint8)
        out.stdin.write(cv2.cvtColor(f, cv2.COLOR_BGR2RGB).tobytes())
    out.stdin.close(); out.wait()



make_wall()

import asyncio, json, shutil, socket, subprocess, sys, time, urllib.request, urllib.parse
from pathlib import Path
from playwright.async_api import async_playwright

lib = OUT / "lib"; shutil.rmtree(lib, ignore_errors=True)
f = lib / "Wall demo"; f.mkdir(parents=True); shutil.copy(OUT / "wall.mp4", f / "wall.mp4")
s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
srv = subprocess.Popen([sys.executable, str(ROOT / "studio_app.py"), "-o", str(lib), "--port", str(port), "--no-browser"],
                       stdout=open(OUT / "srv.log", "w"), stderr=subprocess.STDOUT)
base = f"http://127.0.0.1:{port}"
for _ in range(80):
    try: urllib.request.urlopen(base + "/api/state"); break
    except Exception: time.sleep(0.1)
req = urllib.request.Request(base + "/api/studio_open", json.dumps({"folder": f.name}).encode(), {"Content-Type": "application/json", "Origin": base})
grab = json.loads(urllib.request.urlopen(req).read())["grab"]
url = f"{base}/static/studio.html?folder={urllib.parse.quote(f.name)}&grab={grab}"


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={"width": 1700, "height": 1050})
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        answers = iter(["drawn once.", "x"])
        pg.on("dialog", lambda d: asyncio.ensure_future(d.accept(next(answers, ""))))
        await pg.goto(url)
        await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
        ev = pg.evaluate
        print("scene", await ev("[window.studioTest.scene().width, window.studioTest.scene().height, window.studioTest.scene().duration]"))
        W, H = 1280, 720
        scr = lambda x, y: ev("([x, y]) => window.studioTest.toScreen(x, y)", [x / W * 100, y / H * 100])  # noqa: E731

        async def stroke(pts):
            a = await scr(*pts[0]); await pg.mouse.move(*a); await pg.mouse.down()
            for q in pts[1:]:
                c = await scr(*q); await pg.mouse.move(*c, steps=8)
            await pg.mouse.up()

        # pen: bright yellow, thick
        await pg.keyboard.press("p")
        await ev("""() => { for (const [id, v] of [['p-color', '#ffd400'], ['p-width', '1.4']]) { const e = document.getElementById(id);
                   e.value = v; e.dispatchEvent(new Event('input', {bubbles: true})); e.dispatchEvent(new Event('change', {bubbles: true})); } }""")
        await ev("window.studioTest.seek(0.8)")
        await stroke([(640, 560), (720, 500), (800, 440), (880, 380), (935, 340)])   # shaft, a slight curve
        await ev("window.studioTest.seek(1.5)")
        await stroke([(880, 335), (938, 338), (918, 392)])                          # arrow head
        # label
        await ev("window.studioTest.seek(1.9)")
        await pg.keyboard.press("t")
        c = await scr(700, 545); await pg.mouse.click(*c); await pg.wait_for_timeout(500)
        await pg.keyboard.press("v")
        lid = await ev("window.studioTest.scene().layers.at(-1).id")
        await ev("id => window.studioTest.select(id)", lid); await pg.wait_for_timeout(200)
        for sel, val in [("#pp-font", "Bangers"), ("#pp-color", "#ffffff")]:
            if await pg.locator(sel).count():
                if sel == "#pp-font": await pg.select_option(sel, label=val)
                else: await ev("([s, v]) => { const e = document.querySelector(s); e.value = v; e.dispatchEvent(new Event('input', {bubbles:true})); e.dispatchEvent(new Event('change', {bubbles:true})); }", [sel, val])
        print("layers", await ev("window.studioTest.scene().layers.map(L => [L.type, L.name, L.draw])"))
        # track the wall: select everything, M, drag a box over the wall around the drawing, Track
        await ev("window.studioTest.seek(0)")
        await pg.keyboard.press("Control+a")
        await pg.keyboard.press("m")
        await stroke([(470, 230), (1180, 650)])
        await pg.click("#tp-go")
        await pg.wait_for_function("document.getElementById('toast').textContent.includes('Tracked')", timeout=300000)
        sc = await ev("window.studioTest.scene()")
        print("tracks", [(k["mode"], len(k.get("plane") or [])) for k in sc["tracks"]], "follows", [L.get("follow") for L in sc["layers"]])
        await pg.keyboard.press("Escape")
        await pg.keyboard.press("Control+s"); await pg.wait_for_timeout(500)
        # export the finished video
        await pg.click("#b-export"); await pg.wait_for_selector("dialog#export[open]")
        await pg.fill("#ex-name", "wall-demo")
        await ev("""() => document.querySelectorAll('#ex-formats input').forEach(i => { i.checked = i.value === 'final'; i.dispatchEvent(new Event('change', {bubbles:true})); })""")
        await pg.click("#ex-go")
        await pg.wait_for_timeout(1000)
        await pg.wait_for_function("!window.studioTest.busy()", timeout=600000)
        await pg.wait_for_timeout(1500)
        print("toast:", await pg.text_content("#toast"))
        print("errors:", errs)
        await b.close()

asyncio.run(main())
srv.terminate()
print("The finished video is in the export folder named in the toast above.")
