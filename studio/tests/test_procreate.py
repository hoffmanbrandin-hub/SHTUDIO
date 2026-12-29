"""Clipping masks, motion blur, flipbooks (Animation Assist), parenting, camera moves, Liquify, ColorDrop and the
finished-video export. Engine checks render real frames in Chrome (Playwright); skipped without it."""
import shutil

import numpy as np
import pytest

import renderer
import scene

pytest.importorskip("playwright.sync_api")
from test_engine import browser, frames  # noqa: E402,F401  (fixtures)

W, H = 200, 100


def rect(id_, x0, y0, x1, y1, **kw):
    pts = [[x0, y0, None, None], [x1, y0, None, None], [x1, y1, None, None], [x0, y1, None, None], [x0, y0, None, None]]
    return {"type": "stroke", "id": id_, "crisp": True, "closed": True, "fill": "#ffffff", "noline": True, "width_pct": 0.5,
            "points": pts, "anchor": [(x0 + x1) / 2, (y0 + y1) / 2], **kw}


def test_clipping_mask(frames):
    base = rect("b", 0, 0, 50, 100)
    top = rect("t", 0, 40, 100, 60, clip={"feather_pct": 0, "invert": False})
    a = frames({"width": W, "height": H, "layers": [base, top]})(1.0)
    assert a[50, 50] == 255 and a[10, 150] == 0, "the base shows; the clipped bar only where the base is"
    inv = frames({"width": W, "height": H, "layers": [{**base, "visible": False}, {**top, "clip": {"invert": True}}]})(1.0)
    assert inv[50, 150] == 255 and inv[50, 50] == 0 and inv[10, 50] == 0, "inverted, hidden base = a cut-out mask"
    soft = frames({"width": W, "height": H, "layers": [{**base, "visible": False}, {**top, "clip": {"feather_pct": 4}}]})(1.0)
    assert 20 < soft[50, 100] < 235, "soft edge: partly there at the boundary"


def test_motion_blur_smears_only_while_moving(frames):
    keys = {"x": [[0, 20, "linear"], [0.5, 80, "linear"]]}
    sharp = frames({"width": W, "height": H, "layers": [rect("r", 15, 30, 25, 70, keys=keys)]})
    blur = frames({"width": W, "height": H, "layers": [rect("r", 15, 30, 25, 70, keys=keys, mblur={"shutter": 1})]})
    part = lambda a: int(((a > 10) & (a < 245)).sum())
    assert part(blur(0.25)) > part(sharp(0.25)) + 200, "partly-covered pixels along the movement"
    assert part(blur(1.0)) == part(sharp(1.0)), "still: no blur"


def test_flipbook_frames_hold_and_loop(frames):
    def fr(t, x0):
        return {"t": t, "strokes": [{"points": rect("", x0, 20, x0 + 20, 80)["points"], "color": "#ffffff", "width_pct": 0.5,
                                      "crisp": True, "closed": True, "fill": "#ffffff"}]}
    flip = {"type": "flip", "id": "f", "anchor": [50, 50], "hold": 3, "frames": [fr(0.2, 5), fr(0.3, 70)],
            "draw": {"start": 0.2, "end": 0.2, "ease": "linear", "mode": "fade"}}
    a = frames({"width": W, "height": H, "layers": [flip]})
    assert a(0.1).max() == 0, "nothing before the first drawing"
    assert a(0.25)[50, 30] == 255 and a(0.25)[50, 160] == 0
    assert a(0.35)[50, 160] == 255 and a(0.35)[50, 30] == 0
    assert a(2.0)[50, 160] == 255, "the last drawing stays"
    lp = frames({"width": W, "height": H, "layers": [{**flip, "loop": True}]})
    assert lp(0.42)[50, 30] == 255, "loop: back to the first drawing after 0.3 + 3 frames"


def test_parent_carries_child(frames):
    parent = rect("p", 10, 10, 30, 30, keys={"x": [[0, 20, "linear"], [1, 60, "linear"]]})
    child = rect("c", 10, 60, 20, 80, parent="p", parent_m=[W / 100, 0, 0, 0, H / 100, 0])
    a = frames({"width": W, "height": H, "layers": [parent, child]})
    xs = lambda img: np.nonzero(img[70])[0]  # row y=70% (the child)
    c0, c1 = xs(a(0.0)), xs(a(1.0))
    assert len(c0) and len(c1) and c1.min() - c0.min() == pytest.approx(80, abs=2), "moved with the parent (40% of 200)"


