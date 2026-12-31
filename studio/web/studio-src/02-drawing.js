// ------------------------------------------------------------------ 3. drawing a frame
const cv = $("cv");
let ctx = cv.getContext("2d"); // "let": onion skin briefly points it at an offscreen canvas
const ghostCv = document.createElement("canvas");
const layerCv = document.createElement("canvas"); // drawings on their own sheet when a matte has to cut them
// The view: how the scene sits in the viewport. s = canvas pixels per scene pixel, (ox, oy) = where the
// scene's top-left corner is. Zooming and panning only change these three numbers.
const view = { s: 1, ox: 0, oy: 0, fit: true };
const dpr = () => window.devicePixelRatio || 1;
let ghostA = 1; // < 1 while drawing onion-skin ghosts
const bgCache = new Map();
const imgCache = new Map();
const pad5 = (i) => String(i).padStart(5, "0");

function bgFrame(i) {
  if (!frames) return null;
  i = Math.max(0, Math.min(frames - 1, i));
  let im = bgCache.get(i);
  if (!im) {
    im = new Image();
    im.onload = () => !playing && draw();
    im.src = fileUrl(`grabs/${GRAB}/f_${pad5(i)}.png`);
    bgCache.set(i, im);
    // keep the frames near the playhead only (scrubbing a long grab kept every decoded frame in memory)
    if (bgCache.size > 240) for (const k of [...bgCache.keys()]) if (Math.abs(k - i) > 120) bgCache.delete(k);
  }
  if (im.complete && im.naturalWidth) return im;
  for (let j = i - 1; j >= Math.max(0, i - 30); j--) {
    // show the nearest loaded frame while this one loads
    const o = bgCache.get(j);
    if (o && o.complete && o.naturalWidth) return o;
  }
  return null;
}
// Footage from a video file: a hidden <video> we seek and draw from (no frame images needed).
const vid = document.createElement("video");
vid.muted = true; // the sound plays through the Sound row (so it can be muted/mixed there)
vid.preload = "auto";
vid.playsInline = true;
// Scrubbing: seeks are coalesced (only the latest wanted time is sought once the current seek lands), so
// dragging the playhead doesn't queue dozens of seeks and lag behind the pointer.
let vidWant = null;
vid.addEventListener("seeked", () => {
  if (vidWant !== null && Math.abs(vid.currentTime - vidWant) > 0.5 / fps()) {
    const w = vidWant;
    vidWant = null;
    vid.currentTime = w;
    return;
  }
  vidWant = null;
  if (!playing) draw();
});
vid.addEventListener("loadeddata", () => draw());
function syncVideo(t, exact = false) {
  if (!video) return;
  const want = seekAt(t);
  if (!exact && Math.abs(vid.currentTime - want) <= 0.15) return; // while playing, only fix real drift
  if (vid.seeking) vidWant = want; // one seek at a time: this one runs when the current seek lands
  else vid.currentTime = want;
}
function preload(i, n = 24) {
  for (let j = i; j < Math.min(frames, i + n); j++) bgFrame(j);
}
function getImg(src) {
  let im = imgCache.get(src);
  if (!im) {
    // GIF / clip frames come and go: keep the cache to the most recent few hundred of them
    if (imgCache.size > 500)
      for (const k of imgCache.keys()) {
        if (imgCache.size <= 400) break;
        if (/\/\d{4,6}\.(png|jpg)$/.test(k) && !/\/0001\./.test(k)) imgCache.delete(k);
      }
    im = new Image();
    im.onload = () => draw();
    im.src = fileUrl(`grabs/${GRAB}/${src}`);
    imgCache.set(src, im);
  }
  return im.complete && im.naturalWidth ? im : null;
}
const fontsReady = new Set();
const fontsDone = new Set(); // families whose load has finished (or failed: the fallback font then stays)
const fontLoads = new Map(); // family -> promise (rendering waits for them)
function fontFamily(file) {
  const fam = "vg_" + file.replace(/\W/g, "_");
  if (!fontsReady.has(fam)) {
    fontsReady.add(fam);
    fontLoads.set(
      fam,
      new FontFace(fam, `url(/assets/${encodeURIComponent(file)})`)
        .load()
        .then((f) => (document.fonts.add(f), fontsDone.add(fam), draw()))
        .catch(() => fontsDone.add(fam)),
    );
  }
  return fam;
}

function fitCanvas() {
  const vp = $("viewport");
  cv.width = Math.round(vp.clientWidth * dpr());
  cv.height = Math.round(vp.clientHeight * dpr());
  if (view.fit) fitView();
  draw();
}
function fitView() {
  const pad = 24 * dpr();
  view.s = Math.max(0.01, Math.min((cv.width - pad) / S.width, (cv.height - pad) / S.height));
  view.ox = (cv.width - S.width * view.s) / 2;
  view.oy = (cv.height - S.height * view.s) / 2;
  view.fit = true;
  showZoom();
}
// zoom by factor f, keeping the scene point under (cx, cy) canvas pixels where it is
function zoomAt(f, cx = cv.width / 2, cy = cv.height / 2) {
  const s = Math.min(64, Math.max(0.02, view.s * f));
  view.ox = cx - ((cx - view.ox) * s) / view.s;
  view.oy = cy - ((cy - view.oy) * s) / view.s;
  view.s = s;
  view.fit = false;
  showZoom();
  draw();
}
function showZoom() {
  $("zoom").textContent = Math.round((view.s / dpr()) * 100) + "%";
}

