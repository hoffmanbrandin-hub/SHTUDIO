// ------------------------------------------------------------------ 7. menus, shortcuts sheet, scrubby labels, timecode entry
fillIcons();
const press = (key, m = {}) => document.body.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, ...m }));
const C = { ctrlKey: true };
const toggle = (id) => ({
  chk: () => $(id).checked,
  run: () => (($(id).checked = !$(id).checked), $(id).dispatchEvent(new Event("change"))),
});
// Every action has one home. Each item: [label, shortcut, run] or [label, shortcut, null, {chk, run, when}]
// (chk: shows a tick; when: the item only shows while it's true, e.g. footage options on a scene with footage).
const MENUS = [
  ["File", [
    ["Save", "Ctrl+S", () => press("s", C)],
    ["Versions…", "", () => $("b-versions").click()],
    "-",
    ["Place picture or video…", "", () => $("f-image").click()],
    ["Add music…", "", () => $("a-music").click()],
    "-",
    ["Export…", "", () => $("b-export").click()],
    ["Send to CapCut", "", () => $("b-capcut").click()],
    ["Render", "", () => $("b-render").click()],
    "-",
    ["Link a Dolly take (exact camera)…", "", null, { chk: () => !!S.dolly, run: () => linkDolly() }],
    ["Start over on this footage…", "", () => startOver()],
    ["Close (back to home)", "", () => (location.href = "/")],
  ]],
  ["Edit", [
    ["Undo", "Ctrl+Z", () => press("z", C)],
    ["Redo", "Ctrl+Shift+Z", () => press("z", { ...C, shiftKey: true })],
    "-",
    ["Cut layers", "Ctrl+X", () => copyLayers(true)],
    ["Copy layers", "Ctrl+C", () => copyLayers()],
    ["Paste layers (any shot)", "Ctrl+V", () => pasteLayers()],
    ["Duplicate", "Ctrl+D", () => press("d", C)],
    ["Delete", "Del", () => press("Delete")],
    "-",
    ["Select all", "Ctrl+A", () => press("a", C)],
    ["Deselect", "Esc", () => press("Escape")],
    "-",
    ["Free transform", "Ctrl+T", () => press("t", C)],
  ]],
  ["Layer", [
    ["Bring forward", "Ctrl+]", () => press("]", C)],
    ["Send backward", "Ctrl+[", () => press("[", C)],
    ["Bring to front", "Ctrl+Shift+]", () => press("]", { ...C, shiftKey: true })],
    ["Send to back", "Ctrl+Shift+[", () => press("[", { ...C, shiftKey: true })],
    "-",
    ["Start at playhead", "Alt+[", () => press("[", { altKey: true })],
    ["End at playhead", "Alt+]", () => press("]", { altKey: true })],
    ["Trim start to playhead", "Q", () => trimSel("start")],
    ["Trim end to playhead", "W", () => trimSel("end")],
    ["Split at playhead", "Ctrl+Shift+D", () => splitSel()],
    "-",
    ["Combine into one row", "", () => combineSel()],
    ["Group", "Ctrl+G", () => press("g", C)],
    ["Ungroup", "Ctrl+Shift+G", () => press("g", { ...C, shiftKey: true })],
    ["Clip to layer below (mask)", "Ctrl+Alt+G", () => toggleClip()],
    ["Break flipbook into drawings", "", () => breakFlipbook()],
    "-",
    ["Hide / show", "Ctrl+3", () => press("3", C)],
    ["Lock / unlock", "Ctrl+L", () => press("l", C)],
    "-",
    ["Track to footage…", "M", () => startPointTrack(sel && layer())],
    ["Delete all trackers…", "", () => deleteAllTrackers()],
  ]],
  ["Animation", [
    ["Previous keyframe", "J", () => press("j")],
    ["Next keyframe", "K", () => press("k")],
    ["Keyframe all properties", "Shift+K", () => press("K", { shiftKey: true })],
    ["Easy ease", "F9", () => press("F9")],
    ["Copy keyframes", "Ctrl+Alt+C", () => copyKeys()],
    ["Paste keyframes at playhead", "Ctrl+Alt+V", () => pasteKeys()],
    "-",
    ["Record motion", "R", () => setRec(!recArmed)],
    ["Freeze frame here", "F", () => addFreeze(T)],
    "-",
    ["Add marker", "N", () => addMarker()],
    ["Mark the beats of the song", "", () => markBeats()],
    ["Clear beat markers", "", () => clearMarkers(true)],
    ["Clear all markers", "", () => clearMarkers(false)],
  ]],
  // (the coming FX browser grows out of this menu: callouts, exits & loops, filters, text animations, spotlight)
  ["Effects", [
    ["Layer effects…", "", () => openFxWin()],
    ["Spotlight (darken around a spot)", "", () => addSpotlight()],
    ["Go behind people & objects", "", null, { chk: () => selectedLayers().length > 0 && selectedLayers().every((L) => L.behind), when: () => hasFootage(), run: () => {
      const Ls = selectedLayers();
      if (!canGoBehind(Ls)) return toast("Select drawings that are stuck to a surface first: put a surface on a wall or floor (M), then set <b>Stick to</b> on the drawing.", 7000);
      goBehind(Ls, !Ls.every((L) => L.behind));
    } }],
    ["Heroes from Dolly (outline, glow, in front)…", "", () => openHeroes()],
    "-",
    ["Browse effects, callouts & icons", "", () => wins.get("fx").show()],
    ["Assets: callouts, animations, icons…", "", () => openAssets()],
  ]],
  ["Camera", [
    ...["Impact shake", "Zoom punch", "Slow push in", "Slow pull out", "Whip pan left", "Whip pan right", "Handheld drift", "Dutch tilt", "Straighten (undo tilt)"].map((n) => [n, "", () => addCamPreset(n)]),
    "-",
    ["Clear all camera moves", "", () => clearCamFx()],
  ]],
  ["View", [
    ["Fit frame", "0", () => press("0")],
    ["100%", "1", () => press("1")],
    ["Zoom in", "+", () => press("+")],
    ["Zoom out", "−", () => press("-")],
    "-",
    ["Show footage", "", null, { ...toggle("o-bg"), when: () => hasFootage() }],
    ["Show unfinished (40%)", "", null, toggle("o-ghost")],
    ["Onion skin", "", null, toggle("o-onion")],
    "-",
    ["Loop playback", "", null, toggle("o-loop")],
    ["Work area: start here", "I", () => workIn()],
    ["Work area: end here", "O", () => workOut()],
    ["Clear work area", "", () => setWork(null, null)],
    ["Fit timeline", "\\", () => press("\\")],
    "-",
    ["Rulers", "Ctrl+R", null, { chk: () => showRulers, run: () => setRulers(!showRulers) }],
    ["Guides", "Ctrl+;", null, { chk: () => showGuides, run: () => ((showGuides = !showGuides), draw()) }],
    ["Clear guides", "", () => ((guides = { x: [], y: [] }), saveGuides(), draw())],
    "-",
    ["Shot strip", "", null, { chk: () => stripOn, run: () => setStrip(!stripOn), when: () => !!video }],
    ["Hide / show panels", "Tab", () => press("Tab")],
    "-",
    ["Full tool set (Liquify, Animation Assist, Camera)", "", null, { chk: () => fullTools, run: () => setFullTools(!fullTools) }],
  ]],
  // (filled in by 22-windows.js: every window with its key, a tick when it's open, and Reset window layout)
  ["Window", []],
  ["Help", [["Start here (learn the basics)", "", () => openStart()], ["What's new…", "", () => $("whatsnew").showModal()], ["Keyboard shortcuts", "Ctrl+/", () => openKeys()]]],
];
const FULL_ONLY_MENUS = new Set(["Camera"]);
function buildMenus() {
  const bar = $("menus");
  bar.innerHTML = MENUS.map(
    ([name, items], mi) =>
      !fullTools && FULL_ONLY_MENUS.has(name) ? "" : `<div class="menu" data-m="${mi}"><button class="mt" tabindex="-1">${name}</button><div class="mlist">${items
        .map((it, ii) =>
          it === "-" ? "<hr>" : `<button class="mi" data-i="${ii}" ${it[3]?.when && !it[3].when() ? "hidden" : ""}><span>${it[0]}</span><span class="k">${it[1]}</span></button>`,
        )
        .join("")}</div></div>`,
  ).join("");
  const close = () => bar.querySelectorAll(".menu.open").forEach((m) => m.classList.remove("open"));
  const open = (m) => {
    close();
    m.classList.add("open");
    const items = MENUS[m.dataset.m][1];
    m.querySelectorAll(".mi").forEach((b) => {
      const it = items[b.dataset.i];
      b.classList.toggle("chk", !!(it[3]?.chk && it[3].chk()));
      b.hidden = !!(it[3]?.when && !it[3].when());
    });
  };
  bar.querySelectorAll(".menu").forEach((m) => {
    m.querySelector(".mt").onpointerdown = (e) => {
      e.preventDefault();
      m.classList.contains("open") ? close() : open(m);
    };
    m.onpointerenter = () => bar.querySelector(".menu.open") && !m.classList.contains("open") && open(m);
    m.querySelectorAll(".mi").forEach(
      (b) =>
        (b.onclick = () => {
          const it = MENUS[m.dataset.m][1][b.dataset.i];
          close();
          (it[2] || it[3].run)();
        }),
    );
  });
}
addEventListener("pointerdown", (e) => !e.target.closest("#menus") && $("menus").querySelectorAll(".menu.open").forEach((m) => m.classList.remove("open")));
addEventListener("keydown", (e) => e.key === "Escape" && $("menus").querySelectorAll(".menu.open").forEach((m) => m.classList.remove("open")), true);
buildMenus();
// Simple / Full tool set: Simple hides Liquify (Shift+W), Animation Assist and the Camera menu. Camera moves already in a
// scene still play and render; the Full set brings the menu back to change them.
function setFullTools(on) {
  fullTools = on;
  store.set("vg-fulltools", on ? "1" : "0");
  document.body.classList.toggle("simpletools", !on);
  if (!on) {
    if (tool === "liquify") setTool("select");
    if ($("p-assist").checked) ($("p-assist").checked = false), $("p-assist").dispatchEvent(new Event("change"));
  }
  buildMenus();
}
document.body.classList.toggle("simpletools", !fullTools);
// File ▸ Link a Dolly take: link a Deadlock Dolly take (exported with depth) so Surface trackers use the game's own camera
async function linkDolly() {
  if (S.dolly) {
    if (confirm(`Surface trackers use the Dolly camera from “${S.dolly.name || S.dolly.dir}”. Unlink it? (Trackers already placed keep their result.)`)) {
      edit(() => delete S.dolly);
      store.set("vg-nodolly:" + FOLDER, "1"); // (don't find it again by itself)
      if (trackPick) syncTrackBar();
      toast("Dolly take unlinked: new Surface trackers use normal tracking.");
    }
    return;
  }
  const path = prompt("The Dolly take's folder (the one with depth\\camera.json inside).\nUse its own video (Shot.mp4) as this scene's footage.", "");
  if (!path) return;
  const r = await post("/api/scene", { action: "dolly_link", path });
  if (r.error) return toast("⚠ " + esc(r.error), 8000);
  edit(() => (S.dolly = { dir: r.dir, frames: r.frames, name: r.name }));
  if (trackPick) syncTrackBar();
  if (offerReplace(r)) return;
  toast(`🎥 Linked Dolly take “${esc(r.name)}” (${r.frames} frames). Surface trackers (M) now use its camera: exact, no tracking.${r.note ? "<br>⚠ " + esc(r.note) : ""}`, r.note ? 10000 : 5000);
}
// opening a take's video: its camera and depth are found by themselves (the take it was copied from, in Dolly's folder)
async function findDolly() {
  if (!video || S.dolly || store.get("vg-nodolly:" + FOLDER)) return;
  const r = await post("/api/scene", { action: "dolly_find" });
  if (!r.dir || S.dolly) return;
  edit(() => (S.dolly = { dir: r.dir, frames: r.frames, name: r.name }));
  if (trackPick) syncTrackBar();
  if (!offerReplace(r)) toast(`🎥 Found the Dolly take “${esc(r.name)}” and linked it: walls and floors now use its exact camera and depth.`, 6000);
}
// surfaces tracked from the picture before the take was linked: one click puts them on the exact camera
const slippedSurfaces = () => (S.tracks || []).filter((k) => k.mode === "surface" && k.plane?.length && (k.quality || []).some((q) => q < 0.5));
function offerReplace(r) {
  const n = r.exr === false ? 0 : slippedSurfaces().length;
  if (n) toast(`🎥 Linked the Dolly take “${esc(r.name)}”. ${n} surface${n === 1 ? "" : "s"} here ${n === 1 ? "was" : "were"} tracked from the picture and slipped. <a href="#" id="dl-redo">Fix ${n === 1 ? "it" : "them"} with the exact camera</a>`, 0);
  return n > 0;
}
document.addEventListener("click", async (e) => {
  if (e.target.id !== "dl-redo") return;
  e.preventDefault();
  const list = slippedSurfaces().map((k) => k.id);
  let ok = 0, err = "";
  for (const id of list) {
    toast(`🎥 Placing surface ${ok + 1} of ${list.length} on the Dolly camera…`, 0);
    const r = await post("/api/scene", { action: "track", scene: S, track: id });
    const j = r.error ? r : await jobEnd(r.job);
    const res = j.error ? j : await post("/api/scene", { action: "track_result", track: id });
    if (res.error) err ||= res.error;
    else if (trackById(id)) edit(() => Object.assign(trackById(id), { plane: res.plane, quality: res.quality, anchors: {}, front: undefined })), clearPlaneCache(trackById(id)), ok++;
  }
  refreshAll();
  const again = list.filter((id) => trackById(id) && layersOn(trackById(id)).some((L) => L.behind));
  if (again.length && !err) return makeFront(again);
  toast(err ? `⚠ ${ok} of ${list.length} placed. ${esc(err)}` : `🎥 ${ok} surface${ok === 1 ? "" : "s"} on the Dolly camera ✓ No slips left.`, err ? 0 : 6000);
});
async function jobEnd(id, tick) {
  for (;;) {
    await new Promise((r) => setTimeout(r, 300));
    const st = await (await fetch("/api/state").catch(() => null))?.json().catch(() => null);
    const j = st?.jobs.find((x) => x.id === id);
    if (st && !j) return { error: "That was cut off. Try again." };
    if (j && j.status !== "downloading") return j;
    if (j) tick?.(j);
  }
}
// File ▸ Start over: an empty scene on the same footage (keeps the sound; Ctrl+Z or Versions bring it all back)
function startOver() {
  const n = S.layers.length, k = (S.tracks || []).length;
  if (!n && !k && !S.cam_fx && !S.camera) return toast("Nothing to clear: the scene is already empty.");
  if (!confirm(`Start over on this footage? This clears ${n} layer${n === 1 ? "" : "s"}, ${k} tracker${k === 1 ? "" : "s"} and any camera moves. The footage and sound stay. (Ctrl+Z or Versions bring it back.)`)) return;
  if (tool === "track") endTrackPick();
  edit(() => {
    S.layers = [];
    S.tracks = [];
    delete S.cam_fx;
    S.camera = null;
    selTrack = null;
    select(null);
  });
  trackPaths.clear();
  toast("Fresh start on this footage (Ctrl+Z to undo).");
}

