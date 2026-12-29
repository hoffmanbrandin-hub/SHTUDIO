"""Camera helpers: smoothing a measured camera path and its per-frame matrix (scene.blank, track tests)."""
import math
import numpy as np
from common import smooth1d




def cam_mat(cam, i, W, H):
    """Frame-0 -> frame-i transform (3x3) from animlab's camera track."""
    i = max(0, min(i, len(cam["zoom_pct"]) - 1))
    s, r = cam["zoom_pct"][i] / 100, math.radians(cam["rot_deg"][i])
    return np.float64([[s * math.cos(r), -s * math.sin(r), cam["x_pct"][i] / 100 * W],
                       [s * math.sin(r), s * math.cos(r), cam["y_pct"][i] / 100 * H], [0, 0, 1]])


def smooth_camera(cam, fps):
    """Measured camera track minus frame-to-frame measuring noise (a real camera move is smooth).
    Overlays that ride the camera then stay glued to the footage instead of shaking against it."""
    if not cam:
        return cam
    sig = max(1.5, 0.05 * fps)
    out = dict(cam)
    for k_ in ("zoom_pct", "x_pct", "y_pct", "rot_deg"):
        if k_ in cam and len(cam[k_]) > 3:
            v = smooth1d(cam[k_], sig)
            out[k_] = [round(float(x), 4) for x in v]
            out[k_][0] = cam[k_][0]  # frame 0 is the reference: keep it exact (no smoothing, no rounding)
    return out