function withGlow(L, colour, fn) {
  if (L.glow) {
    ctx.shadowColor = L.glow.color || colour;
    ctx.shadowBlur = ((L.glow.radius_pct || 1) / 100) * S.width * view.s * Math.min(1.6, L.glow.strength || 0.8);
  }
  fn();
  ctx.shadowBlur = 0;
}
// The pen's ink shape (same settings as scene.freehand_outline, so the render matches what you drew).
function penOutline(pts, w, hasPressure) {
  return getStroke(
    pts.map((p) => (hasPressure ? [p[0], p[1], p[2]] : [p[0], p[1]])),
    {
      size: w * 1.1,
      thinning: hasPressure ? 0.55 : 0.4,
      smoothing: 0.6,
      streamline: 0.4,
      simulatePressure: !hasPressure,
      start: { taper: w },
      end: { taper: w },
    },
  );
}
function drawStrokeLayer(L, t) {
  const now = strokeNow(L, t);
  if (!now || now.st.opacity <= 0.003) return;
  let { pts, st } = now;
  const w = Math.max(1, ((L.width_pct || 0.4) / 100) * S.width * st.scale);
  const col = L.color || "#ffffff";
  ctx.globalAlpha = ghostA * Math.min(1, st.opacity);
  const hasP = (L.points || []).some((q) => q[2] !== null && q[2] !== undefined && Math.abs(q[2] - 0.5) > 1e-3);
  const full = L.closed || L.arrow ? strokeNow({ ...L, draw: undefined }, t) : null;
  const done = full ? cumlen(pts).at(-1) / Math.max(1e-6, cumlen(full.pts).at(-1)) : 1; // how much is drawn
  if (L.closed && L.fill && full) {
    // a shape's fill fades in as its outline draws on
    ctx.save();
    ctx.globalAlpha *= Math.min(1, done);
    ctx.fillStyle = L.fill;
    ctx.beginPath();
    full.pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
    ctx.closePath();
    ctx.fill();
    ctx.restore();
  }
  if (L.noline) return void (ctx.globalAlpha = 1);
  ctx.fillStyle = col;
  ctx.strokeStyle = col;
  // arrowheads: clean triangles at the tip (and/or the start); the line stops short so it can't poke through
  const heads = [];
  if (L.arrow && pts.length > 1) {
    const hl = Math.max(w * 3.2, 6), c = cumlen(pts), total = c.at(-1);
    const tipAt = (d0, d1) => {
      const [a, b] = pointsAt(pts, c, [d0, d1]);
      return { tip: b, dir: Math.atan2(b[1] - a[1], b[0] - a[0]) };
    };
    if ((L.arrow === "end" || L.arrow === "both") && total > hl * 0.5) heads.push(tipAt(Math.max(0, total - hl), total));
    if ((L.arrow === "start" || L.arrow === "both") && total > hl * 0.5) heads.push(tipAt(Math.min(total, hl), 0));
    const cut0 = L.arrow !== "end" && total > hl ? hl * 0.7 : 0, cut1 = L.arrow !== "start" && total > hl ? hl * 0.7 : 0;
    if (cut1) pts = cutAt(pts, total - cut1);
    if (cut0) pts = cutAt(pts.slice().reverse(), cumlen(pts).at(-1) - cut0).reverse();
    heads.forEach((h) => (h.hl = hl));
  }
  withGlow(L, col, () => {
    const dash = L.dash || "solid";
    if (dash === "dotted") {
      const c = cumlen(pts);
      const Ls = [];
      for (let d = 0; d <= c.at(-1) + 1e-6; d += 2.6 * w) Ls.push(d);
      ctx.beginPath();
      for (const [x, y] of pointsAt(pts, c, Ls)) {
        ctx.moveTo(x + w * 0.55, y);
        ctx.arc(x, y, w * 0.55, 0, Math.PI * 2);
      }
      ctx.fill(); // all dots in one fill
    } else if (dash === "dashed") {
      const c = cumlen(pts);
      ctx.lineWidth = w;
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      ctx.beginPath();
      for (const run of dashRuns(pts, c, 3.2 * w, 2.4 * w)) {
        ctx.moveTo(run[0][0], run[0][1]);
        for (let k = 1; k < run.length; k++) ctx.lineTo(run[k][0], run[k][1]);
      }
      ctx.stroke(); // all dashes in one stroke
    } else if (L.crisp) {
      // shapes and Line-tool lines: an even, sharp-cornered line (no pen taper)
      ctx.lineWidth = w;
      ctx.lineCap = "round";
      ctx.lineJoin = L.closed ? "miter" : "round";
      ctx.miterLimit = 4;
      ctx.beginPath();
      pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
      if (L.closed && done > 0.999) ctx.closePath();
      ctx.stroke();
    } else {
      const out = penOutline(pts, w, hasP);
      if (out.length < 3) return;
      ctx.beginPath();
      ctx.moveTo(out[0][0], out[0][1]);
      out.forEach((q) => ctx.lineTo(q[0], q[1]));
      ctx.closePath();
      ctx.fill();
    }
    for (const h of heads) {
      ctx.beginPath();
      const [x, y] = h.tip, a = h.dir, hw = h.hl * 0.55;
      ctx.moveTo(x, y);
      ctx.lineTo(x - h.hl * Math.cos(a) + hw * Math.sin(a), y - h.hl * Math.sin(a) - hw * Math.cos(a));
      ctx.lineTo(x - h.hl * Math.cos(a) - hw * Math.sin(a), y - h.hl * Math.sin(a) + hw * Math.cos(a));
      ctx.closePath();
      ctx.fill();
    }
  });
  ctx.globalAlpha = 1;
}
function imageOpacity(L, t, st) {
  const dr = L.draw;
  if (!dr) return st.opacity;
  const a = dr.start || 0,
    b = dr.end || 0;
  if (t < a) return 0;
  if (REVEALS.has(dr.mode)) return st.opacity; // painted / sketched / traced on instead of faded (see below)
  if (dr.mode === "pop") return b > a ? st.opacity * Math.min(1, ((t - a) / (b - a)) * 5) : st.opacity;
  return b > a ? st.opacity * ease(dr.ease || "linear", (t - a) / (b - a)) : st.opacity;
}
// ---- Paintbrush reveal (images, Draw on ▸ Mode ▸ paint on): the picture appears under a few wide, slightly
// wobbly brush strokes painted back and forth across it, like the logo intro. Returns a canvas with the partly
// painted image (w × h in layer pixels), or null when it's fully painted.
const brushSheet = document.createElement("canvas"), brushMask = document.createElement("canvas");
function brushReveal(L, im, w, h, frac, res) {
  if (frac >= 1) return null;
  const W = Math.max(1, Math.round(w * res)), H = Math.max(1, Math.round(h * res));
  for (const c of [brushSheet, brushMask]) (c.width = W), (c.height = H);
  const rows = Math.max(2, Math.min(7, Math.round((H / W) * 4) + 2)), bw = (H / rows) * 1.45;
  const seed = [...String(L.id)].reduce((n, c) => n + c.charCodeAt(0), 0);
  const pts = [];
  for (let r = 0; r < rows; r++) {
    const y = (r + 0.5) * (H / rows), dir = r % 2 ? -1 : 1;
    for (let k = 0; k <= 12; k++) {
      const u = k / 12, x = dir > 0 ? -bw * 0.3 + u * (W + bw * 0.6) : W + bw * 0.3 - u * (W + bw * 0.6);
      pts.push([x, y + Math.sin(u * 5.3 + r * 1.7 + seed) * bw * 0.12 + (u - 0.5) * bw * 0.25 * dir]);
    }
  }
  const c = cumlen(pts), done = cutAt(pts, c.at(-1) * Math.max(0, frac));
  const m = brushMask.getContext("2d");
  m.clearRect(0, 0, W, H);
  m.lineCap = m.lineJoin = "round";
  // a main stroke plus thinner offset ones: dry, uneven brush edges
  for (const [off, wd, a] of [[0, 1, 1], [-0.33, 0.45, 0.7], [0.33, 0.45, 0.7], [0.12, 0.8, 0.9]]) {
    m.globalAlpha = a;
    m.lineWidth = bw * wd;
    m.beginPath();
    done.forEach(([x, y], i) => (i ? m.lineTo(x, y + off * bw) : m.moveTo(x, y + off * bw)));
    m.stroke();
  }
  const g = brushSheet.getContext("2d");
  g.globalCompositeOperation = "source-over";
  g.clearRect(0, 0, W, H);
  g.drawImage(im, 0, 0, W, H);
  g.globalCompositeOperation = "destination-in";
  g.drawImage(brushMask, 0, 0);
  g.globalCompositeOperation = "source-over";
  return brushSheet;
}
// ---- Image analysis for the sketch and trace reveals, done once per picture on a small copy (long side 320 px).
const REVEALS = new Set(["brush", "sketch", "trace"]);
const imgInfo = new WeakMap(); // image -> {aw, ah, order: Float32Array (edge pixels' draw time, else -1), loops}
function analyseImage(im) {
  let I = imgInfo.get(im);
  if (I) return I;
  const k = Math.min(1, 320 / Math.max(im.naturalWidth, im.naturalHeight));
  const aw = Math.max(4, Math.round(im.naturalWidth * k)), ah = Math.max(4, Math.round(im.naturalHeight * k));
  const c = document.createElement("canvas");
  c.width = aw;
  c.height = ah;
  const g = c.getContext("2d", { willReadFrequently: true });
  g.drawImage(im, 0, 0, aw, ah);
  const px = g.getImageData(0, 0, aw, ah).data, n = aw * ah;
  const lum = new Float32Array(n), al = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    al[i] = px[i * 4 + 3] / 255;
    lum[i] = (0.299 * px[i * 4] + 0.587 * px[i * 4 + 1] + 0.114 * px[i * 4 + 2]) * al[i];
  }
  I = { aw, ah, order: sketchOrder(lum, al, aw, ah), loops: alphaLoops(al, aw, ah) };
  imgInfo.set(im, I);
  return I;
}
// Sketch: the picture's edges (Sobel on brightness + the cut-out's own edge), each connected line drawn from one
// end to the other, lines one after another from the top-left. order[i] = when pixel i is inked (0..1), -1 = never.
function sketchOrder(lum, al, aw, ah) {
  const n = aw * ah, mag = new Float32Array(n);
  const L = (x, y) => lum[Math.min(ah - 1, Math.max(0, y)) * aw + Math.min(aw - 1, Math.max(0, x))];
  const A = (x, y) => al[Math.min(ah - 1, Math.max(0, y)) * aw + Math.min(aw - 1, Math.max(0, x))] * 255;
  for (let y = 0; y < ah; y++)
    for (let x = 0; x < aw; x++) {
      const sob = (F) => {
        const gx = F(x + 1, y - 1) + 2 * F(x + 1, y) + F(x + 1, y + 1) - F(x - 1, y - 1) - 2 * F(x - 1, y) - F(x - 1, y + 1);
        const gy = F(x - 1, y + 1) + 2 * F(x, y + 1) + F(x + 1, y + 1) - F(x - 1, y - 1) - 2 * F(x, y - 1) - F(x + 1, y - 1);
        return Math.hypot(gx, gy);
      };
      mag[y * aw + x] = Math.max(sob(L), sob(A));
    }
  // keep the strongest ~14% of pixels (at least a clear edge), so busy photos don't turn into noise
  const sorted = Float32Array.from(mag).sort();
  const thr = Math.max(90, sorted[Math.floor(n * 0.86)]);
  const order = new Float32Array(n).fill(-1);
  const isEdge = (i) => mag[i] >= thr;
  const seen = new Uint8Array(n), seq = [];
  for (let s = 0; s < n; s++) {
    if (seen[s] || !isEdge(s)) continue;
    const q = [s];
    seen[s] = 1;
    for (let h = 0; h < q.length; h++) {
      const i = q[h], x = i % aw, y = (i / aw) | 0;
      seq.push(i);
      for (let dy = -1; dy <= 1; dy++)
        for (let dx = -1; dx <= 1; dx++) {
          const X = x + dx, Y = y + dy;
          if (X < 0 || Y < 0 || X >= aw || Y >= ah) continue;
          const j = Y * aw + X;
          if (!seen[j] && isEdge(j)) (seen[j] = 1), q.push(j);
        }
    }
  }
  seq.forEach((i, k) => (order[i] = seq.length > 1 ? k / (seq.length - 1) : 0));
  return order;
}
// Trace: the cut-out's outline (marching squares on alpha), as closed loops, longest first.
function alphaLoops(al, aw, ah) {
  const v = (x, y) => (x < 0 || y < 0 || x >= aw || y >= ah ? 0 : al[y * aw + x] >= 0.5 ? 1 : 0);
  const next = new Map(); // "x,y" -> [x, y] of the next point, walking with the inside on the right
  const add = (a, b) => next.set(a.join(","), b);
  for (let y = -1; y < ah; y++)
    for (let x = -1; x < aw; x++) {
      // cell corners: a (x,y) b (x+1,y) c (x+1,y+1) d (x,y+1); edge midpoints in pixel-centre units
      const a = v(x, y), b = v(x + 1, y), c = v(x + 1, y + 1), d = v(x, y + 1);
      const T = [x + 1, y + 0.5], R = [x + 1.5, y + 1], B = [x + 1, y + 1.5], Lf = [x + 0.5, y + 1];
      const code = a * 8 + b * 4 + c * 2 + d;
      const segs = {
        1: [[Lf, B]], 2: [[B, R]], 3: [[Lf, R]], 4: [[R, T]], 5: [[Lf, T], [R, B]], 6: [[B, T]], 7: [[Lf, T]],
        8: [[T, Lf]], 9: [[T, B]], 10: [[T, R], [B, Lf]], 11: [[T, R]], 12: [[R, Lf]], 13: [[R, B]], 14: [[B, Lf]],
      }[code];
      if (segs) for (const [p, q] of segs) add(p, q);
    }
  const loops = [];
  while (next.size) {
    const [k0] = next.keys();
    const loop = [];
    let k = k0;
    while (next.has(k)) {
      const p = next.get(k);
      next.delete(k);
      loop.push(k.split(",").map(Number));
      k = p.join(",");
    }
    if (loop.length >= 6) loops.push(loop);
  }
  // smooth the pixel stair-steps a little (two passes of neighbour averaging)
  const sm = loops.map((lp) => {
    let p = lp;
    for (let r = 0; r < 2; r++)
      p = p.map((q, i) => {
        const a = p[(i - 1 + p.length) % p.length], b = p[(i + 1) % p.length];
        return [(a[0] + 2 * q[0] + b[0]) / 4, (a[1] + 2 * q[1] + b[1]) / 4];
      });
    return [...p, p[0]];
  });
  const len = (p) => cumlen(p).at(-1);
  const big = Math.max(0, ...sm.map(len));
  return sm.filter((p) => len(p) >= Math.max(8, big * 0.03)).sort((p, q) => len(q) - len(p));
}
const clamp01 = (x) => Math.min(1, Math.max(0, x));
const revSheet = document.createElement("canvas"), revMask = document.createElement("canvas");
// Sketch then fill: the edges are inked in (in the picture's own colours, darkened like pencil) during the first
// 70%, then the picture fades in over them. Returns a w × h (× res) canvas, or null once fully there.
function sketchReveal(im, w, h, frac, res) {
  if (frac >= 1) return null;
  const I = analyseImage(im);
  const W = Math.max(1, Math.round(w * res)), H = Math.max(1, Math.round(h * res));
  revSheet.width = W;
  revSheet.height = H;
  revMask.width = I.aw;
  revMask.height = I.ah;
  const ink = clamp01(frac / 0.7), fill = clamp01((frac - 0.68) / 0.32);
  const m = revMask.getContext("2d");
  const id = m.createImageData(I.aw, I.ah);
  for (let i = 0; i < I.order.length; i++) if (I.order[i] >= 0 && I.order[i] <= ink && ink > 0) id.data[i * 4 + 3] = 255;
  m.putImageData(id, 0, 0);
  const g = revSheet.getContext("2d");
  g.clearRect(0, 0, W, H);
  g.imageSmoothingEnabled = true;
  // the lines: thickened a touch (drawn 3× with a small offset) so they read at any size
  const o = Math.max(0.75, W / I.aw / 2);
  for (const [dx, dy] of [[0, 0], [o, 0], [0, o], [o, o]]) g.drawImage(revMask, dx, dy, W, H);
  g.globalCompositeOperation = "source-in";
  g.drawImage(im, 0, 0, W, H);
  g.globalCompositeOperation = "source-atop"; // darken the inked lines only, keeping their coverage
  g.fillStyle = "rgba(0,0,0,0.45)";
  g.fillRect(0, 0, W, H);
  g.globalCompositeOperation = "source-over";
  if (fill > 0) {
    g.globalAlpha = fill;
    g.drawImage(im, 0, 0, W, H);
    g.globalAlpha = 1;
  }
  return revSheet;
}
// Trace outline (best on transparent PNG cut-outs): a line runs round the shape's outline, the picture fills in,
// then the line fades away. Colour: Draw on ▸ Line colour (white by default).
function traceReveal(L, im, w, h, frac, res) {
  if (frac >= 1) return null;
  const I = analyseImage(im);
  const W = Math.max(1, Math.round(w * res)), H = Math.max(1, Math.round(h * res));
  revSheet.width = W;
  revSheet.height = H;
  const g = revSheet.getContext("2d");
  g.clearRect(0, 0, W, H);
  const line = clamp01(frac / 0.7), fill = clamp01((frac - 0.55) / 0.4), lineA = 1 - clamp01((frac - 0.85) / 0.15);
  if (fill > 0) {
    g.globalAlpha = fill;
    g.drawImage(im, 0, 0, W, H);
    g.globalAlpha = 1;
  }
  const sx = W / I.aw, sy = H / I.ah;
  const lens = I.loops.map((p) => cumlen(p).at(-1)), total = lens.reduce((a, b) => a + b, 0);
  let left = total * line;
  g.globalAlpha = lineA;
  g.strokeStyle = (L.draw && L.draw.color) || "#ffffff";
  g.lineWidth = Math.max(1.5, Math.min(W, H) * 0.012);
  g.lineCap = g.lineJoin = "round";
  for (let i = 0; i < I.loops.length && left > 0; i++) {
    const pts = left >= lens[i] ? I.loops[i] : cutAt(I.loops[i], left);
    left -= lens[i];
    if (pts.length < 2) continue;
    g.beginPath();
    pts.forEach(([x, y], j) => (j ? g.lineTo(x * sx, y * sy) : g.moveTo(x * sx, y * sy)));
    g.stroke();
  }
  g.globalAlpha = 1;
  return revSheet;
}
// Animated GIFs and video clips: a numbered frame sequence (see scene.add_media). Frame 1 shows from the layer's
// start; GIFs loop, clips play once and hold their last frame. Speed scales the playback rate.
const seqLast = new Map(); // layer id -> last frame shown (while the next one loads during playback)
function seqIndex(L, t) {
  const q = L.seq, t0 = L.draw ? L.draw.start : startOf(L);
  if (q && q.foot) return clamp(Math.round(((video ? video.start : 0) + seenT(t)) * q.fps), 0, q.n - 1); // (follows the footage)
  if (!q || q.n < 2 || t <= t0) return 0;
  const i = Math.floor((t - t0) * q.fps * (q.speed || 1) + 1e-6);
  return q.loop === false ? Math.min(q.n - 1, i) : i % q.n;
}
const seqSrc = (L, i) => `${L.seq.dir}/${String(i + 1).padStart(4, "0")}.${L.seq.ext}`;
function layerImage(L, t) {
  if (!L.seq) return getImg(L.src);
  const i = seqIndex(L, t), q = L.seq;
  if (!playing || !inFreeze(t)) // read ahead (not while a freeze holds the frame)
    for (let k = 1; k <= 8; k++) getImg(seqSrc(L, q.loop === false ? Math.min(q.n - 1, i + k) : (i + k) % q.n));
  const im = getImg(seqSrc(L, i));
  if (im) seqLast.set(L.id, im);
  return im || seqLast.get(L.id) || getImg(L.src);
}
function drawImageLayer(L, t) {
  const st = state(L, t);
  const op = imageOpacity(L, t, st);
  const im = layerImage(L, t);
  if (!im || op <= 0.003 || st.scale <= 0.001) return;
  const w = ((L.w_pct || 20) / 100) * S.width,
    h = (w * im.naturalHeight) / im.naturalWidth;
  ctx.save();
  const M = layerCam(L, t);
  if (M) ctx.transform(M[0], M[3], M[1], M[4], M[2], M[5]);
  ctx.translate((st.x / 100) * S.width, (st.y / 100) * S.height);
  const m = localMat(st); // scale · stretch · skew · rotate
  ctx.transform(m[0], m[2], m[1], m[3], 0, 0);
  ctx.globalAlpha = ghostA * Math.min(1, op);
  const dr = L.draw || {};
  let src = im;
  if (REVEALS.has(dr.mode) && dr.end > dr.start) {
    const frac = ease(dr.ease || "linear", clamp01((t - dr.start) / (dr.end - dr.start)));
    const res = Math.min(2048 / Math.max(w, h), Math.abs(st.scale) * view.s * 1.25 || 1);
    src = (dr.mode === "brush" ? brushReveal(L, im, w, h, frac, res) : dr.mode === "sketch" ? sketchReveal(im, w, h, frac, res) : traceReveal(L, im, w, h, frac, res)) || im;
  } else if (dr.mode === "pop" && dr.end > dr.start && t < dr.end) {
    // Pop in: grows from nothing with an overshoot and a small twist that settles (timing: Starts → Done)
    const u = clamp01((t - dr.start) / (dr.end - dr.start)), k = Math.max(0, ease("back", u));
    ctx.rotate(((1 - k) * -12 * Math.PI) / 180);
    ctx.scale(k, k);
  }
  withGlow(L, "#ffffff", () => ctx.drawImage(src, -w / 2, -h / 2, w, h));
  ctx.restore();
}
// Count up (damage numbers, scores): "{n}" in the text counts from count.from to count.to over the draw-on time
function textAt(L, t) {
  const txt = String(L.text || "");
  if (!L.count) return txt;
  const dr = L.draw || {}, a = dr.start || 0, b = dr.end || 0;
  const f = b > a ? ease(dr.ease || "linear", clamp((t - a) / (b - a), 0, 1)) : 1;
  const { from = 0, to = 100, decimals = 0 } = L.count;
  const v = from + (to - from) * f;
  const n = v.toLocaleString("en-US", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
  return txt.includes("{n}") ? txt.replaceAll("{n}", n) : n;
}
function drawTextLayer(L, t) {
  const dr = L.draw || {};
  const a = dr.start || 0,
    b = dr.end || 0;
  if (t < a) return;
  const st = state(L, t);
  if (st.opacity <= 0.003) return;
  const [x0, y0, x1, y1] = L.box_pct || [40, 45, 60, 55];
  const W = S.width,
    H = S.height;
  const bw = ((x1 - x0) / 100) * W,
    bh = ((y1 - y0) / 100) * H;
  const fam = fontFamily(L.font || "Montserrat-ExtraBold.ttf");
  ctx.font = `100px "${fam}"`;
  const lines = textAt(L, t).split("\n");
  // (sized by the final text, so a counting number doesn't make the size jump around)
  const ms = (L.count ? textAt(L, Infinity).split("\n") : lines).map((ln) => ctx.measureText(ln));
  const m = ms.reduce((a, b) => (b.width > a.width ? b : a));
  const lineH = Math.max(...ms.map((q) => q.actualBoundingBoxAscent + q.actualBoundingBoxDescent || 100)) * 1.15;
  const th = lineH * lines.length;
  const sz = 100 * Math.min((bw * 0.95) / Math.max(1, m.width), (bh * 0.9) / th);
  const [ax, ay] = L.anchor || [50, 50];
  ctx.save();
  const M = layerCam(L, t);
  if (M) ctx.transform(M[0], M[3], M[1], M[4], M[2], M[5]);
  ctx.translate((st.x / 100) * W, (st.y / 100) * H);
  const lm = localMat(st);
  ctx.transform(lm[0], lm[2], lm[1], lm[3], 0, 0);
  ctx.translate((((x0 + x1) / 2 - ax) / 100) * W, (((y0 + y1) / 2 - ay) / 100) * H);
  ctx.transform(1, 0, -(L.shear || 0), 1, 0, 0);
  const frac = b > a ? ease(dr.ease || "linear", (t - a) / (b - a)) : 1;
  const ex = L.exit?.mode === "undraw" && exitAt(L, t); // un-draw: the writing wipes back off, right to left
  const shownW = (dr.mode === "write" || dr.mode === "wipe" ? frac : 1) * (ex ? 1 - ease("inout", ex.p) : 1);
  if (shownW < 1) {
    ctx.beginPath();
    ctx.rect(-bw / 2 - 4, -bh, (bw + 8) * shownW, bh * 2);
    ctx.clip();
  }
  ctx.globalAlpha = ghostA * Math.min(1, st.opacity * (dr.mode === "fade" ? frac : 1));
  ctx.font = `${sz}px "${fam}"`;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.lineJoin = "round";
  ctx.lineWidth = Math.max(2, sz * 0.1);
  ctx.strokeStyle = "#000000";
  const lh = (lineH * sz) / 100;
  const top = (-(lines.length - 1) * lh) / 2; // lines stacked, block centred in the box
  ctx.fillStyle = L.color || "#ffffff";
  if (LETTER_MODES[dr.mode]) drawLetters(L, lines, top, lh, t, a, b, dr);
  else {
    lines.forEach((ln, i) => ctx.strokeText(ln, 0, top + i * lh));
    withGlow(L, L.color || "#ffffff", () => lines.forEach((ln, i) => ctx.fillText(ln, 0, top + i * lh)));
  }
  ctx.restore();
}
// Letter by letter (like After Effects' text animators / CapCut's text presets): each letter has its own short
// animation, started one after another across the draw-on time.
const LETTER_MODES = { lpop: "pop, letter by letter", lrise: "rise, letter by letter", ltype: "type, letter by letter" };
function drawLetters(L, lines, top, lh, t, a, b, dr) {
  const all = lines.reduce((n, ln) => n + [...ln].length, 0), span = Math.max(1e-6, b - a);
  const each = dr.mode === "ltype" ? 0 : Math.min(span, Math.max(span * 0.35, 0.12)); // one letter's own animation
  const step = all > 1 ? (span - each) / (all - 1) : 0;
  const a0 = ctx.globalAlpha;
  let k = 0;
  lines.forEach((ln, li) => {
    const chars = [...ln], lw = ctx.measureText(ln).width;
    ctx.textAlign = "center";
    chars.forEach((ch, ci) => {
      const t0 = a + step * k++;
      const u = each ? clamp01((t - t0) / each) : t >= t0 ? 1 : 0;
      if (u <= 0 || ch === " ") return;
      const left = ctx.measureText(chars.slice(0, ci).join("")).width, cw = ctx.measureText(ch).width;
      ctx.save();
      ctx.translate(-lw / 2 + left + cw / 2, top + li * lh);
      if (dr.mode === "lpop") {
        const s = Math.max(0, ease("back", u));
        ctx.scale(s, s);
      } else if (dr.mode === "lrise") {
        ctx.translate(0, (1 - ease("out", u)) * lh * 0.6);
        ctx.globalAlpha = a0 * u;
      }
      ctx.strokeText(ch, 0, 0);
      withGlow(L, L.color || "#ffffff", () => ctx.fillText(ch, 0, 0));
      ctx.restore();
    });
  });
}

// The layer's box in its own rest pose (frame %): stroke points (+ line width), text box, or the image.
function localBox(L) {
  if (L.type === "flip") {
    const pts = (L.frames || []).flatMap((f) => f.strokes.flatMap((s) => s.points));
    if (!pts.length) return null;
    const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]), m = 0.4;
    return [Math.min(...xs) - m, Math.min(...ys) - m, Math.max(...xs) + m, Math.max(...ys) + m];
  }
  if (L.type === "stroke") {
    const pts = L.points || [];
    if (!pts.length) return null;
    const mx = (L.width_pct || 0.4) / 2,
      my = (mx * S.width) / S.height;
    const xs = pts.map((p) => p[0]),
      ys = pts.map((p) => p[1]);
    return [Math.min(...xs) - mx, Math.min(...ys) - my, Math.max(...xs) + mx, Math.max(...ys) + my];
  }
  if (L.type === "image") {
    const im = getImg(L.src);
    const [ax, ay] = L.anchor || [50, 50];
    const hw = (L.w_pct || 20) / 2,
      hh = im ? (hw * S.width * im.naturalHeight) / im.naturalWidth / S.height : hw;
    return [ax - hw, ay - hh, ax + hw, ay + hh];
  }
  return L.box_pct || [40, 45, 60, 55];
}
// The box on screen right now: 4 corners (top-left, top-right, bottom-right, bottom-left) after the layer's
// scale / stretch / skew / rotation and whatever it follows. It tilts and slants with the drawing.
const quad = (L, t) => quadPersp(L, t); // (17-perspective.js: in perspective when the layer is)
function quadAffine(L, t) {
  const b = localBox(L);
  if (!b) return null;
  const f = tf(L, state(L, t)),
    M = layerCam(L, t);
  return [
    [b[0], b[1]],
    [b[2], b[1]],
    [b[2], b[3]],
    [b[0], b[3]],
  ].map(([x, y]) => apply(M, ...f(x, y)));
}
// Axis-aligned bounds (scene pixels), for clicking and box-selecting.
function bbox(L, t) {
  const q = quad(L, t);
  if (!q) return null;
  const xs = q.map((p) => p[0]),
    ys = q.map((p) => p[1]);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}

