
// ------------------------------------------------------------------ 19. workflow: markers, beats, work area, align
// Ideas from After Effects (composition markers, the work area, Align), Premiere (beat markers) and Figma / Jitter
// (align + distribute). Markers live in the scene (S.markers: [{t, label, beat?}], scene time); the work area is a
// viewing aid, kept per scene in this browser.

// ---- markers
const markers = () => S.markers || [];
function addMarker(t = T, label = "") {
  t = snap(t);
  if (markers().some((m) => near(m.t, t))) return toast("There's already a marker here.");
  edit(() => (S.markers = [...markers(), { t, label }].sort((a, b) => a.t - b.t)));
  toast(`Marker at ${timecode(t)}. Double-click it on the ruler to name it; right-click to delete. Things snap to it.`);
}
function renameMarker(i) {
  const m = markers()[i];
  if (!m) return;
  const v = prompt("Marker name:", m.label || "");
  if (v !== null) edit(() => (S.markers[i].label = v.slice(0, 40)));
}
function deleteMarker(i) {
  edit(() => {
    S.markers = markers().filter((_, j) => j !== i);
    if (!S.markers.length) delete S.markers;
  });
}
function clearMarkers(beatsOnly) {
  const n = markers().filter((m) => !beatsOnly || m.beat).length;
  if (!n) return toast(beatsOnly ? "No beat markers." : "No markers.");
  edit(() => {
    S.markers = markers().filter((m) => beatsOnly && !m.beat);
    if (!S.markers.length) delete S.markers;
  });
  toast(`${n} marker${n > 1 ? "s" : ""} removed (Ctrl+Z to undo).`);
}
// the song's beats as markers (bar starts bigger): pop things in on the beat, cut on the downbeat
async function markBeats() {
  const m = music();
  if (!m) return toast("Add a song first (the + on the sound row), then mark its beats.");
  toast("Listening for the beat…", 0);
  const r = await post("/api/scene", { action: "beats", scene: S });
  if (r.error) return toast("⚠ " + esc(r.error));
  if (music()?.src !== m.src) return toast("The song was changed or removed in the meantime.");
  const end = maxT(), down = new Set((r.downbeats || []).map((t) => t.toFixed(3)));
  const beats = r.beats
    .map((t) => ({ t: snap(t - music().start_at), beat: down.has(t.toFixed(3)) ? 2 : 1, label: "" }))
    .filter((b) => b.t >= 0 && b.t <= end);
  if (!beats.length) return toast("The song's beats are all outside the scene (drag the green waveform to line it up).");
  edit(() => (S.markers = [...markers().filter((x) => !x.beat), ...beats].sort((a, b) => a.t - b.t)));
  toast(`♪ ${r.bpm} BPM: ${beats.length} beats marked (bar starts taller). Draw-ons, keys and ends snap to them.`, 6000);
}
// ruler: click a marker = go there, double-click = rename, right-click = rename / delete
$("ruler").addEventListener(
  "pointerdown",
  (e) => {
    const mk = e.target.closest(".mk");
    if (!mk || e.button !== 0) return;
    e.stopPropagation();
    stop();
    seek(markers()[+mk.dataset.mk].t);
  },
  true,
);
$("ruler").addEventListener("dblclick", (e) => {
  const mk = e.target.closest(".mk");
  if (mk) renameMarker(+mk.dataset.mk);
});
$("ruler").addEventListener("contextmenu", (e) => {
  const mk = e.target.closest(".mk");
  if (!mk) return;
  const i = +mk.dataset.mk;
  ctxMenu(e, [
    ["Rename marker…", "", () => renameMarker(i)],
    ["Delete marker", "", () => deleteMarker(i)],
    "-",
    ["Clear beat markers", "", () => clearMarkers(true)],
    ["Clear all markers", "", () => clearMarkers(false)],
  ]);
});
function markersHtml() {
  return markers()
    .map((m, i) =>
      m.t < tl.t0 - 1e-6 || m.t > tl.t0 + tl.span + 1e-6
        ? ""
        : `<div class="mk ${m.beat ? (m.beat === 2 ? "beat bar" : "beat") : ""}" data-mk="${i}" style="left:${laneX(m.t)}px" title="${m.beat ? "beat" : "marker"} at ${timecode(m.t)}${m.label ? ": " + esc(m.label) : ""}">${m.label && !m.beat ? `<span>${esc(m.label)}</span>` : ""}</div>`,
    )
    .join("");
}