// The sheet's Edit / Layer / Animation rows come straight from the menus, so the two never disagree.
const menuKeys = (name) => MENUS.find((m) => m[0] === name)[1].filter((x) => x !== "-" && x[1]).map((x) => [x[0], x[1]]);
const KEYS = [
  ["Tools", [["Select", "V"], ["Edit points / warp", "A"], ["Pen", "P / B"], ["Shape", "U"], ["Line (click, click…)", "L"], ["Text", "T"], ["Track tool (trackers)", "M"],
      ["Liquify (Full tool set)", "Shift+W"], ["Hand (pan)", "H / hold Space"], ["Pen size", "[  ]"], ["Warp radius", "[ ] (with A)"], ["QuickShape", "hold the pen still at the end of a stroke"]]],
  ["Playback", [["Play / pause", "Space"], ["Previous / next frame", "← / →"], ["10 frames", "Shift+← / →"], ["Start / end", "Home / End"], ["Work area start / end", "I / O"], ["Fit timeline", "\\"], ["Zoom timeline", "Ctrl+wheel"]]],
  ["View", [["Zoom", "wheel  ·  + / −"], ["Fit frame", "0 / Ctrl+0"], ["100%", "1 / Ctrl+1"], ["Hide / show panels", "Tab"], ["Rulers", "Ctrl+R"], ["Guides on / off", "Ctrl+;"], ["New guide", "drag out of a ruler"], ["Remove a guide", "drag it back to the ruler"]]],
  ["Edit", menuKeys("Edit")],
  ["Layer", menuKeys("Layer").concat([["Nudge", "↑ / ↓ (Shift: ×10)"]])],
  ["Animation", menuKeys("Animation").map(([a, k]) => [a === "Record motion" ? "Record motion (then drag a layer)" : a, k])],
  ["Transform box", [["Scale", "drag a corner"], ["Stretch", "drag a side (Shift: both)"], ["Skew", "Ctrl+drag a side"], ["Rotate", "drag the knob (Shift: 15°)"]]],
  ["Properties panel", [["Change a value", "drag its name left / right"], ["Finer / coarser", "Alt / Shift while dragging"]]],
];
function openKeys() {
  const winKeys = [...wins.values()].filter((w) => w.key).map((w) => [w.title, w.key]);
  $("keys-list").innerHTML = KEYS.concat(winKeys.length ? [["Windows", winKeys]] : []).map(
    ([h, rows]) =>
      `<h4>${h}</h4>` + rows.map(([a, k]) => `<div class="kr"><span>${a}</span><kbd>${esc(k)}</kbd></div>`).join(""),
  ).join("") + `<p class="hint" style="column-span:all">In a Chrome tab, Ctrl+T / Ctrl+1 / Ctrl+3 belong to Chrome: use the menus instead.</p>`;
  $("keys").showModal();
}
$("keys-close").onclick = () => $("keys").close();
addEventListener("keydown", (e) => {
  if (!(e.ctrlKey || e.metaKey) || isTyping(e.target)) return;
  if (e.key === "/") (e.preventDefault(), openKeys());
  else if (e.key.toLowerCase() === "r" && !e.shiftKey) (e.preventDefault(), setRulers(!showRulers));
  else if (e.key === ";") (e.preventDefault(), (showGuides = !showGuides), draw());
});

