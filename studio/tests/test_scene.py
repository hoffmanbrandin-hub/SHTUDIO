"""Studio scenes: easing, keyframe in-betweening, cleaning, versions, styles, tracks (drawing: test_engine.py)."""
import shutil
import numpy as np
import pytest

import scene


@pytest.mark.parametrize("name", sorted(scene.EASES))
def test_every_ease_starts_at_0_and_ends_at_1(name):
    assert scene.ease(name, 0.0) == pytest.approx(0.0, abs=1e-9)
    assert scene.ease(name, 1.0) == pytest.approx(1.0, abs=1e-9)


def test_back_ease_overshoots():  # the "pop" feel
    assert max(scene.ease("back", t / 100) for t in range(101)) > 1.05


def test_value_at_holds_and_eases():
    keys = [[1.0, 0.0, "linear"], [2.0, 10.0, "out"]]
    assert scene.value_at(keys, 0.0, 5) == 0.0          # hold first value before the first key
    assert scene.value_at(keys, 3.0, 5) == 10.0         # hold last value after the last key
    assert scene.value_at(keys, 1.5, 5) > 5.0           # ease-out is ahead of linear halfway
    assert scene.value_at([], 1.0, 5) == 5              # no keys -> default


def test_rest_values_used_without_keys():
    L = {"anchor": [10, 20], "keys": {"scale": [[0, 2, "linear"]]}, "rest": {"scale": 5, "opacity": 0.5}}
    st = scene.layer_state(L, 1.0)
    assert st["scale"] == 2, "keyframes win over the rest value"
    assert st["opacity"] == 0.5 and (st["x"], st["y"]) == (10, 20)


def test_clean_never_crashes_on_junk(tmp_path):
    """Whatever the page sends, clean() either fixes it or says 'not a scene' (ValueError), never crashes."""
    import random
    rnd = random.Random(7)
    junk = [None, 0, -1, 1e308, float("nan"), "", "x", "#zzzzzz", [], [1], {}, {"a": 1}, [[1, 2, 3]], True, "../../x.png"]

    def any_value(depth=0):
        if depth < 2 and rnd.random() < 0.3:
            return [any_value(depth + 1) for _ in range(rnd.randint(0, 4))]
        if depth < 2 and rnd.random() < 0.3:
            return {k: any_value(depth + 1) for k in rnd.sample(["x", "y", "scale", "start", "end", "ease", "mode", "color"], 3)}
        return rnd.choice(junk)

    fields = ["id", "name", "type", "visible", "anchor", "keys", "rest", "draw", "glow", "color", "points",
              "width_pct", "dash", "src", "w_pct", "text", "font", "shear", "box_pct", "follow_camera"]
    for _ in range(400):
        layer = {f: any_value() for f in rnd.sample(fields, rnd.randint(1, len(fields)))}
        layer["type"] = rnd.choice(["stroke", "image", "text", ["stroke"], None])
        sc = {"width": any_value(), "height": any_value(), "fps": any_value(), "duration": any_value(),
              "camera": rnd.choice([any_value(), {"zoom_pct": [100, 0], "rot_deg": [0, 0], "x_pct": [0, 0], "y_pct": [0]}]),
              "layers": [layer]}
        try:
            out = scene.clean(sc, tmp_path)
        except ValueError:
            continue
        for L in out["layers"]:
            assert len(L["anchor"]) == 2
            if "color" in L:
                assert L["color"].startswith("#") and len(L["color"]) == 7


def test_clean_keeps_a_good_camera_and_drops_a_broken_one(tmp_path):
    good = {"zoom_pct": [100, 110], "rot_deg": [0, 1], "x_pct": [0, -2], "y_pct": [0, 1]}
    assert scene.clean({"layers": [], "camera": good}, tmp_path)["camera"] == good
    bad = dict(good, y_pct=[0])  # lengths don't match
    assert scene.clean({"layers": [], "camera": bad}, tmp_path)["camera"] is None


