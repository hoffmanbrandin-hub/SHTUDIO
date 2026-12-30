"""vision.py - the Studio's picture smarts, OpenCV + numpy only (nothing extra to install):

    track_points(frames, points_pct, ref, ...)   -> follow 1-2 anchor points through the footage (like After Effects'
                                                     point tracker: a feature box matched inside a search box)
    vectorize(path, colours, detail)             -> a picture as a few flat-colour vector shapes (closed polygons)
    remove_background(path, mode, ...)           -> the same picture with its background made transparent

Tracking, the details: every frame, each point's small feature box is matched (normalised cross-correlation, so
lighting changes don't matter) inside a bigger search box around where the point is predicted to be. It matches
against the previous frame's look (handles slow changes in angle / size) but snaps back to the original look
whenever that still matches well (so it can't slowly drift off), Blender's two pattern-match modes combined.
A point that's covered rides along with the background ring around it; one that can't be found at all (blank
frame, out of shot) holds still until it's found again. Kept frames go to a temp file past KEEP_RAM (long takes).
"""
import itertools
import math
import tempfile

import cv2
import numpy as np

from common import imread, imwrite



# ---------------------------------------------------------------- frames kept for a second pass
KEEP_RAM = 256 * 2 ** 20  # bytes of frames kept in memory for tracking backwards; past that they go to a temp file


class _FrameStack:
    """Frames kept to be used again (tracking backwards from the reference frame): in memory up to KEEP_RAM, the
    rest in a temporary file on disk (deleted on close), so a long take can't eat all the memory."""

    def __init__(self, budget=None):
        self.mem, self.file, self.n, self.shape = [], None, 0, None
        self.budget = KEEP_RAM if budget is None else budget

    def append(self, f):
        if self.shape is None:
            self.shape = f.shape
        if f.shape != self.shape:
            raise ValueError("The footage changed size part way through.")
        if (len(self.mem) + 1) * f.nbytes <= self.budget:
            self.mem.append(f)
        else:
            if self.file is None:
                self.file = tempfile.TemporaryFile()
            self.file.seek((self.n - len(self.mem)) * f.nbytes)
            self.file.write(np.ascontiguousarray(f, np.uint8).tobytes())
        self.n += 1

    def __len__(self):
        return self.n

    def __getitem__(self, i):
        i = range(self.n)[i]  # negative indices, bounds
        if i < len(self.mem):
            return self.mem[i]
        size = int(np.prod(self.shape))
        self.file.seek((i - len(self.mem)) * size)
        return np.frombuffer(self.file.read(size), np.uint8).reshape(self.shape)

    def close(self):
        self.mem = []
        if self.file is not None:
            self.file.close()
            self.file = None


def _close(it):
    """Stop a frame source that's a generator (the Studio's reads frames from an ffmpeg pipe) as soon as tracking
    ends or fails, rather than whenever it's garbage-collected: the ffmpeg process ends right away."""
    close = getattr(it, "close", None)
    if close:
        close()


# ---------------------------------------------------------------- point tracking
# how well a lost point must match its look to count as found again. High on purpose: after a hard cut or a whip
# out of shot, a 0.6-0.8 match is usually a look-alike (a brick one over, a corner in another room), and a point
# that's sure of itself in the wrong place spoils the shot; a lost one just holds and shows as lost
REFIND = 0.85
def _match(img, tmpl, cx, cy, search):
    """Best match of tmpl around (cx, cy) within +-search px: (x, y, score), sub-pixel. Image is padded by caller."""
    th, tw = tmpl.shape
    x0, y0 = int(round(cx - tw / 2 - search)), int(round(cy - th / 2 - search))
    win = img[max(0, y0):y0 + th + 2 * search, max(0, x0):x0 + tw + 2 * search]
    if win.shape[0] < th + 2 or win.shape[1] < tw + 2:
        return cx, cy, -1.0
    if float(win.std()) < 2.0 or float(tmpl.std()) < 2.0:  # flat (blank frame / plain area): nothing to recognise
        return cx, cy, -1.0
    r = np.nan_to_num(cv2.matchTemplate(win, tmpl, cv2.TM_CCOEFF_NORMED), nan=-1.0, posinf=-1.0, neginf=-1.0)
    _, score, _, (bx, by) = cv2.minMaxLoc(r)

    def sub(a, b, c):  # parabola through three samples: the peak's offset from the middle one
        d = a - 2 * b + c
        return 0.0 if abs(d) < 1e-9 else 0.5 * (a - c) / d
    dx = sub(r[by, bx - 1], r[by, bx], r[by, bx + 1]) if 0 < bx < r.shape[1] - 1 else 0.0
    dy = sub(r[by - 1, bx], r[by, bx], r[by + 1, bx]) if 0 < by < r.shape[0] - 1 else 0.0
    return max(0, x0) + bx + dx + tw / 2, max(0, y0) + by + dy + th / 2, float(score)


def _patch(img, x, y, half):
    """The feature's look, sampled at the exact (sub-pixel) spot: rounding here would make the point slide."""
    return cv2.getRectSubPix(img, (2 * half + 1, 2 * half + 1), (float(x), float(y)))


def _smooth(v, sigma):
    """Light smoothing that keeps a steady move steady at both ends (mirror-extended, not edge-clamped)."""
    v = np.asarray(v, np.float64)
    r = int(3 * sigma) + 1
    if len(v) <= 2 * r + 1:
        return v
    ext = np.concatenate([2 * v[0] - v[r:0:-1], v, 2 * v[-1] - v[-2:-r - 2:-1]])
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    return np.convolve(ext, k / k.sum(), mode="valid")


