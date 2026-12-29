"""Versions keep tracker frame data once (scene_history/data/), not in every one of the 50 copies."""
import scene


def test_versions_share_tracker_data(tmp_path):
    plane = [[i, 0, 0, 0, 0, 0, 0, 0] for i in range(3000)]
    for i in range(60):
        scene.snapshot(tmp_path, {"layers": [{"id": "a", "n": i}], "tracks": [{"id": "s", "plane": plane, "quality": [1] * 3000}]}, "auto")
    h = tmp_path / "scene_history"
    vs = sorted(h.glob("*.json"))
    assert len(vs) == 50 and len(list((h / "data").glob("*.json"))) == 2
    assert sum(f.stat().st_size for f in h.rglob("*.json")) < 400_000  # (was ~50 full copies: several MB)
    v = scene.version(tmp_path, vs[-1].name)
    assert v["tracks"][0]["plane"] == plane and v["layers"][0]["n"] == 59
    # a re-track changes the data: the old data goes once no version points to it
    plane2 = [[i, 1, 0, 0, 0, 0, 0, 0] for i in range(3000)]
    for i in range(50):
        scene.snapshot(tmp_path, {"layers": [{"id": "a", "n": 100 + i}], "tracks": [{"id": "s", "plane": plane2, "quality": [1] * 3000}]}, "auto")
    assert len(list((h / "data").glob("*.json"))) == 2
    assert scene.version(tmp_path, sorted(h.glob("*.json"))[0].name)["tracks"][0]["plane"] == plane2
