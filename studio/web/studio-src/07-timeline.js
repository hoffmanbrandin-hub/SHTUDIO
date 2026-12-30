// ------------------------------------------------------------------ 5b. timeline
// The timeline shows tl.span seconds starting at tl.t0. With footage it covers the footage; without, it runs
// to 2 minutes and the animation's length is automatic (ends just after the last thing that moves).
const tl = { t0: 0, span: 5 };
const maxT = () => (hasFootage() ? S.duration : MAX_LENGTH);
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
const lanesLeft = () => $("ruler").getBoundingClientRect().left;
// The lanes' width, remembered until the ruler changes size: reading clientWidth while the timeline / panel was
// being rebuilt forced a full page layout every time (several times a frame while scrubbing)
let rulerW = 0;
const laneWidth = () => Math.max(50, (rulerW ||= $("ruler").clientWidth) - 8);
new ResizeObserver(() => {
  const w = $("ruler").clientWidth;
  if (w !== rulerW) (rulerW = w), S && renderTimeline();
}).observe($("ruler"));
const laneX = (t) => ((t - tl.t0) / tl.span) * laneWidth();
const timeToX = (t) => 210 + laneX(t);
const xToTime = (clientX) => clamp(tl.t0 + ((clientX - lanesLeft()) / laneWidth()) * tl.span, 0, maxT());
function fitTimeline() {
  tl.t0 = 0;
  tl.span = hasFootage() ? S.duration : clamp(S.duration * 1.3, 5, MAX_LENGTH);
}
function zoomTimeline(f, clientX) {
  const at = clientX === undefined ? T : tl.t0 + ((clientX - lanesLeft()) / laneWidth()) * tl.span;
  const span = clamp(tl.span * f, 0.25, maxT());
  tl.t0 = clamp(at - ((at - tl.t0) * span) / tl.span, 0, Math.max(0, maxT() - span));
  tl.span = span;
  renderTimeline();
}
// FL Studio-style scroll bar under the timeline: the handle is the part you're looking at.
// Drag the middle to scroll, drag an end to zoom, double-click to fit everything.
const tlTotal = () => (hasFootage() ? S.duration : clamp(Math.max(S.duration * 1.5, 5, tl.t0 + tl.span), 1, MAX_LENGTH));
function paintScroll() {
  const th = $("tl-thumb");
  if (!th) return;
  const tot = tlTotal();
  th.style.left = (tl.t0 / tot) * 100 + "%";
  th.style.width = Math.max(1, (Math.min(tl.span, tot) / tot) * 100) + "%";
}
$("tl-scroll").addEventListener("pointerdown", (e) => {
  if (!S) return;
  e.preventDefault();
  const trk = $("tl-track").getBoundingClientRect();
  const tot = tlTotal(), perPx = tot / trk.width;
  const mode = e.target.classList.contains("l") ? "l" : e.target.classList.contains("r") ? "r" : e.target.closest("#tl-thumb") ? "m" : "jump";
  if (mode === "jump") {
    // click beside the handle: centre the view there, then keep dragging
    tl.t0 = clamp((e.clientX - trk.left) * perPx - tl.span / 2, 0, Math.max(0, maxT() - tl.span));
    renderTimeline();
  }
  const x0 = e.clientX, a0 = tl.t0, b0 = tl.t0 + tl.span;
  $("tl-thumb").classList.add("on");
  whileDragging(
    (m) => {
      const d = (m.clientX - x0) * perPx;
      if (mode === "l") tl.t0 = clamp(a0 + d, 0, b0 - 0.25), (tl.span = b0 - tl.t0);
      else if (mode === "r") tl.span = clamp(b0 + d, a0 + 0.25, maxT()) - a0;
      else tl.t0 = clamp(a0 + d, 0, Math.max(0, maxT() - tl.span));
      renderTimeline();
    },
    () => $("tl-thumb").classList.remove("on"),
  );
});
$("tl-scroll").ondblclick = () => (fitTimeline(), renderTimeline());
$("tl-scroll").addEventListener("wheel", (e) => (e.preventDefault(), panTimeline(((e.deltaY || e.deltaX) / 600) * tl.span)), { passive: false });
function panTimeline(dt) {
  tl.t0 = clamp(tl.t0 + dt, 0, Math.max(0, maxT() - tl.span));
  renderTimeline();
}
// automatic length: recomputed after every change (scene.py does the same when it saves)
function syncLength() {
  if (S.auto_length && !rec) S.duration = autoDuration(S); // (Record motion keeps the long timeline until it ends)
}
const fmtTick = (t, step) =>
  t >= 60
    ? `${Math.floor(t / 60)}:${String(Math.round(t % 60)).padStart(2, "0")}`
    : t.toFixed(step < 1 ? (step < 0.5 ? 2 : 1) : 0) + "s";