def test_camera_moves_in_renders(frames):
    sc = {"width": W, "height": H, "layers": [rect("r", 40, 40, 60, 60)],
          "cam_fx": {"x": [[0, 0, "linear"], [1, 20, "linear"]]}}
    a = frames(sc)
    assert a(0.0)[50, 100] == 255 and a(1.0)[50, 100] == 0 and a(1.0)[50, 140] == 255, "shifted 20% right"


def test_clean_keeps_new_layer_data(tmp_path):
    sc = scene.clean({"layers": [
        {"type": "flip", "hold": 99, "loop": True, "frames": [
            {"t": 0.5, "strokes": [{"points": [[1, 2], [3, 4]], "color": "#ff0000", "width_pct": 1}]},
            {"t": 0.1, "strokes": [{"points": [[1, 2]]}]},  # one point: dropped (and so is its empty frame)
            {"t": 0.5, "strokes": [{"points": [[5, 6], [7, 8]], "fill": "#00ff00", "closed": True}]}]},
        {"type": "stroke", "points": [[0, 0], [1, 1]], "clip": {"feather_pct": 50, "invert": True}, "mblur": {"shutter": 9},
         "parent": "abc!", "parent_m": [1, 0, 0, 0, 1, 0]},
        {"type": "stroke", "points": [[0, 0], [1, 1]], "parent": "x", "parent_m": [1, 2]}],
        "cam_fx": {"scale": [[0, 1], [0.5, 99, "out"]], "junk": [[0, 1]]}}, tmp_path)
    f, s, bad = sc["layers"]
    assert f["hold"] == 12 and f["loop"] is True and len(f["frames"]) == 1 and len(f["frames"][0]["strokes"]) == 2
    assert f["frames"][0]["strokes"][1]["fill"] == "#00ff00"
    assert s["clip"] == {"feather_pct": 10, "invert": True} and s["mblur"]["shutter"] == 2 and s["parent"] == "abc"
    assert "parent" not in bad
    assert sc["cam_fx"] == {"scale": [[0, 1, "linear"], [0.5, 10, "out"]]}
    assert scene.auto_duration({"fps": 30, "layers": [f]}) == pytest.approx(0.5 + 12 / 30 + 0.5, abs=1e-3)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_finished_video_encodes(tmp_path):
    sc = {"width": 64, "height": 32, "fps": 10, "duration": 1, "layers": []}
    out = renderer.export_outputs(tmp_path, "shot", ["final"], 0)
    sid, sess = renderer.begin(tmp_path, sc, out)
    assert sess.t0 == 0 and sess.n == 10
    sess.write(np.full((10, 32, 64, 4), 200, np.uint8).tobytes())
    sess.end()
    assert out["final"].name == "shot (final).mp4" and out["final"].stat().st_size > 0


def test_tilt_and_surfaces_render_in_perspective(frames):
    sq = rect("q", 30, 20, 70, 80, rest={"ty": 50})
    a = frames({"width": W, "height": H, "layers": [sq]})(1.0)
    cols = np.nonzero((a > 128).any(axis=0))[0]
    assert len(cols) > 10, "drawn"
    hl = int((a[:, cols[0] + 2] > 128).sum())  # height near its left edge
    hr = int((a[:, cols[-1] - 2] > 128).sum())  # and near its right edge
    assert abs(hl - hr) > 6, (hl, hr)  # one side nearer the camera = taller (perspective)
    # a surface tracker that slides right by 20% and shrinks its right side (perspective) over 1 s
    n = 31
    corners = [[20, 20], [60, 20], [60, 80], [20, 80]]
    plane = []
    for i in range(n):
        f = i / (n - 1)
        plane.append([20 + 20 * f, 20, 60 + 20 * f, 20 + 10 * f, 60 + 20 * f, 80 - 10 * f, 20 + 20 * f, 80])
    k = {"id": "s1", "name": "Surface 1", "mode": "surface", "corners": corners, "ref": 0, "start": 0, "end": 1,
         "plane": plane, "box": [20, 20, 60, 80]}
    pinned = rect("p", 20, 20, 60, 80, follow="s1", follow_ref=0)
    b = frames({"width": W, "height": H, "fps": 30, "layers": [pinned], "tracks": [k]})
    at0, at1 = b(0.0), b(1.0)
    assert at0[50, 50] == 255 and at0[50, 145] == 0
    assert at1[50, 45] == 0 and at1[50, 150] == 255, "moved right with the surface"
    hl, hr = len(np.nonzero(at1[:, 85] > 128)[0]), len(np.nonzero(at1[:, 155] > 128)[0])
    assert hr < hl - 10, (hl, hr)  # its right side got shorter with the surface (perspective, not a slide)
