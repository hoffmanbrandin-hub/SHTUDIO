"""Fake gameplay footage for bug, limit and tracking tests, with the true answer saved alongside.

A small 3D room (two textured walls with posters and a floor) filmed by a moving camera: smooth pans, handheld
shake, quick whips, zoom, a "hero" walking in front of the wall (covers what you track), light flicker, motion
blur and video compression. Next to the .mp4 it writes <name>.truth.json: per frame, where the poster on the left
wall really is (4 corners in % of the frame), so a tracker's error can be measured exactly.

    python tools/make_footage.py out.mp4 --secs 20 --fps 60 --size 1920x1080 --style handheld
styles: smooth (slow pan), handheld (shake), whip (fast turns + blur), zoom, chaos (all of it, plus flicker),
        roll (the camera turns 60 degrees about its axis), zoom3 (zooms in to 3x and back)
extras for edge-case tests: --crf (compression), --noise (grain), --plain (a plain, low-texture poster), --light
(strong lighting swings), --cut A:B (frames A..B show a different room: a hard cut and back; the truth is null
there), --flash A:B (black frames), --fade A:B (fade to black and back over those frames)
"""
import argparse
import json
import subprocess
from pathlib import Path

import cv2
import numpy as np


def _texture(w, h, seed, kind):
    """A wall texture: bricks or panels, with grime, so trackers have real detail to hold on to."""
    rng = np.random.default_rng(seed)
    img = np.full((h, w, 3), (70, 80, 92) if kind == "panel" else (62, 78, 110), np.uint8)
    if kind == "brick":
        bh, bw = h // 24, w // 18
        for r in range(0, h, bh):
            off = (bw // 2) * ((r // bh) % 2)
            for c in range(-off, w, bw):
                col = np.clip(np.array((60, 80, 120)) + rng.integers(-18, 18, 3), 0, 255).tolist()
                cv2.rectangle(img, (c + 2, r + 2), (c + bw - 2, r + bh - 2), col, -1)
    else:
        for c in range(0, w, w // 8):
            cv2.line(img, (c, 0), (c, h), (40, 46, 54), 6)
        for r in range(0, h, h // 5):
            cv2.line(img, (0, r), (w, r), (40, 46, 54), 4)
    noise = rng.normal(0, 9, (h // 4, w // 4, 1)).astype(np.float32)
    noise = cv2.resize(noise, (w, h))[..., None]
    img = np.clip(img.astype(np.float32) + noise, 0, 255).astype(np.uint8)
    for _ in range(40):  # grime spots and scratches
        x, y = int(rng.integers(0, w)), int(rng.integers(0, h))
        cv2.circle(img, (x, y), int(rng.integers(3, 18)), tuple(int(v) for v in rng.integers(20, 60, 3)), -1)
    return img


def _poster(img, box, seed):
    """A poster with bold shapes and text: the thing tests pin a callout to."""
    rng = np.random.default_rng(seed)
    x0, y0, x1, y1 = box
    cv2.rectangle(img, (x0, y0), (x1, y1), (30, 30, 30), -1)
    cv2.rectangle(img, (x0 + 12, y0 + 12), (x1 - 12, y1 - 12), (40, 170, 230), -1)
    for i in range(6):
        c = (int(rng.integers(0, 255)), int(rng.integers(0, 255)), int(rng.integers(0, 255)))
        cv2.circle(img, (int(rng.integers(x0 + 40, x1 - 40)), int(rng.integers(y0 + 40, y1 - 40))), int(rng.integers(20, 60)), c, -1)
    cv2.putText(img, "SOUL URN", (x0 + 30, y1 - 40), cv2.FONT_HERSHEY_DUPLEX, (x1 - x0) / 330, (20, 20, 20), 6)


def _camera(style, t, secs):
    """Camera yaw, pitch (degrees), position (x, y, z) and focal scale at time t, for a style."""
    rng = np.random.default_rng(int(t * 1000) % 100000)
    yaw = -12 + 24 * (t / secs)  # slow pan across the room
    pitch, pos, f = 0.0, [0.0, 0.5, -5.0], 1.0
    if style in ("handheld", "chaos"):
        yaw += 1.2 * np.sin(t * 7.1) + 0.6 * np.sin(t * 13.3)
        pitch += 0.9 * np.sin(t * 5.3) + 0.4 * np.sin(t * 17.0)
        pos[0] += 0.05 * np.sin(t * 3.1)
    if style in ("whip", "chaos"):
        k = (t % 4) / 4
        if 0.45 < k < 0.6:  # a quick turn and back
            yaw += 25 * np.sin((k - 0.45) / 0.15 * np.pi)
    if style in ("zoom", "chaos"):
        f = 1.0 + 0.6 * (0.5 - 0.5 * np.cos(t / secs * 2 * np.pi))
        pos[2] += 1.2 * np.sin(t / secs * np.pi)
    if style == "chaos":
        pitch += float(rng.normal(0, 0.15))
    roll = 0.0
    if style == "roll":  # turning about the lens axis, past 45 degrees and back
        roll = 60 * np.sin(t / secs * np.pi)
    if style == "zoom3":  # 3x zoom in and back out
        f = 1.0 + 2.0 * (0.5 - 0.5 * np.cos(t / secs * 2 * np.pi))
    return yaw, pitch, pos, f, roll


def _rot(yaw, pitch, roll=0.0):
    a, b, c = np.radians(yaw), np.radians(pitch), np.radians(roll)
    ry = np.array([[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]])
    rx = np.array([[1, 0, 0], [0, np.cos(b), -np.sin(b)], [0, np.sin(b), np.cos(b)]])
    rz = np.array([[np.cos(c), -np.sin(c), 0], [np.sin(c), np.cos(c), 0], [0, 0, 1]])
    return rz @ rx @ ry


def _project(P, R, pos, fpx, W, H):
    q = (R @ (np.asarray(P, float) - pos).T).T
    z = np.maximum(q[:, 2], 0.05)
    return np.stack([W / 2 + fpx * q[:, 0] / z, H / 2 - fpx * q[:, 1] / z], 1).astype(np.float32)


def _span(v):
    """'A:B' (frame numbers) -> range(A, B), or an empty range."""
    if not v:
        return range(0)
    a, b = (int(x) for x in str(v).split(":"))
    return range(a, b)


def make(out, secs=10.0, fps=60, size=(1920, 1080), style="handheld", hero=True, seed=1, hero_offset=0.0,
         crf=23, noise=0.0, plain=False, light=False, cut=None, flash=None, fade=None):
    """Render the clip and its truth file. hero_offset: seconds into the hero's 6-second walk to start at (3 = he
    starts mid-frame walking left, across the poster - handy for short test clips). The extras (crf, noise, plain,
    light, cut, flash, fade) are described at the top."""
    W, H = size
    out = Path(out)
    tw, th = 2400, 1200
    wallA = _texture(tw, th, seed, "brick")
    poster = (900, 300, 1400, 860)  # in wallA texture pixels
    if plain:  # a plain painted panel with only a faint border: almost nothing for a tracker to hold
        cv2.rectangle(wallA, poster[:2], poster[2:], (150, 150, 150), -1)
        cv2.rectangle(wallA, poster[:2], poster[2:], (120, 120, 120), 6)
    else:
        _poster(wallA, poster, seed + 5)
    cut, flash, fade = _span(cut), _span(flash), _span(fade)
    other = _texture(tw, th, seed + 7, "panel") if len(cut) else None  # the room the cut goes to
    wallB = _texture(tw, th, seed + 1, "panel")
    floor = _texture(tw, th, seed + 2, "panel")
    floor = (floor * 0.6).astype(np.uint8)
    # the room, in metres: wall A straight ahead, wall B turning away on the right, the floor below
    A = [(-6, 3, 8), (6, 3, 8), (6, -2, 8), (-6, -2, 8)]
    B = [(6, 3, 8), (12, 3, 2), (12, -2, 2), (6, -2, 8)]
    F = [(-6, -2, 8), (12, -2, 8), (12, -2, -2), (-6, -2, -2)]
    src = np.float32([[0, 0], [tw, 0], [tw, th], [0, th]])
    pa = np.float32([[poster[0], poster[1]], [poster[2], poster[1]], [poster[2], poster[3]], [poster[0], poster[3]]])
    n = int(round(secs * fps))
    # poster: its 4 true corners per frame; hero: the box the hero covers ([x0, y0, x1, y1] in %, or null);
    # blur: how many px the frame is smeared sideways (0 = sharp) - so tests know which frames are covered / smeared
    truth = {"fps": fps, "width": W, "height": H, "style": style, "poster": [], "hero": [], "blur": []}
    ff = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(fps),
                           "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-threads", "3", "-crf", str(int(crf)),
                           # odd sizes (1279x719) can't be 4:2:0, so those keep full colour
                           "-pix_fmt", "yuv420p" if W % 2 == 0 and H % 2 == 0 else "yuv444p", str(out)],
                          stdin=subprocess.PIPE)
    prev_yaw = None
    try:
        for i in range(n):
            t = i / fps
            yaw, pitch, pos, f, roll = _camera(style, t, secs)
            R, P, fpx = _rot(yaw, pitch, roll), np.array(pos, float), 0.9 * W * f
            frame = np.full((H, W, 3), (25, 22, 20), np.uint8)
            for quad, tex in ((F, floor), (B, wallB), (A, wallA)):
                dst = _project(quad, R, P, fpx, W, H)
                M = cv2.getPerspectiveTransform(src, dst)
                warped = cv2.warpPerspective(tex, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_TRANSPARENT, dst=frame)
                frame = warped
            Ma = cv2.getPerspectiveTransform(src, _project(A, R, P, fpx, W, H))
            pc = cv2.perspectiveTransform(pa[None], Ma)[0]
            truth["poster"].append([round(float(v), 3) for x, y in pc for v in (x / W * 100, y / H * 100)])
            if hero:  # a hero walking left to right in front of the wall, back and forth
                hx = W * (0.5 + 0.45 * np.sin((t + hero_offset) * 2 * np.pi / 6))
                hy, s = H * 0.62, H / 1080
                cv2.ellipse(frame, (int(hx), int(hy - 210 * s)), (int(55 * s), int(60 * s)), 0, 0, 360, (60, 90, 190), -1)
                cv2.rectangle(frame, (int(hx - 70 * s), int(hy - 150 * s)), (int(hx + 70 * s), int(hy + 160 * s)), (50, 80, 170), -1)
                truth["hero"].append([round(v, 3) for v in ((hx - 70 * s) / W * 100, (hy - 270 * s) / H * 100,
                                                            (hx + 70 * s) / W * 100, (hy + 160 * s) / H * 100)])
            else:
                truth["hero"].append(None)
            k = 0
            if style in ("whip", "chaos") and prev_yaw is not None:
                # motion blur, as strong as the turn is fast: half the distance the picture moves per frame (a
                # 180-degree shutter), in this frame's px, so small and big renders look the same
                k = int(min(0.04 * W, 0.5 * fpx * np.radians(abs(yaw - prev_yaw))))
                if k > 2:
                    frame = cv2.blur(frame, (k, 1))
                else:
                    k = 0
            truth["blur"].append(k)
            if style == "chaos":  # light flicker
                frame = cv2.convertScaleAbs(frame, alpha=1.0 + 0.25 * np.sin(t * 23), beta=0)
            prev_yaw = yaw
            if light:  # strong lighting swings: a moving light pool plus overall exposure changes
                gx = np.linspace(-1, 1, W, dtype=np.float32)[None, :, None]
                g = 0.55 + 0.6 * (0.5 + 0.5 * np.sin(t * 2.3)) + 0.35 * np.sin(t * 1.7 + 3 * gx)
                frame = np.clip(frame.astype(np.float32) * g, 0, 255).astype(np.uint8)
            if noise:  # sensor grain
                rn = np.random.default_rng(seed * 1000 + i)
                frame = np.clip(frame.astype(np.float32) + rn.normal(0, noise, frame.shape), 0, 255).astype(np.uint8)
            if i in cut:  # a different room (hard cut away and back): the poster isn't in shot
                frame = cv2.resize(other, (W, H), interpolation=cv2.INTER_AREA)
                truth["poster"][-1] = None
            if i in fade:  # fade to black and back
                k2 = (i - fade.start + 1) / (len(fade) + 1)
                frame = (frame * abs(1 - 2 * k2)).astype(np.uint8)
            if i in flash:
                frame = np.zeros_like(frame)
            ff.stdin.write(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB).tobytes())
    finally:
        ff.stdin.close()
        ff.wait()
    out.with_suffix(".truth.json").write_text(json.dumps(truth))
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out")
    ap.add_argument("--secs", type=float, default=10)
    ap.add_argument("--fps", type=int, default=60)
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--style", default="handheld", choices=["smooth", "handheld", "whip", "zoom", "chaos", "roll", "zoom3"])
    ap.add_argument("--no-hero", action="store_true")
    ap.add_argument("--hero-offset", type=float, default=0.0, help="seconds into the hero's walk to start at")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--crf", type=int, default=23, help="compression (higher = worse; 40 = very blocky)")
    ap.add_argument("--noise", type=float, default=0.0, help="grain strength (pixel std-dev)")
    ap.add_argument("--plain", action="store_true", help="a plain low-texture poster")
    ap.add_argument("--light", action="store_true", help="strong lighting swings")
    ap.add_argument("--cut", help="A:B frames that show another room (hard cut and back)")
    ap.add_argument("--flash", help="A:B black frames")
    ap.add_argument("--fade", help="A:B fade to black and back")
    a = ap.parse_args()
    w, h = (int(v) for v in a.size.lower().split("x"))
    make(a.out, a.secs, a.fps, (w, h), a.style, not a.no_hero, a.seed, a.hero_offset, a.crf, a.noise, a.plain,
         a.light, a.cut, a.flash, a.fade)