def test_versions_autosave_and_recovery(tmp_path, monkeypatch):
    import os
    import time
    a = {"width": 32, "height": 18, "layers": []}
    b = {"width": 32, "height": 18, "layers": [{"type": "stroke"}]}
    scene.save(tmp_path, a)
    scene.save(tmp_path, a)
    assert len(scene.versions(tmp_path)) == 1, "saving the same thing twice adds no version"
    assert scene.unsaved_work(tmp_path) is None
    scene.autosave(tmp_path, b)
    later = time.time() + 5
    os.utime(tmp_path / "scene.autosave.json", (later, later))
    assert scene.load(tmp_path) == a, "autosave never overwrites what you saved"
    assert scene.unsaved_work(tmp_path)["layers"] == 1
    v = scene.versions(tmp_path)
    assert [x["kind"] for x in v] == ["autosave", "saved"]
    assert scene.version(tmp_path, v[-1]["id"]) == a
    scene.save(tmp_path, b)
    assert scene.unsaved_work(tmp_path) is None and not (tmp_path / "scene.autosave.json").exists()
    for bad in ("../scene.json", "x.json", None, ["a"]):
        with pytest.raises(ValueError):
            scene.version(tmp_path, bad)
    monkeypatch.setattr(scene, "KEEP_VERSIONS", 3)
    for i in range(6):
        scene.save(tmp_path, {"layers": [], "n": i})
    assert len(scene.versions(tmp_path)) == 3, "only the newest kept"
    assert not list(tmp_path.glob("*.tmp")), "no temp files left behind"


def test_waveform_and_audio_settings(tmp_path):
    import subprocess
    song = tmp_path / "scene_assets" / "beat.wav"
    song.parent.mkdir()
    # 2 s: quiet first second, loud second second
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                    "-af", "volume='if(lt(t,1),0.05,1)':eval=frame", str(song)], check=True)
    assert scene.has_audio(song) and abs(scene.media_duration(song) - 2) < 0.05
    p = scene.peaks(song, rate=10)
    assert len(p) == 20 and max(p[:10]) < 0.1 < min(p[11:]), "quiet then loud"
    sc = scene.clean({"layers": [], "duration": 2, "audio": {"music": {"src": "scene_assets/beat.wav", "start_at": -900, "gain": 9}}}, tmp_path)
    assert sc["audio"]["music"] == {"src": "scene_assets/beat.wav", "name": "beat", "start_at": -600, "gain": 2}
    assert scene.clean({"layers": [], "audio": {"music": {"src": "../../x.wav"}}}, tmp_path)["audio"]["music"] is None
    w = scene.waveforms(tmp_path, sc)
    assert w["footage"] is None and len(w["music"]["peaks"]) == 40


def test_user_styles_saved_cleaned_deleted(tmp_path):
    st = {"keys": {"scale": [[0.35, 1, "back"], [0, 0, "linear"]], "x": [[0, 0, "out"], [1, 12.5, "bogus"]], "junk": [[1, 2]]},
          "draw": {"at": 0, "dur": 0.4, "ease": "out", "mode": "measured"}, "glow": {"radius_pct": 1}, "dash": "dotted"}
    styles = scene.save_style(tmp_path, "  Map pop  ", st)
    got = styles["Map pop"]
    assert got["keys"]["scale"] == [[0, 0, "linear"], [0.35, 1, "back"]] and got["keys"]["x"][1][2] == "linear"
    assert "junk" not in got["keys"] and got["draw"]["mode"] == "draw" and got["dash"] == "dotted"
    assert scene.load_styles(tmp_path) == styles, "saved to the library"
    assert scene.delete_style(tmp_path, "Map pop") == {}
    with pytest.raises(ValueError):
        scene.save_style(tmp_path, "   ", st)


def test_auto_length_follows_the_last_animation(tmp_path):
    sc = {"auto_length": True, "duration": 99, "layers": [
        {"type": "stroke", "points": [[0, 0, None, None], [9, 9, None, None]], "draw": {"start": 1, "end": 2.5}},
        {"type": "text", "keys": {"x": [[0, 1, "linear"], [3.25, 5, "out"]]}}]}
    assert scene.clean(sc, tmp_path)["duration"] == 3.75, "last key 3.25 s + 0.5 s hold"
    sc["layers"][1]["keys"]["x"][1][0] = 500
    assert scene.clean(sc, tmp_path)["duration"] == 120, "capped at 2 minutes"
    assert scene.clean(dict(sc, auto_length=False, duration=7), tmp_path)["duration"] == 7, "footage scenes keep their length"


