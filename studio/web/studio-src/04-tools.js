// ------------------------------------------------------------------ 4. tools
// Like After Effects: 0:00:05:12 = 5 s and 12 frames.
function timecode(t) {
  const f = Math.round(t * fps()), r = Math.round(fps());
  const s = Math.floor(f / r), p = (n) => String(n).padStart(2, "0");
  return `${Math.floor(s / 3600)}:${p(Math.floor(s / 60) % 60)}:${p(s % 60)}:${p(f % r)}`;
}
const TOOL_INFO = {
  select: ["Select", "Click a layer to select it (Ctrl/Shift+click adds). Drag to move · corners scale · sides stretch · Ctrl+side skews · knob rotates"],
  pen: ["Pen", ""],
  text: ["Text", "Click on the frame where the text goes and type it. Font, size and look are in the Properties panel"],
  track: ["Track", ""], // (the Track bar's own hint below says what to do at each step)
  shape: ["Shape", ""],
  line: ["Line", ""],
  direct: ["Edit points", ""],
  liquify: ["Liquify", ""],
};
const PEN_TOOLS = new Set(["pen", "shape", "line"]); // tools that use the pen bar's colour, width, timing
function setTool(t) {
  tool = t;
  document.body.dataset.tool = t; // (the dock shows the tool's settings; Select has none, so the panel keeps the room)
  if (t === "track") document.body.classList.remove("nopanels"); // (its buttons live in the Tracking window, often docked: Tab-hidden, it had none)
  $("opt-tool").innerHTML = ICON[t] + `<b>${TOOL_INFO[t][0]}</b>`;
  $("opt-hint").textContent = TOOL_INFO[t][1];
  $("opt-hint").hidden = !TOOL_INFO[t][1];
  for (const n of ["select", "direct", "liquify", "pen", "shape", "line", "text", "track"]) $("t-" + n).classList.toggle("on", n === t);
  document.body.classList.toggle("tracktool", t === "track");
  document.body.classList.toggle("pen", PEN_TOOLS.has(t) || t === "direct" || t === "liquify");
  document.body.classList.toggle("text", t === "text");
  $("penbar").hidden = !PEN_TOOLS.has(t);
  $("shapebar").hidden = t !== "shape";
  $("linebar").hidden = t !== "line";
  $("directbar").hidden = t !== "direct";
  $("liquifybar").hidden = t !== "liquify";
  $("trackbar").hidden = t !== "track";
  if (t !== "track") trackPick = null;
  if (t !== "line") lineDraft = null;
  if (wins.size) winToolChanged(t); // (the Tracking window comes up with the Track tool: 22)
  draw();
}
// pointer position -> scene pixels (undoing the zoom and pan)
function toScene(e) {
  const r = cv.getBoundingClientRect();
  return [((e.clientX - r.left) * dpr() - view.ox) / view.s, ((e.clientY - r.top) * dpr() - view.oy) / view.s];
}
const canvasPt = (e) => {
  const r = cv.getBoundingClientRect();
  return [(e.clientX - r.left) * dpr(), (e.clientY - r.top) * dpr()];
};
let spaceHeld = false,
  spacePanned = false,
  pan = null;
const pctPt = ([x, y]) => [(x / S.width) * 100, (y / S.height) * 100];

