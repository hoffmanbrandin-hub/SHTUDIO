"""Limit tests for exports and the server side: two exports at the same moment, folders you can't write to, a drive
that fills up mid-export, shot pictures that can't be made, helper programs left as zombies, and the quick paths
in scene.clean giving exactly the same saved values."""
import importlib.util
import json
import math
import os
import random
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest

import presets
import renderer
import scene
import studio_app

HAS_FFMPEG = bool(shutil.which("ffmpeg"))


def _together(n, fn):
    """Run fn(i) in n threads released at the same instant; -> (results, errors)."""
    gate, res, errs = threading.Barrier(n), [], []

    def run(i):
        gate.wait()
        try:
            res.append(fn(i))
        except Exception as exc:  # noqa: BLE001
            errs.append(exc)
    ts = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(30)
    return res, errs


def test_capcut_exports_at_the_same_moment_get_their_own_projects(drafts, tmp_path):
    """free_name then copy: two exports could both pick "x 2" and one failed with "already exists"."""
    g = tmp_path / "v" / "grabs" / "scene"
    g.mkdir(parents=True)
    sc = scene.clean({"width": 64, "height": 36, "fps": 30, "duration": 2, "layers": []}, g)
    res, errs = _together(6, lambda i: presets.scene_to_capcut(g, sc, name="same", seed=drafts / "1122", out_dir=drafts)[0])
    assert not errs, errs
    names = sorted(p.name for p in res)
    assert len(set(names)) == 6 and "same" in names
    for p in res:  # each one whole, with its own name inside
        assert json.loads((p / "draft_meta_info.json").read_text(encoding="utf-8"))["draft_name"] == p.name
        assert (p / "draft_content.json").is_file()


def test_failed_capcut_copy_leaves_no_empty_claimed_folder(drafts, tmp_path, monkeypatch):
    g = tmp_path / "v" / "grabs" / "scene"
    g.mkdir(parents=True)
    sc = scene.clean({"width": 64, "height": 36, "fps": 30, "duration": 2, "layers": []}, g)
    before = set(os.listdir(drafts))

    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(presets.capcut, "copy_project", boom)
    with pytest.raises(OSError):
        presets.scene_to_capcut(g, sc, name="half", seed=drafts / "1122", out_dir=drafts)
    assert set(os.listdir(drafts)) == before


def test_exports_at_the_same_moment_never_share_files(tmp_path):
    res, errs = _together(6, lambda i: renderer.export_outputs(tmp_path, "anim", ["mov", "webm", "png"], 0.0))
    assert not errs, errs
    files = [str(p) for r in res for p in r.values()]
    assert len(files) == len(set(files)) == 18


def test_export_to_a_folder_that_cant_be_made_says_so_up_front(tmp_path):
    f = tmp_path / "a file"
    f.write_text("x")
    with pytest.raises(ValueError, match="Pick another folder"):
        renderer.export_outputs(f / "sub", "anim", ["mov"], 0.0)


@pytest.mark.skipif(not HAS_FFMPEG, reason="needs ffmpeg")
def test_an_encoder_that_dies_stops_the_export_at_once(tmp_path):
    """A full drive used to show only after every frame was drawn and sent (minutes at 1080p)."""
    g = tmp_path / "g"
    g.mkdir()
    W, H = 64, 36
    sc = scene.clean({"width": W, "height": H, "fps": 30, "duration": 20, "layers": []}, g)
    sid, s = renderer.begin(g, sc, renderer.export_outputs(tmp_path / "o", "x", ["mov"], 0.0))
    try:
        s.write(bytes(W * H * 4) * 3)
        s.sinks["mov"].proc.kill()  # (what a full drive or a pulled USB stick does to ffmpeg)
        s.sinks["mov"].proc.wait()
        with pytest.raises(renderer.EncoderError, match="couldn't write x.mov"):
            s.write(bytes(W * H * 4))
    finally:
        renderer.take(sid)
        s.cancel()
    assert not any((tmp_path / "o").iterdir())