def _moving_patch_frames(n=40, w=320, h=180):
    """A textured patch that slides right/down, grows 20% and turns 10 degrees over n frames (static noisy background)."""
    import cv2
    rng = np.random.default_rng(1)
    bg = (rng.random((h, w)) * 40 + 20).astype(np.uint8)
    bg = cv2.GaussianBlur(bg, (0, 0), 3)
    patch = (rng.random((60, 60)) * 255).astype(np.uint8)
    patch = cv2.GaussianBlur(patch, (0, 0), 1.2)
    frames, truth = [], []
    for i in range(n):
        f = i / (n - 1)
        s, rot, tx, ty = 1 + 0.2 * f, 10 * f, 60 + 90 * f, 50 + 30 * f
        M = cv2.getRotationMatrix2D((30, 30), -rot, s)  # opencv: positive angle = counter-clockwise
        M[:, 2] += (tx, ty)
        img = bg.copy()
        warped = cv2.warpAffine(patch, M, (w, h))
        mask = cv2.warpAffine(np.full((60, 60), 255, np.uint8), M, (w, h)) > 128
        img[mask] = warped[mask]
        frames.append(img)
        truth.append((s, rot))
    return frames, truth


def test_layers_follow_tracks_and_clean_keeps_them(tmp_path):
    tr = {"id": "t1", "name": "map", "box": [10, 10, 30, 30], "start": 1.0, "end": 2.0,
          "motion": {"zoom_pct": [100, 100, 100], "rot_deg": [0, 0, 0], "x_pct": [0, 10, 20], "y_pct": [0, 0, 0]}}
    sc = scene.clean({"fps": 2, "width": 100, "height": 100, "layers": [
        {"type": "stroke", "follow": "t1", "points": [[50, 50, None, None], [60, 50, None, None]]},
        {"type": "stroke", "follow": "nope", "points": [[50, 50, None, None], [60, 50, None, None]]},
        {"type": "stroke", "follow_camera": True, "points": [[1, 1, None, None], [2, 2, None, None]]}], "tracks": [tr]}, tmp_path)
    assert [L["follow"] for L in sc["layers"]] == ["t1", None, "camera"]
    assert sc["tracks"][0]["motion"]["x_pct"] == [0, 10, 20]  # how layers move with it: test_engine.py


def test_groups_and_new_props_survive_clean(tmp_path):
    sc = scene.clean({"width": 100, "height": 100, "layers": [
        {"type": "stroke", "id": "a", "group": "g1x", "points": [[0, 0, 0.5, None], [1, 1, 0.5, None]],
         "rest": {"sx": 2, "kx": 30, "ky": 999}, "keys": {"sy": [[0, 1, "linear"], [1, 3, "out"]]}},
        {"type": "stroke", "id": "b", "group": "../evil", "points": [[0, 0, 0.5, None], [1, 1, 0.5, None]]}]}, tmp_path)
    a, b = sc["layers"]
    assert a["group"] == "g1x" and b["group"] == "evil"
    assert a["rest"] == {"sx": 2, "kx": 30, "ky": 85} and a["keys"]["sy"][1][1] == 3


def test_layer_out_point(tmp_path):
    L = {"type": "stroke", "id": "a", "points": [[10, 50, 0.5, None], [90, 50, 0.5, None]], "width_pct": 5, "out": 2.0}
    sc = scene.clean({"width": 100, "height": 100, "layers": [L]}, tmp_path)
    assert sc["layers"][0]["out"] == 2.0  # what it does: test_engine.py


def test_outputs_start_at_the_first_drawing():
    sc = {"fps": 30, "duration": 22.3, "layers": [
        {"visible": True, "draw": {"start": 19.4, "end": 20}, "keys": {"x": [[19.6, 0], [21, 5]]}},
        {"visible": False, "draw": {"start": 2, "end": 3}},  # hidden layers don't count
    ]}
    assert abs(scene.content_start(sc) - 19.4) < 1 / 30
    sc["layers"][0]["keys"]["x"][0][0] = 19.0
    assert abs(scene.content_start(sc) - 19.0) < 1e-6
    assert scene.content_start({"fps": 30, "duration": 3, "layers": []}) == 0.0


