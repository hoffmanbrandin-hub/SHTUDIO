// ------------------------------------------------------------------ old area tracks (retired)
// The old "lock-on" area box (a box that only follows position / turn / size) was replaced by the Track tool (M):
// Surface trackers (4 corners, perspective) and point trackers. Old scenes may still hold area tracks: layers
// pinned to them keep following, they show as timeline rows, and you can select one there and delete it.
const isOldArea = (k) => !!(k && k.mode !== "surface" && !k.points && !k.owner);
function trackBoxNow(k, t) {
  // the box's four corners where the tracked area is at time t
  const [x0, y0, x1, y1] = k.box;
  const M = trackMat(k, t, fps(), S.width, S.height);
  return [
    [x0, y0],
    [x1, y0],
    [x1, y1],
    [x0, y1],
  ].map(([x, y]) => apply(M, (x / 100) * S.width, (y / 100) * S.height));
}
// After Effects' motion path: where the layer's centre travels, a dot per frame, a square at each keyframe.
// the keyframe squares of a layer's motion path: [{t, x, y}] in scene pixels
function pathKeys(L) {
  const ts = [...((L.keys || {}).x || []), ...((L.keys || {}).y || [])].map((k) => k[0]);
  if (new Set(ts).size < 2) return [];
  const b = localBox(L);
  const a = b ? [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2] : L.anchor || [50, 50]; // the drawing's centre
  return [...new Set(ts)].map((t) => {
    const [x, y] = apply(layerCam(L, t), ...tf(L, keyState(L, t))(a[0], a[1]));
    return { t, x, y };
  });
}
function drawMotionPath(L) {
  const kx = (L.keys || {}).x || [], ky = (L.keys || {}).y || [];
  const ts = [...kx, ...ky].map((k) => k[0]);
  if (ts.length < 2) return;
  const t0 = Math.min(...ts), t1 = Math.max(...ts);
  if (t1 - t0 < 1e-6) return;
  const b = localBox(L);
  const a = b ? [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2] : L.anchor || [50, 50];
  const at = (t) => apply(layerCam(L, t), ...tf(L, keyState(L, t))(a[0], a[1]));
  const u = dpr() / view.s;
  const pts = [];
  for (let t = t0; t <= t1 + 1e-6; t += 1 / fps()) pts.push(at(t));
  ctx.save();
  ctx.strokeStyle = "rgba(91,214,144,0.55)"; // the motion path: green, like the selection
  ctx.lineWidth = 1 * u;
  ctx.beginPath();
  pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
  ctx.stroke();
  ctx.fillStyle = "#a6ecc3";
  for (const [x, y] of pts) ctx.fillRect(x - 1.2 * u, y - 1.2 * u, 2.4 * u, 2.4 * u);
  ctx.strokeStyle = "#5bd690";
  ctx.fillStyle = "#1b1c1b";
  for (const t of new Set(ts)) {
    const [x, y] = at(t);
    ctx.fillRect(x - 3.5 * u, y - 3.5 * u, 7 * u, 7 * u);
    ctx.strokeRect(x - 3.5 * u, y - 3.5 * u, 7 * u, 7 * u);
  }
  ctx.restore();
}
// only the selected old area track is outlined (Surface / point trackers draw themselves in the Track tool)
let drawnTrackBoxes = []; // (for tests: which tracks were outlined in the last draw)
function drawTracks() {
  drawnTrackBoxes = [];
  if (playing) return;
  const u = dpr() / view.s;
  for (const k of S.tracks || []) {
    if (!isOldArea(k) || k.id !== selTrack) continue;
    drawnTrackBoxes.push(k.id);
    const q = trackBoxNow(k, T);
    ctx.strokeStyle = "#ff9f43";
    ctx.lineWidth = 2 * u;
    ctx.setLineDash(k.motion ? [] : [7 * u, 5 * u]);
    ctx.beginPath();
    q.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
    ctx.closePath();
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = "#ff9f43";
    ctx.font = `${12 * u}px system-ui`;
    ctx.fillText(`⌖ ${k.name} (old area tracker)`, q[0][0] + 3 * u, q[0][1] - 5 * u);
  }
}
// delete the selected old area track (its layers stay where they are now)
function deleteOldArea(k) {
  const pinned = S.layers.filter((L) => followOf(L) === k.id).length;
  if (pinned && !confirm(`${pinned} layer(s) follow ${k.name}. Delete it? They'll stay where they are now.`)) return;
  edit(() => {
    S.layers.filter((L) => followOf(L) === k.id).forEach((L) => repin(L, null));
    S.tracks = S.tracks.filter((x) => x.id !== k.id);
    selTrack = null;
  });
}
function renderTrackPanel(el, k) {
  const pinned = S.layers.filter((L) => followOf(L) === k.id).length;
  el.innerHTML = `<h3>⌖ Old area tracker</h3>
    <p class="hint">Retired: new trackers are made with the <b>Track tool (M)</b> (Surface = walls, in perspective). This one keeps working for the layers pinned to it, or delete it (Delete key).</p>
    ${row("Name", `<input type="text" id="tk-name" value="${esc(k.name)}">`)}
    <p class="hint">${k.motion ? `Follows ${k.motion.x_pct.length} frames from ${k.start.toFixed(2)} s.` : "Never tracked: nothing follows it."}</p>
    <h3>Pinned</h3>
    <p class="hint">${pinned} layer${pinned === 1 ? "" : "s"} follow this area. Pin more with a layer's <b>Follows</b> setting, or draw with the pen bar's <b>Stick to</b> set to this track.</p>
    <h3></h3><button id="tk-del">${ICON.trash}Delete track</button>`;
  const on = (id, ev, fn) => $(id) && $(id).addEventListener(ev, fn);
  on("tk-name", "change", () => edit(() => (k.name = $("tk-name").value || k.name)));
  on("tk-del", "click", () => deleteOldArea(k));
}
function refreshPenFollow(pick) {
  const cur = pick ?? $("p-follow").value;
  $("p-follow").innerHTML = followOptions(cur);
}

