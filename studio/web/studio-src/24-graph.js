// ------------------------------------------------------------------ 24. graph panel (like After Effects' Graph Editor)
// The selected layer's keyframes as curves over time. Left: its properties, each with a ◆ (add / remove a key at the
// playhead) and its value at the playhead (drag the number to scrub it, click to type). Right: the chosen property's
// value graph (or speed graph): drag keys in time (whole frames) and value, Shift+click / box-select several, click
// a curve between two keys to get its two bezier handles. The handles edit exactly the ease the curve editor (12)
// edits: the "cb:x1,y1,x2,y2" stored on the key the motion arrives at, so the data stays the same.
//
// buildGraph(el) fills a div (which may live in a popped-out browser window, so everything here goes through el's
// own document and window); refreshGraph() is cheap and can be called as often as you like: it redraws on the next
// screen frame, and only when something it shows actually changed.
const GR_LABELS = {
  x: "Position X %", y: "Position Y %", scale: "Scale", rot: "Rotation °", opacity: "Opacity",
  sx: "Stretch W", sy: "Stretch H", kx: "Skew X °", ky: "Skew Y °", tx: "Tilt X °", ty: "Tilt Y °", draw: "Draw on %",
};
const GR_STEP = { x: 0.1, y: 0.1, scale: 0.01, rot: 0.5, opacity: 0.01, sx: 0.01, sy: 0.01, kx: 0.5, ky: 0.5, tx: 0.5, ty: 0.5 };
const GR_BASE = ["x", "y", "scale", "rot", "opacity"]; // always listed; anything else only once it has keys
const GR_PRESETS = [
  ["linear", "Linear"], ["inout", "Easy ease"], ["in", "Ease in"], ["out", "Ease out"],
  ["back", "Back"], ["elastic", "Elastic"], ["bounce", "Bounce"], ["hold", "Hold"],
];
const GR_RULER = 18; // the time ruler's height (click / drag it to move the playhead)
const GR_CSS = `
.gr{display:flex;flex-direction:column;height:100%;min-height:180px;background:var(--bg1);color:var(--txt);font:12px var(--ui);outline:none;user-select:none}
.gr-bar{display:flex;flex-wrap:wrap;gap:4px;align-items:center;padding:4px 6px;background:var(--bg2);border-bottom:1px solid var(--edge)}
.gr-bar button{background:var(--bg3);color:var(--txt);border:1px solid var(--line);border-radius:4px;padding:2px 7px;font:inherit;cursor:pointer}
.gr-bar button:hover{background:var(--bg4)}
.gr-bar button.on{background:var(--accbtn);border-color:var(--accbtn);color:#fff}
.gr-bar button:disabled{opacity:.45;cursor:default}
.gr-bar .gr-sep{width:1px;height:16px;background:var(--line);margin:0 3px}
.gr-bar .gr-grow{flex:1}
.gr-bar .gr-hint{color:var(--dim);font-size:11px}
.gr-body{display:flex;flex:1;min-height:0}
.gr-list{width:190px;flex:none;overflow:auto;border-right:1px solid var(--edge)}
.gr-list .gr-name{padding:6px 8px 4px;color:var(--mut);font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.gr-row{display:flex;align-items:center;gap:6px;padding:3px 6px;border-bottom:1px solid var(--line2);cursor:pointer}
.gr-row:hover{background:var(--bg2)}
.gr-row.on{background:var(--bg3);box-shadow:inset 2px 0 var(--acc)}
.gr-row .gr-k{background:none;border:0;color:var(--dim);cursor:pointer;padding:0 2px;font-size:12px;line-height:1}
.gr-row .gr-k.has{color:var(--mut)}
.gr-row .gr-k.here{color:var(--key)}
.gr-row .gr-l{flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.gr-row .gr-v{min-width:52px;text-align:right;color:var(--acc2);cursor:ew-resize;font-variant-numeric:tabular-nums}
.gr-row .gr-v.ro{color:var(--mut);cursor:default}
.gr-row input{width:60px;background:var(--bg3);color:var(--txt);border:1px solid var(--acc);border-radius:3px;font:inherit;padding:0 3px;text-align:right}
.gr-plot{position:relative;flex:1;min-width:0;overflow:hidden}
.gr-plot canvas{position:absolute;left:0;top:0;width:100%;height:100%}
.gr-plot canvas.gr-top{pointer-events:none}
.gr-msg{position:absolute;left:0;right:0;top:45%;text-align:center;color:var(--mut);pointer-events:none;padding:0 12px}
.gr-msg:empty{display:none}
`;
let GR = null; // the mounted panel (one at a time)

function grInjectCss() {
  if (document.getElementById("graph-css")) return;
  const s = document.createElement("style");
  s.id = "graph-css";
  s.textContent = GR_CSS;
  document.head.appendChild(s);
}
// a pop-out window copies head styles when it opens; one already open gets ours added once
function grCssIn(doc) {
  if (doc === document || doc.getElementById("graph-css")) return;
  const s = doc.createElement("style");
  s.id = "graph-css";
  s.textContent = GR_CSS;
  doc.head.appendChild(s);
}

