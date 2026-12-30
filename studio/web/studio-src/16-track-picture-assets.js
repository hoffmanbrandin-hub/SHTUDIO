// ------------------------------------------------------------------ anchor-point tracking, picture tools, assets

// ---- Track tool (M): trackers that layers can be pinned to.
//   Surface: 4 corners on something flat (a wall, window, sign, screen). Followed in full perspective (planar
//            tracking, vision.track_surface): pinned layers sit on it like they're painted there. Best for walls.
//   2 points: position, turn and size (vision.track_points). 1 point: position only.
// One tracker can carry any number of layers (select them all, then Track / Pin selected here). Make one tracker
// per surface: e.g. one for the bridge windows, another for the wall next to them.
// Fixing drift: go to the frame where it slipped, drag the corners back, "Re-track with this fix" (the tracker then
// passes exactly through your fix; you can add as many as needed).
const isTracker = (k) => !!(k && (k.mode === "surface" || k.points));
const trackerOf = (L) => {
  const k = L && followOf(L) && followOf(L) !== "camera" && trackById(followOf(L));
  return isTracker(k) ? k : null;
};
let trackPick = null; // {mode, pts: [[x, y] scene px], editing: tracker id | null, fixed: bool, drag, rect}
const NEED = { surface: 4, two: 2, one: 1 };
function startPointTrack(L) {
  if (!hasFootage()) return toast("Tracking needs footage behind the scene: open a project made from a video.");
  stop();
  const k = L ? trackerOf(L) : null;
  setTool("track");
  trackPick = { mode: k ? (k.mode === "surface" ? "surface" : k.points.length === 2 ? "two" : "one") : $("tp-mode").value, pts: [], editing: null, fixed: false };
  if (k) editTracker(k.id);
  syncTrackBar();
  draw();
}
function editTracker(id) {
  const k = trackById(id);
  trackPick.editing = id;
  trackPick.fixed = false;
  trackPick.mode = k.mode === "surface" ? "surface" : k.points.length === 2 ? "two" : "one";
  trackPick.pts = trackerPtsAt(k, T);
}
// a tracker's corners / points where they are at time t (scene px)
function trackerPtsAt(k, t) {
  if (k.mode === "surface") {
    if (!k.plane || !k.plane.length) return pxPts(k.corners);
    const H = planeHAt(k, t), cs = pxPts(k.corners);
    if (cs.some((p) => hW(H, p) <= 0)) return []; // (partly behind the camera: no outline there)
    return cs.map(([x, y]) => hApply(H, x, y));
  }
  const paths = trackPaths.get(k.id);
  const i = clamp(Math.round((footT(t) - k.start) * fps()), 0, 1e9);
  if (paths && paths.length && paths[0][i]) return paths.map((p) => [(p[i][0] / 100) * S.width, (p[i][1] / 100) * S.height]);
  if (!trackPaths.has(k.id) && k.motion) loadTrackPaths(k);
  return pxPts(k.points);
}
function syncTrackBar() {
  if (wins.get("tracking")?.isOpen()) renderTrackList(); // (the Tracking window's list marks the open tracker)
  const P = trackPick;
  const list = (S.tracks || []).filter(isTracker);
  $("tp-tracker").innerHTML = `<option value="">＋ New tracker</option>` + list.map((k) => `<option value="${k.id}" ${P && P.editing === k.id ? "selected" : ""}>${esc(k.name)} · ${layersOn(k).length} layer${layersOn(k).length === 1 ? "" : "s"}</option>`).join("");
  if (!P) return;
  $("tp-mode").value = P.mode;
  $("tp-mode").disabled = !!P.editing;
  $("tp-size-l").hidden = P.mode === "surface";
  const n = P.pts.length, need = NEED[P.mode];
  $("tp-go").disabled = n !== need && !(P.mode === "two" && n === 1);
  const dl = P.mode === "surface" && S.dolly;
  $("tp-go").textContent = dl ? (P.editing ? "🎥 Re-place here" : "🎥 Place on Dolly camera") : P.editing ? (P.fixed ? "⌖ Re-track with this fix" : "⌖ Re-track") : "⌖ Track";
  $("tp-attach").hidden = !P.editing;
  $("tp-draw").hidden = !P.editing || !trackById(P.editing)?.plane;
  $("tp-del").hidden = !P.editing;
  $("tp-src").hidden = P.mode !== "surface" || !video;
  $("tp-src").textContent = dl ? "🎥 Dolly camera · exact" : "👁 Picture only · may slip";
  $("tp-src").title = dl
    ? `Using the depth and camera from “${S.dolly.name || S.dolly.dir}”. Click to unlink.`
    : "No Dolly take is linked, so it follows what the picture looks like. Click to link the take (the folder with depth\\camera.json).";
  $("tp-src").classList.toggle("exact", !!dl);
  $("tp-hint").textContent = dl
    ? P.editing
      ? "On the Dolly camera: exact on every frame, nothing to fix. To move it, drag the corners on any frame and Re-place here. Delete key removes it."
      : n < 4 ? `Dolly take linked: drag a box over a flat surface (wall, floor, sign) or click its 4 corners: ${n}/4. It's placed with the game's own camera, no tracking.` : "Drag any corner to fit the surface, then 🎥 Place. Selected layers get pinned to it."
    : P.editing
    ? `Scrub to check it. Slipped somewhere? Go to that frame, drag the ${P.mode === "surface" ? "corners" : "points"} back, Re-track with this fix. Delete key removes this tracker.`
    : P.mode === "surface"
      ? n < 4 ? `Drag a box over something flat that moves with your drawing (or click its 4 corners): ${n}/4.${(S.tracks || []).some(isTracker) ? " Click a tracker to open it." : ""}` : "Drag any corner to fit the surface, then ⌖ Track. Selected layers get pinned to it."
      : n < need ? `Click ${need === 1 ? "1 point" : "2 points (far apart)"} on clear detail: ${n}/${need}.` : "Drag to adjust, then ⌖ Track. Selected layers get pinned to it.";
}
const layersOn = (k) => S.layers.filter((L) => followOf(L) === k.id);
function endTrackPick() {
  trackPick = null;
  if (tool === "track") setTool("select");
  draw();
}
$("tp-src").onclick = () => linkDolly();
$("tp-mode").onchange = () => {
  if (!trackPick) return;
  trackPick.mode = $("tp-mode").value;
  trackPick.pts = trackPick.pts.slice(0, NEED[trackPick.mode]);
  syncTrackBar();
  draw();
};
$("tp-tracker").onchange = () => {
  if (!trackPick) return;
  if ($("tp-tracker").value) editTracker($("tp-tracker").value);
  else Object.assign(trackPick, { editing: null, pts: [], fixed: false, mode: $("tp-mode").value });
  syncTrackBar();
  draw();
};
$("tp-cancel").onclick = endTrackPick;
$("tp-size").oninput = draw;
$("tp-go").onclick = () => runTracker();
// ✎ Draw on it: the pen (and shapes, lines, text) stick to this surface from now on, in its perspective
$("tp-draw").onclick = () => {
  const id = trackPick.editing;
  endTrackPick();
  setTool("pen");
  refreshPenFollow(id);
  toast(`✎ Drawing on ${esc(trackById(id).name)}: everything you draw now sticks to it. Set "Stick to" back to "nothing" to draw flat.`, 6000);
};
$("tp-attach").onclick = () => {
  const k = trackById(trackPick.editing), Ls = selectedLayers();
  if (!k) return endTrackPick(), toast("That tracker is gone (undone or deleted).");
  if (!Ls.length) return toast("Select the layers to pin first (Ctrl+click), then Pin selected here.");
  edit(() => Ls.forEach((L) => repin(L, k.id)));
  toast(`Pinned ${Ls.length} layer${Ls.length > 1 ? "s" : ""} to ${esc(k.name)} as they look now.`);
  syncTrackBar();
};
$("tp-del").onclick = () => deleteTracker(trackById(trackPick.editing));
// delete a tracker: its layers stop following it and stay where they are now (Ctrl+Z brings it back)
function deleteTracker(k) {
  if (!k) return;
  const n = layersOn(k).length;
  if (n && !confirm(`Delete ${k.name}? Its ${n} layer${n === 1 ? "" : "s"} stop following it and stay where they are now.`)) return;
  edit(() => {
    layersOn(k).forEach((L) => repin(L, null));
    S.tracks = S.tracks.filter((x) => x.id !== k.id);
  });
  trackPaths.delete(k.id);
  if (trackPick) Object.assign(trackPick, { editing: null, pts: [], fixed: false });
  if (trackPick) syncTrackBar();
  toast(`Deleted ${esc(k.name)} (Ctrl+Z to undo).`);
  draw();
}
// Layer ▸ Delete all trackers…: every tracker (and old area track) at once, layers stay where they are now
function deleteAllTrackers() {
  const ks = S.tracks || [];
  if (!ks.length) return toast("No trackers in this scene.");
  const n = S.layers.filter((L) => ks.some((k) => followOf(L) === k.id)).length;
  if (!confirm(`Delete all ${ks.length} tracker${ks.length === 1 ? "" : "s"}?${n ? ` ${n} pinned layer${n === 1 ? "" : "s"} stay where they are now.` : ""} (Ctrl+Z undoes it.)`)) return;
  edit(() => {
    S.layers.filter((L) => ks.some((k) => followOf(L) === k.id)).forEach((L) => repin(L, null));
    S.tracks = [];
    selTrack = null;
  });
  trackPaths.clear();
  if (trackPick) (Object.assign(trackPick, { editing: null, pts: [], fixed: false }), syncTrackBar());
  toast("All trackers deleted (Ctrl+Z to undo).");
}
// which tracker is under p (scene px): inside a surface's outline, or on a point tracker's point
function hitTracker(p, skip) {
  const r = (12 * dpr()) / view.s;
  let best = null, area = Infinity;
  for (const k of (S.tracks || []).filter(isTracker)) {
    if (k.id === skip) continue;
    const q = trackerPtsAt(k, T);
    if (k.mode === "surface") {
      if (!inPoly(p, q)) continue;
      const a = Math.abs(q.reduce((s, [x, y], i) => s + x * q[(i + 1) % 4][1] - q[(i + 1) % 4][0] * y, 0)) / 2;
      if (a < area) (best = k.id), (area = a); // the smallest one wins (trackers inside trackers)
    } else if (q.some(([x, y]) => Math.hypot(x - p[0], y - p[1]) <= r)) return k.id;
  }
  return best;
}
function inPoly([x, y], q) {
  let c = false;
  for (let i = 0, j = q.length - 1; i < q.length; j = i++)
    if (q[i][1] > y !== q[j][1] > y && x < ((q[j][0] - q[i][0]) * (y - q[i][1])) / (q[j][1] - q[i][1]) + q[i][0]) c = !c;
  return c;
}
function openTracker(id) {
  editTracker(id);
  syncTrackBar();
  draw();
}
function stopPointTrack(L) {
  edit(() => repin(L, null));
  toast("Unpinned: it stays put (on a surface it goes back flat where it was drawn).");
}
// ---- the canvas, in the Track tool
cv.addEventListener("contextmenu", (e) => {
  if (tool !== "track" || !trackPick) return;
  e.preventDefault();
  e.stopImmediatePropagation();
  trackPickDown(toScene(e), { button: 2 });
}, true);
function trackHit(p) {
  const r = (9 * dpr()) / view.s;
  return trackPick.pts.findIndex(([x, y]) => Math.hypot(x - p[0], y - p[1]) <= r);
}
function trackPickDown(p, e) {
  const P = trackPick;
  if (e && e.button === 2) {
    const i = trackHit(p);
    if (i >= 0 && !P.editing) P.pts.splice(i, 1);
    return syncTrackBar(), draw();
  }
  const i = trackHit(p);
  if (i >= 0) return void (P.drag = i);
  if (P.editing) {
    const h = hitTracker(p, P.editing); // clicked another tracker: open that one
    if (h) openTracker(h);
    return;
  }
  if (!P.pts.length && P.mode !== "surface") {
    const h = hitTracker(p);
    if (h) return openTracker(h);
  }
  if (P.mode === "surface" && P.pts.length === 0) return void (P.rect = { a: p, b: p });
  if (P.pts.length < NEED[P.mode]) P.pts.push(p);
  syncTrackBar();
  draw();
}
function trackPickMove(p) {
  const P = trackPick;
  if (P.drag != null) {
    P.pts[P.drag] = p;
    if (P.editing) P.fixed = true;
    syncTrackBar();
  } else if (P.rect) P.rect.b = p;
  draw();
}
function trackPickUp() {
  const P = trackPick;
  if (P.rect) {
    const { a, b } = P.rect;
    if (Math.abs(a[0] - b[0]) > 8 / view.s && Math.abs(a[1] - b[1]) > 8 / view.s)
      P.pts = [[Math.min(a[0], b[0]), Math.min(a[1], b[1])], [Math.max(a[0], b[0]), Math.min(a[1], b[1])], [Math.max(a[0], b[0]), Math.max(a[1], b[1])], [Math.min(a[0], b[0]), Math.max(a[1], b[1])]];
    else {
      // a click: on an existing tracker opens it, anywhere else it's the first corner
      const h = hitTracker(a);
      P.rect = null;
      if (h) return openTracker(h);
      P.pts = [a];
    }
    P.rect = null;
  }
  P.drag = null;
  syncTrackBar();
  draw();
}
addEventListener("keydown", (e) => {
  if (!trackPick || tool !== "track" || e.target.closest("input, select, textarea") || document.querySelector("dialog:modal")) return;
  if (e.key === "Escape") endTrackPick();
  else if ((e.key === "Delete" || e.key === "Backspace") && trackPick.editing) {
    // (with a corner fix pending too: Delete is about the tracker here, never the layers pinned to it)
    deleteTracker(trackById(trackPick.editing));
    e.preventDefault();
    e.stopPropagation();
  }
  else if ((e.key === "Delete" || e.key === "Backspace") && !trackPick.editing && trackPick.pts.length) {
    trackPick.pts.pop();
    syncTrackBar();
    draw();
    e.preventDefault();
    e.stopPropagation();
  }
}, true);
// ---- tracking
const pct = (q) => [+((q[0] / S.width) * 100).toFixed(3), +((q[1] / S.height) * 100).toFixed(3)];
function runTracker() {
  const P = trackPick;
  const sel = selectedLayers().filter((L) => !L.matte);
  let k = P.editing ? trackById(P.editing) : null;
  const f = +$("tp-size").value;
  edit(() => {
    if (!k) {
      const n = (S.tracks || []).filter(isTracker).length + 1;
      const pts = P.pts.map(pct);
      const span = sel.length ? [Math.min(...sel.map(startOf)), Math.max(...sel.map((L) => (L.out != null ? L.out : maxT())))] : [0, maxT()];
      k = {
        // (a tracker's times are footage times: it holds still through freeze frames)
        id: newId(), name: P.mode === "surface" ? `Surface ${n}` : `Points ${n}`, ref: snap(footT(T)),
        start: 0, end: snap(Math.max(footT(span[1]), footT(T))), motion: null,
        box: [Math.min(...pts.map((q) => q[0])), Math.min(...pts.map((q) => q[1])), Math.max(...pts.map((q) => q[0])), Math.max(...pts.map((q) => q[1]))],
        ...(P.mode === "surface" ? { mode: "surface", corners: pts, anchors: {} } : { points: pts, feature_pct: f }),
      };
      (S.tracks ||= []).push(k);
      if (k.mode === "surface") sel.forEach((L) => repin(L, k.id)); // pinned as they look right now
    } else if (k.mode === "surface" && S.dolly) {
      // Dolly camera: no fixes needed, moving the corners just places it again here (layers keep their look)
      if (P.fixed) {
        k._repin = layersOn(k).map((L) => L.id);
        layersOn(k).forEach((L) => repin(L, null));
        Object.assign(k, { corners: P.pts.map(pct), ref: snap(footT(T)), anchors: {} });
        delete k.front; // (made again for its new place)
      }
      clearPlaneCache(k);
    } else if (k.mode === "surface") {
      if (P.fixed) (k.anchors ||= {})[Math.round(footT(T) * fps())] = P.pts.map(pct); // the fix: tracking passes through it
      clearPlaneCache(k);
    } else {
      // points: placed again here = a new start for this tracker (layers re-pinned after it's done)
      layersOn(k).forEach((L) => repin(L, null));
      k._repin = layersOn(k).map((L) => L.id);
      Object.assign(k, { points: P.pts.map(pct), ref: snap(footT(T)), feature_pct: f, motion: null });
    }
  });
  const id = k.id, pinLater = k.mode === "surface" ? k._repin || [] : P.editing ? k._repin || [] : sel.map((L) => L.id);
  const onDolly = k.mode === "surface" && !!S.dolly;
  delete k._repin;
  Object.assign(trackPick, { editing: id, fixed: false });
  syncTrackBar();
  runJob(
    "track",
    onDolly ? "🎥 Placing it on the Dolly camera…" : k.mode === "surface" ? "⌖ Following the surface…" : "⌖ Following the points…",
    async () => {
      const r = await post("/api/scene", { action: "track_result", track: id });
      if (r.error) return "⚠ " + esc(r.error);
      if (!trackById(id)) return "That tracker was removed (undo / delete) while it was tracking, so its result was dropped.";
      const t0 = T;
      edit(() => {
        const K = trackById(id);
        if (r.plane) {
          Object.assign(K, { plane: r.plane, quality: r.quality });
          clearPlaneCache(K);
          T = sceneT(K.ref);
          pinLater.forEach((lid) => layer(lid) && repin(layer(lid), id));
          T = t0;
        } else {
          K.motion = r.motion;
          T = sceneT(K.ref);
          pinLater.forEach((lid) => layer(lid) && repin(layer(lid), id));
          T = t0;
        }
      });
      if (r.paths) trackPaths.set(id, r.paths);
      if (trackPick && trackPick.editing === id) (trackPick.pts = trackerPtsAt(trackById(id), T)), syncTrackBar();
      if (onDolly && layersOn(trackById(id)).some((L) => L.behind)) return setTimeout(() => makeFront([id])), "🎥 Placed ✓";
      if (onDolly) return `🎥 ${esc(trackById(id).name)} is on the Dolly camera ✓ (exact every frame). Drag a corner and Re-place to move it.`;
      return `⌖ Tracked ✓ ${trackById(id).name}${weakSpots(r)}. Scrub to check; drag a corner where it slips and Re-track with this fix.`;
    },
    { track: id },
  );
}
// Behind: drawings on a surface go behind whatever passes in front of it (people, pillars, furniture)
const canGoBehind = (Ls) => !!video && Ls.length > 0 && Ls.every((L) => followOf(L) && isSurface(followOf(L)));
function goBehind(Ls, on) {
  Ls = Ls.filter((L) => isSurface(followOf(L)));
  if (on && !S.dolly) return toast("Going behind things needs the take's depth map. Link the Dolly take first (File ▸ Link a Dolly take).", 6000), refreshAll();
  edit(() => Ls.forEach((L) => (on ? (L.behind = true) : delete L.behind)));
  if (on) makeFront([...new Set(Ls.map(followOf))].filter((id) => !trackById(id).front));
}
async function makeFront(ids) {
  for (const id of ids) {
    const busy = `🎥 Finding what's in front of ${esc(trackById(id)?.name || "it")}…`;
    toast(busy, 0);
    const r = await post("/api/scene", { action: "behind", scene: S, track: id });
    const j = r.error ? r : await jobEnd(r.job, (j) => toast(`${busy} ${j.percent || 0}% <a href="#" class="stopjob" data-job="${esc(r.job)}">Stop</a>`, 0));
    if (j.error) {
      edit(() => S.layers.forEach((L) => followOf(L) === id && !trackById(id)?.front && delete L.behind)); // (not on after all)
      return toast(j.error === "Stopped." ? "Stopped: the drawings stay in front." : "⚠ " + esc(j.error), j.error === "Stopped." ? 4000 : 0);
    }
    if (trackById(id)) edit(() => (trackById(id).front = j.result));
  }
  if (ids.length) toast("🎥 Done ✓ These drawings now go behind whatever is in front of the surface.", 5000);
}
function weakSpots(r) {
  const q = r.quality || [];
  const bad = [];
  q.forEach((v, i) => v < 0.5 && (bad.length && bad.at(-1)[1] === i - 1 ? (bad.at(-1)[1] = i) : bad.push([i, i])));
  const lost = r.lost ? ` · couldn't see it for ${Array.isArray(r.lost) ? Math.max(...r.lost) : r.lost} frame(s), held still there` : "";
  return bad.length ? ` · check ${bad.slice(0, 4).map(([a, b]) => (a === b ? `frame ${a}` : `frames ${a}–${b}`)).join(", ")} (shown red)${lost}` : lost;
}
// where the points went (a dotted path per point), loaded when needed
const trackPaths = new Map();
async function loadTrackPaths(k) {
  trackPaths.set(k.id, []); // (only asked once)
  const r = await post("/api/scene", { action: "track_result", track: k.id });
  if (!r.error) (trackPaths.set(k.id, r.paths || []), draw());
}
function drawTrackOverlay() {
  const u = dpr() / view.s;
  ctx.save();
  const dot = (x, y, i, col) => {
    ctx.fillStyle = col;
    ctx.strokeStyle = "#000a";
    ctx.lineWidth = 1 * u;
    ctx.beginPath();
    ctx.arc(x, y, 5 * u, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = "#fff";
    ctx.font = `${11 * u}px sans-serif`;
    ctx.fillText(String(i + 1), x + 7 * u, y - 7 * u);
  };
  const qcol = (k) => {
    const q = k && k.quality ? k.quality[clamp(Math.round((footT(T) - k.start) * fps()), 0, k.quality.length - 1)] : 1;
    return q >= 0.8 ? "#3ed98e" : q >= 0.5 ? "#ffd84a" : "#ff5a5a";
  };
  if (trackPick && tool === "track" && !playing) {
    // every other tracker, faint, with its name: click one to open it (check / fix / delete)
    for (const o of (S.tracks || []).filter(isTracker)) {
      if (o.id === trackPick.editing) continue;
      const q = trackerPtsAt(o, T);
      if (!q.length) continue;
      ctx.globalAlpha = 0.6;
      ctx.strokeStyle = "#c9d1dc";
      ctx.lineWidth = 1.2 * u;
      ctx.setLineDash([4 * u, 4 * u]);
      if (o.mode === "surface") {
        ctx.beginPath();
        q.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
        ctx.closePath();
        ctx.stroke();
      }
      ctx.setLineDash([]);
      q.forEach(([x, y]) => (ctx.beginPath(), ctx.arc(x, y, 3.5 * u, 0, Math.PI * 2), ctx.stroke()));
      ctx.fillStyle = "#e6ebf2";
      ctx.font = `${11 * u}px sans-serif`;
      const top = q.reduce((m, v) => (v[1] < m[1] ? v : m), q[0]);
      ctx.fillText(`⌖ ${o.name} · click to open`, top[0] + 6 * u, top[1] - 6 * u);
      ctx.globalAlpha = 1;
    }
  }
  if (trackPick && tool === "track") {
    const P = trackPick, k = P.editing && trackById(P.editing);
    const col = k ? (P.fixed ? "#4fb3ff" : qcol(k)) : "#ffd84a";
    if (P.rect) {
      const { a, b } = P.rect;
      ctx.strokeStyle = col;
      ctx.setLineDash([5 * u, 4 * u]);
      ctx.lineWidth = 1.5 * u;
      ctx.strokeRect(Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.abs(a[0] - b[0]), Math.abs(a[1] - b[1]));
      ctx.setLineDash([]);
    }
    if (P.mode === "surface" && P.pts.length > 1) {
      ctx.strokeStyle = col;
      ctx.lineWidth = 2 * u;
      ctx.fillStyle = col + "22";
      ctx.beginPath();
      P.pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
      if (P.pts.length === 4) ctx.closePath(), ctx.fill();
      ctx.stroke();
    }
    if (P.mode !== "surface") {
      const f = (+$("tp-size").value / 100) * S.width;
      P.pts.forEach(([x, y]) => {
        ctx.strokeStyle = col;
        ctx.lineWidth = 1.5 * u;
        ctx.strokeRect(x - f / 2, y - f / 2, f, f);
        ctx.setLineDash([4 * u, 4 * u]);
        ctx.strokeRect(x - f * 1.75, y - f * 1.75, f * 3.5, f * 3.5);
        ctx.setLineDash([]);
      });
    }
    P.pts.forEach(([x, y], i) => dot(x, y, i, col));
  } else if (!playing && sels.size === 1) {
    // a layer on a tracker: show the tracker where it is now
    const k = trackerOf(layer());
    if (k && (k.plane || k.motion)) {
      const pts = trackerPtsAt(k, T), col = qcol(k);
      ctx.strokeStyle = col;
      ctx.lineWidth = 1.5 * u;
      ctx.setLineDash([5 * u, 4 * u]);
      if (k.mode === "surface") {
        ctx.beginPath();
        pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
        ctx.closePath();
        ctx.stroke();
      }
      ctx.setLineDash([]);
      pts.forEach(([x, y]) => {
        ctx.beginPath();
        ctx.arc(x, y, 4 * u, 0, Math.PI * 2);
        ctx.stroke();
      });
    }
  }
  ctx.restore();
}

// ---- Remove background (right-click a picture): a new transparent copy (undo goes back to the old one)
let picFor = null;
function openBgDialog(L) {
  picFor = L.id;
  $("bg-colour-l").hidden = $("bg-mode").value !== "colour";
  $("bgdlg").showModal();
}
$("bg-mode").onchange = () => ($("bg-colour-l").hidden = $("bg-mode").value !== "colour");
$("bg-cancel").onclick = () => $("bgdlg").close();
$("bg-go").onclick = async () => {
  const L = layer(picFor);
  $("bgdlg").close();
  if (!L) return;
  toast("Removing the background…", 0);
  const r = await post("/api/scene", {
    action: "remove_bg", src: L.src, mode: $("bg-mode").value, colour: $("bg-colour").value,
    tolerance: +$("bg-tol").value, soft: +$("bg-soft").value,
  });
  if (r.error) return toast("⚠ " + esc(r.error));
  const Lnow = layer(L.id);
  if (!Lnow) return toast("That picture was removed in the meantime.");
  edit(() => (Lnow.src = r.src));
  toast("Background removed (Ctrl+Z to undo). Too much or too little? Right-click ▸ Remove background again with another tolerance.");
};

// ---- Turn into shapes (right-click a picture): flat-colour vector shapes, grouped, in the picture's place
function openVecDialog(L) {
  picFor = L.id;
  $("vecdlg").showModal();
}
$("vec-n").oninput = () => ($("vec-nv").textContent = $("vec-n").value);
$("vec-cancel").onclick = () => $("vecdlg").close();
$("vec-go").onclick = async () => {
  let L = layer(picFor);
  $("vecdlg").close();
  if (!L) return;
  toast("Tracing the picture…", 0);
  const r = await post("/api/scene", { action: "vectorize", src: L.src, colours: +$("vec-n").value, detail: +$("vec-d").value });
  if (r.error) return toast("⚠ " + esc(r.error));
  if (!r.shapes.length) return toast("Nothing to trace in that picture.");
  L = layer(L.id); // (undo while it traced makes new objects: use the current one)
  if (!L) return toast("That picture was removed in the meantime.");
  const b = localBox(L); // the picture's box in its own % coordinates
  const group = newId().slice(0, 8);
  const t0 = L.draw ? L.draw.start : snap(T);
  edit(() => {
    const made = r.shapes.map((s, i) => ({
      id: newId(), name: `${L.name} shape ${i + 1}`, type: "stroke", visible: true, group,
      follow: L.follow || null, follow_camera: !!L.follow_camera, keys: JSON.parse(JSON.stringify(L.keys || {})),
      rest: { ...(L.rest || {}) }, anchor: [...L.anchor], ...(L.parent ? { parent: L.parent, parent_m: L.parent_m } : {}),
      crisp: true, closed: true, noline: true, fill: s.color, color: s.color, width_pct: 0.15,
      points: s.points.map(([u, v]) => [+(b[0] + u * (b[2] - b[0])).toFixed(3), +(b[1] + v * (b[3] - b[1])).toFixed(3), null, null]),
      draw: { start: t0, end: snap(t0 + 0.6), ease: "out", mode: "draw" },
    }));
    S.layers.splice(S.layers.indexOf(L) + 1, 0, ...made);
    L.visible = false;
    sels = new Set(made.map((M) => M.id));
    sel = made.at(-1).id;
  });
  toast(`${r.shapes.length} shapes made (grouped; the picture is hidden). Ctrl+Shift+G ungroups them to animate each one.`);
};

// ---- Assets: your own reusable animations (saved in the library, shared by every scene)
async function openAssets() {
  const r = await post("/api/assets", { action: "list" });
  paintAssets(r.assets || []);
  $("assetdlg").showModal();
}
function paintAssets(list) {
  const item = (a) =>
    `<div class="asset"><b>${esc(a.name)}</b><span class="hint">${a.layers} layer${a.layers === 1 ? "" : "s"} · ${(+a.length).toFixed(1)}s</span><button data-ains="${esc(a.name)}" class="go">Insert</button>${a.builtin ? "" : `<button data-adel="${esc(a.name)}" class="ib" title="Delete this asset">${ICON.trash}</button>`}</div>`;
  const mine = list.filter((a) => !a.builtin), kit = list.filter((a) => a.builtin);
  $("asset-list").innerHTML =
    `<h4 class="ash">Yours</h4>` +
    (mine.length ? mine.map(item).join("") : `<p class="hint">None yet. Select some layers (e.g. a map icon and its highlight circle), then Save selected layers as asset.</p>`) +
    (kit.length ? `<h4 class="ash">Callout pack</h4>` + kit.map(item).join("") : "");
}
$("asset-close").onclick = () => $("assetdlg").close();
$("asset-save").onclick = () => saveAssetPrompt();
$("asset-list").addEventListener("click", async (e) => {
  const ins = e.target.closest("[data-ains]"), del = e.target.closest("[data-adel]");
  if (del) {
    if (!confirm(`Delete the asset “${del.dataset.adel}”?`)) return;
    const r = await post("/api/assets", { action: "delete", name: del.dataset.adel });
    return paintAssets(r.assets || []);
  }
  if (!ins) return;
  const r = await post("/api/assets", { action: "load", name: ins.dataset.ains, at: snap(T), folder: FOLDER, grab: GRAB });
  if (r.error) return toast("⚠ " + esc(r.error));
  $("assetdlg").close();
  const group = newId().slice(0, 8);
  edit(() => {
    const made = r.layers.map((L) => ({ ...L, id: newId(), ...(r.layers.length > 1 ? { group } : {}) }));
    S.layers.push(...made);
    sels = new Set(made.map((M) => M.id));
    sel = made.at(-1).id;
  });
  toast(`“${esc(ins.dataset.ains)}” added at ${timecode(snap(T))}. Drag it into place; Ctrl+Shift+G ungroups it to tweak one part.`);
});
async function saveAssetPrompt() {
  const Ls = selectedLayers();
  if (!Ls.length) return toast("Select the layers to save as an asset first.");
  const name = prompt(`Name for this asset (${Ls.length} layer${Ls.length > 1 ? "s" : ""}):`, Ls.length === 1 ? Ls[0].name : "");
  if (!name) return;
  const r = await post("/api/assets", { action: "save", name, layers: Ls, folder: FOLDER, grab: GRAB });
  if (r.error) return toast("⚠ " + esc(r.error));
  if ($("assetdlg").open) paintAssets(r.assets);
  toast(`Saved “${esc(name)}” to your assets (Effects ▸ Assets to use it in any scene).`);
}

// ---- Deadlock icons (downloaded on this PC from deadlock.wiki: kitfetch.py) — click one to add it at the playhead
let iconSets = {}, iconSet = "heroes";
const SET_LABEL = { heroes: "Heroes", items: "Items", abilities: "Abilities", "hero cards": "Hero cards" };
document.querySelectorAll(".atab").forEach(
  (b) =>
    (b.onclick = () => {
      document.querySelectorAll(".atab").forEach((x) => x.classList.toggle("on", x === b));
      $("asset-anim").hidden = b.dataset.tab !== "anim";
      $("asset-icons").hidden = b.dataset.tab !== "icons";
      if (b.dataset.tab === "icons") loadIcons();
    }),
);
async function loadIcons() {
  const r = await post("/api/kit", { action: "list" });
  iconSets = r.sets || {};
  if (!iconSets[iconSet]) iconSet = Object.keys(iconSets)[0] || "heroes";
  paintIcons();
}
function paintIcons() {
  const have = Object.keys(iconSets).length;
  $("icon-sets").innerHTML = Object.keys(SET_LABEL)
    .filter((k) => iconSets[k])
    .map((k) => `<button type="button" data-set="${k}" class="${k === iconSet ? "on" : ""}">${SET_LABEL[k]} <span class="hint">${iconSets[k].length}</span></button>`)
    .join("");
  const q = $("icon-q").value.trim().toLowerCase();
  const list = (iconSets[iconSet] || []).filter((n) => !q || n.toLowerCase().includes(q));
  $("icon-grid").innerHTML = list
    .slice(0, 400)
    .map((n) => `<button type="button" data-icon-name="${esc(n)}" title="${esc(n)}"><img loading="lazy" src="/kit/${encodeURIComponent(iconSet)}/${encodeURIComponent(n)}" alt=""><span>${esc(n.replace(/\.\w+$/, ""))}</span></button>`)
    .join("");
  $("icon-note").innerHTML = have
    ? `From the Deadlock community wiki, for your own videos. <a href="#" id="icon-fetch">Check for new icons</a>`
    : `No icons yet. <button type="button" id="icon-fetch" class="go">Download Deadlock icons</button> Heroes, items and abilities from deadlock.wiki (a few minutes, about 50 MB; only once).`;
}
$("icon-q").oninput = paintIcons;
$("asset-icons").addEventListener("click", async (e) => {
  const set = e.target.closest("[data-set]"), ic = e.target.closest("[data-icon-name]"), fetchBtn = e.target.closest("#icon-fetch");
  if (set) return (iconSet = set.dataset.set), paintIcons();
  if (fetchBtn) {
    e.preventDefault();
    $("assetdlg").close();
    return fetchIcons();
  }
  if (!ic) return;
  const r = await post("/api/kit", { action: "insert", set: iconSet, name: ic.dataset.iconName, folder: FOLDER, grab: GRAB });
  if (r.error) return toast("⚠ " + esc(r.error));
  $("assetdlg").close();
  const big = iconSet === "hero cards";
  addLayer("image", ic.dataset.iconName.replace(/\.\w+$/, ""), {
    ...surfaceStick(),
    src: r.src,
    w_pct: big ? 16 : 7,
    anchor: [50, 50],
    draw: { start: snap(T), end: snap(T + 0.25), ease: "back", mode: "pop" },
  });
  toast(`Added ${esc(ic.dataset.iconName.replace(/\.\w+$/, ""))} at ${timecode(snap(T))}.`);
});
async function fetchIcons() {
  toast("Downloading Deadlock icons…", 0);
  const r = await post("/api/kit", { action: "fetch" });
  if (r.error) return toast("⚠ " + esc(r.error));
  pollJob(r.job, "Downloading Deadlock icons…", (j) => `✓ Deadlock icons: ${esc(j.stage)}. Assets ▸ Deadlock icons.`);
}