def test_filters_cleaned(tmp_path):
    sc = scene.clean({"width": 100, "height": 100, "layers": [{
        "type": "stroke", "id": "a", "points": [[0, 0, 0.5, None], [1, 1, 0.5, None]],
        "filters": [{"id": "b1", "type": "blur", "radius": 999}, {"type": "nope"}, {"id": "s!", "type": "shadow", "color": "red"}],
        "keys": {"fx.b1.radius": [[0, 0, "linear"], [1, 2, "out"]], "fx.zz.radius": [[0, 1]], "fx.b1.color": [[0, 1]]}}]}, tmp_path)
    L = sc["layers"][0]
    assert [f["type"] for f in L["filters"]] == ["blur", "shadow"]
    assert L["filters"][0]["radius"] == 10 and L["filters"][1]["color"] == "#000000" and L["filters"][1]["id"] == "s"
    assert set(L["keys"]) == {"fx.b1.radius"}, "keys only for real, numeric settings of filters it has"


def test_shape_fields_cleaned(tmp_path):
    sc = scene.clean({"width": 10, "height": 10, "layers": [{
        "type": "stroke", "points": [[0, 0, None, None], [1, 1, None, None]], "crisp": True, "closed": "yes",
        "fill": "#12ab34", "noline": True, "arrow": "sideways"}, {
        "type": "stroke", "points": [[0, 0, None, None], [1, 1, None, None]], "arrow": "both", "fill": "red"}]}, tmp_path)
    a, b = sc["layers"]
    assert a["crisp"] and "closed" not in a and a["fill"] == "#12ab34" and a["noline"] and "arrow" not in a
    assert b["arrow"] == "both" and "fill" not in b


def test_image_reveal_modes_kept(tmp_path):
    lay = lambda d: {"type": "image", "src": "a.png", "draw": {"start": 0, "end": 1, **d}}
    sc = scene.clean({"layers": [lay({"mode": m}) for m in ("pop", "sketch", "brush")]
                      + [lay({"mode": "trace", "color": "#ff0000"}), lay({"mode": "trace", "color": "red;x"})]}, tmp_path)
    got = [L["draw"] for L in sc["layers"]]
    assert [d["mode"] for d in got] == ["pop", "sketch", "brush", "trace", "trace"]
    assert got[3]["color"] == "#ff0000" and "color" not in got[4]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_add_media_pictures_gifs_clips(tmp_path):
    import subprocess
    src = tmp_path / "in"
    src.mkdir()
    g = tmp_path / "grab"
    g.mkdir()
    lav = lambda out, *a: subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=96x64:rate=10",
                                          "-t", "1", *a, str(src / out)], check=True)
    lav("a.gif")
    lav("c.mp4", "-pix_fmt", "yuv420p")
    lav("p.png", "-frames:v", "1")
    pic = scene.add_media(g, src / "p.png", "p.png")
    assert pic["src"].endswith(".png") and "seq" not in pic and (g / pic["src"]).is_file()
    gif = scene.add_media(g, src / "a.gif", "My GIF!.gif")
    q = gif["seq"]
    assert q["ext"] == "png" and q["loop"] is True and q["n"] >= 8 and (g / q["dir"] / "0001.png").is_file()
    clip = scene.add_media(g, src / "c.mp4", "c.mp4")
    assert clip["seq"]["ext"] == "jpg" and clip["seq"]["loop"] is False and clip["duration"] == pytest.approx(1, abs=0.15)
    assert not list(src.iterdir()), "the uploaded originals are used up"
    with pytest.raises(ValueError):
        scene.add_media(g, src / "nothing.txt", "nothing.txt")
    sc = scene.clean({"layers": [{"type": "image", "src": gif["src"], "seq": {**q, "speed": 99}},
                                 {"type": "image", "src": gif["src"], "seq": {**q, "dir": "../../etc"}}]}, g)
    assert sc["layers"][0]["seq"]["speed"] == 10 and "seq" not in sc["layers"][1]


def test_tracking_needs_no_scipy(monkeypatch):
    """The Studio ships with numpy + OpenCV only: following an area must not need scipy (it used to)."""
    import sys
    monkeypatch.setitem(sys.modules, "scipy", None)
    monkeypatch.setitem(sys.modules, "scipy.ndimage", None)
    import vision
    frames, _ = _moving_patch_frames()
    mo = vision.track_points(frames, [[90 / 320 * 100, 80 / 180 * 100]], 0)
    assert len(mo["motion"]["x_pct"] if "motion" in mo else mo["x_pct"]) == len(frames)
