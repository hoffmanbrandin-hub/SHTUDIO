"""End-to-end checks from the server audit: version history with shared tracker data (old + new versions, missing or
damaged data, saves landing together), shot-picture files, bring_files safety, the finished video's name, and JSON
answers to odd requests."""
import json
import threading

import pytest

import scene

PLANE = [[i, 0.5, 2, 3, 4, 5, 6, 7.25] for i in range(300)]


def _sc(n, plane=PLANE, **kw):
    return {"width": 64, "height": 36, "layers": [{"id": "a", "n": n}],
            "tracks": [{"id": "s", "mode": "surface", "plane": plane, "quality": [0.5] * len(plane)}], **kw}


def test_every_version_comes_back_whole_old_and_new(tmp_path):
    h = tmp_path / scene.HISTORY
    h.mkdir()
    # a version from before the data folder (tracker data inside it, indented like scene.json)
    old = _sc(-1)
    (h / "20260101-120000-000-save.json").write_text(json.dumps(old, indent=1), encoding="utf-8")
    for i in range(5):
        scene.snapshot(tmp_path, _sc(i), "auto")
    vs = scene.versions(tmp_path)
    assert len(vs) == 6 and [v["layers"] for v in vs] == [1] * 6
    for v in vs:
        got = scene.version(tmp_path, v["id"])
        assert got["tracks"][0]["plane"] == PLANE and got["tracks"][0]["quality"] == [0.5] * 300