def _follow(frames, start_xy, half, search, pad):
    """One point through a sequence of (padded) frames, starting exactly at start_xy in the first. -> [(x, y, ok)]
    Main method: a small cluster of corner details around the point, followed with optical flow (checked forwards
    and backwards); their combined move (shift + turn + size, RANSAC) carries the point, measured against where
    they started, so errors don't pile up. A wider ring of details (the background around it) is followed too:
    when something passes in front of the point, its edge drags the small cluster along, so if the point no longer
    looks like itself and the two disagree, the ring carries it until it shows again. Low-detail spots fall back
    to matching the feature box. Frames are used one at a time (any iterable)."""
    lk = dict(winSize=(15, 15), maxLevel=3, criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 0.01))
    it = iter(frames)
    first = next(it)
    p0 = np.float32(start_xy)
    R = half * 2  # the area the details come from
    key = _patch(first, *start_xy, half)  # the point's original look, to find it again after it's lost
    look = key  # its look the last time it was surely seen (follows slow changes of size / angle)

    def detect(img, at, r=None, n=60, ring=0):
        m = np.zeros_like(img)
        cv2.circle(m, (int(at[0]), int(at[1])), int(r or R), 255, -1)
        if ring:
            cv2.circle(m, (int(at[0]), int(at[1])), int(ring), 0, -1)
        f = cv2.goodFeaturesToTrack(img, maxCorners=n, qualityLevel=0.01, minDistance=3, mask=m, blockSize=5)
        return f.reshape(-1, 2) if f is not None else np.zeros((0, 2), np.float32)

    first_key = key

    def key_at(L):
        """The point's first look as it should appear now, turned / sized by L (2x2: the details' turn + size since
        the first frame). A corner looks like a corner at any size, so matching the unsized first look after a big
        zoom finds the corner but puts the point beside it (it sits a zoomed distance from the corner)."""
        if np.abs(L - np.eye(2)).max() < 0.08:
            return first_key
        try:
            Li = np.linalg.inv(L)
        except np.linalg.LinAlgError:
            return first_key
        c = np.float64([half, half])
        M = np.hstack([Li, (np.float64(p0) - Li @ c)[:, None]])
        return cv2.warpAffine(first, M, (2 * half + 1, 2 * half + 1), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                              borderMode=cv2.BORDER_REPLICATE)

    def likeness(img, x, y):
        """How much the spot (x, y) looks like the point (its first look or its latest sure look), -1..1."""
        p = _patch(img, x, y, half)
        if float(p.std()) < 2:
            return -1.0
        return max(float(cv2.matchTemplate(p, key, cv2.TM_CCOEFF_NORMED)[0, 0]),
                   float(cv2.matchTemplate(p, look, cv2.TM_CCOEFF_NORMED)[0, 0]))

    def looks_right(img, x, y):
        return likeness(img, x, y) > 0.6

    # the details, where they are in the first frame. A point on a plain area (a wall, a white disc) borrows the
    # nearest details around it: the area grows until there are enough (they move together with the point)
    for grow in (1, 2, 4, 8):
        ref = detect(first, p0, R * grow)
        if len(ref) >= 6:
            R = R * grow
            break
    if len(ref) < 6:
        return _follow_box(itertools.chain([first], it), start_xy, half, search)
    Rc = R * 5  # the ring around it
    cref = detect(first, p0, Rc, 120, R)
    cur, ccur, prev_img = ref.copy(), cref.copy(), first
    lost_run = 0
    A = Ac = np.float64([[1, 0, 0], [0, 1, 0]])
    off = np.zeros(2)
    pending = None  # a possible find of the covered point: (offset from the ring, frames it held)
    out = [(float(p0[0]), float(p0[1]), True)]

    def fit(r, n):
        """RANSAC shift+turn+size from the details' first positions r to now n -> (A, inlier mask) or (None, None)"""
        if len(r) < 4:
            return None, None
        M, inl = cv2.estimateAffinePartial2D(r, n, method=cv2.RANSAC, ransacReprojThreshold=1.5)
        if M is None or inl.sum() < 4:
            return None, None
        return M, inl.ravel() > 0

    for img in it:
        ok = False
        ctx_ok = False
        if len(cur) + len(ccur) >= 4 and float(img.std()) > 2:
            allp = np.vstack([cur, ccur]).astype(np.float32)
            nxt, st, _ = cv2.calcOpticalFlowPyrLK(prev_img, img, allp, None, **lk)
            back, st2, _ = cv2.calcOpticalFlowPyrLK(img, prev_img, nxt, None, **lk)
            good = (st.ravel() == 1) & (st2.ravel() == 1) & (np.linalg.norm(back - allp, axis=1) < 0.7)
            n = len(cur)
            g1, g2 = good[:n], good[n:]
            M, inl = fit(ref[g1], nxt[:n][g1])
            if M is not None:
                A, ok = M, True
                keep = g1.copy()
                keep[np.nonzero(g1)[0][~inl]] = False
                cur, ref = nxt[:n][keep], ref[keep]
            Mc, inlc = fit(cref[g2], nxt[n:][g2])
            if Mc is not None and inlc.sum() >= 6:
                Ac, ctx_ok = Mc, True
                keep = g2.copy()
                keep[np.nonzero(g2)[0][~inlc]] = False
                ccur, cref = nxt[n:][keep], cref[keep]
        key = key_at((Ac if ctx_ok else A)[:, :2])  # the first look, at the size / turn it has now
        x, y = A @ np.array([p0[0], p0[1], 1.0])
        far, carried = False, None
        if ctx_ok:
            # where the ring puts the point (plus the small steady offset between the two: the ring sits a little
            # further away, so parallax / lens bend shift it slightly)
            cx, cy = Ac @ np.array([p0[0], p0[1], 1.0]) + off
            far = math.hypot(x - cx, y - cy) > max(1.5, 0.25 * half)
            if far or not ok:
                # they disagree (or the cluster is lost): the ring wins unless the cluster's spot clearly looks more
                # like the point (it's on something moving, or the ring is what's confused)
                ll = likeness(img, x, y) if ok else -1.0
                lc = likeness(img, cx, cy)
                if lc + 0.15 >= ll:
                    # the ring carries it; the point counts as seen only if it looks like itself there (else it's
                    # covered: it waits there, and is searched for by its look, below)
                    x, y, ok = cx, cy, lc > 0.6
                    carried = (cx, cy)
                    A = Ac.copy()
                    A[:, 2] += off
                    cur = np.zeros((0, 2), np.float32)
                    ref = cur
            elif ok:
                off = 0.9 * off + 0.1 * (np.float64([x, y]) - (Ac @ np.array([p0[0], p0[1], 1.0])))
        if ok and len(cur) < 15 and looks_right(img, x, y):
            # top up with fresh details around where the point is now - only while the point looks like itself: if
            # something is passing in front, its details would be picked up and drag the point away with it
            new = detect(img, (x, y))
            if len(new):
                Ai = cv2.invertAffineTransform(A)
                cur = np.vstack([cur, new]).astype(np.float32)
                ref = np.vstack([ref, new @ Ai[:, :2].T + Ai[:, 2]]).astype(np.float32)
            if not far:  # surely the point (both agree): remember how it looks now
                look = _patch(img, x, y, half)
        if ctx_ok and len(ccur) < 50:
            new = detect(img, (x, y), Rc, 120, R)
            if len(new):
                Ai = cv2.invertAffineTransform(Ac)
                ccur = np.vstack([ccur, new]).astype(np.float32)[-200:]
                cref = np.vstack([cref, new @ Ai[:, :2].T + Ai[:, 2]]).astype(np.float32)[-200:]
        if not ok and carried:  # covered, but the ring around it still shows where it is: ride along with it.
            # Meanwhile look for it by its look nearby; a find counts only once it holds still against the ring for
            # 3 frames (a look-alike on something moving past - a player's edge - doesn't)
            fx, fy, sc = _match(img, key, x, y, search * 2)
            if sc < 0.7:
                fx, fy, sc = _match(img, look, x, y, search * 2)
            d = np.float64([fx - x, fy - y])
            if sc >= 0.7 and pending is not None and np.hypot(*(d - pending[0])) < 1.5:
                pending = (d, pending[1] + 1)
            else:
                pending = (d, 1) if sc >= 0.7 else None
            if pending and pending[1] >= 3 and np.hypot(*d) > 1.0:  # the ring had drifted: it's really here
                off = off + d
                x, y, ok = fx, fy, True
                A = Ac.copy()
                A[:, 2] += off
                cur = detect(img, (x, y))
                Ai = cv2.invertAffineTransform(A)
                ref = (cur @ Ai[:, :2].T + Ai[:, 2]).astype(np.float32) if len(cur) else cur
                pending = None
            lost_run = 0 if ok else lost_run + 1
            prev_img = img
        elif not ok:  # lost (covered / blank): hold. The details stay as they were in the last good frame, and each
            # new frame is compared with that one, so they're picked up again as soon as the picture comes back
            x, y = out[-1][:2]
            fx, fy, sc = _match(img, key, x, y, search * 3) if float(img.std()) > 2 else (x, y, -1.0)
            if sc < REFIND and float(img.std()) > 2:  # its latest look (after a change of size / angle)
                fx, fy, sc = _match(img, look, x, y, search * 3)
            if sc >= REFIND:  # found it again: the point is there now; restart the details around it
                A = A.copy()
                A[:, 2] += np.array([fx, fy]) - A @ np.array([p0[0], p0[1], 1.0])
                x, y = fx, fy
                cur = detect(img, (x, y))
                Ai = cv2.invertAffineTransform(A)
                ref = (cur @ Ai[:, :2].T + Ai[:, 2]).astype(np.float32) if len(cur) else cur
                Ac, off = A.copy(), np.zeros(2)
                ccur = detect(img, (x, y), Rc, 120, R)
                cref = (ccur @ Ai[:, :2].T + Ai[:, 2]).astype(np.float32) if len(ccur) else ccur
                ok = lost_run > 0  # recovered on this very frame
                prev_img = img
            lost_run = 0 if ok else lost_run + 1
        else:
            lost_run = 0
            prev_img = img
        out.append((float(x), float(y), ok))
    return out