let drag = null;
let marquee = null; // {a, b, base}: box-select on empty canvas
let pathDrag = null, guideDrag = null;
// Rulers (pixels of the frame) and guides you pull out of them, like Photoshop. Guides are kept per animation.
let showRulers = store.get("vg-rulers") !== "0", showGuides = true;
const RULER = () => 18 * dpr();
const guideKey = () => `vg-guides:${FOLDER}/${GRAB}`;
let guides = (() => {
  try {
    return JSON.parse(store.get(`vg-guides:${FOLDER}/${GRAB}`)) || { x: [], y: [] };
  } catch {
    return { x: [], y: [] };
  }
})();
const saveGuides = () => store.set(guideKey(), JSON.stringify(guides));
function drawGuidesAndRulers() {
  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  const sx = (x) => view.ox + x * view.s, sy = (y) => view.oy + y * view.s;
  if (showGuides) {
    ctx.strokeStyle = "#22d3ee";
    ctx.lineWidth = 1;
    for (const x of guides.x) (ctx.beginPath(), ctx.moveTo(Math.round(sx(x)) + 0.5, 0), ctx.lineTo(Math.round(sx(x)) + 0.5, cv.height), ctx.stroke());
    for (const y of guides.y) (ctx.beginPath(), ctx.moveTo(0, Math.round(sy(y)) + 0.5), ctx.lineTo(cv.width, Math.round(sy(y)) + 0.5), ctx.stroke());
  }
  if (showRulers) {
    const R = RULER(), d = dpr();
    ctx.fillStyle = "#262626";
    ctx.fillRect(0, 0, cv.width, R);
    ctx.fillRect(0, 0, R, cv.height);
    ctx.fillStyle = "#34c17233"; // the frame's extent
    ctx.fillRect(sx(0), 0, S.width * view.s, R);
    ctx.fillRect(0, sy(0), R, S.height * view.s);
    const step = [10, 20, 50, 100, 200, 250, 500, 1000, 2000].find((st) => st * view.s >= 64 * d) || 2000;
    ctx.strokeStyle = "#5a5a5a";
    ctx.fillStyle = "#9b9b9b";
    ctx.font = `${10 * d}px Segoe UI, system-ui, sans-serif`;
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (let v = Math.floor(-view.ox / view.s / step) * step; sx(v) < cv.width; v += step / 5) {
      const X = Math.round(sx(v)) + 0.5, major = Math.abs(v / step - Math.round(v / step)) < 1e-6;
      ctx.moveTo(X, major ? 0 : R * 0.65), ctx.lineTo(X, R);
      if (major) ctx.fillText(Math.round(v), X + 3 * d, 10 * d);
    }
    for (let v = Math.floor(-view.oy / view.s / step) * step; sy(v) < cv.height; v += step / 5) {
      const Y = Math.round(sy(v)) + 0.5, major = Math.abs(v / step - Math.round(v / step)) < 1e-6;
      ctx.moveTo(major ? 0 : R * 0.65, Y), ctx.lineTo(R, Y);
      if (major) {
        ctx.save();
        ctx.translate(11 * d, Y + 3 * d);
        ctx.rotate(-Math.PI / 2);
        ctx.fillText(Math.round(v), 0, 0);
        ctx.restore();
      }
    }
    ctx.stroke();
    ctx.strokeStyle = "#0d0d0d";
    ctx.beginPath();
    ctx.moveTo(0, R - 0.5), ctx.lineTo(cv.width, R - 0.5), ctx.moveTo(R - 0.5, 0), ctx.lineTo(R - 0.5, cv.height);
    ctx.stroke();
    ctx.fillStyle = "#262626";
    ctx.fillRect(0, 0, R, R);
  }
  ctx.restore();
}
function setRulers(on) {
  showRulers = on;
  store.set("vg-rulers", on ? "1" : "0");
  draw();
}
// Smart guides: snap a moving selection's edges/centre to the frame's and other layers' edges/centres.
function snapMove(dx, dy, e) {
  drag.guides = [];
  if (e.altKey || !drag.box0) return [dx, dy]; // Alt: move freely
  const tol = (7 * dpr()) / view.s;
  const b = drag.box0;
  const others = S.layers.filter((L) => L.visible !== false && !sels.has(L.id)).map((L) => bbox(L, T)).filter(Boolean);
  const tx = [0, S.width / 2, S.width, ...others.flatMap((o) => [o[0], (o[0] + o[2]) / 2, o[2]]), ...(showGuides ? guides.x : [])];
  const ty = [0, S.height / 2, S.height, ...others.flatMap((o) => [o[1], (o[1] + o[3]) / 2, o[3]]), ...(showGuides ? guides.y : [])];
  const best = (mine, targets) => {
    let r = null;
    for (const m of mine) for (const t of targets) if (Math.abs(t - m) < tol && (!r || Math.abs(t - m) < Math.abs(r.d))) r = { d: t - m, at: t };
    return r;
  };
  const sx = best([b[0] + dx, (b[0] + b[2]) / 2 + dx, b[2] + dx], tx);
  const sy = best([b[1] + dy, (b[1] + b[3]) / 2 + dy, b[3] + dy], ty);
  if (sx) (dx += sx.d, drag.guides.push({ x: sx.at }));
  if (sy) (dy += sy.d, drag.guides.push({ y: sy.at }));
  return [dx, dy];
}
const unionBox = (Ls) => {
  const bs = Ls.map((L) => bbox(L, T)).filter(Boolean);
  return bs.length ? [Math.min(...bs.map((b) => b[0])), Math.min(...bs.map((b) => b[1])), Math.max(...bs.map((b) => b[2])), Math.max(...bs.map((b) => b[3]))] : null;
};
// The topmost layer actually under the pointer: a line only near its ink (not anywhere in its bounding box, so a
// long diagonal stroke doesn't cover half the canvas), a closed shape inside it, pictures and text in their box.
function layerAt(p, { insideClosed = false } = {}) {
  const tol = (7 * dpr()) / view.s;
  const segDist = (q, a, b) => {
    const vx = b[0] - a[0], vy = b[1] - a[1], l2 = vx * vx + vy * vy || 1;
    const u = Math.max(0, Math.min(1, ((q[0] - a[0]) * vx + (q[1] - a[1]) * vy) / l2));
    return Math.hypot(q[0] - a[0] - u * vx, q[1] - a[1] - u * vy);
  };
  const inside = (q, P) => {
    let c = false;
    for (let i = 0, j = P.length - 1; i < P.length; j = i++)
      if (P[i][1] > q[1] !== P[j][1] > q[1] && q[0] < ((P[j][0] - P[i][0]) * (q[1] - P[i][1])) / (P[j][1] - P[i][1]) + P[i][0]) c = !c;
    return c;
  };
  return [...S.layers].reverse().find((L) => {
    if (L.visible === false || L.locked) return false; // locked: can't be picked on the canvas
    const b = bbox(L, T);
    if (!b || p[0] < b[0] - tol || p[0] > b[2] + tol || p[1] < b[1] - tol || p[1] > b[3] + tol) return false;
    if (L.type !== "stroke" || !(L.points || []).length) return true;
    const st = keyState(L, T), P = stagePoints(L);
    if (L.closed && (L.fill || L.matte || insideClosed) && inside(p, P)) return true;
    const w = (((L.width_pct || 1) / 100) * S.width * Math.abs(st.scale || 1)) / 2 + tol;
    for (let i = 1; i < P.length; i++) if (segDist(p, P[i - 1], P[i]) <= w) return true;
    return P.length === 1 && Math.hypot(p[0] - P[0][0], p[1] - P[0][1]) <= w;
  });
}
cv.addEventListener("pointerdown", (e) => {
  if (!S || e.button > 1) return;
  try {
    cv.setPointerCapture(e.pointerId); // (the stroke keeps going past the canvas's edge, even outside the window)
  } catch {} // (a pointer the browser no longer knows: the drag still works, it just can't be captured)
  if (spaceHeld || e.button === 1) {
    // pan: hold Space (or the middle mouse button) and drag
    const [cx, cy] = canvasPt(e);
    pan = { cx, cy, ox: view.ox, oy: view.oy };
    spacePanned = true;
    return;
  }
  stop();
  const p = toScene(e);
  if (tool === "track" && trackPick) return trackPickDown(p, e);
  const [cx0, cy0] = canvasPt(e);
  if (showRulers && (cx0 < RULER() || cy0 < RULER())) {
    // pull a new guide out of a ruler
    guideDrag = { axis: cy0 < RULER() ? "y" : "x", i: -1 };
    guides[guideDrag.axis].push(guideDrag.axis === "x" ? p[0] : p[1]);
    guideDrag.i = guides[guideDrag.axis].length - 1;
    return draw();
  }
  // Ctrl (⌘) with a drawing tool = the Select tool for this drag (like Photoshop's Ctrl = Move):
  // Ctrl+drag on empty canvas box-selects, Ctrl+drag on a layer moves the selection.
  const ctrlSel = (e.ctrlKey || e.metaKey) && ["pen", "shape", "line", "text"].includes(tool) && !lineDraft;
  if (!ctrlSel) {
    if (tool === "shape") return void (shapeDrag = { a: p, b: p, e });
    if (tool === "line") return lineClick(p, e);
  }
  if (tool === "direct") return directDown(p, e);
  if (tool === "liquify") return liquifyDown(p);
  const Lp = tool === "select" && !recArmed && sels.size === 1 && layer(); // armed Record motion wins over handles
  const pk = Lp && pathKeys(Lp).find((k) => Math.hypot(k.x - p[0], k.y - p[1]) < (7 * dpr()) / view.s);
  if (pk) {
    // drag a motion-path keyframe: moves where the layer is at that keyframe
    checkpoint();
    seek(pk.t);
    const val = (pr) => ((Lp.keys[pr] || []).find((k) => near(k[0], pk.t)) || [])[1];
    pathDrag = { id: Lp.id, t: pk.t, p0: p, x: val("x"), y: val("y") };
    return;
  }
  const hd = !recArmed && handleAt(p, e);
  if (hd) {
    const L = layer();
    const h = handles(L);
    const st = keyState(L, T);
    checkpoint();
    // the box's own axes on screen (they tilt with rotation / skew): side handles work along them
    const unit = (a, b) => {
      const v = [b[0] - a[0], b[1] - a[1]],
        l = Math.hypot(...v) || 1;
      return [v[0] / l, v[1] / l];
    };
    const xd = unit(h.sides[3], h.sides[1]),
      yd = unit(h.sides[0], h.sides[2]);
    const loc = (q) => [(q[0] - h.pivot[0]) * xd[0] + (q[1] - h.pivot[1]) * xd[1], (q[0] - h.pivot[0]) * yd[0] + (q[1] - h.pivot[1]) * yd[1]];
    drag = {
      mode: hd,
      orig: JSON.stringify(L),
      group: h.multi ? selectedLayers().map((M) => ({ id: M.id, orig: JSON.stringify(M), st: state(M, T) })) : null,
      pivot: h.pivot,
      s0: st.scale,
      r0: st.rot,
      st0: st,
      loc,
      u0: loc(p),
      d0: Math.max(1, Math.hypot(p[0] - h.pivot[0], p[1] - h.pivot[1])),
      a0: Math.atan2(p[1] - h.pivot[1], p[0] - h.pivot[0]),
    };
    return;
  }
  if (tool === "pen" && !ctrlSel) {
    // a tablet's pressure, through the pressure curve (26); a mouse or finger: thinned by speed, or an even line
    const pressure = penHasPressure(e);
    livePen = { pts: [[...p, penPressure(e)]], pressure, pen: e.pointerType === "pen", pid: e.pointerId, raw: null };
    penStrokeStart(e);
    return;
  }
  if (tool === "text" && !ctrlSel) {
    const txt = prompt("Text:");
    if (!txt) return;
    const [x, y] = pctPt(p);
    addLayer("text", "text " + txt.slice(0, 20), {
      ...surfaceStick(),
      text: txt,
      font: "Montserrat-ExtraBold.ttf",
      color: "#ffffff",
      shear: 0,
      box_pct: [x - 12, y - 4, x + 12, y + 4],
      anchor: [x, y],
      draw: { start: snap(T), end: snap(T + 0.5), ease: "linear", mode: "write" },
    });
    setTool("select");
    return;
  }
  // select: topmost layer under the pointer, then drag to move it
  const hit = layerAt(p);
  if (!hit && showGuides) {
    const tol = (4 * dpr()) / view.s;
    for (const ax of ["x", "y"]) {
      const i = guides[ax].findIndex((g) => Math.abs(g - p[ax === "x" ? 0 : 1]) < tol);
      if (i >= 0) return void (guideDrag = { axis: ax, i });
    }
  }
  if (hit && recArmed) {
    select(hit.id);
    return startRec(hit, p);
  }
  // pressing on a layer that's already selected (with or without Ctrl/Shift) drags the whole selection;
  // a Ctrl/Shift *click* on it (no movement) takes it out of the selection on release
  let toggleOff = null;
  if (hit && sels.has(hit.id) && sels.size > 1) {
    sel = hit.id;
    if (additive(e)) toggleOff = hit.id;
  } else select(hit ? hit.id : null, additive(e));
  if (hit && sels.has(hit.id)) {
    checkpoint();
    drag = { start: p, toggleOff, orig: new Map(selectedLayers().map((L) => [L.id, JSON.stringify(L)])), box0: unionBox(selectedLayers()) };
  } else if (!hit) marquee = { a: p, b: p, base: additive(e) ? new Set(sels) : new Set() };
  refreshAll();
});
cv.addEventListener("pointermove", (e) => {
  hoverPt = toScene(e);
  if (!drag && !pan && !marquee && !pointDrag && !guideDrag) cv.style.cursor = cursorFor(e);
  if (shapeDrag) return void ((shapeDrag.b = hoverPt), (shapeDrag.e = e), draw());
  if (lineDraft) return void ((lineDraft.e = e), draw());
  if (pointDrag) return directMove(hoverPt, e);
  if (tool === "track" && trackPick && (trackPick.drag != null || trackPick.rect)) return trackPickMove(hoverPt);
  if (liq) return liquifyMove(hoverPt);
  if (tool === "liquify") draw(); // the brush circle follows the pointer
  if (tool === "direct" || tool === "line") draw(); // the warp circle / the end-point highlight follow the pointer
  if (guideDrag) {
    const q = toScene(e);
    guides[guideDrag.axis][guideDrag.i] = Math.round(guideDrag.axis === "x" ? q[0] : q[1]);
    return draw();
  }
  if (pathDrag) {
    const q = toScene(e), L = layer(pathDrag.id);
    for (const [pr, v0, d] of [["x", pathDrag.x, ((q[0] - pathDrag.p0[0]) / S.width) * 100], ["y", pathDrag.y, ((q[1] - pathDrag.p0[1]) / S.height) * 100]]) {
      const k = v0 !== undefined && (L.keys[pr] || []).find((k2) => near(k2[0], pathDrag.t));
      if (k) k[1] = +(v0 + d).toFixed(3);
    }
    dirty = true;
    return draw();
  }
  if (marquee) {
    marquee.b = toScene(e);
    return draw();
  }
  if (pan) {
    const [cx, cy] = canvasPt(e);
    view.ox = pan.ox + cx - pan.cx;
    view.oy = pan.oy + cy - pan.cy;
    view.fit = false;
    return draw();
  }
  if (drag && drag.mode && drag.group) {
    groupTransform(e);
    dirty = true;
    return draw();
  }
  if (drag && drag.mode) {
    // scale/rotate handles: like the panel, this keys at the playhead if the property has keyframes
    const p = toScene(e);
    const L = layer();
    Object.assign(L, JSON.parse(drag.orig));
    const u = drag.loc(p),
      u0 = drag.u0,
      st0 = drag.st0;
    const deg = (v) => Math.max(-85, Math.min(85, (Math.atan(v) * 180) / Math.PI));
    const tan = (d) => Math.tan((d * Math.PI) / 180);
    if (drag.mode === "scale") {
      const f = Math.hypot(p[0] - drag.pivot[0], p[1] - drag.pivot[1]) / drag.d0;
      setProp(L, "scale", +Math.max(0.01, drag.s0 * f).toFixed(4));
    } else if (drag.mode === "sx" || drag.mode === "sy") {
      // stretch one way; Shift stretches both (keeps proportions)
      const i = drag.mode === "sx" ? 0 : 1;
      const f = Math.abs(u0[i]) > 1 ? u[i] / u0[i] : 1;
      const v = (k) => +Math.max(0.01, st0[k] * f).toFixed(4);
      setProp(L, drag.mode, v(drag.mode));
      if (e.shiftKey) setProp(L, drag.mode === "sx" ? "sy" : "sx", v(drag.mode === "sx" ? "sy" : "sx"));
    } else if (drag.mode === "kx") {
      // slant sideways: the top/bottom edge slides along, the opposite edge stays
      if (Math.abs(u0[1]) > 1) setProp(L, "kx", +deg(tan(st0.kx) + (u[0] - u0[0]) / u0[1]).toFixed(2));
    } else if (drag.mode === "ky") {
      if (Math.abs(u0[0]) > 1) setProp(L, "ky", +deg(tan(st0.ky) + (u[1] - u0[1]) / u0[0]).toFixed(2));
    } else {
      let r = drag.r0 + ((Math.atan2(p[1] - drag.pivot[1], p[0] - drag.pivot[0]) - drag.a0) * 180) / Math.PI;
      if (e.shiftKey) r = Math.round(r / 15) * 15; // Shift snaps to 15°
      setProp(L, "rot", +r.toFixed(2));
    }
    dirty = true;
    return draw();
  }
  if (livePen) {
    if (livePen.snapped) return; // QuickShape already made it a perfect shape
    if (e.pointerId !== livePen.pid) return; // (another finger or the mouse: not this stroke)
    if (!livePen.rawFed) penCollect(e); // (where the browser has pointerrawupdate, 26 has already taken these samples)
    // QuickShape: hold the pen still for a moment and the stroke snaps to a line, circle, ellipse or rectangle
    const q = toScene(e);
    if (!qsAt || Math.hypot(q[0] - qsAt[0], q[1] - qsAt[1]) > (4 * dpr()) / view.s) {
      qsAt = q;
      clearTimeout(qsTimer);
      qsTimer = setTimeout(quickShape, 600);
    }
    drawSoon(); // (once per screen frame, however many samples the tablet sends)
    return;
  }
  if (rec) {
    rec.last = toScene(e);
    return;
  }
  if (!drag) return;
  const p = toScene(e);
  if (!drag.moved && Math.hypot(p[0] - drag.start[0], p[1] - drag.start[1]) * view.s < 3 * dpr()) return; // still a click
  drag.moved = true;
  const [dx, dy] = snapMove(p[0] - drag.start[0], p[1] - drag.start[1], e);
  for (const [id, orig] of drag.orig) {
    const L = layer(id);
    Object.assign(L, JSON.parse(orig));
    if ([...drag.orig.keys()].some((pid) => pid !== id && isDescendant(L, layer(pid)))) continue; // its parent moves it
    moveByPixels(L, dx, dy); // screen-true even when it's parented or follows a zoomed camera
  }
  dirty = true;
  draw();
});
cv.addEventListener("pointerup", (e) => {
  if (tool === "track" && trackPick && (trackPick.drag != null || trackPick.rect)) return trackPickUp();
  if (shapeDrag) return finishShape(e);
  if (liq) return liquifyUp();
  if (pointDrag) {
    pointDrag = null;
    dropEmptyCheckpoint();
    return refreshAll();
  }
  if (guideDrag) {
    const [cx, cy] = canvasPt(e);
    const g = guideDrag;
    guideDrag = null;
    // dropped back on the ruler or off the canvas: the guide goes away
    if (cx < RULER() || cy < RULER() || cx > cv.width || cy > cv.height) guides[g.axis].splice(g.i, 1);
    saveGuides();
    return draw();
  }
  if (pathDrag) {
    pathDrag = null;
    dropEmptyCheckpoint();
    return refreshAll();
  }
  clearTimeout(qsTimer);
  qsAt = null;
  if (rec) return endRec();
  if (marquee) {
    const { a, b, base } = marquee;
    marquee = null;
    const r = [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])];
    if (r[2] - r[0] > 3 || r[3] - r[1] > 3) {
      const hits = S.layers.filter((L) => {
        if (L.visible === false || L.locked) return false;
        const o = bbox(L, T);
        if (!(o && o[0] < r[2] && o[2] > r[0] && o[1] < r[3] && o[3] > r[1])) return false;
        // lines: only if the box touches the ink itself (a long diagonal's bounding box covers half the canvas)
        if (L.type !== "stroke" || L.closed || !(L.points || []).length) return true;
        const P = stagePoints(L), inR = (q) => q[0] >= r[0] && q[0] <= r[2] && q[1] >= r[1] && q[1] <= r[3];
        for (let i = 0; i < P.length; i++) {
          if (inR(P[i])) return true;
          if (i) {
            const n = Math.ceil(Math.hypot(P[i][0] - P[i - 1][0], P[i][1] - P[i - 1][1]) / 4);
            for (let k = 1; k < n; k++) if (inR([P[i - 1][0] + ((P[i][0] - P[i - 1][0]) * k) / n, P[i - 1][1] + ((P[i][1] - P[i - 1][1]) * k) / n])) return true;
          }
        }
        return false;
      });
      sels = new Set([...base, ...hits.flatMap((L) => groupIds(L.id))]);
      sel = hits.at(-1)?.id || [...sels].at(-1) || null;
    }
    return refreshAll();
  }
  if (pan) {
    pan = null;
    return;
  }
  if (livePen) finishPen();
  if (drag) {
    if (drag.toggleOff && !drag.moved) select(drag.toggleOff, true); // Ctrl/Shift+click: deselect it
    dropEmptyCheckpoint();
    drag = null;
    refreshAll();
  }
});

