"""Send to CapCut: into a project that's already there (nothing in it changes, the shot goes after the last clip), all
shots in order, Undo, and dragging shots into another order."""
import asyncio
import copy
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

import capcut
import presets
import scene
from conftest import FIXTURES, ROOT, post
from test_capcut import project_problems
from test_shots import _video


def _used(drafts, name="0101", canvas=(1920, 1080)):
    """A project someone has worked in: two timelines, a clip on the main track, captions and music."""
    p = drafts / name
    shutil.copytree(FIXTURES / "capcut_seed", p)
    d = capcut.load(p)
    presets.add_video(d, "C:/clips/intro.mp4", 0, 4.0, media_dur=9)
    d["canvas_config"].update(ratio="original", width=canvas[0], height=canvas[1])
    for typ, idx in (("text", 14000), ("audio", 0)):
        t = copy.deepcopy(d["tracks"][0])
        t.update(id=capcut.new_id(), type=typ)
        t["segments"][0].update(id=capcut.new_id(), render_index=idx, target_timerange={"start": 0, "duration": 9_000_000})
        d["tracks"].append(t)
    d["duration"] = 9_000_000
    capcut.save(p, d)
    other = p / "Timelines" / "OTHER-TIMELINE"
    other.mkdir()
    (other / "draft_content.json").write_text('{"id":"OTHER-TIMELINE","mine":1}')
    m = json.loads((p / "draft_meta_info.json").read_text(encoding="utf-8"))
    (p / "draft_meta_info.json").write_text(json.dumps({**m, "draft_name": name, "tm_duration": 9_000_000}), encoding="utf-8")
    return p


def _spans(d):
    return [(t["type"], [(s["target_timerange"]["start"] / 1e6, round(s["target_timerange"]["duration"] / 1e6, 3)) for s in t["segments"]]) for t in d["tracks"]]


def test_added_after_the_last_clip_and_nothing_else_changes(drafts, tmp_path):
    p = _used(drafts)
    before = capcut.load(p)
    g = tmp_path / "Run" / "grabs" / "studio"
    (g / "scene" / "capcut").mkdir(parents=True)
    (g / "scene" / "capcut" / "overlay-alpha-1.mov").write_bytes(b"x")
    _video(tmp_path / "Run" / "run.mp4", secs=4, tone=False)
    (g / "grab.json").write_text(json.dumps({"mode": "video", "video": "run.mp4", "start": 1, "end": 3, "width": 1920, "height": 1080, "fps": 30}))
    sc = {"width": 1920, "height": 1080, "fps": 30, "duration": 2.0, "layers": [{"id": "b", "type": "stroke", "keys": {}}]}
    ov = g / "scene" / "capcut" / "overlay-alpha-1.mov"
    for _ in range(2):
        presets.scene_to_capcut(g, sc, overlay_t0=0.5, overlay=ov, into=p)
    d = capcut.load(p)
    assert _spans(d) == [("video", [(0, 4), (4, 2), (6, 2)]), ("video", [(4.5, 1.5), (6.5, 1.5)]), ("text", [(0, 9)]), ("audio", [(0, 9)])]
    assert d["duration"] == 9_000_000 and d["canvas_config"] == before["canvas_config"]
    assert d["tracks"][0]["segments"][0] == before["tracks"][0]["segments"][0]
    assert d["tracks"][2]["segments"][0] == {**before["tracks"][1]["segments"][0], "track_render_index": 2}
    assert d["tracks"][1]["segments"][0]["render_index"] < 14000  # (under the captions)
    assert json.loads((p / "Timelines" / "OTHER-TIMELINE" / "draft_content.json").read_text())["mine"] == 1
    for f in capcut.timeline_files(p, d["id"]):
        assert json.loads(f.read_text(encoding="utf-8")) == d
    assert len(capcut.timeline_files(p, d["id"])) == 4
    (p / ".locked").touch()  # open in CapCut (not Windows here: the file alone counts)
    with pytest.raises(ValueError, match="open in CapCut"):
        presets.scene_to_capcut(g, sc, overlay_t0=0.5, overlay=ov, into=p)
    assert capcut.load(p) == d