// A matte's outline right now (scene pixels), or null when it isn't showing yet / is faded out.
function mattePoly(L, t) {
  const st = state(L, t);
  if ((L.points || []).length < 3 || st.opacity <= 0.003 || t < ((L.draw || {}).start || 0) - 1e-9) return null;
  const f = tf(L, st),
    M = layerCam(L, t);
  return { pts: L.points.map((p) => apply(M, ...f(p[0], p[1]))), a: Math.min(1, st.opacity) };
}
function tracePoly(pts) {
  ctx.beginPath();
  pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
  ctx.closePath();
}
// Matte: punches its filled shape out of everything drawn below it (drawings only, never the footage).
function drawMatte(L, t) {
  const m = mattePoly(L, t);
  if (!m || ghostA < 1) return;
  ctx.save();
  ctx.globalCompositeOperation = "destination-out";
  ctx.globalAlpha = m.a;
  const fe = ((L.feather_pct || 0) / 100) * S.width;
  if (fe > 0.5) ctx.filter = `blur(${fe * view.s}px)`;
  ctx.fillStyle = "#000";
  tracePoly(m.pts);
  ctx.fill();
  ctx.restore();
}
// The animation itself at time t (no footage, no editor marks), drawn through the current view.
// The preview calls it with the zoom/pan view; rendering calls it on a full-size canvas at 1:1 (see renderFrame),
// so a render is exactly what the preview shows. editing: also the 40% ghosts and pink matte outlines.
const renderSheet = document.createElement("canvas");
function drawContent(t, editing, only = null) {
  if (!(editing ? camFxLive() : true) || !camFxAt(t)) return drawContentInner(t, editing, only);
  ctx.save();
  applyCamFx(t);
  try {
    drawContentInner(t, editing, only);
  } finally {
    ctx.restore();
  }
}
// Is a drawing that isn't finished yet worth previewing at t? Not when its surface is behind or beside the camera right
// now (another camera angle, before the cut to its own): there it would be stretched over the whole picture.
function ghostInView(L, t) {
  if (!isSurface(followOf(L)) || t >= startOf(L) - 1e-6) return true;
  const size = (q) => q && Math.max(...q.map((p) => p[0])) - Math.min(...q.map((p) => p[0])) + Math.max(...q.map((p) => p[1])) - Math.min(...q.map((p) => p[1]));
  const now = size(quadPersp(L, t)), own = size(quadPersp(L, startOf(L)));
  return !!now && (!own || now < own * 2.5);
}
function drawContentInner(t, editing, only = null) {
  const shown = (L) => L.visible !== false && (!only || only.has(L.id));
  // while paused: anything that isn't finished yet at the playhead shows at 40%, in its finished pose,
  // so a stroke you just drew doesn't vanish
  const ghosts = () => {
    if (!editing || playing || !$("o-ghost").checked) return;
    ghostA = 0.4;
    let stuck = []; // (ones in a row on surfaces: drawn together, like the real thing)
    const flush = () => stuck.length && (drawLayers(stuck, t), (stuck = []));
    for (const L of S.layers) {
      if (!shown(L) || L.matte || (L.out != null && t >= L.out) || (L.in != null && t < L.in)) continue;
      const end = endOf(L);
      // (stuck to something: where that is now, or it shows off the spot it was just drawn on)
      if (end <= t + 1e-6) continue;
      if (!followOf(L)) flush(), drawLayer({ ...L, draw: undefined }, end);
      else if (ghostInView(L, t)) stuck.push({ ...L, draw: undefined });
    }
    flush();
    ghostA = 1;
  };
  const mattes = S.layers.filter((L) => L.matte && shown(L));
  if (!mattes.length) {
    ghosts();
    drawLayers(S.layers.filter(shown), t);
    return;
  }
  // drawings go on their own sheet so a matte can cut them out without cutting the footage
  const sheet = editing ? layerCv : renderSheet;
  sheet.width = ctx.canvas.width;
  sheet.height = ctx.canvas.height;
  const main = ctx;
  ctx = sheet.getContext("2d");
  ctx.setTransform(main.getTransform()); // the view (and any camera move)
  ghosts();
  drawLayers(S.layers.filter(shown), t);
  ctx = main;
  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.drawImage(sheet, 0, 0);
  ctx.restore();
  if (editing && !playing) {
    // where the mattes are (pink), only while editing
    const u = dpr() / view.s;
    ctx.save();
    ctx.strokeStyle = "#ff4fd8";
    ctx.lineWidth = 1.5 * u;
    ctx.setLineDash([4 * u, 4 * u]);
    for (const L of mattes) {
      const m = mattePoly(L, t);
      if (m) (tracePoly(m.pts), ctx.stroke());
    }
    ctx.restore();
  }
}
// ---- Filters (web/filters.json): a stack per layer, applied to the layer's own pixels in order. "css" ones are
// the browser's built-in canvas filters, "gl" ones small WebGL passes (fxgl.mjs), "geom" ones move the drawing
// itself (line boil). Any number setting can be keyframed: its keys live in L.keys["fx.<id>.<setting>"].
const fxKey = (f, p) => `fx.${f.id}.${p}`;
function fxVal(L, f, p, t) {
  const ks = (L.keys || {})[fxKey(f, p)];
  return ks && ks.length ? valueAt(ks, t, f[p]) : f[p];
}
const activeFx = (L) => (L.filters || []).filter((f) => f.on !== false && FX[f.type]);
const hash = (n) => {
  const x = Math.sin(n * 127.1 + 311.7) * 43758.5453;
  return (x - Math.floor(x)) * 2 - 1;
};
// line boil: every 1/fps s the line is "redrawn" with a slightly different smooth wobble (hand-drawn animation look)
function boil(L, t, pts) {
  const f = activeFx(L).find((g) => g.type === "boil");
  if (!f) return pts;
  const amp = (fxVal(L, f, "amount", t) / 100) * S.width;
  if (amp <= 0) return pts;
  const seed = Math.floor(t * Math.max(1, fxVal(L, f, "fps", t)) + 1e-6) * 7.31;
  const noise = (u, k) => {
    const i = Math.floor(u), fr = u - i, s2 = fr * fr * (3 - 2 * fr);
    return hash(i + seed + k) * (1 - s2) + hash(i + 1 + seed + k) * s2;
  };
  return pts.map((q, i) => [q[0] + amp * noise(i / 6, 0), q[1] + amp * noise(i / 6, 91.7), q[2], q[3]]);
}
function cssFilter(L, f, t, px) {
  const v = (p) => fxVal(L, f, p, t);
  const rgba = (hex, a) => `rgba(${parseInt(hex.slice(1, 3), 16)},${parseInt(hex.slice(3, 5), 16)},${parseInt(hex.slice(5, 7), 16)},${a})`;
  switch (f.type) {
    case "brightness": case "contrast": case "saturate": case "grayscale": case "sepia": case "invert":
      return `${f.type}(${v("amount")})`;
    case "hue":
      return `hue-rotate(${v("deg")}deg)`;
    case "blur":
      return `blur(${v("radius") * px}px)`;
    case "glow": {
      const one = `drop-shadow(0 0 ${v("size") * px}px ${f.color || "#ffffff"})`;
      return Array(Math.max(1, Math.round(v("strength")))).fill(one).join(" ");
    }
    case "shadow":
      return `drop-shadow(${v("x") * px}px ${v("y") * px}px ${v("blur") * px}px ${rgba(f.color || "#000000", v("opacity"))})`;
  }
  return "";
}
// how far (canvas pixels) a layer's line ends, glow and filters reach outside its box; px = 1% of the frame width
function fxSpread(L, t, fx, px) {
  const v = (f, p) => Math.abs(fxVal(L, f, p, t) || 0);
  let spread = ((L.width_pct || 0.4) * 5 + (L.glow ? (L.glow.radius_pct || 1) * 3 : 0)) * px + 4;
  for (const f of fx) {
    if (f.type === "blur") spread += v(f, "radius") * 3 * px;
    if (f.type === "glow") spread += v(f, "size") * 3 * Math.max(1, v(f, "strength")) * px;
    if (f.type === "shadow") spread += (Math.max(v(f, "x"), v(f, "y")) + v(f, "blur") * 3) * px;
    if (f.type === "stroke") spread += v(f, "size") * px;
    if (f.type === "rgbsplit") spread += v(f, "offset") * px;
    if (f.type === "pixelate") spread += v(f, "size") * px;
  }
  return spread;
}
const fxSheets = [];
let fxDepth = 0;
// While playing or dragging, a layer whose glow / shadow / blur is changing (so it can't come from the cache) is
// filtered at half size and stretched back up (a quarter of the pixels, and half the blur width: several times
// quicker), then for glow / shadow its line is drawn again sharp on top. Paused previews, the cache and renders
// always use the full-size filters.
const LOW_FX = new Set(["glow", "shadow", "blur"]);
const lowA = document.createElement("canvas"), lowB = document.createElement("canvas");
let cacheDrawing = false; // true while a layer is drawn into the preview cache (that copy is kept: full quality)
const lowFxOk = (fx) =>
  previewDraw && !cacheDrawing && !layerCacheOff && (playing || pointerHeld) && fx.every((f) => FX[f.type].kind === "css") && fx.some((f) => LOW_FX.has(f.type));
