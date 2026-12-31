// ------------------------------------------------------------------ perspective: surfaces and 3D tilt
// A layer can sit in true perspective two ways (or both):
//   * pinned to a SURFACE tracker (4 corners on a wall / sign / window, tracked with a homography per frame), so
//     it moves, shrinks and turns with the surface like it's painted on it;
//   * its own 3D TILT (Tilt X / Tilt Y): the flat layer turned in 3D like a card.
// Such a layer is drawn flat (sharp, at full resolution) onto an offscreen sheet, then warped onto the canvas by
// WebGL with exact perspective and mipmapped sampling, so stretching never makes it blocky or blurry.

// ---- 3x3 homographies (row-major [h00..h22]); scene pixels
const H_I = [1, 0, 0, 0, 1, 0, 0, 0, 1];
const hMul = (A, B) => {
  const r = new Array(9);
  for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) r[i * 3 + j] = A[i * 3] * B[j] + A[i * 3 + 1] * B[3 + j] + A[i * 3 + 2] * B[6 + j];
  return r;
};
function hInv(m) {
  const [a, b, c, d, e, f, g, h, i] = m;
  const A = e * i - f * h, B = -(d * i - f * g), C = d * h - e * g;
  const det = a * A + b * B + c * C || 1e-12;
  return [A, -(b * i - c * h), b * f - c * e, B, a * i - c * g, -(a * f - c * d), C, -(a * h - b * g), a * e - b * d].map((v) => v / det);
}
const hApply = (H, x, y) => {
  const w = H[6] * x + H[7] * y + H[8];
  return [(H[0] * x + H[1] * y + H[2]) / w, (H[3] * x + H[4] * y + H[5]) / w];
};
const hW = (H, p) => H[6] * p[0] + H[7] * p[1] + H[8]; // > 0: this point ends up in front of the camera
const affToH = (M) => (M ? [M[0], M[1], M[2], M[3], M[4], M[5], 0, 0, 1] : H_I);
// the homography taking 4 points src to 4 points dst (solves the 8 unknowns)
function hFrom4(src, dst) {
  const A = [], bb = [];
  for (let k = 0; k < 4; k++) {
    const [x, y] = src[k], [u, v] = dst[k];
    A.push([x, y, 1, 0, 0, 0, -u * x, -u * y]), bb.push(u);
    A.push([0, 0, 0, x, y, 1, -v * x, -v * y]), bb.push(v);
  }
  for (let c = 0; c < 8; c++) {
    let p = c;
    for (let r = c + 1; r < 8; r++) if (Math.abs(A[r][c]) > Math.abs(A[p][c])) p = r;
    [A[c], A[p]] = [A[p], A[c]];
    [bb[c], bb[p]] = [bb[p], bb[c]];
    for (let r = 0; r < 8; r++) {
      if (r === c || !A[c][c]) continue;
      const f = A[r][c] / A[c][c];
      for (let k = c; k < 8; k++) A[r][k] -= f * A[c][k];
      bb[r] -= f * bb[c];
    }
  }
  const h = bb.map((v, i) => v / (A[i][i] || 1e-12));
  return [...h, 1];
}