const LABEL = { stroke: "#6f8fd0", text: "#b68ad6", image: "#6fb38a", matte: "#d0798b", flip: "#d6a24a" }; // timeline label colours
function renderTimeline() {
  syncLength();
  $("tl-audio").classList.toggle("sel", selAudio && !!music());
  paintScroll();
  drawWave();
  const r = $("ruler");
  const step = [0.1, 0.25, 0.5, 1, 2, 5, 10, 15, 30, 60].find((st) => tl.span / st <= 12) || 60;
  let html = "";
  for (let t = Math.ceil(tl.t0 / step) * step; t <= tl.t0 + tl.span + 1e-6; t += step)
    html += `<div class="tick" style="left:${laneX(t)}px">${fmtTick(t, step)}</div>`;
  const minor = step / 5;
  for (let t = Math.ceil(tl.t0 / minor) * minor; t <= tl.t0 + tl.span + 1e-6; t += minor)
    if (Math.abs(t / step - Math.round(t / step)) > 1e-6) html += `<div class="mt" style="left:${laneX(t)}px"></div>`;
  html += `<div id="rhead" class="rhead"></div>`;
  if (!hasFootage() && S.duration <= tl.t0 + tl.span)
    html += `<div class="endmark" style="left:${laneX(S.duration)}px" title="The animation ends here (automatic: just after the last thing that moves). Exports stop here.">end ${S.duration.toFixed(2)}s</div>`;
  html += workHtml() + markersHtml();
  r.innerHTML = html;
  const inFold = new Set();
  const rows = [...S.layers].reverse().filter((L) => !foldOf(L) || (!inFold.has(L.group) && inFold.add(L.group))); // top of the list = drawn on top, like CapCut
  const icon = { stroke: ICON.pen, image: ICON.image, text: ICON.text, flip: ICON.flip };
  const trackRows = (S.tracks || [])
    .filter((k) => !k.owner && !isTracker(k)) // trackers live in the Track tool (M) and Properties ▸ Stick to, not as rows
    .map(
      (k) =>
        `<div class="trow track ${k.id === selTrack ? "sel" : ""}" data-track="${k.id}"><div class="nm"><span class="ty">${ICON.track}</span><span class="lname">${esc(k.name)}</span></div><div class="lane"><div class="tbar ${k.motion ? "done" : ""}" data-track="${k.id}" style="left:${laneX(sceneT(k.start))}px;width:${Math.max(2, ((sceneT(k.end) - sceneT(k.start)) / tl.span) * laneWidth())}px" title="old area tracker ${k.start.toFixed(2)}–${k.end.toFixed(2)}s (footage time)"></div></div></div>`,
    )
    .join("");
  const ck = [...new Set(Object.values(S.cam_fx || {}).flatMap((ks) => ks.map((k) => k[0])))].sort((a, b) => a - b);
  const camRow = ck.length
    ? `<div class="trow track camrow"><div class="nm"><span class="ty">${ICON.camera}</span><span class="lname" title="Camera ▸ Clear all camera moves removes them">camera moves</span></div><div class="lane">${ck.map((t) => `<div class="dia cdia" style="left:${laneX(t)}px" title="camera keyframe ${t.toFixed(2)}s"></div>`).join("")}</div></div>`
    : "";
  $("tl-rows").innerHTML =
    camRow +
    trackRows +
    rows
      .map((L) => {
        if (foldOf(L)) return foldRow(L);
        const dr = L.draw;
        const bar =
          dr && L.type
            ? barHtml(L.id, dr.start, dr.end, `${L.type === "image" ? "appears" : "draws on"} ${dr.start.toFixed(2)}–${dr.end.toFixed(2)}s: drag to move, drag the ends to change the length`)
            : "";
        // after it's drawn: a thin line while it stays on screen, ◀ = where it ends (drag; double-click: no end)
        const cutHead = L.in != null && L.in > startOf(L) + 1e-6
          ? `<div class="cuthead" style="left:${laneX(startOf(L))}px;width:${((L.in - startOf(L)) / tl.span) * laneWidth()}px" title="trimmed: hidden until ${L.in.toFixed(2)}s"></div>`
          : "";
        const h0 = dr ? dr.end : startOf(L);
        const h1 = L.out ?? Math.max(S.duration, tl.span);
        const hold = `<div class="hold ${L.out != null ? "cut" : ""}" style="left:${laneX(h0)}px;width:${Math.max(0, ((h1 - h0) / tl.span) * laneWidth())}px"><span class="oe" data-id="${L.id}" title="${L.out != null ? `ends at ${L.out.toFixed(2)}s: drag to change, double-click to keep it to the end (Alt+] at the playhead)` : "stays to the end: drag to make it disappear earlier (Alt+] at the playhead)"}">◀</span></div>`;
        const dias = keyTimes(L)
          .map(
            (t) =>
              `<div class="dia ${keySel.has(kref(L.id, t)) ? "ksel" : ""}" data-id="${L.id}" data-t="${t}" style="left:${laneX(t)}px" title="keyframe ${t.toFixed(2)}s · drag to move · Ctrl+click: add · Shift+click: range"></div>`,
          )
          .join("");
        const ticks = (L.frames || []).map((f) => `<div class="ftick" style="left:${laneX(f.t)}px" title="drawing at ${f.t.toFixed(2)}s"></div>`).join("");
        const gi = L.group ? groupColor(L.group) : "";
        const lc = gi || (L.matte ? LABEL.matte : LABEL[L.type]);
        return `<div class="trow ${sels.has(L.id) ? "sel" : ""}" data-id="${L.id}" style="--lc:${lc}"><div class="nm"><span class="eye ${L.visible === false ? "off" : ""}" data-eye="${L.id}" title="Show / hide (Ctrl+3)">${ICON.eye}</span><span class="eye ${L.locked ? "" : "off"}" data-lock="${L.id}" title="Lock: can't be clicked or dragged on the canvas (Ctrl+L)">${ICON.lock}</span><span class="lbl" style="background:${lc}" title="${gi ? "In a group (Ctrl+Shift+G ungroups)" : "Label colour"}"></span>${L.group ? `<span class="fold" data-fold="${L.group}" title="Show this group as one row">▾</span>` : ""}<span class="ty">${L.matte ? ICON.matte : icon[L.type]}</span><span class="lname">${esc(L.name)}</span></div><div class="lane">${hold}${bar}${cutHead}${ticks}${dias}${slipHtml(L)}</div></div>`;
      })
      .join("") +
    (rows.length ? "" : `<p class="empty">No layers yet: pick the ✎ pen and draw on the frame.</p>`) +
    (!hasFootage() ? `<div id="afterend" style="left:${Math.max(210, timeToX(S.duration))}px"></div>` : "") +
    `<div id="playhead"></div>`;
  $("tl-rows")
    .querySelectorAll(".trow[data-id] .nm")
    .forEach((n) => {
      n.addEventListener("pointerdown", (e) => rowDown(e, n.parentElement.dataset.id));
    });
  $("tl-rows")
    .querySelectorAll(".dia[data-id]")
    .forEach((d) => d.addEventListener("pointerdown", (e) => keyDown(e, d)));
  $("tl-rows")
    .querySelectorAll(".bar")
    .forEach((b) => b.addEventListener("pointerdown", (e) => barDrag(e, b)));
  $("tl-rows")
    .querySelectorAll(".oe")
    .forEach((h) => {
      h.addEventListener("pointerdown", (e) => outDrag(e, h));
      h.ondblclick = () => edit(() => delete layer(h.dataset.id).out);
    });
  $("tl-rows")
    .querySelectorAll(".trow.track .nm")
    .forEach(
      (n) =>
        (n.onclick = () => {
          select(null);
          selTrack = n.parentElement.dataset.track;
          refreshAll();
        }),
    );
  draw();
}
// Follow the pointer anywhere on the page until the button is released (in a popped-out window too: the drag
// listens in every window the Studio lives in).
// the pointer that started the latest press: a drag follows only it (a second finger lifting doesn't end it)
let lastDownPointer = null;
onWins("pointerdown", (e) => (lastDownPointer = e.pointerId), true);
function whileDragging(move0, done) {
  const ws = allWindows(), id = lastDownPointer;
  const mine = (e) => id == null || e.pointerId === id;
  const move = (e) => mine(e) && move0(e);
  const up = (e) => {
    if (e && !mine(e)) return;
    for (const w of ws) {
      w.removeEventListener("pointermove", move);
      w.removeEventListener("pointerup", up);
      w.removeEventListener("pointercancel", up);
    }
    if (done) done();
  };
  for (const w of ws) {
    w.addEventListener("pointermove", move);
    w.addEventListener("pointerup", up);
    w.addEventListener("pointercancel", up); // (a pen / touch the system took over: the drag ends instead of following forever)
  }
}
// drag a layer's ◀ end: where it disappears (all selected layers move their end together)
function outDrag(e, h) {
  e.stopPropagation();
  const id = h.dataset.id;
  if (!sels.has(id)) select(id);
  const Ls = selectedLayers(),
    x0 = e.clientX;
  const targets = snapTargets(new Set(Ls.map((L) => L.id))).filter((g) => Math.abs(g - T) > 1e-9); // not the playhead it drags
  let moved = false;
  whileDragging(
    (ev) => {
      if (!moved && Math.abs(ev.clientX - x0) < 3) return; // a click (or double-click) isn't a drag
      if (!moved) (checkpoint(), (moved = true));
      let t = xToTime(ev.clientX);
      t = snap(t + magnet([t], targets, ev));
      for (const L of Ls) L.out = +Math.max(startOf(L) + 1 / S.fps, t).toFixed(4);
      seek(t);
      dirty = true;
      renderTimeline();
      paintSnapLine();
    },
    () => {
      snapLine = null;
      if (moved) refreshAll();
    },
  );
}
// Magnet: dragged clip edges snap to the playhead, 0:00, and the other layers' / tracks' / sound's edges, within
// 8 px (hold Alt to drag freely). A yellow line shows what it snapped to.
let snapLine = null;
function snapTargets(skip) {
  const ts = [0, T];
  for (const L of S.layers) {
    if (skip.has(L.id)) continue;
    if (L.draw) ts.push(L.draw.start, L.draw.end);
    else ts.push(startOf(L));
    if (L.out != null) ts.push(L.out);
  }
  for (const k of S.tracks || []) ts.push(sceneT(k.start), sceneT(k.end)); // (trackers: footage time)
  const m = music();
  if (m && m.start_at < 0) ts.push(-m.start_at); // where the song comes in
  for (const mk of S.markers || []) ts.push(mk.t); // markers + beats
  return ts;
}
// edges: the dragged times; returns how far to nudge them so the nearest one lands on a target (0 = no snap)
function magnet(edges, targets, ev) {
  snapLine = null;
  if (ev.altKey) return 0;
  const tol = (8 / laneWidth()) * tl.span;
  let best = null;
  for (const e of edges) for (const g of targets) if (Math.abs(g - e) < tol && (!best || Math.abs(g - e) < Math.abs(best.d))) best = { d: g - e, at: g };
  if (!best) return 0;
  snapLine = best.at;
  return best.d;
}
function paintSnapLine() {
  let el = $("tl-snap");
  if (!el && $("tl-rows")) ($("tl-rows").insertAdjacentHTML("beforeend", '<div id="tl-snap"></div>'), (el = $("tl-snap")));
  if (!el) return;
  el.hidden = snapLine == null;
  if (snapLine != null) el.style.left = timeToX(snapLine) + "px";
}
function barDrag(e, b) {
  e.stopPropagation();
  const id = b.dataset.id;
  const part = e.target.classList.contains("l") ? "l" : e.target.classList.contains("r") ? "r" : "m";
  // (Ctrl/Shift+press on an unselected bar is caught by the timeline box-select above: click adds, drag boxes;
  // on a selected bar it lands here: drag moves the group, a click without moving takes it out)
  if (!sels.has(id)) select(id);
  else sel = id;
  const x0 = e.clientX, toggleOff = additive(e);
  let moved = false;
  // the middle moves every selected layer in time (draw-on + keyframes); an end handle stretches / shrinks the
  // draw-on of every selected layer by the same amount (each keeps its own start / end, never past the other)
  const group = part === "m" ? selectedLayers() : selectedLayers().filter((G) => G.draw && G.type !== "flip");
  const orig = new Map((foldOf(layer(id)) ? selectedLayers() : group).map((L) => [L.id, JSON.stringify(L)]));
  const earliest = Math.min(...group.map(startOf));
  const t0 = xToTime(e.clientX);
  const L = layer(id);
  const folded = !!foldOf(L), fs = folded ? S.layers.filter((M) => M.group === L.group) : []; // (one bar for all of them)
  const s0 = folded ? Math.min(...fs.map(startOf)) : L.draw.start;
  const e0 = folded ? Math.max(s0, ...fs.map((M) => (M.draw ? M.draw.end : startOf(M)))) : L.draw.end;
  const targets = snapTargets(new Set(group.map((G) => G.id)));
  const song = part === "m" && selAudio && music() ? { m: music(), s0: music().start_at } : null; // the song comes along
  const edges0 = group.flatMap((G) => [startOf(G), ...(G.draw ? [G.draw.end] : []), ...(G.out != null ? [G.out] : [])]);
  checkpoint();
  whileDragging(
    (ev) => {
      if (!moved && Math.abs(ev.clientX - x0) < 3) return;
      moved = true;
      let d = xToTime(ev.clientX) - t0;
      for (const [gid, o] of orig) Object.assign(layer(gid), JSON.parse(o));
      if (part === "m") {
        d += magnet(edges0.map((x) => x + d), targets, ev);
        group.forEach((G) => shiftTime(G, Math.max(-earliest, d)));
        if (song) (song.m.start_at = +(song.s0 - snap(Math.max(-earliest, d))).toFixed(4)), drawWave();
      } else if (folded) { // stretch: every layer keeps its place in the drawing, all of it faster or slower
        const at = part === "l" ? s0 : e0, pin = part === "l" ? e0 : s0;
        d += magnet([at + d], targets, ev);
        const to = part === "l" ? clamp(at + d, 0, pin - 1 / fps()) : Math.max(pin + 1 / fps(), at + d);
        if (Math.abs(at - pin) > 1e-6) for (const G of fs) {
          const ref = G.follow_ref; // (where it's pinned to its surface stays)
          mapTimes(G, (x) => (x > e0 + 1e-6 ? x + (part === "r" ? to - at : 0) : Math.max(0, pin + ((x - pin) * (to - pin)) / (at - pin))));
          if (ref != null) G.follow_ref = ref;
        }
      } else if (part === "l") {
        d += magnet([s0 + d], targets, ev);
        for (const G of group) G.draw.start = snap(Math.min(G.draw.end, Math.max(0, G.draw.start + d)));
      } else {
        d += magnet([e0 + d], targets, ev);
        for (const G of group) G.draw.end = snap(Math.max(G.draw.start, G.draw.end + d));
      }
      dirty = true;
      renderTimeline();
      paintSnapLine();
    },
    () => {
      snapLine = null;
      if (!moved && toggleOff) select(id, true);
      dropEmptyCheckpoint();
      refreshAll();
    },
  );
}
// Timeline: Ctrl+wheel (or pinch) zooms time, Shift+wheel / sideways scroll moves along it, \\ fits.
$("timeline").addEventListener(
  "wheel",
  (e) => {
    if (!S) return;
    if (e.ctrlKey || e.metaKey) {
      e.preventDefault();
      zoomTimeline(Math.exp(e.deltaY * 0.002), e.clientX);
    } else if (e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
      e.preventDefault();
      panTimeline(((e.deltaX || e.deltaY) / laneWidth()) * tl.span);
    }
  },
  { passive: false },
);
$("ruler").addEventListener("pointerdown", (e) => {
  stop();
  seek(xToTime(e.clientX));
  whileDragging((ev) => seek(xToTime(ev.clientX)));
});

