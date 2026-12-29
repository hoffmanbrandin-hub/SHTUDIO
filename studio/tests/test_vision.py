"""Point tracking, picture -> shapes, background removal, assets (vision.py + scene.py), on synthetic pictures."""
import math

import cv2
import numpy as np
import pytest

import scene
import vision


def _scene_frames(n=40, w=640, h=360, move=(3.0, 1.5), spin=0.0, zoom=0.0):
    """A textured background moving / turning / zooming like a handheld camera, frame by frame (grey)."""
    rng = np.random.default_rng(1)
    big = cv2.GaussianBlur((rng.random((h * 2, w * 2)) * 255).astype(np.uint8), (0, 0), 2.0)
    cv2.circle(big, (w, h), 40, 255, -1)
    cv2.rectangle(big, (w + 120, h - 30), (w + 180, h + 30), 0, -1)
    out = []
    for i in range(n):
        M = cv2.getRotationMatrix2D((w, h), spin * i, 1 + zoom * i)
        M[0, 2] += -w / 2 + move[0] * i
        M[1, 2] += -h / 2 + move[1] * i
        out.append(cv2.warpAffine(big, M, (w, h), borderMode=cv2.BORDER_REFLECT))
    return out, (w, h)


def _where(frames_wh, i, x, y, move, spin=0.0, zoom=0.0):
    """Where a point of frame 0 (px) is in frame i of _scene_frames."""
    (w, h) = frames_wh
    cx, cy = w / 2, h / 2  # the big picture's centre, in frame 0
    a, s = math.radians(-spin * i), 1 + zoom * i
    dx, dy = x - cx, y - cy
    return cx + s * (dx * math.cos(a) - dy * math.sin(a)) + move[0] * i, cy + s * (dx * math.sin(a) + dy * math.cos(a)) + move[1] * i


def test_one_point_follows_position_both_ways():
    fr, wh = _scene_frames(move=(4, 2))
    res = vision.track_points(fr, [[50, 50]], ref=10)
    p = res["paths"][0]
    for i in (0, 10, 39):
        ex, ey = _where(wh, i - 10, 320, 180, (4, 2))
        assert p[i][0] / 100 * 640 == pytest.approx(ex, abs=1.5) and p[i][1] / 100 * 360 == pytest.approx(ey, abs=1.5), i
    m = res["motion"]
    assert m["zoom_pct"][5] == 100 and m["rot_deg"][5] == 0, "one point: position only"
    assert m["x_pct"][0] == pytest.approx(0, abs=1e-6) and m["x_pct"][39] == pytest.approx(4 * 39 / 640 * 100, abs=0.4)
    assert res["lost"] == [0]


def test_two_points_get_rotation_and_scale():
    fr, wh = _scene_frames(n=30, move=(0, 0), spin=0.5, zoom=0.004)
    res = vision.track_points(fr, [[40, 50], [62, 50]], ref=0)
    m = res["motion"]
    assert m["rot_deg"][29] == pytest.approx(-0.5 * 29, abs=1.0)
    assert m["zoom_pct"][29] == pytest.approx((1 + 0.004 * 29) * 100, abs=1.5)


def test_a_covered_point_holds_then_recovers():
    fr, _ = _scene_frames(n=30, move=(2, 0))
    for i in range(12, 16):
        cv2.rectangle(fr[i], (0, 0), (640, 360), 128, -1)  # the shot goes flat grey for 4 frames
    res = vision.track_points(fr, [[50, 50]], ref=0)
    assert 1 <= res["lost"][0] <= 6, res["lost"]
    assert res["paths"][0][29][0] / 100 * 640 == pytest.approx(320 + 2 * 29, abs=3), "found again afterwards"


