"""Click-everything robot for the Studio: in every tool, layer type, panel, menu, right-click menu, shortcut and
dialog it works every visible control (clicks buttons, toggles checkboxes, picks every option, types odd values)
and reports page errors, console errors, failed requests, blocked controls, slow redraws and server tracebacks.

    python tools/click_everything.py          (about 15 minutes; needs Playwright + Chromium + ffmpeg)

Expected noise: "http 400" from CapCut (when CapCut isn't installed) and from the Dolly take prompt (the robot types
a folder that doesn't exist). Anything else is worth a look."""
import os, asyncio, sys, subprocess, socket, time, urllib.request, urllib.parse, json, tempfile, re, traceback
from pathlib import Path
HERE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(HERE / "tests"), str(HERE)]
from test_shots import _video
from playwright.async_api import async_playwright

ROOT = HERE
tmp = Path(tempfile.mkdtemp()); lib = tmp / "lib"; f = lib / "Run (my video)"; f.mkdir(parents=True)
_video(f / "run.mp4", secs=6)
import cv2, numpy as np
cv2.imwrite(str(tmp / "pic.png"), np.dstack([np.full((60, 90, 3), (40, 120, 220), np.uint8), np.full((60, 90), 255, np.uint8)]))
(tmp / "song.wav").write_bytes(b"")
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=300:d=3", str(tmp / "song.wav")], check=True)
s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
log = open(tmp / "srv.log", "w")
srv = subprocess.Popen([sys.executable, str(ROOT / "studio_app.py"), "-o", str(lib), "--port", str(port), "--no-browser"], stdout=log, stderr=subprocess.STDOUT)
base = f"http://127.0.0.1:{port}"
for _ in range(80):
    try: urllib.request.urlopen(base + "/api/state"); break
    except Exception: time.sleep(0.1)

issues, where, counts = [], ["start"], {"actions": 0}
NAV_SKIP = re.compile(r"Close \(back to home\)|^Close$|Start over|Back to the Studio home|^Pop out", re.I)
HEAVY = re.compile(r"^(Render|Export|Send to CapCut|Make|Track|Start tracking|Download Deadlock icons)\b", re.I)


T0 = time.time()
def note(msg):
    issues.append(f"[{where[0]}] {msg}")
    print(f"ISSUE [{where[0]}] {msg}", flush=True)
def stage(name):
    print(f"--- {time.time()-T0:6.0f}s {name} (actions {counts['actions']})", flush=True)


async def ready(pg):
    await pg.wait_for_function("window.studioTest && window.studioTest.ready()", timeout=20000)


CONTROLS_JS = """(sel) => {
  const root = document.querySelector(sel); if (!root) return [];
  const els = [...root.querySelectorAll('button, input, select, textarea')];
  return els.map((e, i) => {
    const r = e.getBoundingClientRect(); const cs = getComputedStyle(e);
    const vis = r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && !e.closest('[hidden]') && !(e.type === 'file');
    return {i, vis, dis: e.disabled, tag: e.tagName, type: e.type || '', id: e.id,
            label: (e.title || e.textContent || e.placeholder || e.name || e.id || '').trim().replace(/\\s+/g, ' ').slice(0, 50),
            nopt: e.tagName === 'SELECT' ? e.options.length : 0};
  }).filter(x => x.vis && !x.dis);
}"""


async def _safe(coro):
    """(a diagnostic must never stop the run: an element redrawn mid-check just reports "gone")"""
    try:
        return await coro
    except Exception:  # noqa: BLE001
        return "(redrawn while checking)"


