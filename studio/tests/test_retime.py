"""Speed (S.retime, web/studio-src/27-speed.js): the footage plays faster / slower per section, freezes and exports
follow, and a Dolly take's camera keys + export speed are read for the Speed window."""
import json
import subprocess

import pytest

import dolly
import scene
from test_dolly import FPS, _take


def _sc(**kw):
    return {"width": 160, "height": 90, "fps": 30, "duration": 3, "layers": [], **kw}


def test_remap_maths():
    sc = {"retime": {"splits": [1.0], "speeds": [1, 0.5], "eases": ["hold"]}}
    assert scene.retimed(sc, 3) == pytest.approx(5)  # 1 s as recorded + 2 s at half speed
    assert scene.raw_t(sc, 5) == pytest.approx(3)
    assert scene.speed_at(sc, 2) == pytest.approx(0.5)
    ramp = {"retime": {"splits": [1.0, 2.0], "speeds": [2, 0.5, 1], "eases": ["ramp", "hold"]}}
    prev = -1
    for i in range(301):
        f = i / 100
        r = scene.retimed(ramp, f)
        assert r > prev and scene.raw_t(ramp, r) == pytest.approx(f, abs=1e-9)
        prev = r
    assert scene.retimed({}, 2.5) == 2.5 and scene.foot_t({}, 1.2) == 1.2  # no remap: as before


def test_freeze_and_retime_together():
    sc = {"freezes": [{"at": 3.0, "dur": 1.0}], "retime": {"splits": [1.0], "speeds": [1, 0.5], "eases": ["hold"]}}
    assert scene.foot_t(sc, 3.5) == pytest.approx(2.0)  # held: retimed 3 s = footage 2 s
    assert scene.foot_t(sc, 4.5) == pytest.approx(2.25)  # then carries on at half speed
    assert scene.scene_t(sc, 2.25) == pytest.approx(4.5)


def test_clean_keeps_a_valid_remap(tmp_path):
    rt = {"splits": [1.0, 2.0], "speeds": [1, 0.5, 2], "eases": ["ramp", "bogus"], "rate": 0.5, "junk": 1}
    out = scene.clean(_sc(retime=rt), tmp_path)
    assert out["retime"] == {"splits": [1.0, 2.0], "speeds": [1, 0.5, 2], "eases": ["ramp", "hold"], "rate": 0.5}
    assert scene.clean(out, tmp_path)["retime"] == out["retime"]
    for bad in ({"splits": [2, 1], "speeds": [1, 2, 1]}, {"splits": [1], "speeds": [2]}, {"splits": [1], "speeds": [1, 1]}):
        assert "retime" not in scene.clean(_sc(retime=bad), tmp_path)


def test_dolly_timing_reads_keys_and_export_speed(tmp_path):
    take = _take(tmp_path)
    cj = take / "depth" / "camera.json"
    d = json.loads(cj.read_text())
    for r in d["records"]:  # exported at 0.5x: half a game second per video second, from replay 100 s
        r["replay_time"] = 100 + r["frame"] / FPS * 0.5
    cj.write_text(json.dumps(d))
    (take / "project").mkdir()
    (take / "project" / "Shot.dolly.json").write_text(json.dumps(
        {"format": "deadlock-dolly", "version": 2, "start_tick": 6400, "tick_rate": 64.0,
         "keyframes": [{"time": 0.0}, {"time": 0.5}, {"time": 1.25}]}))
    t = dolly.timing(take, FPS)
    assert t["rate"] == pytest.approx(0.5)
    assert [c["label"] for c in t["cams"]] == ["Cam 1", "Cam 2", "Cam 3"]
    assert [c["t"] for c in t["cams"]] == pytest.approx([0, 1.0, 2.5], abs=0.04)


def test_shift_footage_moves_the_splits(tmp_path):
    sc = _sc(retime={"splits": [1.0, 2.0], "speeds": [1, 0.5, 2], "eases": ["hold", "hold"]}, tracks=[])
    out = scene.shift_footage(tmp_path, sc, 1.5, 1.5)
    assert out["retime"]["splits"] == [0.5] and out["retime"]["speeds"] == [0.5, 2]
    assert out["duration"] == pytest.approx(1 + 0.5)


def test_retimed_clip_has_the_right_frames(tmp_path):
    folder = tmp_path / "vid"
    g = folder / "grabs" / "studio"
    g.mkdir(parents=True)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=160x90:rate=30:duration=2",
                    "-f", "lavfi", "-i", "sine=duration=2", "-shortest", "-pix_fmt", "yuv420p", str(folder / "v.mp4")], check=True)
    (g / "grab.json").write_text(json.dumps({"mode": "video", "video": "v.mp4", "start": 0, "end": 2, "fps": 30, "width": 160, "height": 90}))
    sc = _sc(duration=3, retime={"splits": [1.0], "speeds": [1, 0.5], "eases": ["hold"]})
    src, start = scene.export_footage(g, sc)
    assert start == 0 and src.name.startswith("retimed-")
    n = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v", "-show_entries",
                        "stream=nb_read_frames", "-of", "csv=p=0", str(src)], capture_output=True, text=True).stdout.strip()
    assert abs(int(n) - 90) <= 1  # 1 s + 1 s at half speed = 3 s at 30 fps
    assert scene.has_audio(src)


def test_speed_window_in_the_page(server, tmp_path):
    import asyncio
    from conftest import post
    from test_shots import _video
    folder = tmp_path / "lib" / "Run (my video)"
    folder.mkdir(parents=True)
    _video(folder / "run.mp4", secs=4, tone=False)
    _, r = post(server, "/api/studio_open", {"folder": folder.name})
    url = f"{server}/static/studio.html?folder={folder.name}&grab={r['grab']}"

    async def main():
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await (await b.new_context(viewport={"width": 1366, "height": 768})).new_page()
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            await pg.goto(url)
            ev = pg.evaluate
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            d0 = await ev("window.studioTest.scene().duration")
            await pg.mouse.click(700, 140)
            await pg.keyboard.press("Shift+S")
            win = pg.locator('.win[data-win="speed"]')
            await win.wait_for(state="visible")
            await ev("window.studioTest.seek(1)")
            await win.locator('[data-spd="split"]').click()
            assert await win.locator(".spd-row").count() == 2
            await win.locator('[data-pre="1"][data-v="0.5"]').click()
            sc = await ev("window.studioTest.scene()")
            assert sc["retime"]["speeds"] == [1, 0.5]
            assert abs(sc["duration"] - (1 + (d0 - 1) * 2)) < 0.05
            assert abs(await ev("window.studioTest.footT(2)") - 1.5) < 1e-6
            await pg.mouse.click(700, 140)
            await pg.keyboard.press("Control+z")
            sc = await ev("window.studioTest.scene()")
            assert "retime" not in sc and abs(sc["duration"] - d0) < 1e-6
            assert not errs, errs
            await b.close()
    asyncio.run(main())