def test_vectorize_two_colours_and_a_hole(tmp_path):
    im = np.zeros((200, 200, 4), np.uint8)
    cv2.circle(im, (100, 100), 80, (0, 0, 255, 255), -1)  # red disc
    cv2.circle(im, (100, 100), 30, (0, 0, 0, 0), -1)  # with a see-through hole
    cv2.rectangle(im, (10, 10), (40, 40), (255, 0, 0, 255), -1)  # blue square
    f = tmp_path / "p.png"
    cv2.imwrite(str(f), im)
    shapes = vision.vectorize(f, colours=2)
    cols = {s["color"] for s in shapes}
    assert cols == {"#ff0000", "#0000ff"} or len(cols) == 2, cols
    disc = next(s for s in shapes if s["color"].startswith("#f") or s["color"].startswith("#e"))
    pts = np.float32(disc["points"]) * 200
    mask = np.zeros((200, 200), np.uint8)
    cv2.fillPoly(mask, [pts.astype(np.int32)], 255)
    assert mask[100, 100] == 0 and mask[100, 40] == 255, "the hole stays open, the ring is filled"
    assert shapes[0]["color"] == disc["color"], "biggest shape first"


def test_remove_background_modes(tmp_path):
    im = np.full((120, 120, 3), 255, np.uint8)
    cv2.circle(im, (60, 60), 40, (40, 40, 200), -1)
    cv2.circle(im, (60, 60), 10, (255, 255, 255), -1)  # white inside the subject: kept in auto mode
    f = tmp_path / "w.png"
    cv2.imwrite(str(f), im)
    out = vision.remove_background(f, tmp_path / "o.png", "auto", soft=0)
    a = cv2.imread(str(out), cv2.IMREAD_UNCHANGED)[..., 3]
    assert a[5, 5] == 0 and a[60, 30] == 255 and a[60, 60] == 255
    out = vision.remove_background(f, tmp_path / "o2.png", "colour", "#ffffff", soft=0)
    a = cv2.imread(str(out), cv2.IMREAD_UNCHANGED)[..., 3]
    assert a[60, 60] == 0 and a[60, 30] == 255, "colour mode: every white pixel goes"
    g = np.full((100, 100, 3), (0, 220, 0), np.uint8)
    cv2.rectangle(g, (30, 30), (70, 70), (200, 100, 50), -1)
    cv2.imwrite(str(tmp_path / "g.png"), g)
    out = vision.remove_background(tmp_path / "g.png", tmp_path / "g2.png", "green", soft=0)
    a = cv2.imread(str(out), cv2.IMREAD_UNCHANGED)
    assert a[5, 5, 3] == 0 and a[50, 50, 3] == 255
    cv2.imwrite(str(tmp_path / "all.png"), np.full((50, 50, 3), (0, 220, 0), np.uint8))
    with pytest.raises(ValueError):  # nothing would be left
        vision.remove_background(tmp_path / "all.png", tmp_path / "g3.png", "colour", "#00dc00")


def test_assets_save_and_insert(tmp_path):
    lib, g1, g2 = tmp_path / "lib", tmp_path / "a", tmp_path / "b"
    for d in (lib, g1 / "scene_assets", g2):
        d.mkdir(parents=True)
    cv2.imwrite(str(g1 / "scene_assets" / "map.png"), np.zeros((10, 10, 4), np.uint8))
    layers = [{"type": "image", "id": "m", "src": "scene_assets/map.png", "draw": {"start": 5, "end": 5.5}},
              {"type": "stroke", "id": "c", "points": [[1, 1], [2, 2]], "draw": {"start": 6, "end": 6.5},
               "keys": {"scale": [[6.5, 1], [7, 1.2]]}, "follow": "camera"}]
    mine = lambda ls: [a for a in ls if not a.get("builtin")]  # noqa: E731  (the callout pack is listed too)
    saved = scene.save_asset(lib, g1, "Map ping", layers)
    assert mine(saved) == [{"name": "Map ping", "layers": 2, "length": 2.0}]
    assert [a["name"] for a in saved].count("Map ping") == 1, "yours hides the built-in of the same name"
    got = scene.load_asset(lib, g2, "Map ping", at=10)
    assert got[0]["draw"]["start"] == 10 and got[1]["draw"]["start"] == 11 and got[1]["keys"]["scale"][1][0] == 12
    assert (g2 / "scene_assets" / "map.png").is_file() and got[0]["src"] == "scene_assets/map.png"
    assert not got[1].get("follow"), "doesn't keep what it followed in the old scene"
    left = scene.delete_asset(lib, "Map ping")
    assert mine(left) == [] and any(a["name"] == "Map ping" and a.get("builtin") for a in left)