def test_shot_pictures_that_fail_are_not_retried_every_call(tmp_path, monkeypatch):
    folder = tmp_path / "Clip"
    shots = []
    for i in range(5):
        g = folder / "grabs" / f"shot-{i}"
        g.mkdir(parents=True)
        (g / "grab.json").write_text("{}")
        shots.append({"grab": g.name, "start": i})
    calls = []
    monkeypatch.setattr(studio_app, "HAS_FFMPEG", True)
    monkeypatch.setattr(studio_app.subprocess, "run", lambda cmd, **k: calls.append(cmd))  # makes nothing
    h = studio_app.Handler.__new__(studio_app.Handler)
    video = folder / "Clip.mp4"
    video.write_bytes(b"0")
    h._shot_thumbs(folder, video, [dict(s) for s in shots])
    assert len(calls) == 5
    out = [dict(s) for s in shots]
    h._shot_thumbs(folder, video, out)
    assert len(calls) == 5 and not any(s["thumb"] for s in out)  # remembered
    time.sleep(0.01)
    (folder / "grabs" / "shot-2" / "grab.json").write_text('{"start": 1}')  # trimmed: worth another try
    os.utime(folder / "grabs" / "shot-2" / "grab.json", ns=(time.time_ns() + 10 ** 9,) * 2)
    h._shot_thumbs(folder, video, [dict(s) for s in shots])
    assert len(calls) == 6


def _zombies(pid):
    kids = []
    for d in Path("/proc").iterdir():
        try:
            st = (d / "stat").read_text()
        except OSError:
            continue
        parts = st.rsplit(")", 1)[-1].split()
        if parts and parts[0] == "Z" and int(parts[1]) == pid:
            kids.append(d.name)
    return kids


@pytest.mark.skipif(not Path("/proc/self/stat").exists(), reason="Linux only check")
def test_helper_programs_are_reaped():
    spec = importlib.util.spec_from_file_location("sounds_app_t", Path(__file__).resolve().parents[2] / "sounds" / "sounds_app.py")
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sounds"))
    sa = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sa)
    ps = [sa.spawn(["true"]) for _ in range(5)] + [studio_app.spawn(["true"]) for _ in range(5)]
    for _ in range(50):
        if all(p.returncode is not None for p in ps):
            break
        time.sleep(0.05)
    assert all(p.returncode == 0 for p in ps)
    assert not _zombies(os.getpid())


@pytest.mark.skipif(not HAS_FFMPEG, reason="needs ffmpeg")
def test_freeze_stills_are_made_once(tmp_path, monkeypatch):
    v = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=64x36:r=30:d=2", str(v)], check=True)
    want = {tmp_path / f"s{i}.png": 0.2 * i for i in range(4)}
    presets._stills(v, want, 30.0)
    assert all(p.is_file() for p in want)
    calls = []
    monkeypatch.setattr(presets, "_still", lambda *a, **k: calls.append(a))
    presets._stills(v, want, 30.0)
    assert not calls


# ------------------------------------------------------------ scene.clean's quick paths: the very same values
WEIRD = [0, -0.0, 1, True, False, "1.5", "nan", float("nan"), float("inf"), -float("inf"), 1e300, -5000, 600, 1000,
         -1000, 0.0, 1.0, None, "abc", [1], 2 ** 70, 7, 599.9999999, 1e-320]


def _w(r):
    return r.choice(WEIRD) if r.random() < 0.3 else r.uniform(-1200, 1200)


def _slow_points(ps, times):  # what scene.clean did before (one _num per value)
    n = scene._num
    return [[n(q[0], -1000, 1000), n(q[1], -1000, 1000), None if len(q) < 3 or q[2] is None else n(q[2], 0, 1, 0.5),
             None if not times or len(q) < 4 or q[3] is None else n(q[3], 0, 600)]
            for q in (ps if isinstance(ps, list) else [])[:scene.MAX_POINTS] if isinstance(q, (list, tuple)) and len(q) >= 2]


