"""Speed and clean-up of the Studio server: the shot strip and probes are remembered until files change, renders
stopped mid-way leave no stuck threads / open pipes / half files, and grab.json changes don't trample each other."""
import json
import os
import threading
import time
from pathlib import Path

import pytest

import presets
import renderer
import scene
import studio_app


def _shot(folder, name, start, layers=1, track_frames=0):
    g = folder / "grabs" / name
    g.mkdir(parents=True)
    (g / "grab.json").write_text(json.dumps({"video": "run.mp4", "start": start, "end": start + 5, "fps": 30,
                                             "width": 320, "height": 180, "mode": "video"}))
    tracks = [{"id": "t1", "mode": "surface", "corners": [[10, 10], [90, 10], [90, 90], [10, 90]], "start": 0, "end": 5,
               "plane": [[1.5] * 8] * track_frames}] if track_frames else []
    scene._write(g / "scene.json", {"layers": [{"id": f"L{i}"} for i in range(layers)], "tracks": tracks})
    return g


def test_shot_strip_reads_each_scene_once_until_it_changes(tmp_path, monkeypatch):
    folder = tmp_path / "Run (my video)"
    gs = [_shot(folder, f"shot-{i}", i * 5.0, track_frames=600) for i in range(4)]
    first = scene.list_shots(folder, "shot-0")
    reads = []
    real = scene._read
    monkeypatch.setattr(scene, "_read", lambda f: reads.append(Path(f).name) or real(f))
    assert scene.list_shots(folder, "shot-0") == first
    assert "scene.json" not in reads  # (only the small grab.json files are read again)
    assert first[0]["status"] == "tracked" or first[0]["layers"] == 1
    time.sleep(0.01)
    scene._write(gs[2] / "scene.json", {"layers": [], "tracks": []})  # saved from another window
    now = {s["grab"]: s for s in scene.list_shots(folder)}
    assert now["shot-2"]["layers"] == 0 and now["shot-2"]["status"] == "raw" and now["shot-1"]["layers"] == 1


def test_file_cache_is_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(scene, "FILE_CACHE_MAX", 5)
    for i in range(20):
        f = tmp_path / f"{i}.txt"
        f.write_text("x")
        assert scene.cached("t", f, lambda: i) == i
    assert len(scene._file_cache) <= 5


def test_probe_media_is_remembered(tmp_path, monkeypatch):
    f = tmp_path / "v.mp4"
    f.write_bytes(b"0")
    calls = []
    monkeypatch.setattr(studio_app, "_probe_media", lambda p: calls.append(p) or {"fps": 30, "duration": 4.0})
    a, b = studio_app.probe_media(f), studio_app.probe_media(f)
    assert a == b and len(calls) == 1
    a["duration"] = 99  # (callers get their own copy)
    assert studio_app.probe_media(f)["duration"] == 4.0
    f.write_bytes(b"01")  # a new file under the same name is probed again
    studio_app.probe_media(f)
    assert len(calls) == 2


def test_cancel_while_frames_are_arriving_frees_everything(tmp_path):
    """Cancelling (another window starting a render, the page closed) while a frames request is being fed in used
    to leave that request's thread waiting forever on a full queue, with ffmpeg's pipes open."""
    g = tmp_path / "g"
    g.mkdir()
    W, H = 640, 360
    sc = scene.clean({"width": W, "height": H, "fps": 30, "duration": 20, "layers": []}, g)
    dest = tmp_path / "o"
    dest.mkdir()
    fds = len(os.listdir("/proc/self/fd")) if Path("/proc/self/fd").is_dir() else None
    sid, s = renderer.begin(g, sc, renderer.export_outputs(dest, "x", ["webm", "green"], 0.0))
    frame = os.urandom(W * H * 4)
    feeder = threading.Thread(target=lambda: [s.write(frame * 10) for _ in range(30)], daemon=True)
    feeder.start()
    time.sleep(0.6)
    assert renderer.take(sid) is s
    s.cancel()
    feeder.join(5)
    assert not feeder.is_alive()
    assert not any(dest.iterdir())
    assert all(k.proc.poll() is not None and not k.thread.is_alive() for k in s.sinks.values())
    if fds is not None:
        assert len(os.listdir("/proc/self/fd")) <= fds


