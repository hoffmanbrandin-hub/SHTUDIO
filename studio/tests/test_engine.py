"""The drawing engine (web/studio.js, in Chrome): what the preview shows is exactly what a render encodes, so these
check rendered frames from the real page. Needs Playwright + Chromium (skipped without them)."""
import json
import urllib.parse

import numpy as np
import pytest

from conftest import post

pw = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def browser():
    with pw.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:  # noqa: BLE001
            pytest.skip(f"no Chromium for Playwright: {exc}")
        yield b
        b.close()


@pytest.fixture
def frames(server, browser, tmp_path):
    """frames(scene, files={name: bytes}) -> alpha(t): the alpha channel of the rendered frame at t (H x W)."""
    pages = []

    def make(sc, files=None):
        _, r = post(server, "/api/new_scene", {"name": f"T{len(pages)}", "width": sc["width"], "height": sc["height"]})
        g = tmp_path / "lib" / r["folder"] / "grabs" / r["grab"]
        for name, data in (files or {}).items():
            (g / name).parent.mkdir(parents=True, exist_ok=True)
            (g / name).write_bytes(data)
        code, res = post(server, "/api/scene", {**r, "action": "save", "scene": {"fps": 30, "duration": 3, **sc}})
        assert code == 200, res
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        q = urllib.parse.urlencode({"folder": r["folder"], "grab": r["grab"]})
        page.goto(f"{server}/static/studio.html?{q}")
        page.wait_for_function("window.studioTest && window.studioTest.ready()")
        pages.append((page, errors))

        def alpha(t):
            a = page.evaluate(f"window.studioTest.alpha({json.dumps(t)})")
            assert not errors, errors
            return np.array(a, np.uint8).reshape(sc["height"], sc["width"])
        return alpha
    yield make
    for page, _ in pages:
        page.close()


def _png(w, h):
    import cv2
    return cv2.imencode(".png", np.full((h, w, 4), 255, np.uint8))[1].tobytes()


LINE = {"type": "stroke", "points": [[10, 50, None, None], [90, 50, None, None]], "color": "#ffffff", "width_pct": 2}


def test_stroke_draws_on_progressively(frames):
    alpha = frames({"width": 320, "height": 180, "layers": [
        {**LINE, "id": "a", "draw": {"start": 0.5, "end": 1.5, "ease": "linear"}}]})
    ink = [int((alpha(t) > 0).sum()) for t in (0.4, 0.75, 1.0, 1.25, 1.6)]
    assert ink[0] == 0 and all(b > a for a, b in zip(ink, ink[1:-1])) and ink[-1] >= ink[-2]


@pytest.mark.parametrize("dash", ["dashed", "dotted"])
def test_dash_styles_leave_gaps(frames, dash):
    alpha = frames({"width": 320, "height": 180, "layers": [{**LINE, "id": "a", "dash": dash}]})
    row = alpha(1.0)[90, 40:280]
    assert (row > 0).any() and (row == 0).any(), "ink with gaps"


def test_image_keyframed_opacity_and_fade_in(frames):
    alpha = frames({"width": 320, "height": 180, "layers": [
        {"type": "image", "id": "c", "src": "card.png", "w_pct": 20, "anchor": [30, 50],
         "keys": {"opacity": [[0.5, 0.0, "linear"], [1.0, 1.0, "linear"]]}},
        {"type": "image", "id": "d", "src": "card.png", "w_pct": 20, "anchor": [70, 50],
         "draw": {"start": 1.0, "end": 2.0, "ease": "linear", "mode": "fade"}}]}, {"card.png": _png(40, 20)})
    a = [alpha(t) for t in (0.25, 0.75, 1.5, 2.5)]
    assert a[0][90, 96] == 0 and 0 < a[1][90, 96] < 255 and a[2][90, 96] == 255
    assert a[0][90, 224] == 0 and 0 < a[2][90, 224] < 255 and a[3][90, 224] == 255, "hidden before it appears, then fades in"


