"""The Studio app's server: home, library, new animation / font sheet, scene load + save, Studio page + assets."""
import json
import urllib.error
import urllib.parse
import urllib.request

from conftest import post


def get(base, path):
    return urllib.request.urlopen(base + path).read()


def test_studio_app(server):
    assert b"<title>Shtudio</title>" in get(server, "/")  # the launcher
    assert b"export const ICON" in get(server, "/static/icons.mjs")
    for p in ("/static/studio.html", "/static/studio.js", "/static/studio-core.mjs", "/assets/perfect-freehand.mjs",
              "/assets/BebasNeue-400.ttf"):
        assert get(server, p)
    code, r = post(server, "/api/new_scene", {"name": "Test", "width": 1080, "height": 1920})
    assert code == 200 and r["folder"] == "Test (studio)"
    code, ld = post(server, "/api/scene", {**r, "action": "load"})
    assert ld["saved"] and ld["scene"]["width"] == 1080 and not ld["fontsheet"]
    sc = ld["scene"]
    sc["layers"].append({"type": "stroke", "id": "a", "points": [[10, 10, 0.5, None], [50, 50, 0.5, None]]})
    assert post(server, "/api/scene", {**r, "action": "save", "scene": sc})[1]["ok"]
    assert post(server, "/api/new_fontsheet", {"name": "Hand"})[1]["folder"] == "Hand (font sheet)"
    lib = json.loads(get(server, "/api/state"))["library"]
    names = {i["folder"]: i for i in lib}
    assert names["Clip [x]"]["media"] and names["Test (studio)"]["scenes"][0]["grab"] == "scene"
    assert names["Hand (font sheet)"]["scenes"][0]["font"]
    assert post(server, "/api/download", {})[0] == 404  # the downloader isn't part of the Studio


def test_render_streams_frames_from_the_page(server, tmp_path):
    """The page draws frames and posts raw RGBA; the app encodes them (export: the chosen formats, named by start)."""
    _, r = post(server, "/api/new_scene", {"name": "R", "width": 64, "height": 36})
    sc = post(server, "/api/scene", {**r, "action": "load"})[1]["scene"]
    sc["fps"] = 10
    sc["layers"] = [{"type": "stroke", "id": "a", "points": [[10, 10, 0.5, None], [50, 50, 0.5, None]],
                     "draw": {"start": 0.5, "end": 1.0}}]
    dest = tmp_path / "out"
    code, b = post(server, "/api/scene", {**r, "action": "render_begin", "kind": "export", "scene": sc,
                                          "dest": str(dest), "name": "clip", "formats": ["mov", "png"]})
    assert code == 200 and b["t0"] == 0.5 and b["n"] == 10, b  # starts at the first drawing; auto length 1.5 s
    frame = bytes([255, 0, 0, 255]) * (64 * 36)
    for _ in range(2):  # two posts of 5 frames
        req = urllib.request.Request(f"{server}/api/frames?sid={b['sid']}", frame * 5, {"Content-Type": "application/octet-stream"})
        assert json.loads(urllib.request.urlopen(req).read())["done"] in (5, 10)
    code, e = post(server, "/api/scene", {**r, "action": "render_end", "sid": b["sid"]})
    assert code == 200 and "clip @0.50s.mov" in e["message"], e
    assert (dest / "clip @0.50s.mov").stat().st_size > 0
    assert len(list((dest / "clip @0.50s (frames)").glob("frame_*.png"))) == 10
    assert post(server, "/api/scene", {**r, "action": "render_end", "sid": b["sid"]})[0] == 404  # finished: gone


def test_uploads_video_and_music(server):
    """Animate my video (home page) and Add music (timeline) both stream the file to disk."""
    req = urllib.request.Request(f"{server}/api/upload?name=clip.mp4", b"\x00" * 4096, {"Content-Type": "application/octet-stream"})
    r = json.loads(urllib.request.urlopen(req).read())
    assert r.get("folder") == "clip (my video)", r
    _, sc = post(server, "/api/new_scene", {"name": "M", "width": 64, "height": 36})
    q = urllib.parse.urlencode({"folder": sc["folder"], "grab": sc["grab"], "name": "song.mp3"})
    req = urllib.request.Request(f"{server}/api/upload_music?{q}", b"\x00" * 4096, {"Content-Type": "application/octet-stream"})
    try:
        r = json.loads(urllib.request.urlopen(req).read())
    except urllib.error.HTTPError as e:
        r = json.loads(e.read())
    assert "_receive" not in str(r), r  # (zeros aren't real audio, so the app may refuse it, but never crash)


def test_abandoned_export_is_cleaned_up(tmp_path):
    """A page that stops sending frames (closed / reloaded mid-export): its encoders stop and no half files stay."""
    import time
    import renderer
    import scene
    g = tmp_path / "g"
    g.mkdir()
    sc = scene.clean({"width": 64, "height": 36, "fps": 10, "duration": 2, "layers": [
        {"type": "stroke", "id": "a", "points": [[10, 10, 0.5, None], [50, 50, 0.5, None]], "draw": {"start": 0, "end": 1}}]}, g)
    dest = tmp_path / "out"
    dest.mkdir()
    sid, sess = renderer.begin(g, sc, renderer.export_outputs(dest, "half", ["mov", "png"], 0.0))
    sess.write(bytes([0, 0, 255, 255]) * (64 * 36) * 3)
    assert sid in renderer.SESSIONS and any(dest.iterdir())
    renderer.reap(time.time() + renderer.SESSION_IDLE + 1)
    assert sid not in renderer.SESSIONS
    assert not any(dest.iterdir()), list(dest.iterdir())  # the half-written .mov and frames are gone


def test_opens_in_its_own_window(monkeypatch, tmp_path):
    """Chrome / Edge app mode when installed (own profile, so the window keeps its size); a tab otherwise or with --tab."""
    import studio_app
    calls = []
    monkeypatch.setattr(studio_app.subprocess, "Popen", lambda args, **kw: calls.append(args))
    monkeypatch.setattr(studio_app.webbrowser, "open", lambda url: calls.append(["tab", url]))
    monkeypatch.setattr(studio_app, "app_browser", lambda: "C:/chrome.exe")
    studio_app.open_window("http://127.0.0.1:8766", tmp_path)
    assert calls[-1][0] == "C:/chrome.exe" and "--app=http://127.0.0.1:8766" in calls[-1]
    assert any(a.startswith("--user-data-dir=") and ".studio-window" in a for a in calls[-1])
    studio_app.open_window("http://127.0.0.1:8766", tmp_path, tab=True)
    assert calls[-1] == ["tab", "http://127.0.0.1:8766"]
    monkeypatch.setattr(studio_app, "app_browser", lambda: None)
    studio_app.open_window("http://127.0.0.1:8766", tmp_path)
    assert calls[-1] == ["tab", "http://127.0.0.1:8766"]
