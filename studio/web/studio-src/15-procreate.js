// ------------------------------------------------------------------ Procreate-style drawing helpers
// StreamLine, ColorDrop, Liquify, Animation Assist (flipbook layers), plus the Camera menu's moves.

// ---- StreamLine: the drawn line trails the pen like a string being pulled, so small shakes are smoothed out.
function streamPt(q) {
  const s = +$("p-stream").value / 100;
  if (!livePen) return q;
  livePen.raw = q;
  if (s <= 0) return q;
  const last = livePen.sm || livePen.pts.at(-1);
  const k = 1 - s * 0.88;
  livePen.sm = [last[0] + (q[0] - last[0]) * k, last[1] + (q[1] - last[1]) * k];
  return livePen.sm;
}
$("p-stream").oninput = () => ($("p-sv").textContent = $("p-stream").value + "%");
$("o-camfx").onchange = draw;

// ---- ColorDrop: drag the swatch onto a shape (fills it) or a line / text / flipbook (recolours it).
const paintSwatch = () => ($("p-swatch").style.background = $("p-color").value);
$("p-color").addEventListener("input", paintSwatch);
paintSwatch();
$("p-swatch").addEventListener("dragstart", (e) => {
  e.dataTransfer.setData("text/x-vg-color", $("p-color").value);
  e.dataTransfer.effectAllowed = "copy";
});
for (const ev of ["dragover", "drop"])
  cv.addEventListener(ev, (e) => {
    if (!S || !e.dataTransfer?.types?.includes("text/x-vg-color")) return;
    e.preventDefault();
    hoverPt = toScene(e);
    if (ev === "dragover") return draw();
    const colour = e.dataTransfer.getData("text/x-vg-color");
    const L = layerAt(hoverPt, { insideClosed: true }); // dropping inside an empty shape fills it
    if (!L) return toast("Drop the colour on a shape, line or text.");
    if (L.type === "image") return toast("ColorDrop works on drawings and text (not pictures).");
    edit(() => {
      if (L.type === "flip") for (const s of flipFrameAt(L, T)?.strokes || []) s.color = colour;
      else if (L.type === "stroke" && L.closed) L.fill = colour;
      else L.color = colour;
      select(L.id);
    });
  });

// ---- Liquify (Shift+W): brush over lines and shapes to push, twirl, pinch, expand or smooth them. Works on the
// selected layers, or on any line under the brush when nothing is selected. Holding still keeps twirling / pinching.
let liq = null;
function liquifyDown(p) {
  checkpoint();
  liq = { last: p, at: p, dense: new Set(), timer: setInterval(() => liq && liq.still && liquifyStep(liq.at, [0, 0]), 33) };
  liquifyStep(p, [0, 0]);
}
function liquifyMove(p) {
  const d = [p[0] - liq.last[0], p[1] - liq.last[1]];
  liq.last = liq.at = p;
  liq.still = Math.hypot(...d) < 0.5;
  liquifyStep(p, d);
}
function liquifyUp() {
  clearInterval(liq.timer);
  liq = null;
  dropEmptyCheckpoint();
  refreshAll();
}
function liquifyStep(p, dp) {
  const mode = $("q-mode").value, R = (+$("q-size").value / 100) * S.width, str = +$("q-str").value / 100;
  if (mode !== "push") liq.still = true; // twirl / pinch / expand / smooth keep working while held still
  const pool = sels.size ? selectedLayers() : S.layers;
  for (const L of pool) {
    if (L.type !== "stroke" || L.matte || L.locked || L.visible === false || !(L.points || []).length) continue;
    const b = bbox(L, T);
    if (!b || p[0] < b[0] - R || p[0] > b[2] + R || p[1] < b[1] - R || p[1] > b[3] + R) continue;
    if (!liq.dense.has(L.id)) densify(L, R / 6), liq.dense.add(L.id);
    const P = stagePoints(L), n = P.length;
    const moved = P.map((q, i) => {
      const d = Math.hypot(q[0] - p[0], q[1] - p[1]) / R;
      if (d >= 1) return null;
      const w = (1 - d * d) ** 2 * str;
      let [x, y] = q;
      if (mode === "push") (x += dp[0] * w), (y += dp[1] * w);
      else if (mode === "twirl-r" || mode === "twirl-l") {
        const a = (mode === "twirl-r" ? 1 : -1) * 0.09 * w, c = Math.cos(a), s = Math.sin(a), rx = x - p[0], ry = y - p[1];
        (x = p[0] + rx * c - ry * s), (y = p[1] + rx * s + ry * c);
      } else if (mode === "pinch" || mode === "expand") {
        const f = (mode === "pinch" ? -1 : 1) * 0.06 * w;
        (x += (x - p[0]) * f), (y += (y - p[1]) * f);
      } else if (mode === "smooth" && i > 0 && i < n - 1) {
        (x += ((P[i - 1][0] + P[i + 1][0]) / 2 - x) * w * 0.6), (y += ((P[i - 1][1] + P[i + 1][1]) / 2 - y) * w * 0.6);
      }
      return [x, y];
    });
    moved.forEach((m, i) => {
      if (!m) return;
      const [lx, ly] = sceneToLocal(L, T, m[0], m[1]);
      L.points[i] = [+lx.toFixed(3), +ly.toFixed(3), L.points[i][2], L.points[i][3]];
    });
    if (L.closed) L.points[n - 1] = [...L.points[0]];
  }
  dirty = true;
  draw();
}
// more points on long straight runs (a 2-point line can't bend), in the layer's own coordinates
function densify(L, maxPx) {
  const P = stagePoints(L), out = [L.points[0]];
  for (let i = 1; i < L.points.length; i++) {
    const a = L.points[i - 1], b = L.points[i], k = Math.ceil(Math.hypot(P[i][0] - P[i - 1][0], P[i][1] - P[i - 1][1]) / Math.max(1, maxPx));
    for (let j = 1; j < k; j++) out.push([a[0] + ((b[0] - a[0]) * j) / k, a[1] + ((b[1] - a[1]) * j) / k, a[2], null]);
    out.push(b);
  }
  if (out.length > L.points.length) (L.points = out), L.draw?.mode === "measured" && (L.draw.mode = "draw");
}