def _follow_box(frames, start_xy, half, search):
    """Backup for a spot with little detail: match the feature box inside the search box each frame."""
    it = iter(frames)
    key = _patch(next(it), *start_xy, half)
    prev = key
    x, y = start_xy
    vx = vy = 0.0
    out = [(x, y, True)]
    for img in it:
        px, py = x + vx, y + vy  # predicted (keeps a fast, steady move inside the search box)
        kx, ky, ks = _match(img, key, px, py, search)
        qx, qy, qs = _match(img, prev, px, py, search)
        if ks >= 0.85 and ks >= qs:  # the original look still matches best: use it (no drift)
            nx, ny, ok = kx, ky, True
        elif qs >= 0.5:
            nx, ny, ok = qx, qy, True
        elif ks >= 0.6:
            nx, ny, ok = kx, ky, True
        else:  # lost (covered / out of shot): hold, keep looking next frame
            nx, ny, ok = x, y, False
        if ok:
            vx, vy = 0.6 * (nx - x) + 0.4 * vx, 0.6 * (ny - y) + 0.4 * vy
            x, y = nx, ny
            p = _patch(img, x, y, half)
            if p.shape == key.shape:
                prev = p
        else:
            vx = vy = 0.0
        out.append((x, y, ok))
    return out


def track_points(frames, points_pct, ref, feature_pct=3.0, on_progress=None):
    """frames: grey frames (scene frames start..end); points_pct: 1-2 [x%, y%] where the points are in frame `ref`.
    Tracks forward to the end and backward to the start. Returns the motion in the camera format, relative to
    frame 0 (zoom_pct, rot_deg, x_pct, y_pct: 1 point = position only; 2 points = + rotation and scale), each
    point's path in % of the frame, and how many frames each point was lost."""
    if not 1 <= len(points_pct) <= 2:
        raise ValueError("Use one or two track points.")
    pp = np.float64(points_pct).reshape(-1, 2)
    if not np.all(np.isfinite(pp)):
        raise ValueError("A track point isn't on the picture: place it again.")
    if len(pp) == 2 and np.hypot(*(pp[1] - pp[0])) < 0.5:  # on top of each other: no size or turn to measure
        raise ValueError("The two track points are on top of each other: move them apart.")
    # the frames are needed once per point and direction: kept in memory up to KEEP_RAM, the rest in a temp file
    # (a 3-minute take used to sit in memory whole, padded); each is padded only while it's being used
    keep = _FrameStack()
    it = iter(frames)
    try:
        for f in it:
            keep.append(f)
        if not len(keep):
            raise ValueError("No footage in that range.")
        ref = max(0, min(len(keep) - 1, int(ref)))
        h, w = keep[0].shape
        half = max(4, int(round(feature_pct / 100 * w / 2)))
        search = max(8, int(round(half * 2.5)))
        pad = half + search + 2
        done, work = [0], len(points_pct) * (len(keep) + 1)  # frames looked at so far / in all (for the progress bar)

        def padded(order):
            for i in order:
                done[0] += 1
                if on_progress and done[0] % 10 == 0:  # often, so the bar moves (and a stop asked for is quick)
                    on_progress(min(0.99, done[0] / work))
                yield cv2.copyMakeBorder(keep[i], pad, pad, pad, pad, cv2.BORDER_REPLICATE)
        paths, lost = [], []
        for k, (px, py) in enumerate(points_pct):
            start = (px / 100 * w + pad, py / 100 * h + pad)
            fwd = _follow(padded(range(ref, len(keep))), start, half, search, pad)
            back = _follow(padded(range(ref, -1, -1)), start, half, search, pad)
            pts = back[::-1][:-1] + fwd
            paths.append([(x - pad, y - pad) for x, y, _ in pts])
            lost.append(sum(1 for *_, ok in pts if not ok))
            if on_progress:
                on_progress((k + 1) / len(points_pct))
    finally:
        keep.close()
        _close(it)
    P = [np.float64(p) for p in paths]
    n = len(P[0])
    # a touch of smoothing against sub-pixel jitter; the frame the points were placed on stays exact
    for p in P:
        for c in (0, 1):
            s = _smooth(p[:, c], 0.8)
            s[ref] = p[ref, c]
            p[:, c] = s
    zoom, rot, xs, ys = [], [], [], []
    a0 = P[0][0]
    for i in range(n):
        if len(P) == 1:
            s, r = 1.0, 0.0
        else:
            d0, d1 = P[1][0] - P[0][0], P[1][i] - P[0][i]
            s = float(np.hypot(*d1) / max(1e-6, np.hypot(*d0)))
            r = math.atan2(d1[1], d1[0]) - math.atan2(d0[1], d0[0])
        c, sn = s * math.cos(r), s * math.sin(r)
        tx = P[0][i][0] - (c * a0[0] - sn * a0[1])  # frame-0 point a0 lands on point 0's position in frame i
        ty = P[0][i][1] - (sn * a0[0] + c * a0[1])
        zoom.append(s * 100)
        rot.append(math.degrees(r))
        xs.append(tx / w * 100)
        ys.append(ty / h * 100)
    rnd = lambda v: [round(float(x), 4) for x in v]  # noqa: E731
    return {"motion": {"zoom_pct": rnd(zoom), "rot_deg": rnd(rot), "x_pct": rnd(xs), "y_pct": rnd(ys)},
            "paths": [[[round(x / w * 100, 3), round(y / h * 100, 3)] for x, y in p] for p in P], "lost": lost}


