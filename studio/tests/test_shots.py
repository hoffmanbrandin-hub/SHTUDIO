"""Shots (one video, several Studio scenes), trim, freeze frames and the shot's sound in the finished video."""
import json
import subprocess
import wave
from pathlib import Path

import numpy as np

import scene
from conftest import post

FPS = 30


def _video(path, secs=12, tone=True):
    """A small test video: a moving grey ramp, with a 440 Hz tone."""
    args = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=320x180:r={FPS}:d={secs}"]
    if tone:
        args += ["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={secs}", "-c:a", "aac"]
    subprocess.run(args + ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-shortest", str(path)], check=True)


def _grab(tmp_path, start=2.0, end=8.0):
    folder = tmp_path / "lib" / "Run (my video)"
    g = folder / "grabs" / "studio"
    g.mkdir(parents=True)
    _video(folder / "run.mp4")
    (g / "grab.json").write_text(json.dumps({"video": "run.mp4", "start": start, "end": end, "fps": FPS,
                                              "width": 320, "height": 180, "mode": "video"}))
    return folder, g


def test_foot_t_and_freezes_clean():
    sc = scene.clean({"layers": [], "freezes": [{"at": 5, "dur": 2}, {"at": 2, "dur": 1}, {"at": 2.5, "dur": 9}]}, ".")
    assert sc["freezes"] == [{"at": 2.0, "dur": 1.0}, {"at": 5.0, "dur": 2.0}]  # sorted, overlapping one dropped
    ft = [scene.foot_t(sc, t) for t in (0, 2, 2.5, 3, 4, 5, 6.9, 7, 8)]
    assert ft == [0, 2, 2, 2, 3, 4, 4, 4, 5]


def test_trim_keeps_everything_on_its_footage_moment(tmp_path):
    _, g = _grab(tmp_path)
    (g / "tracks").mkdir()
    (g / "tracks" / "s1.json").write_text(json.dumps({"corners": [[i] * 8 for i in range(90)], "start": 0, "end": 3}))
    sc = scene.clean({
        "fps": FPS, "duration": 6, "freezes": [{"at": 0.5, "dur": 1}, {"at": 4, "dur": 1}],
        "layers": [{"id": "a", "type": "stroke", "points": [[1, 1, None, None], [2, 2, None, None]],
                    "keys": {"x": [[3.0, 10, "linear"]]}, "follow": "s1", "follow_ref": 3.0}],
        "tracks": [{"id": "s1", "name": "Surface 1", "mode": "surface", "start": 0, "end": 3, "ref": 1.5,
                    "corners": [[0, 0], [10, 0], [10, 10], [0, 10]], "plane": [[i, 0, 0, 0, 0, 0, 0, 0] for i in range(91)]},
                   {"id": "old", "name": "early", "mode": "surface", "start": 0, "end": 0.5, "ref": 0,
                    "corners": [[0, 0], [10, 0], [10, 10], [0, 10]]}]}, g)
    out = scene.shift_footage(g, sc, 1.0, 5.0)  # In moves 1 s later; 5 s of footage left
    L = out["layers"][0]
    # the first freeze held footage 0.5 s (now cut away): it goes, and everything after moves 1 + 1 s earlier
    assert L["keys"]["x"][0][0] == 1.0 and L["follow_ref"] == 1.0
    assert out["freezes"] == [{"at": 2.0, "dur": 1.0}]
    s1 = [k for k in out["tracks"] if k["id"] == "s1"][0]
    assert s1["start"] == 0 and s1["end"] == 2.0 and s1["ref"] == 0.5
    assert s1["plane"][0][0] == 30 and len(s1["plane"]) == 61  # the first second (30 frames) is cut off
    assert [k["id"] for k in out["tracks"]] == ["s1"]  # the tracker that ended before the new In is gone
    kept = scene.clean(out, g)["tracks"][0]  # still a whole surface tracker once saved (its 4 corners were cut once)
    assert kept["mode"] == "surface" and len(kept["corners"]) == 4 and kept["ref"] == 0.5 and len(kept["plane"]) == 61
    f = json.loads((g / "tracks" / "s1.json").read_text())
    assert f["corners"][0][0] == 30 and f["start"] == 0
    assert out["duration"] == 6.0
    back = scene.shift_footage(g, out, -1.0, 6.0)  # and the In moved back: the same 1 s later in scene time
    assert back["layers"][0]["keys"]["x"][0][0] == 2.0 and back["freezes"] == [{"at": 3.0, "dur": 1.0}]


def test_shot_sound_in_the_final_video(tmp_path):
    _, g = _grab(tmp_path)
    sc = scene.clean({"fps": FPS, "duration": 4, "layers": [], "freezes": [{"at": 1, "dur": 1}],
                      "audio": {"footage_gain": 1, "fade_in": 0, "fade_out": 0.5}}, g)
    mp4 = tmp_path / "final.mp4"
    _video(mp4, secs=4, tone=False)  # the page's silent finished video
    assert scene.add_shot_sound(g, sc, mp4)
    wav = tmp_path / "a.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(mp4), "-ac", "1", "-ar", "8000", str(wav)], check=True)
    with wave.open(str(wav)) as w:
        a = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(float)
    rms = lambda t0, t1: np.sqrt(np.mean(a[int(t0 * 8000):int(t1 * 8000)] ** 2))  # noqa: E731
    assert len(a) / 8000 > 3.9
    assert rms(0.2, 0.8) > 1000 and rms(1.2, 1.8) < 50 and rms(2.2, 2.8) > 1000  # silent during the freeze
    assert rms(3.85, 3.98) < rms(2.2, 2.8) / 3  # fading out


def test_shot_actions_through_the_app(server, tmp_path):
    folder = tmp_path / "lib" / "Run (my video)"
    folder.mkdir(parents=True)
    _video(folder / "run.mp4", secs=20)
    _, r = post(server, "/api/studio_open", {"folder": folder.name})
    g = r["grab"]
    _, r = post(server, "/api/scene", {"folder": folder.name, "grab": g, "action": "shots"})
    assert len(r["shots"]) == 1 and r["shots"][0]["current"] and abs(r["video_length"] - 20) < 0.2
    _, r = post(server, "/api/scene", {"folder": folder.name, "grab": g, "action": "shot_new", "start": 12, "end": 30})
    assert r["shots"][1]["start"] == 12 and r["shots"][1]["end"] <= 20.01 and r["shots"][1]["name"] == "Shot 2"
    g2 = r["grab"]
    sc = {"fps": FPS, "duration": 8, "layers": [{"id": "a", "type": "stroke", "points": [[1, 1, None, None], [2, 2, None, None]],
                                                 "keys": {"x": [[5.0, 10, "linear"]]}}]}
    _, r = post(server, "/api/scene", {"folder": folder.name, "grab": g2, "action": "shot_trim", "start": 14, "end": 19,
                                       "name": "Bridge run", "scene": sc})
    assert r["start"] == 14 and r["end"] == 19
    saved = json.loads((folder / "grabs" / g2 / "scene.json").read_text())
    assert saved["layers"][0]["keys"]["x"][0][0] == 3.0 and saved["duration"] == 5
    assert [s["name"] for s in r["shots"]] == ["Shot 1", "Bridge run"]
    assert Path(folder / "grabs" / g2 / "grab.json").is_file()


def test_split_shot_keeps_everything_where_it_was(tmp_path):
    """Split at 4 s and 7 s: each part has the layers that show in it, at the same moments of the video; a layer pinned
    before the cut remembers the surface as it was then; the song carries on."""
    _, g = _grab(tmp_path)
    m0 = json.loads((g / "grab.json").read_text())
    (g / "grab.json").write_text(json.dumps(dict(m0, start=20, end=30)))
    n = 10 * FPS + 1
    plane = [[10 + i / 10, 10, 30 + i / 10, 10, 30 + i / 10, 30, 10 + i / 10, 30, 1] for i in range(n)]
    line = lambda i, a, out=None, **k: {"id": i, "type": "stroke", "points": [[1, 1, None, None], [2, 2, None, None]],  # noqa: E731
                                        "draw": {"start": a, "end": a + 1, "ease": "out", "mode": "draw"}, "out": out, **k}
    sc = scene.clean({"fps": FPS, "duration": 10, "layers": [
        line("early", 0, 2), line("pinned", 1, follow="s1", follow_ref=1.0), line("mid", 5, 6), line("late", 8)],
        "tracks": [{"id": "s1", "name": "S", "mode": "surface", "start": 0, "end": 10, "ref": 1.0,
                    "corners": [[13, 10], [33, 10], [33, 30], [13, 30]], "plane": plane, "quality": [1] * n}],
        "audio": {"footage_gain": 1, "fade_in": 1, "fade_out": 1, "music": {"file": "song.mp3", "start_at": 2, "gain": 1}},
        "markers": [{"t": 1, "label": "a"}, {"t": 5, "label": "b"}, {"t": 9, "label": "c"}]}, g)
    had_music = bool(sc["audio"].get("music"))
    (g / "tracks").mkdir(exist_ok=True)
    (g / "tracks" / "s1.json").write_text(json.dumps({"corners": plane, "quality": [1] * n, "start": 0, "end": 10}))
    scene.save(g, sc)
    made = scene.split_shot(g, sc, [27, 24])
    parts = [scene.load(g)] + [scene.load(g.parent / m) for m in made]
    metas = [json.loads((g.parent / d / "grab.json").read_text()) for d in (g.name, *made)]
    s = metas[0]["start"]
    assert [(m["start"] - s, m["end"] - s) for m in metas] == [(0, 4), (4, 7), (7, 10)]
    assert [p["duration"] for p in parts] == [4, 3, 3]
    assert [[L["id"] for L in p["layers"]] for p in parts] == [["early", "pinned"], ["pinned", "mid"], ["pinned", "late"]]
    assert parts[1]["layers"][1]["draw"]["start"] == 1 and parts[2]["layers"][1]["draw"]["start"] == 1
    assert [[m["t"] for m in p.get("markers") or []] for p in parts] == [[1], [1], [2]]
    tr = [p["tracks"][0] for p in parts]
    assert [len(k["plane"]) for k in tr] == [4 * FPS + 1, 3 * FPS + 1, 3 * FPS + 1]
    assert tr[1]["plane"][0] == plane[4 * FPS] and tr[2]["plane"][0] == plane[7 * FPS]
    assert sum(tr[1]["corners"], []) == plane[4 * FPS][:8]  # placed before the cut: now described at its first frame
    assert "follow_quad" not in parts[0]["layers"][1] and parts[0]["layers"][1]["follow_ref"] == 1
    assert parts[1]["layers"][0]["follow_quad"] == parts[2]["layers"][0]["follow_quad"] == plane[FPS][:8]
    res = json.loads((g.parent / made[1] / "tracks" / "s1.json").read_text())
    assert res["corners"][0] == plane[7 * FPS] and len(res["corners"]) == 3 * FPS + 1
    if had_music:
        assert [p["audio"]["music"]["start_at"] for p in parts] == [2, 6, 9]
    assert [(p["audio"]["fade_in"], p["audio"]["fade_out"]) for p in parts] == [(1, 0), (0, 0), (0, 1)]


def test_split_with_freeze_and_speed(tmp_path):
    """The parts' lengths add up to the whole: a freeze and a slow section land in the right part."""
    _, g = _grab(tmp_path)
    m0 = json.loads((g / "grab.json").read_text())
    (g / "grab.json").write_text(json.dumps(dict(m0, start=20, end=30)))
    sc = scene.clean({"fps": FPS, "duration": 14, "layers": [], "freezes": [{"at": 9, "dur": 1}],
                      "retime": {"splits": [2, 5], "speeds": [1, 0.5, 1], "eases": ["hold", "hold"]}}, g)
    scene.save(g, sc)
    made = scene.split_shot(g, sc, [23])
    a, b = scene.load(g), scene.load(g.parent / made[0])
    assert a["duration"] == 4 and not a.get("freezes") and a["retime"]["speeds"] == [1, 0.5]
    assert abs(a["duration"] + b["duration"] - 14) < 0.01 and b["freezes"] == [{"at": 5.0, "dur": 1.0}]
    try:
        scene.split_shot(g, a, [20.01])
        assert False
    except ValueError:
        pass
    assert len(list(g.parent.glob("*/grab.json"))) == 2


def test_split_through_the_app(server, tmp_path):
    folder = tmp_path / "lib" / "Run (my video)"
    folder.mkdir(parents=True)
    _video(folder / "run.mp4", secs=12)
    _, r = post(server, "/api/studio_open", {"folder": folder.name})
    base = {"folder": folder.name, "grab": r["grab"]}
    _, r = post(server, "/api/scene", {**base, "action": "shot_split", "at": [5]})
    assert len(r["made"]) == 1 and [(s["start"], s["end"]) for s in r["shots"]][0] == (0, 5) and r["shots"][1]["start"] == 5
    code, r = post(server, "/api/scene", {**base, "action": "shot_split", "at": [9]})  # (outside this shot now)
    assert code == 400 and "inside the shot" in r["error"]
    _, r = post(server, "/api/scene", {**base, "action": "dolly_find"})
    assert r == {"none": True}