// ---- What the panel works on
const grLayer = () => (sel && sels.has(sel) ? layer() : selectedLayers()[0]) || null;
function grProps(L) {
  const ps = [...GR_BASE];
  for (const p of keyProps(L)) if (!ps.includes(p) && (L.keys[p] || []).length && (!p.startsWith("fx.") || fxOf(L, p))) ps.push(p);
  if (L.draw) ps.push("draw");
  return ps;
}
function grLabel(L, p) {
  if (GR_LABELS[p]) return GR_LABELS[p];
  const fx = fxOf(L, p);
  if (!fx) return p;
  const meta = FX[fx[0].type] || {};
  return `${meta.name || fx[0].type} · ${meta.params?.[fx[1]]?.label || fx[1]}`;
}
function grStep(L, p) {
  if (GR_STEP[p]) return GR_STEP[p];
  const fx = fxOf(L, p);
  return (fx && FX[fx[0].type]?.params?.[fx[1]]?.step) || 0.1;
}
// "Draw on" isn't stored as keys (it's L.draw {start, end, ease}); the panel shows it as two keys 0 → 100 %
function grKeys(L, p) {
  if (p === "draw") return L.draw ? [[L.draw.start, 0, "linear"], [L.draw.end, 100, L.draw.ease || "linear"]] : [];
  return [...((L.keys || {})[p] || [])].sort((a, b) => a[0] - b[0]);
}
function grValue(L, p, t) {
  if (p === "draw") {
    const d = L.draw;
    if (!d) return 0;
    return 100 * ease(d.ease || "linear", (t - d.start) / Math.max(d.end - d.start, 1e-9));
  }
  const ks = (L.keys || {})[p];
  if (ks && ks.length) return valueAt(ks, t, 0);
  return p.startsWith("fx.") ? restOf(L, p) : keyState(L, t)[p];
}
// one key's ease as handles: a cubic-bezier [x1, y1, x2, y2] (the built-in eases as the curve editor shows them)
const grCurveOf = (e) => parseCurve(e) || parseCurve(BUILTIN_CURVE[e]) || null;
const grFmt = (v) => (Math.abs(v) >= 100 ? v.toFixed(1) : Math.abs(v) >= 10 ? v.toFixed(2) : v.toFixed(3));

// ---- Mount
function buildGraph(el) {
  grInjectCss();
  if (GR && GR.el !== el) grDispose();
  const doc = el.ownerDocument;
  grCssIn(doc);
  el.textContent = "";
  const root = doc.createElement("div");
  root.className = "gr";
  root.tabIndex = 0;
  root.innerHTML = `<div class="gr-bar">
      <button data-gmode="value" title="Value graph: the property's value over time">Value</button><button data-gmode="speed" title="Speed graph: how fast the value changes">Speed</button>
      <button data-gfit title="Fit the keys in view (F)">Fit</button>
      <span class="gr-sep"></span>
      ${GR_PRESETS.map(([e, n]) => `<button data-gease="${e}" title="${EASE_NAMES[e]}: for the selected curve / around the selected keys">${n}</button>`).join("")}
      <span class="gr-sep"></span>
      <button data-geasy title="Easy ease (F9): smooth in and out of the selected keys">F9 Easy ease</button>
      <span class="gr-grow"></span><span class="gr-hint">wheel: zoom · Shift+wheel: zoom value · Alt/middle-drag: pan · Shift+click: add</span>
    </div>
    <div class="gr-body"><div class="gr-list"></div><div class="gr-plot"><canvas class="gr-base"></canvas><canvas class="gr-top"></canvas><div class="gr-msg"></div></div></div>`;
  el.appendChild(root);
  GR = {
    el, root,
    list: root.querySelector(".gr-list"),
    plot: root.querySelector(".gr-plot"),
    base: root.querySelector(".gr-base"),
    top: root.querySelector(".gr-top"),
    msg: root.querySelector(".gr-msg"),
    prop: null, layerId: null, mode: "value",
    view: null, autoV: true, // view = {t0, t1, v0, v1}; autoV: the value range follows the curve until you zoom it
    keys: new Set(), // selected keys "prop|time"
    seg: null, // the selected curve: {prop, t} (t = the time of the key it arrives at)
    box: null, // box-select rectangle while dragging
    sig: "", topSig: "", listSig: "", queued: 0, ro: null, roWin: null, w: 0, h: 0, dpr: 1, drag: null,
  };
  grWire();
  refreshGraph();
}
function grDispose() {
  if (!GR) return;
  GR.ro?.disconnect();
  if (GR.queued && GR.roWin) GR.roWin.cancelAnimationFrame(GR.queued);
  GR.root.remove();
  GR = null;
}
// el may move into a pop-out window (or come back): watch its size from whichever window it's in now
function grWatchSize() {
  const win = GR.el.ownerDocument.defaultView;
  if (!win || GR.roWin === win) return;
  GR.ro?.disconnect();
  GR.roWin = win;
  grCssIn(GR.el.ownerDocument);
  GR.ro = new win.ResizeObserver(() => ((GR.sig = GR.topSig = ""), refreshGraph()));
  GR.ro.observe(GR.plot);
}

