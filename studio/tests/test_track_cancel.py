"""Stop on a running track: the job ends as "Stopped." soon, leaving no ffmpeg behind."""
import json
import subprocess
import time
import urllib.request

from conftest import post
from test_shots import _video


def _jobs(server):
    return json.loads(urllib.request.urlopen(server + "/api/state").read())["jobs"]


def test_stop_a_running_track(server, tmp_path):
    folder = tmp_path / "lib" / "Long run"
    folder.mkdir(parents=True)
    _video(folder / "run.mp4", secs=40, tone=False)
    _, r = post(server, "/api/studio_open", {"folder": folder.name})
    g = r["grab"]
    _, s = post(server, "/api/scene", {"folder": folder.name, "grab": g, "action": "load"})
    sc = s["scene"]
    sc["tracks"] = [{"id": "k1", "name": "wall", "mode": "surface", "start": 0, "end": 39, "ref": 0,
                     "corners": [[30, 30], [70, 30], [70, 70], [30, 70]]}]
    _, t = post(server, "/api/scene", {"folder": folder.name, "grab": g, "action": "track", "scene": sc, "track": "k1"})
    job = t["job"]
    assert post(server, "/api/scene", {"folder": folder.name, "grab": g, "action": "track_cancel", "job": "nope"})[0] == 404
    time.sleep(0.5)
    assert post(server, "/api/scene", {"folder": folder.name, "grab": g, "action": "track_cancel", "job": job})[0] == 200
    for _ in range(100):
        j = next(x for x in _jobs(server) if x["id"] == job)
        if j["status"] != "downloading":
            break
        time.sleep(0.1)
    assert j["status"] == "error" and j["error"] == "Stopped.", j
    time.sleep(0.3)
    left = subprocess.run(["pgrep", "-f", str(folder / "run.mp4")], capture_output=True, text=True).stdout.split()
    assert not left
