
// ------------------------------------------------------------------ 21. workspace: shot strip, context dock, selection bar, slips
// The layout is built around the routine: shots across the top (one at a time, each on to CapCut), one panel on the
// right whose top changes with the tool, a small bar over the selection for the everyday moves, and orange ticks
// where a tracker slipped. Tab hides the panels.

// ---- context dock: the tool's settings live at the top of the Settings window (22), docked on the right by default
document.body.classList.add("dock");

// ---- shot strip
const strip = document.createElement("div");
strip.id = "shotstrip";
strip.hidden = true;
$("work").before(strip);
const SHOT_STATUS = { raw: "raw", tracked: "tracked", animating: "animating", capcut: "in CapCut", changed: "changed since CapCut" };
let stripOn = store.get("vg-strip") !== "0";
function renderStrip() {
  if (wins.get("start")?.isOpen()) renderStart(); // (its "split" and "CapCut" steps go by the shots)
  if (shotDrag?.on) return; // (not under a shot being dragged)
  strip.hidden = !(video && shotInfo && stripOn);
  if (strip.hidden) return;
  const shots = shotInfo.shots;
  const i = shots.findIndex((x) => x.current);
  const next = shots[i + 1];
  const pic = (x) =>
    x.thumb ? `<img alt="" src="/files/${[FOLDER, "grabs", x.grab, "thumb.jpg"].map(encodeURIComponent).join("/")}?v=${Math.round(x.start * 1000)}" />` : "";
  strip.innerHTML =
    `<div class="shots">` +
    shots
      .map(
        (x, n) =>
          `<button type="button" class="shot ${x.current ? "cur" : ""}" data-grab="${esc(x.grab)}" title="${x.current ? "This shot (right-click: split it)" : "Open this shot"} · drag to change the order · ${fmtSrc(x.start)} – ${fmtSrc(x.end)}">` +
          `<span class="pic">${pic(x)}<span class="len">${(x.end - x.start).toFixed(1)}s</span></span>` +
          `<span class="nm"><b>${String(n + 1).padStart(2, "0")}</b> ${esc(x.name)}</span><span class="st ${x.status}">${SHOT_STATUS[x.status] || ""}</span></button>`,
      )
      .join("") +
    `<button type="button" class="shot add" id="ss-new" title="New shot, starting where this one ends">＋ Add shot</button></div>` +
    `<div class="acts"><span class="hint">${shots.filter((x) => x.status === "capcut").length} of ${shots.length} in CapCut</span>` +
    `<button type="button" class="go" id="ss-capcut" title="Send this shot to CapCut: into a project you have, or a new one">Send this shot to CapCut</button>` +
    (shots.length > 1 ? `<button type="button" id="ss-all" title="Every shot, in this order, into one CapCut project">Send all</button>` : "") +
    `<button type="button" id="ss-next">${next ? "Next shot ▶" : "＋ Next shot"}</button></div>`;
  strip.querySelectorAll(".shot[data-grab]").forEach((b) => (b.onclick = () => !b.classList.contains("cur") && goShot(b.dataset.grab)));
  strip.querySelectorAll(".shot[data-grab]").forEach((b) => (b.oncontextmenu = (e) => shotMenu(e, b.dataset.grab)));
  $("ss-new").onclick = newShot;
  $("ss-capcut").onclick = () => $("b-capcut").click();
  if ($("ss-all")) $("ss-all").onclick = () => openCapcut(true);
  $("ss-next").onclick = () => (next ? goShot(next.grab) : newShot());
  strip.querySelector(".shot.cur")?.scrollIntoView({ block: "nearest", inline: "nearest" });
}
function setStrip(on) {
  stripOn = on;
  store.set("vg-strip", on ? "1" : "0");
  renderStrip();
}
// the shot's status changes as you work: check again after a save, an export, or coming back to the window
const restrip = () => video && refreshShotName();
addEventListener("focus", restrip);

