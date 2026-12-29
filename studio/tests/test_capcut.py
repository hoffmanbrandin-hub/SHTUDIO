"""CapCut project writing: the files CapCut reads must stay consistent, or CapCut won't open the project."""
import json

import pytest

import capcut
import presets


def project_problems(proj):
    """Return a list of integrity problems in a written CapCut project (empty list = healthy)."""
    d = capcut.load(proj)
    ids = {m["id"] for v in d["materials"].values() if isinstance(v, list) for m in v if isinstance(m, dict) and "id" in m}
    problems = []
    for t in d["tracks"]:
        for s in t["segments"]:
            if s["material_id"] not in ids:
                problems.append(f"segment {s['id']} -> missing material")
            problems += [f"segment {s['id']} -> missing extra {r}" for r in s.get("extra_material_refs", []) if r not in ids]
    copies = {f.read_bytes() for f in capcut.content_files(proj)}
    if len(copies) != 1:
        problems.append("draft_content.json mirrors differ")
    meta = json.loads((proj / "draft_meta_info.json").read_text(encoding="utf-8"))
    if meta["draft_name"] != proj.name:
        problems.append("meta draft_name doesn't match folder")
    return problems


SRT = """1
00:00:00,500 --> 00:00:02,000
nobody is talking about this item

2
00:00:02,200 --> 00:00:03,000
watch this
"""


def test_parse_and_rechunk_srt():
    caps = capcut.parse_srt(SRT)
    assert caps == [(0.5, 2.0, "nobody is talking about this item"), (2.2, 3.0, "watch this")]
    pages = capcut.rechunk(caps, 3)
    assert [p[2] for p in pages] == ["nobody is talking", "about this item", "watch this"]
    assert abs(pages[0][0] - 0.5) < 1e-9 and abs(pages[1][1] - 2.0) < 1e-9  # timing split covers the original span


def test_caption_project_is_consistent(drafts):
    out, n = capcut.make_caption_project(drafts / "1122", SRT, dict(capcut.DEFAULT_STYLE), "caption test")
    assert n == 3
    assert project_problems(out) == []
    d = capcut.load(out)
    assert d["canvas_config"]["ratio"] == "9:16"  # empty seed -> shorts canvas
    assert (drafts / "1122" / "draft_content.json").read_bytes() != (out / "draft_content.json").read_bytes()


def test_seed_project_untouched(drafts):
    before = (drafts / "1122" / "draft_content.json").read_bytes()
    capcut.make_caption_project(drafts / "1122", SRT, dict(capcut.DEFAULT_STYLE), "x")
    assert (drafts / "1122" / "draft_content.json").read_bytes() == before


def test_video_and_image_layers_with_keyframes(drafts, tmp_path):
    out = capcut.copy_project(drafts / "1122", drafts / "layers", "layers")
    d = capcut.load(out)
    capcut.set_canvas(d, "16:9")
    vseg = presets.add_video(d, "C:/clips/shot.mp4", src_start=24.32, src_dur=2.9, media_dur=48.0)
    iseg = presets.add_image(d, "C:/clips/card.png", 0.5, 2.0, cx_pct=25, cy_pct=40, width_frac=0.1, img_w=200, img_h=100)
    pop = {"keys": {"scale": [[0, 0.3], [0.1, 1.15], [0.2, 1.0]], "alpha": [[0, 0.0], [0.1, 1.0]]}}
    presets.apply_preset(vseg, "video", pop)
    presets.apply_preset(iseg, "video", pop)
    capcut.save(out, d)
    assert project_problems(out) == []
    # video/photo keyframes count from the SOURCE start, not the timeline position
    kf = {k["property_type"]: k["keyframe_list"] for k in vseg["common_keyframes"]}
    assert kf["KFTypeScaleX"][0]["time_offset"] == 24_320_000
    assert kf["KFTypeScaleX"][1]["time_offset"] == 24_420_000
    # image placed where asked: x = (25-50)/50, y = (50-40)/50 (y points up in CapCut)
    assert iseg["clip"]["transform"] == {"x": -0.5, "y": 0.2}
    # 200px image fitted into 1920x1080 -> width 1920 at scale 1; 10% of canvas = scale 0.1
    assert abs(iseg["clip"]["scale"]["x"] - 0.1) < 1e-6


