"""Dolly takes: a Surface tracker placed with the game's camera (camera.json + depth EXR) lands exactly on the real
surface in every frame. A synthetic take: the camera dollies and turns past a wall; a 'hero' stands in front of
part of it (the plane fit must ignore them)."""
import json
import struct
import zlib
from pathlib import Path

import numpy as np
import pytest

import dolly
import scene

W, H, N, FPS = 320, 180, 90, 30.0
NEAR, FOVY = 7.0, np.radians(60)


def _cam(i):
    """Camera i: slides along x, rises a little, turns towards the wall. Game-ish: z is up, units ~ inches."""
    t = i / (N - 1)
    pos = np.float64([-150 + 300 * t, -400, 60 + 20 * t])
    yaw = np.radians(-15 + 30 * t)
    fwd = np.float64([np.sin(yaw), np.cos(yaw), -0.05])
    fwd /= np.linalg.norm(fwd)
    right = np.cross(fwd, [0, 0, 1])
    right /= np.linalg.norm(right)
    up = np.cross(right, fwd)
    back = -fwd
    V = np.eye(4)
    V[:3, 0], V[:3, 1], V[:3, 2] = right, up, back  # columns of the 3x3 = camera axes (row-vector convention)
    V[3, :3] = [-pos @ right, -pos @ up, -pos @ back]
    f = 1 / np.tan(FOVY / 2)
    P = np.float64([[f / (W / H), 0, 0, 0], [0, f, 0, 0], [0, 0, 0, NEAR], [0, 0, -1, 0]])
    return pos, right, up, back, V, P


WALL_C, WALL_N = np.float64([0, 0, 50]), np.float64([0, -1, 0])  # the wall: the plane y = 0, facing the camera
WALL = np.float64([[-80, 0, 110], [80, 0, 110], [80, 0, 10], [-80, 0, 10]])  # a poster on it (TL, TR, BR, BL)


def _depth(i):
    pos, right, up, back, V, P = _cam(i)
    ys, xs = np.mgrid[0:H, 0:W] + 0.5
    nx, ny = xs / W * 2 - 1, 1 - ys / H * 2
    r = right * (nx / P[0, 0])[..., None] + up * (ny / P[1, 1])[..., None] - back
    d = ((WALL_C - pos) @ WALL_N) / (r @ WALL_N)
    d = np.where(d > 0, d, np.inf).astype(np.float32)
    d[70:150, 150:175] = np.minimum(d[70:150, 150:175], 260)  # a hero standing in front of the wall
    return d


def _write_exr(path, z, per=1):  # per: rows in a block (1 = uncompressed, 16 = ZIP16 as Dolly 0.9 writes)
    h, w = z.shape
    def attr(name, kind, payload):
        return name.encode() + b"\0" + kind.encode() + b"\0" + struct.pack("<i", len(payload)) + payload
    ch = b"Z\0" + struct.pack("<i", 2) + b"\0\0\0\0" + struct.pack("<2i", 1, 1) + b"\0"
    head = (struct.pack("<2i", 20000630, 2) + attr("channels", "chlist", ch) + attr("compression", "compression", b"\0" if per == 1 else b"\3")
            + attr("dataWindow", "box2i", struct.pack("<4i", 0, 0, w - 1, h - 1))
            + attr("displayWindow", "box2i", struct.pack("<4i", 0, 0, w - 1, h - 1))
            + attr("lineOrder", "lineOrder", b"\0") + b"\0")
    def block(y):
        raw = z[y:y + per].astype("<f4").tobytes()
        if per > 1:
            d = np.frombuffer(raw[::2] + raw[1::2], np.uint8)
            d = np.concatenate([d[:1], np.diff(d) + np.uint8(128)])  # (uint8 wraps around, as the format wants)
            packed = zlib.compress(d.tobytes())
            raw = packed if len(packed) < len(raw) else raw
        return struct.pack("<2i", y, len(raw)) + raw
    rows = [block(y) for y in range(0, h, per)]
    start = len(head) + 8 * len(rows)
    table, o = b"", start
    for r in rows:
        table += struct.pack("<Q", o)
        o += len(r)
    Path(path).write_bytes(head + table + b"".join(rows))