def test_matte_cuts_layers_below_only(frames):
    sq = [[40, 30, 0.5, None], [60, 30, 0.5, None], [60, 70, 0.5, None], [40, 70, 0.5, None]]
    bar = {"type": "stroke", "id": "bar", "points": [[10, 50, 0.5, None], [90, 50, 0.5, None]], "width_pct": 8}
    over = {"type": "stroke", "id": "top", "points": [[45, 40, 0.5, None], [55, 40, 0.5, None]], "width_pct": 3}
    alpha = frames({"width": 200, "height": 100, "layers": [bar, {"type": "stroke", "id": "m", "matte": True, "feather_pct": 0, "points": sq}, over]})
    a = alpha(1.0)
    assert a[50, 50] > 200 and a[50, 140] > 200  # bar outside the matte: there
    assert a[50, 100] == 0                       # bar inside the matte: cut out
    assert a[40, 100] > 200                      # the stroke ABOVE the matte: untouched
    off = frames({"width": 200, "height": 100, "layers": [bar, {"type": "stroke", "id": "m", "matte": True, "points": sq, "rest": {"opacity": 0}}, over]})
    assert off(1.0)[50, 100] > 200, "a faded-out matte cuts nothing"
    soft = frames({"width": 200, "height": 100, "layers": [bar, {"type": "stroke", "id": "m", "matte": True, "feather_pct": 3, "points": sq}, over]})
    assert 0 < soft(1.0)[50, 82] < 255, "soft edge: partly see-through near the edge"


def test_multiline_text_is_two_lines(frames):
    alpha = frames({"width": 320, "height": 180, "layers": [
        {"type": "text", "id": "t", "text": "BIG GUY\n9000 HP", "box_pct": [10, 10, 90, 90], "draw": {"start": 0, "end": 0.1}}]})
    rows = (alpha(1.0) > 128).any(axis=1)
    assert rows.sum() > 0 and [i for i in range(1, len(rows) - 1) if rows[i - 1] and not rows[i]], "two separate lines"


def test_layer_out_point(frames):
    alpha = frames({"width": 100, "height": 100, "layers": [{**LINE, "id": "a", "width_pct": 5, "out": 2.0}]})
    assert alpha(1.99)[50, 50] > 200 and alpha(2.0).max() == 0, "gone at its end"


def test_layers_follow_a_track(frames):
    tr = {"id": "t1", "name": "map", "box": [10, 10, 30, 30], "start": 1.0, "end": 2.0,
          "motion": {"zoom_pct": [100] * 31, "rot_deg": [0] * 31, "x_pct": [i * 20 / 30 for i in range(31)], "y_pct": [0] * 31}}
    alpha = frames({"width": 100, "height": 100, "tracks": [tr], "layers": [
        {"type": "stroke", "id": "a", "follow": "t1", "width_pct": 4, "points": [[20, 50, None, None], [30, 50, None, None]]}]})

    def x_of(t):
        return float(np.nonzero(alpha(t)[50] > 128)[0].mean())
    assert x_of(0.5) == pytest.approx(25, abs=1.5), "before the track starts: where it was drawn"
    assert x_of(2.0) == pytest.approx(45, abs=1.5), "at the track's end it has moved 20%"
    assert x_of(2.9) == pytest.approx(45, abs=1.5), "after its end: held"