function drawFilteredLow(L, t, fx, x0, y0, x1, y1, m, px) {
  const r = 0.5, w = Math.ceil((x1 - x0) * r), h = Math.ceil((y1 - y0) * r);
  for (const c of [lowA, lowB]) {
    if (c.width !== w || c.height !== h) (c.width = w), (c.height = h);
    else c.getContext("2d").reset();
  }
  const main = ctx, a = lowA.getContext("2d"), b = lowB.getContext("2d");
  a.setTransform(m.a * r, m.b * r, m.c * r, m.d * r, (m.e - x0) * r, (m.f - y0) * r);
  ctx = a;
  try {
    drawLayerRaw(L, t);
  } finally {
    ctx = main;
  }
  b.filter = fx.map((f) => cssFilter(L, f, t, px * r)).join(" ") || "none";
  b.drawImage(lowA, 0, 0);
  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.imageSmoothingEnabled = true;
  ctx.drawImage(lowB, x0, y0, w / r, h / r);
  ctx.restore();
  // the sharp line over its soft halo (not for a blurred layer, and not see-through ones: they'd show twice)
  if (fx.some((f) => f.type === "blur") || !fx.some((f) => f.type === "glow" || f.type === "shadow") || state(L, t).opacity < 0.99) return;
  ctx.save();
  ctx.filter = fx.filter((f) => !LOW_FX.has(f.type)).map((f) => cssFilter(L, f, t, px)).join(" ") || "none";
  drawLayerRaw(L, t);
  ctx.restore();
}
// draw L through its filters: onto its own transparent sheet (same view), then the passes, then onto ctx
function drawFiltered(L, t, fx) {
  const main = ctx;
  const sheet = (fxSheets[fxDepth] ||= document.createElement("canvas"));
  const px = S.width * view.s / 100; // 1% of the frame width, in sheet pixels
  // only the area around the layer: its box on the canvas, plus however far the filters spread it
  const CW = main.canvas.width, CH = main.canvas.height, m = main.getTransform();
  const b = bbox(L, t);
  let x0 = 0, y0 = 0, x1 = CW, y1 = CH;
  if (b && !L.follow) {
    const spread = fxSpread(L, t, fx, px);
    // (all four corners through the whole transform: a camera move can rotate the view)
    const cs = [[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]]];
    const xs = cs.map(([x, y]) => m.a * x + m.c * y + m.e), ys = cs.map(([x, y]) => m.b * x + m.d * y + m.f);
    x0 = Math.max(0, Math.floor(Math.min(...xs) - spread));
    y0 = Math.max(0, Math.floor(Math.min(...ys) - spread));
    x1 = Math.min(CW, Math.ceil(Math.max(...xs) + spread));
    y1 = Math.min(CH, Math.ceil(Math.max(...ys) + spread));
    if (x1 - x0 < 1 || y1 - y0 < 1) return; // entirely off the canvas
  }
  if (lowFxOk(fx)) return drawFilteredLow(L, t, fx, x0, y0, x1, y1, m, px);
  fxDepth++;
  ctx = sheet.getContext("2d");
  if (sheet.width !== x1 - x0 || sheet.height !== y1 - y0) (sheet.width = x1 - x0), (sheet.height = y1 - y0);
  else ctx.reset(); // (same size: cleared and its settings back to new, without making a new canvas)
  ctx.setTransform(m.a, m.b, m.c, m.d, m.e - x0, m.f - y0);
  try {
    drawLayerRaw(L, t);
  } finally {
    ctx = main;
    fxDepth--;
  }
  const frame = Math.round(t * fps());
  const passes = fx
    .filter((f) => FX[f.type].kind === "gl")
    .map((f) => {
      const v = (p) => fxVal(L, f, p, t);
      const rgb = (hex) => [1, 3, 5].map((i) => parseInt((hex || "#000000").slice(i, i + 2), 16) / 255);
      const rad = (deg) => (deg * Math.PI) / 180; // screen angle -> GL (y up)
      if (f.type === "stroke") return { type: "stroke", a: v("size") * px, c: v("opacity"), col: rgb(f.color) };
      if (f.type === "bevel") return { type: "bevel", a: v("size") * px, b: rad(v("angle")), c: v("depth"), col: rgb(f.color), col2: rgb(f.color2) };
      if (f.type === "innershadow")
        return { type: "innershadow", a: v("distance") * px, b: rad(v("angle")), c: v("opacity"), col: rgb(f.color), box: [v("softness") * px, 0, 0, 0] };
      if (f.type === "innerglow") return { type: "innerglow", a: v("size") * px, c: v("opacity"), col: rgb(f.color) };
      if (f.type === "overlay") return { type: "overlay", c: v("opacity"), col: rgb(f.color) };
      if (f.type === "gradient") {
        // the layer's box on the sheet, as 0..1 with y up (GL)
        const bb = b || [0, 0, S.width, S.height], W2 = sheet.width, H2 = sheet.height;
        const sx = (x) => (m.a * x + m.e - x0) / W2, sy = (y) => 1 - (m.d * y + m.f - y0) / H2;
        return { type: "gradient", b: rad(v("angle")), c: v("opacity"), col: rgb(f.color), col2: rgb(f.color2), box: [sx(bb[0]), sy(bb[3]), sx(bb[2]), sy(bb[1])] };
      }
      if (f.type === "grain") return { type: "grain", a: v("amount"), b: v("size") * px, seed: frame * 1.618 };
      if (f.type === "rgbsplit") return { type: "rgbsplit", a: v("offset") * px, b: (v("angle") * Math.PI) / 180 };
      if (f.type === "pixelate") return { type: "pixelate", a: v("size") * px };
      return { type: "posterize", a: v("levels") };
    });
  const src = passes.length ? runPasses(sheet, passes) : sheet;
  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.filter = fx.filter((f) => FX[f.type].kind === "css").map((f) => cssFilter(L, f, t, px)).join(" ") || "none";
  ctx.drawImage(src, 0, 0, sheet.width, sheet.height, x0, y0, sheet.width, sheet.height);
  ctx.restore();
}
// Layers, bottom to top. Ones in a row that are stuck to the same surface at the same moment are drawn flat together
// and put in perspective once: hundreds of strokes on a wall cost about as much as one (see drawRun, 17).
function drawLayers(Ls, t) {
  if (layerCacheOff) return Ls.forEach((L) => drawLayer(L, t));
  for (let i = 0; i < Ls.length; ) {
    const key = runKey(Ls[i], t);
    let j = i + 1;
    if (key) while (j < Ls.length && runKey(Ls[j], t) === key) j++;
    if (j - i < 2 || !drawRun(Ls.slice(i, j), t)) for (let k = i; k < j; k++) drawLayer(Ls[k], t);
    i = j;
  }
}
function drawLayer(L, t) {
  if (L.out != null && t >= L.out - 1e-9) return; // ended (trimmed)
  if (L.in != null && t < L.in - 1e-9) return; // not on yet (its start was trimmed)
  if (previewDraw && ghostA === 1 && !layerCacheOff && drawCached(L, t)) return;
  drawLayerNow(L, t);
}
function drawLayerNow(L, t) {
  const front = L.behind && ghostA === 1 && frontPicture(L, t);
  if (front) return drawBehind(L, t, front);
  drawLayerWhole(L, t);
}
// ---- Going behind (L.behind, on a surface placed with a Dolly take): what's in front of the surface on this video
// frame is cut out of the layer, whatever kind it is and with all its effects. The pictures are made by the app from the
// take's depth (scene.behind_job) and named by the video's frame numbers.
const frontSrc = (k, t, ahead = 0) => {
  const f = Math.round((video.start + seenT(t)) * k.front.fps) + ahead;
  return f >= k.front.from && f <= k.front.to ? `${k.front.dir}/${String(f).padStart(6, "0")}.png` : null;
};
const frontOf = (L) => (L.behind && video && trackById(followOf(L))?.front ? trackById(followOf(L)) : null);
const frontLast = new Map(); // tracker id -> last picture shown (while the next one loads)
function frontPicture(L, t) {
  const k = frontOf(L), src = k && frontSrc(k, t);
  if (!src) return null;
  if (!inFreeze(t)) for (let i = 1; i <= (playing ? 10 : 2); i++) { const s = frontSrc(k, t, i); if (s) getImg(s); }
  const im = getImg(src);
  if (im) frontLast.set(k.id, im);
  return im || frontLast.get(k.id) || null;
}
function drawBehind(L, t, front, drawIt = () => drawLayerWhole(L, t)) {
  const sh = onSheet("behind", drawIt);
  const main = ctx;
  ctx = sh.getContext("2d"); // (still in the scene's own view: the picture covers the whole frame, like the footage)
  ctx.save();
  ctx.globalCompositeOperation = "destination-out";
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(front, 0, 0, S.width, S.height);
  ctx.restore();
  ctx = main;
  blitSheet(sh);
}
function drawLayerWhole(L, t) {
  if (L.spot && L.type === "stroke") return drawSpot(L, t);
  if (L.clip && ghostA === 1 && !L.matte) {
    const base = clipBase(L);
    if (base) return drawClipped(L, base, t);
  }
  drawLayerFx(L, t);
}
function drawLayerFx(L, t) {
  const H = layerHom(L, t); // on a tracked surface, or tilted in 3D: drawn in true perspective
  if (H) return drawWarped(L, t, H);
  if (L.mblur && ghostA === 1 && !L.matte && movingAt(L, t)) return drawMotionBlur(L, t);
  drawLayerFiltered(L, t);
}
function drawLayerFiltered(L, t) {
  const fx = L.matte ? [] : activeFx(L).filter((f) => FX[f.type].kind !== "geom");
  if (fx.length && ghostA === 1) return drawFiltered(L, t, fx);
  drawLayerRaw(L, t);
}
// ---- Preview cache for layers that aren't changing. Glow / shadow / blur filters and spotlights are slow to draw
// (on a machine without a strong graphics card, a few of them can take most of a frame). A layer that looks the same
// as it did last frame (nothing keyed is moving, it isn't drawing on or exiting, it doesn't follow anything) is
// drawn once onto its own small canvas, and that canvas is copied from then on. Its signature is the whole layer
// plus the view, so any edit, zoom or pan redraws it. Preview only: renders and exports always draw every layer
// fresh, so they stay exact.
let previewDraw = false; // true only while draw() draws the preview's layers
const layerCache = new Map(); // layer id -> { key, txt, cv, x0, y0, seen, seenTxt, used }
const LAYER_CACHE_PX = 16e6; // at most ~64 MB of cached pixels; past that, layers are simply drawn
let layerCachePx = 0, cacheFrame = 0, layerCacheOff = false; // (off: every preview shortcut off, for timing tests)
// A layer's settings as text. While playing, a layer's text is kept from frame to frame (turning every point of every
// stroke into text again was over a third of the page's own work): every change to a layer ends in a draw() of its own,
// and any draw() that isn't the next playback frame starts this afresh. Not while recording or dragging (those change
// layers as it plays).
let layerTexts = new WeakMap(), playTick = false; // (playTick: this draw() is just the next playback frame)
function layerText(L) {
  let s = layerTexts.get(L);
  if (s === undefined) layerTexts.set(L, (s = JSON.stringify(L)));
  return s;
}
// what decides the layer's look apart from its own settings, or null when it may look different a frame later
function stillSig(L, t, flat = false) { // (flat: as drawn before its surface carries it)
  if ((followOf(L) && !flat) || L.parent || L.seq || L.type === "flip" || L.clip || L.matte) return null;
  if ((L.loopfx && LOOPS[L.loopfx.mode]) || exitAt(L, t)) return null;
  if (activeFx(L).some((f) => FX[f.type].moving)) return null; // grain, line boil: new every frame
  if (L.type === "image" && !getImg(L.src)) return null; // (still loading)
  if (L.type === "text" && !fontsDone.has(fontFamily(L.font || "Montserrat-ExtraBold.ttf"))) return null;
  const e = 1e-6;
  let ph = "";
  for (const ks of Object.values(L.keys || {})) {
    if (!ks || ks.length < 2) continue;
    let lo = Infinity, hi = -Infinity;
    for (const k of ks) (lo = Math.min(lo, k[0])), (hi = Math.max(hi, k[0]));
    if (t > lo + e && t < hi - e) return null; // between its keys: moving
    ph += t >= hi - e ? "1" : "0"; // (before its first key or after its last: holding still)
  }
  const dr = L.draw;
  if (dr) {
    let a = dr.start || 0, b = Math.max(a, dr.end || 0);
    if (dr.mode === "measured") for (const p of L.points || []) if (p[3] != null) (a = Math.min(a, p[3])), (b = Math.max(b, p[3]));
    if (t >= a - e && t <= b + e) return null; // drawing on (or right at its start / end)
    ph += t > b ? "2" : "0";
  }
  return ph;
}
// The cache is used once a layer's signature was the same on the frame before (so a layer being dragged, or carried
// by a camera move, is just drawn: no canvas made and thrown away every frame). true = drawn from the cache.
function drawCached(L, t) {
  const s = stillSig(L, t);
  if (s === null) return false;
  const m = ctx.getTransform(), CW = ctx.canvas.width, CH = ctx.canvas.height;
  const key = `${m.a},${m.b},${m.c},${m.d},${m.e},${m.f}|${CW}x${CH}|${view.s}|${S.width}x${S.height}|${S.fps}|${S.duration}|${s}`, txt = layerText(L);
  let c = layerCache.get(L.id);
  if (!c) layerCache.set(L.id, (c = { key: null, txt: null, cv: null, seen: null, seenTxt: null }));
  c.used = cacheFrame;
  if (c.key !== key || c.txt !== txt) {
    const again = c.seen === key && c.seenTxt === txt;
    (c.seen = key), (c.seenTxt = txt);
    if (!again) {
      if (c.cv) (layerCachePx -= c.cv.width * c.cv.height), (c.cv.width = c.cv.height = 0), (c.key = null);
      return false;
    }
    // its area on the canvas: everything for a spotlight or a 3D-tilted layer, else its box plus however far its
    // line ends, glow and filters spread
    let x0 = 0, y0 = 0, x1 = CW, y1 = CH;
    if (!L.spot && !layerHom(L, t)) {
      const q = quad(L, t);
      if (!q) return false;
      const px = (S.width * view.s) / 100, k = Math.max(1, Math.hypot(m.a, m.b) / (view.s || 1));
      const fx = activeFx(L).filter((f) => FX[f.type].kind !== "geom");
      const spread = (fxSpread(L, t, fx, px) + 2 * px) * k + 4;
      const xs = q.map(([x, y]) => m.a * x + m.c * y + m.e), ys = q.map(([x, y]) => m.b * x + m.d * y + m.f);
      x0 = Math.max(0, Math.floor(Math.min(...xs) - spread));
      y0 = Math.max(0, Math.floor(Math.min(...ys) - spread));
      x1 = Math.min(CW, Math.ceil(Math.max(...xs) + spread));
      y1 = Math.min(CH, Math.ceil(Math.max(...ys) + spread));
      if (x1 - x0 < 1 || y1 - y0 < 1) return false;
    }
    const w = x1 - x0, h = y1 - y0, old = c.cv ? c.cv.width * c.cv.height : 0;
    if (layerCachePx - old + w * h > LAYER_CACHE_PX) return false; // (full: drawn as normal)
    c.cv ||= document.createElement("canvas");
    const g = c.cv.getContext("2d");
    if (c.cv.width !== w || c.cv.height !== h) (c.cv.width = w), (c.cv.height = h);
    else g.reset();
    layerCachePx += w * h - old;
    g.setTransform(m.a, m.b, m.c, m.d, m.e - x0, m.f - y0);
    const main = ctx;
    ctx = g;
    cacheDrawing = true;
    try {
      drawLayerNow(L, t);
    } finally {
      ctx = main;
      cacheDrawing = false;
    }
    Object.assign(c, { key, txt, x0, y0 });
  }
  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.globalAlpha = 1;
  ctx.globalCompositeOperation = "source-over";
  ctx.filter = "none";
  ctx.drawImage(c.cv, c.x0, c.y0);
  ctx.restore();
  return true;
}
// after each preview draw: forget layers that weren't drawn (deleted, hidden, off, moving), giving back their memory
function pruneLayerCache() {
  for (const [id, c] of layerCache) {
    if (c.used === cacheFrame) continue;
    if (c.cv) (layerCachePx -= c.cv.width * c.cv.height), (c.cv.width = c.cv.height = 0);
    layerCache.delete(id);
  }
  cacheFrame++;
}
// Offscreen sheets the size of the canvas, drawn with the same view transform (one per purpose, so they can nest).
const sheets = new Map();
function onSheet(name, fn) {
  let sh = sheets.get(name);
  if (!sh) sheets.set(name, (sh = document.createElement("canvas")));
  const main = ctx;
  const g = sh.getContext("2d");
  if (sh.width !== main.canvas.width || sh.height !== main.canvas.height) {
    sh.width = main.canvas.width; // (a resize also clears it)
    sh.height = main.canvas.height;
  } else {
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.clearRect(0, 0, sh.width, sh.height); // reuse the sheet: no new canvas memory every frame
  }
  g.globalAlpha = 1;
  g.globalCompositeOperation = "source-over";
  g.filter = "none";
  g.setTransform(main.getTransform());
  ctx = g;
  try {
    fn();
  } finally {
    ctx = main;
  }
  return sh;
}
// after a render: give back the full-size sheets it drew on (at 4K each is 33 MB; the preview makes its own again)
function freeSheets() {
  for (const c of [renderSheet, ...sheets.values(), ...fxSheets]) c.width = c.height = 1;
}
function blitSheet(sh) {
  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.drawImage(sh, 0, 0);
  ctx.restore();
}
// ---- Clipping mask (Procreate): a clipped layer only shows where the layer below it (its base: the first layer
// below that isn't clipped itself) has ink. Several clipped layers in a row share one base. Soft edge feathers it,
// Invert shows it only OUTSIDE the base. The base can be hidden (eye off) and still masks: that's a layer mask.
function clipBase(L) {
  let j = S.layers.indexOf(L) - 1;
  while (j >= 0 && S.layers[j].clip) j--;
  return j >= 0 ? S.layers[j] : null;
}
function drawClipped(L, base, t) {
  const c = typeof L.clip === "object" ? L.clip : {};
  const m = onSheet("clipBase", () => drawLayerFx(base, t));
  const sh = onSheet("clipLayer", () => drawLayerFx(L, t));
  const g = sh.getContext("2d");
  g.save();
  g.setTransform(1, 0, 0, 1, 0, 0);
  g.globalCompositeOperation = c.invert ? "destination-out" : "destination-in";
  const fe = ((c.feather_pct || 0) / 100) * S.width * view.s;
  if (fe > 0.3) g.filter = `blur(${fe}px)`;
  g.drawImage(m, 0, 0);
  g.restore();
  blitSheet(sh);
}
// ---- Motion blur: the layer drawn at several moments across the shutter (the last half frame) and averaged.
function movingAt(L, t) {
  const dt = 0.5 / fps();
  const a = quad(L, t), b = quad(L, t - dt);
  if (!a || !b) return false;
  return a.some((p, i) => Math.hypot(p[0] - b[i][0], p[1] - b[i][1]) > 0.75);
}
function drawMotionBlur(L, t) {
  const n = 8, span = ((typeof L.mblur === "object" && L.mblur.shutter) || 0.5) / fps();
  const acc = onSheet("mbAcc", () => {});
  const ag = acc.getContext("2d");
  ag.setTransform(1, 0, 0, 1, 0, 0);
  ag.globalCompositeOperation = "lighter"; // adding n copies at 1/n each = their average
  ag.globalAlpha = 1 / n;
  for (let i = 0; i < n; i++) {
    const one = onSheet("mbOne", () => drawLayerFiltered(L, t - (span * i) / (n - 1)));
    ag.drawImage(one, 0, 0);
  }
  blitSheet(acc);
}
// ---- Flipbook (Animation Assist): frames of hand-drawn strokes. Frame i shows from its time until the next
// frame; the last one for `hold` video frames. Loop: the frames repeat until the layer ends.
function flipFrameAt(L, t) {
  const F = L.frames || [];
  if (!F.length || t < F[0].t - 1e-9) return null;
  const hold = (L.hold || 2) / fps();
  if (L.loop && F.length > 1) {
    const span = F.at(-1).t + hold - F[0].t;
    if (t >= F[0].t + span) t = F[0].t + ((t - F[0].t) % span);
  }
  let i = F.length - 1;
  while (i > 0 && F[i].t > t + 1e-9) i--;
  if (!L.loop && i === F.length - 1 && t >= F[i].t + hold - 1e-9 && L.out == null) return F[i]; // last one stays
  return F[i];
}
const flipStroke = (L, s, colour) => ({
  ...L, type: "stroke", frames: undefined, draw: undefined, points: s.points, color: colour || s.color,
  width_pct: s.width_pct, crisp: s.crisp, closed: s.closed, fill: colour ? undefined : s.fill, dash: s.dash,
});
function drawFlipLayer(L, t, frame = flipFrameAt(L, t), colour = null) {
  if (!frame) return;
  for (const s of frame.strokes) drawStrokeLayer(flipStroke(L, s, colour), t);
}
// ---- Camera moves (Camera menu): shake, zoom punch, push in… keyframes on the whole frame, about its centre.
// They show in renders and while playing (or always, with the camera toggle under the frame).
function camFxAt(t) {
  const k = S.cam_fx;
  if (!k) return null;
  const v = (p, d) => valueAt(k[p], t, d);
  const x = v("x", 0), y = v("y", 0), s = v("scale", 1), r = v("rot", 0);
  if (!x && !y && s === 1 && !r) return null;
  return { x, y, s, r };
}
function applyCamFx(t) {
  const c = camFxAt(t);
  if (!c) return;
  const W = S.width, H = S.height;
  ctx.translate(W / 2 + (c.x / 100) * W, H / 2 + (c.y / 100) * H);
  ctx.rotate((c.r * Math.PI) / 180);
  ctx.scale(c.s, c.s);
  ctx.translate(-W / 2, -H / 2);
}
const camFxLive = () => playing || ($("o-camfx") && $("o-camfx").checked);
function drawLayerRaw(L, t) {
  if (L.type === "flip") drawFlipLayer(L, t);
  else if (L.type === "stroke" && L.matte) drawMatte(L, t);
  else if (L.type === "stroke") drawStrokeLayer(L, t);
  else if (L.type === "image") drawImageLayer(L, t);
  else if (L.type === "text") drawTextLayer(L, t);
}
// The transform box around the selected layer: corners scale, side handles stretch (Ctrl: skew),
// a knob above rotates, all about the pivot.
function handles(L) {
  const multi = sels.size > 1;
  let q, pivot;
  if (multi) {
    const bs = selectedLayers().map((M) => bbox(M, T)).filter(Boolean);
    if (!bs.length) return null;
    const b = [Math.min(...bs.map((v) => v[0])), Math.min(...bs.map((v) => v[1])), Math.max(...bs.map((v) => v[2])), Math.max(...bs.map((v) => v[3]))];
    q = [
      [b[0], b[1]],
      [b[2], b[1]],
      [b[2], b[3]],
      [b[0], b[3]],
    ];
    pivot = [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2];
  } else {
    q = quad(L, T);
    if (!q) return null;
    const st = state(L, T);
    pivot = apply(layerCam(L, T), (st.x / 100) * S.width, (st.y / 100) * S.height);
  }
  const u = dpr() / view.s;
  const mid = (a, b) => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
  const sides = [mid(q[0], q[1]), mid(q[1], q[2]), mid(q[2], q[3]), mid(q[3], q[0])]; // top, right, bottom, left
  const c = mid(q[0], q[2]);
  const n = [sides[0][0] - c[0], sides[0][1] - c[1]];
  const nl = Math.hypot(...n) || 1;
  return { corners: q, sides, rot: [sides[0][0] + (n[0] / nl) * 26 * u, sides[0][1] + (n[1] / nl) * 26 * u], pivot, multi };
}
// Which handle is under the pointer: "rot", "scale", or a side: "sx" (left/right) / "sy" (top/bottom);
// with Ctrl held, sides skew instead: "ky" (left/right) / "kx" (top/bottom).
function handleAt(p, e) {
  const L = sel && layer();
  if (!L || tool !== "select") return null;
  const h = handles(L);
  if (!h) return null;
  const r = (9 * dpr()) / view.s;
  const near = (q) => Math.hypot(p[0] - q[0], p[1] - q[1]) < r;
  if (near(h.rot)) return "rot";
  if (h.corners.some(near)) return "scale";
  const i = h.sides.findIndex(near);
  if (i < 0) return null;
  const skew = e && (e.ctrlKey || e.metaKey);
  return i % 2 ? (skew ? "ky" : "sx") : skew ? "kx" : "sy";
}