def _take(tmp_path):
    take = tmp_path / "Shot"
    (take / "depth" / "exr").mkdir(parents=True)
    recs = []
    for i in range(N):
        pos, right, up, back, V, P = _cam(i)
        recs.append({"frame": i, "sample": i, "replay_time": i / FPS, "state": "complete",
                     "view": V.ravel().tolist(), "position": pos.tolist(), "up": up.tolist(), "forward": (-back).tolist(),
                     "projection": P.ravel().tolist(), "inverse_z": [0, -1, 1 / NEAR, 0], "viewport": [0, 1],
                     "near": NEAR, "far": None})
    (take / "depth" / "camera.json").write_text(json.dumps({
        "format": "deadlock-dolly-camera", "version": 1, "complete": True, "frames": N, "width": W, "height": H,
        "color_width": W, "color_height": H, "units": "positive camera-axis game units", "records": recs}))
    return take


def _truth(i):
    pos, right, up, back, V, P = _cam(i)
    px, ok = dolly.project(V, P, WALL, W, H)
    assert ok.all()
    return px / [W, H] * 100


def test_exr_roundtrip(tmp_path):
    z = _depth(0)
    _write_exr(tmp_path / "a.exr", z)
    assert np.array_equal(dolly.read_depth(tmp_path / "a.exr"), z)


def test_unproject_project_roundtrip():
    pos, right, up, back, V, P = _cam(10)
    px = np.float64([[30, 40], [200, 150], [160, 90]])
    w = dolly.unproject(V, P, px[:, 0], px[:, 1], [100, 250, 400], W, H)
    back_px, ok = dolly.project(V, P, w, W, H)
    assert ok.all() and np.abs(back_px - px).max() < 1e-6
    assert np.allclose([(p - pos) @ -back for p in w], [100, 250, 400])  # camera-axis distance


def test_place_surface_matches_the_wall_every_frame(tmp_path):
    take = _take(tmp_path)
    ref = 30
    _write_exr(take / "depth" / "exr" / f"{ref:08d}.exr", _depth(ref))
    corners = _truth(ref).tolist()  # placed by hand on the poster's corners in frame 30
    res = dolly.place_surface(dolly.load(take), corners, ref, lambda i: i, N)
    assert len(res["corners"]) == N and res["lost"] == 0
    err = max(np.abs(np.float64(res["corners"][i]).reshape(-1)[:8].reshape(4, 2) - _truth(i)).max() for i in range(N))
    assert err < 0.05, err  # % of the frame: well under a pixel even at 4K
    assert res["dolly"]["plane_fit"] > 0.6  # the hero was outvoted


def test_compressed_depth_reads_the_same(tmp_path):
    z = _depth(3)
    z[:40] = np.random.default_rng(0).random((40, W)) * 1e3  # (noise: those blocks are stored unzipped)
    z[0, 0] = np.inf
    _write_exr(tmp_path / "a.exr", z)
    _write_exr(tmp_path / "b.exr", z, per=16)  # (180 rows: the last block is a short one)
    assert np.array_equal(dolly.read_depth(tmp_path / "a.exr"), z) and np.array_equal(dolly.read_depth(tmp_path / "b.exr"), z)
    (tmp_path / "c.exr").write_bytes((tmp_path / "b.exr").read_bytes()[:-900])
    with pytest.raises(dolly.DollyError, match="cut off"):
        dolly.read_depth(tmp_path / "c.exr")


def test_surface_partly_behind_the_camera_stays_exact(tmp_path):
    """The camera moves through and past the wall's own plane: every point still in view must land exactly."""
    take = _take(tmp_path)
    d = json.loads((take / "depth" / "camera.json").read_text())
    for r in d["records"][40:]:  # turn round to look along the wall from beside it, then away from it
        a = np.radians((r["frame"] - 40) * 4)
        V = np.float64(r["view"]).reshape(4, 4)
        r["view"] = (V @ np.float64([[np.cos(a), 0, -np.sin(a), 0], [0, 1, 0, 0], [np.sin(a), 0, np.cos(a), 0], [0, 0, 0, 1]])).ravel().tolist()
    (take / "depth" / "camera.json").write_text(json.dumps(d))
    _write_exr(take / "depth" / "exr" / "00000020.exr", _depth(20))
    tk = dolly.load(take)
    ref = _truth(20)
    res = dolly.place_surface(tk, ref.tolist(), 20, lambda i: i, N)
    pts = np.float64([[x, 0, z] for x in range(-75, 80, 25) for z in (20, 60, 100)])
    seen = hidden = mixed = 0
    a = np.hstack([dolly.project(tk["views"][20], tk["proj"][20], pts, W, H)[0] / [W, H] * 100, np.ones((len(pts), 1))])
    for i in range(N):
        f = res["corners"][i]
        assert len(f) == 9 and np.isfinite(f).all()
        h = _homog(ref, np.float64(f[:8]).reshape(4, 2))
        h *= np.sign((h @ [*ref[0], 1])[2]) * f[8]
        q = a @ h.T
        px, front = dolly.project(tk["views"][i], tk["proj"][i], pts, W, H)
        far = np.abs(q[:, 2]) > 1e-3
        assert ((q[:, 2] > 0) == front)[far].all(), i
        ok = front & far & (np.abs(px / [W, H] - 0.5) < 1).all(1)
        assert ok.sum() == 0 or np.abs(q[ok, :2] / q[ok, 2:] - px[ok] / [W, H] * 100).max() < 0.2, i
        seen, hidden, mixed = seen + front.all(), hidden + (not front.any()), mixed + (front.any() and not front.all())
    assert seen and hidden and mixed  # (the take really covers all three)