// Drag a property's name left/right to change it (like Adobe's scrubby sliders). One drag = one undo step.
for (const panel of [$("props"), $("fxwin")]) panel.addEventListener("pointerdown", (e) => {
  const lab = e.target.closest(".row > span:first-child");
  const inp = lab && lab.parentElement.querySelector(":scope > input[type=number]");
  if (!inp || e.button !== 0) return;
  e.preventDefault();
  const id = inp.id, v0 = +inp.value, step = +inp.step || 0.1, x0 = e.clientX, endRun = startUndoRun();
  document.body.style.cursor = "ew-resize";
  whileDragging(
    (m) => {
      const k = m.shiftKey ? 10 : m.altKey ? 0.1 : 1;
      const v = +(v0 + Math.round((m.clientX - x0) / 3) * step * k).toFixed(4);
      const el = $(id);
      if (el && +el.value !== v) {
        el.value = v;
        el.dispatchEvent(new Event("change"));
      }
    },
    () => {
      document.body.style.cursor = "";
      endRun();
    },
  );
});

for (const panel of [$("props"), $("fxwin")]) panel.addEventListener("pointerdown", (e) => {
  const sl = e.target.closest(".sl");
  if (!sl || e.button !== 0) return;
  e.preventDefault();
  const id = sl.dataset.for, lo = +sl.dataset.min, hi = +sl.dataset.max, endRun = startUndoRun();
  const doc = winDoc(sl); // (the panel may be popped out into its own window)
  const set = (m) => {
    const bar = doc.querySelector(`.sl[data-for="${id}"]`) || sl, r = bar.getBoundingClientRect();
    const el = $(id);
    if (!el) return;
    const step = +el.step || 0.01;
    const v = +(Math.round((lo + clamp((m.clientX - r.left) / r.width, 0, 1) * (hi - lo)) / step) * step).toFixed(4);
    if (+el.value === v) return;
    el.value = v;
    el.dispatchEvent(new Event("change", { bubbles: true }));
  };
  set(e);
  whileDragging(set, endRun);
});