// A handle drag on a group's box: one 2x2 change G about the box centre, applied to every member exactly
// (position moved by G, its own matrix becomes G·M, written back as rotate / stretch / skew; keys if keyed).
function groupTransform(e) {
  const p = toScene(e);
  const c = drag.pivot,
    u = drag.loc(p),
    u0 = drag.u0;
  let G = [1, 0, 0, 1];
  if (drag.mode === "scale") {
    const f = Math.max(0.01, Math.hypot(p[0] - c[0], p[1] - c[1]) / drag.d0);
    G = [f, 0, 0, f];
  } else if (drag.mode === "rot") {
    let r = ((Math.atan2(p[1] - c[1], p[0] - c[0]) - drag.a0) * 180) / Math.PI;
    if (e.shiftKey) r = Math.round(r / 15) * 15;
    const a = (r * Math.PI) / 180;
    G = [Math.cos(a), -Math.sin(a), Math.sin(a), Math.cos(a)];
  } else if (drag.mode === "sx" || drag.mode === "sy") {
    const i = drag.mode === "sx" ? 0 : 1;
    const f = Math.abs(u0[i]) > 1 ? u[i] / u0[i] : 1;
    G = e.shiftKey ? [f, 0, 0, f] : i ? [1, 0, 0, f] : [f, 0, 0, 1];
  } else if (drag.mode === "kx") {
    G = [1, Math.abs(u0[1]) > 1 ? (u[0] - u0[0]) / u0[1] : 0, 0, 1];
  } else if (drag.mode === "ky") {
    G = [1, 0, Math.abs(u0[0]) > 1 ? (u[1] - u0[1]) / u0[0] : 0, 1];
  }
  const mul = (A, B) => [A[0] * B[0] + A[1] * B[2], A[0] * B[1] + A[1] * B[3], A[2] * B[0] + A[3] * B[2], A[2] * B[1] + A[3] * B[3]];
  const deg = (r) => (r * 180) / Math.PI;
  for (const g of drag.group) {
    const L = layer(g.id);
    if (!L) continue;
    Object.assign(L, JSON.parse(g.orig));
    const st = g.st;
    // where its pivot goes
    const px = (st.x / 100) * S.width - c[0],
      py = (st.y / 100) * S.height - c[1];
    setProp(L, "x", +(((c[0] + G[0] * px + G[1] * py) / S.width) * 100).toFixed(3));
    setProp(L, "y", +(((c[1] + G[2] * px + G[3] * py) / S.height) * 100).toFixed(3));
    // its shape: G·M = R·[[sx, tan(kx)·sy], [0, sy]]  (rotation, stretch, sideways skew)
    const m = mul(G, localMat(st));
    let th = Math.atan2(m[2], m[0]);
    const sxA = Math.hypot(m[0], m[2]);
    const cs = Math.cos(th),
      sn = Math.sin(th);
    const syA = -sn * m[1] + cs * m[3];
    const tx = (cs * m[1] + sn * m[3]) / (Math.abs(syA) > 1e-9 ? syA : 1e-9);
    let r = deg(th);
    r += 360 * Math.round((st.rot - r) / 360); // stay near its old angle (no sudden spin)
    const sc = st.scale || 1;
    const put = (k, v, old) => Math.abs(v - old) > 1e-6 && setProp(L, k, v);
    put("rot", +r.toFixed(3), st.rot);
    put("sx", +(sxA / sc).toFixed(4), st.sx);
    put("sy", +(syA / sc).toFixed(4), st.sy);
    put("kx", +Math.max(-85, Math.min(85, deg(Math.atan(tx)))).toFixed(3), st.kx);
    put("ky", 0, st.ky);
  }
}