def test_pictures_of_a_differently_shaped_project_go_in_the_overlay():
    sc = {"width": 1920, "height": 1080, "layers": [{"id": "i", "type": "image", "src": "x.png", "keys": {}, "rest": {}}]}
    d = {"canvas_config": {"width": 1080, "height": 1920}, "tracks": [{"segments": [1]}]}
    assert not presets.same_shape(sc, d) and presets.capcut_split(sc, False) == ([], sc["layers"])
    assert presets.same_shape(sc, {**d, "tracks": []}) and len(presets.capcut_split(sc)[0]) == 1


def test_project_ids_stay_inside_capcuts_folder(drafts, monkeypatch):
    monkeypatch.setenv("VIDGRAB_CAPCUT_DRAFTS", str(drafts))
    assert capcut.project_dir("1122") == drafts / "1122"
    for bad in ("", None, "..", "../drafts/1122", ".recycle_bin", "nope"):
        with pytest.raises(ValueError):
            capcut.project_dir(bad)


def test_new_shots_land_after_the_one_they_follow(tmp_path):
    def shot(n, a):
        (tmp_path / "grabs" / n).mkdir(parents=True)
        (tmp_path / "grabs" / n / "grab.json").write_text(json.dumps({"mode": "video", "video": "v", "start": a, "end": a + 1}))
    for n, a in (("a", 0), ("b", 5), ("c", 9)):
        shot(n, a)
    names = lambda: [s["grab"] for s in scene.list_shots(tmp_path)]  # noqa: E731
    assert names() == ["a", "b", "c"]
    scene.order_shots(tmp_path, ["c", "a", "zzz", "b"])
    assert names() == ["c", "a", "b"] and [s["name"] for s in scene.list_shots(tmp_path)] == ["Shot 3", "Shot 1", "Shot 2"]
    shot("a2", 2)
    assert names() == ["c", "a", "a2", "b"]


