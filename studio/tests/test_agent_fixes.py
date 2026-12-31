"""Regressions for the Dec 26 agent review: frame-exact footage at any In, saves at the same moment, CapCut
overlay routing, cut-off icon downloads, safe tracker ids, only answering this computer."""
import json
import os
import subprocess
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

import kitfetch
import presets
import renderer
import scene


def _grey_video(path, n=60, fps=30):
    """Frame k is flat grey 4k: the frame number can be read back from any pixel."""
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", "64x64", "-r", str(fps),
                          "-i", "-", "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv420p", str(path)], stdin=subprocess.PIPE)
    for k in range(n):
        p.stdin.write(np.full((64, 64), 4 * k, np.uint8).tobytes())
    p.stdin.close()
    p.wait()


def test_footage_starts_on_the_right_frame(tmp_path):
    v = tmp_path / "grey.mp4"
    _grey_video(v)
    # each frame's grey, decoded straight through (no seeking): the reference to compare against
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(v), "-vf", "scale=64:64", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
                         capture_output=True).stdout
    ref = [int(px) for px in np.frombuffer(raw, np.uint8).reshape(-1, 64, 64, 3)[:, 32, 32, 0]]
    for start in (0.5, 0.51, 0.533, 0.52):
        f = renderer._Footage(v, start, 30.0, 64, 64)
        want = [scene.shown_frame((start + k / 30) * 30) for k in range(4)]
        got = [int(f.get(w)[32, 32, 0]) for w in want]
        f.close()
        assert got == [ref[w] for w in want], (start, got, [ref[w] for w in want])
    png = tmp_path / "s.png"
    presets._still(v, 0.51, png, 30.0)  # (CapCut freeze still: the frame the Studio shows, floor(0.51 * 30) = 15)
    im = subprocess.run(["ffmpeg", "-v", "error", "-i", str(png), "-vf", "scale=64:64", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
                        capture_output=True).stdout
    assert abs(int(np.frombuffer(im, np.uint8).reshape(64, 64, 3)[32, 32, 0]) - ref[15]) <= 1


def test_saves_at_the_same_moment(tmp_path):
    errs = []

    def worker(k):
        for i in range(60):
            try:
                (scene.save if k % 2 else scene.autosave)(tmp_path, {"layers": [], "n": k * 1000 + i})
            except Exception as e:  # noqa: BLE001
                errs.append(repr(e))
    ts = [threading.Thread(target=worker, args=(k,)) for k in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errs, errs[:3]
    assert json.loads((tmp_path / "scene.json").read_text())["layers"] == []
    assert not list(tmp_path.glob("*.tmp"))


def test_capcut_overlay_routing_and_names(tmp_path):
    lay = lambda i, **kw: {"id": i, "type": "image", "visible": True, "src": "a.png", "keys": {}, "rest": {}, **kw}  # noqa: E731
    sc = {"layers": [lay("plain"), lay("gif", seq={"dir": "x", "n": 4, "fps": 15}), lay("par", parent="plain"),
                     lay("tilt", keys={"tx": [[0, 0, "linear"], [1, 40, "linear"]]}), lay("glow", glow={"radius_pct": 1}),
                     lay("pop", draw={"start": 0, "end": 0.25, "ease": "back", "mode": "pop"})]}
    native, baked = presets.capcut_split(sc)
    assert [L["id"] for L in native] == ["plain"] and {L["id"] for L in baked} == {"gif", "par", "tilt", "glow", "pop"}
    a, b = presets.overlay_path(tmp_path, "1"), presets.overlay_path(tmp_path, "2")
    assert a != b and a.name.startswith("overlay-alpha-")


def test_cut_off_icon_downloads_are_not_kept(tmp_path):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        close_connection = True

        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path.startswith("/api.php"):
                port = srv.server_port
                body = json.dumps({"query": {"pages": {"1": {"title": "File:Cut.png", "imageinfo": [
                    {"url": f"http://127.0.0.1:{port}/f/cut.png", "mime": "image/png"}]}, "2": {"title": "File:Chunk.png", "imageinfo": [
                    {"url": f"http://127.0.0.1:{port}/chunked.png", "mime": "image/png"}]}}}}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/chunked.png":  # no length given: hangs up in the middle of a chunk
                self.send_response(200)
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                self.wfile.write(b"400\r\n0123456789")
            else:  # promises 5000 bytes, sends 10, hangs up
                self.send_response(200)
                self.send_header("Content-Length", "5000")
                self.end_headers()
                self.wfile.write(b"0123456789")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    r = kitfetch.fetch(tmp_path, sets=["items"], wiki=f"http://127.0.0.1:{srv.server_port}/api.php", pause=0)
    assert r["failed"] == 2 and r["new"] == 0
    assert not list((tmp_path / kitfetch.KIT_DIR / "items").glob("*.png"))
    srv.shutdown()


def test_bmp_pictures_can_be_added(tmp_path):
    f = tmp_path / "in.bmp"
    scene.imwrite(str(f), np.zeros((4, 4, 3), np.uint8))
    assert (tmp_path / scene.add_media(tmp_path, f, "pic.bmp")["src"]).is_file()


def test_tracker_ids_are_safe_in_file_names(tmp_path):
    sc = scene.clean({"width": 640, "height": 360, "layers": [], "tracks": [{"id": "../../../x", "box": [1, 1, 2, 2]}]}, tmp_path)
    assert sc["tracks"][0]["id"] == "x"
    sc = scene.clean({"width": 640, "height": 360, "layers": [], "tracks": [{"id": "../..", "box": [1, 1, 2, 2]}]}, tmp_path)
    assert sc["tracks"][0]["id"] and "/" not in sc["tracks"][0]["id"] and "." not in sc["tracks"][0]["id"]


def test_only_answers_this_computer(server):
    req = urllib.request.Request(server + "/api/state", headers={"Host": "evil.example:8766"})
    try:
        urllib.request.urlopen(req)
        assert False, "should be refused"
    except urllib.error.HTTPError as e:
        assert e.code == 403
    assert urllib.request.urlopen(server + "/api/state").status == 200
    req = urllib.request.Request(server + "/api/clear", b"{}", {"Host": "evil.example:8766"})
    try:
        urllib.request.urlopen(req)
        assert False, "should be refused"
    except urllib.error.HTTPError as e:
        assert e.code == 403


def test_a_failed_last_step_keeps_the_export(server, tmp_path):
    """The sound can't be added (the video is gone by then): the finished file stays, and the message says so."""
    from conftest import post
    d = tmp_path / "lib" / "clip"
    d.mkdir()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=64x64:r=30:d=1", "-f", "lavfi", "-i", "sine=d=1",
                    "-pix_fmt", "yuv420p", str(d / "v.mp4")], check=True)
    _, o = post(server, "/api/studio_open", {"folder": "clip"})
    at = {"folder": "clip", "grab": o["grab"]}
    sc = post(server, "/api/scene", {**at, "action": "load"})[1]["scene"]
    assert post(server, "/api/scene", {**at, "action": "waveform", "scene": sc})[1]["footage"]  # (it has sound)
    _, r = post(server, "/api/scene", {**at, "action": "render_begin", "kind": "export", "scene": sc, "dest": str(tmp_path / "out"),
                                       "formats": ["final"], "name": "x"})
    frames = bytes(64 * 64 * 4 * r["n"])
    urllib.request.urlopen(urllib.request.Request(f"{server}/api/frames?sid={r['sid']}", frames))
    # the video turns into something whose sound can't be read, but looks the same to the app's memory of it
    f, st = d / "v.mp4", (d / "v.mp4").stat()
    f.write_bytes(bytes(st.st_size))
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
    code, a = post(server, "/api/scene", {**at, "action": "render_end", "sid": r["sid"]})
    assert code == 500 and "in place" in a["error"], a
    assert (tmp_path / "out" / "x (final).mp4").stat().st_size > 0


def test_a_video_without_a_length_is_refused_plainly(tmp_path, monkeypatch):
    import pytest
    import studio_app
    out = json.dumps({"streams": [{"avg_frame_rate": "30/1", "width": 64, "height": 64}], "format": {}})
    monkeypatch.setattr(studio_app.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, out, ""))
    with pytest.raises(ValueError, match="how long that video is"):
        studio_app._probe_media(tmp_path / "rec.webm")


