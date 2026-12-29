"""
common.py - small helpers shared by several VidGrab modules (one copy, one place to fix).
"""
import json
import uuid
from pathlib import Path

import numpy as np


def new_id():
    """CapCut-style upper-case UUID (also fine as a scene/layer id)."""
    return str(uuid.uuid4()).upper()


def capcut_template(path):
    """A CapCut template, with this PC's user folder in the paths to CapCut's own fonts and effects (the files keep
    a stand-in, C:/Users/you)."""
    return json.loads(Path(path).read_text(encoding="utf-8").replace("C:/Users/you/", Path.home().as_posix() + "/"))


def smooth1d(v, sigma):
    """Gaussian smoothing of a 1-D series; edges are padded with their own value (no pull towards zero)."""
    v = np.asarray(v, np.float64)
    if sigma <= 0 or len(v) < 3:
        return v
    r = int(3 * sigma) + 1
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    return np.convolve(np.pad(v, r, mode="edge"), k, mode="valid")


# OpenCV's own imread / imwrite can't open paths with non-English letters (é, emoji, CJK) on Windows: read and
# write the bytes with numpy instead, which can.
def imread(path, flags=1):
    import cv2
    try:
        data = np.fromfile(str(path), np.uint8)
    except OSError:
        return None
    return cv2.imdecode(data, flags) if data.size else None


def imwrite(path, im, params=()):
    import cv2
    ok, buf = cv2.imencode(Path(path).suffix or ".png", im, list(params))
    if ok:
        buf.tofile(str(path))
    return ok