function refreshGraph() {
  if (!GR || !S) return;
  const win = GR.el.ownerDocument.defaultView;
  if (!win || !GR.el.isConnected) return; // closed pop-out / hidden window: nothing to draw
  if (GR.queued) return;
  GR.queued = win.requestAnimationFrame(() => {
    GR.queued = 0;
    grRender();
  });
}
// Only what changed is redrawn: the property list, the curves (base canvas), the playhead + box (top canvas).
function grRender() {
  if (!GR || !S || !GR.el.isConnected) return;
  grWatchSize();
  const win = GR.el.ownerDocument.defaultView;
  const L = grLayer();
  if (!L) {
    GR.layerId = null;
    if (GR.listSig !== "none") ((GR.listSig = "none"), (GR.list.innerHTML = ""));
    GR.msg.textContent = "Select a layer to see its keyframes.";
    grClear();
    GR.sig = GR.topSig = "";
    return;
  }
  if (GR.layerId !== L.id) {
    GR.layerId = L.id;
    GR.keys.clear();
    GR.seg = null;
    GR.prop = null;
  }
  const props = grProps(L);
  if (!props.includes(GR.prop)) ((GR.prop = props.find((p) => grKeys(L, p).length) || "x"), (GR.view = null), (GR.autoV = true));
  grRenderList(L, props);
  const ks = grKeys(L, GR.prop);
  GR.msg.textContent = ks.length ? "" : GR.prop === "draw" ? "" : "Press the ◆ diamond to add a key at the playhead.";
  // size
  const r = GR.plot.getBoundingClientRect();
  const dpr = win.devicePixelRatio || 1;
  const w = Math.round(r.width), h = Math.round(r.height);
  if (w < 10 || h < 30) return;
  if (w !== GR.w || h !== GR.h || dpr !== GR.dpr) {
    [GR.w, GR.h, GR.dpr] = [w, h, dpr];
    for (const c of [GR.base, GR.top]) ((c.width = Math.round(w * dpr)), (c.height = Math.round(h * dpr)));
    GR.sig = GR.topSig = "";
  }
  if (!GR.view) grFit(L);
  if (GR.autoV && !GR.drag) grFitValue(L); // (not under a drag: refitting moves the value under the pointer, so keys ran away)
  const sig = JSON.stringify([L.id, GR.prop, GR.mode, ks, GR.view, [...GR.keys], GR.seg, w, h, dpr, S.fps]);
  if (sig !== GR.sig) ((GR.sig = sig), grDrawBase(L, ks));
  const topSig = JSON.stringify([T, GR.view, GR.box, w, h]);
  if (topSig !== GR.topSig) ((GR.topSig = topSig), grDrawTop());
  grSyncBar(L, ks);
}
function grClear() {
  for (const c of [GR.base, GR.top]) c.getContext("2d").clearRect(0, 0, c.width, c.height);
  grSyncBar(null, []);
}

// ---- The property list: rebuilt only when its rows change; the numbers are updated in place
function grRenderList(L, props) {
  const listSig = JSON.stringify([L.id, L.name, props, GR.prop]);
  if (listSig !== GR.listSig) {
    GR.listSig = listSig;
    GR.list.innerHTML =
      `<div class="gr-name" title="${esc(L.name)}">${esc(L.name)}</div>` +
      props
        .map(
          (p) => `<div class="gr-row ${p === GR.prop ? "on" : ""}" data-gp="${esc(p)}">
          ${p === "draw" ? `<span class="gr-k has" title="Draw on: drag its two keys in the graph">◇</span>` : `<button class="gr-k" data-gk="${esc(p)}" title="Add / remove a key at the playhead">◆</button>`}
          <span class="gr-l" title="${esc(grLabel(L, p))}">${esc(grLabel(L, p))}</span>
          <span class="gr-v ${p === "draw" ? "ro" : ""}" data-gv="${esc(p)}" title="${p === "draw" ? "" : "Drag to scrub · click to type"}"></span></div>`,
        )
        .join("");
  }
  for (const row of GR.list.querySelectorAll(".gr-row")) {
    const p = row.dataset.gp;
    const k = row.querySelector("[data-gk]");
    if (k) {
      const has = ((L.keys || {})[p] || []).length > 0;
      k.classList.toggle("has", has);
      k.classList.toggle("here", has && keyIndex(L, p) >= 0);
    }
    const v = row.querySelector(".gr-v");
    if (v && !v.querySelector("input")) {
      const txt = grFmt(grValue(L, p, T));
      if (v.textContent !== txt) v.textContent = txt;
    }
  }
}

// ---- View maths
const grX = (t) => ((t - GR.view.t0) / (GR.view.t1 - GR.view.t0)) * GR.w;
const grT = (x) => GR.view.t0 + (x / GR.w) * (GR.view.t1 - GR.view.t0);
const grY = (v) => GR_RULER + 8 + (1 - (v - GR.view.v0) / (GR.view.v1 - GR.view.v0)) * (GR.h - GR_RULER - 16);
const grV = (y) => GR.view.v0 + (1 - (y - GR_RULER - 8) / (GR.h - GR_RULER - 16)) * (GR.view.v1 - GR.view.v0);
// the speed at t: how fast the value changes (units per second), from the ease's slope
function grSpeed(ks, t) {
  if (ks.length < 2 || t <= ks[0][0] || t >= ks.at(-1)[0]) return 0;
  const i = ks.findIndex((k) => k[0] >= t);
  const [a, b] = [ks[i - 1], ks[i]];
  const d = Math.max(b[0] - a[0], 1e-9), f = (t - a[0]) / d, h = 1e-3;
  const e0 = ease(b[2], Math.max(0, f - h)), e1 = ease(b[2], Math.min(1, f + h));
  return ((b[1] - a[1]) * (e1 - e0)) / ((Math.min(1, f + h) - Math.max(0, f - h)) * d);
}
// the plotted value at t (value or speed graph)
function grPlotAt(L, ks, t) {
  if (GR.mode === "speed") return grSpeed(ks, t);
  return ks.length ? valueAt(ks, t, 0) : grValue(L, GR.prop, t);
}
function grFit(L) {
  const ks = grKeys(L, GR.prop);
  let t0, t1;
  if (ks.length > 1) {
    const pad = Math.max((ks.at(-1)[0] - ks[0][0]) * 0.08, 2 / fps());
    [t0, t1] = [ks[0][0] - pad, ks.at(-1)[0] + pad];
  } else if (ks.length === 1) [t0, t1] = [ks[0][0] - 1, ks[0][0] + 1];
  else [t0, t1] = [tl.t0, tl.t0 + tl.span];
  GR.view = { t0, t1, v0: 0, v1: 1 };
  GR.autoV = true;
  grFitValue(L);
}
function grFitValue(L) {
  const ks = grKeys(L, GR.prop);
  const { t0, t1 } = GR.view;
  let lo = Infinity, hi = -Infinity;
  const n = Math.max(40, Math.min(400, GR.w / 3 || 100));
  for (let i = 0; i <= n; i++) {
    const v = grPlotAt(L, ks, t0 + ((t1 - t0) * i) / n);
    if (Number.isFinite(v)) ((lo = Math.min(lo, v)), (hi = Math.max(hi, v)));
  }
  if (GR.mode === "value") for (const k of ks) ((lo = Math.min(lo, k[1])), (hi = Math.max(hi, k[1])));
  if (!Number.isFinite(lo)) [lo, hi] = [0, 1];
  if (hi - lo < 1e-6) {
    const m = Math.max(Math.abs(lo) * 0.1, grStep(L, GR.prop) * 10);
    [lo, hi] = [lo - m, hi + m];
  }
  const pad = (hi - lo) * 0.1;
  GR.view.v0 = lo - pad;
  GR.view.v1 = hi + pad;
}
const grNice = (span, px) => {
  const raw = span / Math.max(1, px);
  const p = 10 ** Math.floor(Math.log10(raw));
  return [1, 2, 5, 10].map((m) => m * p).find((s) => s >= raw) || 10 * p;
};