def _homog(src, dst):
    A = []
    for (x, y), (u, v) in zip(src, dst):
        A += [[x, y, 1, 0, 0, 0, -u * x, -u * y, -u], [0, 0, 0, x, y, 1, -v * x, -v * y, -v]]
    A = np.float64(A)
    return np.linalg.svd(A / np.abs(A).max(1, keepdims=True))[2][-1].reshape(3, 3)


def test_track_job_uses_the_dolly_camera(tmp_path):
    take = _take(tmp_path)
    _write_exr(take / "depth" / "exr" / "00000015.exr", _depth(15))
    g = tmp_path / "lib" / "Shot (my video)" / "grabs" / "studio"
    g.mkdir(parents=True)
    (g / "grab.json").write_text(json.dumps({"video": "Shot.mp4", "start": 0, "end": N / FPS, "fps": FPS,
                                              "width": W, "height": H, "mode": "video"}))
    sc = scene.clean({"width": W, "height": H, "fps": FPS, "duration": N / FPS, "layers": [],
                      "dolly": {"dir": str(take), "frames": N, "name": "Shot"},
                      "tracks": [{"id": "s1", "name": "Surface 1", "mode": "surface", "start": 0, "end": (N - 1) / FPS,
                                  "ref": 15 / FPS, "corners": _truth(15).tolist(), "box": [0, 0, 1, 1]}]}, g)
    assert sc["dolly"]["dir"] == str(take)
    assert scene.track_job(g, sc, "s1") == N
    res = json.loads((g / "tracks" / "s1.json").read_text())
    assert np.abs(np.float64(res["corners"][80][:8]).reshape(4, 2) - _truth(80)).max() < 0.05


def test_helpful_errors(tmp_path):
    with pytest.raises(dolly.DollyError, match="depth"):
        dolly.find_bundle(tmp_path)
    take = _take(tmp_path)
    info = dolly.link_info(take / "depth")
    assert info["dir"] == str(take) and info["frames"] == N and info["exr"]
    with pytest.raises(dolly.DollyError, match="missing"):  # no EXR for that frame
        dolly.place_surface(dolly.load(take), _truth(5).tolist(), 5, lambda i: i, N)
    _write_exr(take / "depth" / "exr" / "00000005.exr", np.full((H, W), np.inf, np.float32))
    with pytest.raises(dolly.DollyError, match="sky"):  # nothing but sky in the box
        dolly.place_surface(dolly.load(take), _truth(5).tolist(), 5, lambda i: i, N)