// ---- surfaces
const isSurface = (id) => {
  const k = id && id !== "camera" && trackById(id);
  return !!(k && k.mode === "surface");
};
const pxPts = (pcts) => pcts.map(([x, y]) => [(x / 100) * S.width, (y / 100) * S.height]);
// the surface's move from where it was drawn (its reference frame) to time t
// Cache of frame homographies, kept outside the scene (a Map inside S became {} after Undo / Redo, since those copy
// the scene as JSON). It's keyed by the tracker's per-frame corner list, which Undo / Redo share instead of copying
// (HEAVY_KEYS, 01-state-maths.js), so it survives them; the reference corners and frame size are checked too, so
// moving the corners (or a re-track, which swaps in a new list) starts it afresh.
const planeCache = new WeakMap(); // k.plane -> { sig, map: frame -> H }
const clearPlaneCache = (k) => k && k.plane && planeCache.delete(k.plane);
function planeHAt(k, t, lag) {
  if (!k.plane || !k.plane.length) return H_I;
  const i = clamp(Math.round((seenT(t, lag) - k.start) * fps()), 0, k.plane.length - 1); // (the frame on screen)
  const cs = k.corners, sig = `${S.width},${S.height},${cs[0]},${cs[1]},${cs[2]},${cs[3]}`; // (each corner "x,y")
  let pc = planeCache.get(k.plane);
  if (!pc || pc.sig !== sig) planeCache.set(k.plane, (pc = { sig, map: new Map() }));
  const c = pc.map;
  if (!c.has(i)) {
    const f = k.plane[i];
    const src = pxPts(k.corners), H = hFrom4(src, pxPts([[f[0], f[1]], [f[2], f[3]], [f[4], f[5]], [f[6], f[7]]]));
    // 4 points give H or -H: pick the one that has the first corner on its own side of the camera (in front, unless a
    // Dolly surface says it's behind: f[8]), so what's behind the camera, or past a floor's horizon, is left out
    const front = hW(H, src[0]) > 0;
    c.set(i, front === (f[8] ?? 1) > 0 ? H : H.map((v) => -v));
    if (c.size > 4000) c.delete(c.keys().next().value);
  }
  return c.get(i);
}
// a layer pinned to a surface: it looks exactly as it did when it was pinned (follow_ref), and moves with the
// surface from there
function surfaceH(L, t) {
  const k = trackById(L.follow);
  if (L.follow_quad && k.plane?.length) { // (pinned at a moment that's in another shot now: where its corners were then)
    const q = L.follow_quad, src = pxPts(k.corners);
    const Hr = hFrom4(src, pxPts([[q[0], q[1]], [q[2], q[3]], [q[4], q[5]], [q[6], q[7]]]));
    return hMul(planeHAt(k, t), hInv(hW(Hr, src[0]) > 0 ? Hr : Hr.map((v) => -v))); // (it was in front of the camera then)
  }
  const r = L.follow_ref ?? sceneT(k.ref);
  return hMul(planeHAt(k, t), hInv(planeHAt(k, r, 0)));
}
// ---- Several layers on one surface, warped as one picture
const onNow = (L, t) => !(L.out != null && t >= L.out - 1e-9) && !(L.in != null && t < L.in - 1e-9);
// layers with the same key can be drawn flat together (same surface, pinned at the same moment, nothing of their own in 3D)
function runKey(L, t) {
  if (!L.follow || L.matte || L.clip || L.spot || L.parent || !isSurface(L.follow)) return null;
  const st = state(L, t);
  return st.tx || st.ty ? null : `${L.follow} ${L.follow_ref} ${L.follow_quad || ""} ${!!L.behind}`;
}
// the flat pictures of the last long run, [real, preview of unfinished ones]: what each shows (drawn) and last asked for
// (seen). While nothing in it changes it's only warped again.
const runKept = [0, 1].map(() => ({ cv: document.createElement("canvas"), seen: "", drawn: null }));
function drawRun(Ls, t) {
  Ls = Ls.filter((L) => onNow(L, t));
  if (!Ls.length) return true;
  const L0 = Ls[0], front = L0.behind && ghostA === 1 && frontPicture(L0, t);
  if (front) return drawBehind(L0, t, front, () => drawRunFlat(Ls, t) || Ls.forEach((L) => drawLayerWhole(L, t))), true;
  return drawRunFlat(Ls, t);
}
function drawRunFlat(Ls, t) {
  const m = ctx.getTransform(), V = [m.a, m.c, m.e, m.b, m.d, m.f, 0, 0, 1];
  const Hd = hMul(hMul(V, layerHom(Ls[0], t)), hInv(V));
  const flat = () => Ls.forEach((L) => withSkip(L, () => drawLayerFx(L, t)));
  if (!previewDraw) {
    const out = glWarp(onSheet("warp", flat), Hd);
    return !!out && (blitSheet(out), true);
  }
  // preview: only the area they cover
  let box = null;
  for (const L of Ls) {
    const b = flatBox(L, t, m);
    if (b) box = box ? [Math.min(box[0], b[0]), Math.min(box[1], b[1]), Math.max(box[2], b[2]), Math.max(box[3], b[3])] : b;
  }
  if (!box) return true; // (nothing drawn yet)
  if (box[2] - box[0] > WARP_MAX || box[3] - box[1] > WARP_MAX) return false; // (zoomed far in: one by one)
  const out = landing(box, Hd);
  if (out === "none") return true;
  const w = box[2] - box[0], h = box[3] - box[1];
  const kept = runKept[ghostA === 1 ? 0 : 1], runSheet = kept.cv;
  let sig = `${ghostA}|${box}|${m.a},${m.b},${m.c},${m.d},${m.e},${m.f}`;
  for (const L of Ls) {
    const s = sig === null ? null : stillSig(L, t, true);
    sig = s === null ? null : `${sig}|${s}${layerText(L)}`;
  }
  if (sig === null || sig !== kept.drawn) {
    const g = runSheet.getContext("2d");
    if (runSheet.width !== w || runSheet.height !== h) (runSheet.width = w), (runSheet.height = h);
    else g.reset();
    g.setTransform(m.a, m.b, m.c, m.d, m.e - box[0], m.f - box[1]);
    const main = ctx;
    ctx = g;
    cacheDrawing = sig !== null && sig === kept.seen; // (kept from here on: worth drawing at full quality)
    try {
      flat();
    } finally {
      ctx = main;
      kept.drawn = cacheDrawing ? sig : null;
      cacheDrawing = false;
    }
    kept.seen = sig || "";
  }
  const pic = glWarp(runSheet, Hd, [box[0], box[1]], out);
  if (!pic) return false;
  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.drawImage(pic, out[0], out[1]);
  ctx.restore();
  return true;
}
// for handles and picking: the surface's move, simplified to a flat (affine) one around the layer's position
function surfaceAffine(L, t) {
  const H = surfaceH(L, t), st = state(L, t);
  const x = (st.x / 100) * S.width, y = (st.y / 100) * S.height, e = 5;
  const p = hApply(H, x, y), px = hApply(H, x + e, y), py = hApply(H, x, y + e);
  const a = (px[0] - p[0]) / e, d = (px[1] - p[1]) / e, b = (py[0] - p[0]) / e, ee = (py[1] - p[1]) / e;
  return [a, b, p[0] - a * x - b * y, d, ee, p[1] - d * x - ee * y];
}

