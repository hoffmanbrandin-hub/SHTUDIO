"""Tracking accuracy against ground truth: small rendered clips (tools/make_footage.py - a 3D room filmed by a moving
camera, with the poster's true corners saved per frame) are tracked the way the Studio does it, and the error is
measured in px. Guards the trackers against silently getting worse: steady pans, someone walking in front of the
poster, a fast smeared whip (it must be marked unsure and found again right after), zoom, and long takes spilling
their kept frames to disk."""
import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

import vision

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")

W, H, FPS = 640, 360, 30
SLIP_PX = 4.0  # an error you'd notice at this size


def _make_footage():
    spec = importlib.util.spec_from_file_location("make_footage", Path(__file__).resolve().parent.parent / "tools" / "make_footage.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def clips(tmp_path_factory):
    """name -> (grey frames, truth). Rendered once for the module (a few seconds)."""
    mf = _make_footage()
    d = tmp_path_factory.mktemp("truth")
    out = {}
    for name, style, secs, off in (("cover", "handheld", 3.0, 3.0), ("whip", "whip", 3.0, 0.0), ("zoom", "zoom", 2.5, 0.0)):
        p = mf.make(d / f"{name}.mp4", secs=secs, fps=FPS, size=(W, H), style=style, hero_offset=off)
        truth = json.loads(p.with_suffix(".truth.json").read_text())
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(p), "-vf", "format=gray", "-f", "rawvideo", "-"],
                             capture_output=True, check=True).stdout
        frames = list(np.frombuffer(raw, np.uint8).reshape(-1, H, W))
        out[name] = (frames, truth)
    return out


def _surface_errors(frames, truth, ref=0):
    T = np.float64(truth["poster"])
    res = vision.track_surface(iter(frames), T[ref].tolist(), ref)
    G = np.float64(res["corners"])
    assert len(G) == len(T)
    err = np.linalg.norm(((G - T) * ([W / 100, H / 100] * 4)).reshape(len(T), 4, 2), axis=2).max(1)  # worst corner, px
    return err, np.float64(res["quality"]), res


def _covered(truth):
    """Per frame: share of the poster's box the hero covers."""
    out = []
    for c, hb in zip(truth["poster"], truth["hero"]):
        c = np.float64(c).reshape(4, 2)
        lo, hi = c.min(0), c.max(0)
        if hb is None:
            out.append(0.0)
            continue
        ov = max(0, min(hb[2], hi[0]) - max(hb[0], lo[0])) * max(0, min(hb[3], hi[1]) - max(hb[1], lo[1]))
        out.append(ov / max(1e-6, (hi - lo).prod()))
    return np.array(out)


def test_footage_truth_has_cover_and_smear_marks(clips):
    _, t = clips["cover"]
    assert len(t["poster"]) == len(t["hero"]) == len(t["blur"]) == 90
    assert _covered(t).max() > 0.25, "the hero must walk across the poster in the cover clip"
    assert max(clips["whip"][1]["blur"]) > 10 and clips["whip"][1]["blur"][0] == 0


def test_surface_stays_on_the_poster_while_someone_walks_in_front(clips):
    frames, truth = clips["cover"]
    err, q, res = _surface_errors(frames, truth)
    cov = _covered(truth)
    assert err.mean() < 0.8, err.mean()
    assert np.percentile(err, 95) < 1.6, np.percentile(err, 95)
    sure = q >= 0.5
    assert err[(cov > 0.15) & sure].max() < 2.0, err[(cov > 0.15) & sure].max()
    assert err[cov > 0.15].max() < 6.0, (err[cov > 0.15].max(), int(np.argmax(err)))  # a one-frame catch at worst
    assert res["lost"] == 0
    assert not np.any((err > SLIP_PX) & (q >= 0.5)), "a real slip must be marked unsure"