def test_a_new_render_stops_the_old_one_before_starting(tmp_path, monkeypatch):
    """Both write the same files (grabs/x/scene/overlay-alpha.mov): the old one's clean-up must not delete the new
    one's file, so it is stopped first."""
    g = tmp_path / "g"
    g.mkdir()
    sc = scene.clean({"width": 64, "height": 36, "fps": 10, "duration": 1, "layers": [
        {"type": "stroke", "id": "a", "points": [[10, 10, 0.5, None], [50, 50, 0.5, None]], "draw": {"start": 0, "end": 1}}]}, g)
    _, s1 = renderer.begin(g, sc, renderer.render_outputs(g))
    seen = []
    real = renderer.Session.__init__
    monkeypatch.setattr(renderer.Session, "__init__", lambda self, *a, **k: seen.append(s1.closed) or real(self, *a, **k))
    sid2, s2 = renderer.begin(g, sc, renderer.render_outputs(g))
    assert seen == [True] and renderer.session_for(g) is s2
    s2.write(b"\0" * 64 * 36 * 4 * s2.n)
    renderer.take(sid2).end()
    assert (g / "scene" / "overlay-alpha.mov").is_file()


def test_trim_waits_for_a_render_and_capcut_mark_keeps_the_trim(tmp_path, monkeypatch):
    folder = tmp_path / "Run (my video)"
    g = _shot(folder, "shot-a", 2.0)
    (folder / "run.mp4").write_bytes(b"0")
    monkeypatch.setattr(studio_app, "probe_media", lambda p: {"fps": 30, "duration": 60.0})
    h = studio_app.Handler.__new__(studio_app.Handler)
    sc = scene.clean({"width": 64, "height": 36, "fps": 30, "duration": 5, "layers": []}, g)
    sid, s = renderer.begin(g, sc, {"mov": g / "x.mov"})
    try:
        with pytest.raises(ValueError, match="rendering or tracking"):
            h._shots(g, "shot_trim", {"start": 3, "end": 6})
    finally:
        renderer.take(sid).cancel()
    # a CapCut mark and trims landing together: both changes stay, and no temp files are left
    stop = time.time() + 1.0
    marker = threading.Thread(target=lambda: [studio_app._mark_capcut(g) for _ in iter(lambda: time.time() < stop, False)])
    marker.start()
    for i in range(5):
        h._shots(g, "shot_trim", {"start": 3, "end": 6, "name": f"Take {i}", "scene": sc})
    marker.join()
    studio_app._mark_capcut(g)
    meta = json.loads((g / "grab.json").read_text())
    assert meta["name"] == "Take 4" and meta["start"] == 3 and meta.get("capcut_at")
    assert not list(g.glob("*.tmp"))


def test_failed_capcut_build_leaves_no_half_project(drafts, tmp_path, monkeypatch):
    g = tmp_path / "v" / "grabs" / "scene"
    g.mkdir(parents=True)
    sc = scene.clean({"width": 64, "height": 36, "fps": 30, "duration": 2, "layers": []}, g)
    before = set(os.listdir(drafts))

    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(presets, "_fill_project", boom)
    with pytest.raises(OSError):
        presets.scene_to_capcut(g, sc, name="half", seed=drafts / "1122", out_dir=drafts)
    assert set(os.listdir(drafts)) == before


def test_saving_the_same_scene_twice_keeps_one_version(tmp_path):
    g = tmp_path / "g"
    g.mkdir()
    sc = scene.clean({"width": 64, "height": 36, "fps": 30, "duration": 2, "layers": []}, g)
    scene.save(g, sc)
    scene.autosave(g, sc)
    assert len(scene.versions(g)) == 1
    scene.save(g, dict(sc, duration=3.0))
    assert len(scene.versions(g)) == 2
    assert not list(g.rglob("*.tmp"))