// ---- Animation Assist: the pen draws into a flipbook layer, one drawing per frame. Each frame holds for `Hold`
// video frames; , and . step to the previous / next frame slot; onion skin shows the frame before (red) and
// after (green). Duplicate frame copies the previous drawing so you only change what moves.
const assistOn = () => $("p-assist").checked && PEN_TOOLS.has(tool);
const holdFrames = () => clamp(Math.round(+$("p-hold").value || 2), 1, 12);
let assistId = null; // the flipbook being drawn into
function flipTarget(create = false) {
  const L = sel && layer();
  if (L && L.type === "flip") return (assistId = L.id), L;
  const A = assistId && layer(assistId);
  if (A && A.type === "flip") return A;
  if (!create) return null;
  const n = S.layers.filter((M) => M.type === "flip").length + 1;
  const F = { id: newId(), name: `flipbook ${n}`, type: "flip", visible: true, follow_camera: false, keys: {}, rest: {},
    anchor: [50, 50], frames: [], hold: holdFrames(), loop: $("p-loop").checked, draw: { start: snap(T), end: snap(T), ease: "linear", mode: "fade" } };
  S.layers.push(F);
  assistId = F.id;
  return F;
}
function flipFrameHere(L, make) {
  const t = snap(T);
  let f = L.frames.find((g) => near(g.t, t));
  if (!f && make) {
    f = { t, strokes: [] };
    L.frames.push(f);
    L.frames.sort((a, b) => a.t - b.t);
  }
  return f;
}
function syncFlipTiming(L) {
  if (!L.frames.length) return;
  L.draw = { start: L.frames[0].t, end: L.frames[0].t, ease: "linear", mode: "fade" };
}
function addFlipStroke(pen, extra) {
  edit(() => {
    const L = flipTarget(true);
    const f = flipFrameHere(L, true);
    f.strokes.push({
      points: pen.pts.map(([x, y, pr]) => {
        const [a, b] = sceneToLocal(L, T, x, y);
        return [+a.toFixed(3), +b.toFixed(3), pen.pressure ? +pr.toFixed(3) : null, null];
      }),
      color: $("p-color").value, width_pct: +$("p-width").value,
      ...(extra.crisp ? { crisp: true } : {}), ...(extra.closed ? { closed: true } : {}), ...(extra.fill ? { fill: extra.fill } : {}),
      ...($("p-dash").value !== "solid" ? { dash: $("p-dash").value } : {}),
    });
    syncFlipTiming(L);
    select(L.id);
  });
}
function stepFlip(dir) {
  stop();
  seek(T + (dir * holdFrames()) / fps());
}
$("p-prevf").onclick = () => stepFlip(-1);
$("p-nextf").onclick = () => stepFlip(1);
$("p-dupf").onclick = () => {
  const L = flipTarget();
  if (!L) return toast("Draw a first frame, step forward ( . ), then duplicate.");
  const prev = [...L.frames].reverse().find((f) => f.t < snap(T) - 1e-9);
  if (!prev) return toast("No earlier frame to copy.");
  edit(() => {
    const f = flipFrameHere(L, true);
    f.strokes.push(...JSON.parse(JSON.stringify(prev.strokes)));
    syncFlipTiming(L);
  });
};
$("p-assist").checked = false; // always starts off (browsers can restore a tick box on reload)
$("p-assist").onchange = () => {
  $("assistbar").hidden = !$("p-assist").checked;
  if (!$("p-assist").checked) assistId = null; // the next time it's turned on, a new flipbook starts
  if ($("p-assist").checked) toast("Animation Assist: draw a frame, press . for the next one (onion skin shows the last), Space plays it.", 6000);
  draw();
};
$("p-hold").onchange = () => {
  const L = flipTarget();
  if (L) edit(() => (L.hold = holdFrames()));
};
$("p-loop").onchange = () => {
  const L = flipTarget();
  if (L) edit(() => (L.loop = $("p-loop").checked));
};
// onion skin + the frame counter (called from draw() while editing)
function drawAssistOverlay() {
  const on = $("p-assist").checked;
  $("assistbar").hidden = !on;
  document.body.classList.toggle("assist", on); // draw-on timing doesn't apply to flipbook drawings: hidden
  // (the tool name in the option bar also says "Animation Assist" in orange, so it's never on by surprise)
  if (!on) return;
  const L = flipTarget();
  const F = L ? L.frames : [];
  const cur = L ? F.findIndex((f) => near(f.t, snap(T))) : -1;
  $("p-fr").textContent = L ? (cur >= 0 ? `frame ${cur + 1} of ${F.length}` : `new frame (${F.length} so far)`) : "draw frame 1";
  if (!L || playing || !assistOn()) return;
  const before = [...F].reverse().find((f) => f.t < snap(T) - 1e-9), after = F.find((f) => f.t > snap(T) + 1e-9);
  ghostA = 0.3;
  if (before) drawFlipLayer(L, T, before, "#ff5a5a");
  if (after) drawFlipLayer(L, T, after, "#3ed98e");
  ghostA = 1;
}