// ------------------------------------------------------------------ selection
// select(id): just that layer. select(id, true): add it, or take it out if it was already selected.
// One colour per group, for the stripe on its rows in the timeline.
function groupColor(g) {
  let h = 0;
  for (const ch of g) h = (h * 31 + ch.charCodeAt(0)) % 360;
  return `hsl(${h} 70% 60%)`;
}
// A layer's whole group (or just itself): clicking one member of a group picks up all of it.
function groupIds(id) {
  const L = id && layer(id);
  if (!L) return [];
  return L.group ? S.layers.filter((l) => l.group === L.group).map((l) => l.id) : [id];
}
let selAudio = false; // the song row is selected (moves in time together with the selected layers)
function select(id, add = false) {
  if (id) selTrack = null;
  if (!add) selFreeze = null; // (a clicked freeze frame stops being the Delete target)
  if (!add) selAudio = false;
  const ids = groupIds(id);
  if (!add) sels = new Set(ids);
  else if (id) {
    const on = sels.has(id);
    ids.forEach((i) => (on ? sels.delete(i) : sels.add(i)));
  }
  sel = id && sels.has(id) ? id : [...sels].at(-1) || null;
}
// Ctrl+G: the selected layers become one group (move / scale / rotate / stretch / skew together).
function groupSel() {
  if (sels.size < 2) return toast("Select two or more layers to group (Ctrl/Shift+click, or drag a box).");
  const id = "g" + Math.random().toString(36).slice(2, 8);
  edit(() => selectedLayers().forEach((L) => (L.group = id)));
  toast(`Grouped ${sels.size} layers · Ctrl+Shift+G ungroups`);
}
// Layer ▸ Combine into one row: the selected layers become a group that takes one row on the timeline (its layers are all
// still there: the arrow on the row opens it). Hundreds of strokes then handle like one layer.
function combineSel() {
  const Ls = selectedLayers();
  if (Ls.length < 2) return toast("Select two or more layers to combine (Ctrl/Shift+click, or drag a box).");
  const g = "g" + newId().slice(0, 8), n = Object.keys(S.folds || {}).length + 1;
  edit(() => {
    const at = S.layers.indexOf(Ls.at(-1)), on = new Set(Ls);
    S.layers = [...S.layers.slice(0, at).filter((L) => !on.has(L)), ...Ls, ...S.layers.slice(at + 1)]; // (together, where the top one was)
    Ls.forEach((L) => (L.group = g));
    (S.folds ||= {})[g] = `Drawing ${n}`;
  });
  toast(`Combined ${Ls.length} layers into one row. The ▸ on the row opens it; double-click its name to rename it.`, 5000);
}
const foldOf = (L) => (L.group && S.folds?.[L.group]) || null; // the row's name when L's group is folded
const foldGroup = (g, on) => edit(() => (on ? ((S.folds ||= {})[g] = `Group of ${S.layers.filter((L) => L.group === g).length}`) : delete S.folds[g]));
function ungroupSel() {
  if (!selectedLayers().some((L) => L.group)) return;
  edit(() => selectedLayers().forEach((L) => (S.folds && delete S.folds[L.group], delete L.group)));
  toast("Ungrouped");
}
const selectedLayers = () => S.layers.filter((l) => sels.has(l.id));
const additive = (e) => e.ctrlKey || e.metaKey || e.shiftKey;
// Move a layer in time: its draw-on, every keyframe and measured stroke timing, together.
function shiftTime(L, d) {
  if (L.draw) {
    L.draw.start = snap(L.draw.start + d);
    L.draw.end = snap(L.draw.end + d);
  }
  for (const ks of Object.values(L.keys || {})) for (const k of ks) k[0] = snap(k[0] + d);
  if (L.points) for (const q of L.points) if (q[3] !== null && q[3] !== undefined) q[3] = +(q[3] + d).toFixed(4);
  if (L.out != null) L.out = snap(L.out + d); // its end moves with it
  if (L.in != null) L.in = snap(L.in + d); // (and its trimmed start)
  for (const f of L.frames || []) f.t = snap(f.t + d); // flipbook frames
}
// Every time in a layer through fn (freeze frames: animation after a freeze moves with the footage).
function mapTimes(L, fn) {
  const f = (v) => snap(fn(v));
  if (L.draw) (L.draw.start = f(L.draw.start)), (L.draw.end = f(L.draw.end));
  for (const ks of Object.values(L.keys || {})) for (const k of ks) k[0] = f(k[0]);
  if (L.points) for (const q of L.points) if (q[3] !== null && q[3] !== undefined) q[3] = +fn(q[3]).toFixed(4);
  if (L.out != null) L.out = f(L.out);
  if (L.in != null) L.in = f(L.in);
  for (const fr of L.frames || []) fr.t = f(fr.t);
  if (L.follow_ref != null) L.follow_ref = f(L.follow_ref);
}
// the last moment a layer changes (its draw-on finishing, its last keyframe, its last measured point)
function endOf(L) {
  const ts = [
    ...(L.draw ? [L.draw.end, L.draw.start] : []),
    ...Object.values(L.keys || {}).flatMap((ks) => ks.map((k) => k[0])),
    ...(L.draw?.mode === "measured" ? (L.points || []).map((q) => q[3] ?? 0) : []),
  ];
  return ts.length ? Math.max(...ts) : 0;
}
// the earliest moment a layer does anything (its draw-on, or its first keyframe)
function startOf(L) {
  const ts = [...(L.draw ? [L.draw.start] : []), ...Object.values(L.keys || {}).flatMap((ks) => ks.map((k) => k[0]))];
  return ts.length ? Math.min(...ts) : 0;
}