// ---- Drawing
function grColors() {
  const cs = getComputedStyle(GR.root);
  const v = (n, d) => cs.getPropertyValue(n).trim() || d;
  return { line: v("--line", "#393939"), line2: v("--line2", "#2a2a2a"), mut: v("--mut", "#9b9b9b"), dim: v("--dim", "#6c6c6c"),
    acc: v("--acc", "#34c172"), acc2: v("--acc2", "#5bd690"), key: v("--key", "#e6b93a"), bg2: v("--bg2", "#262626"), txt: v("--txt", "#dedede") };
}
// the handles of the selected curve, in graph pixels (null when none can show)
function grHandles(L, ks) {
  if (!GR.seg || GR.seg.prop !== GR.prop || GR.mode !== "value") return null;
  const i = ks.findIndex((k, j) => j > 0 && near(k[0], GR.seg.t));
  if (i < 1) return null;
  const [a, b] = [ks[i - 1], ks[i]];
  const c = grCurveOf(b[2]) || [0.25, 0.1, 0.25, 1];
  const dt = b[0] - a[0];
  // a flat curve (same value both ends) still gets handles you can grab: they use a pretend height
  const dv = Math.abs(b[1] - a[1]) > 1e-9 ? b[1] - a[1] : (GR.view.v1 - GR.view.v0) * 0.3;
  const pt = (x, y) => [grX(a[0] + x * dt), grY(a[1] + y * dv)];
  return { i, a, b, c, dt, dv, p0: [grX(a[0]), grY(a[1])], p1: [grX(b[0]), grY(b[1])], h1: pt(c[0], c[1]), h2: pt(c[2], c[3]) };
}
function grDrawBase(L, ks) {
  const g = GR.base.getContext("2d");
  const { w, h, dpr } = GR;
  const C = grColors();
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w, h);
  g.font = "10px " + (getComputedStyle(GR.root).fontFamily || "sans-serif");
  // value grid + labels
  const { t0, t1, v0, v1 } = GR.view;
  const vs = grNice(v1 - v0, (h - GR_RULER) / 28);
  g.strokeStyle = C.line2;
  g.fillStyle = C.dim;
  g.lineWidth = 1;
  g.textBaseline = "middle";
  for (let v = Math.ceil(v0 / vs) * vs; v <= v1; v += vs) {
    const y = Math.round(grY(v)) + 0.5;
    g.beginPath(), g.moveTo(0, y), g.lineTo(w, y), g.stroke();
    g.fillText(+v.toFixed(4) + "", 4, y - 6);
  }
  // time ruler: whole frames, then nice seconds
  const pxs = w / (t1 - t0);
  const steps = [1, 2, 5, 10].map((n) => n / fps()).concat([0.5, 1, 2, 5, 10, 15, 30, 60, 120]);
  const ts = steps.find((s) => s * pxs >= 60) || 120;
  g.fillStyle = C.bg2;
  g.fillRect(0, 0, w, GR_RULER);
  g.fillStyle = C.mut;
  g.textBaseline = "top";
  for (let t = Math.ceil(t0 / ts) * ts; t <= t1; t += ts) {
    const x = Math.round(grX(t)) + 0.5;
    g.strokeStyle = C.line;
    g.beginPath(), g.moveTo(x, GR_RULER - 5), g.lineTo(x, GR_RULER), g.stroke();
    g.strokeStyle = C.line2;
    g.beginPath(), g.moveTo(x, GR_RULER), g.lineTo(x, h), g.stroke();
    g.fillText(ts < 1 ? t.toFixed(2) + "s" : Math.round(t) + "s", x + 3, 3);
  }
  // the curve (sampled per pixel; keys at their exact places so corners stay sharp)
  const xs = [];
  for (let x = 0; x <= w; x += 2) xs.push(grT(x));
  for (const k of ks) if (k[0] > t0 && k[0] < t1) xs.push(k[0] - 1e-6, k[0], k[0] + 1e-6);
  xs.sort((a, b) => a - b);
  g.strokeStyle = GR.mode === "speed" ? C.mut : C.acc;
  g.lineWidth = 1.6;
  g.beginPath();
  xs.forEach((t, j) => (j ? g.lineTo : g.moveTo).call(g, grX(t), grY(grPlotAt(L, ks, t))));
  g.stroke();
  // the selected curve: brighter, with its two handles
  const H = grHandles(L, ks);
  if (H) {
    g.strokeStyle = C.txt;
    g.lineWidth = 2.2;
    g.beginPath();
    for (let j = 0; j <= 60; j++) {
      const t = H.a[0] + (H.dt * j) / 60;
      (j ? g.lineTo : g.moveTo).call(g, grX(t), grY(grPlotAt(L, ks, t)));
    }
    g.stroke();
    g.strokeStyle = C.mut;
    g.lineWidth = 1;
    g.beginPath(), g.moveTo(...H.p0), g.lineTo(...H.h1), g.moveTo(...H.p1), g.lineTo(...H.h2), g.stroke();
    g.fillStyle = C.acc;
    for (const p of [H.h1, H.h2]) g.beginPath(), g.arc(p[0], p[1], 5, 0, 7), g.fill();
  }
  // keys: diamonds (filled when selected)
  for (const k of ks) {
    const x = grX(k[0]);
    if (x < -8 || x > w + 8) continue;
    const y = grY(GR.mode === "speed" ? grSpeed(ks, k[0]) : k[1]);
    const on = GR.keys.has(grRef(GR.prop, k[0]));
    g.beginPath();
    g.moveTo(x, y - 6), g.lineTo(x + 6, y), g.lineTo(x, y + 6), g.lineTo(x - 6, y), g.closePath();
    g.fillStyle = on ? C.key : C.bg2;
    g.strokeStyle = on ? C.txt : C.key;
    g.lineWidth = 1.5;
    g.fill(), g.stroke();
  }
}
function grDrawTop() {
  const g = GR.top.getContext("2d");
  const { w, h, dpr } = GR;
  const C = grColors();
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w, h);
  const x = Math.round(grX(T)) + 0.5;
  if (x >= 0 && x <= w) {
    g.strokeStyle = C.acc2; // the playhead: green, like the timeline's
    g.lineWidth = 1;
    g.beginPath(), g.moveTo(x, 0), g.lineTo(x, h), g.stroke();
    g.fillStyle = C.acc2;
    g.beginPath(), g.moveTo(x - 5, 0), g.lineTo(x + 5, 0), g.lineTo(x, 7), g.closePath(), g.fill();
  }
  if (GR.box) {
    const [a, b, c, d] = GR.box;
    g.fillStyle = "rgba(52,193,114,.12)";
    g.strokeStyle = C.acc;
    g.fillRect(Math.min(a, c), Math.min(b, d), Math.abs(c - a), Math.abs(d - b));
    g.strokeRect(Math.min(a, c) + 0.5, Math.min(b, d) + 0.5, Math.abs(c - a), Math.abs(d - b));
  }
}
function grSyncBar(L, ks) {
  for (const b of GR.root.querySelectorAll("[data-gmode]")) b.classList.toggle("on", b.dataset.gmode === GR.mode);
  const targets = L ? grTargets(L) : [];
  const cur = targets.length ? targets.map(([p, t]) => grKeys(L, p).find((k) => near(k[0], t))?.[2]) : [];
  const same = cur.length && cur.every((e) => e === cur[0]) ? cur[0] : null;
  for (const b of GR.root.querySelectorAll("[data-gease],[data-geasy]")) {
    b.disabled = !targets.length;
    if (b.dataset.gease) b.classList.toggle("on", same === b.dataset.gease);
  }
  GR.root.querySelector("[data-gfit]").disabled = !L || !ks.length;
}