// ---- Camera menu: moves of the whole shot, added at the playhead (keyframes in S.cam_fx: x/y in % of the frame,
// scale, rot in degrees). They show while playing and in every render/export.
const CAM_PROPS = ["x", "y", "scale", "rot"];
function camKeys(list) {
  // list: [[dt, {prop: value}, ease]] relative to the playhead; replaces camera keys inside that span
  const t0 = snap(T), t1 = t0 + Math.max(...list.map((k) => k[0]));
  edit(() => {
    const K = (S.cam_fx ||= {});
    for (const p of CAM_PROPS) {
      const touched = list.some((k) => p in k[1]);
      if (!touched) continue;
      const ks = (K[p] || []).filter((k) => k[0] < t0 - 1e-6 || k[0] > t1 + 1e-6);
      for (const [dt, v, e] of list) if (p in v) ks.push([snap(t0 + dt), +v[p].toFixed(4), e || "inout"]);
      K[p] = ks.sort((a, b) => a[0] - b[0]);
    }
  });
  toast("Camera move added at the playhead: press Space to see it.");
}
const CAM_PRESETS = {
  "Impact shake": () => {
    const out = [[0, { x: 0, y: 0, rot: 0 }, "linear"]];
    const n = 10;
    for (let i = 1; i <= n; i++) {
      const a = 2.2 * (1 - i / n) ** 1.6, sgn = i % 2 ? 1 : -1;
      out.push([i * 0.04, { x: sgn * a * (0.6 + 0.4 * Math.sin(i * 2.3)), y: -sgn * a * 0.7 * Math.cos(i * 1.7), rot: sgn * a * 0.5 }, "linear"]);
    }
    out.push([n * 0.04 + 0.04, { x: 0, y: 0, rot: 0 }, "out"]);
    return out;
  },
  "Zoom punch": () => [[0, { scale: 1 }, "linear"], [0.12, { scale: 1.18 }, "out"], [0.6, { scale: 1 }, "out"]],
  "Slow push in": () => [[0, { scale: 1 }, "inout"], [3, { scale: 1.12 }, "inout"]],
  "Slow pull out": () => [[0, { scale: 1.12 }, "inout"], [3, { scale: 1 }, "inout"]],
  // the shot flies off one side and the (same) shot flies back in from the other: a fast, punchy transition
  "Whip pan left": () => [[0, { x: 0 }, "linear"], [0.15, { x: -110 }, "in"], [0.16, { x: 110 }, "hold"], [0.34, { x: 0 }, "out"]],
  "Whip pan right": () => [[0, { x: 0 }, "linear"], [0.15, { x: 110 }, "in"], [0.16, { x: -110 }, "hold"], [0.34, { x: 0 }, "out"]],
  "Handheld drift": () => Array.from({ length: 9 }, (_, i) => [i * 0.5, i === 0 || i === 8 ? { x: 0, y: 0, rot: 0, scale: 1.03 } : { x: Math.sin(i * 1.9) * 0.6, y: Math.cos(i * 1.3) * 0.5, rot: Math.sin(i * 0.9) * 0.4, scale: 1.03 }, "inout"]),
  "Dutch tilt": () => [[0, { rot: 0, scale: 1 }, "inout"], [0.6, { rot: -6, scale: 1.08 }, "inout"]],
  "Straighten (undo tilt)": () => [[0, { rot: -6, scale: 1.08 }, "inout"], [0.6, { rot: 0, scale: 1 }, "inout"]],
};
function addCamPreset(name) {
  camKeys(CAM_PRESETS[name]());
}
function clearCamFx() {
  if (!S.cam_fx) return;
  edit(() => delete S.cam_fx);
  toast("Camera moves cleared");
}

