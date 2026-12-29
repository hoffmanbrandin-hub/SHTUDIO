// Studio core: the motion maths (eases, keyframes, transforms, camera). The page draws previews AND renders with
// them. scene.py keeps the same keyframe maths for the CapCut export and the font builder:
// tests/test_studio_core.py runs this file with Node and compares the two, so they can't drift apart.
// Pure functions only: no page and no global scene, so they can run anywhere.

// Retuned Dec 2026 to read clearly on screen (same formulas in scene.py):
// back = a ~12% overshoot that settles; elastic = a damped spring (overshoot ~25%, about 2 wobbles).
export function back(t, s = 1.9) {
  t -= 1;
  return t * t * ((s + 1) * t + s) + 1;
}
export function elastic(t) {
  if (t <= 0 || t >= 1) return t <= 0 ? 0 : 1;
  return 1 - Math.exp(-6 * t) * Math.cos(4.5 * Math.PI * t);
}
export function bounce(t) {
  const n = 7.5625,
    d = 2.75;
  if (t < 1 / d) return n * t * t;
  if (t < 2 / d) return n * (t -= 1.5 / d) * t + 0.75;
  if (t < 2.5 / d) return n * (t -= 2.25 / d) * t + 0.9375;
  return n * (t -= 2.625 / d) * t + 0.984375;
}
export const EASES = {
  linear: (t) => t,
  in: (t) => t ** 4, // quart: a clear, slow start
  out: (t) => 1 - (1 - t) ** 4, // quart: snappy then gentle landing
  inout: (t) => (t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2),
  back, // overshoot then settle: "pop"
  elastic, // springy wobble
  bounce,
  hold: (t) => (t < 1 ? 0 : 1),
};
export const EASE_NAMES = {
  linear: "linear",
  in: "ease in",
  out: "ease out",
  inout: "ease in-out",
  back: "pop (overshoot)",
  elastic: "elastic",
  bounce: "bounce",
  hold: "hold (jump)",
};
// A custom ease from the curve editor: "cb:x1,y1,x2,y2" (a CSS-style cubic-bezier). Same maths as scene.py.
export function parseCurve(name) {
  if (typeof name !== "string" || !name.startsWith("cb:")) return null;
  const v = name.slice(3).split(",").map(Number);
  if (v.length !== 4 || !v.every(Number.isFinite)) return null;
  const c = (x, lo, hi) => Math.min(hi, Math.max(lo, x));
  return [c(v[0], 0, 1), c(v[1], -2, 3), c(v[2], 0, 1), c(v[3], -2, 3)];
}
const bez = (a, c, u) => 3 * a * u * (1 - u) ** 2 + 3 * c * u * u * (1 - u) + u ** 3;
export function bezierEase([x1, y1, x2, y2], t) {
  let lo = 0, hi = 1;
  for (let i = 0; i < 40; i++) {
    const mid = (lo + hi) / 2;
    if (bez(x1, x2, mid) < t) lo = mid;
    else hi = mid;
  }
  return bez(y1, y2, (lo + hi) / 2);
}
export const ease = (name, t) => {
  t = Math.min(1, Math.max(0, t));
  const c = parseCurve(name);
  return c ? bezierEase(c, t) : (EASES[name] || EASES.linear)(t);
};

export function valueAt(keys, t, dflt) {
  if (!keys || !keys.length) return dflt;
  const k = [...keys].sort((a, b) => a[0] - b[0]);
  if (t <= k[0][0]) return k[0][1];
  for (let i = 1; i < k.length; i++) {
    if (t <= k[i][0]) {
      const f = (t - k[i - 1][0]) / Math.max(k[i][0] - k[i - 1][0], 1e-9);
      return k[i - 1][1] + (k[i][1] - k[i - 1][1]) * ease(k[i][2], f);
    }
  }
  return k[k.length - 1][1];
}
export function state(L, t) {
  const k = L.keys || {},
    r = L.rest || {};
  const [ax, ay] = L.anchor || [50, 50];
  return {
    x: valueAt(k.x, t, ax),
    y: valueAt(k.y, t, ay),
    scale: valueAt(k.scale, t, r.scale ?? 1),
    rot: valueAt(k.rot, t, r.rot ?? 0),
    opacity: valueAt(k.opacity, t, r.opacity ?? 1),
    sx: valueAt(k.sx, t, r.sx ?? 1), // stretch (width)
    sy: valueAt(k.sy, t, r.sy ?? 1), // stretch (height)
    kx: valueAt(k.kx, t, r.kx ?? 0), // skew ° (slant sideways)
    ky: valueAt(k.ky, t, r.ky ?? 0), // skew ° (slant up/down)
    tx: valueAt(k.tx, t, r.tx ?? 0), // 3D tilt ° (top edge leans away / toward, in perspective)
    ty: valueAt(k.ty, t, r.ty ?? 0), // 3D tilt ° (turns left / right, in perspective)
  };
}
const RAD = Math.PI / 180;
// The layer's 2x2 matrix [a, b, c, d] = rotate · skew · (scale × stretch); x' = a·x + b·y, y' = c·x + d·y.
export function localMat(st) {
  const sx = st.scale * (st.sx ?? 1),
    sy = st.scale * (st.sy ?? 1);
  const tx = Math.tan((st.kx || 0) * RAD),
    ty = Math.tan((st.ky || 0) * RAD);
  const c = Math.cos(st.rot * RAD),
    s = Math.sin(st.rot * RAD);
  // K·S = [[sx, tx·sy], [ty·sx, sy]], then R·(K·S)
  const k00 = sx,
    k01 = tx * sy,
    k10 = ty * sx,
    k11 = sy;
  return [c * k00 - s * k10, c * k01 - s * k11, s * k00 + c * k10, s * k01 + c * k11];
}
// Point in frame-% (the layer's rest pose) -> pixel at this moment: scale/stretch/skew/rotate about the anchor.
export function transformFn(L, st, W, H) {
  const [ax, ay] = L.anchor || [50, 50];
  const [a, b, c, d] = localMat(st);
  const px = (st.x / 100) * W,
    py = (st.y / 100) * H;
  return (x, y) => {
    const dx = ((x - ax) / 100) * W,
      dy = ((y - ay) / 100) * H;
    return [px + a * dx + b * dy, py + c * dx + d * dy];
  };
}
// Camera: frame-0 -> frame-i matrix from VidGrab's measured camera move (zoom about the top-left).
export function camMat(cam, i, W, H) {
  if (!cam || !cam.zoom_pct) return null;
  i = Math.max(0, Math.min(i, cam.zoom_pct.length - 1));
  const s = cam.zoom_pct[i] / 100,
    r = (cam.rot_deg[i] * Math.PI) / 180;
  return [
    s * Math.cos(r),
    -s * Math.sin(r),
    (cam.x_pct[i] / 100) * W,
    s * Math.sin(r),
    s * Math.cos(r),
    (cam.y_pct[i] / 100) * H,
  ];
}
export const apply = (M, x, y) => (M ? [M[0] * x + M[1] * y + M[2], M[3] * x + M[4] * y + M[5]] : [x, y]);
export function invert(M) {
  const det = M[0] * M[4] - M[1] * M[3];
  const a = M[4] / det,
    b = -M[1] / det,
    d = -M[3] / det,
    e = M[0] / det;
  return [a, b, -(a * M[2] + b * M[5]), d, e, -(d * M[2] + e * M[5])];
}