def test_text_keyframes_count_from_clip_start(drafts):
    out, _ = capcut.make_caption_project(drafts / "1122", SRT, dict(capcut.DEFAULT_STYLE, pop=False), "t")
    d = capcut.load(out)
    seg = d["tracks"][-1]["segments"][1]
    presets.apply_preset(seg, "text", {"keys": {"scale": [[0, 0.5], [0.2, 1.0]]}})
    times = [k["time_offset"] for k in seg["common_keyframes"][0]["keyframe_list"]]
    assert times == [0, 200_000]




def test_studio_scene_to_capcut(drafts, tmp_path):
    """Image layers become native image clips with keyframes; pen strokes become one transparent overlay track."""
    import cv2
    import numpy as np
    g = tmp_path / "Clip [abc]" / "grabs" / "1.00-2.00s"
    g.mkdir(parents=True)
    cv2.imwrite(str(g / "card.png"), np.full((50, 100, 4), 255, np.uint8))
    sc = {"width": 192, "height": 108, "fps": 10, "duration": 2.0, "layers": [
        {"id": "a", "name": "card", "type": "image", "src": "card.png", "w_pct": 10, "anchor": [25, 40],
         "keys": {"x": [[0.5, 25, "linear"], [1.5, 75, "back"]]}, "rest": {},
         "draw": {"start": 0.5, "end": 0.8, "ease": "out", "mode": "fade"}},
        {"id": "b", "name": "line", "type": "stroke", "points": [[10, 10, None, None], [90, 90, None, None]],
         "color": "#ff0000", "width_pct": 2, "keys": {}, "draw": {"start": 0, "end": 1, "ease": "out", "mode": "draw"}}]}
    import renderer
    native, baked = presets.capcut_split(sc)
    assert [L["id"] for L in native] == ["a"] and [L["id"] for L in baked] == ["b"]
    with pytest.raises(ValueError):  # the page has to draw the overlay first
        presets.scene_to_capcut(g, sc, name="studio test", seed=drafts / "1122", out_dir=drafts)
    presets.overlay_path(g).parent.mkdir(parents=True, exist_ok=True)
    _, sess = renderer.begin(g, sc, {"mov": presets.overlay_path(g)}, {"b"})
    sess.write(bytes(192 * 108 * 4 * sess.n))  # what the page would send
    sess.end()
    out, made = presets.scene_to_capcut(g, sc, name="studio test", seed=drafts / "1122", out_dir=drafts, overlay_t0=sess.t0)
    assert project_problems(out) == []
    assert (g / "scene" / "capcut" / "overlay-alpha.mov").exists()
    d = capcut.load(out)
    photo = [s for t in d["tracks"] for s in t["segments"] if s["target_timerange"]["start"] == 500_000]
    assert len(photo) == 1 and photo[0]["clip"]["transform"] == {"x": -0.5, "y": 0.2}
    kf = {k["property_type"]: k["keyframe_list"] for k in photo[0]["common_keyframes"]}
    xs = [k["values"][0] for k in kf["KFTypePositionX"]]
    assert xs[0] == -0.5 and abs(xs[-1] - 0.5) < 1e-6, "slides from 25% to 75% of the width"
    assert max(xs) > 0.5, "the 'pop' ease overshoots, so CapCut gets the extra in-between keys"
    alphas = [k["values"][0] for k in kf["KFTypeAlpha"]]
    assert alphas[0] == 0 and alphas[-1] == 1
    assert any("overlay" in m for m in made) and any("image: card" in m for m in made)

    out2, _ = presets.scene_to_capcut(g, sc, name="studio test", seed=drafts / "1122", out_dir=drafts, overlay_t0=sess.t0)
    assert out2.name == "studio test 2" and project_problems(out2) == [], "a second export never overwrites the first"