def test_missing_or_damaged_tracker_data_is_refused_not_blanked(tmp_path):
    scene.snapshot(tmp_path, _sc(1), "auto")
    d = tmp_path / scene.HISTORY / "data"
    vid = scene.versions(tmp_path)[0]["id"]
    f = sorted(d.glob("*.json"), key=lambda p: -p.stat().st_size)[0]  # (the plane)
    text = f.read_text(encoding="utf-8")
    f.write_text(text[: len(text) // 2], encoding="utf-8")  # cut short
    with pytest.raises(ValueError, match="tracker data"):
        scene.version(tmp_path, vid)
    # the next snapshot with the same data writes it again whole
    scene.snapshot(tmp_path, _sc(2), "auto")
    assert scene.version(tmp_path, vid)["tracks"][0]["plane"] == PLANE
    f.unlink()
    with pytest.raises(ValueError, match="tracker data"):
        scene.version(tmp_path, vid)


def test_tracks_without_heavy_data_and_scenes_without_tracks(tmp_path):
    cases = [{"layers": []}, {"layers": [], "tracks": []},
             {"layers": [], "tracks": [{"id": "a", "plane": [], "quality": None, "motion": {}, "paths": []}]},
             {"layers": [], "tracks": [{"id": "b", "motion": {"zoom_pct": [100.0, 101.0]}}, "junk"]}]
    for i, sc in enumerate(cases):
        sc["n"] = i
        scene.snapshot(tmp_path, sc, "save")
    for v, sc in zip(scene.versions(tmp_path)[::-1], cases):
        got = scene.version(tmp_path, v["id"])
        assert got == sc


def test_saves_landing_together_keep_every_version_whole(tmp_path, monkeypatch):
    monkeypatch.setattr(scene, "KEEP_VERSIONS", 12)
    planes = [[[k, j, 0, 0, 0, 0, 0, 0] for j in range(200)] for k in range(4)]
    errs = []

    def worker(k):
        try:
            for i in range(15):
                sc = _sc(k * 100 + i, planes[k])
                if i % 3 == 0:
                    scene.save(tmp_path, sc)
                elif i % 3 == 1:
                    scene.autosave(tmp_path, sc)
                else:
                    vs = scene.versions(tmp_path)
                    if vs:
                        try:
                            scene.version(tmp_path, vs[-1]["id"])
                        except ValueError as exc:  # (only "gone" is fine: pruned meanwhile)
                            assert "gone" in str(exc), exc
        except Exception as exc:  # noqa: BLE001
            errs.append(exc)
    ts = [threading.Thread(target=worker, args=(k,)) for k in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(60)
    assert not errs, errs
    vs = scene.versions(tmp_path)
    assert len(vs) == 12
    for v in vs:
        got = scene.version(tmp_path, v["id"])
        assert got["tracks"][0]["plane"] == planes[got["layers"][0]["n"] // 100]
    h = tmp_path / scene.HISTORY
    assert not list(tmp_path.rglob("*.tmp"))
    assert len(list((h / "data").glob("*.json"))) <= 8  # (no data left behind that no version uses)


def test_versions_list_skips_odd_files(tmp_path):
    h = tmp_path / scene.HISTORY
    h.mkdir()
    (h / "20261399-250000-000-save.json").write_text("{}", encoding="utf-8")  # (not a real date)
    (h / "20260101-120000-000-save.json").write_text("[1, 2]", encoding="utf-8")  # (not a scene)
    vs = scene.versions(tmp_path)
    assert [v["layers"] for v in vs] == [0]
    with pytest.raises(ValueError):
        scene.version(tmp_path, vs[0]["id"])


def test_versions_are_written_compact(tmp_path):
    scene.save(tmp_path, {"layers": [{"id": "a", "points": [[1.5, 2.5]] * 50}]})
    v = next((tmp_path / scene.HISTORY).glob("*.json")).read_text(encoding="utf-8")
    assert "\n" not in v and json.loads(v)["layers"][0]["id"] == "a"
    # the scene file itself stays as it was
    assert "\n" in (tmp_path / "scene.json").read_text(encoding="utf-8")


def test_bring_files_only_brings_pictures_and_frame_folders(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    (a / "scene_assets" / "clip").mkdir(parents=True)
    (a / "scene_assets" / "p.png").write_bytes(b"png")
    (a / "scene_assets" / "clip" / "0001.png").write_bytes(b"f")
    (a / "f_0001.png").write_bytes(b"their frame")
    (a / "scene.json").write_text('{"layers": ["theirs"]}', encoding="utf-8")
    (a / "tracks").mkdir()
    b.mkdir()
    (b / "scene.json").write_text('{"layers": ["mine"]}', encoding="utf-8")
    (b / "f_0001.png").write_bytes(b"my own frame")
    files = ["scene.json", "grab.json", "tracks", ".", "", "scene_assets/p.png", "scene_assets/clip", "f_0001.png",
             str(tmp_path / "a" / "scene_assets" / "p.png"), "../a/scene.json", None, 5]
    n = scene.bring_files(a, b, files)
    assert (b / "scene.json").read_text(encoding="utf-8") == '{"layers": ["mine"]}'
    assert (b / "f_0001.png").read_bytes() == b"my own frame"
    assert (b / "scene_assets" / "p.png").read_bytes() == b"png" and (b / "scene_assets" / "clip" / "0001.png").exists()
    assert not (b / "tracks").exists() and n == 2  # (a full path lands outside this shot: skipped)
    assert scene.bring_files(a, b, "scene.json") == 0  # (not a list)


def test_server_answers_odd_requests_with_plain_json(server):
    from conftest import post
    import urllib.request
    for body in (b"null", b"[1]", b'"x"', b"\xff\xfe", b"{"):
        req = urllib.request.Request(server + "/api/scene", body, {"Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req)
            raise AssertionError("should be refused")
        except urllib.error.HTTPError as e:
            assert e.code == 400 and "error" in json.loads(e.read())
    st, r = post(server, "/api/new_scene", {"name": "A", "width": 64, "height": 36})
    assert st == 200
    f, g = r["folder"], r["grab"]
    bad = {"id": None, "type": "image", "follow": {"x": 1}, "src": {"a": [1]}}
    st, r = post(server, "/api/scene", {"folder": f, "grab": g, "action": "save",
                                        "scene": {"width": 64, "height": 36, "layers": [bad, {"type": "stroke", "follow": [1]}]}})
    assert st == 200, r
    st, r = post(server, "/api/scene", {"folder": f, "grab": g, "action": "vectorize", "src": "x" * 5000})
    assert st == 404 and "error" in r
    st, r = post(server, "/api/scene", {"folder": f, "grab": g, "action": "version", "id": "20260101-120000-000-save.json"})
    assert st == 400 and "gone" in r["error"]


def test_new_versions_always_sort_newest(tmp_path, monkeypatch):
    """Saves in the same millisecond, and the clock going back (summer time ending), still list newest first, and
    the prune drops the oldest, not the one just made."""
    monkeypatch.setattr(scene, "KEEP_VERSIONS", 3)
    h = tmp_path / scene.HISTORY
    h.mkdir()
    (h / "20991231-235959-999-save.json").write_text('{"layers": [], "n": -1}', encoding="utf-8")  # "from the future"
    names = [scene.snapshot(tmp_path, {"layers": [], "n": i}, "save") for i in range(5)]
    assert all(scene.VERSION_RE.match(n) for n in names) and names == sorted(names)
    vs = scene.versions(tmp_path)
    assert [scene.version(tmp_path, v["id"])["n"] for v in vs] == [4, 3, 2]