def test_surface_through_a_smeared_whip_is_marked_unsure_and_found_again(clips):
    frames, truth = clips["whip"]
    err, q, _ = _surface_errors(frames, truth)
    blur = np.array(truth["blur"])
    sharp = blur == 0
    # no confident answer that's wrong: every frame off by more than a slip is marked unsure (orange in the Studio)
    missed = (err > SLIP_PX) & (q >= 0.5)
    assert not missed.any(), np.nonzero(missed)[0]
    # the heavy smear itself is flagged
    assert (q[blur >= 15] < 0.5).mean() > 0.8
    # sharp frames are spot on, and once the whip ends it's back on target within a few frames
    end = int(np.nonzero(blur)[0].max()) + 1
    after = slice(end + 3, None)
    # (one stray frame may be left, and it's marked: checked above)
    assert np.median(err[after]) < 1.2 and (err[after] > SLIP_PX).sum() <= 1, err[end:].round(2)
    assert np.median(err[sharp]) < 0.9
    # (where it is during the heaviest smear isn't checked: at 640 px / 30 fps the poster jumps ~45 px a frame,
    # smeared over 20, and the tracker may only guess - what matters is that those frames say so)
    # (the limits hold over 200 copies of the clip with a little noise: processors round differently, and a limit on the
    # edge fails at random)
    assert err[blur > 0][0] < 4, err[blur > 0][:5]  # the start of the turn is still followed


def test_surface_through_zoom(clips):
    frames, truth = clips["zoom"]
    err, q, _ = _surface_errors(frames, truth)
    assert err.mean() < 0.8 and err.max() < 3.0, (err.mean(), err.max())
    assert not np.any((err > SLIP_PX) & (q >= 0.5))


def test_surface_from_a_late_reference_frame_spills_to_disk_identically(clips, monkeypatch):
    frames, truth = clips["cover"]
    ref = len(frames) - 10
    a, _, ra = _surface_errors(frames, truth, ref)
    monkeypatch.setattr(vision, "KEEP_RAM", 3 * W * H)  # only 3 frames in memory, the rest in a temp file
    b, _, rb = _surface_errors(frames, truth, ref)
    assert ra["corners"] == rb["corners"] and ra["quality"] == rb["quality"]
    assert a.mean() < 0.8


def test_frame_stack_spills_and_reads_back():
    st = vision._FrameStack(budget=2 * 6)
    fr = [np.full((2, 3), i, np.uint8) for i in range(5)]
    for f in fr:
        st.append(f)
    assert len(st) == 5 and st.file is not None and len(st.mem) == 2
    assert all((st[i] == fr[i]).all() for i in range(5)) and (st[-1] == 4).all()
    st.close()
    assert st.file is None


def _point_errors(frames, truth, corners):
    T = np.float64(truth["poster"]).reshape(-1, 4, 2)
    res = vision.track_points(iter(frames), [T[0, j].tolist() for j in corners], 0)
    errs = [np.linalg.norm((np.float64(p) - T[:, j]) * [W / 100, H / 100], axis=1) for p, j in zip(res["paths"], corners)]
    return np.max(errs, 0), res


def test_points_on_poster_corners_survive_someone_walking_past(clips):
    frames, truth = clips["cover"]
    # the bottom corners are the ones the hero walks over (his edge used to drag the point off with him)
    err, res = _point_errors(frames, truth, (0, 2))
    assert np.percentile(err, 95) < 2.5 and err.max() < 6, (np.percentile(err, 95), err.max())
    err, _ = _point_errors(frames, truth, (3,))
    assert np.percentile(err, 95) < 2.5 and err.max() < 6, (np.percentile(err, 95), err.max())
    assert len(res["motion"]["x_pct"]) == len(frames)


def test_points_through_zoom(clips):
    frames, truth = clips["zoom"]
    # (not the right-hand corners: the clip ends with the hero standing on them - a point covered till the end can
    # be dragged by a look-alike edge, a known limit)
    err, _ = _point_errors(frames, truth, (0, 3))
    assert err.mean() < 1.5 and err.max() < 4, (err.mean(), err.max())