// ---- selection bar: stick to / exit / loop / split / duplicate / delete, just above what's selected
const selbar = document.createElement("div");
selbar.id = "selbar";
selbar.hidden = true;
$("viewport").append(selbar);
let selbarKey = "";
function selbarHtml(Ls) {
  const same = (f) => (new Set(Ls.map(f)).size === 1 ? f(Ls[0]) : "__mixed");
  const fo = same((L) => followOf(L) || "");
  const ex = same((L) => L.exit?.mode || "");
  const lo = same((L) => L.loopfx?.mode || "");
  const mixed = (v) => (v === "__mixed" ? `<option value="__mixed" selected>(mixed)</option>` : "");
  const opts = (o, cur, none) => `<option value="">${none}</option>` + Object.entries(o).map(([v, n]) => `<option value="${v}" ${v === cur ? "selected" : ""}>${n}</option>`).join("");
  return (
    `<label title="Stick to: pin to the camera move or a tracker">⌖ <select id="sb-follow">${mixed(fo)}${followOptions(fo === "__mixed" ? "__none" : fo)}</select></label>` +
    `<label title="Exit: plays just before it ends">Exit <select id="sb-exit">${mixed(ex)}${opts(EXITS, ex, "none")}</select></label>` +
    `<label title="Loop: keeps it moving">Loop <select id="sb-loop">${mixed(lo)}${opts(LOOPS, lo, "none")}</select></label>` +
    (canGoBehind(Ls) ? `<button type="button" id="sb-behind" class="${Ls.every((L) => L.behind) ? "on" : ""}" title="Go behind whatever is in front of the surface: people, pillars, furniture (uses the Dolly take's depth)">Behind</button>` : "") +
    (Ls.length > 1 && !foldOf(Ls[0]) ? `<button type="button" id="sb-combine" title="Combine them into one row on the timeline (they stay editable: open the row with its arrow)">Combine</button>` : "") +
    `<button type="button" id="sb-split" title="Split at the playhead (Ctrl+Shift+D)">Split</button>` +
    `<button type="button" id="sb-dup" title="Duplicate (Ctrl+D)">Duplicate</button>` +
    `<button type="button" id="sb-del" title="Delete">Delete</button>`
  );
}
function wireSelbar() {
  const Ls = () => selectedLayers();
  $("sb-follow").onchange = (e) => e.target.value !== "__mixed" && edit(() => Ls().forEach((L) => repin(L, e.target.value || null)));
  $("sb-exit").onchange = (e) =>
    e.target.value !== "__mixed" && edit(() => Ls().forEach((M) => (e.target.value ? (M.exit = { mode: e.target.value, dur: M.exit?.dur || 0.5 }) : delete M.exit)));
  $("sb-loop").onchange = (e) =>
    e.target.value !== "__mixed" &&
    edit(() => Ls().forEach((M) => (e.target.value ? (M.loopfx = { amt: 1, speed: e.target.value === "spin" ? 0.25 : 1, ...(M.loopfx || {}), mode: e.target.value }) : delete M.loopfx)));
  if ($("sb-behind")) $("sb-behind").onclick = () => goBehind(Ls(), !Ls().every((L) => L.behind));
  if ($("sb-combine")) $("sb-combine").onclick = () => combineSel();
  $("sb-split").onclick = () => splitSel();
  $("sb-dup").onclick = () => duplicate();
  $("sb-del").onclick = () => removeSel();
}
let selbarSize = null; // [width, height] of the bar as last built
let selbarHeld = false; // (a pointer is down on the canvas: out of the way while dragging)
cv.addEventListener("pointerdown", () => ((selbarHeld = true), (selbar.hidden = true)));
for (const ev of ["pointerup", "pointercancel"]) addEventListener(ev, () => selbarHeld && ((selbarHeld = false), draw()));
function placeSelbar() {
  const Ls = tool === "select" && !playing && !selbarHeld && !rendering && !document.body.classList.contains("nopanels") ? selectedLayers().filter((L) => !L.locked) : [];
  const boxes = Ls.map((L) => bbox(L, T)).filter(Boolean);
  if (!boxes.length) return void (selbar.hidden = true);
  // what the bar's buttons depend on, as one plain string (built every draw, so kept cheap)
  let key = S.camera ? "c" : "-";
  for (const L of Ls) key += `|${L.id} ${followOf(L)} ${L.behind} ${!!foldOf(L)} ${L.exit?.mode} ${L.loopfx?.mode}`;
  for (const k of S.tracks || []) key += `|${k.id} ${k.name}${k.motion || k.plane ? "+" : ""}`; // (names: the Stick to list shows them)
  if (key !== selbarKey || !selbar.childElementCount) {
    selbarKey = key;
    selbar.innerHTML = selbarHtml(Ls);
    wireSelbar();
    selbarSize = null;
  }
  selbar.hidden = false;
  // its size is measured once per rebuild, and the viewport's is the canvas's: reading them on every draw forced
  // a page layout every frame
  if (!selbarSize || !selbarSize[0]) selbarSize = [selbar.offsetWidth, selbar.offsetHeight];
  const k = view.s / dpr();
  const x0 = Math.min(...boxes.map((b) => b[0])) * k + view.ox / dpr(),
    x1 = Math.max(...boxes.map((b) => b[2])) * k + view.ox / dpr();
  const y0 = Math.min(...boxes.map((b) => b[1])) * k + view.oy / dpr(),
    y1 = Math.max(...boxes.map((b) => b[3])) * k + view.oy / dpr();
  const vw = cv.width / dpr(), vh = cv.height / dpr();
  const [w, h] = selbarSize;
  const top = y0 - h - 34 > 4 ? y0 - h - 34 : Math.min(vh - h - 4, y1 + 34); // above it (clear of the rotate knob), else below
  const left = Math.max(4, Math.min(vw - w - 4, (x0 + x1) / 2 - w / 2)) + "px", tp = Math.max(4, top) + "px";
  if (selbar.style.left !== left) selbar.style.left = left; // (only changes are written: no style work on a still frame)
  if (selbar.style.top !== tp) selbar.style.top = tp;
}