def test_filters(frames):
    """Blur spreads the ink, a drop shadow adds an offset copy, pixelate (WebGL) makes blocks, line boil wobbles
    the line differently each redraw, and a keyframed setting animates."""
    def scene(*fx, keys=None):
        return {"width": 200, "height": 100, "layers": [{**LINE, "id": "a", "width_pct": 3, "filters": list(fx), "keys": keys or {}}]}
    sharp = frames(scene())(1.0)
    blur = frames(scene({"id": "b1", "type": "blur", "radius": 1}))(1.0)
    assert (blur > 0).sum() > (sharp > 0).sum() * 1.3 and blur[50].max() < 255
    shadow = frames(scene({"id": "s1", "type": "shadow", "x": 0, "y": 10, "blur": 0, "opacity": 1, "color": "#000000"}))(1.0)
    assert sharp[70, 100] == 0 and shadow[70, 100] > 200, "a copy 10% lower"
    big = scene({"id": "p1", "type": "pixelate", "size": 5})
    big["layers"][0]["width_pct"] = 12  # thicker than a block, so block centres land on it
    pix = frames(big)(1.0)
    ys = np.nonzero(pix[:, 100] > 0)[0]
    assert len(ys) and len(ys) % 10 == 0, "whole 10-px blocks"
    boil = frames(scene({"id": "w1", "type": "boil", "amount": 1, "fps": 10}))
    a, b, c = boil(1.0), boil(1.05), boil(1.1)
    assert (a != b).sum() == 0, "same redraw within 1/10 s"
    assert (a != c).sum() > 50, "the next redraw wobbles differently"
    anim = frames(scene({"id": "b2", "type": "blur", "radius": 0}, keys={"fx.b2.radius": [[0, 0, "linear"], [2, 2, "linear"]]}))
    assert (anim(0.0) > 0).sum() < (anim(2.0) > 0).sum(), "the keyframed radius grows"


def test_layer_styles(frames):
    """Stroke draws an outline around the shape (more ink, same middle); overlay recolours without changing the shape."""
    def scene(*fx):
        return {"width": 200, "height": 100, "layers": [{**LINE, "id": "a", "width_pct": 3, "filters": list(fx)}]}
    plain = frames(scene())(1.0)
    outline = frames(scene({"id": "o", "type": "stroke", "size": 2, "opacity": 1, "color": "#ff0000"}))(1.0)
    assert (outline > 128).sum() > (plain > 128).sum() * 1.5 and outline[50, 100] == 255
    over = frames(scene({"id": "c", "type": "overlay", "opacity": 1, "color": "#ff0000"}))(1.0)
    assert np.array_equal(over > 0, plain > 0)


def test_shapes_fill_and_arrows(frames):
    rect = {"type": "stroke", "id": "r", "crisp": True, "closed": True, "fill": "#ff0000", "width_pct": 1,
            "points": [[20, 20, None, None], [80, 20, None, None], [80, 80, None, None], [20, 80, None, None], [20, 20, None, None]],
            "draw": {"start": 0, "end": 1, "ease": "linear"}}
    a = frames({"width": 100, "height": 100, "layers": [rect]})
    assert a(0.5)[50, 50] == pytest.approx(128, abs=20), "the fill fades in as the outline draws"
    assert a(1.5)[50, 50] == 255 and a(1.5)[20, 50] == 255
    nol = frames({"width": 100, "height": 100, "layers": [{**rect, "noline": True, "draw": {"start": 0, "end": 0}}]})(1.0)
    assert nol[50, 50] == 255 and nol[19, 50] < 50, "fill only"
    line = {"type": "stroke", "id": "l", "crisp": True, "width_pct": 1, "points": [[10, 50, None, None], [90, 50, None, None]]}
    plain = frames({"width": 100, "height": 100, "layers": [line]})(1.0)
    arrow = frames({"width": 100, "height": 100, "layers": [{**line, "arrow": "end"}]})(1.0)
    assert (arrow[:, 82:90] > 128).sum() > (plain[:, 82:90] > 128).sum() * 1.5, "a head wider than the line at the tip"


def test_image_paint_on(frames):
    """Paint on (brush): the image is revealed stroke by stroke from the top, fully there at the end."""
    lay = {"type": "image", "id": "c", "src": "card.png", "w_pct": 60, "anchor": [50, 50],
           "draw": {"start": 0, "end": 1, "ease": "linear", "mode": "brush"}}
    a = frames({"width": 200, "height": 100, "layers": [lay]}, {"card.png": _png(120, 60)})
    ink = [int((a(t) > 128).sum()) for t in (0.0, 0.3, 0.6, 1.2)]
    assert ink[0] == 0 and ink[0] < ink[1] < ink[2] < ink[3]
    first = a(0.15)
    rows = np.nonzero((first > 128).any(axis=1))[0]
    assert rows.max() < 60, "starts painting at the top"