def test_capcut_follows_freeze_frames(drafts, tmp_path):
    """A shot with freeze frames: CapCut's main track is cut into footage runs with a still of the held frame in
    each freeze, so the drawn overlay stays on its footage (as in the Studio)."""
    import json
    import renderer
    import scene
    from test_shots import _video
    folder = tmp_path / "Run (my video)"
    g = folder / "grabs" / "studio"
    g.mkdir(parents=True)
    _video(folder / "run.mp4", secs=8, tone=False)
    (g / "grab.json").write_text(json.dumps({"video": "run.mp4", "start": 2.0, "end": 6.0, "fps": 30,
                                              "width": 320, "height": 180, "mode": "video"}))
    sc = scene.clean({"width": 320, "height": 180, "fps": 30, "duration": 6.5,
                      "freezes": [{"at": 1.0, "dur": 2.0}, {"at": 4.0, "dur": 0.5}],
                      "layers": [{"id": "b", "type": "stroke", "points": [[10, 10, None, None], [90, 90, None, None]],
                                  "keys": {}, "draw": {"start": 0, "end": 1}}]}, g)
    presets.overlay_path(g).parent.mkdir(parents=True, exist_ok=True)
    _, sess = renderer.begin(g, sc, {"mov": presets.overlay_path(g)}, {"b"})
    sess.write(bytes(320 * 180 * 4 * sess.n))
    sess.end()
    out, made = presets.scene_to_capcut(g, sc, name="freeze test", seed=drafts / "1122", out_dir=drafts, overlay_t0=sess.t0)
    assert project_problems(out) == []
    d = capcut.load(out)
    main = next(t for t in d["tracks"] if t["type"] == "video")["segments"]
    spans = [(s["target_timerange"]["start"] / 1e6, s["target_timerange"]["duration"] / 1e6,
              s["source_timerange"]["start"] / 1e6) for s in main]
    # run 0-1 s from footage 2.0; hold 2 s; run 3-4 s from footage 3.0; hold 0.5 s; run 4.5-6.5 from footage 4.0
    assert [(round(a, 3), round(b, 3)) for a, b, _ in spans] == [(0, 1), (1, 2), (3, 1), (4, 0.5), (4.5, 2)]
    assert [round(c, 3) for a, b, c in spans if b in (1, 2) and a in (0, 3, 4.5)][:1] == [2.0]
    assert round(spans[2][2], 3) == 3.0 and round(spans[4][2], 3) == 4.0
    stills = sorted((g / "scene" / "capcut" / "freezes").glob("*.png"))
    assert len(stills) == 2 and "3.000s" in stills[0].name and "4.000s" in stills[1].name
    assert any("2 freeze frames" in m for m in made)


def test_capcut_seed_fallback_and_clear_message(monkeypatch, tmp_path):
    """No project 1122: the smallest CapCut project is the template; no CapCut projects at all: a plain message."""
    monkeypatch.setenv("VIDGRAB_CAPCUT_DRAFTS", str(tmp_path))
    monkeypatch.delenv("VIDGRAB_CAPCUT_SEED", raising=False)
    with pytest.raises(ValueError, match="Open CapCut, make one empty project"):
        capcut.seed_project()
    for name, size in (("big", 5000), ("small", 10)):
        (tmp_path / name).mkdir()
        (tmp_path / name / "draft_content.json").write_text("x" * size)
    assert capcut.seed_project().name == "small"


def test_templates_point_at_this_pcs_capcut_folder():
    from pathlib import Path
    import capcut
    import common
    import presets
    raw = capcut.TEXT_TEMPLATE.read_text("utf-8")
    assert "C:/Users/you/AppData/Local/CapCut" in raw  # (nobody's own folder in the files)
    for f in (capcut.TEXT_TEMPLATE, presets.VIDEO_TEMPLATE, presets.PHOTO_TEMPLATE):
        assert "C:/Users/you/" not in str(common.capcut_template(f))
    assert common.capcut_template(capcut.TEXT_TEMPLATE)["material"]["font_path"].startswith(Path.home().as_posix() + "/")