// ---- 3D tilt: the layer turned like a card around its own centre (Tilt X: top edge away / toward you, Tilt Y:
// turns left / right), seen through a camera about one frame-width away (like a normal lens)
function tiltH(L, t) {
  const st = state(L, t);
  const ax = (st.tx || 0) * (Math.PI / 180), ay = (st.ty || 0) * (Math.PI / 180);
  if (!ax && !ay) return null;
  const q = withSkip(L, () => quadAffine(L, t));
  if (!q) return null;
  const cx = (q[0][0] + q[1][0] + q[2][0] + q[3][0]) / 4, cy = (q[0][1] + q[1][1] + q[2][1] + q[3][1]) / 4;
  const f = 1.0 * Math.max(S.width, S.height), r = 0.25 * Math.max(S.width, S.height);
  const src = [[cx - r, cy - r], [cx + r, cy - r], [cx + r, cy + r], [cx - r, cy + r]];
  const dst = src.map(([x, y]) => {
    let X = x - cx, Y = y - cy, Z = 0;
    [Y, Z] = [Y * Math.cos(ax) - Z * Math.sin(ax), Y * Math.sin(ax) + Z * Math.cos(ax)]; // tilt X (around the horizontal)
    [X, Z] = [X * Math.cos(ay) + Z * Math.sin(ay), -X * Math.sin(ay) + Z * Math.cos(ay)]; // tilt Y (around the vertical)
    const s = f / Math.max(f * 0.05, f + Z);
    return [cx + X * s, cy + Y * s];
  });
  return hFrom4(src, dst);
}

// ---- which layers need perspective, and the whole warp for one
const warpSkip = new Set(); // layers being drawn flat (before warping): their follow / tilt is left out
function withSkip(L, fn) {
  const had = warpSkip.has(L.id);
  warpSkip.add(L.id);
  try {
    return fn();
  } finally {
    if (!had) warpSkip.delete(L.id);
  }
}
function layerHom(L, t) {
  if (warpSkip.has(L.id) || L.matte) return null;
  const surf = L.follow && isSurface(L.follow);
  const Ht = tiltH(L, t);
  if (!surf && !Ht) return null;
  const Hf = surf ? surfaceH(L, t) : affToH(matrixFor(followOf(L), t));
  return Ht ? hMul(Hf, Ht) : Hf;
}
// quad / points for handles and picking, in perspective when the layer is
function quadPersp(L, t) {
  const H = layerHom(L, t);
  if (!H) return quadAffine(L, t);
  const q = withSkip(L, () => quadAffine(L, t));
  return q && q.every((p) => hW(H, p) > 0) ? q.map(([x, y]) => hApply(H, x, y)) : null; // (behind the camera: no box)
}
function stagePointsPersp(L) {
  const H = layerHom(L, T);
  if (!H) return stagePointsAffine(L);
  return withSkip(L, () => stagePointsAffine(L)).map(([x, y]) => hApply(H, x, y));
}

