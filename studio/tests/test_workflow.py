"""Dec 26 workflow batch: exit + loop motions, letter-by-letter text, markers + the song's beats, the work area,
align / distribute."""
import asyncio
import wave

import numpy as np

import beats
import presets
import scene
from conftest import post


def _beat_wav(path, bpm=120, dur=12, off=0.25, sr=44100):
    x, rng, t, k = np.zeros(sr * dur, np.float32), np.random.default_rng(2), off, 0
    while t < dur - 0.2:
        n, L = int(t * sr), int(0.08 * sr)
        env = np.exp(-np.arange(L) / (0.012 * sr)) * (1.0 if k % 4 == 0 else 0.55)
        x[n:n + L] += env * np.sin(2 * np.pi * 60 * np.arange(L) / sr) * 0.8 + 0.3 * env * rng.normal(0, 1, L)
        t, k = t + 60 / bpm, k + 1
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(sr)
        w.writeframes((np.clip(x, -1, 1) * 32000).astype(np.int16).tobytes())
    return path


def test_beats_of_a_song(tmp_path):
    for bpm, off in ((120, 0.25), (95, 0.6), (150, 0.1)):
        r = beats.beats(_beat_wav(tmp_path / f"b{bpm}.wav", bpm, off=off))
        assert abs(r["bpm"] - bpm) / bpm < 0.02, r["bpm"]
        truth = np.arange(off, 11.8, 60 / bpm)
        assert max(min(abs(truth - b)) for b in r["beats"]) < 0.05
        assert len(r["beats"]) >= len(truth) - 2 and r["downbeats"]
    silent = tmp_path / "s.wav"
    with wave.open(str(silent), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(22050), w.writeframes(b"\0\0" * 22050 * 6)
    assert beats.beats(silent) == {}


def test_scene_keeps_the_new_fields(tmp_path):
    sc = scene.clean({"width": 640, "height": 360, "layers": [
        {"id": "a", "type": "text", "text": "Hi", "box_pct": [40, 40, 60, 60], "draw": {"start": 0, "end": 1, "mode": "lpop"},
         "exit": {"mode": "pop", "dur": 99}, "loopfx": {"mode": "wiggle", "amt": 50, "speed": 0}},
        {"id": "b", "type": "text", "text": "x", "box_pct": [1, 1, 2, 2], "exit": {"mode": "explode"}, "loopfx": {"mode": "?"}}],
        "markers": [{"t": 2, "label": "drop"}, {"t": 1, "beat": 2}, {"t": "x"}]}, tmp_path)
    a, b = sc["layers"]
    assert a["draw"]["mode"] == "lpop" and a["exit"] == {"mode": "pop", "dur": 5} and a["loopfx"] == {"mode": "wiggle", "amt": 10, "speed": 0.05}
    assert "exit" not in b and "loopfx" not in b
    assert sc["markers"] == [{"t": 1, "label": "", "beat": 2}, {"t": 2, "label": "drop"}]
    native, baked = presets.capcut_split({"layers": [{"id": "i", "type": "image", "visible": True, "src": "x.png", "keys": {}, "rest": {}, "loopfx": {"mode": "float"}}]})
    assert not native and baked  # (Studio-only motion: drawn into the overlay)


def test_workflow_in_the_studio(server, tmp_path):
    _, r = post(server, "/api/new_scene", {"name": "Flow", "width": 640, "height": 360})
    song = _beat_wav(tmp_path / "song.wav", 120, dur=8, off=0.25)

    async def main():
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1600, "height": 1000})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.on("dialog", lambda d: asyncio.ensure_future(d.accept("Hello")))
            await pg.goto(f"{server}/static/studio.html?folder={r['folder']}&grab={r['grab']}")
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            ev = pg.evaluate
            sc = lambda: ev("window.studioTest.scene()")  # noqa: E731

            async def stroke(a, c):
                await pg.mouse.move(*a)
                await pg.mouse.down()
                await pg.mouse.move(*c, steps=6)
                await pg.mouse.up()
            # two strokes; the first gets a fade exit + a wiggle loop
            await pg.keyboard.press("p")
            await stroke((600, 300), (700, 320))
            await stroke((800, 420), (880, 470))
            await pg.keyboard.press("v")
            ids = await ev("window.studioTest.scene().layers.map(L => L.id)")
            await ev("id => window.studioTest.select(id)", ids[0])
            await pg.select_option("#pp-exit", "fade")
            await pg.select_option("#pp-loop", "wiggle")
            L = (await sc())["layers"][0]
            assert L["exit"]["mode"] == "fade" and L["loopfx"]["mode"] == "wiggle"
            end = (await sc())["duration"]
            assert await ev("([id, t]) => window.studioTest.look(id, t).opacity", [ids[0], end - 0.05]) < 0.3  # fading out
            xs = [await ev("([id, t]) => window.studioTest.look(id, t).x", [ids[0], t]) for t in (0.3, 0.7, 1.1)]
            ks = [await ev("([id, t]) => window.studioTest.keyLook(id, t).x", [ids[0], t]) for t in (0.3, 0.7, 1.1)]
            assert len(set(round(x, 3) for x in xs)) == 3 and len(set(ks)) == 1  # wiggles, keys untouched
            # markers: N adds one at the playhead; it's a snap target and survives a save
            await ev("window.studioTest.seek(0.5)")
            await pg.keyboard.press("n")
            assert (await sc())["markers"] == [{"t": 0.5, "label": ""}]
            await pg.dblclick("#ruler .mk")
            assert (await sc())["markers"][0]["label"] == "Hello"
            # the work area: I at 0.2, O at 0.6; playback stays inside it
            await ev("window.studioTest.seek(0.2)")
            await pg.keyboard.press("i")
            await ev("window.studioTest.seek(0.6)")
            await pg.keyboard.press("o")
            assert await ev("window.studioTest.work()") == [0.2, 0.6]
            await pg.keyboard.press("Space")
            seen = []
            for _ in range(10):  # (0.4 s of work area, watched for 1 s: it has looped and never left it)
                await pg.wait_for_timeout(100)
                seen.append(await ev("window.studioTest.now()"))
            await pg.keyboard.press("Space")
            assert all(0.2 - 1e-6 <= t <= 0.6 + 0.05 for t in seen), seen
            # align: both selected, align left = same left edge
            await pg.keyboard.press("Control+a")
            await pg.click('[data-align="l"]')
            b0, b1 = [await ev("id => window.studioTest.box(id)", i) for i in ids]
            assert abs(b0[0] - b1[0]) < 0.5
            # letters: a text in "pop, letter by letter"
            await pg.keyboard.press("t")
            await pg.mouse.click(700, 500)
            await pg.keyboard.press("v")
            tid = (await sc())["layers"][-1]["id"]
            await ev("id => window.studioTest.select(id)", tid)
            await pg.select_option("#pp-dmode", "lpop")
            assert (await sc())["layers"][-1]["draw"]["mode"] == "lpop"
            # the song's beats as markers
            await pg.set_input_files("#f-music", str(song))
            await pg.wait_for_function("!!window.studioTest.scene().audio && !!window.studioTest.scene().audio.music", timeout=15000)
            await pg.click("#menus .mt:text-is('Animation')")
            await pg.click("#menus .menu.open .mi:has-text('Mark the beats of the song')")
            try:
                await pg.wait_for_function("(window.studioTest.scene().markers || []).filter(m => m.beat).length >= 4", timeout=30000)
            except Exception:
                raise AssertionError("no beat markers; toast: " + await pg.text_content("#toast"))
            mk = (await sc())["markers"]
            assert any(m.get("label") == "Hello" for m in mk) and any(m.get("beat") == 2 for m in mk)
            # saved, then loaded back
            await pg.keyboard.press("Control+s")
            await pg.wait_for_timeout(500)
            await pg.reload()
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            s = await sc()
            assert s["layers"][0]["exit"]["mode"] == "fade" and s["layers"][-1]["draw"]["mode"] == "lpop" and len(s["markers"]) >= 5
            assert await ev("window.studioTest.work()") == [0.2, 0.6]
            assert not errs, errs
            await b.close()

    asyncio.run(main())


def test_trimming_moves_markers_and_camera_moves(tmp_path):
    sc = {"fps": 30, "layers": [], "tracks": [], "cam_fx": {"zoom": [[3, 1.2, "linear"]]},
          "markers": [{"t": 3, "label": "hit"}, {"t": 1, "label": "cut away"}, {"t": 2.5, "label": "", "beat": 1}]}
    scene.shift_footage(tmp_path, sc, 2, 5)
    assert sc["cam_fx"]["zoom"][0][0] == 1
    assert sc["markers"] == [{"t": 1, "label": "hit"}, {"t": 2.5, "label": "", "beat": 1}]  # (beats stay with the song)