export function cumlen(p) {
  const out = [0];
  for (let i = 1; i < p.length; i++) out.push(out[i - 1] + Math.hypot(p[i][0] - p[i - 1][0], p[i][1] - p[i - 1][1]));
  return out;
}
export function cutAt(p, L) {
  // the stroke up to length L (for "draws on over time")
  const c = cumlen(p);
  const out = [p[0]];
  for (let i = 1; i < p.length; i++) {
    if (c[i] <= L) out.push(p[i]);
    else {
      const f = (L - c[i - 1]) / Math.max(c[i] - c[i - 1], 1e-9);
      out.push(p[i - 1].map((v, j) => (j < 3 ? v + (p[i][j] - v) * f : v)));
      break;
    }
  }
  return out;
}
// Points at the arc lengths `Ls` (sorted), in one walk along the line (dotted lines).
export function pointsAt(p, c, Ls) {
  const out = [];
  let i = 1;
  for (const L of Ls) {
    while (i < p.length - 1 && c[i] < L) i++;
    const f = Math.min(1, Math.max(0, (L - c[i - 1]) / Math.max(c[i] - c[i - 1], 1e-9)));
    out.push([p[i - 1][0] + (p[i][0] - p[i - 1][0]) * f, p[i - 1][1] + (p[i][1] - p[i - 1][1]) * f]);
  }
  return out;
}
// The line cut into dashes `on` long with `off` gaps, in one walk (dashed lines): [[x, y], ...] per dash.
export function dashRuns(p, c, on, off) {
  const runs = [];
  const total = c.at(-1);
  const at = (i, L) => {
    const f = (L - c[i - 1]) / Math.max(c[i] - c[i - 1], 1e-9);
    return [p[i - 1][0] + (p[i][0] - p[i - 1][0]) * f, p[i - 1][1] + (p[i][1] - p[i - 1][1]) * f];
  };
  let i = 1;
  for (let s = 0; s < total; s += on + off) {
    const e = Math.min(total, s + on);
    while (i < p.length - 1 && c[i] < s) i++;
    const run = [at(i, s)];
    let j = i;
    while (j < p.length && c[j] < e) run.push([p[j][0], p[j][1]]), j++;
    run.push(at(Math.min(j, p.length - 1), e));
    runs.push(run);
  }
  return runs;
}

// Automatic length (scene.auto_duration): just after the last thing that moves or draws, 1 s to 2 min.
export const MAX_LENGTH = 120;
export function autoDuration(scene) {
  let last = 0;
  for (const L of scene.layers || []) {
    const d = L.draw || {};
    last = Math.max(last, d.start || 0, d.end || 0);
    for (const ks of Object.values(L.keys || {})) for (const k of ks) last = Math.max(last, k[0]);
    if (d.mode === "measured")
      for (const p of L.points || []) if (p[3] !== null && p[3] !== undefined) last = Math.max(last, p[3]);
    if (L.out !== null && L.out !== undefined) last = Math.max(last, L.out - 0.5); // runs until a layer's end point
    for (const f of L.frames || []) last = Math.max(last, f.t + (L.hold || 2) / (scene.fps || 30)); // flipbook frames
  }
  return Math.round(Math.min(MAX_LENGTH, Math.max(1, last + 0.5)) * 1000) / 1000;
}

// A lock-on track's start-frame -> frame-at-t transform (scene.track_M): none before its start, held after its end.
export function trackMat(track, t, fps, W, H) {
  if (!track || !track.motion) return null;
  const i = Math.round(t * fps) - Math.round(track.start * fps);
  return camMat(track.motion, Math.max(0, i), W, H);
}