// ---- Timeline selection, like Windows: click = just this, Ctrl+click = add / remove, Shift+click = everything
// from the last one clicked to this one. Works for layer rows and for keyframes.
const keySel = new Set(); // "layerId|time" of each selected keyframe (all its properties at that time move together)
const kref = (id, t) => `${id}|${+t.toFixed(4)}`;
let lastRow = null, lastKey = null;
const rowIds = () => [...$("tl-rows").querySelectorAll(".trow[data-id]")].map((r) => r.dataset.id); // one per row shown
const rowOrder = () => [...S.layers].reverse().map((L) => L.id); // top of the timeline first
// a bar with its two stretch handles. On a bar too small to hold them they sit just outside it, so it can always be
// stretched again.
function barHtml(id, a, b, title) {
  const w = (Math.max(0, b - a) / tl.span) * laneWidth();
  return `<div class="bar ${w < 24 ? "tiny" : ""}" data-id="${id}" style="left:${laneX(a)}px;width:${w}px" title="${title}"><div class="h l"></div><div class="h r"></div></div>`;
}
// a folded group's row: when its first layer starts to when its last one is drawn (drag it to move them all)
function foldRow(L) {
  const Ls = S.layers.filter((M) => M.group === L.group);
  const a = Math.min(...Ls.map(startOf)), b = Math.max(a, ...Ls.map((M) => (M.draw ? M.draw.end : startOf(M))));
  const out = Ls.every((M) => M.out != null) ? Math.max(...Ls.map((M) => M.out)) : Math.max(S.duration, tl.span);
  const px = (t) => (t / tl.span) * laneWidth(), c = groupColor(L.group);
  const on = Ls.some((M) => M.visible !== false), locked = Ls.every((M) => M.locked);
  return `<div class="trow folded ${sels.has(L.id) ? "sel" : ""}" data-id="${L.id}" style="--lc:${c}"><div class="nm"><span class="eye ${on ? "" : "off"}" data-eye="${L.id}" title="Show / hide all of them">${ICON.eye}</span><span class="eye ${locked ? "" : "off"}" data-lock="${L.id}" title="Lock all of them">${ICON.lock}</span><span class="lbl" style="background:${c}"></span><span class="fold" data-fold="${L.group}" title="Open it: show its ${Ls.length} layers">▸</span><span class="lname">${esc(foldOf(L))}</span><span class="hint">${Ls.length}</span></div><div class="lane"><div class="hold" style="left:${laneX(b)}px;width:${Math.max(0, px(out - b))}px"></div>${barHtml(L.id, a, b, `${Ls.length} layers, ${a.toFixed(2)}–${b.toFixed(2)}s: drag to move them all, drag the ends to make the whole drawing faster or slower`)}</div></div>`;
}
function rowDown(e, id) {
  if (e.button !== 0) return;
  const L = layer(id);
  const fold = e.target.closest("[data-fold]"), all = foldOf(L) ? S.layers.filter((M) => M.group === L.group) : [L];
  if (fold) return foldGroup(fold.dataset.fold, !foldOf(L));
  if (e.target.closest("[data-eye]")) {
    const on = all.some((M) => M.visible !== false);
    return edit(() => all.forEach((M) => (M.visible = !on)));
  }
  if (e.target.closest("[data-lock]")) {
    const on = all.every((M) => M.locked);
    return edit(() => all.forEach((M) => (on ? delete M.locked : (M.locked = true))));
  }
  e.preventDefault();
  const y0 = e.clientY;
  let target = null, line = null;
  whileDragging(
    (m) => {
      // drag a row up / down: the selected layers move to where you let go
      if (!line && Math.abs(m.clientY - y0) < 5) return;
      const rows = [...$("tl-rows").querySelectorAll(".trow[data-id]")];
      if (!rows.length) return;
      if (!line) {
        if (!sels.has(id)) select(id);
        line = document.createElement("div");
        line.className = "dropline";
        $("tl-rows").appendChild(line);
      }
      let i = rows.findIndex((r) => m.clientY < r.getBoundingClientRect().top + r.offsetHeight / 2);
      if (i < 0) i = rows.length;
      target = i;
      const ref = rows[Math.min(i, rows.length - 1)];
      line.style.top = ref.offsetTop + (i >= rows.length ? ref.offsetHeight : 0) - 1 + "px";
    },
    () => {
      if (line) {
        line.remove();
        const order = rowOrder(), moving = order.filter((x) => sels.has(x));
        const below = rowIds()[target]; // (a folded group is one row but many layers)
        const before = (below ? order.slice(0, order.indexOf(below)) : order).filter((x) => !sels.has(x)).length;
        const rest = order.filter((x) => !sels.has(x));
        const next = [...rest.slice(0, before), ...moving, ...rest.slice(before)];
        return edit(() => (S.layers = next.reverse().map((x) => layer(x))));
      }
      if (e.shiftKey && lastRow && layer(lastRow)) {
        const o = rowOrder(), [a, b] = [o.indexOf(lastRow), o.indexOf(id)].sort((x, y) => x - y);
        sels = new Set(o.slice(a, b + 1).flatMap(groupIds));
        sel = id;
      } else {
        select(id, e.ctrlKey || e.metaKey);
        lastRow = id;
      }
      keySel.clear();
      refreshAll();
      // a second click on the name soon after the first: rename it (the row redraws between clicks, so we count)
      const now = performance.now();
      if (e.target.closest(".lname") && lastNameClick.id === id && now - lastNameClick.at < 450) renameRow(id);
      lastNameClick = { id, at: now };
    },
  );
}
let lastNameClick = { id: null, at: 0 };
function keyDown(e, d) {
  if (e.button !== 0) return;
  e.preventDefault();
  e.stopPropagation();
  const id = d.dataset.id, t = +d.dataset.t, me = kref(id, t);
  // Ctrl+press: an unselected keyframe joins the selection; a selected one stays in it so the drag moves them all
  // (Ctrl+click without moving takes it out, on release)
  let toggleOff = false;
  if (e.ctrlKey || e.metaKey) keySel.has(me) ? (toggleOff = true) : keySel.add(me);
  else if (e.shiftKey && lastKey && lastKey.id === id) {
    const [a, b] = [lastKey.t, t].sort((x, y) => x - y);
    keyTimes(layer(id)).filter((k) => k >= a - 1e-6 && k <= b + 1e-6).forEach((k) => keySel.add(kref(id, k)));
  } else if (!keySel.has(me)) (keySel.clear(), keySel.add(me));
  lastKey = { id, t };
  if (!sels.has(id)) select(id, e.ctrlKey || e.metaKey || e.shiftKey);
  // drag: every selected keyframe moves by the same amount (on whole frames)
  const picked = [...keySel].map((r) => r.split("|")).map(([lid, kt]) => ({ L: layer(lid), t: +kt })).filter((k) => k.L);
  const orig = new Map(picked.map((k) => [k.L.id, JSON.stringify(k.L.keys)]));
  const x0 = xToTime(e.clientX);
  let moved = false, dt = 0;
  checkpoint();
  whileDragging(
    (m) => {
      dt = snap(xToTime(m.clientX) - x0);
      if (!moved && Math.abs(m.clientX - e.clientX) < 3) return;
      moved = true;
      const lo = Math.min(...picked.map((k) => k.t));
      dt = Math.max(dt, -lo); // not before 0:00
      for (const [lid, keys] of orig) layer(lid).keys = JSON.parse(keys);
      const move = new Set(); // collect first, so no key moves twice
      for (const k of picked) for (const p of keyProps(k.L)) for (const q of k.L.keys[p]) if (near(q[0], k.t)) move.add(q);
      for (const q of move) q[0] = snap(q[0] + dt);
      for (const k of picked) for (const p of keyProps(k.L)) k.L.keys[p].sort((a, b) => a[0] - b[0]);
      dirty = true;
      renderTimeline();
    },
    () => {
      if (!moved) {
        dropEmptyCheckpoint();
        if (toggleOff) keySel.delete(me);
        else seek(t);
        return refreshAll();
      }
      keySel.clear();
      picked.forEach((k) => keySel.add(kref(k.L.id, snap(k.t + dt))));
      dropEmptyCheckpoint();
      refreshAll();
    },
  );
}
// drag on an empty part of the lanes: box-select keyframes (and their layers)
// Box-select on the timeline: drag on empty lane space, or hold Ctrl/Shift and drag from anywhere over the lanes
// (bars, keyframes, the song). Everything the box touches gets selected: layers (by their bar / hold line),
// their keyframes inside the box, and the song row. Then drag any selected bar to move them all in time.
$("timeline").addEventListener(
  "pointerdown",
  (e) => {
    if (e.button !== 0 || !S) return;
    const inLane = e.target.closest("#tl-rows .lane, #tl-audio .lane");
    if (!inLane) return;
    const mod = e.ctrlKey || e.metaKey || e.shiftKey;
    const empty = e.target.classList.contains("lane") || e.target.classList.contains("hold");
    if (!mod && !empty) return; // plain press on a bar / diamond / waveform: their own drag
    // keyframe diamonds handle Ctrl themselves (Ctrl+click adds / removes, dragging moves every selected keyframe);
    // a bar that's already selected drags the whole selection, Ctrl held or not
    if (e.target.closest(".dia[data-id]")) return;
    const bar = e.target.closest(".bar");
    if (mod && bar && sels.has(bar.dataset.id)) return;
    e.preventDefault();
    e.stopPropagation();
    tlMarquee(e, mod);
  },
  true,
);
function tlMarquee(e, add) {
  const box = document.createElement("div");
  box.className = "tlmarq";
  box.style.position = "fixed";
  document.body.appendChild(box);
  const a = [e.clientX, e.clientY];
  let moved = false;
  whileDragging(
    (m) => {
      if (Math.abs(m.clientX - a[0]) + Math.abs(m.clientY - a[1]) > 3) moved = true;
      Object.assign(box.style, {
        left: Math.min(a[0], m.clientX) + "px",
        top: Math.min(a[1], m.clientY) + "px",
        width: Math.abs(m.clientX - a[0]) + "px",
        height: Math.abs(m.clientY - a[1]) + "px",
      });
    },
    () => {
      const br = box.getBoundingClientRect();
      box.remove();
      if (!moved) {
        // a plain click on empty lane space clears the selection; Ctrl/Shift+click a bar toggles it
        const bar = e.target.closest(".bar, .hold .oe");
        if (add && bar?.dataset.id) select(bar.dataset.id, true);
        else if (add && e.target.closest("#tl-audio")) selAudio = !selAudio;
        else if (!add) (select(null), keySel.clear());
        return refreshAll();
      }
      const hit = (el) => {
        const q = el.getBoundingClientRect();
        return q.right >= br.left && q.left <= br.right && q.bottom >= br.top && q.top <= br.bottom;
      };
      if (!add) (keySel.clear(), (sels = new Set()), (selAudio = false));
      const ids = new Set();
      $("tl-rows").querySelectorAll(".trow[data-id]").forEach((row) => {
        if ([...row.querySelectorAll(".bar, .hold, .ftick")].some(hit)) ids.add(row.dataset.id);
      });
      $("tl-rows").querySelectorAll(".dia[data-id]").forEach((d) => {
        const q = d.getBoundingClientRect(), cx = q.left + q.width / 2, cy = q.top + q.height / 2;
        if (cx >= br.left && cx <= br.right && cy >= br.top && cy <= br.bottom) (keySel.add(kref(d.dataset.id, +d.dataset.t)), ids.add(d.dataset.id));
      });
      ids.forEach((i) => groupIds(i).forEach((g) => sels.add(g)));
      if (music() && hit($("wave"))) selAudio = true;
      sel = [...ids].at(-1) || [...sels].at(-1) || null;
      if (ids.size || selAudio) toast(`Selected ${ids.size} layer${ids.size === 1 ? "" : "s"}${selAudio ? " + the song" : ""}: drag any selected bar to move them together`);
      refreshAll();
    },
  );
}
// Delete with keyframes selected deletes those keyframes (not the layers)
function deleteSelectedKeys() {
  if (!keySel.size) return false;
  const picked = [...keySel].map((r) => r.split("|"));
  edit(() => {
    for (const [lid, kt] of picked) {
      const L = layer(lid);
      if (!L) continue;
      const t = +kt;
      for (const p of keyProps(L)) if (keyIndex(L, p, t) >= 0) {
        const keep = T;
        T = t;
        toggleKey(L, p);
        T = keep;
      }
    }
    keySel.clear();
  });
  return true;
}

// double-click a layer's name in the timeline to rename it there
function renameRow(id) {
  const span = $("tl-rows").querySelector(`.trow[data-id="${id}"] .lname`);
  if (!span) return;
  const inp = document.createElement("input");
  inp.type = "text";
  inp.className = "rename";
  const g = foldOf(layer(id)) && layer(id).group, name = g ? S.folds[g] : layer(id).name;
  inp.value = name;
  span.replaceWith(inp);
  inp.select();
  let over = false;
  const done = (keep) => {
    if (over) return;
    over = true;
    const v = inp.value.trim();
    if (keep && v && v !== name) edit(() => (g ? (S.folds[g] = v.slice(0, 80)) : (layer(id).name = v.slice(0, 80))));
    else renderTimeline();
  };
  inp.onkeydown = (e) => {
    e.stopPropagation();
    if (e.key === "Enter") done(true);
    if (e.key === "Escape") done(false);
  };
  inp.onblur = () => done(true);
  inp.onpointerdown = (e) => e.stopPropagation();
}