async def act(pg, sel, c):
    """Work one control (by its index among the container's controls)."""
    def L():  # re-found each time (a click can rebuild the panel)
        return pg.locator(f"{sel} #{c['id']}") if c["id"] and re.fullmatch(r"[\w-]+", c["id"]) else pg.locator(sel).locator("button, input, select, textarea").nth(c["i"])
    loc = L()
    t = c["type"]
    if c["tag"] == "SELECT":
        for k in range(min(c["nopt"], 3 if c["id"] == "fx-add" else 12)):
            await loc.evaluate("(e, k) => { e.selectedIndex = k; e.dispatchEvent(new Event('input', {bubbles:true})); e.dispatchEvent(new Event('change', {bubbles:true})); }", k)
            await pg.wait_for_timeout(40)
    elif t in ("checkbox", "radio"):
        await loc.click(timeout=3000); await pg.wait_for_timeout(80)
        if t == "checkbox" and c["id"]: await L().click(timeout=3000)
    elif t == "range":
        await loc.evaluate("e => { e.value = (+e.min + +e.max) / 2 || 0.5; e.dispatchEvent(new Event('input', {bubbles:true})); e.dispatchEvent(new Event('change', {bubbles:true})); }")
    elif t == "color":
        await loc.evaluate("e => { e.value = '#ff3366'; e.dispatchEvent(new Event('input', {bubbles:true})); e.dispatchEvent(new Event('change', {bubbles:true})); }")
    elif t == "number":
        for v in ["-1", "999999", ""]:
            await loc.fill(v, timeout=3000); await loc.dispatch_event("change"); await pg.wait_for_timeout(30)
        await loc.fill("2"); await loc.dispatch_event("change")
    elif c["tag"] == "TEXTAREA" or t in ("text", "search", "password", ""):
        if c["tag"] == "BUTTON": await loc.click(timeout=3000)
        else:
            await loc.fill("Robot 1 <b>&amp;", timeout=3000); await loc.dispatch_event("input"); await loc.dispatch_event("change")
            await loc.press("Enter")
    else:
        await loc.click(timeout=3000)
    counts["actions"] += 1


async def exercise(pg, sel, label, depth=0, skip=NAV_SKIP, heavy_ok=False, seen=None):
    """Every visible control in `sel`, once. Dialogs that open are exercised too (once each)."""
    seen = seen if seen is not None else set()
    done = set()
    if depth == 0: stage(f"exercise {label}")
    for _ in range(300):
        cs = await pg.evaluate(CONTROLS_JS, sel)
        todo = [c for c in cs if (c["id"] or c["label"], c["tag"], c["type"]) not in done]
        if not todo: break
        c = todo[0]; key = (c["id"] or c["label"], c["tag"], c["type"]); done.add(key)
        if skip.search(c["label"]) or (not heavy_ok and HEAVY.search(c["label"])): continue
        where[0] = f"{label} > {c['label'] or c['id'] or c['tag']}"
        url = pg.url
        open_before = set(await pg.eval_on_selector_all("dialog[open]", "ds => ds.map(d => d.id)"))
        t_act = time.time()
        try:
            await act(pg, sel, c)
        except Exception as e:
            msg = str(e).split("\n")[0][:120]
            if "detached" not in msg and "not attached" not in msg:
                cover = await _safe(pg.locator(sel).locator("button, input, select, textarea").nth(c["i"]).evaluate("""e => { e.scrollIntoView({block:'center'});
                  const r = e.getBoundingClientRect(); const t = document.elementFromPoint(r.x + r.width/2, r.y + r.height/2);
                  if (!t) return 'nothing (off screen?) ' + JSON.stringify([r.x|0, r.y|0]);
                  if (t === e || e.contains(t)) return 'nothing: it is on top';
                  const host = t.closest('dialog, [id], .ctxm, .pop, .popup'); return (host ? (host.id || host.className) : t.tagName) + ' :: ' + t.outerHTML.slice(0, 120); }""", timeout=2000))
                note(f"could not use control ({msg[:60]}); on top of it: {cover}")
                if os.environ.get("FOCUS"):
                    await pg.screenshot(path=f"/tmp/fail_{counts['actions']}.png")
                    note("state: " + json.dumps(await pg.evaluate("""() => ({doc: document.scrollingElement.scrollTop, body: document.body.scrollTop,
                        props: document.getElementById('props').scrollTop, propsH: document.getElementById('props').clientHeight,
                        menubar: document.getElementById('menubar').getBoundingClientRect().y, open: [...document.querySelectorAll('dialog[open], .curvepop, .ctxm')].map(d => d.id || d.className)})""")))
        await pg.wait_for_timeout(120)
        dt = time.time() - t_act
        if dt > 4: note(f"SLOW: {dt:.1f}s ({c['tag']} {c['type']})")
        if pg.url != url or await pg.evaluate("!window.studioTest || !window.studioTest.ready()"):
            try: await ready(pg)
            except Exception: note("page didn't come back after navigating"); return
            return await exercise(pg, sel, label, depth, skip, heavy_ok, seen)
        # a popup (ease curve) would cover the panel: close it the way a click elsewhere does
        await pg.evaluate("() => document.querySelector('.curvepop') && document.body.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}))")
        # a context menu or dialog opened: work it too
        if await pg.locator(".ctxm").count():
            await pg.locator(".ctxm").evaluate("m => m.remove()")
        opened = [d for d in await pg.eval_on_selector_all("dialog[open]", "ds => ds.map(d => d.id)") if d not in open_before]
        for d in opened:
            if d and d not in seen and depth < 2:
                seen.add(d)
                await exercise(pg, f"dialog#{d}", f"{label} > {c['label']} > dialog {d}", depth + 1, skip, heavy_ok, seen)
            await pg.evaluate("id => document.getElementById(id)?.open && document.getElementById(id).close()", d)