def _slow_keys(ks, lo=-1e6, hi=1e6):
    n = scene._num
    ks = [[n(k[0], 0, 600), n(k[1], lo, hi), scene._ease_name(k[2] if len(k) > 2 else None, "linear")]
          for k in (ks if isinstance(ks, list) else [])[:scene.MAX_KEYS] if isinstance(k, (list, tuple)) and len(k) >= 2]
    return sorted(ks, key=lambda k: k[0])


def _old_num(v, lo=-1e6, hi=1e6, default=0.0):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    return default if v != v else min(hi, max(lo, v))


def test_quick_number_cleaning_gives_identical_values():
    r = random.Random(7)
    vals = WEIRD + [r.uniform(-2e6, 2e6) for _ in range(500)] + [r.randint(-2000, 2000) for _ in range(200)]
    for v in vals:
        for lo, hi, d in ((-1e6, 1e6, 0.0), (0, 600, 0.0), (0, 1, 0.5), (-1000, 1000, 0.0)):
            a, b = scene._num(v, lo, hi, d), _old_num(v, lo, hi, d)
            assert type(a) is type(b) and json.dumps(a) == json.dumps(b) and math.copysign(1, a) == math.copysign(1, b), (v, lo, hi)
    for _ in range(200):
        pts = [[_w(r), _w(r), r.choice([None, _w(r), r.random()]), r.choice([None, _w(r), r.uniform(0, 600)])][:r.randint(1, 4)]
               for _ in range(30)] + [r.choice([None, 5, "x", {}])]
        for times in (False, True):
            assert json.dumps(scene._clean_points(pts, times)) == json.dumps(_slow_points(pts, times))
        eases = ["linear", "out", "cb:0.2,0.1,0.3,1", "cb:x", None, 5, "bogus", "cb:0.1234567,2,0.5,9"]
        ks = [[_w(r), _w(r), r.choice(eases)][:r.randint(1, 3)] for _ in range(30)] + ["x"]
        assert json.dumps(scene._clean_keys(ks)) == json.dumps(_slow_keys(ks))
        assert json.dumps(scene._clean_keys(ks, lo=-50, hi=50)) == json.dumps(_slow_keys(ks, -50, 50))


def test_clean_on_a_big_scene_stays_quick(tmp_path):
    r = np.random.default_rng(3)
    layers = [{"id": f"L{i}", "type": "stroke", "points": (r.random((3000, 4)) * 100).tolist(),
               "keys": {p: [[float(t), float(r.random() * 100), "out"] for t in r.random(200) * 60] for p in ("x", "y", "scale")}}
              for i in range(60)]
    sc = {"width": 1920, "height": 1080, "fps": 60, "duration": 60, "layers": layers}
    t = time.process_time()
    out = scene.clean(sc, tmp_path)
    assert len(out["layers"]) == 60 and time.process_time() - t < 2.0  # (~0.13 s here; was ~0.19 s)


def test_numpy_rounding_of_tracker_numbers_matches_round_exactly():
    import struct
    r = random.Random(11)
    for nd, lo, hi in ((4, -1000, 1000), (3, 0, 1)):
        vals = []
        for _ in range(60000):
            c = r.random()
            if c < 0.3:
                v = r.uniform(lo - 5, hi + 5)
            elif c < 0.55:
                v = (r.randint(-10 ** 7, 10 ** 7) + 0.5) / 10 ** nd  # decimal ties
            elif c < 0.7:
                v = struct.unpack("d", struct.pack("d", (r.randint(-10 ** 7, 10 ** 7) + 0.5) / 10 ** nd))[0] + r.choice([-1, 1]) * 1e-13
            elif c < 0.8:
                v = r.choice([0.0, -0.0, 1.0, -1.0, float(lo), float(hi), 1e-300, 5e-324, 0.99995, 0.00005, 999.99995, -999.99995])
            else:
                v = r.uniform(-1, 1) * 10 ** r.randint(-8, 3)
            vals.append(v)
        want = [round(scene._num(v, lo, hi), nd) for v in vals]
        assert json.dumps(scene._rounded(vals, lo, hi, nd)) == json.dumps(want)
        rows = [vals[i:i + 9] for i in range(0, 9000, 9)]  # (rows are cut to 8)
        assert json.dumps(scene._rounded(rows, lo, hi, nd, 8)) == json.dumps([w[:8] for w in (want[i:i + 9] for i in range(0, 9000, 9))])
    for vals in ([1, 2, 1000, -1000, 5000], [True, False], [float("nan"), 1.5, float("inf")], [1, 2.5, True]):
        for lo, hi, nd in ((-1000, 1000, 4), (0, 1, 3)):
            assert json.dumps(scene._rounded(vals, lo, hi, nd)) == json.dumps([round(scene._num(v, lo, hi), nd) for v in vals])
    for odd in (["1", 2], [None, 2.0], [[1] * 8, [1] * 7], [2 ** 70, 1.0], []):  # not plain numbers: done the slow way
        assert scene._rounded(odd, 0, 1, 3, 8 if odd and isinstance(odd[0], list) else None) is None


