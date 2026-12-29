"""Edge cases for the motion trackers (vision.track_surface / track_points), fed the way scene.track_job feeds them
(a generator of grey frames, a progress callback, the frame count): tiny and broken inputs, 1-3 frame clips, start
frames at either end, a stop asked for part way (the frame source and the kept frames' temp file must close at
once), long takes spilling to disk without the memory growing, two tracks at once, and rendered footage with a
hard cut (points mustn't lock onto a look-alike) and a 3x zoom (points mustn't slide off beside a corner)."""
import importlib.util
import json
import math
import shutil
import subprocess
import tempfile
import threading
import tracemalloc
from pathlib import Path

import cv2
import numpy as np
import pytest

import vision

QUAD = [30, 30, 60, 30, 60, 70, 30, 70]


def _texture(w, h, seed=0):
    r = np.random.default_rng(seed)
    t = cv2.resize(r.integers(0, 255, (h // 8 + 1, w // 8 + 1)).astype(np.uint8), (w, h), interpolation=cv2.INTER_CUBIC)
    return cv2.GaussianBlur(t, (3, 3), 0)


def _pan(n, w=320, h=180, dx=1.5, dy=0.5, seed=0):
    """A generator of n frames panning across a texture (made on the fly, like frames read from ffmpeg)."""
    big = _texture(w + 300, h + 200, seed)
    for i in range(n):
        yield cv2.warpAffine(big, np.float32([[1, 0, -(60 + dx * i)], [0, 1, -(60 + dy * i)]]), (w, h))


class _Source:
    """A frame source like scene.footage_frames: a generator whose clean-up (closing ffmpeg) is recorded."""

    def __init__(self, n, **kw):
        self.closed = False
        self.gen = self._run(n, kw)

    def _run(self, n, kw):
        try:
            yield from _pan(n, **kw)
        finally:
            self.closed = True


def _sane(res, n):
    """The result is complete and plain: a row per frame, finite numbers, quality 0..1, JSON as plain floats."""
    json.dumps(res)
    if "corners" in res:
        assert len(res["corners"]) == len(res["quality"]) == n
        for row in res["corners"]:
            assert len(row) == 8 and all(type(v) is float and math.isfinite(v) for v in row)
        assert all(0.0 <= q <= 1.0 for q in res["quality"])
    else:
        m = res["motion"]
        assert all(len(m[k]) == n for k in ("zoom_pct", "rot_deg", "x_pct", "y_pct"))
        assert all(math.isfinite(v) for k in m for v in m[k])
        assert all(len(p) == n and all(math.isfinite(c) for xy in p for c in xy) for p in res["paths"])


@pytest.mark.parametrize("n, ref", [(1, 0), (2, 1), (3, 2), (3, 0), (30, 29), (30, 15), (30, -1)])
def test_surface_short_clips_and_any_start_frame(n, ref):
    res = vision.track_surface(_pan(n), QUAD, ref, None, None, n)
    _sane(res, n)
    r = max(0, ref)
    assert res["corners"][r] == pytest.approx([float(v) for v in QUAD], abs=1e-3)  # the start frame stays exact


@pytest.mark.parametrize("quad, says", [
    ([30, 30, 60, 70, 60, 30, 30, 70], "cross"),            # corners out of order (a bow tie)
    ([30, 30, 60, 30, 40, 40, 30, 70], "cross"),            # folded in
    ([30, 30, 30, 30, 60, 70, 30, 70], "cross"),            # two corners on one spot
    ([30, 30, 40, 30, 50, 30, 60, 30], "cross"),            # flat
    ([110, 20, 140, 20, 140, 60, 110, 60], "outside"),      # off the picture
    ([float("nan")] + QUAD[1:], "cross"),
])
def test_surface_bad_corners_say_why(quad, says):
    src = _Source(10)
    with pytest.raises(ValueError, match=says):
        vision.track_surface(src.gen, quad, 0)
    assert src.closed


def test_surface_past_the_end_and_no_footage():
    for n in (0, 5):
        src = _Source(n)
        with pytest.raises(ValueError, match="past the end"):
            vision.track_surface(src.gen, QUAD, 5)
        assert src.closed


def test_surface_partly_outside_and_whole_frame():
    _sane(vision.track_surface(_pan(15), [-20, 20, 40, 20, 40, 60, -20, 60], 0), 15)
    _sane(vision.track_surface(_pan(15), [0, 0, 100, 0, 100, 100, 0, 100], 0), 15)


def test_surface_ignores_a_broken_hand_correction():
    good = vision.track_surface(_pan(20), QUAD, 0)
    res = vision.track_surface(_pan(20), QUAD, 0, {"10": [[30, 30]] * 4, "11": [[30, 30], [60, 70], [60, 30], [30, 70]]})
    _sane(res, 20)
    assert np.allclose(res["corners"], good["corners"], atol=1e-6)


def test_points_inputs():
    with pytest.raises(ValueError, match="on top of each other"):
        vision.track_points(_pan(5), [[50, 50], [50, 50]], 0)
    with pytest.raises(ValueError, match="isn't on the picture"):
        vision.track_points(_pan(5), [[float("nan"), 50]], 0)
    _sane(vision.track_points(_pan(1), [[50, 50]], 0), 1)
    _sane(vision.track_points(_pan(20), [[0, 0], [100, 100]], 25), 20)  # frame edges; start past the end clamps
    _sane(vision.track_points(_pan(20), [[-50, 150]], 0), 20)  # off the picture: held, lost
    _sane(vision.track_points((np.zeros((90, 160), np.uint8) for _ in range(8)), [[50, 50], [20, 20]], 3), 8)


class _Stop(Exception):
    pass


@pytest.mark.parametrize("kind, at", [("surface", 1), ("surface", 5), ("points", 1), ("points", 4)])
def test_a_stop_part_way_closes_everything_at_once(kind, at, monkeypatch):
    """A stop (an exception from the progress callback) in the backward or forward pass: the frame source is closed
    straight away (ffmpeg ends) and the kept frames' temp file is closed (deleted), even while the error is held."""
    monkeypatch.setattr(vision, "KEEP_RAM", 3 * 320 * 180)  # spill to disk after 3 frames
    files = []
    real = tempfile.TemporaryFile

    def spy(*a, **k):
        f = real(*a, **k)
        files.append(f)
        return f
    monkeypatch.setattr(vision.tempfile, "TemporaryFile", spy)
    calls = []

    def progress(f):
        calls.append(f)
        if len(calls) == at:
            raise _Stop()
    src = _Source(80)
    with pytest.raises(_Stop) as err:
        if kind == "surface":
            vision.track_surface(src.gen, QUAD, 60, None, progress, 80)
        else:
            vision.track_points(src.gen, [[40, 40], [60, 60]], 60, 3.0, progress)
    assert err.value is not None and src.closed  # closed now, not whenever the generator is collected
    assert files and all(f.closed for f in files)
    assert all(0 <= f <= 1 for f in calls)


def test_progress_moves_through_both_passes():
    seen = []
    vision.track_surface(_pan(60), QUAD, 50, None, seen.append, 60)
    assert len(seen) >= 6 and seen == sorted(seen) and seen[-1] == 1.0
    assert any(0 < f < 50 / 60 for f in seen)  # the backward pass (50 frames) ticks too
    seen = []
    vision.track_points(_pan(40), [[40, 40]], 20, 3.0, seen.append)
    assert len(seen) >= 4 and seen == sorted(seen) and seen[-1] == 1.0


def test_long_take_spills_without_memory_growing(monkeypatch):
    """300 frames (17 MB) through both trackers with a 1 MB in-memory budget: the rest goes to the temp file and
    Python's memory peak stays far below the whole take."""
    monkeypatch.setattr(vision, "KEEP_RAM", 2 ** 20)
    total = 300 * 320 * 180
    for run in (lambda: vision.track_surface(_pan(300, dx=0.4), QUAD, 280, None, None, 300),
                lambda: vision.track_points(_pan(300, dx=0.4), [[45, 50]], 280)):
        tracemalloc.start()
        try:
            res = run()
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        _sane(res, 300)
        assert peak < total / 3, (peak, total)


def test_two_tracks_at_once_match_one_at_a_time():
    one = (vision.track_surface(_pan(25), QUAD, 0), vision.track_points(_pan(25, seed=3), [[40, 40], [60, 55]], 5))
    out = {}
    ths = [threading.Thread(target=lambda: out.__setitem__("s", vision.track_surface(_pan(25), QUAD, 0))),
           threading.Thread(target=lambda: out.__setitem__("p", vision.track_points(_pan(25, seed=3), [[40, 40], [60, 55]], 5)))]
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    assert out["s"] == one[0] and out["p"] == one[1]


# ---------------------------------------------------------------- rendered footage (tools/make_footage.py)
W, H, FPS = 640, 360, 30


@pytest.fixture(scope="module")
def footage(tmp_path_factory):
    if not shutil.which("ffmpeg"):
        pytest.skip("needs ffmpeg")
    spec = importlib.util.spec_from_file_location("make_footage", Path(__file__).resolve().parent.parent / "tools" / "make_footage.py")
    mf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mf)
    d = tmp_path_factory.mktemp("edge")
    out = {}
    for name, kw in (("cut", dict(style="handheld", cut="25:42", hero=False)), ("zoom3", dict(style="zoom3", hero=False))):
        p = mf.make(d / f"{name}.mp4", secs=3.0 if name == "zoom3" else 2.5, fps=FPS, size=(W, H), **kw)
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(p), "-vf", "format=gray", "-f", "rawvideo", "-"],
                             capture_output=True, check=True).stdout
        out[name] = (list(np.frombuffer(raw, np.uint8).reshape(-1, H, W)), json.loads(p.with_suffix(".truth.json").read_text()))
    return out