def test_studio_dolly_link_and_place(server, tmp_path):
    """File ▸ Dolly take…, then the Track tool's Surface is placed on the Dolly camera (Playwright)."""
    import asyncio
    import cv2
    from conftest import post
    pytest.importorskip("playwright.async_api")
    from playwright.async_api import async_playwright

    take = _take(tmp_path)
    _write_exr(take / "depth" / "exr" / "00000000.exr", _depth(0))
    _, r = post(server, "/api/new_scene", {"name": "Dly", "width": W, "height": H, "fps": FPS})
    g = tmp_path / "lib" / r["folder"] / "grabs" / r["grab"]
    for i in range(N):
        cv2.imwrite(str(g / f"f_{i:05d}.png"), np.full((H, W, 3), 90, np.uint8))
    url = f"{server}/static/studio.html?folder={r['folder']}&grab={r['grab']}"

    async def main():
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1600, "height": 1000})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.on("dialog", lambda d: asyncio.ensure_future(d.accept(str(take)) if d.type == "prompt" else d.accept()))
            await pg.goto(url)
            await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            await pg.click('#menus .mt:text-is("File")')
            await pg.click('#menus .menu.open .mi:has-text("Dolly take")')
            await pg.wait_for_function("document.getElementById('toast').textContent.includes('Linked Dolly take')")
            sc = await pg.evaluate("window.studioTest.scene()")
            assert sc["dolly"]["name"] == "Shot" and sc["dolly"]["frames"] == N
            await pg.keyboard.press("m")
            assert "Dolly" in await pg.text_content("#tp-go")
            for x, y in _truth(0):  # click the poster's 4 corners on frame 0
                await pg.mouse.click(*await pg.evaluate(f"window.studioTest.toScreen({x}, {y})"))
            await pg.click("#tp-go")
            await pg.wait_for_function("document.getElementById('toast').textContent.includes('Dolly camera ✓')", timeout=30000)
            k = (await pg.evaluate("window.studioTest.scene()"))["tracks"][0]
            err = max(np.abs(np.float64(k["plane"][i][:8]).reshape(4, 2) - _truth(i)).max() for i in range(0, len(k["plane"]), 7))
            assert err < 0.6, err  # (clicks land on whole screen pixels)
            # ✎ Draw on it: a stroke drawn on a later frame is pinned as it looks there (it used to jump)
            assert await pg.is_visible("#tp-draw")
            await pg.click("#tp-draw")
            await pg.evaluate("window.studioTest.seek(1)")
            await pg.mouse.move(*await pg.evaluate("window.studioTest.toScreen(55, 40)"))
            await pg.mouse.down()
            await pg.mouse.move(*await pg.evaluate("window.studioTest.toScreen(62, 45)"), steps=4)
            await pg.mouse.up()
            L = (await pg.evaluate("window.studioTest.scene()"))["layers"][0]
            assert L["follow"] == k["id"] and abs(L["follow_ref"] - 1) < 1e-6
            assert not errs, errs
            await b.close()

    asyncio.run(main())


def test_find_take_by_its_video(tmp_path):
    """A video copied into a project finds the take it came from (same file next to depth/camera.json), not a
    different video of the same size."""
    import dolly
    shots = tmp_path / "DeadlockDolly" / "Shots" / "Replay"
    cam = {"format": "deadlock-dolly-camera", "version": 1, "width": 64, "height": 36, "complete": True, "records": [
        {"frame": i, "state": "complete", "replay_time": i / 60, "projection": [1.0 * (a % 5 == 0) for a in range(16)],
         "view": [1.0 * (a % 5 == 0) for a in range(16)]} for i in range(3)]}
    for name, byte in (("other", b"a"), ("mine", b"b")):
        (shots / name / "depth" / "exr").mkdir(parents=True)
        (shots / name / "depth" / "camera.json").write_text(json.dumps(cam))
        (shots / name / f"{name}.mp4").write_bytes(byte * 200000)
    v = tmp_path / "copy.mp4"
    v.write_bytes(b"b" * 200000)
    r = dolly.find_take(v, [tmp_path])
    assert r["dir"] == str(shots / "mine") and r["frames"] == 3 and r["exr"]
    v.write_bytes(b"c" * 200000)
    assert dolly.find_take(v, [tmp_path]) is None and dolly.find_take(tmp_path / "gone.mp4", [tmp_path]) is None


def _take_folder(d, frames=30, name=None, extra=(), exr=True):
    """A take's folder as Dolly saves it: its video, camera, depth frames folder, and side videos."""
    import subprocess
    name = name or d.name
    (d / "depth" / ("exr" if exr else "")).mkdir(parents=True)
    eye = [1.0 * (a % 5 == 0) for a in range(16)]
    (d / "depth" / "camera.json").write_text(json.dumps({
        "format": "deadlock-dolly-camera", "version": 1, "width": 64, "height": 36, "complete": True, "records": [
            {"frame": i, "state": "complete", "replay_time": i / 30, "projection": eye, "view": eye} for i in range(frames)]}))
    for n, k in ((name, frames), *extra):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=s=64x36:r=30:d={k / 30}", "-frames:v", str(k),
                        "-pix_fmt", "yuv420p", str(d / f"{n}.mp4")], check=True)
    return d