// ---- Selection helpers
const grRef = (p, t) => `${p}|${(+t).toFixed(4)}`;
// the curves an ease button changes, as [prop, time of the key it arrives at]: the selected curve, and both
// curves around every selected key (like AE's F9, which eases in and out of a key)
function grTargets(L) {
  const out = new Map();
  if (GR.seg) out.set(grRef(GR.seg.prop, GR.seg.t), [GR.seg.prop, GR.seg.t]);
  for (const r of GR.keys) {
    const [p, ts] = r.split("|");
    const ks = grKeys(L, p);
    const i = ks.findIndex((k) => near(k[0], +ts));
    if (i < 0) continue;
    for (const j of [i, i + 1]) if (j >= 1 && j < ks.length) out.set(grRef(p, ks[j][0]), [p, ks[j][0]]);
  }
  return [...out.values()];
}
function grSetEase(L, p, t, e) {
  if (p === "draw") return void (L.draw && near(L.draw.end, t) && (L.draw.ease = e));
  const k = ((L.keys || {})[p] || []).find((q) => near(q[0], t));
  if (k) k[2] = e;
}
function grApplyEase(e) {
  const L = grLayer();
  if (!L) return;
  const targets = grTargets(L);
  if (!targets.length) return;
  edit(() => targets.forEach(([p, t]) => grSetEase(L, p, t, e)));
  refreshGraph();
}
function grDeleteKeys() {
  const L = grLayer();
  if (!L || !GR.keys.size) return;
  edit(() => {
    for (const r of GR.keys) {
      const [p, ts] = r.split("|");
      if (p === "draw" || !(L.keys || {})[p]) continue;
      const i = L.keys[p].findIndex((k) => near(k[0], +ts));
      if (i < 0) continue;
      if (L.keys[p].length === 1) toggleKeyAt(L, p, L.keys[p][0][0]);
      else L.keys[p].splice(i, 1);
    }
  });
  GR.keys.clear();
  GR.seg = null;
  refreshGraph();
}
// removing a property's last key keeps its value as the setting (toggleKey does that at the playhead)
function toggleKeyAt(L, p, t) {
  const keep = T;
  T = t;
  toggleKey(L, p);
  T = keep;
}