async def menus(pg, label):
    stage("menus")
    tops = await pg.eval_on_selector_all("#menus .mt", "els => els.map(e => e.textContent.trim())")
    for top in tops:
        n = await pg.eval_on_selector_all(f'#menus .menu:has(.mt:text-is("{top}")) .mi', "els => els.length")
        for i in range(n):
            await pg.click(f'#menus .mt:text-is("{top}")')
            it = pg.locator("#menus .menu.open .mi").nth(i)
            text = (await it.text_content() or "").strip()
            if NAV_SKIP.search(text) or HEAVY.search(text) or await it.is_disabled():
                await pg.keyboard.press("Escape"); continue
            where[0] = f"{label} menu {top} > {text[:45]}"
            before = set(await pg.eval_on_selector_all("dialog[open]", "ds => ds.map(d => d.id)"))
            try:
                async with pg.expect_file_chooser(timeout=600) as fc:
                    await it.click(timeout=3000)
                await (await fc.value).set_files([])
            except Exception:
                pass
            counts["actions"] += 1
            await pg.wait_for_timeout(150)
            if await pg.evaluate("!window.studioTest || !window.studioTest.ready()"):
                await ready(pg)
            for d in await pg.eval_on_selector_all("dialog[open]", "ds => ds.map(d => d.id)"):
                if d not in before:
                    await exercise(pg, f"dialog#{d}", f"{label} menu {top} > {text[:30]} > dialog {d}")
                await pg.evaluate("id => document.getElementById(id)?.open && document.getElementById(id).close()", d)
            await pg.keyboard.press("Escape")


async def ctx(pg, label, x, y, on=None):
    """Right-click; click every item of the menu that opens (re-opening it each time)."""
    for i in range(40):
        if on: await pg.locator(on).first.click(button="right", timeout=3000)
        else: await pg.mouse.click(x, y, button="right")
        await pg.wait_for_timeout(80)
        items = pg.locator(".ctxm .mi")
        n = await items.count()
        if i >= n:
            if await pg.locator(".ctxm").count(): await pg.locator(".ctxm").evaluate("m => m.remove()")
            break
        it = items.nth(i)
        text = (await it.text_content() or "").strip()
        if await it.is_disabled() or "Delete" in text or "Rename" in text:
            await pg.locator(".ctxm").evaluate("m => m.remove()"); continue
        where[0] = f"{label} right-click > {text[:40]}"
        await it.click(timeout=3000); counts["actions"] += 1
        await pg.wait_for_timeout(120)
        for d in await pg.eval_on_selector_all("dialog[open]", "ds => ds.map(d => d.id)"):
            await pg.evaluate("id => document.getElementById(id).close()", d)


async def draw_drag(pg, a, b, steps=6):
    await pg.mouse.move(*a); await pg.mouse.down(); await pg.mouse.move(*b, steps=steps); await pg.mouse.up()