def test_pick_a_project_send_all_undo_and_drag(tmp_path, drafts):
    pytest.importorskip("playwright.async_api")
    from playwright.async_api import async_playwright
    p = _used(drafts)
    lib = tmp_path / "lib"
    folder = lib / "Run (my video)"
    folder.mkdir(parents=True)
    _video(folder / "run.mp4", secs=6, tone=False)
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    srv = subprocess.Popen([sys.executable, str(ROOT / "studio_app.py"), "-o", str(lib), "--port", str(port), "--no-browser"],
                           env=dict(os.environ, VIDGRAB_CAPCUT_DRAFTS=str(drafts)))
    base = f"http://127.0.0.1:{port}"
    for _ in range(80):
        try:
            urllib.request.urlopen(base + "/api/state")
            break
        except OSError:
            time.sleep(0.1)

    async def main():
        _, r = post(base, "/api/studio_open", {"folder": folder.name})
        key = {"folder": folder.name, "grab": r["grab"]}
        sc = post(base, "/api/scene", {**key, "action": "load"})[1]["scene"]
        post(base, "/api/scene", {**key, "action": "shot_split", "scene": sc, "at": [1.0, 3.0]})
        shots = post(base, "/api/scene", {**key, "action": "shots"})[1]["shots"]
        assert len(shots) == 3
        for i, x in enumerate(shots):  # a stroke on each, starting a little later every time
            k = {**key, "grab": x["grab"]}
            sc = post(base, "/api/scene", {**k, "action": "load"})[1]["scene"]
            sc["layers"] = [{"id": "s", "name": "s", "type": "stroke", "visible": True, "color": "#ff0000", "width_pct": 1, "keys": {}, "rest": {},
                             "draw": {"start": 0.1 * (i + 1), "end": 0.5, "ease": "out", "mode": "draw"}, "points": [[20, 20, None, None], [60, 60, None, None]]}]
            post(base, "/api/scene", {**k, "action": "save", "scene": sc})
        async with async_playwright() as pw:
            b = await pw.chromium.launch()
            pg = await (await b.new_context(viewport={"width": 1400, "height": 850})).new_page()
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            await pg.goto(f"{base}/static/studio.html?folder={folder.name}&grab={r['grab']}")
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            first = pg.locator("#shotstrip .shot[data-grab]").first
            await first.wait_for()
            order = lambda: pg.evaluate("[...document.querySelectorAll('#shotstrip .shot[data-grab]')].map((b) => b.dataset.grab)")  # noqa: E731
            a, m, z = await order()

            # drag the first shot to the end: the order is kept, and the drop doesn't open anything
            x0 = await first.bounding_box()
            x2 = await pg.locator("#shotstrip .shot[data-grab]").nth(2).bounding_box()
            await pg.mouse.move(x0["x"] + 40, x0["y"] + 15)
            await pg.mouse.down()
            await pg.mouse.move(x0["x"] + 120, x0["y"] + 15, steps=4)
            await pg.mouse.move(x2["x"] + x2["width"] - 10, x2["y"] + 15, steps=6)
            await pg.mouse.up()
            assert await order() == [m, z, a]
            await pg.reload()
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            await first.wait_for()
            assert await order() == [m, z, a]

            # send all into the project that's already there
            await pg.click("#ss-all")
            await pg.fill("#cc-find", "0101")
            await pg.click('.ccp[data-id="0101"]')
            assert await pg.inner_text("#cc-go") == "Send 3 shots"
            await pg.screenshot(path=str(tmp_path / "dlg.png"))
            was = (p / "draft_content.json").read_bytes()
            await pg.click("#cc-go")
            await pg.locator("#cc-undo").wait_for(timeout=90000)
            assert "3 shots in order" in await pg.inner_text("#toast")
            d = capcut.load(p)
            sp = _spans(d)
            assert [round(x, 2) for x, _ in sp[0][1]] == [0, 4, 6, 9] and [t for t, _ in sp] == ["video", "video", "text", "audio"], sp
            assert [round(x, 2) for x, _ in sp[1][1]] == [4.2, 6.3, 9.1], sp
            assert [s["source_timerange"]["start"] / 1e6 for s in d["tracks"][0]["segments"]][1:] == [1, 3, 0]
            assert project_problems(p) == ["draft_content.json mirrors differ"]  # (the other timeline is its own)
            assert await pg.locator("iframe").count() == 0

            await pg.click("#cc-undo")
            await pg.wait_for_function("document.getElementById('toast').textContent.includes('as it was before')")
            assert (p / "draft_content.json").read_bytes() == was

            # one shot: the same project is remembered; then a new one by name
            await pg.click("#ss-capcut")
            assert await pg.locator(".ccp.on").get_attribute("data-id") == "0101" and await pg.inner_text("#cc-go") == "Send this shot"
            await pg.click("#cc-go")
            await pg.locator("#cc-undo").wait_for(timeout=60000)
            assert len(capcut.load(p)["tracks"][0]["segments"]) == 2
            await pg.click("#ss-capcut")
            await pg.click('.ccp[data-id=""]')
            await pg.fill("#cc-name", "0101")
            await pg.click("#cc-go")  # (a name you have: picks that one and says so, doesn't send yet)
            assert await pg.locator(".ccp.on").get_attribute("data-id") == "0101" and await pg.locator("#ccdlg").is_visible()
            await pg.click('.ccp[data-id=""]')
            await pg.fill("#cc-name", "Friday video")
            await pg.click("#cc-go")
            await pg.wait_for_function("document.getElementById('toast').textContent.includes('Friday video')", timeout=60000)
            assert project_problems(drafts / "Friday video") == []
            assert not errs, errs
            await b.close()

    try:
        asyncio.run(main())
    finally:
        srv.terminate()