// a pen or touch the system took over (palm rejection, a gesture): finish what was going on as if let go, so a
// liquify brush's timer or a recording doesn't run on with nothing to end it
cv.addEventListener("pointercancel", (e) => cv.dispatchEvent(new PointerEvent("pointerup", e)));

// Mouse wheel / trackpad pinch zooms about the pointer. Shift+wheel scrolls sideways.
$("viewport").addEventListener(
  "wheel",
  (e) => {
    if (!S) return;
    e.preventDefault();
    if (e.shiftKey) {
      view.ox -= (e.deltaY || e.deltaX) * dpr();
      view.fit = false;
      return draw();
    }
    const [cx, cy] = canvasPt(e);
    zoomAt(Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0015)), cx, cy);
  },
  { passive: false },
);

// Moving a layer: if it already has position keyframes, set one at the playhead (CapCut's rule);
// otherwise move the whole layer.
function moveLayer(L, dx, dy) {
  const k = (L.keys ||= {});
  if ((k.x && k.x.length) || (k.y && k.y.length)) {
    const st = keyState(L, T);
    setKey(L, "x", st.x + dx);
    setKey(L, "y", st.y + dy);
    return;
  }
  L.anchor = [L.anchor[0] + dx, L.anchor[1] + dy];
  if (L.points) L.points = L.points.map((q) => [q[0] + dx, q[1] + dy, q[2], q[3]]);
  if (L.box_pct) L.box_pct = [L.box_pct[0] + dx, L.box_pct[1] + dy, L.box_pct[2] + dx, L.box_pct[3] + dy];
}