def test_point_tracks_saved_with_their_points(tmp_path):
    sc = scene.clean({"layers": [], "tracks": [{"id": "t1", "start": 1, "end": 3, "points": [[10, 20], [30, 40]],
                                                "ref": 9, "feature_pct": 99, "owner": "lay!er"}]}, tmp_path)
    k = sc["tracks"][0]
    assert k["points"] == [[10, 20], [30, 40]] and k["ref"] == 3 and k["feature_pct"] == 15 and k["owner"] == "layer"


def _wall_shot(n=60, occlude=True, dim=True):
    """A textured wall filmed by a moving camera: real perspective change (the far side shrinks as the camera
    turns ~15°), sliding and zooming. Halfway, the light dims 30%; later something passes in front of a quarter
    of the wall. Returns grey 960x540 frames and the true homography world -> frame for each."""
    rng = np.random.default_rng(7)
    world = cv2.GaussianBlur((rng.random((900, 1600)) * 255).astype(np.uint8), (0, 0), 2.5)
    for k in range(40):  # some bigger shapes (posters, bricks) like a real wall
        x, y = rng.integers(0, 1500), rng.integers(0, 820)
        cv2.rectangle(world, (int(x), int(y)), (int(x + rng.integers(20, 120)), int(y + rng.integers(20, 80))), int(rng.integers(0, 255)), -1)
    src = np.float32([[0, 0], [1600, 0], [1600, 900], [0, 900]])
    frames, Hs = [], []
    for i in range(n):
        a = i / (n - 1)
        squeeze = 60 * a  # the right side recedes (camera turning)
        dst = np.float32([[-200 + 120 * a, -100 + 20 * a], [1100 - 80 * a, -100 + squeeze],
                          [1100 - 80 * a, 640 - squeeze], [-200 + 120 * a, 640 - 15 * a]])
        H = cv2.getPerspectiveTransform(src, dst)
        f = cv2.warpPerspective(world, H, (960, 540), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        if dim and i >= n // 2:
            f = (f * 0.7).astype(np.uint8)
        if occlude and 35 <= i < 45:
            cv2.rectangle(f, (300 + (i - 35) * 25, 150), (420 + (i - 35) * 25, 420), 30, -1)  # someone walks past
        frames.append(f)
        Hs.append(H.astype(np.float64))
    return frames, Hs


def test_surface_tracking_is_sub_pixel_through_perspective_light_and_occlusion():
    fr, Hs = _wall_shot()
    ref = 20
    C_ref = np.float64([[250, 120], [720, 140], [700, 430], [270, 410]])  # a patch of wall, in frame `ref` (px)
    res = vision.track_surface(fr, (C_ref / [9.6, 5.4]).tolist(), ref)
    W = np.linalg.inv(Hs[ref])
    errs = []
    for i, c in enumerate(res["corners"]):
        truth = vision._apply_h(Hs[i] @ W, C_ref)
        got = np.float64(c).reshape(4, 2) * [9.6, 5.4]
        errs.append(np.abs(got - truth).max())
    assert max(errs) < 0.2, (round(max(errs), 3), int(np.argmax(errs)))  # within a fifth of a pixel, every frame
    assert np.mean(errs) < 0.05, np.mean(errs)
    assert res["lost"] == 0 and min(res["quality"]) > 0.5


def test_surface_correction_is_followed_exactly():
    fr, Hs = _wall_shot(n=30, occlude=False, dim=False)
    C = [[30, 30], [70, 30], [70, 70], [30, 70]]
    fix = [[31, 31], [71, 30], [70, 71], [29, 70]]
    res = vision.track_surface(fr, C, 0, anchors={15: fix})
    assert res["corners"][15] == pytest.approx(sum(fix, []), abs=1e-3)