let livePen = null; // the stroke being drawn right now
const footHold = document.createElement("canvas");
let heldT = null; // the footage time of the last picture drawn
let footKey = null; // which footage frame footHold holds
// While a stroke is being drawn nothing under it changes, so the frame under it (footage, layers, effects) is drawn
// once into penBase and each new pen sample only repaints the new stroke over that picture: a 2,000-point stroke
// over a busy scene stays as smooth as the first point.
const penBase = document.createElement("canvas");
let penBaseKey = null;
const penBaseWanted = () =>
  livePen ? [cv.width, cv.height, view.s, view.ox, view.oy, T, S.layers.length, video ? vid.currentTime + ":" + vid.readyState : ""].join() : null;
// The video's picture right now, with the footage time it's from. Playing, that's the frame the player has reached,
// whatever the clock says (a VideoFrame holds one frame and its time, so the two can't differ).
function videoPicture() {
  if (!playing || typeof VideoFrame === "undefined") return { im: vid };
  try {
    const im = new VideoFrame(vid);
    return { im, t: im.timestamp / 1e6 - video.start };
  } catch {
    return { im: vid };
  }
}
function draw() {
  if (!S) return;
  const pic = video && vid.readyState >= 2 && !vid.seeking ? videoPicture() : null;
  if (pic) heldT = pic.t ?? seenT(T, 0);
  const at = playing && video ? (pic ? pic.t : heldT) : null; // (mid-seek: the picture held on screen)
  const lag = at != null && $("o-bg").checked ? at - seenT(T, 0) : 0;
  footLag = Math.abs(lag) < 1 ? lag : 0;
  try {
    drawNow(pic?.im || null);
  } finally {
    footLag = 0;
    if (pic && pic.im !== vid) pic.im.close();
  }
}
function drawNow(footage) {
  if (!playTick || rec || pointerHeld) layerTexts = new WeakMap();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  const baseKey = penBaseWanted();
  if (baseKey && baseKey === penBaseKey) {
    ctx.clearRect(0, 0, cv.width, cv.height);
    ctx.drawImage(penBase, 0, 0);
    ctx.setTransform(view.s, 0, 0, view.s, view.ox, view.oy);
  } else drawUnderPen(baseKey, footage);
  if (livePen && livePen.pts.length > 1) {
    const w = (+$("p-width").value / 100) * S.width;
    const out = penOutline(livePen.pts, w, livePen.pressure);
    ctx.fillStyle = $("p-color").value;
    ctx.beginPath();
    out.forEach((q, i) => (i ? ctx.lineTo(q[0], q[1]) : ctx.moveTo(q[0], q[1])));
    ctx.fill();
  }
  drawOverPen();
}
// everything under the stroke being drawn (kept in penBase while a stroke is drawn)
function drawUnderPen(baseKey, footage) {
  ctx.clearRect(0, 0, cv.width, cv.height);
  ctx.setTransform(view.s, 0, 0, view.s, view.ox, view.oy);
  if ($("o-bg").checked) {
    // the footage frame; while a seek or a frame load is in flight, the last frame shown is held (never an empty
    // grid flashing between frames)
    const fresh = video ? footage : bgFrame(Math.round(footT(T) * fps()));
    const key = video ? vid.currentTime : fresh?.src;
    if (fresh && key !== footKey) {
      const k = Math.min(1, 1280 / Math.max(S.width, S.height));
      if (footHold.width !== Math.round(S.width * k)) (footHold.width = Math.round(S.width * k)), (footHold.height = Math.round(S.height * k));
      footHold.getContext("2d").drawImage(fresh, 0, 0, footHold.width, footHold.height);
      footKey = key;
    }
    const im = fresh || (footKey !== null ? footHold : null);
    if (im) {
      ctx.save();
      if (camFxLive()) applyCamFx(T); // camera moves move the footage too
      ctx.drawImage(im, 0, 0, S.width, S.height);
      ctx.restore();
      const dim = +$("o-dim").value;
      if (dim > 0) {
        ctx.fillStyle = `rgba(0,0,0,${dim})`;
        ctx.fillRect(0, 0, S.width, S.height);
      }
    }
  }
  const Ls = sel && layer();
  if ($("o-onion").checked && Ls && sels.size === 1 && !playing) {
    // onion skin: the selected layer's pose at the keyframe before (blue) and after (orange) the playhead
    const ts = keyTimes(Ls);
    const ghost = { ...Ls, draw: undefined }; // fully drawn, so you see the whole shape
    const prev = ts.filter((x) => x < T - 1e-6).at(-1),
      next = ts.find((x) => x > T + 1e-6);
    for (const [t, tint] of [
      [prev, "#34c172"],
      [next, "#ff9f43"],
    ]) {
      if (t === undefined) continue;
      ghostCv.width = cv.width;
      ghostCv.height = cv.height;
      const main = ctx;
      ctx = ghostCv.getContext("2d");
      ctx.setTransform(view.s, 0, 0, view.s, view.ox, view.oy);
      drawLayer(ghost, t);
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.globalCompositeOperation = "source-in"; // recolour the ghost's pixels, keep its shape
      ctx.fillStyle = tint;
      ctx.fillRect(0, 0, cv.width, cv.height);
      ctx = main;
      ctx.save();
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.globalAlpha = 0.45;
      ctx.drawImage(ghostCv, 0, 0);
      ctx.restore();
    }
  }
  previewDraw = true;
  try {
    drawContent(T, true);
  } finally {
    previewDraw = false;
    pruneLayerCache();
  }
  drawAssistOverlay();
  drawTrackOverlay();
  penBaseKey = null;
  if (baseKey) {
    if (penBase.width !== cv.width || penBase.height !== cv.height) ((penBase.width = cv.width), (penBase.height = cv.height));
    const g = penBase.getContext("2d");
    g.clearRect(0, 0, penBase.width, penBase.height);
    g.drawImage(cv, 0, 0);
    penBaseKey = baseKey;
  } else if (penBase.width > 1) penBase.width = penBase.height = 1; // (no stroke: give the memory back)
}
// what's drawn over the stroke being drawn: trackers, tool guides, the dimmed outside, the selection
function drawOverPen() {
  drawTracks();
  drawToolOverlay();
  // everything outside the frame is dimmed (still visible, so things sliding in from off-screen can be placed)
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.beginPath();
  ctx.rect(0, 0, cv.width, cv.height);
  ctx.rect(view.ox, view.oy, S.width * view.s, S.height * view.s);
  ctx.fillStyle = "rgba(15,17,21,0.78)";
  ctx.fill("evenodd");
  ctx.strokeStyle = "#3a4150";
  ctx.lineWidth = 1;
  ctx.strokeRect(view.ox, view.oy, S.width * view.s, S.height * view.s);
  ctx.setTransform(view.s, 0, 0, view.s, view.ox, view.oy);
  const L = sel && layer();
  if (L && sels.size === 1 && !playing) drawMotionPath(L);
  if (marquee || drag?.guides?.length) {
    const u = dpr() / view.s;
    ctx.save();
    ctx.lineWidth = 1 * u;
    if (marquee) {
      const [a, b] = [marquee.a, marquee.b];
      ctx.fillStyle = "rgba(52,193,114,0.12)";
      ctx.strokeStyle = "#5bd690";
      ctx.fillRect(a[0], a[1], b[0] - a[0], b[1] - a[1]);
      ctx.strokeRect(a[0], a[1], b[0] - a[0], b[1] - a[1]);
    }
    ctx.strokeStyle = "#ff3bd4";
    for (const g of drag?.guides || []) {
      ctx.beginPath();
      if (g.x !== undefined) (ctx.moveTo(g.x, -S.height), ctx.lineTo(g.x, 2 * S.height));
      else (ctx.moveTo(-S.width, g.y), ctx.lineTo(2 * S.width, g.y));
      ctx.stroke();
    }
    ctx.restore();
  }
  if (sels.size > 1 && !playing) {
    // several selected: an outline on each
    const u = dpr() / view.s;
    ctx.strokeStyle = "#34c172";
    ctx.lineWidth = 1.5 * u;
    ctx.setLineDash([6 * u, 4 * u]);
    for (const M of selectedLayers()) {
      const b = bbox(M, T);
      if (b) ctx.strokeRect(b[0], b[1], b[2] - b[0], b[3] - b[1]);
    }
    ctx.setLineDash([]);
    const h = tool === "select" && !playing && handles(layer());
    if (h) {
      ctx.strokeRect(h.corners[0][0], h.corners[0][1], h.corners[2][0] - h.corners[0][0], h.corners[2][1] - h.corners[0][1]);
      ctx.fillStyle = "#ffffff";
      for (const [x, y] of h.corners) ctx.fillRect(x - 4 * u, y - 4 * u, 8 * u, 8 * u);
      for (const [x, y] of h.sides) {
        ctx.beginPath();
        ctx.arc(x, y, 3.5 * u, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
      }
      ctx.beginPath();
      ctx.moveTo(h.sides[0][0], h.sides[0][1]);
      ctx.lineTo(h.rot[0], h.rot[1]);
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(h.rot[0], h.rot[1], 5 * u, 0, Math.PI * 2);
      ctx.fill();
    }
  } else if (L && !playing) {
    const q = quad(L, T);
    if (q) {
      const u = dpr() / view.s; // one screen pixel, in scene pixels
      ctx.strokeStyle = "#34c172";
      ctx.lineWidth = 1.5 * u;
      ctx.setLineDash([6 * u, 4 * u]);
      ctx.beginPath();
      q.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
      ctx.closePath();
      ctx.stroke();
      ctx.setLineDash([]);
      if (tool === "select") {
        const h = handles(L);
        ctx.fillStyle = "#ffffff";
        for (const [x, y] of h.corners) ctx.fillRect(x - 4 * u, y - 4 * u, 8 * u, 8 * u);
        for (const [x, y] of h.sides) {
          ctx.beginPath();
          ctx.arc(x, y, 3.5 * u, 0, Math.PI * 2);
          ctx.fill();
          ctx.stroke();
        }
        ctx.beginPath();
        ctx.moveTo(h.sides[0][0], h.sides[0][1]);
        ctx.lineTo(h.rot[0], h.rot[1]);
        ctx.stroke();
        ctx.beginPath();
        ctx.arc(h.rot[0], h.rot[1], 5 * u, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = "#34c172";
        ctx.beginPath();
        ctx.arc(h.pivot[0], h.pivot[1], 3 * u, 0, Math.PI * 2);
        ctx.fill();
      }
    }
  }
  drawGuidesAndRulers();
  $("tc").textContent = timecode(T);
  $("tcf").textContent = `frame ${Math.round(T * fps())}`;
  const out = T < tl.t0 - 1e-6 || T > tl.t0 + tl.span + 1e-6;
  const ph = $("playhead");
  if (ph) {
    ph.style.left = timeToX(T) + "px";
    ph.hidden = out;
  }
  const rh = $("rhead");
  if (rh) {
    rh.style.left = laneX(T) + "px";
    rh.hidden = out;
  }
  placeSelbar();
}