def test_import_a_takes_folder(server, tmp_path):
    """Import folder: the take's own video (not its side videos or a cut copy), with its camera linked, wherever in the
    take you point; a folder of takes asks which; a plain video still opens; nonsense says what to pick."""
    import os
    from conftest import post
    shots = tmp_path / "Shots"
    a = _take_folder(shots / "VYPER1", name="final render", extra=(("VYPER1_players", 30), ("big cut", 90)))
    for pick in (a, a / "depth", a / "depth" / "exr", shots):
        _, r = post(server, "/api/import_folder", {"path": str(pick)})
        assert r.get("linked") and r["name"] == "VYPER1" and not r["note"], (pick, r)
        p = tmp_path / "lib" / r["folder"]
        assert (p / "VYPER1.mp4").read_bytes() == (a / "final render.mp4").read_bytes()
        _, s = post(server, "/api/scene", {"folder": r["folder"], "grab": r["grab"], "action": "load"})
        assert s["scene"]["dolly"]["dir"] == str(a) and s["scene"]["dolly"]["frames"] == 30
        assert not (p / "depth").exists()  # (the depth frames stay in the take)
    b = _take_folder(shots / "SECOND", exr=False)
    os.utime(b / "SECOND.mp4", (4e9, 4e9))
    _, r = post(server, "/api/import_folder", {"path": f'"{shots}"'})
    assert [t["name"] for t in r["takes"]] == ["SECOND", "VYPER1"]
    _, r = post(server, "/api/import_folder", {"path": r["takes"][0]["dir"]})
    assert r["linked"] and "EXR" in r["note"]
    plain = tmp_path / "clips"
    plain.mkdir()
    (plain / "run.mp4").write_bytes((b / "SECOND.mp4").read_bytes())
    _, r = post(server, "/api/import_folder", {"path": str(plain)})
    assert not r["linked"] and "No Dolly camera" in r["note"]
    (tmp_path / "empty").mkdir()
    for bad in (str(tmp_path / "empty"), str(tmp_path / "gone"), "", "relative", None):
        code, r = post(server, "/api/import_folder", {"path": bad})
        assert code == 400 and r["error"], bad


HERO = (slice(74, 146), slice(154, 171))  # the hero in _depth, a few pixels in


def _whole_take(tmp_path):
    """The synthetic take with every depth frame and its video, as Dolly exports it."""
    import subprocess
    take = _take(tmp_path)
    for i in range(N):
        _write_exr(take / "depth" / "exr" / f"{i:08d}.exr", _depth(i))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=gray:s={W}x{H}:r={FPS:g}:d={N / FPS}", "-frames:v", str(N),
                    "-pix_fmt", "yuv420p", str(take / "Shot.mp4")], check=True)
    return take


def test_front_pictures_show_only_what_is_in_front(tmp_path):
    """The hero in front of the wall is in the picture on every frame, the wall itself never is, also when a depth
    frame is gone and depth.mov is read instead."""
    import cv2
    import subprocess
    take = _whole_take(tmp_path)
    T = dolly.load(take)
    world = dolly.place_surface(T, _truth(40), 40, lambda i: i, N)["dolly"]["world"]
    start = dolly.bumps(T, world, 40, _truth(40))
    assert start == 4  # (a perfectly flat wall)

    def check(out):
        for i in range(0, N, 11):
            m = cv2.imread(str(out / f"{i:06d}.png"), -1)[..., 3]
            m = cv2.resize(m, (W, H), interpolation=cv2.INTER_AREA)
            assert m[HERO].min() > 250, i
            m[66:154, 146:179] = 0
            assert m.max() == 0, i  # the wall, all the way out
    out = tmp_path / "a"
    out.mkdir()
    assert dolly.front_frames(T, world, 0, N - 1, out, start) == N
    check(out)
    # depth.mov: the same distances, in the coarser steps of a 10-bit video
    code = b"".join(np.where(np.isfinite(z := _depth(i)), 64 + z * 876 / 8192, 940).round().astype("<u2").tobytes()
                    + np.full((2, H, W), 512, "<u2").tobytes() for i in range(N))
    subprocess.run(["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "yuv444p10le", "-s", f"{W}x{H}", "-r", f"{FPS:g}", "-i", "-",
                    "-c:v", "prores_ks", "-profile:v", "4444", str(take / "depth" / "depth.mov")], input=code, check=True)
    (take / "depth" / "exr" / "00000050.exr").unlink()
    out = tmp_path / "b"
    out.mkdir()
    assert dolly.front_frames(T, world, 11, N - 1, out, start) == N - 11  # (starts part-way in, on the right frame)
    m = cv2.imread(str(out / "000011.png"), -1)[..., 3]
    assert cv2.resize(m, (W, H), interpolation=cv2.INTER_AREA)[HERO].min() > 200


