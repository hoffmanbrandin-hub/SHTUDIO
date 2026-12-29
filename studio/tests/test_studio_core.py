"""The keyframe maths in web/studio-core.mjs (the browser engine: preview AND render) and in scene.py (used by the
CapCut export and the font builder) must agree. Runs the JavaScript with Node and compares number for number."""
import json
import shutil
import subprocess

import pytest

import scene
from conftest import ROOT

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="Node.js not installed")

TIMES = [i / 20 for i in range(-2, 23)]  # a little before 0 and after 1, to check clamping too
KEYS = [[0.2, 10, "linear"], [0.5, -4, "back"], [0.9, 30, "bounce"], [1.3, 0, "elastic"], [1.6, 5, "hold"], [2.0, 8, "inout"]]
LAYER = {"anchor": [30, 60], "keys": {"x": KEYS, "scale": [[0, 0.5, "linear"], [1, 2, "out"]], "kx": [[0, 0, "linear"], [1, 30, "out"]]},
         "rest": {"rot": 20, "opacity": 0.4, "sx": 1.5, "sy": 0.7, "ky": -12}}
CAM = {"zoom_pct": [100, 112.5], "rot_deg": [0, 3], "x_pct": [0, -4], "y_pct": [0, 2.5]}


def run_js(code):
    script = f"import * as C from {json.dumps((ROOT / 'web' / 'studio-core.mjs').as_uri())};\n{code}"
    out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30, check=True)
    return json.loads(out.stdout)


def test_eases_match():
    js = run_js(f"console.log(JSON.stringify(Object.keys(C.EASES).map(n => [n, {TIMES}.map(t => C.ease(n, t))])))")
    assert sorted(n for n, _ in js) == sorted(scene.EASES), "same ease names on both sides"
    for name, vals in js:
        assert vals == pytest.approx([scene.ease(name, t) for t in TIMES], abs=1e-9), name


def test_keyframes_and_layer_state_match():
    ts = [t * 2.2 for t in TIMES]
    js = run_js(f"const L = {json.dumps(LAYER)}; console.log(JSON.stringify({{"
                f"v: {ts}.map(t => C.valueAt({json.dumps(KEYS)}, t, 7)), st: {ts}.map(t => C.state(L, t))}}))")
    assert js["v"] == pytest.approx([scene.value_at(KEYS, t, 7) for t in ts], abs=1e-9)
    for t, st in zip(ts, js["st"]):
        py = scene.layer_state(LAYER, t)
        assert {k: st[k] for k in py} == pytest.approx(py, abs=1e-9), t


def test_transform_and_camera_match():
    import drawon
    st = scene.layer_state(LAYER, 0.7)
    pts = [[0, 0], [30, 60], [95, 12]]
    js = run_js(f"const f = C.transformFn({json.dumps(LAYER)}, {json.dumps(st)}, 1920, 1080);"
                f"console.log(JSON.stringify({{p: {pts}.map(([x, y]) => f(x, y)), m: C.camMat({json.dumps(CAM)}, 1, 1920, 1080)}}))")
    f = scene.transform_fn(LAYER, st, 1920, 1080)
    flat = lambda xys: [v for xy in xys for v in xy]  # noqa: E731
    assert flat(js["p"]) == pytest.approx(flat(f(x, y) for x, y in pts), abs=1e-6)
    M = drawon.cam_mat(CAM, 1, 1920, 1080)
    assert js["m"] == pytest.approx([M[0, 0], M[0, 1], M[0, 2], M[1, 0], M[1, 1], M[1, 2]], abs=1e-9)


def test_auto_length_matches():
    scenes = [
        {"layers": []},
        {"layers": [{"draw": {"start": 1, "end": 2.5}, "keys": {"x": [[0, 1], [3.25, 5]]}}]},
        {"layers": [{"draw": {"start": 0, "end": 0, "mode": "measured"}, "points": [[0, 0, None, 0.4], [1, 1, None, 7.123]]}]},
        {"layers": [{"keys": {"scale": [[300, 1]]}}]},
        {"layers": [{"draw": {"start": 0, "end": 1}, "out": 4.33}]},  # held until its end point
    ]
    js = run_js(f"console.log(JSON.stringify({json.dumps(scenes)}.map(C.autoDuration)))")
    assert js == [scene.auto_duration(s) for s in scenes] == [1.0, 3.75, 7.623, 120, 4.33]