// ---- WebGL warp: draws a canvas-sized sheet through a homography, exact perspective, mipmapped
let GLW = null;
function glw() {
  if (GLW) return GLW;
  const c = document.createElement("canvas");
  const gl = c.getContext("webgl2", { premultipliedAlpha: true, alpha: true, preserveDrawingBuffer: true, antialias: false });
  if (!gl) return (GLW = { gl: null });
  const sh = (type, src) => {
    const s = gl.createShader(type);
    gl.shaderSource(s, src);
    gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
    return s;
  };
  const p = gl.createProgram();
  gl.attachShader(p, sh(gl.VERTEX_SHADER, `#version 300 es
in vec2 a; void main() { gl_Position = vec4(a, 0.0, 1.0); }`));
  gl.attachShader(p, sh(gl.FRAGMENT_SHADER, `#version 300 es
precision highp float;
uniform sampler2D tex; uniform mat3 inv; uniform vec2 size, srcOff, outOff; uniform float outH; out vec4 o;
void main() {
  vec2 d = vec2(gl_FragCoord.x, outH - gl_FragCoord.y) + outOff; // destination pixel (top-left origin)
  vec3 s = inv * vec3(d, 1.0);                              // where it comes from on the flat sheet
  if (s.z <= 0.0) { o = vec4(0.0); return; }
  vec2 uv = (s.xy / s.z - srcOff) / size;
  if (uv.x < 0.0 || uv.y < 0.0 || uv.x > 1.0 || uv.y > 1.0) { o = vec4(0.0); return; }
  o = texture(tex, uv);
}`));
  gl.linkProgram(p);
  const buf = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, buf);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  const tex = gl.createTexture();
  const aniso = gl.getExtension("EXT_texture_filter_anisotropic");
  return (GLW = { c, gl, p, buf, tex, aniso, loc: { a: gl.getAttribLocation(p, "a"), ...Object.fromEntries(["inv", "size", "srcOff", "outOff", "outH"].map((n) => [n, gl.getUniformLocation(p, n)])) } });
}
// src: the flat sheet, whose top-left sits at canvas pixel `at`; out: the part of the canvas to fill [x, y, w, h]
// (renders use the whole canvas for both; the preview just the layer's area, far less to upload and warp)
function glWarp(src, Hdev, at = [0, 0], out = [0, 0, src.width, src.height]) {
  const W = glw();
  if (!W.gl) return null;
  const { c, gl, p, tex, loc } = W;
  if (c.width !== out[2] || c.height !== out[3]) (c.width = out[2]), (c.height = out[3]);
  gl.viewport(0, 0, c.width, c.height);
  gl.useProgram(p);
  gl.bindTexture(gl.TEXTURE_2D, tex);
  gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, src);
  gl.generateMipmap(gl.TEXTURE_2D);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  if (W.aniso) gl.texParameterf(gl.TEXTURE_2D, W.aniso.TEXTURE_MAX_ANISOTROPY_EXT, 8);
  const I = hInv(Hdev);
  gl.uniformMatrix3fv(loc.inv, false, [I[0], I[3], I[6], I[1], I[4], I[7], I[2], I[5], I[8]]); // column-major
  gl.uniform2f(loc.size, src.width, src.height);
  gl.uniform2f(loc.srcOff, at[0], at[1]);
  gl.uniform2f(loc.outOff, out[0], out[1]);
  gl.uniform1f(loc.outH, out[3]);
  gl.bindBuffer(gl.ARRAY_BUFFER, W.buf);
  gl.enableVertexAttribArray(loc.a);
  gl.vertexAttribPointer(loc.a, 2, gl.FLOAT, false, 0, 0);
  gl.clearColor(0, 0, 0, 0);
  gl.clear(gl.COLOR_BUFFER_BIT);
  gl.drawArrays(gl.TRIANGLES, 0, 3);
  return c;
}
// draw a layer in perspective: flat onto a sheet, then warped
function drawWarped(L, t, H) {
  const m = ctx.getTransform(); // scene px -> canvas px (view, camera moves)
  const V = [m.a, m.c, m.e, m.b, m.d, m.f, 0, 0, 1];
  const Hd = hMul(hMul(V, H), hInv(V));
  const crop = previewDraw && warpCrop(L, t, m, Hd); // (not just quicker: see warpCrop)
  if (crop) {
    // preview: only the layer's own area is drawn flat, uploaded and warped (not a whole canvas per pinned layer)
    if (crop === "none") return; // (nothing of it lands on the canvas)
    const [sx, sy, sw, sh, out] = crop;
    const g = warpSmall.getContext("2d");
    if (warpSmall.width !== sw || warpSmall.height !== sh) (warpSmall.width = sw), (warpSmall.height = sh);
    else g.reset();
    g.setTransform(m.a, m.b, m.c, m.d, m.e - sx, m.f - sy);
    const main = ctx;
    ctx = g;
    try {
      withSkip(L, () => drawLayerFx(L, t));
    } finally {
      ctx = main;
    }
    const w = glWarp(warpSmall, Hd, [sx, sy], out);
    if (!w) return withSkip(L, () => drawLayerFx(L, t));
    ctx.save();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.drawImage(w, out[0], out[1]);
    ctx.restore();
    return;
  }
  const sheet = onSheet("warp", () => withSkip(L, () => drawLayerFx(L, t)));
  const out = glWarp(sheet, Hd);
  if (!out) return withSkip(L, () => drawLayerFx(L, t)); // (no WebGL: flat, as a fallback)
  blitSheet(out);
}
// The preview's areas for a warped layer: its flat box on the canvas (plus how far its glow / filters spread), and
// where that box lands once warped. null = use the whole canvas; "none" = it lands entirely off the canvas.
const warpSmall = document.createElement("canvas");
const WARP_MAX = 4096; // (pixels a side for the flat area)
function warpCrop(L, t, m, Hd) {
  const b = flatBox(L, t, m);
  if (!b) return null;
  let [sx, sy, sx1, sy1] = b;
  // The flat area is kept whole even past the canvas: zoomed in, the surface can carry a layer onto the screen from
  // a flat spot that's off it (cut to the canvas, it vanished). Only a huge one is cut to the canvas.
  if (sx1 - sx > WARP_MAX || sy1 - sy > WARP_MAX) (sx = Math.max(0, sx)), (sy = Math.max(0, sy)), (sx1 = Math.min(ctx.canvas.width, sx1)), (sy1 = Math.min(ctx.canvas.height, sy1));
  if (sx1 - sx < 1 || sy1 - sy < 1) return "none";
  const out = landing([sx, sy, sx1, sy1], Hd);
  return out === "none" ? out : [sx, sy, sx1 - sx, sy1 - sy, out];
}
// a layer's own flat area on the canvas [x0, y0, x1, y1], with how far its glow / filters spread (null: nothing there)
function flatBox(L, t, m) {
  const q = withSkip(L, () => quadAffine(L, t));
  if (!q) return null;
  const px = (S.width * view.s) / 100;
  const spread = (fxSpread(L, t, activeFx(L).filter((f) => FX[f.type].kind !== "geom"), px) + 2 * px) * Math.max(1, Math.hypot(m.a, m.b) / (view.s || 1)) + 4;
  const xs = q.map(([x, y]) => m.a * x + m.c * y + m.e), ys = q.map(([x, y]) => m.b * x + m.d * y + m.f);
  return [Math.floor(Math.min(...xs) - spread), Math.floor(Math.min(...ys) - spread), Math.ceil(Math.max(...xs) + spread), Math.ceil(Math.max(...ys) + spread)];
}
// where a flat area lands once warped: [x, y, w, h] on the canvas, or "none" (if any of it lands behind the camera, the
// whole canvas is safest)
function landing([sx, sy, sx1, sy1], Hd) {
  const CW = ctx.canvas.width, CH = ctx.canvas.height;
  const ws = [[sx, sy], [sx1, sy], [sx1, sy1], [sx, sy1]].map(([x, y]) => [Hd[6] * x + Hd[7] * y + Hd[8], x, y]);
  if (ws.every(([w]) => w <= 0)) return "none";
  if (ws.some(([w]) => w <= 1e-6)) return [0, 0, CW, CH];
  const ds = ws.map(([, x, y]) => hApply(Hd, x, y));
  const ox = Math.max(0, Math.floor(Math.min(...ds.map((d) => d[0])) - 2)), oy = Math.max(0, Math.floor(Math.min(...ds.map((d) => d[1])) - 2));
  const ox1 = Math.min(CW, Math.ceil(Math.max(...ds.map((d) => d[0])) + 2)), oy1 = Math.min(CH, Math.ceil(Math.max(...ds.map((d) => d[1])) + 2));
  return ox1 - ox < 1 || oy1 - oy < 1 ? "none" : [ox, oy, ox1 - ox, oy1 - oy];
}