// ---- Clipping mask toggle (Layer menu, Ctrl+Alt+G, or Properties ▸ Mask)
function toggleClip() {
  const Ls = selectedLayers();
  if (!Ls.length) return toast("Select the layer to clip first (it shows only inside the layer below it).");
  if (Ls.some((L) => S.layers.indexOf(L) === 0)) return toast("The bottom layer has nothing below it to clip to.");
  const on = !Ls.every((L) => L.clip);
  edit(() => Ls.forEach((L) => (on ? (L.clip = { feather_pct: 0, invert: false }) : delete L.clip)));
  toast(on ? "Clipped: shows only inside the layer below. Hide that layer (eye) to use it purely as a mask." : "Clipping off");
}

// ---- Parenting: the child keeps its look right now and from then on moves / turns / scales with the parent.
function isDescendant(M, L) {
  // is M (a candidate parent) L itself or parented (at any depth) to L? (that would make a loop)
  for (let k = 0, P = M; P && k < 10; k++, P = P.parent && layer(P.parent)) if (P.id === L.id) return true;
  return false;
}
function setParent(L, pid) {
  const before = worldMat(L, T);
  if (!pid) {
    delete L.parent;
    delete L.parent_m;
  } else {
    const P = layer(pid);
    if (!P || isDescendant(P, L)) return;
    L.parent = pid;
    L.parent_m = worldMat(P, T);
  }
  // no jump: if the layer would now sit elsewhere (e.g. after unparenting), move it back to where it was
  const after = worldMat(L, T);
  const dx = before[2] - after[2], dy = before[5] - after[5];
  if (Math.hypot(dx, dy) > 0.5) moveByPixels(L, dx, dy);
}
// move a layer by (dx, dy) scene pixels as seen on screen, whatever it follows or is parented to
function moveByPixels(L, dx, dy) {
  const M = layerCam(L, T);
  if (M) [dx, dy] = apply(invert([M[0], M[1], 0, M[3], M[4], 0]), dx, dy);
  moveLayer(L, (dx / S.width) * 100, (dy / S.height) * 100);
}

// Layer ▸ Break flipbook into drawings: every stroke of every frame becomes its own ordinary pen layer, appearing
// at its frame's time and staying (for drawings made with Animation Assist left on by mistake).
function breakFlipbook() {
  const Fs = selectedLayers().filter((L) => L.type === "flip");
  if (!Fs.length) return toast("Select a flipbook layer first.");
  edit(() => {
    let n = S.layers.filter((L) => L.type === "stroke").length;
    for (const F of Fs) {
      const at = S.layers.indexOf(F), made = [];
      for (const f of F.frames)
        for (const s of f.strokes)
          made.push({
            id: newId(), name: `stroke ${++n}`, type: "stroke", visible: true,
            follow: F.follow || null, follow_camera: !!F.follow_camera, keys: JSON.parse(JSON.stringify(F.keys || {})),
            rest: { ...(F.rest || {}) }, anchor: [...F.anchor], ...(F.parent ? { parent: F.parent, parent_m: F.parent_m } : {}),
            points: s.points, color: s.color, width_pct: s.width_pct, dash: s.dash || "solid",
            ...(s.crisp ? { crisp: true } : {}), ...(s.closed ? { closed: true } : {}), ...(s.fill ? { fill: s.fill } : {}),
            draw: { start: f.t, end: f.t, ease: "linear", mode: "draw" },
          });
      S.layers.splice(at, 1, ...made);
      if (assistId === F.id) assistId = null;
    }
    sels = new Set();
    sel = null;
  });
  toast("Split into separate drawings");
}