// ---- work area: playback loops over just this part (I = start here, O = end here)
let work = store.json(`vg-work:${FOLDER}/${GRAB}`, null);
if (!Array.isArray(work) || work.length !== 2 || !(work[1] > work[0])) work = null;
// the work area while it's inside the scene (a shot trimmed shorter, or a shorter length, can leave it past the end:
// then playback plays it all, instead of jumping past the end every frame)
const workNow = () => (work && work[0] < S.duration - 1e-6 ? work : null);
function setWork(a, b) {
  work = a != null && b != null && b - a >= 1 / fps() ? [snap(a), snap(b)] : null;
  work ? store.set(`vg-work:${FOLDER}/${GRAB}`, JSON.stringify(work)) : store.remove(`vg-work:${FOLDER}/${GRAB}`);
  renderTimeline();
  if (work) toast(`Work area ${timecode(work[0])} → ${timecode(work[1])}: playback loops over just this. View ▸ Clear work area to play it all.`);
}
function workIn() {
  const b = work ? work[1] : maxT();
  setWork(T, T < b - 1 / fps() ? b : Math.min(maxT(), T + 2));
}
function workOut() {
  const a = work ? work[0] : 0;
  setWork(T > a + 1 / fps() ? a : Math.max(0, T - 2), T);
}
const workHtml = () =>
  work ? `<div class="warea" style="left:${laneX(work[0])}px;width:${Math.max(2, laneX(work[1]) - laneX(work[0]))}px" title="Work area: playback loops here (View ▸ Clear work area)"></div>` : "";

// ---- align + distribute (several selected): to their combined box, or to the frame
function alignSel(how, toFrame) {
  const Ls = selectedLayers().filter((L) => !L.locked);
  const bs = Ls.map((L) => [L, bbox(L, T)]).filter(([, b]) => b);
  if (!bs.length) return;
  const all = toFrame
    ? [0, 0, S.width, S.height]
    : [Math.min(...bs.map(([, b]) => b[0])), Math.min(...bs.map(([, b]) => b[1])), Math.max(...bs.map(([, b]) => b[2])), Math.max(...bs.map(([, b]) => b[3]))];
  edit(() => {
    if (how === "dh" || how === "dv") {
      // distribute: equal gaps between their centres, first and last stay put
      const ax = how === "dh" ? 0 : 1;
      const sorted = bs.map(([L, b]) => [L, (b[ax] + b[ax + 2]) / 2]).sort((p, q) => p[1] - q[1]);
      if (sorted.length < 3) return;
      const c0 = sorted[0][1], step = (sorted.at(-1)[1] - c0) / (sorted.length - 1);
      sorted.forEach(([L, c], i) => {
        const d = c0 + step * i - c;
        moveLayer(L, ax ? 0 : (d / S.width) * 100, ax ? (d / S.height) * 100 : 0);
      });
      return;
    }
    for (const [L, b] of bs) {
      const dx = { l: all[0] - b[0], c: (all[0] + all[2]) / 2 - (b[0] + b[2]) / 2, r: all[2] - b[2] }[how] ?? 0;
      const dy = { t: all[1] - b[1], m: (all[1] + all[3]) / 2 - (b[1] + b[3]) / 2, b: all[3] - b[3] }[how] ?? 0;
      moveLayer(L, (dx / S.width) * 100, (dy / S.height) * 100);
    }
  });
}
const ALIGN_BTNS = [
  ["l", "⇤", "Align left edges"], ["c", "↔", "Align centres (horizontally)"], ["r", "⇥", "Align right edges"],
  ["t", "⤒", "Align top edges"], ["m", "↕", "Align middles (vertically)"], ["b", "⤓", "Align bottom edges"],
  ["dh", "⋯", "Distribute: equal spacing left to right (3 or more)"], ["dv", "⋮", "Distribute: equal spacing top to bottom (3 or more)"],
];
const alignRow = () =>
  row("Align", `<span class="kbtns alignbtns">${ALIGN_BTNS.map(([k, s, t]) => `<button data-align="${k}" title="${t}">${s}</button>`).join("")}</span>`) +
  row("", `<label class="chk"><input type="checkbox" id="mu-alignframe" ${store.get("vg-alignframe") === "1" ? "checked" : ""}> to the frame</label>`);
$("props").addEventListener("click", (e) => {
  const b = e.target.closest("[data-align]");
  if (b) alignSel(b.dataset.align, $("mu-alignframe")?.checked);
});
$("props").addEventListener("change", (e) => e.target.id === "mu-alignframe" && store.set("vg-alignframe", e.target.checked ? "1" : "0"));