# ---------------------------------------------------------------- picture -> vector shapes
def _bridge(outer, holes):
    """One polygon with holes, as a single outline: each hole is joined to the outer edge by a zero-width cut
    (the 'keyhole' trick), walked the other way round, so a normal fill leaves it empty."""
    poly = [tuple(p) for p in outer]
    for hole in holes:
        hole = [tuple(p) for p in hole]
        best = None
        for i, a in enumerate(poly[:: max(1, len(poly) // 200)]):
            i *= max(1, len(poly) // 200)
            for j, b in enumerate(hole):
                d = (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2
                if best is None or d < best[0]:
                    best = (d, i, j)
        _, i, j = best
        ring = hole[j:] + hole[:j] + [hole[j]]
        poly = poly[:i + 1] + ring + poly[i:]
    return poly


def vectorize(path, colours=6, detail=0.5, max_shapes=150):
    """A picture -> [{"color": "#rrggbb", "points": [[u, v], ...]}] (u, v in 0..1 of the picture), biggest first, so
    drawing them in order rebuilds the picture (smaller shapes sit on top). Transparent parts stay empty."""
    im = imread(str(path), cv2.IMREAD_UNCHANGED)
    if im is None:
        raise ValueError("Couldn't read that picture.")
    if im.ndim == 2:
        im = cv2.cvtColor(im, cv2.COLOR_GRAY2BGRA)
    elif im.shape[2] == 3:
        im = cv2.cvtColor(im, cv2.COLOR_BGR2BGRA)
    H0, W0 = im.shape[:2]
    k = min(1.0, 512 / max(H0, W0))
    im = cv2.resize(im, (max(1, int(W0 * k)), max(1, int(H0 * k))), interpolation=cv2.INTER_AREA)
    im = cv2.bilateralFilter(np.ascontiguousarray(im[..., :3]), 7, 40, 7), im[..., 3]
    rgb, alpha = im
    h, w = alpha.shape
    solid = alpha >= 128
    if solid.sum() < 16:
        raise ValueError("That picture is see-through: nothing to trace.")
    colours = int(max(2, min(16, colours)))
    data = rgb[solid].reshape(-1, 3).astype(np.float32)
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 1.0)
    _, labels, centres = cv2.kmeans(data, min(colours, len(data)), None, crit, 3, cv2.KMEANS_PP_CENTERS)
    lab = np.full((h, w), -1, np.int32)
    lab[solid] = labels.ravel()
    eps = (1.0 - max(0.0, min(1.0, detail))) * 2.5 + 0.4  # simplification, in px of the 512 copy
    min_area = (h * w) * 0.0004
    shapes = []
    kern = np.ones((3, 3), np.uint8)
    for c in range(len(centres)):
        m = ((lab == c) * 255).astype(np.uint8)
        m = cv2.morphologyEx(cv2.morphologyEx(m, cv2.MORPH_OPEN, kern), cv2.MORPH_CLOSE, kern)
        cs, hier = cv2.findContours(m, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
        if hier is None:
            continue
        b, g, r = (int(v) for v in centres[c])
        col = f"#{r:02x}{g:02x}{b:02x}"
        for i, cnt in enumerate(cs):
            if hier[0][i][3] != -1:  # a hole: added to its outer shape below
                continue
            area = cv2.contourArea(cnt)
            if area < min_area:
                continue
            outer = cv2.approxPolyDP(cnt, eps, True).reshape(-1, 2)
            holes = []
            j = hier[0][i][2]
            while j != -1:
                if cv2.contourArea(cs[j]) >= min_area:
                    holes.append(cv2.approxPolyDP(cs[j], eps, True).reshape(-1, 2))
                j = hier[0][j][0]
            if len(outer) < 3:
                continue
            poly = _bridge(outer, holes) if holes else [tuple(p) for p in outer]
            pts = [[round(float(x) / w, 4), round(float(y) / h, 4)] for x, y in poly]
            shapes.append((area, {"color": col, "points": pts + [pts[0]]}))
    shapes.sort(key=lambda s: -s[0])
    return [s for _, s in shapes[:max_shapes]]


# ---------------------------------------------------------------- background removal
def remove_background(path, out_path, mode="auto", colour=None, tolerance=30, soft=1.5):
    """Make the background transparent and save a PNG.
    auto  : the colour around the picture's edges, removed where it touches the edge (keeps the same colour
            inside the subject, e.g. white eyes on a white background)
    green : green screen (also takes the green tint off the edges)
    colour: every pixel close to `colour` ('#rrggbb'), anywhere
    tolerance 1-100 (how different a colour may be and still count), soft = edge feather in px."""
    im = imread(str(path), cv2.IMREAD_UNCHANGED)
    if im is None:
        raise ValueError("Couldn't read that picture.")
    if im.ndim == 2:
        im = cv2.cvtColor(im, cv2.COLOR_GRAY2BGRA)
    elif im.shape[2] == 3:
        im = cv2.cvtColor(im, cv2.COLOR_BGR2BGRA)
    bgr = im[..., :3]
    h, w = bgr.shape[:2]
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    tol = float(max(1, min(100, tolerance)))
    if mode == "green":
        b, g, r = (bgr[..., i].astype(np.float32) for i in range(3))
        greenness = g - np.maximum(r, b)  # how much greener than anything else
        bg = greenness > (60 - tol * 0.5)
        keep = np.where(bg, 0, 255).astype(np.uint8)
        # despill: pull leftover green on the edges down to the other channels
        spill = g > np.maximum(r, b)
        bgr = bgr.copy()
        bgr[..., 1] = np.where(spill, np.maximum(r, b), g).astype(np.uint8)
    else:
        if mode == "colour":
            c = str(colour or "#ffffff").lstrip("#")
            ref = cv2.cvtColor(np.uint8([[[int(c[4:6], 16), int(c[2:4], 16), int(c[0:2], 16)]]]), cv2.COLOR_BGR2LAB)
            ref = ref.reshape(3).astype(np.float32)
        else:
            edge = np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]])
            ref = np.median(edge, axis=0)
        close = (np.linalg.norm(lab - ref, axis=2) < tol * 0.9).astype(np.uint8)
        if mode == "auto":  # only the part of it that's connected to the picture's edge
            n, comp = cv2.connectedComponents(close, connectivity=4)
            border = set(np.unique(np.concatenate([comp[0], comp[-1], comp[:, 0], comp[:, -1]]))) - {0}
            close = np.isin(comp, list(border)).astype(np.uint8)
        keep = np.where(close > 0, 0, 255).astype(np.uint8)
    keep = cv2.morphologyEx(keep, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    if soft > 0:
        keep = cv2.GaussianBlur(keep, (0, 0), soft)
    a = np.minimum(im[..., 3], keep)
    if (a > 0).sum() < 0.005 * h * w:
        raise ValueError("That would remove everything: try a lower tolerance or another mode.")
    imwrite(str(out_path), np.dstack([bgr, a]))
    return out_path


# ---------------------------------------------------------------- surface (planar) tracking
LOCK_MARGIN = 64  # px around a surface that the per-frame lock looks at (the fine flow reaches ~30)
SURFACE_W = 960  # surfaces are tracked on a 960-wide copy: sub-pixel exact at 1080p, still quick


def _local_norm(img, r=15):
    """Each pixel relative to its neighbourhood's brightness and contrast (lighting-proof, outlier-local)."""
    f = img.astype(np.float32)
    mu = cv2.blur(f, (r, r))
    sd = np.sqrt(np.maximum(cv2.blur(f * f, (r, r)) - mu * mu, 0)) + 4.0
    return np.clip((f - mu) / sd * 40 + 128, 0, 255).astype(np.uint8)


def _quad_ok(q):
    """4 finite corners (px) making a convex, not-flat 4-sided shape."""
    q = np.asarray(q, np.float64)
    if q.shape != (4, 2) or not np.all(np.isfinite(q)) or np.abs(q).max() > 1e6:
        return False
    q32 = q.astype(np.float32).reshape(-1, 1, 2)
    return bool(cv2.isContourConvex(q32)) and cv2.contourArea(q32) >= 16


def _homog(src, dst):
    return cv2.getPerspectiveTransform(np.float32(src), np.float32(dst)).astype(np.float64)


def _apply_h(H, pts):
    p = np.c_[np.asarray(pts, np.float64), np.ones(len(pts))] @ H.T
    return p[:, :2] / p[:, 2:3]


def _shift(d):
    return np.array([[1, 0, d[0]], [0, 1, d[1]], [0, 0, 1]], np.float64)


def track_surface(frames, corners_pct, ref, anchors=None, on_progress=None, n_frames=None):
    """Follow a flat surface (a wall, sign, window, screen) marked by 4 corners in frame `ref`, through every frame,
    with full perspective (a homography per frame, like Mocha's planar tracker).

    How: lots of small details inside the surface are followed with optical flow (checked forwards and backwards);
    RANSAC turns them into the surface's perspective move, measured against where they were in `ref` (so errors
    don't add up, and people / things passing in front are outvoted). Then every frame is lined up once more with
    the surface's ORIGINAL look (the reference frame warped into place, compared detail by detail, sub-pixel,
    brightness-matched), which is what keeps it locked with no slow drift. Where only part of the surface agrees
    (someone in front), only shift / turn / size is corrected, so the hidden corners can't swing about.
    Fast moves: the flow starts from the camera's speed; if it still loses grip, the jump of the picture as a whole
    (phase correlation) is measured, and a smeared frame is matched against the original look smeared the same way
    (shift only, marked unsure). If it's lost anyway, the surface is searched for in the whole frame (ORB features)
    every frame or few, and found again as soon as it's sharp; the lost frames glide between the good frames either
    side. quality < 0.5 = unsure (a smear, mostly covered, lost), the Studio's orange slip marks.
    Frames before `ref` are kept for the backward pass (in memory up to KEEP_RAM, then a temp file); the rest stream.
    anchors: {frame_index: 4 corners in %} = hand corrections; tracking passes through them exactly.
    -> {"corners": [[x1, y1, ... x4, y4] in % per frame], "quality": [0..1 per frame], "lost": frames lost}"""
    ref = max(0, int(ref))
    it = iter(frames)
    head = _FrameStack()  # frames up to the reference one (kept for tracking backwards; long ones spill to disk)
    try:  # (the kept frames' temp file and the frame source are closed however this ends: done, error or stopped)
        for f in it:
            head.append(f)
            if len(head) > ref:
                break
        if len(head) <= ref:
            raise ValueError("The tracker's start frame is past the end of the footage.")
        return _track_surface(head, it, corners_pct, ref, anchors, on_progress, n_frames)
    finally:
        head.close()
        _close(it)


def _track_surface(head, it, corners_pct, ref, anchors, on_progress, n_frames):
    h, w = head[0].shape
    sc = np.float64([w / 100, h / 100])
    C = np.float64(corners_pct).reshape(4, 2) * sc  # the corners, px, in the reference frame
    if not _quad_ok(C):
        # (a crossed / folded shape used to track as "lost" on every frame without saying why)
        raise ValueError("The 4 corners must go round the surface in order, making a 4-sided shape that doesn't "
                         "cross over or fold in: drag them back into place.")
    # hand corrections: one that isn't a proper 4-sided shape (crossed, folded, squashed flat) is left out - it would
    # bend the frames around it, or can't be turned into a perspective at all
    anchors = {int(k): a for k, a in ((k, np.float64(v).reshape(4, 2) * sc) for k, v in (anchors or {}).items())
               if _quad_ok(a)}
    ref_img = head[ref]
    x0, y0 = np.floor(C.min(0)).astype(int) - 4
    x1, y1 = np.ceil(C.max(0)).astype(int) + 4
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
    if x1 - x0 < 1 or y1 - y0 < 1:
        raise ValueError("That surface is outside the picture on the tracker's start frame: move it into view.")
    if x1 - x0 < 12 or y1 - y0 < 12:
        raise ValueError("That surface is too small to track: make the 4 corners further apart.")
    lk = dict(winSize=(21, 21), maxLevel=4, criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 0.01))
    lk_fine = dict(winSize=(15, 15), maxLevel=1, criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 40, 0.001))

    def detect(img, poly):
        m = np.zeros(img.shape, np.uint8)
        cv2.fillPoly(m, [np.int32(np.round(poly))], 255)
        m = cv2.erode(m, np.ones((5, 5), np.uint8))
        f = cv2.goodFeaturesToTrack(img, maxCorners=500, qualityLevel=0.003, minDistance=4, mask=m, blockSize=5)
        return f.reshape(-1, 2) if f is not None else np.zeros((0, 2), np.float32)

    ref_pts = detect(ref_img, C)  # the surface's details as they look in the reference frame
    if len(ref_pts) < 12:
        raise ValueError("Not enough detail inside that surface to track: pick an area with some texture or edges.")

    # the surface's look as a set of ORB descriptors, so it can be found again anywhere in the frame after a whip,
    # a long cover-up or a big drift (flow and the lock only reach a few dozen px)
    orb = cv2.ORB_create(1000, fastThreshold=10)
    m = np.zeros(ref_img.shape, np.uint8)
    cv2.fillPoly(m, [np.int32(np.round(C))], 255)
    kp, ref_des = orb.detectAndCompute(ref_img, m)
    ref_kp = np.float32([k.pt for k in kp]) if kp else np.zeros((0, 2), np.float32)
    matcher = cv2.BFMatcher(cv2.NORM_HAMMING)
    area0 = cv2.contourArea(np.float32(C))

    def sane(H):
        """A believable surface: finite, corners in a convex quad, not shrunk / blown up past reason."""
        if H is None or not np.all(np.isfinite(H)):
            return False
        q = _apply_h(H, C).astype(np.float32)
        if not np.all(np.isfinite(q)) or not cv2.isContourConvex(q.reshape(-1, 1, 2)):
            return False
        a = cv2.contourArea(q)
        return 0.05 * area0 < a < 20 * area0 and np.all(np.abs(q) < 4 * max(w, h))

    def spread(pts, H):
        """How much of the surface (as placed by H) the points span, 0..1 (their outline's area / the surface's)."""
        if len(pts) < 3:
            return 0.0
        a = cv2.contourArea(cv2.convexHull(np.float32(pts)))
        return min(1.0, a / max(1.0, cv2.contourArea(_apply_h(H, C).astype(np.float32))))

    def steady(Ha, Hb):
        """Is Ha's shape of the surface close to Hb's (position aside)? Between two frames a surface's shape
        barely changes; a flow answer that bends it a lot is a smeared / confused one."""
        a, b = _apply_h(Ha, C), _apply_h(Hb, C)
        a, b = a - a.mean(0), b - b.mean(0)
        return np.abs(a - b).max() < 0.08 * np.abs(b).max() + 2

    def jump(a, b, quad):
        """How far the picture around quad moved from frame a to frame b as a whole (px), or None if unclear."""
        lo, hi = quad.min(0), quad.max(0)
        pad = np.maximum(hi - lo, 120)
        x0, y0 = np.clip(np.floor(lo - pad), 0, [w, h]).astype(int)
        x1, y1 = np.clip(np.ceil(hi + pad), 0, [w, h]).astype(int)
        if x1 - x0 < 64 or y1 - y0 < 64:
            return None
        pa = cv2.resize(a[y0:y1, x0:x1], None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA).astype(np.float32)
        pb = cv2.resize(b[y0:y1, x0:x1], (pa.shape[1], pa.shape[0]), interpolation=cv2.INTER_AREA).astype(np.float32)
        win = cv2.createHanningWindow((pa.shape[1], pa.shape[0]), cv2.CV_32F)
        (dx, dy), resp = cv2.phaseCorrelate(pa, pb, win)
        d = np.float64([dx, dy]) * 2
        return d if resp > 0.08 and np.hypot(*d) < 0.15 * w else None  # (a jump past that is a mismatch)

    def blur_line(img, v):
        """img smeared along v (px), like a camera moving that far while the shutter is open."""
        L = float(np.hypot(*v))
        n = int(np.ceil(L)) | 1
        k = np.zeros((n, n), np.float32)
        c, u = n // 2, np.float64(v) / 2
        a, b = np.round((c - u) * 16).astype(int), np.round((c + u) * 16).astype(int)  # 1/16 px steps
        cv2.line(k, (int(a[0]), int(a[1])), (int(b[0]), int(b[1])), 1.0, 1, cv2.LINE_AA, shift=4)
        return cv2.filter2D(img, -1, k / max(1e-6, k.sum()), borderType=cv2.BORDER_REPLICATE)

    def lock_smeared(img, H0, move):
        """lock() for a frame smeared by a fast move: details can't be placed exactly along a smear, so instead the
        whole surface's original look, smeared the same way, is slid over the frame to where it fits best (a shift
        only; the shape comes from the flow, and the next sharp frame fixes the rest). -> (H, quality) or (None, 0)"""
        q = _apply_h(H0, C)
        if not np.all(np.isfinite(q)):
            return None, 0.0
        L = float(np.hypot(*move))
        S = int(max(12, 0.35 * L))  # how far to look (px)
        x0, y0 = np.clip(np.floor(q.min(0)), 0, [w, h]).astype(int)
        x1, y1 = np.clip(np.ceil(q.max(0)), 0, [w, h]).astype(int)
        if x1 - x0 < 24 or y1 - y0 < 24:
            return None, 0.0
        sx0, sy0 = max(0, x0 - S), max(0, y0 - S)
        win = img[sy0:min(h, y1 + S), sx0:min(w, x1 + S)]
        Tm = np.array([[1, 0, -x0], [0, 1, -y0], [0, 0, 1]], np.float64)
        pred = cv2.warpPerspective(ref_img, Tm @ H0, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR,
                                   borderMode=cv2.BORDER_REPLICATE)
        if win.shape[0] <= pred.shape[0] or win.shape[1] <= pred.shape[1] or float(pred.std()) < 2:
            return None, 0.0
        best = (-2.0, None, 0, 0, 0.0)
        # how much is the frame smeared? none, half, all or more of the move - whichever fits best (a
        # 180-degree shutter smears about half the move; a game's motion blur often all of it)
        for f in (0.0, 0.5, 1.0, 1.5):
            pb = blur_line(pred, np.float64(move) * f) if f else pred
            r = cv2.matchTemplate(win, pb, cv2.TM_CCOEFF_NORMED)
            r = np.nan_to_num(r, nan=-1.0)
            _, sc, _, (bx, by) = cv2.minMaxLoc(r)
            if sc > best[0]:
                best = (sc, r, bx, by, f)
        sc, r, bx, by, _ = best
        if r is None or sc < 0.6:
            return None, 0.0
        fbest = best[4]
        # a fast turn also changes the surface's size a little (it swings towards / away from the lens): try a touch
        # bigger and smaller around its middle too
        m = q.mean(0)
        for z in (0.96, 1.04):
            Z = np.array([[z, 0, m[0] * (1 - z)], [0, z, m[1] * (1 - z)], [0, 0, 1]])
            pz = cv2.warpPerspective(ref_img, Tm @ Z @ H0, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR,
                                     borderMode=cv2.BORDER_REPLICATE)
            rz = np.nan_to_num(cv2.matchTemplate(win, blur_line(pz, np.float64(move) * fbest) if fbest else pz,
                                                 cv2.TM_CCOEFF_NORMED), nan=-1.0)
            _, scz, _, (bxz, byz) = cv2.minMaxLoc(rz)
            if scz > sc + 0.005:
                sc, r, bx, by, H0 = scz, rz, bxz, byz, Z @ H0

        def sub(a, b, c):  # parabola through three samples: the peak's offset from the middle one
            d = a - 2 * b + c
            return 0.0 if abs(d) < 1e-9 else 0.5 * (a - c) / d
        dx = sub(r[by, bx - 1], r[by, bx], r[by, bx + 1]) if 0 < bx < r.shape[1] - 1 else 0.0
        dy = sub(r[by - 1, bx], r[by, bx], r[by + 1, bx]) if 0 < by < r.shape[0] - 1 else 0.0
        t = np.float64([sx0 + bx + dx - x0, sy0 + by + dy - y0])
        H = np.array([[1, 0, t[0]], [0, 1, t[1]], [0, 0, 1]], np.float64) @ H0
        # trust: how well it fits, but always under the slip line (0.5): a smeared frame can't be pinned exactly, so
        # the Studio marks it as unsure
        return (H / H[2, 2], float(np.clip((sc - 0.6) / 0.3, 0, 1)) * 0.45) if sane(H) else (None, 0.0)

    def lock(img, H0):
        """Line the frame up with the surface's ORIGINAL look: the reference frame is warped to where the surface
        is thought to be (H0), the leftover shift of each detail between that and the real frame is measured
        (sub-pixel, checked both ways), and RANSAC turns it into a correction, outvoting anything in front of the
        surface. Twice. -> (H, quality 0..1) or (None, 0)"""
        H = H0
        q = 0.0
        # only the surface and a margin are looked at (the margin is well past what the fine flow can reach), so a
        # surface covering part of the frame costs part of the work
        box = np.vstack([_apply_h(H0, C), _apply_h(H0, ref_pts)])
        if not np.all(np.isfinite(box)):
            return None, 0.0
        x0, y0 = np.clip(np.floor(box.min(0)) - LOCK_MARGIN, 0, [w, h]).astype(int)
        x1, y1 = np.clip(np.ceil(box.max(0)) + LOCK_MARGIN, 0, [w, h]).astype(int)
        if x1 - x0 < 32 or y1 - y0 < 32:
            return None, 0.0
        off = np.float32([x0, y0])
        Tm = np.array([[1, 0, -x0], [0, 1, -y0], [0, 0, 1]], np.float64)
        img_n = _local_norm(img[y0:y1, x0:x1])
        for _ in range(2):
            pred = cv2.warpPerspective(ref_img, Tm @ H, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR,
                                       borderMode=cv2.BORDER_REPLICATE)
            # both judged against their own neighbourhood (local contrast): light changes cancel out, and something
            # dark in front of one part can't upset the rest
            pred_n = _local_norm(pred)
            p0 = _apply_h(H, ref_pts).astype(np.float32)
            inside = (p0[:, 0] >= 2) & (p0[:, 1] >= 2) & (p0[:, 0] < w - 3) & (p0[:, 1] < h - 3)
            p0 = p0[inside]
            if len(p0) < 12:
                return None, 0.0
            p1, st, _ = cv2.calcOpticalFlowPyrLK(pred_n, img_n, p0 - off, None, **lk_fine)
            pb, st2, _ = cv2.calcOpticalFlowPyrLK(img_n, pred_n, p1, None, **lk_fine)
            p1, pb = p1 + off, pb + off
            good = (st.ravel() == 1) & (st2.ravel() == 1) & (np.linalg.norm(pb - p0, axis=1) < 0.3)
            if good.sum() < 12:
                return None, 0.0
            Hc, inl = cv2.findHomography(p0[good], p1[good], cv2.RANSAC, 0.75)
            if Hc is None or inl.sum() < 12:
                return None, 0.0
            cov = spread(p0[good][inl.ravel() > 0], H)
            if cov < 0.35:
                # the details that agree sit in one part of the surface (the rest is covered): a full perspective
                # fit would swing the far corners about, so only shift / turn / size is corrected
                M, inl = cv2.estimateAffinePartial2D(p0[good], p1[good], method=cv2.RANSAC, ransacReprojThreshold=0.75)
                if M is None or inl.sum() < 12:
                    return None, 0.0
                Hc = np.vstack([M, [0, 0, 1]])
            H = Hc @ H
            H = H / H[2, 2]
            # share of the surface's details that agree, less when they only cover a corner of it
            q = float(inl.sum()) / max(1, len(p0)) * min(1.0, 0.4 + cov)
        if not sane(H):
            return None, 0.0
        return H, min(1.0, q * 1.6) * looks_alike(img, H)

    typical = [None]  # how alike a good lock usually looks (slowly forgets: the angle / size drift over a take)

    def looks_alike(img, H):
        """A last check of a lock: does the surface, as placed, actually look like its original look? A lock caught
        one brick / tile over (repeating texture) agrees with itself but looks less alike than usual. -> 0..1, to
        scale the quality by"""
        q = _apply_h(H, C)
        x0, y0 = np.clip(np.floor(q.min(0)), 0, [w, h]).astype(int)
        x1, y1 = np.clip(np.ceil(q.max(0)), 0, [w, h]).astype(int)
        if x1 - x0 < 16 or y1 - y0 < 16:
            return 1.0
        Tm = np.array([[1, 0, -x0], [0, 1, -y0], [0, 0, 1]], np.float64)
        pred = cv2.warpPerspective(ref_img, Tm @ H, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR,
                                   borderMode=cv2.BORDER_REPLICATE)
        r = float(cv2.matchTemplate(_local_norm(img[y0:y1, x0:x1]), _local_norm(pred), cv2.TM_CCOEFF_NORMED)[0, 0])
        t = typical[0] = r if typical[0] is None else max(r, typical[0] * 0.99)
        return float(np.clip((r / max(t, 1e-3) - 0.55) / 0.2, 0, 1))

    def relocate(img):
        """Find the surface again anywhere in the frame (ORB descriptors vs the reference look), then lock onto
        it. -> (H, quality) or (None, 0)"""
        if ref_des is None or len(ref_kp) < 12:
            return None, 0.0
        kp, des = orb.detectAndCompute(img, None)
        if des is None or len(kp) < 12:
            return None, 0.0
        pairs = matcher.knnMatch(ref_des, des, k=2)
        good = [p[0] for p in pairs if len(p) == 2 and p[0].distance < 0.8 * p[1].distance]
        if len(good) < 12:
            return None, 0.0
        a = ref_kp[[g.queryIdx for g in good]]
        b = np.float32([kp[g.trainIdx].pt for g in good])
        Hr, inl = cv2.findHomography(a, b, cv2.RANSAC, 3.0)
        if not sane(Hr) or inl.sum() < 10:
            return None, 0.0
        return lock(img, Hr / Hr[2, 2])

    def run(seq, start_H, tick=None):
        """Track through seq, any iterable of (index, frame) whose first item is the reference frame (or an anchor)
        -> [(H, quality, ok)] for each frame. Frames are used one at a time and not kept (long takes stay light)."""
        seq = iter(seq)
        _, first = next(seq)
        H = start_H
        H_last = H  # the frame before's answer (for the camera's speed)
        H_sharp = H  # the last answer from a locked frame (its shape is trusted)
        cur = detect(first, _apply_h(H, C))
        refp = _apply_h(np.linalg.inv(H), cur).astype(np.float32)
        prev = first
        out = [(H, 1.0, True)]
        bad = 0  # frames in a row without a good lock
        vel = np.zeros(2)  # how far the surface moved last frame (px)
        was_sharp = True  # the last frame was fully locked (not smeared / lost)
        unsettled = 0  # frames left in which only a strong match counts as sure (after a smear or a loss)
        for k, (idx, img) in enumerate(seq, 1):
            if tick and k % 10 == 0:
                tick(k)
            if idx in anchors:  # a hand correction: exactly there, and fresh details from here on
                H_last, H = H, _homog(C, anchors[idx])
                cur = detect(img, anchors[idx])
                refp = _apply_h(np.linalg.inv(H), cur).astype(np.float32)
                out.append((H, 1.0, True))
                prev, bad, H_sharp, vel = img, 0, H, np.zeros(2)
                continue
            # where the surface should be if the camera keeps its speed: a starting guess for the flow (a fast
            # pan then stays inside its reach) and a fallback when the flow fails (a smeared whip)
            Hv = H @ np.linalg.inv(H_last) @ H if bad == 0 else _shift(vel) @ H
            Hv = Hv / Hv[2, 2] if sane(Hv) else H
            Hk = None
            if len(cur) >= 8 and float(img.std()) > 2:
                # optical flow assumes steady brightness: match this frame's brightness / contrast to the previous
                # one first (a light change or exposure shift then can't throw it)
                m0, s0 = cv2.meanStdDev(prev)
                m1, s1 = cv2.meanStdDev(img)
                g = float(s0[0][0]) / max(1e-3, float(s1[0][0]))
                img_n = cv2.convertScaleAbs(img, alpha=g, beta=float(m0[0][0]) - g * float(m1[0][0]))
                c32 = cur.astype(np.float32)
                guess = _apply_h(Hv @ np.linalg.inv(H), c32).astype(np.float32)
                nxt, st, _ = cv2.calcOpticalFlowPyrLK(prev, img_n, c32, guess, flags=cv2.OPTFLOW_USE_INITIAL_FLOW, **lk)
                back, st2, _ = cv2.calcOpticalFlowPyrLK(img_n, prev, nxt, c32.copy(), flags=cv2.OPTFLOW_USE_INITIAL_FLOW, **lk)
                good = (st.ravel() == 1) & (st2.ravel() == 1) & (np.linalg.norm(back - cur, axis=1) < 0.6)
                if good.sum() >= 8:
                    Hk, inl = cv2.findHomography(refp[good], nxt[good], cv2.RANSAC, 2.0)
                    if sane(Hk) and inl.sum() >= 8 and steady(Hk, H):
                        keep = good.copy()
                        keep[np.nonzero(good)[0][inl.ravel() == 0]] = False
                        cur, refp = nxt[keep], refp[keep]
                    else:
                        Hk = None
            if Hk is None and float(img.std()) > 2:
                # the flow lost its grip (a sudden flick, a heavy smear): measure how far the picture around the
                # surface jumped as a whole (phase correlation, which a smear barely upsets) and start from there
                d = jump(prev, img, _apply_h(H, C))
                if d is not None:
                    Hv = _shift(d) @ H
            H0 = Hk if Hk is not None else Hv
            ctr = _apply_h(H, C).mean(0)
            move = _apply_h(H0, C).mean(0) - ctr
            smeared = False
            Hl, q = lock(img, H0)
            if Hl is None and Hk is not None:  # also try from the steady-speed guess
                Hl, q = lock(img, Hv)
                H0 = Hv
            if Hl is not None and not was_sharp and np.abs(_apply_h(Hl, C) - _apply_h(H0, C)).max() > 3:
                # coming out of a smear / a loss, the lock had to pull a long way from the guess: it may have settled
                # on the wrong spot, so this frame counts as unsure; the next one confirms it
                q = min(q, 0.45)
            if (Hl is None or q < 0.5) and np.hypot(*move) > 3:  # a fast move: the frame is likely smeared
                # the flow's idea of the shape goes wrong in a smear: keep the last sharp shape, moved to where the flow
                # says the surface is now
                Hs, qs = lock_smeared(img, _shift(_apply_h(H0, C).mean(0) - _apply_h(H_sharp, C).mean(0)) @ H_sharp, move)
                if Hs is not None and qs >= 0.1 and (Hl is None or qs > q):
                    Hl, q, smeared = Hs, qs, True
            if Hl is None and (bad < 8 or bad % 4 == 0):  # lost: look for it everywhere
                Hr, qr = relocate(img)
                if Hr is not None and qr > q:
                    Hl, q = Hr, qr
            ok = True
            if Hl is not None and (q >= 0.25 or smeared):
                H_new = Hl
            elif Hk is not None and np.hypot(*move) > 3:  # fast and unsure: the last sharp shape, carried by the flow
                H_new, q = _shift(_apply_h(Hk, C).mean(0) - _apply_h(H_sharp, C).mean(0)) @ H_sharp, 0.2
            elif Hk is not None:
                H_new, q = Hk, 0.2
            else:  # lost: coast on at the speed it had (slowing down, so a long loss ends up holding still), and
                # look again next frame (from the last good frame's details)
                H_new, q, ok = _shift(vel) @ H, 0.0, False
                vel = vel * 0.8
            locked = Hl is not None and (q >= 0.5 or (smeared and q >= 0.2))
            was_sharp = Hl is not None and not smeared and q >= 0.25
            bad = 0 if locked else bad + 1
            if locked:
                H_sharp = Hl  # a trusted shape (a good smeared lock only changes it by a small, checked size step)
            if ok:
                fresh = locked and np.linalg.norm(_apply_h(H_new, C) - _apply_h(H0, C), axis=1).max() > 6
                if fresh:  # found again far from where the flow had it: its details are wrong, start them afresh
                    cur = np.zeros((0, 2), np.float32)
                    refp = cur
                v = _apply_h(H_new, C).mean(0) - ctr
                if q < 0.9:  # an unsure answer can't change the camera's speed by more than a real camera could
                    dv = v - vel
                    lim = 4.0 + 0.3 * float(np.hypot(*vel))
                    v = vel + dv * min(1.0, lim / max(1e-6, float(np.hypot(*dv))))
                vel = v
                H_last, H = H, H_new
                if len(cur) < 20 or (np.hypot(*move) < 6 and (len(cur) < 60 or k % 15 == 0)):
                    # top up the details inside where the surface is now (not while it's smeared by a fast move:
                    # those wouldn't be found in the next sharp frame)
                    new = detect(img, _apply_h(H, C))
                    if len(new):
                        cur = np.vstack([cur, new]).astype(np.float32)[-500:]
                        refp = np.vstack([refp, _apply_h(np.linalg.inv(H), new)]).astype(np.float32)[-500:]
                prev = img
            else:
                H_last, H = H_new, H_new
            # for a few frames after a smear or a loss, a middling match may be the wrong spot: it's shown as unsure
            # (only the mark changes, not the tracking)
            unsettled = max(0, unsettled - 1) if locked else 5
            out.append((H, min(q, 0.45) if unsettled and q < 0.85 else q, ok))
        return out

    I = np.eye(3)
    total = n_frames or len(head)
    # the backward pass ticks the progress too (it used to sit at 0% through it: a start frame late in a long take)
    back_tick = (lambda k: on_progress(min(0.99, k / max(total, len(head) + 1)))) if on_progress else None
    back = run(((i, head[i]) for i in range(ref, -1, -1)), I, back_tick)[::-1]  # reference frame back to the first
    if on_progress:
        on_progress(len(head) / max(total, len(head) + 1))
    nb = len(head)
    head.close()  # the frames before the reference aren't needed any more
    fwd_frames = ((i, f) for i, f in enumerate(itertools.chain([ref_img], it), ref))  # streamed, not stored
    tick = (lambda k: on_progress(min(0.99, (nb + k) / max(total, nb + k + 1)))) if on_progress else None
    fwd = run(fwd_frames, I, tick)
    res = back[:-1] + fwd
    if on_progress:
        on_progress(1.0)
    pts = np.array([_apply_h(H, C) for H, _, _ in res])  # frames x 4 x 2
    ok = np.array([o and q >= 0.2 for _, q, o in res], bool)
    good = np.array([o and q >= 0.5 for _, q, o in res], bool)
    # frames where it was lost or is just guessing (a whip, a full cover-up): glide straight from the last usable
    # frame to the next one, rather than freezing / wandering and then jumping (their quality stays as it was)
    i = 0
    while i < len(pts):
        if ok[i]:
            i += 1
            continue
        j = i
        while j < len(pts) and not ok[j]:
            j += 1
        a, b = i - 1, j  # the good frames either side (if any)
        for k in range(i, j):
            if a >= 0 and b < len(pts):
                t = (k - a) / (b - a)
                pts[k] = pts[a] * (1 - t) + pts[b] * t
            elif a >= 0:
                pts[k] = pts[a]
            elif b < len(pts):
                pts[k] = pts[b]
        i = j
    # a stray frame or three between strong matches (just after a whip, mostly): where the guess jumps off the straight
    # path between them, the path is the better answer (they stay marked unsure)
    qs = [q for _, q, _ in res]
    i = 1
    while i < len(pts):
        if qs[i] >= 0.5 or qs[i - 1] < 0.85:
            i += 1
            continue
        j = i
        while j < len(pts) and qs[j] < 0.5:
            j += 1
        if j < len(pts) and j - i <= 3 and qs[j] >= 0.85 and not any(f in anchors or f == ref for f in range(i, j)):
            for k in range(i, j):
                t = (k - i + 1) / (j - i + 1)
                path = pts[i - 1] * (1 - t) + pts[j] * t
                if np.abs(pts[k] - path).max() > 3:
                    pts[k] = path
        i = j + 1
    # a whisper of smoothing against sub-pixel jitter, only within runs of good frames (so a jump back on target
    # after a loss isn't smeared into its neighbours); the reference / corrected frames stay exact
    fixed = {ref, *anchors}
    i = 0
    while i < len(pts):
        j = i
        while j < len(pts) and good[j] == good[i]:
            j += 1
        if good[i] and j - i > 7:
            seg = pts[i:j]
            for jj in range(4):
                for c in (0, 1):
                    sm = _smooth(seg[:, jj, c], 0.5)
                    for f in fixed:
                        if i <= f < j:
                            sm[f - i] = seg[f - i, jj, c]
                    seg[:, jj, c] = sm
        i = j
    pct = pts / sc
    return {"corners": [[round(float(v), 4) for v in p.ravel()] for p in pct],
            "quality": [round(q, 3) for _, q, _ in res], "lost": sum(1 for *_, ok in res if not ok)}


def picture_cuts(video, start=0.0, end=None):
    """Hard cuts in a video (for footage without a Dolly camera): the moments, in the video's own seconds, where one
    frame to the next changes far more than the frames around it."""
    import subprocess
    w, h = 64, 36
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS) or 60
    cap.release()
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{start:.4f}", *(["-t", f"{end - start:.4f}"] if end else []),
           "-i", str(video), "-an", "-vf", f"scale={w}:{h}:flags=area,format=gray", "-f", "rawvideo", "-"]
    raw = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
    f = np.frombuffer(raw[:len(raw) // (w * h) * (w * h)], np.uint8).reshape(-1, w * h).astype(np.float32)
    if len(f) < 3:
        return []
    d = np.abs(np.diff(f, axis=0)).mean(1)
    f = f - f.mean(1, keepdims=True)
    f /= np.linalg.norm(f, axis=1, keepdims=True) + 1e-6
    alike = (f[1:] * f[:-1]).sum(1)
    out = []
    for i in range(len(d)):
        near = np.r_[d[max(0, i - 5):i], d[i + 1:i + 6]]
        if d[i] > 8 and d[i] > 3 * np.median(near) and alike[i] < 0.6 and (not out or i + 1 - out[-1] > 5):
            out.append(i + 1)
    return [round(start + i / fps, 4) for i in out]