async def main():
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        pg = await b.new_page(viewport={"width": 1500, "height": 950})
        pg.on("pageerror", lambda e: note(f"PAGE ERROR: {str(e)[:300]}"))
        pg.on("console", lambda m: m.type == "error" and "favicon" not in m.text and note(f"console error: {m.text[:250]}"))
        pg.on("response", lambda r: r.status >= 400 and "favicon" not in r.url and note(f"http {r.status} {r.request.method} {r.url.split(str(port))[-1][:90]}"))
        pg.on("dialog", lambda d: asyncio.ensure_future(d.accept("Robot") if d.type == "prompt" else d.accept()))
        # home page
        where[0] = "home"
        await pg.goto(base + "/"); await pg.wait_for_timeout(1500)
        req = urllib.request.Request(base + "/api/studio_open", json.dumps({"folder": f.name}).encode(), {"Content-Type": "application/json", "Origin": base})
        grab = json.loads(urllib.request.urlopen(req).read())["grab"]
        url = f"{base}/static/studio.html?folder={urllib.parse.quote(f.name)}&grab={grab}"
        await pg.goto(url); await ready(pg)
        await pg.evaluate("localStorage.setItem('vg-fulltools','1')"); await pg.reload(); await ready(pg)
        box = await pg.locator("#cv").bounding_box() if await pg.locator("#cv").count() else await pg.locator("#stage canvas").first.bounding_box()
        cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        # --- every tool: pick it, draw with it, work its option bar
        for tid in ["t-select", "t-direct", "t-liquify", "t-pen", "t-shape", "t-line", "t-text", "t-track"]:
            where[0] = f"tool {tid}"
            await pg.click(f"#{tid}"); await pg.wait_for_timeout(100)
            if tid == "t-text":
                await pg.mouse.click(cx - 100, cy - 60); await pg.keyboard.type("Hello"); await pg.keyboard.press("Escape")
            elif tid != "t-track":
                await draw_drag(pg, (cx - 120, cy - 40), (cx + 60, cy + 50))
            await exercise(pg, "#optbar", f"tool {tid} options")
            if tid == "t-track":  # (the Track tool's bar and tracker list live in the Tracking window)
                await exercise(pg, '.win[data-win="tracking"] .win-b', "tracking window")
            await pg.keyboard.press("Escape")
        if os.environ.get("FOCUS"):
            ids = await pg.evaluate("window.studioTest.scene().layers.map(L => L.id)")
            await pg.evaluate("id => window.studioTest.select(id)", ids[int(os.environ.get("FOCUS_I", "0"))]); await pg.wait_for_timeout(200)
            await exercise(pg, "#props", "FOCUS stroke props"); await b.close(); return
        # pictures, music, assets (with the callout pack), so every layer type exists
        where[0] = "place image"
        await pg.set_input_files("#f-image", str(tmp / "pic.png")); await pg.wait_for_timeout(1200)
        where[0] = "add music"
        await pg.set_input_files("#f-music", str(tmp / "song.wav")); await pg.wait_for_timeout(1200)
        await pg.evaluate("window.studioTest.openAssets()"); await pg.wait_for_timeout(300)
        for name in ["Damage number", "Map ping", "Label"]:
            await pg.evaluate("window.studioTest.openAssets()"); await pg.wait_for_timeout(200)
            await pg.dblclick(f'.win[data-win="fx"] .fxb-list [data-id="asset:{name}"]'); await pg.wait_for_timeout(300)
        await pg.evaluate("window.studioTest.wins().fx !== 'hidden' && document.querySelector('[data-winbtn=fx]').click()")
        # --- every layer selected in turn: its whole properties panel + its right-click menu
        ids = await pg.evaluate("window.studioTest.scene().layers.map(L => [L.id, L.type, L.name])")
        print("layers:", ids)
        for lid, typ, name in ([] if os.environ.get("SKIP_LAYERS") else ids):  # (SKIP_LAYERS=1: menus, keys, exports only)
            exists = await pg.evaluate("id => window.studioTest.scene().layers.some(L => L.id === id)", lid)
            if not exists: continue
            await pg.evaluate("id => window.studioTest.select(id)", lid); await pg.wait_for_timeout(150)
            await exercise(pg, "#props", f"layer {typ} '{name}' props")
            await pg.keyboard.press("Escape")
            if await pg.evaluate("id => window.studioTest.scene().layers.some(L => L.id === id)", lid):
                await pg.evaluate("id => window.studioTest.select(id)", lid)
                if await pg.locator(f'.trow[data-id="{lid}"]').count():
                    await ctx(pg, f"layer {typ}", 0, 0, on=f'.trow[data-id="{lid}"]')
        # several selected at once
        where[0] = "multi-select"
        await pg.click("#t-select"); await pg.keyboard.press("Control+a")
        await exercise(pg, "#props", "multi-select props")
        await pg.keyboard.press("Escape")
        # --- canvas right-click on empty space, timeline, transport, toolbar, top bar
        await ctx(pg, "canvas empty", box["x"] + 8, box["y"] + 8)
        for sel in ["#transport", "#tl-head", "#tl-audio", "#toolbar", "#menubar"]:
            await exercise(pg, sel, sel)
        # --- windows (22): Layer effects on a layer, then every window's title bar (dock left / right / float)
        ids2 = await pg.evaluate("window.studioTest.scene().layers.map(L => L.id)")
        if ids2:
            await pg.evaluate("id => window.studioTest.select(id)", ids2[0])
            await pg.evaluate("window.studioTest.wins().effects === 'hidden' && document.querySelector('[data-winbtn=effects]').click()")
            await pg.wait_for_timeout(200)
            await exercise(pg, "#fxwin", "layer effects window")
        async def reset_windows():
            await pg.click('#menus .mt:text-is("Window")'); await pg.locator("#menus .menu.open .mi", has_text="Reset window layout").click()
        for wid in ["settings", "effects", "tracking"]:  # (one at a time: floating windows can cover each other's buttons)
            await reset_windows()
            await pg.evaluate("w => window.studioTest.wins()[w] === 'hidden' && document.querySelector(`[data-winbtn=${w}]`).click()", wid)
            await exercise(pg, f'.win[data-win="{wid}"] .win-h', f"window {wid} title bar", skip=re.compile(NAV_SKIP.pattern + r"|^Close", re.I))
        await reset_windows()
        # --- every menu item
        await menus(pg, "")
        # --- keyboard shortcuts, each once
        await pg.click("#t-select"); await pg.keyboard.press("Control+a")
        for k in ["Control+d", "Control+g", "Control+Shift+g", "Control+]", "Control+[", "Alt+[", "Alt+]", "Control+3", "Control+3",
                  "Control+l", "Control+l", "Shift+K", "F9", "Control+c", "Control+v", "j", "k", "f", "Delete", "Control+z", "Control+z",
                  "Control+Shift+z", "0", "1", "+", "-", "\\", "Control+r", "Control+r", "Control+;", "Control+;", "Control+/",
                  "Escape", "Space", "Space", "ArrowRight", "ArrowLeft", "Home", "End", "Control+t", "Escape", "[", "]",
                  "v", "a", "p", "b", "u", "l", "t", "m", "h", "Escape", "Control+s"]:
            where[0] = f"key {k}"
            await pg.keyboard.press(k); await pg.wait_for_timeout(60); counts["actions"] += 1
            for d in await pg.eval_on_selector_all("dialog[open]", "ds => ds.map(d => d.id)"):
                await pg.evaluate("id => document.getElementById(id).close()", d)
        # --- the heavy ones, once each: export overlay, compare, render; CapCut (no CapCut installed = friendly error)
        stage("heavy: export/render/capcut")
        where[0] = "export dialog"
        await pg.click("#b-export"); await pg.wait_for_timeout(300)
        await exercise(pg, "#export", "export window", heavy_ok=False)
        if not await pg.locator("#export").is_visible():
            await pg.click("#b-export"); await pg.wait_for_timeout(300)
        if not await pg.locator("#ex-formats input:checked").count():
            await pg.locator("#ex-formats input").first.check()
        go = pg.locator("#export button.go")
        if await go.count():
            where[0] = "export: run"
            await go.first.click(); await pg.wait_for_timeout(500)
            await pg.wait_for_function("!window.studioTest.busy()", timeout=120000)
        where[0] = "render"
        await pg.click("#b-render"); await pg.wait_for_timeout(600)
        await pg.wait_for_function("!window.studioTest.busy()", timeout=120000)
        where[0] = "capcut"
        await pg.click("#b-capcut"); await pg.wait_for_timeout(1500)
        # --- shots panel (navigates)
        where[0] = "shots"
        await pg.click("#where"); await pg.wait_for_timeout(400); await exercise(pg, "#shotdlg", "shots window")
        await pg.wait_for_timeout(300)
        # --- finally Start over, Close
        where[0] = "start over"
        await pg.evaluate("window.startOver && 0")
        await pg.wait_for_timeout(500)
        await b.close()


try:
    asyncio.run(main())
except Exception:
    issues.append("ROBOT CRASH: " + traceback.format_exc()[-1500:])
srv.terminate(); log.close()
seen = set(); out = []
for i in issues:
    if i not in seen: seen.add(i); out.append(i)
print(f"actions: {counts['actions']}")
print("\n".join(out) or "NO ISSUES")
tb = [l for l in (tmp / "srv.log").read_text().splitlines() if "Error" in l or "Traceback" in l or "Exception" in l]
print("SERVER:", "\n".join(tb[:30]) or "clean")