def _cutout_png(w, h):
    """A white disc on a transparent square (a sticker-style cut-out)."""
    import cv2
    im = np.zeros((h, w, 4), np.uint8)
    cv2.circle(im, (w // 2, h // 2), min(w, h) // 2 - 4, (255, 255, 255, 255), -1)
    cv2.rectangle(im, (w // 2 - 8, h // 2 - 8), (w // 2 + 8, h // 2 + 8), (0, 0, 0, 255), -1)  # an inner detail
    return cv2.imencode(".png", im)[1].tobytes()


def _reveal(frames, mode, png, **extra):
    lay = {"type": "image", "id": "c", "src": "cut.png", "w_pct": 60, "anchor": [50, 50],
           "draw": {"start": 0, "end": 1, "ease": "linear", "mode": mode, **extra}}
    return frames({"width": 200, "height": 200, "layers": [lay]}, {"cut.png": png})


def test_image_sketch_then_fill(frames):
    """Sketch: thin edge lines first (no solid fill), more of them over time, then the full picture."""
    a = _reveal(frames, "sketch", _cutout_png(120, 120))
    full = int((a(1.2) > 128).sum())
    early, mid = int((a(0.15) > 128).sum()), int((a(0.4) > 128).sum())
    assert 0 < early < mid < full * 0.5, (early, mid, full)
    assert a(0.6)[100, 75] < 50, "still only lines at 60%"
    assert a(0.4)[100, 75] < 50, "inside the disc is still empty while sketching"
    assert int((a(0.98) > 128).sum()) > full * 0.8 and a(1.2)[100, 75] == 255


def test_image_trace_outline(frames):
    """Trace: a line runs round the cut-out's edge (not across its transparent corners), then it fills in."""
    a = _reveal(frames, "trace", _cutout_png(120, 120), color="#ff0000")
    half = a(0.35)
    assert (half > 128).sum() > 0 and half[100, 100] == 0, "outline only, the middle still empty"
    assert half[45, 45] == 0, "the transparent corner is never inked"
    ring = a(0.69)
    ys, xs = np.nonzero(ring > 128)
    r = np.hypot(xs - 100, ys - 100)
    assert r.min() > 45, "the line hugs the disc's edge (radius ~56)"
    end = a(1.2)
    assert end[100, 75] == 255 and end[45, 45] == 0


def test_image_pop_in(frames):
    """Pop in: grows from nothing, overshoots past full size, settles at exactly full size."""
    a = _reveal(frames, "pop", _png(120, 120))
    size = [int((a(t) > 128).sum()) for t in (0.0, 0.15, 0.5, 0.95, 1.5)]
    assert size[0] == 0 and 0 < size[1] < size[2]
    assert size[2] > size[4] * 1.02, "overshoots"
    assert abs(size[3] - size[4]) < size[4] * 0.03 and size[4] == pytest.approx(120 * 120, rel=0.05)


def test_gif_layer(frames, tmp_path):
    import cv2

    def fr(w):
        im = np.zeros((40, 100, 4), np.uint8)
        im[:, :w] = 255
        return cv2.imencode(".png", im)[1].tobytes()
    lay = {"type": "image", "id": "g", "src": "scene_assets/anim/0001.png", "w_pct": 50, "anchor": [50, 50],
           "seq": {"dir": "scene_assets/anim", "n": 4, "fps": 4, "ext": "png", "loop": True},
           "draw": {"start": 1, "end": 1, "ease": "linear", "mode": "fade"}}
    files = {f"scene_assets/anim/{i + 1:04d}.png": fr(20 * (i + 1)) for i in range(4)}
    a = frames({"width": 200, "height": 80, "layers": [lay]}, files)
    ink = lambda t: int((a(t) > 128).sum())
    f1, f2, f3, f4 = ink(1.1), ink(1.3), ink(1.6), ink(1.8)
    assert f1 < f2 < f3 < f4, (f1, f2, f3, f4)
    assert ink(2.1) == f1, "loops back to frame 1"
    assert ink(0.5) == 0, "not before its start"