// ---- slips: orange ticks on a pinned layer's row where its tracker slipped (its match quality fell below half).
// Click one: the playhead goes there with that tracker open in the Track tool, ready to fix.
function slipHtml(L) {
  const k = L.follow && trackById(L.follow);
  if (!k || !Array.isArray(k.quality) || !k.quality.length) return "";
  const a = Math.max(startOf(L), L.in ?? 0), b = L.out ?? Infinity;
  const out = [];
  let run = -1;
  k.quality.forEach((q, i) => {
    if (q < 0.5 && run < 0) run = i;
    if ((q >= 0.5 || i === k.quality.length - 1) && run >= 0) {
      const t = sceneT(k.start + run / fps());
      if (t >= a - 1e-6 && t <= b && out.length < 40)
        out.push(`<div class="slip" data-slip="${k.id}" data-t="${t.toFixed(4)}" style="left:${laneX(t)}px" title="⌖ ${esc(k.name)} slipped here (${t.toFixed(2)}s): click to fix it"></div>`);
      run = -1;
    }
  });
  return out.join("");
}
$("tl-rows").addEventListener(
  "pointerdown",
  (e) => {
    const s = e.target.closest(".slip");
    if (!s) return;
    e.preventDefault();
    e.stopPropagation();
    stop();
    seek(+s.dataset.t);
    const L = trackById(s.dataset.slip) && S.layers.find((M) => M.follow === s.dataset.slip);
    if (!L) return;
    startPointTrack(L); // (the Track tool, with this tracker open)
    toast("Drag the corners where it slipped, then Re-track with this fix.");
  },
  true,
);

// ---- Tab: hide / show the docked panels (the frame gets the room; floating and popped-out windows stay)
addEventListener("keydown", (e) => {
  if (e.key !== "Tab" || e.ctrlKey || e.altKey || e.metaKey || !S || isTyping(e.target) || document.querySelector("dialog[open]")) return;
  e.preventDefault();
  document.body.classList.toggle("nopanels");
  draw();
});