def test_page_fixes(server, tmp_path):
    """Undo while tracking; Delete in the Track tool after a corner fix; F with no footage; undo re-syncs the playhead."""
    import asyncio
    from playwright.async_api import async_playwright
    from conftest import post
    from test_track_ui import W, H, _footage
    _, r = post(server, "/api/new_scene", {"name": "Trk", "width": W, "height": H})
    _footage(tmp_path / "lib" / r["folder"] / "grabs" / r["grab"])
    _, blank = post(server, "/api/new_scene", {"name": "Blank", "width": 320, "height": 180})

    async def main():
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1600, "height": 1000})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.on("dialog", lambda d: asyncio.ensure_future(d.accept()))  # ("delete this tracker?")
            sc = lambda: pg.evaluate("window.studioTest.scene()")  # noqa: E731

            async def stroke(a, c):
                await pg.mouse.move(*a)
                await pg.mouse.down()
                await pg.mouse.move(*c, steps=6)
                await pg.mouse.up()

            async def track():
                await pg.keyboard.press("p")
                await stroke((600, 300), (700, 320))
                await pg.keyboard.press("v")
                await pg.keyboard.press("Control+a")
                await pg.keyboard.press("m")
                await stroke((540, 260), (760, 420))
                await pg.click("#tp-go")

            await pg.goto(f"{server}/static/studio.html?folder={r['folder']}&grab={r['grab']}")
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            # 1. undo while it tracks: the result is dropped with a message, no crash
            await track()
            await pg.keyboard.press("Control+z")
            await pg.wait_for_function("document.getElementById('toast').textContent.includes('removed')", timeout=60000)
            await pg.keyboard.press("Escape")
            # 2. a corner fix pending, Delete: the tracker goes, the pinned layer stays
            await pg.keyboard.press("Control+a")
            await pg.keyboard.press("Delete")
            await track()
            await pg.wait_for_function("document.getElementById('toast').textContent.includes('Tracked')", timeout=60000)
            pts = await pg.evaluate("window.studioTest.trackPts()")
            await stroke(pts[0], (pts[0][0] + 15, pts[0][1] + 10))
            n0 = len((await sc())["layers"])
            await pg.keyboard.press("Delete")
            s = await sc()
            assert len(s["layers"]) == n0 and not s.get("tracks")
            # 3. a blank scene: F makes no freeze (nothing to hold)
            await pg.goto(f"{server}/static/studio.html?folder={blank['folder']}&grab={blank['grab']}")
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            await pg.keyboard.press("p")
            await stroke((600, 300), (700, 320))
            await pg.keyboard.press("v")
            await pg.keyboard.press("f")
            assert not (await sc()).get("freezes")
            assert not errs, errs
            await b.close()

    asyncio.run(main())