// ---- Pointer + keyboard (all listeners live on the panel's own nodes, added once per mount)
function grWire() {
  const { root, list, base } = GR;
  root.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b || !GR) return;
    if (b.dataset.gmode) ((GR.mode = b.dataset.gmode), (GR.autoV = true), refreshGraph());
    else if (b.dataset.gfit !== undefined) {
      const L = grLayer();
      if (L) ((GR.view = null), grFit(L), refreshGraph());
    } else if (b.dataset.gease) grApplyEase(b.dataset.gease);
    else if (b.dataset.geasy !== undefined) grApplyEase("inout");
  });
  root.addEventListener("keydown", (e) => {
    if (e.target.tagName === "INPUT") return;
    if (pointerHeld) return (e.preventDefault(), e.stopPropagation()); // (mid-drag, like 01: also in a popped-out window)
    const k = e.key.toLowerCase();
    const popped = GR.el.ownerDocument !== document; // (in a pop-out the Studio's own shortcuts can't hear the keys)
    if (popped && (e.ctrlKey || e.metaKey) && (k === "z" || k === "y")) {
      k === "y" || e.shiftKey ? history(redo, undo) : history(undo, redo);
      refreshGraph();
    } else if (k === "delete" || k === "backspace") grDeleteKeys();
    else if (k === "f9") grApplyEase("inout");
    else if (k === "f" && !e.ctrlKey && !e.metaKey) {
      const L = grLayer();
      if (L) ((GR.view = null), grFit(L), refreshGraph());
    } else if (k === "escape") ((GR.keys.clear(), (GR.seg = null)), refreshGraph());
    else return;
    e.preventDefault();
    e.stopPropagation(); // (the panel's own Delete / F9, not the Studio's)
  });
  // the list: pick a property, ◆ toggles a key, the number scrubs
  list.addEventListener("pointerdown", (e) => {
    const L = grLayer();
    if (!L || e.button !== 0) return;
    const k = e.target.closest("[data-gk]");
    if (k) {
      e.preventDefault();
      edit(() => toggleKey(L, k.dataset.gk));
      GR.prop = k.dataset.gk;
      return refreshGraph();
    }
    const v = e.target.closest(".gr-v:not(.ro)");
    const row = e.target.closest("[data-gp]");
    if (!row) return;
    if (row.dataset.gp !== GR.prop) ((GR.prop = row.dataset.gp), (GR.view = null), GR.keys.clear(), (GR.seg = null), refreshGraph());
    if (v && !v.querySelector("input")) grScrub(e, v, L, row.dataset.gp);
  });
  root.addEventListener("pointerenter", refreshGraph); // (catches up even if a change didn't call refreshGraph)
  base.addEventListener("pointerdown", grDown);
  base.addEventListener("wheel", grWheel, { passive: false });
  base.addEventListener("pointermove", (e) => {
    if (GR.drag) return;
    const L = grLayer();
    if (!L) return;
    const hit = grHit(L, e.offsetX, e.offsetY);
    base.style.cursor = e.offsetY < GR_RULER ? "col-resize" : hit ? (hit.kind === "seg" ? "pointer" : "grab") : "crosshair";
  });
}
// drag a number left / right to change it (one undo step); a click without moving types a value instead
function grScrub(e, v, L, p) {
  e.preventDefault();
  const x0 = e.clientX, v0 = grValue(L, p, T), step = grStep(L, p);
  let moved = false;
  v.setPointerCapture(e.pointerId);
  const move = (m) => {
    if (!moved && Math.abs(m.clientX - x0) < 3) return;
    if (!moved) ((moved = true), checkpoint());
    const nv = +(v0 + Math.round((m.clientX - x0) / 2) * step * (m.shiftKey ? 10 : 1)).toFixed(4);
    setProp(L, p, p === "opacity" ? clamp(nv, 0, 1) : nv);
    dirty = true;
    draw();
    renderTimeline();
    refreshGraph();
  };
  const up = () => {
    v.removeEventListener("pointermove", move);
    v.removeEventListener("pointerup", up);
    v.removeEventListener("pointercancel", up);
    if (moved) return (dropEmptyCheckpoint(), refreshAll(), refreshGraph());
    // a click: type a value
    const doc = v.ownerDocument, inp = doc.createElement("input");
    inp.type = "number";
    inp.step = step;
    inp.value = +v0.toFixed(4);
    v.textContent = "";
    v.appendChild(inp);
    inp.focus();
    inp.select();
    let done = false;
    const finish = (ok) => {
      if (done) return;
      done = true;
      const nv = parseFloat(inp.value);
      inp.remove();
      if (ok && Number.isFinite(nv) && nv !== v0) edit(() => setProp(layer(L.id) || L, p, nv));
      refreshGraph();
    };
    inp.addEventListener("keydown", (k) => {
      k.stopPropagation(); // (typing isn't a shortcut)
      if (k.key === "Enter") finish(true);
      else if (k.key === "Escape") finish(false);
    });
    inp.addEventListener("blur", () => finish(true));
  };
  v.addEventListener("pointermove", move);
  v.addEventListener("pointerup", up);
  v.addEventListener("pointercancel", up);
}
// what's under the pointer in the graph: a handle, a key, or a curve
function grHit(L, x, y) {
  const ks = grKeys(L, GR.prop);
  const H = grHandles(L, ks);
  if (H) for (const [n, p] of [[0, H.h1], [1, H.h2]]) if (Math.hypot(p[0] - x, p[1] - y) < 8) return { kind: "handle", n, H };
  let best = null;
  for (const k of ks) {
    const ky = grY(GR.mode === "speed" ? grSpeed(ks, k[0]) : k[1]);
    const d = Math.hypot(grX(k[0]) - x, ky - y);
    if (d < 8 && (!best || d < best.d)) best = { kind: "key", k, d };
  }
  if (best) return best;
  if (ks.length > 1 && GR.mode === "value") {
    const t = grT(x);
    const i = ks.findIndex((k) => k[0] > t);
    if (i >= 1 && Math.abs(grY(valueAt(ks, t, 0)) - y) < 6) return { kind: "seg", t: ks[i][0] };
  }
  return null;
}
function grDown(e) {
  const L = grLayer();
  if (!L || !GR) return;
  GR.root.focus({ preventScroll: true });
  const x = e.offsetX, y = e.offsetY;
  const c = GR.base;
  if (e.button === 1 || (e.button === 0 && e.altKey)) return grPan(e);
  if (e.button !== 0) return;
  e.preventDefault();
  c.setPointerCapture(e.pointerId);
  const follow = (move, done) => {
    GR.drag = true;
    const up = (u) => {
      c.removeEventListener("pointermove", move);
      c.removeEventListener("pointerup", up);
      c.removeEventListener("pointercancel", up);
      GR.drag = null;
      done?.(u);
    };
    c.addEventListener("pointermove", move);
    c.addEventListener("pointerup", up);
    c.addEventListener("pointercancel", up);
  };
  // the ruler: click / drag moves the playhead
  if (y < GR_RULER) {
    seek(grT(x));
    refreshGraph();
    return follow((m) => (seek(grT(m.offsetX)), refreshGraph()));
  }
  const hit = grHit(L, x, y);
  if (hit?.kind === "handle") return grDragHandle(e, L, hit, follow);
  if (hit?.kind === "key") {
    const r = grRef(GR.prop, hit.k[0]);
    if (e.shiftKey || e.ctrlKey || e.metaKey) {
      if (GR.keys.has(r)) return (GR.keys.delete(r), refreshGraph());
      GR.keys.add(r);
    } else if (!GR.keys.has(r)) (GR.keys.clear(), GR.keys.add(r));
    // a single key picked: its incoming curve shows its handles (so a click on a key is enough to shape its ease)
    if (GR.keys.size === 1) GR.seg = grKeys(L, GR.prop).findIndex((k) => near(k[0], hit.k[0])) > 0 ? { prop: GR.prop, t: hit.k[0] } : null;
    refreshGraph();
    return grDragKeys(e, L, follow);
  }
  if (hit?.kind === "seg") {
    if (!e.shiftKey) GR.keys.clear();
    GR.seg = { prop: GR.prop, t: hit.t };
    return refreshGraph();
  }
  // empty space: box-select keys
  const add = e.shiftKey || e.ctrlKey || e.metaKey;
  const before = new Set(add ? GR.keys : []);
  if (!add) ((GR.seg = null), GR.keys.clear());
  GR.box = [x, y, x, y];
  refreshGraph();
  follow(
    (m) => {
      GR.box = [x, y, m.offsetX, m.offsetY];
      const [x0, x1] = [Math.min(x, m.offsetX), Math.max(x, m.offsetX)], [y0, y1] = [Math.min(y, m.offsetY), Math.max(y, m.offsetY)];
      const ks = grKeys(L, GR.prop);
      GR.keys = new Set(before);
      for (const k of ks) {
        const kx = grX(k[0]), ky = grY(GR.mode === "speed" ? grSpeed(ks, k[0]) : k[1]);
        if (kx >= x0 && kx <= x1 && ky >= y0 && ky <= y1) GR.keys.add(grRef(GR.prop, k[0]));
      }
      refreshGraph();
    },
    () => ((GR.box = null), refreshGraph()),
  );
}
// drag the selected keys: in time on whole frames, and (value graph) in value; Shift locks to one direction
function grDragKeys(e, L, follow) {
  const x0 = e.offsetX, y0 = e.offsetY, t0 = grT(x0), v0 = grV(y0);
  const orig = JSON.stringify({ keys: L.keys || {}, draw: L.draw || null });
  const picked = [...GR.keys].map((r) => r.split("|")).map(([p, t]) => [p, +t]);
  let moved = false, dt = 0, dv = 0, movedKeys = new Set();
  follow(
    (m) => {
      if (!moved && Math.hypot(m.offsetX - x0, m.offsetY - y0) < 3) return;
      if (!moved) ((moved = true), checkpoint());
      dt = snap(grT(m.offsetX) - t0);
      dv = GR.mode === "value" ? grV(m.offsetY) - v0 : 0;
      if (m.shiftKey) Math.abs(m.offsetX - x0) > Math.abs(m.offsetY - y0) ? (dv = 0) : (dt = 0);
      dt = Math.max(dt, -Math.min(...picked.map(([, t]) => t))); // not before 0:00
      const o = JSON.parse(orig);
      L.keys = o.keys;
      if (o.draw) L.draw = o.draw;
      movedKeys = grMoveKeys(L, picked, dt, dv);
      dirty = true;
      draw();
      renderTimeline();
      refreshGraph();
    },
    () => {
      if (!moved) {
        // a plain click on a key moves the playhead there (like the timeline)
        if (!(e.shiftKey || e.ctrlKey || e.metaKey) && picked.length === 1) seek(picked[0][1]);
        return refreshGraph();
      }
      grDedupe(L, movedKeys);
      GR.keys = new Set(picked.map(([p, t]) => grRef(p, snap(t + dt))));
      if (GR.seg) GR.seg = picked.some(([p, t]) => p === GR.seg.prop && near(t, GR.seg.t)) ? { ...GR.seg, t: snap(GR.seg.t + dt) } : GR.seg;
      dropEmptyCheckpoint();
      refreshAll();
      refreshGraph();
    },
  );
}
function grMoveKeys(L, picked, dt, dv) {
  const move = new Set();
  for (const [p, t] of picked) {
    if (p === "draw") {
      if (!L.draw) continue;
      const len = L.draw.end - L.draw.start;
      const both = picked.filter(([q]) => q === "draw").length > 1;
      if (both) ((L.draw.start = snap(L.draw.start + dt)), (L.draw.end = snap(L.draw.start + len)));
      else if (near(L.draw.start, t)) L.draw.start = snap(Math.min(L.draw.start + dt, L.draw.end - 1 / fps()));
      else if (near(L.draw.end, t)) L.draw.end = snap(Math.max(L.draw.end + dt, L.draw.start + 1 / fps()));
      if (both) break;
      continue;
    }
    const k = ((L.keys || {})[p] || []).find((q) => near(q[0], t));
    if (k) move.add([k, p]);
  }
  const keys = new Set();
  for (const [k, p] of move) {
    keys.add(k);
    k[0] = snap(k[0] + dt);
    if (dv) k[1] = +(k[1] + dv).toFixed(4);
    if (p === "opacity") k[1] = clamp(k[1], 0, 1);
  }
  for (const p of new Set(picked.map(([q]) => q))) if (p !== "draw" && L.keys[p]) L.keys[p].sort((a, b) => a[0] - b[0]);
  return keys;
}
// two keys on the same frame after a drag: the moved one wins
function grDedupe(L, moved) {
  for (const p of keyProps(L)) {
    const ks = L.keys[p];
    L.keys[p] = ks.filter((k) => moved.has(k) || !ks.some((o) => o !== k && moved.has(o) && near(o[0], k[0])));
  }
}
// drag a bezier handle: the curve's ease becomes "cb:x1,y1,x2,y2" (same as the curve editor; Shift snaps to 0.05)
function grDragHandle(e, L, hit, follow) {
  const { H } = hit;
  const c = [...H.c];
  let moved = false;
  follow(
    (m) => {
      if (!moved) ((moved = true), checkpoint());
      let fx = (grT(m.offsetX) - H.a[0]) / H.dt, fy = (grV(m.offsetY) - H.a[1]) / H.dv;
      if (m.shiftKey) ((fx = Math.round(fx * 20) / 20), (fy = Math.round(fy * 20) / 20));
      c[hit.n * 2] = clamp(fx, 0, 1);
      c[hit.n * 2 + 1] = clamp(fy, -1, 2);
      grSetEase(L, GR.prop, H.b[0], curveStr(c));
      dirty = true;
      draw();
      refreshGraph();
    },
    () => {
      if (!moved) return;
      dropEmptyCheckpoint();
      refreshAll();
      refreshGraph();
    },
  );
}
function grPan(e) {
  e.preventDefault();
  const c = GR.base, x0 = e.clientX, y0 = e.clientY, v = { ...GR.view };
  c.setPointerCapture(e.pointerId);
  const move = (m) => {
    const dt = ((m.clientX - x0) / GR.w) * (v.t1 - v.t0), dv = ((m.clientY - y0) / (GR.h - GR_RULER - 16)) * (v.v1 - v.v0);
    GR.view = { t0: v.t0 - dt, t1: v.t1 - dt, v0: v.v0 + dv, v1: v.v1 + dv };
    GR.autoV = false;
    refreshGraph();
  };
  const up = () => {
    c.removeEventListener("pointermove", move);
    c.removeEventListener("pointerup", up);
    c.removeEventListener("pointercancel", up);
  };
  c.addEventListener("pointermove", move);
  c.addEventListener("pointerup", up);
  c.addEventListener("pointercancel", up);
}
// wheel: zoom time around the pointer; Shift+wheel: zoom the value range
function grWheel(e) {
  if (!GR?.view) return;
  e.preventDefault();
  const f = Math.exp((e.deltaY || e.deltaX) * 0.0015);
  const v = GR.view;
  if (e.shiftKey) {
    const at = grV(e.offsetY);
    GR.view = { ...v, v0: at - (at - v.v0) * f, v1: at + (v.v1 - at) * f };
    GR.autoV = false;
  } else {
    const at = grT(e.offsetX);
    const t0 = at - (at - v.t0) * f, t1 = at + (v.t1 - at) * f;
    if (t1 - t0 > 2 / fps() && t1 - t0 < MAX_LENGTH * 2) GR.view = { ...v, t0, t1 };
  }
  refreshGraph();
}