def test_track_matrix_matches():
    tr = {"start": 0.5, "motion": {"zoom_pct": [100, 104, 108], "rot_deg": [0, 2, 4], "x_pct": [0, 1.5, 3], "y_pct": [0, -1, -2]}}
    ts = [0, 0.4, 0.5, 0.75, 1.0, 1.5, 9]
    js = run_js(f"const tr = {json.dumps(tr)}; console.log(JSON.stringify({ts}.map(t => C.trackMat(tr, t, 4, 1920, 1080))))")
    import drawon
    for t, m in zip(ts, js):  # before its start: none; after its end: held at the end
        py = drawon.cam_mat(tr["motion"], max(0, round(t * 4) - round(tr["start"] * 4)), 1920, 1080)
        assert m == pytest.approx([py[0, 0], py[0, 1], py[0, 2], py[1, 0], py[1, 1], py[1, 2]], abs=1e-9), t


def test_skew_stretch_geometry():
    """Stretch scales one axis; skew slants: a point straight above the anchor moves sideways by tan(kx)·height."""
    import math
    base = {"anchor": [50, 50], "keys": {}, "rest": {}}
    st = dict(scene.layer_state(base, 0), sx=2.0)
    assert scene.transform_fn(base, st, 100, 100)(60, 50) == pytest.approx((70, 50))  # 10 px right -> 20 px
    assert scene.transform_fn(base, st, 100, 100)(50, 60) == pytest.approx((50, 60))  # height unchanged
    st = dict(scene.layer_state(base, 0), kx=30.0)
    x, y = scene.transform_fn(base, st, 100, 100)(50, 40)  # 10 px above the anchor
    assert y == pytest.approx(40) and x == pytest.approx(50 - 10 * math.tan(math.radians(30)))


def test_dashes_and_dots_cover_the_line():
    import math
    pts = [[math.cos(i / 30) * 300 + i, math.sin(i / 17) * 200] for i in range(400)]
    js = run_js(f"const p = {json.dumps(pts)}; const c = C.cumlen(p); const runs = C.dashRuns(p, c, 12, 8);"
                "console.log(JSON.stringify({total: c.at(-1), lens: runs.map(r => C.cumlen(r).at(-1)),"
                "dots: C.pointsAt(p, c, [0, c.at(-1)]), first: p[0], last: p.at(-1)}))")
    assert len(js["lens"]) == math.ceil(js["total"] / 20.0)
    for k, n in enumerate(js["lens"]):  # each dash starts at k*20 along the line and is 12 long (the last may be cut)
        assert n == pytest.approx(min(12.0, js["total"] - k * 20), abs=1e-6)
    assert js["dots"][0] == pytest.approx(js["first"]) and js["dots"][1] == pytest.approx(js["last"])


def test_custom_curve_ease_matches():
    names = ["cb:0.34,1.56,0.64,1", "cb:0.25,0.1,0.25,1", "cb:0,0,1,1", "cb:2,9,-1,0", "cb:bad", "out"]
    ts = [0, 0.1, 0.37, 0.5, 0.82, 1]
    js = run_js(f"console.log(JSON.stringify({json.dumps(names)}.map(n => {json.dumps(ts)}.map(t => C.ease(n, t)))))")
    py = [[scene.ease(n, t) for t in ts] for n in names]
    for a, b in zip(js, py):
        assert all(abs(x - y) < 1e-9 for x, y in zip(a, b))
    assert py[0][3] > 1.0  # overshoot past the target
    assert abs(py[2][3] - 0.5) < 1e-6  # the straight curve is linear
    assert scene.ease_name("cb:0.340,1.56,0.64,1.0") == "cb:0.34,1.56,0.64,1"
    assert scene.ease_name("cb:x") == "linear" and scene.ease_name("back") == "back"