def test_scene_with_long_surface_trackers_saves_the_same_values(tmp_path):
    r = random.Random(2)
    tr = [{"id": f"t{i}", "mode": "surface", "start": 0, "end": 60, "ref": 1, "corners": [[10, 10], [20, 10], [20, 20], [10, 20]],
           "plane": [[r.uniform(-10, 110) if r.random() > 0.01 else r.choice(WEIRD) for _ in range(8)] for _ in range(3600)],
           "quality": [r.choice([1.0, 0.0, 1, r.random()]) for _ in range(3600)]} for i in range(4)]
    out = scene.clean({"width": 1920, "height": 1080, "fps": 60, "duration": 60, "layers": [], "tracks": tr}, tmp_path)
    n = scene._num
    for a, b in zip(out["tracks"], tr):
        plane = [[round(n(v, -1e6, 1e6), 4) for v in f[:9]] for f in b["plane"]]
        assert json.dumps(a["plane"]) == json.dumps(plane)
        assert json.dumps(a["quality"]) == json.dumps([round(n(v, 0, 1), 3) for v in b["quality"]])


def test_finished_video_mix_is_the_same_for_thin_and_big_drawings():
    """The quick mix (only the drawn pixels) must give the very bytes the box mix gives."""
    import types
    import cv2
    H, W = 180, 320
    r = np.random.default_rng(4)
    foot = r.integers(0, 256, (H, W, 3), np.uint8)
    stub = types.SimpleNamespace(composite={"start": 0.0, "vfps": 30.0}, i0=0, done=0, fps=30.0, freezes={"freezes": []},
                                 H=H, W=W, footage=types.SimpleNamespace(get=lambda i: foot))
    for n, soft in ((3, False), (60, True), (0, False)):
        ov = np.zeros((H, W, 4), np.uint8)
        for _ in range(n):
            cv2.line(ov, tuple(int(v) for v in r.integers(0, W, 2)), tuple(int(v) for v in r.integers(0, H, 2)),
                     tuple(int(v) for v in r.integers(0, 256, 4)), 3, cv2.LINE_AA)
        if soft:
            ov[..., 3] = cv2.GaussianBlur(ov[..., 3], (0, 0), 5)
        a = ov[..., 3:4].astype(np.uint16)
        want = ((ov[..., :3] * a + foot * (255 - a) + 127) // 255).astype(np.uint8)
        assert renderer.Session._on_footage(stub, ov.tobytes()) == want.tobytes()


def test_frames_waiting_for_an_encoder_are_capped_by_size():
    """16 frames wait at 1080p, but not at 4K: that was over 500 MB for each file being written."""
    class Fake(renderer._Sink):
        def __init__(self):
            self.q, self.dead = renderer.queue.Queue(maxsize=16), False
    for w, h, want in ((1920, 1080, 16), (3840, 2160, 4), (7680, 4320, 2)):
        s = Fake()
        s.write(memoryview(bytes(w * h * 4)))
        assert s.q.maxsize == want