// ---- Test hooks (tests/test_graph*.py): mount the panel without the window manager
if (window.studioTest)
  Object.assign(window.studioTest, {
    graphMount: (host) => {
      let el = host || document.getElementById("graph-test");
      if (!el) {
        el = document.createElement("div");
        el.id = "graph-test";
        el.style.cssText = "position:fixed;left:0;bottom:0;width:900px;height:300px;z-index:9999;background:var(--bg1)";
        document.body.appendChild(el);
      }
      buildGraph(el);
      return true;
    },
    graphRefresh: () => refreshGraph(),
    graphState: () =>
      GR && {
        prop: GR.prop, mode: GR.mode, keys: [...GR.keys], seg: GR.seg, view: GR.view && { ...GR.view },
        w: GR.w, h: GR.h, nodes: GR.root.querySelectorAll("*").length,
      },
    // where a key is drawn, in client pixels of the graph's own window (for real mouse drags)
    graphKeyXY: (p, t) => {
      const L = grLayer();
      const k = L && grKeys(L, p).find((q) => near(q[0], t));
      if (!k || !GR.view) return null;
      const r = GR.base.getBoundingClientRect();
      return [r.left + grX(k[0]), r.top + grY(k[1])];
    },
    graphPick: (p) => ((GR.prop = p), (GR.view = null), refreshGraph()),
    graphPx: (t, v) => {
      const r = GR.base.getBoundingClientRect();
      return [r.left + grX(t), r.top + grY(v)];
    },
    graphHandles: () => {
      const L = grLayer();
      const H = L && grHandles(L, grKeys(L, GR.prop));
      if (!H) return null;
      const r = GR.base.getBoundingClientRect();
      return [H.h1, H.h2].map((p) => [r.left + p[0], r.top + p[1]]);
    },
  });