// While drawing on a surface (✎ Draw on it / the pen's "Stick to" is a surface), text and pictures placed on the
// frame stick to it too
const surfaceStick = () => {
  const f = $("p-follow").value;
  return f && isSurface(f) ? { follow: f } : {};
};
// New layer on top, selected. Every layer starts with the same basics; `fields` adds/overrides the rest.
function addLayer(type, name, fields) {
  edit(() => {
    const L = { id: newId(), name, type, visible: true, follow_camera: false, keys: {}, rest: {}, ...fields };
    // drawn while "Stick to" is a surface: it's pinned as it looks on this frame (without follow_ref it used the
    // tracker's own frame, so a drawing made anywhere else jumped)
    if (L.follow && isSurface(L.follow) && L.follow_ref == null) L.follow_ref = snap(T);
    if (L.follow && trackById(L.follow)?.front && layersOn(trackById(L.follow)).some((M) => M.behind)) L.behind = true; // (like the rest on that surface)
    S.layers.push(L);
    select(L.id);
  });
}
const GLOW = { radius_pct: 0.8, strength: 0.9 }; // the default glow

let qsTimer = null, qsAt = null;
function quickShape() {
  const pen = livePen;
  if (!pen || pen.snapped || pen.pts.length < 6) return;
  const P = pen.pts.map((q) => [q[0], q[1]]);
  const a = P[0], b = P.at(-1);
  const xs = P.map((q) => q[0]), ys = P.map((q) => q[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  const diag = Math.hypot(x1 - x0, y1 - y0);
  if (diag < 8) return;
  const chord = Math.hypot(b[0] - a[0], b[1] - a[1]);
  let out = null, name = "";
  const dev = Math.max(...P.map(([x, y]) => Math.abs((b[0] - a[0]) * (a[1] - y) - (a[0] - x) * (b[1] - a[1])) / (chord || 1)));
  if (chord > 0.6 * diag && dev < 0.07 * chord) {
    out = Array.from({ length: 25 }, (_, i) => [a[0] + ((b[0] - a[0]) * i) / 24, a[1] + ((b[1] - a[1]) * i) / 24]);
    name = "line";
  } else if (chord < 0.3 * diag) {
    let cx = (x0 + x1) / 2, cy = (y0 + y1) / 2, rx = (x1 - x0) / 2, ry = (y1 - y0) / 2;
    const ell = P.reduce((s2, [x, y]) => s2 + Math.abs(Math.hypot((x - cx) / rx, (y - cy) / ry) - 1), 0) / P.length;
    const m = Math.min(rx, ry);
    const box = P.reduce((s2, [x, y]) => s2 + Math.min(Math.abs(x - x0), Math.abs(x - x1), Math.abs(y - y0), Math.abs(y - y1)) / m, 0) / P.length;
    let area = 0; // which way round it was drawn
    for (let i = 1; i < P.length; i++) area += P[i - 1][0] * P[i][1] - P[i][0] * P[i - 1][1];
    const dir = area >= 0 ? 1 : -1;
    if (box < 0.09 && box < ell) {
      const C = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
      let k = 0;
      C.forEach((c, i) => Math.hypot(c[0] - a[0], c[1] - a[1]) < Math.hypot(C[k][0] - a[0], C[k][1] - a[1]) && (k = i));
      out = [];
      for (let j = 0; j < 4; j++) {
        const p0 = C[(k + dir * j + 8) % 4], p1 = C[(k + dir * (j + 1) + 8) % 4];
        for (let i = 0; i < 12; i++) out.push([p0[0] + ((p1[0] - p0[0]) * i) / 12, p0[1] + ((p1[1] - p0[1]) * i) / 12]);
      }
      out.push(out[0]);
      name = "rectangle";
    } else if (ell < 0.16) {
      if (Math.abs(rx - ry) / Math.max(rx, ry) < 0.12) rx = ry = (rx + ry) / 2; // nearly round: a true circle
      const s0 = Math.atan2((a[1] - cy) / ry, (a[0] - cx) / rx);
      out = Array.from({ length: 73 }, (_, i) => {
        const t = s0 + (dir * i * Math.PI * 2) / 72;
        return [cx + rx * Math.cos(t), cy + ry * Math.sin(t)];
      });
      name = rx === ry ? "circle" : "ellipse";
    }
  }
  if (!out) return;
  pen.pts = out.map(([x, y]) => [x, y, 0.5]);
  pen.snapped = true;
  $("p-pressure").textContent = `QuickShape: ${name}`;
  draw();
}

// ---- Record motion (like Procreate Dreams' Performance mode / AE's Motion Sketch): playback runs while you drag
// a layer; your movement becomes x/y keyframes (thinned out so they stay editable).
let recArmed = false, rec = null;
function startRec(L, p) {
  stop();
  const st = keyState(L, T);
  rec = { id: L.id, orig: JSON.stringify(L), p0: p, last: p, x0: st.x, y0: st.y, t0: T, samples: [], loop: $("o-loop").checked, dur: S.duration };
  $("o-loop").checked = false;
  if (!hasFootage()) S.duration = MAX_LENGTH; // blank scene: room to keep recording (the length re-fits after)
  const sample = () => {
    if (!rec) return;
    const L2 = layer(rec.id);
    const x = rec.x0 + ((rec.last[0] - rec.p0[0]) / S.width) * 100, y = rec.y0 + ((rec.last[1] - rec.p0[1]) / S.height) * 100;
    rec.samples.push([snap(T), x, y]);
    Object.assign(L2, JSON.parse(rec.orig));
    (L2.keys ||= {}).x = [[0, x, "linear"]];
    L2.keys.y = [[0, y, "linear"]];
  };
  rec.timer = setInterval(sample, 1000 / fps());
  sample();
  play();
}
function simplify(pts, tol) {
  // keep the samples where straight-line interpolation between neighbours would be off by more than tol (%)
  if (pts.length < 3) return pts;
  const [a, b] = [pts[0], pts.at(-1)];
  let worst = -1, wd = 0;
  for (let i = 1; i < pts.length - 1; i++) {
    const f = (pts[i][0] - a[0]) / (b[0] - a[0] || 1);
    const d = Math.hypot(pts[i][1] - (a[1] + (b[1] - a[1]) * f), pts[i][2] - (a[2] + (b[2] - a[2]) * f));
    if (d > wd) (wd = d, worst = i);
  }
  if (wd <= tol) return [a, b];
  return [...simplify(pts.slice(0, worst + 1), tol).slice(0, -1), ...simplify(pts.slice(worst), tol)];
}
function endRec() {
  const r = rec;
  rec = null;
  clearInterval(r.timer);
  stop();
  if (!S.auto_length) S.duration = r.dur; // a fixed-length scene keeps its length (auto length re-fits by itself)
  $("o-loop").checked = r.loop;
  const L = layer(r.id);
  Object.assign(L, JSON.parse(r.orig));
  const seen = new Map();
  for (const q of r.samples) seen.set(q[0], q); // one sample per frame (the last)
  const pts = simplify([...seen.values()].sort((a, b) => a[0] - b[0]), 0.3);
  setRec(false); // one take; press R again for another
  if (pts.length < 2) return refreshAll();
  const [tA, tB] = [pts[0][0], pts.at(-1)[0]];
  edit(() => {
    L.keys ||= {};
    for (const [p, i] of [["x", 1], ["y", 2]]) {
      const keep = (L.keys[p] || []).filter((k) => k[0] < tA - 1e-6 || k[0] > tB + 1e-6);
      L.keys[p] = [...keep, ...pts.map((q) => [q[0], +q[i].toFixed(3), "linear"])].sort((a, b) => a[0] - b[0]);
    }
  });
  seek(tA);
  toast(`Recorded ${pts.length} keyframes (${(tB - tA).toFixed(2)} s). Ctrl+Z undoes it.`);
}
function setRec(on) {
  recArmed = on;
  $("b-rec").classList.toggle("armed", on);
  if (on) (setTool("select"), toast("Record motion: drag a layer. Playback runs while you move it; let go to stop.", 5000));
}

function finishPen(pen = livePen, extra = {}) {
  livePen = null;
  if (pen && pen.sm && !pen.snapped && pen.raw) {
    // StreamLine: the smoothed line catches up with where the pen was lifted
    const a = pen.sm, b = pen.raw, pr = pen.pts.at(-1)[2];
    for (let k = 1; k <= 4; k++) pen.pts.push([a[0] + ((b[0] - a[0]) * k) / 4, a[1] + ((b[1] - a[1]) * k) / 4, pr]);
  }
  if (!pen || pen.pts.length < 2) return draw();
  if (assistOn() && !extra.noAssist) return addFlipStroke(pen, extra);
  const follow = $("p-follow").value || null;
  // a stroke pinned to the camera or a track is stored where it sits at that track's start
  const Mf = matrixFor(follow, T);
  const Minv = Mf ? invert(Mf) : null;
  const pts = pen.pts.map(([x, y, pr]) => {
    const [a, b] = Minv ? apply(Minv, x, y) : [x, y];
    return [
      +((a / S.width) * 100).toFixed(3),
      +((b / S.height) * 100).toFixed(3),
      pen.pressure ? +pr.toFixed(3) : null,
      null,
    ];
  });
  const xs = pts.map((q) => q[0]),
    ys = pts.map((q) => q[1]);
  // new drawings start where you are: at the playhead (the frame you're looking at)
  const start = snap(T),
    dur = Math.max(0, +$("p-dur").value || 0);
  addLayer("stroke", extra.name || "stroke " + (S.layers.filter((l) => l.type === "stroke").length + 1), {
    follow,
    follow_camera: follow === "camera",
    points: pts,
    color: $("p-color").value,
    width_pct: +$("p-width").value,
    dash: $("p-dash").value,
    anchor: [(Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2],
    draw: { start, end: snap(start + dur), ease: $("p-ease").value, mode: "draw" },
    ...($("p-glow").checked ? { glow: { ...GLOW } } : {}),
    ...extra,
  });
}

$("b-image").onclick = () => $("f-image").click();
$("f-image").onchange = (e) => {
  const fs = [...e.target.files];
  e.target.value = "";
  addMediaFiles(fs);
};
// Pictures, GIFs and video clips: from the button, or dropped on the canvas (placed where dropped) or the timeline
// (starting where dropped). They start at the playhead otherwise. GIFs loop; clips play once (silent: sound comes
// from the footage / song). Several files at once are staggered so they don't sit exactly on top of each other.
const MEDIA_RE = /\.(png|jpe?g|webp|bmp|gif|mp4|mov|webm|mkv|m4v|avi)$/i;
const isMedia = (f) => /^(image|video)\//.test(f.type) || MEDIA_RE.test(f.name);
function uploadMedia(f) {
  return new Promise((ok) => {
    const x = new XMLHttpRequest();
    x.open("POST", `/api/upload_media?folder=${encodeURIComponent(FOLDER)}&grab=${encodeURIComponent(GRAB)}&name=${encodeURIComponent(f.name)}`);
    x.upload.onprogress = (e) => toast(`Adding ${esc(f.name)}… ${Math.round((e.loaded / e.total) * 100)}%`, 0);
    x.upload.onload = () => toast(`Preparing ${esc(f.name)}…`, 0);
    x.onload = () => {
      let r = {};
      try {
        r = JSON.parse(x.responseText || "{}");
      } catch {}
      ok(r.src ? r : { error: r.error || "couldn't add it" });
    };
    x.onerror = () => ok({ error: "couldn't add it" });
    x.send(f);
  });
}
async function addMediaFiles(files, { at = null, time = null } = {}) {
  files = files.filter(isMedia);
  if (!files.length) return toast("Drop a picture, GIF or video.");
  const t0 = snap(time ?? T);
  let added = 0;
  for (const [i, f] of files.entries()) {
    const r = await uploadMedia(f);
    if (r.error) {
      toast("⚠ " + esc(f.name) + ": " + esc(r.error));
      continue;
    }
    const [x, y] = at ? at : [50, 50];
    const clip = r.seq && r.seq.loop === false;
    addLayer("image", f.name.replace(/\.\w+$/, ""), {
      ...surfaceStick(),
      src: r.src,
      ...(r.seq ? { seq: r.seq } : {}),
      w_pct: clip ? 50 : 30,
      anchor: [x + i * 3, y + i * 3],
      draw: { start: t0, end: snap(t0 + (clip ? 0 : 0.25)), ease: "out", mode: "fade" },
      ...(clip ? { out: snap(t0 + r.duration) } : {}),
    });
    added++;
  }
  if (added) toast(`${added === 1 ? "Added" : `Added ${added}`} at ${timecode(t0)}`);
}
for (const ev of ["dragover", "drop"])
  cv.addEventListener(ev, (e) => {
    if (!S || !e.dataTransfer?.types?.includes("Files")) return;
    e.preventDefault();
    e.stopPropagation();
    if (ev === "drop") addMediaFiles([...e.dataTransfer.files], { at: pctPt(toScene(e)) });
  });

// ---- Shape tool (U): drag out a rectangle, ellipse, polygon, star, line or arrow. Shift: square / circle / 45°;
// Alt: from the centre. Shapes are ordinary stroke layers with an even line ("crisp"), so draw-on, dashes,
// filters, mattes and point editing all work on them.
let shapeDrag = null, hoverPt = null;
function shapePts(kind, a, b, e) {
  let [x0, y0] = a, [x1, y1] = b;
  if (kind === "line" || kind === "arrow") {
    if (e.shiftKey) [x1, y1] = snap45(a, b);
    return [[x0, y0], [x1, y1]];
  }
  if (e.shiftKey) {
    const d = Math.max(Math.abs(x1 - x0), Math.abs(y1 - y0));
    x1 = x0 + Math.sign(x1 - x0 || 1) * d;
    y1 = y0 + Math.sign(y1 - y0 || 1) * d;
  }
  if (e.altKey) [x0, y0] = [2 * x0 - x1, 2 * y0 - y1];
  const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2, rx = Math.abs(x1 - x0) / 2, ry = Math.abs(y1 - y0) / 2;
  const ring = (n, r) => Array.from({ length: n + 1 }, (_, i) => {
    const g = -Math.PI / 2 + (i * 2 * Math.PI) / n;
    return [cx + rx * r(i) * Math.cos(g), cy + ry * r(i) * Math.sin(g)];
  });
  const sides = clamp(Math.round(+$("s-sides").value || 5), 3, 24);
  if (kind === "rect") return [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]];
  if (kind === "ellipse") return ring(72, () => 1);
  if (kind === "polygon") return ring(sides, () => 1);
  return ring(sides * 2, (i) => (i % 2 ? +$("s-inner").value || 0.5 : 1)); // star
}
const snap45 = (a, b) => {
  const g = Math.round(Math.atan2(b[1] - a[1], b[0] - a[0]) / (Math.PI / 4)) * (Math.PI / 4), d = Math.hypot(b[0] - a[0], b[1] - a[1]);
  return [a[0] + d * Math.cos(g), a[1] + d * Math.sin(g)];
};
function shapeFields(kind) {
  const closed = !["line", "arrow"].includes(kind);
  return {
    crisp: true,
    ...(closed ? { closed: true } : {}),
    ...(closed && $("s-fill").checked ? { fill: $("s-fillc").value } : {}),
    ...(closed && $("s-noline").checked ? { noline: true } : {}),
    ...(kind === "arrow" ? { arrow: "end" } : {}),
    name: { rect: "rectangle", ellipse: "ellipse", polygon: "polygon", star: "star", line: "line", arrow: "arrow" }[kind],
  };
}
function finishShape(e) {
  const { a, b } = shapeDrag;
  shapeDrag = null;
  if (Math.hypot(b[0] - a[0], b[1] - a[1]) * view.s < 4 * dpr()) return draw();
  const kind = $("s-kind").value;
  finishPen({ pts: shapePts(kind, a, b, e).map(([x, y]) => [x, y, 0.5]), pressure: false }, shapeFields(kind));
}

// ---- Line tool (L): click to start, click to end: one straight line. Hover an end point of a line (or a corner of
// a shape) and it lights up; clicking there joins the new line to it, so connected lines become one line you can
// warp and draw on as a whole. Joining the two open ends of a line closes it into a shape. Shift: 45°.
let lineDraft = null;
// the end point / corner under the pointer: {L, i, pt, end} (end: an open line's first or last point)
function snapTarget(p, skip = null) {
  const tol = (9 * dpr()) / view.s;
  let best = null, bd = tol;
  for (const L of S.layers) {
    if (L.type !== "stroke" || L.visible === false || L.locked || L.matte || L === skip) continue;
    const P = stagePoints(L), last = P.length - 1;
    P.forEach((q, i) => {
      const end = !L.closed && (i === 0 || i === last);
      if (!end && !L.crisp) return; // freehand: only its ends; shapes / Line-tool lines: every corner
      const d = Math.hypot(q[0] - p[0], q[1] - p[1]);
      if (d < bd) (bd = d), (best = { L, i, pt: q, end });
    });
  }
  return best;
}
function lineClick(p, e) {
  const sn = snapTarget(p);
  if (!lineDraft) return void ((lineDraft = { pts: [sn ? sn.pt : p], from: sn && sn.end ? sn : null, e }), draw());
  const first = lineDraft.pts[0];
  const q = sn ? sn.pt : e.shiftKey ? snap45(first, p) : p;
  if (Math.hypot(q[0] - first[0], q[1] - first[1]) * view.s < 3 * dpr()) return; // same spot: keep going
  lineDraft.pts.push(q);
  lineDraft.to = sn && sn.end ? sn : null;
  finishLine();
}
// a point in scene pixels -> layer L's own coordinates (%), measured from its point i
function toLocal(L, i, q) {
  const P = stagePoints(L)[i], [lx, ly] = localDelta(L, i, q[0] - P[0], q[1] - P[1]);
  return [+(L.points[i][0] + lx).toFixed(3), +(L.points[i][1] + ly).toFixed(3), null, null];
}
function finishLine() {
  const d = lineDraft;
  lineDraft = null;
  if (!d || d.pts.length < 2) return draw();
  const { from, to } = d;
  // join onto an existing line: extend it from the end you started at
  const host = from || to;
  if (host) {
    const L = host.L, atStart = host.i === 0, other = from ? d.pts[1] : d.pts[0];
    const closes = from && to && to.L === L && to.i !== from.i && !L.closed;
    return edit(() => {
      if (closes) {
        L.points.push([...L.points[0]]); // its two ends met: a closed shape
        if (!atStart) L.points[L.points.length - 1] = [...L.points[0]];
        L.closed = true;
        L.crisp = true;
      } else {
        const pt = toLocal(L, host.i, other);
        atStart ? L.points.unshift(pt) : L.points.push(pt);
      }
      select(L.id);
    });
  }
  const arrow = $("l-arrow").value;
  finishPen({ pts: d.pts.map(([x, y]) => [x, y, 0.5]), pressure: false }, { crisp: true, name: "line", ...(arrow !== "none" ? { arrow } : {}) });
}

// ---- Edit points (A, like Illustrator's Direct Selection): drag any point of a line or shape. With a warp radius,
// nearby points follow with a smooth falloff, so a freehand line bends like Liquify. Alt+click a line adds a point;
// Delete removes the selected point; [ ] change the warp radius.
let pointDrag = null, pointSel = null;
// the layer's points in scene pixels right now, and the local (%) <-> scene maps around a point
const stagePoints = (L) => stagePointsPersp(L);
function stagePointsAffine(L) {
  const st = keyState(L, T), f = tf(L, st), M = layerCam(L, T);
  return (L.points || []).map((q) => apply(M, ...f(q[0], q[1])));
}
function localDelta(L, i, dx, dy) {
  // invert the layer's transform near point i (numerically: it's linear there)
  const st = keyState(L, T), f = tf(L, st), M = layerCam(L, T), q = L.points[i];
  const g = (x, y) => apply(M, ...f(x, y));
  const o = g(q[0], q[1]), ex = g(q[0] + 1, q[1]), ey = g(q[0], q[1] + 1);
  const a = ex[0] - o[0], b = ey[0] - o[0], c = ex[1] - o[1], d = ey[1] - o[1], det = a * d - b * c || 1e-9;
  return [(d * dx - b * dy) / det, (-c * dx + a * dy) / det];
}
function directDown(p, e) {
  const tol = (7 * dpr()) / view.s;
  const L = sel && layer();
  if (L && L.type === "stroke" && !L.locked) {
    const P = stagePoints(L);
    let best = -1, bd = tol;
    P.forEach((q, i) => {
      const d = Math.hypot(q[0] - p[0], q[1] - p[1]);
      if (d < bd) (bd = d), (best = i);
    });
    if (best < 0 && e.altKey) {
      // Alt+click on the line: add a point there
      let seg = -1, u = 0, sd = tol;
      for (let i = 1; i < P.length; i++) {
        const [ax, ay] = P[i - 1], [bx, by] = P[i], lx = bx - ax, ly = by - ay, l2 = lx * lx + ly * ly || 1e-9;
        const k = clamp(((p[0] - ax) * lx + (p[1] - ay) * ly) / l2, 0, 1), d = Math.hypot(ax + k * lx - p[0], ay + k * ly - p[1]);
        if (d < sd) (sd = d), (seg = i), (u = k);
      }
      if (seg > 0)
        return edit(() => {
          const a = L.points[seg - 1], b = L.points[seg];
          L.points.splice(seg, 0, [a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u, a[2], null]);
          pointSel = { id: L.id, i: seg };
        });
    }
    if (best >= 0) {
      checkpoint();
      pointSel = { id: L.id, i: best };
      const W = S.width / 100, H = S.height / 100, c0 = L.points[best];
      // closed shapes repeat their first point at the end: keep the two together
      const twin = L.closed && (best === 0 || best === L.points.length - 1) ? (best === 0 ? L.points.length - 1 : 0) : -1;
      const R = (+$("d-warp").value / 100) * S.width;
      const weights = L.points.map((q, j) => {
        if (j === best || j === twin) return 1;
        if (R <= 0) return 0;
        const d = Math.hypot((q[0] - c0[0]) * W, (q[1] - c0[1]) * H) / R;
        return d < 1 ? (1 - d * d) ** 2 : 0;
      });
      pointDrag = { id: L.id, i: best, p0: p, orig: L.points.map((q) => [...q]), weights };
      return draw();
    }
  }
  // otherwise: pick the stroke layer under the pointer
  const hit = [...S.layers].reverse().find((M) => {
    if (M.visible === false || M.locked || M.type !== "stroke") return false;
    const b = bbox(M, T);
    return b && p[0] >= b[0] - tol && p[0] <= b[2] + tol && p[1] >= b[1] - tol && p[1] <= b[3] + tol;
  });
  pointSel = null;
  select(hit ? hit.id : null);
  refreshAll();
}
function directMove(q, e) {
  const L = layer(pointDrag.id);
  let [dx, dy] = [q[0] - pointDrag.p0[0], q[1] - pointDrag.p0[1]];
  if (e.shiftKey) (Math.abs(dx) > Math.abs(dy) ? (dy = 0) : (dx = 0));
  const [lx, ly] = localDelta(L, pointDrag.i, dx, dy);
  L.points = pointDrag.orig.map((p0, j) => {
    const w = pointDrag.weights[j];
    return w ? [+(p0[0] + lx * w).toFixed(3), +(p0[1] + ly * w).toFixed(3), p0[2], p0[3]] : p0;
  });
  dirty = true;
  draw();
}
function deleteSelectedPoint() {
  const L = pointSel && layer(pointSel.id);
  if (!L || !L.points || pointSel.i >= L.points.length) return (pointSel = null), false;
  const min = L.closed ? 4 : 2; // a line keeps 2 points, a closed shape 3 (+ its closing point)
  if (L.points.length <= min) return toast("That's the fewest points this can have."), false;
  edit(() => {
    const i = pointSel.i, last = L.points.length - 1;
    if (L.closed && (i === 0 || i === last)) {
      // the shape's start/end point: drop both copies and close on the next one
      L.points.splice(last, 1);
      L.points.shift();
      L.points.push([...L.points[0]]);
    } else L.points.splice(i, 1);
    pointSel = null;
  });
  return true;
}
// what these tools draw over the canvas while you work (called from draw(), in scene coordinates)
function drawToolOverlay() {
  const u = dpr() / view.s;
  ctx.save();
  if (shapeDrag || lineDraft) {
    ctx.strokeStyle = $("p-color").value;
    ctx.lineWidth = Math.max(1, (+$("p-width").value / 100) * S.width);
    ctx.lineJoin = ctx.lineCap = "round";
    const hov = hoverPt && (snapTarget(hoverPt)?.pt || (lineDraft?.e?.shiftKey ? snap45(lineDraft.pts[0], hoverPt) : hoverPt));
    const pts = shapeDrag ? shapePts($("s-kind").value, shapeDrag.a, shapeDrag.b, shapeDrag.e) : [lineDraft.pts[0], hov].filter(Boolean);
    ctx.globalAlpha = 0.85;
    ctx.beginPath();
    pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
    ctx.stroke();
    if (lineDraft) {
      ctx.fillStyle = "#fff";
      for (const [x, y] of lineDraft.pts) ctx.fillRect(x - 3 * u, y - 3 * u, 6 * u, 6 * u);
    }
  }
  if (tool === "line" && hoverPt) {
    const sn = snapTarget(hoverPt);
    if (sn) {
      ctx.globalAlpha = 1;
      ctx.strokeStyle = "#5bd690";
      ctx.fillStyle = "rgba(90,163,245,0.35)";
      ctx.lineWidth = 2 * u;
      ctx.beginPath();
      ctx.arc(sn.pt[0], sn.pt[1], 7 * u, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
    }
  }
  const L = tool === "direct" && sel && layer();
  if (pointSel && (!layer(pointSel.id) || pointSel.i >= layer(pointSel.id).points.length)) pointSel = null;
  if (L && L.type === "stroke") {
    const P = stagePoints(L);
    ctx.globalAlpha = 1;
    ctx.strokeStyle = "#5bd690";
    ctx.lineWidth = u;
    ctx.beginPath();
    P.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
    ctx.stroke();
    const many = P.length > 40, r = many ? 2 * u : 3.5 * u;
    P.forEach(([x, y], i) => {
      const on = pointSel && pointSel.id === L.id && pointSel.i === i;
      ctx.fillStyle = on ? "#5bd690" : "#fff";
      ctx.fillRect(x - r, y - r, 2 * r, 2 * r);
      if (!many || on) ctx.strokeRect(x - r, y - r, 2 * r, 2 * r);
    });
  }
  const ring = tool === "direct" ? +$("d-warp").value : tool === "liquify" ? +$("q-size").value : 0;
  if (hoverPt && ring > 0) {
    ctx.strokeStyle = "rgba(255,255,255,0.5)";
    ctx.lineWidth = u;
    ctx.setLineDash([4 * u, 4 * u]);
    ctx.beginPath();
    ctx.arc(hoverPt[0], hoverPt[1], (ring / 100) * S.width, 0, Math.PI * 2);
    ctx.stroke();
  }
  ctx.restore();
}

// ---- the pointer shows what the tool does: arrow, pen nib, crosshair, I-beam; resize arrows only over the rulers
// and the transform box's handles; a hand while panning.
const svgCursor = (svg, x, y, fallback) =>
  `url("data:image/svg+xml,${encodeURIComponent(`<svg xmlns='http://www.w3.org/2000/svg' width='24' height='24' viewBox='0 0 24 24'>${svg}</svg>`)}") ${x} ${y}, ${fallback}`;
const CURSORS = {
  pen: svgCursor("<path d='M3 21l1.3-4.8L15.8 4.7a2.2 2.2 0 0 1 3.1 3.1L7.4 19.3z' fill='white' stroke='black' stroke-width='1.3' stroke-linejoin='round'/><path d='M3 21l1.3-4.8 3.1 3.1z' fill='black'/>", 3, 21, "crosshair"),
  direct: svgCursor("<path d='M5 2.5 18 11.5l-5.8 1.4 3.3 6.4-2.6 1.3-3.3-6.4L5 18.5z' fill='white' stroke='black' stroke-width='1.3' stroke-linejoin='round'/>", 5, 3, "default"),
};
function cursorFor(e) {
  if (spaceHeld) return pan ? "grabbing" : "grab";
  const [cx, cy] = canvasPt(e);
  if (showRulers && (cx < RULER() || cy < RULER())) return cy < RULER() ? "row-resize" : "col-resize";
  if ((e.ctrlKey || e.metaKey) && ["pen", "shape", "line", "text"].includes(tool)) return layerAt(toScene(e)) ? "move" : "default";
  if (tool === "select") {
    const hd = !recArmed && handleAt(toScene(e), e);
    return { rot: "alias", scale: "nwse-resize", sx: "ew-resize", sy: "ns-resize", kx: "col-resize", ky: "row-resize" }[hd] || "default";
  }
  if (tool === "direct") return CURSORS.direct;
  if (tool === "pen") return e.pointerType === "pen" ? penRingCursor(e) : CURSORS.pen; // a tablet pen: the brush's size
  if (tool === "text") return "text";
  return "crosshair"; // shape, line, track
}
