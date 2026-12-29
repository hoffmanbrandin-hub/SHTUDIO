"""The finished video composited by ffmpeg (fast path) uses exactly the footage frame the page shows at every
moment: shot In offset, freeze frames, and footage at a higher frame rate than the scene."""
import json
import subprocess

import numpy as np
import pytest

import renderer
import scene

W, H = 64, 36


BITS = 10  # frame number in black / white blocks (survives the final video's lossy encoding)


def _numbered(path, fps, n):
    """Each frame's index as 10 black / white blocks across the frame."""
    frames = np.zeros((n, H, W, 3), np.uint8)
    bw = W // BITS
    for i in range(n):
        for b in range(BITS):
            if i >> b & 1:
                frames[i, :, b * bw:(b + 1) * bw] = 255
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(fps),
                          "-i", "-", "-c:v", "libx264rgb", "-qp", "0", "-preset", "ultrafast", str(path)], stdin=subprocess.PIPE)
    p.stdin.write(frames.tobytes())
    p.stdin.close()
    p.wait()


def _decode(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    f = np.frombuffer(raw, np.uint8).reshape(-1, H, W, 3)
    bw = W // BITS
    return [sum(1 << b for b in range(BITS) if x[8:-8, b * bw + 1:(b + 1) * bw - 1].mean() > 128) for x in f]


@pytest.mark.parametrize("vfps,sfps", [(30, 30), (60, 30)])
def test_final_composite_frames(tmp_path, vfps, sfps):
    folder = tmp_path / "V (my video)"
    g = folder / "grabs" / "studio"
    g.mkdir(parents=True)
    _numbered(folder / "v.mp4", vfps, vfps * 8)
    start = 1.5
    (g / "grab.json").write_text(json.dumps({"video": "v.mp4", "start": start, "end": 5.5, "fps": vfps,
                                              "width": W, "height": H, "mode": "video"}))
    sc = scene.clean({"width": W, "height": H, "fps": sfps, "duration": 5.5, "layers": [],
                      "freezes": [{"at": 1.0, "dur": 1.0}, {"at": 3.0, "dur": 0.5}]}, g)
    out = tmp_path / "final.mp4"
    sid, sess = renderer.begin(g, sc, {"final": out})
    assert sess.composite, "video footage, no camera moves: the fast path"
    sess.write(bytes(W * H * 4) * sess.n)  # the page's drawings: fully transparent here
    sess.end()
    got = _decode(out)
    assert len(got) == sess.n == int(5.5 * sfps)
    want = [int(np.floor((start + scene.foot_t(sc, k / sfps)) * vfps + 1e-6)) for k in range(sess.n)]
    bad = [(k, g_, w_) for k, (g_, w_) in enumerate(zip(got, want)) if g_ != w_]
    assert not bad, bad[:10]


def test_camera_moves_keep_the_page_path(tmp_path):
    folder = tmp_path / "V (my video)"
    g = folder / "grabs" / "studio"
    g.mkdir(parents=True)
    _numbered(folder / "v.mp4", 30, 60)
    (g / "grab.json").write_text(json.dumps({"video": "v.mp4", "start": 0, "end": 2, "fps": 30, "width": W, "height": H,
                                              "mode": "video"}))
    sc = scene.clean({"width": W, "height": H, "fps": 30, "duration": 2, "layers": [],
                      "cam_fx": {"zoom": [[0, 1, "linear"], [1, 1.5, "linear"]]}}, g)
    assert renderer.final_composite(g, sc) is None or not sc.get("cam_fx")


def test_drawings_are_laid_over_the_footage(tmp_path):
    """Opaque drawing pixels replace the footage, half-transparent ones mix with it, transparent ones leave it."""
    folder = tmp_path / "V (my video)"
    g = folder / "grabs" / "studio"
    g.mkdir(parents=True)
    _numbered(folder / "v.mp4", 30, 30)  # frame 0: all black
    (g / "grab.json").write_text(json.dumps({"video": "v.mp4", "start": 0, "end": 1, "fps": 30, "width": W, "height": H,
                                              "mode": "video"}))
    sc = scene.clean({"width": W, "height": H, "fps": 30, "duration": 1, "layers": []}, g)
    ov = np.zeros((H, W, 4), np.uint8)
    ov[:, :20] = (255, 0, 0, 255)      # opaque red
    ov[:, 30:50] = (255, 255, 255, 128)  # half-transparent white
    out = tmp_path / "final.mp4"
    _, sess = renderer.begin(g, sc, {"final": out})
    sess.write(ov.tobytes() * sess.n)
    sess.end()
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    f = np.frombuffer(raw, np.uint8).reshape(H, W, 3).astype(int)
    assert abs(f[18, 8, 0] - 255) < 20 and f[18, 8, 1] < 30          # red
    assert abs(f[18, 40].mean() - 128) < 20                           # white at half over black
    assert f[18, 58].max() < 20                                       # untouched footage (black)
