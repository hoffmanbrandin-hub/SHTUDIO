
// ------------------------------------------------------------------ 20. editing layers: cut / copy / paste, split, trim, spotlight
// Layers only: the footage is cut in Shots (In / Out) and in CapCut. The clipboard lives in browser storage, so a
// callout copied in one shot pastes into the next one (its pictures are copied over by the app).

// ---- cut / copy / paste (Ctrl+X / C / V). Keyframes have their own: Ctrl+Alt+C / V.
let memClip = null;
function copyLayers(cut = false) {
  const Ls = selectedLayers();
  if (!Ls.length) return toast("Select the layers to copy first.");
  const t0 = Math.min(...Ls.map((L) => startOf(L)));
  const c = { folder: FOLDER, grab: GRAB, t0, layers: JSON.parse(JSON.stringify(Ls)) };
  memClip = c; // (always kept here too: a copy too big for browser storage still pastes in this window)
  const big = !store.set("vg-layerclip", JSON.stringify(c));
  if (big) store.remove("vg-layerclip");
  const tail = big ? " (too big to carry to another shot: it pastes in this shot only)" : "";
  if (cut) {
    removeSel();
    toast(`Cut ${Ls.length} layer${Ls.length > 1 ? "s" : ""}. Ctrl+V pastes at the playhead (in any shot).${tail}`);
  } else toast(`Copied ${Ls.length} layer${Ls.length > 1 ? "s" : ""}. Ctrl+V pastes at the playhead (in any shot).${tail}`);
}
async function pasteLayers() {
  const c = store.json("vg-layerclip", null) || memClip; // (storage first: the latest copy from any window)
  if (!c || !Array.isArray(c.layers) || !c.layers.length) return toast("Nothing copied yet (select layers, Ctrl+C).");
  const fromHere = c.folder === FOLDER && c.grab === GRAB;
  // pictures / clips copied from another shot: bring their files into this one first
  if (!fromHere) {
    const files = c.layers.flatMap((L) => [L.src, L.seq?.dir].filter(Boolean));
    if (files.length) {
      const r = await post("/api/scene", { action: "bring_files", from_folder: c.folder, from_grab: c.grab, files });
      if (r.error) return toast("⚠ " + esc(r.error));
    }
  }
  const ids = new Map(c.layers.map((L) => [L.id, newId()]));
  const groups = new Map();
  const d = snap(T) - c.t0;
  const lost = [];
  const made = c.layers.map((L0) => {
    const L = JSON.parse(JSON.stringify(L0));
    L.id = ids.get(L0.id);
    if (L.group) L.group = groups.get(L0.group) || (groups.set(L0.group, newId().slice(0, 8)), groups.get(L0.group));
    if (L.parent) L.parent = ids.get(L.parent) || (delete L.parent_m, undefined);
    if (!L.parent) delete L.parent;
    const f = L.follow;
    if (f && f !== "camera" && !trackById(f)) (lost.push(L.name), delete L.follow, delete L.follow_ref, delete L.follow_quad, delete L.behind); // (that tracker is in the other shot)
    shiftTime(L, d);
    if (L.follow_ref != null) L.follow_ref = snap(L.follow_ref + d);
    return L;
  });
  edit(() => {
    S.layers.push(...made);
    sels = new Set(made.map((L) => L.id));
    sel = made.at(-1).id;
  });
  toast(`Pasted ${made.length} layer${made.length > 1 ? "s" : ""} at ${timecode(snap(T))}.` + (lost.length ? ` ${lost.length} followed a tracker from the other shot: pin ${lost.length > 1 ? "them" : "it"} again here (M).` : ""));
}
addEventListener(
  "keydown",
  (e) => {
    if (!S || isTyping(e.target) || !(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey) return;
    const k = e.key.toLowerCase();
    if (k === "c" && sels.size) (e.preventDefault(), e.stopImmediatePropagation(), copyLayers());
    else if (k === "x" && sels.size) (e.preventDefault(), e.stopImmediatePropagation(), copyLayers(true));
    else if (k === "v") (e.preventDefault(), e.stopImmediatePropagation(), pasteLayers());
  },
  true,
);

// ---- split at the playhead (Ctrl+Shift+D, as in After Effects): one layer becomes two, cut at the playhead; the
// second carries on exactly as it looked (and takes the exit animation, which belongs at the very end)
function splitSel() {
  const t = snap(T);
  const Ls = selectedLayers().filter((L) => t > Math.max(startOf(L), L.in ?? -1) + 1e-6 && t < (L.out ?? S.duration) - 1e-6);
  if (!Ls.length) return toast("Move the playhead inside the selected layer, then split (Ctrl+Shift+D).");
  edit(() => {
    const made = [];
    for (const L of Ls) {
      const B = JSON.parse(JSON.stringify(L));
      B.id = newId();
      B.name = `${L.name.replace(/ \(\d+\)$/, "")} (2)`;
      B.in = t;
      if (B.loopfx) B.loopfx.seed = L.loopfx.seed || L.id; // (the wiggle carries on across the cut, not a new one)
      L.out = t;
      delete L.exit;
      S.layers.splice(S.layers.indexOf(L) + 1, 0, B);
      made.push(B);
    }
    sels = new Set(made.map((L) => L.id));
    sel = made.at(-1).id;
  });
  toast(`Split at ${timecode(t)}: the second part is selected (change its look, give the first part its own end…).`);
}

// ---- trim to the playhead (Q = cut off the start, W = cut off the end, like Premiere, without moving anything)
function trimSel(side) {
  const t = snap(T), Ls = selectedLayers();
  if (!Ls.length) return toast(`Select layers first, then ${side === "start" ? "Q" : "W"} trims them to the playhead.`);
  const ok = Ls.filter((L) => (side === "start" ? t > (L.in ?? startOf(L)) + 1e-6 && t < (L.out ?? Infinity) : t > (L.in ?? startOf(L)) + 1e-6));
  if (!ok.length) return toast(side === "start" ? "The playhead is before them: nothing to trim." : "The playhead is before them: move it into them first.");
  edit(() => ok.forEach((L) => (side === "start" ? (L.in = t) : (L.out = t))));
  toast(`Trimmed ${side === "start" ? "the start" : "the end"} of ${ok.length} layer${ok.length > 1 ? "s" : ""} to ${timecode(t)}. Ctrl+Z undoes it.`);
}

// ---- spotlight: a shape that darkens everything outside it (footage and the drawings below it). Pin it to a
// tracker (M) to follow a hero; its draw-on fades it in, an exit fades it out.
function addSpotlight() {
  const rx = 12, ry = (12 * S.width) / S.height, n = 48;
  const points = Array.from({ length: n + 1 }, (_, i) => {
    const a = (i / n) * 2 * Math.PI;
    return [+(50 + rx * Math.cos(a)).toFixed(3), +(50 + ry * Math.sin(a)).toFixed(3), null, null];
  });
  addLayer("stroke", "spotlight", {
    points, closed: true, noline: true, crisp: true, color: "#000000", width_pct: 0.2, anchor: [50, 50],
    spot: { dark: 0.65, feather_pct: 3 },
    draw: { start: snap(T), end: snap(T + 0.4), ease: "out", mode: "draw" },
  });
  setTool("select");
  toast("Spotlight: drag / scale it over what matters (Edit points reshapes it). Press M to pin it to a hero or a spot so it follows.", 7000);
}
function spotPts(L, t) {
  const H = layerHom({ ...L, spot: undefined }, t);
  const now = withSkip(L, () => strokeNow({ ...L, draw: undefined, exit: L.exit?.mode === "undraw" ? undefined : L.exit }, t));
  if (!now) return null;
  return { pts: H ? now.pts.map(([x, y]) => hApply(H, x, y)) : now.pts, st: now.st };
}
const spotLow = document.createElement("canvas");
function drawSpot(L, t) {
  const dr = L.draw || {};
  if (t < (dr.start || 0) - 1e-9 || ghostA < 1) return;
  const sp = spotPts(L, t);
  if (!sp) return;
  const fade = dr.end > dr.start ? ease(dr.ease || "out", clamp01((t - dr.start) / (dr.end - dr.start))) : 1;
  const ex = exitAt(L, t);
  const dark = (L.spot.dark ?? 0.65) * fade * Math.min(1, sp.st.opacity) * (ex && ex.mode !== "fade" ? 1 - ex.p : 1);
  if (dark <= 0.003) return;
  const fe = ((L.spot.feather_pct ?? 3) / 100) * S.width;
  // In the preview a soft spotlight is drawn on a smaller sheet and stretched back up: its edge is a wide blur, so it
  // looks the same, and the blur (the slow part) has 4 to 16 times fewer pixels to do. Renders (and the preview
  // cache's copy of a still spotlight) draw it full size.
  const m = ctx.getTransform(), blurPx = fe * Math.hypot(m.a, m.b);
  const r = previewDraw && !cacheDrawing && !layerCacheOff ? (blurPx > 24 ? 0.25 : blurPx > 8 ? 0.5 : 1) : 1;
  if (r < 1) {
    const CW = ctx.canvas.width, CH = ctx.canvas.height;
    const g = spotLow.getContext("2d");
    if (spotLow.width !== Math.ceil(CW * r) || spotLow.height !== Math.ceil(CH * r)) (spotLow.width = Math.ceil(CW * r)), (spotLow.height = Math.ceil(CH * r));
    else g.reset();
    // the dark covers the whole small sheet and is cut to the frame at full size below: filled to the frame's edge
    // here, the stretched-up edge went soft (a dark rim on the pasteboard, a lighter one just inside the frame)
    g.fillStyle = `rgba(0, 0, 0, ${dark})`;
    g.fillRect(0, 0, spotLow.width, spotLow.height);
    g.setTransform(m.a * r, m.b * r, m.c * r, m.d * r, m.e * r, m.f * r);
    g.globalCompositeOperation = "destination-out";
    g.filter = `blur(${blurPx * r}px)`;
    g.fillStyle = "#000";
    g.beginPath();
    sp.pts.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y)));
    g.closePath();
    g.fill();
    ctx.save();
    ctx.beginPath();
    ctx.rect(0, 0, S.width, S.height); // (the frame, through the view: the pasteboard stays clear)
    ctx.clip();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.imageSmoothingEnabled = true;
    ctx.drawImage(spotLow, 0, 0, spotLow.width / r, spotLow.height / r);
    ctx.restore();
    return;
  }
  const sh = onSheet("spot", () => {
    ctx.fillStyle = `rgba(0, 0, 0, ${dark})`;
    ctx.fillRect(0, 0, S.width, S.height); // (the frame only, not the pasteboard around it)
    ctx.globalCompositeOperation = "destination-out";
    const k = Math.hypot(ctx.getTransform().a, ctx.getTransform().b); // scene px → screen px
    if (fe > 0.5) ctx.filter = `blur(${fe * k}px)`;
    ctx.fillStyle = "#000";
    tracePoly(sp.pts);
    ctx.fill();
  });
  blitSheet(sh);
}