def test_drawings_go_behind_the_hero(server, tmp_path):
    """Behind on the bar over a drawing that's stuck to a wall: it's cut out where the hero stands, in the preview and
    after a split; off brings it back; new drawings on that wall go behind too; Undo works."""
    import asyncio
    from conftest import post
    pytest.importorskip("playwright.async_api")
    from playwright.async_api import async_playwright
    take = _whole_take(tmp_path)
    _, r = post(server, "/api/import_folder", {"path": str(take)})
    gdir = tmp_path / "lib" / r["folder"] / "grabs"
    base = {"folder": r["folder"], "grab": r["grab"]}
    _, s = post(server, "/api/scene", {**base, "action": "load"})
    sc = s["scene"]
    T = dolly.load(take)
    res = dolly.place_surface(T, _truth(0), 0, lambda i: i, N)
    line = {"id": "ln", "name": "ln", "type": "stroke", "color": "#00ff00", "width_pct": 12, "follow": "w", "follow_ref": 0, "keys": {}, "rest": {},
            "points": [[2, 62, None, None], [98, 62, None, None]], "draw": {"start": 0, "end": 0, "ease": "out", "mode": "draw"}, "crisp": True}
    sc["layers"] = [line]
    sc["tracks"] = [{"id": "w", "name": "Wall", "mode": "surface", "start": 0, "end": (N - 1) / FPS, "ref": 0, "corners": [list(p) for p in _truth(0)],
                     "plane": res["corners"], "quality": res["quality"], "box": [0, 0, 9, 9]}]
    code, _ = post(server, "/api/scene", {**base, "action": "save", "scene": sc})
    assert code == 200

    async def main():
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1600, "height": 1000})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.on("dialog", lambda d: asyncio.ensure_future(d.accept()))

            async def green(grab, t):  # is the line there: [on the hero, on the wall beside]
                await pg.keyboard.press("Escape")
                await pg.evaluate(f"window.studioTest.seek({t})")
                await pg.wait_for_timeout(500)
                import base64, cv2  # noqa: E401
                shot = cv2.imdecode(np.frombuffer(base64.b64decode(base64.b64encode(await pg.screenshot())), np.uint8), 1)
                out = []
                for x in (50.8, 38):
                    X, Y = await pg.evaluate(f"window.studioTest.toScreen({x}, 62)")
                    px = shot[int(Y), int(X)].astype(int)
                    out.append(bool(px[1] > px[2] + 60 and px[1] > px[0] + 60))
                return out

            async def go(grab):
                await pg.goto(f"{server}/static/studio.html?folder={r['folder']}&grab={grab}".replace(" ", "%20"))
                await pg.wait_for_function("window.studioTest && window.studioTest.ready()")
            await go(r["grab"])
            assert await green(0, 1) == [True, True]
            await pg.keyboard.press("v")
            await pg.keyboard.press("Control+a")
            await pg.click("#sb-behind")
            await pg.wait_for_function("document.getElementById('toast').textContent.includes('now go behind')", timeout=60000)
            for t in (0, 1, 2.5):
                assert await green(0, t) == [False, True], t
            await pg.keyboard.press("Control+a")
            await pg.click("#sb-behind")  # off: in front again (at once), and Undo puts it back
            assert await green(0, 1) == [True, True]
            await pg.keyboard.press("Control+z")
            assert await green(0, 1) == [False, True]
            now = await pg.evaluate("window.studioTest.scene()")
            code, sp = post(server, "/api/scene", {**base, "action": "shot_split", "at": [1.5], "scene": now})
            assert code == 200, sp
            await go(sp["made"][0])
            assert await green(0, 0.5) == [False, True]
            assert not errs, errs
            await b.close()

    asyncio.run(main())
    front = scene.load(gdir / r["grab"])["tracks"][0]["front"]
    assert (front["from"], front["to"], front["fps"]) == (0, N - 1, FPS)
    with pytest.raises(ValueError, match="link the Dolly take"):
        scene.behind_job(gdir / r["grab"], {**scene.load(gdir / r["grab"]), "dolly": None}, "w")