def _point_truth(T, ref, p, i):
    Hm = cv2.getPerspectiveTransform(np.float32(np.reshape(T[ref], (4, 2))), np.float32(np.reshape(T[i], (4, 2))))
    return cv2.perspectiveTransform(np.float32([[p]]), Hm)[0, 0]


def test_points_after_a_hard_cut_come_back_to_the_poster_not_a_look_alike(footage):
    frames, truth = footage["cut"]
    T = truth["poster"]
    pts = [[T[0][0] + 1.5, T[0][1] + 1.5], [T[0][4] - 1.5, T[0][5] - 1.5]]  # just inside two poster corners
    res = vision.track_points(iter(frames), pts, 0)
    _sane(res, len(T))
    for k, p in enumerate(pts):
        P = np.float64(res["paths"][k])
        err = [np.hypot(*((P[i] - _point_truth(T, 0, p, i)) * [W / 100, H / 100])) for i in range(50, len(T))]
        assert max(err) < 6, (k, max(err))  # (at 960 wide it used to lock onto a brick ~245 px away and stay there)
        assert res["lost"][k] >= 10  # the cut away (17 frames) counts as lost, not "followed" in the other room


def test_points_through_a_3x_zoom_stay_on_their_spot(footage):
    frames, truth = footage["zoom3"]
    T = truth["poster"]
    for p in ([T[0][0] + 1.5, T[0][1] + 1.5], [T[0][4] - 1.5, T[0][5] - 1.5]):
        res = vision.track_points(iter(frames), [p], 0)
        P = np.float64(res["paths"][0])
        err = [np.hypot(*((P[i] - _point_truth(T, 0, p, i)) * [W / 100, H / 100])) for i in range(len(T))]
        assert max(err) < 6, max(err)  # (it slid 15 px beside the corner once zoomed past 2x)
