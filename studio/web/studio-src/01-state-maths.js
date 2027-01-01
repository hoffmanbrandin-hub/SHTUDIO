// Studio: draw poses, the Studio fills in every frame between; the same code draws the preview AND every frame of
// a render (renderer.py only encodes what this page draws).
//
// One ES module, kept as ordered parts in web/studio-src/ (the app joins them into /static/studio.js):
//   01 state + maths (studio-core.mjs: the keyframe maths, cross-checked with scene.py)
//   02 drawing: layers, the preview frame, drawContent (shared by preview and render)
//   03 lock-on tracks, selection        04 tools: select/move, pen (+ QuickShape), text, image, Record motion
//   05 keyframes, one-click styles      06 properties panel        07 timeline (+ scroll/zoom bar)
//   08 playback + sound                 09 keyboard, saving, versions, rendering, export, CapCut
//   10 menus + shortcuts sheet          11 right-click menus, copy/paste keys, folding, panel sizes
//   12 curve editor                     13 timecode entry, startup
//   14-18 effects window, procreate set, track/picture/assets, perspective, shots   19 markers, beats, work area, align
import { getStroke } from "/assets/perfect-freehand.mjs";
import { ICON, fillIcons } from "/static/icons.mjs";
import { runPasses } from "/static/fxgl.mjs";
import FX from "/static/filters.json" with { type: "json" };
import {
  EASES,
  EASE_NAMES,
  apply,
  camMat,
  cumlen,
  cutAt,
  ease,
  invert,
  localMat,
  pointsAt,
  dashRuns,
  state as keyState,
  transformFn,
  valueAt,
  autoDuration,
  parseCurve,
  bezierEase,
  MAX_LENGTH,
  trackMat,
} from "/static/studio-core.mjs";

// Panels can be popped out into their own browser windows (22-windows.js): $() looks there too, so every panel's
// code keeps finding its own fields wherever the panel lives.
const popDocs = new Set(); // the documents of the popped-out windows that are open
const $ = (id) => document.getElementById(id) || popFind(id);
function popFind(id) {
  for (const d of popDocs) {
    const el = d.getElementById(id);
    if (el) return el;
  }
  return null;
}
// Page-wide listeners that panels need (blur after a click, the wheel over dropdowns, curve buttons, a drag in
// progress): onDocs / onWins add them to this page AND to every popped-out window, now and later.
const winHooks = []; // [on "doc" | "win", type, fn, options]
function onDocs(type, fn, opts) {
  document.addEventListener(type, fn, opts);
  winHooks.push(["doc", type, fn, opts]);
  for (const d of popDocs) d.addEventListener(type, fn, opts);
}
function onWins(type, fn, opts) {
  addEventListener(type, fn, opts);
  winHooks.push(["win", type, fn, opts]);
  for (const d of popDocs) d.defaultView?.addEventListener(type, fn, opts);
}
// every browser window the Studio lives in: this one and the popped-out ones (a drag follows the pointer in all)
const allWindows = () => [window, ...[...popDocs].map((d) => d.defaultView).filter(Boolean)];
const winDoc = (node) => node?.ownerDocument || document; // the document a panel's node lives in right now
// Windows (22): id -> { id, el, body, show, hide, toggle, isOpen, popOut, dockTo, setTitle }
const wins = new Map();
// is a window's panel really on screen? (open, and not folded down to its title bar)
const winShown = (id) => !!wins.get(id)?.isOpen() && !wins.get(id).el.classList.contains("shut");
// refreshAll() and seek() call these; with a window id, only while that window's panel shows (showing / unfolding
// one refreshes it with "show", so it catches up then)
const winRefreshers = [];
const addWinRefresh = (fn, id) => void winRefreshers.push([fn, id]);
function runWinRefresh(why) {
  for (const [fn, id] of winRefreshers) {
    if (id && !winShown(id)) continue;
    try {
      fn(why);
    } catch (err) {
      reportBug(err);
    }
  }
}
const esc = (s) =>
  String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const Q = new URLSearchParams(location.search);
const FOLDER = Q.get("folder") || "";
const GRAB = Q.get("grab") || "";
const SENDER = Q.get("send") === "1" && parent !== window; // a hidden copy drawing one shot of "Send all shots" (29)
let shotInfo = null; // (18) {shots, video_length, max}
let senderReady = false, senderFailed = false, lastSent = null; // (29; lastSent: the last CapCut send's answer)
const fileUrl = (rel) =>
  "/files/" + encodeURIComponent(FOLDER) + "/" + rel.split("/").map(encodeURIComponent).join("/");
const PROPS = ["x", "y", "scale", "rot", "opacity", "sx", "sy", "kx", "ky", "tx", "ty"];
const FONTS = [
  "Montserrat-ExtraBold.ttf",
  "Anton-400.ttf",
  "Bangers-400.ttf",
  "BebasNeue-400.ttf",
  "Caveat-700.ttf",
  "GochiHand-400.ttf",
  "Kalam-700.ttf",
  "LuckiestGuy-Regular.ttf",
  "Oswald-700.ttf",
  "PatrickHand-400.ttf",
  "PermanentMarker-400.ttf",
  "RockSalt-400.ttf",
];

// ------------------------------------------------------------------ 1. state
let S = null; // the scene
let frames = 0; // how many footage frames the grab has (image-frame grabs)
let video = null; // {file, start, end} when the footage is a video file (🎬 studio on a whole video)
const hasFootage = () => frames > 0 || !!video;
let T = 0; // playhead, seconds
let sel = null; // the selected layer's id (with several selected: the last one clicked)
let sels = new Set(); // every selected layer id (Ctrl/Shift+click adds or removes)
let selTrack = null; // the selected old-style area track id (its panel shows instead of a layer's)
let tool = "select";
// Browser storage that can't break the page: blocked, full or corrupted storage just means the defaults
const store = {
  get(k, d = null) {
    try {
      const v = localStorage.getItem(k);
      return v === null ? d : v;
    } catch {
      return d;
    }
  },
  set(k, v) {
    if (SENDER) return true; // (its window sizes and choices aren't yours)
    try {
      localStorage.setItem(k, v);
      return true;
    } catch {
      return false; // (full: browser storage holds about 5 MB)
    }
  },
  remove(k) {
    try {
      localStorage.removeItem(k);
    } catch {}
  },
  json(k, d) {
    try {
      const v = JSON.parse(localStorage.getItem(k));
      return v ?? d;
    } catch {
      return d;
    }
  },
};
// Simple tool set (the default) hides the extras: Liquify, Animation Assist and the Camera menu (View ▸ Full tool set)
let fullTools = store.get("vg-fulltools") === "1";
let playing = false;
let dirty = false;
const undo = [];
const redo = [];

// Never throws: a stopped app or an odd answer comes back as { error } like any other failure, so every caller's
// "if (r.error) toast(...)" covers it and no button is left looking dead.
async function post(path, data) {
  let r;
  try {
    r = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ folder: FOLDER, grab: GRAB, ...data }),
    });
  } catch {
    return { error: "Shtudio isn't answering. Is its black window still open? (Start it again with start-shtudio.bat.)" };
  }
  try {
    return await r.json();
  } catch {
    return { error: `Shtudio answered ${r.status} without details.` };
  }
}
// anything unexpected: a message on screen (and in the console) instead of a silently dead button
addEventListener("unhandledrejection", (e) => reportBug(e.reason));
addEventListener("error", (e) => e.error && reportBug(e.error));
// While a mouse button is held on the canvas, the timeline or a panel (a drag, a stroke, a brush, a trim, a slider),
// keys that change or swap out the layers wait until it's let go. Ctrl+Z or Delete mid-drag used to pull the scene
// out from under the drag: errors on every move, and the move lost. (Registered first, so it runs before every other key handler.)
let pointerHeld = false, heldOnRuler = false;
onWins("pointerdown", (e) => {
  pointerHeld = !!e.target.closest?.("#viewport, #timeline, #side, .win, .dockcol");
  heldOnRuler = !!e.target.closest?.("#ruler"); // (scrubbing the playhead: nothing to pull out from under)
}, true);
for (const ev of ["pointerup", "pointercancel"]) onWins(ev, () => (pointerHeld = false), true);
addEventListener("blur", () => (pointerHeld = false)); // (the window losing focus; not capture, so not every field's blur)
addEventListener("keydown", (e) => {
  if (!pointerHeld || e.target.closest?.("input, textarea, select")) return;
  const k = e.key.toLowerCase(), mod = e.ctrlKey || e.metaKey;
  // (also trim Q / W, marker N, freeze F, Shift+K, F9 and the ↑ ↓ nudge, which landed an undo step half way through a drag, except while just
  // scrubbing the ruler; and Tab, which resized the frame under the pointer)
  const plain = !mod && !e.altKey && (k === "tab" || (!heldOnRuler && ["q", "w", "n", "f", "k", "f9", "arrowup", "arrowdown"].includes(k)));
  if (k === "delete" || k === "backspace" || plain || (mod && "zyxvdgj[]3l".includes(k)) || (e.altKey && (k === "[" || k === "]")))
    (e.preventDefault(), e.stopImmediatePropagation());
}, true);
function reportBug(err) {
  const msg = String(err?.message || err || "unknown").slice(0, 160);
  console.error("Shtudio:", err);
  if (typeof toast === "function" && $("toast")) toast(`⚠ Something went wrong: ${esc(msg)}. Your work is autosaved; Ctrl+Z undoes the last step.`, 7000);
}
function toast(html, ms = 3500) {
  const el = $("toast");
  el.innerHTML = html;
  el.hidden = false;
  clearTimeout(toast.t);
  if (ms) toast.t = setTimeout(() => (el.hidden = true), ms);
}
const layer = (id = sel) => S.layers.find((l) => l.id === id);
const newId = () => Math.random().toString(16).slice(2, 10);
const fps = () => S.fps;
const snap = (t) => Math.round(t * fps()) / fps(); // keep times on whole frames
// ---- Freeze frames: S.freezes = [{ at, dur }] (scene seconds, sorted, apart). During one the footage holds the
// frame at `at` (and its trackers hold too); after it the footage carries on where it stopped.
// Layers live in scene time; footage and trackers live in footage time: footT() turns one into the other.
const freezeList = () => S.freezes || [];
let selFreeze = null; // the clicked freeze frame's `at` (Delete removes it)
// ---- Speed (27): S.retime = { splits: [footage s], speeds: [x], eases: ["hold" | "ramp"], rate } plays each section of
// the footage faster or slower. Scene time -> (freezes) -> retimed time -> (speed) -> footage time. Same sums as
// scene.py's _retime_segs / retimed / raw_t: pieces [a, b, qa, qb, Ra], q = 1/speed going straight from qa to qb.
const RAMP_MAX = 0.5;
let rtSegCache = { key: null, segs: null };
function retimeSegs(rt = S.retime) {
  if (!rt) return null;
  const key = JSON.stringify(rt);
  if (rtSegCache.key === key) return rtSegCache.segs;
  const sp = rt.splits, q = rt.speeds.map((v) => 1 / v), segs = [];
  let cur = 0;
  sp.forEach((s, j) => {
    const prev = s - (j ? sp[j - 1] : 0), nxt = j + 1 < sp.length ? sp[j + 1] - s : 1e9;
    const w = rt.eases[j] === "ramp" ? Math.min(RAMP_MAX, 0.25 * prev, 0.25 * nxt) : 0;
    if (s - w > cur) segs.push([cur, s - w, q[j], q[j]]);
    if (w > 0) segs.push([s - w, s + w, q[j], q[j + 1]]);
    cur = s + w;
  });
  segs.push([cur, Infinity, q.at(-1), q.at(-1)]);
  let r = 0;
  for (const g of segs) (g.push(r), g[1] < Infinity && (r += ((g[1] - g[0]) * (g[2] + g[3])) / 2));
  rtSegCache = { key, segs };
  return segs;
}
// footage seconds -> retimed seconds, and back
function retimedT(f, rt = S.retime) {
  const segs = retimeSegs(rt);
  if (!segs) return f;
  if (f <= 0) return f * segs[0][2];
  for (const [a, b, qa, qb, ra] of segs)
    if (f <= b) {
      const d = f - a;
      return ra + qa * d + (b < Infinity && b > a ? ((qb - qa) * d * d) / (2 * (b - a)) : 0);
    }
  return f;
}
function rawT(r, rt = S.retime) {
  const segs = retimeSegs(rt);
  if (!segs) return r;
  if (r <= 0) return r / segs[0][2];
  for (const [a, b, qa, qb, ra] of segs) {
    const rb = b < Infinity ? ra + ((b - a) * (qa + qb)) / 2 : Infinity;
    if (r <= rb) {
      const c = r - ra, A = b < Infinity && b > a ? (qb - qa) / (2 * (b - a)) : 0;
      return a + (2 * c) / (qa + Math.sqrt(Math.max(0, qa * qa + 4 * A * c)));
    }
  }
  return r;
}
// how fast the footage plays at footage second f (1 = as recorded)
function speedAtFoot(f) {
  const segs = retimeSegs();
  if (!segs) return 1;
  for (const [a, b, qa, qb] of segs) if (f <= b) return 1 / (b < Infinity && b > a ? qa + ((qb - qa) * (Math.max(f, a) - a)) / (b - a) : qa);
  return 1;
}
function footT(t) {
  let off = 0;
  for (const f of freezeList()) {
    if (t <= f.at) break;
    if (t < f.at + f.dur) return rawT(f.at - off); // inside a freeze: the held frame
    off += f.dur;
  }
  return rawT(t - off);
}
// Footage time of the video frame that's really on screen at t. The video shows a frame until the next one starts, so
// what's stuck to the footage has to use that very frame: a moment between two frames (after a Speed section, or a
// shot that starts at 18.1333 s) would put it a frame off, and it shakes against a shaky camera. While playing, the
// picture can also run a little ahead or behind (footLag: how far, set by draw() from the frame it shows).
let footLag = 0;
const videoFps = () => video.fps || fps();
function seenT(t, lag = footLag) {
  if (!video) return footT(t);
  return Math.floor((video.start + footT(t)) * videoFps() + 0.02) / videoFps() - video.start + lag; // (scene.shown_frame)
}
// where to seek for that frame: well inside it (right on its first moment, the player often lands one frame early)
const seekAt = (t) => video.start + seenT(t, 0) + 0.4 / videoFps();
// the first scene moment showing footage time ft (for jumping to a tracker's frame)
function sceneT(ft) {
  ft = retimedT(ft);
  let off = 0;
  for (const f of freezeList()) {
    if (f.at - off >= ft - 1e-9) break; // this freeze holds a later footage moment (or exactly this one: it starts here)
    off += f.dur;
  }
  return ft + off;
}
const inFreeze = (t) => freezeList().find((f) => t >= f.at && t < f.at + f.dur) || null;
const frozenTotal = () => freezeList().reduce((s, f) => s + f.dur, 0);

// Undo: before a change, save the whole scene as text. Keep the last 200 steps.
// Tracker results (a surface's corners for every frame, a track's motion) are big and never change in place (a
// re-track swaps in new ones), so each is stored once and the undo steps point at it: 200 steps of a scene with
// a few long surface trackers went from hundreds of MB to about one copy.
const HEAVY_KEYS = new Set(["plane", "quality", "motion", "paths"]);
const heavyStore = new Map(); // id -> the shared array / object
const heavyId = new WeakMap(); // the array / object -> its id
let heavyNext = 0;
const HEAVY_TAG = "\u0000heavy:";
function snapScene() {
  return JSON.stringify(S, (k, v) => {
    if (!HEAVY_KEYS.has(k) || !v || typeof v !== "object") return v;
    let id = heavyId.get(v);
    if (id === undefined) heavyId.set(v, (id = heavyNext++));
    heavyStore.set(id, v);
    return HEAVY_TAG + id;
  });
}
const unsnapScene = (txt) =>
  JSON.parse(txt, (k, v) => (typeof v === "string" && v.startsWith(HEAVY_TAG) ? heavyStore.get(+v.slice(HEAVY_TAG.length)) ?? null : v));
// drop shared results no undo / redo step points at any more
function pruneHeavy() {
  if (heavyStore.size < 64) return;
  const used = new Set();
  for (const txt of [...undo, ...redo]) for (const m of txt.matchAll(/\\u0000heavy:(\d+)/g)) used.add(+m[1]);
  for (const id of heavyStore.keys()) if (!used.has(id)) heavyStore.delete(id);
}
let undoGone = 0; // how many old steps have dropped off the start
// While a run is on (a slider drag, an open curve popup, a spin of the wheel over a dropdown) all its changes share
// one undo step: the first change saves it, the rest find it still on top.
let undoRun = null;
function startUndoRun(run = {}) {
  const before = undoRun;
  undoRun = run;
  return () => undoRun === run && (undoRun = before);
}
// (a scene of hundreds of drawn strokes is over a million characters a step: 200 of those was 260+ MB, so past
// UNDO_CHARS the oldest go sooner. Not mid-drag: some drags remember how many steps there were when they began.)
const UNDO_CHARS = 100e6;
function checkpoint() {
  layerTexts = new WeakMap(); // (a change is coming, maybe while playing: see layerText, 02)
  // (a drag's run counts only while the button is held, so one the page never saw end can't swallow later steps)
  const run = undoRun && (undoRun.open || pointerHeld) ? undoRun : null;
  if (run?.step && undo.at(-1) === run.step) return;
  undo.push(snapScene());
  if (run) run.step = undo.at(-1);
  let chars = pointerHeld ? 0 : undo.reduce((s, x) => s + x.length, 0), old = 0;
  while (undo.length - old > 200 || (chars > UNDO_CHARS && undo.length - old > 20)) chars -= undo[old++].length;
  if (old) undo.splice(0, old), (undoGone += old), pruneHeavy();
  redo.length = 0;
}
// where undo is now, and back to there: everything since is taken back (a drag that turned out to be a pinch)
const undoMark = () => undoGone + undo.length;
function undoBackTo(mark) {
  const n = mark - undoGone;
  if (undo.length <= n) return false;
  S = unsnapScene(undo[n]);
  undo.length = n;
  sels = new Set([...sels].filter((id) => layer(id)));
  if (sel && !layer()) sel = [...sels].at(-1) || null;
  dirty = true;
  return true;
}
// After a drag: if nothing actually changed, don't leave an empty undo step behind.
function dropEmptyCheckpoint() {
  if (undo.at(-1) === snapScene()) undo.pop();
}
// Every change goes through edit(): it saves an undo step first, then redraws everything.
function edit(fn, { quiet = false } = {}) {
  checkpoint();
  fn();
  dropEmptyCheckpoint(); // (a change that changed nothing leaves no undo step)
  dirty = true;
  if (!quiet) refreshAll();
}
function history(from, to) {
  // skip steps identical to what's on screen (a click that changed nothing): Ctrl+Z always visibly undoes something
  const now = snapScene();
  while (from.length && from.at(-1) === now) from.pop();
  if (!from.length) return;
  to.push(now);
  const sound = JSON.stringify([S.audio, S.duration]);
  S = unsnapScene(from.pop());
  if (JSON.stringify([S.audio, S.duration]) !== sound) loadSound();
  sels = new Set([...sels].filter((id) => layer(id)));
  if (sel && !layer()) sel = [...sels].at(-1) || null;
  dirty = true;
  seek(Math.min(T, maxT())); // (the length or freezes may have changed: playhead + footage frame follow)
  refreshAll();
}

// ------------------------------------------------------------------ 2. maths (studio-core.mjs, shared with scene.py)
const tf = (L, st) => transformFn(L, st, S.width, S.height);
const camAt = (t) => camMat(S.camera, Math.round(seenT(t) * fps()), S.width, S.height);
// What carries a layer along: the measured camera, one of the scene's lock-on tracks, or nothing.
const followOf = (L) => L.follow || (L.follow_camera ? "camera" : null);
const trackById = (id) => (S.tracks || []).find((k) => k.id === id);
function matrixFor(follow, t) {
  if (follow === "camera") return camAt(t);
  if (follow && isSurface(follow)) return null; // surfaces are perspective: see surfaceH (17-perspective.js)
  if (follow) return trackMat(trackById(follow), seenT(t), fps(), S.width, S.height);
  return null;
}
// Where a layer sits: what it follows (camera / track), then its parent's movement since it was parented.
// Matrices are [a, b, c, d, e, f]: x' = a·x + b·y + c, y' = d·x + e·y + f (scene pixels).
const matMul = (A, B) => [A[0] * B[0] + A[1] * B[3], A[0] * B[1] + A[1] * B[4], A[0] * B[2] + A[1] * B[5] + A[2],
  A[3] * B[0] + A[4] * B[3], A[3] * B[1] + A[4] * B[4], A[3] * B[2] + A[4] * B[5] + A[5]];
function layerCam(L, t, depth = 0) {
  // (drawn flat for a perspective warp: what it follows is applied by the warp instead)
  const fo = followOf(L);
  const F = warpSkip.has(L.id) ? null : fo && isSurface(fo) ? surfaceAffine(L, t) : matrixFor(fo, t);
  const P = L.parent && depth < 8 && L.parent_m ? layer(L.parent) : null;
  if (!P) return F;
  const D = matMul(worldMat(P, t, depth + 1), invert(L.parent_m)); // the parent's move since parenting
  return F ? matMul(D, F) : D;
}
// a layer's own coordinates (% of the frame) -> scene pixels, right now (incl. what it follows and its parent)
function worldMat(L, t, depth = 0) {
  const f = tf(L, state(L, t)), M = layerCam(L, t, depth);
  const g = (x, y) => (M ? apply(M, ...f(x, y)) : f(x, y));
  const o = g(0, 0), ex = g(1, 0), ey = g(0, 1);
  return [ex[0] - o[0], ey[0] - o[0], o[0], ex[1] - o[1], ey[1] - o[1], o[1]];
}
// scene pixels -> a layer's own % coordinates (to add or move points inside a moved / parented layer)
function sceneToLocal(L, t, x, y) {
  return apply(invert(worldMat(L, t)), x, y);
}
// <option>s for a "follows" picker
function followOptions(cur) {
  const opts = [["", "nothing (stays put)"]];
  if (S.camera) opts.push(["camera", "the camera move (measured)"]);
  for (const k of S.tracks || []) opts.push([k.id, `⌖ ${k.name}${k.motion || k.plane ? "" : " (not tracked yet)"}`]); // (a surface tracker keeps its frames in .plane)
  return opts
    .map(([v, n]) => `<option value="${esc(v)}" ${v === (cur || "") ? "selected" : ""}>${esc(n)}</option>`)
    .join("");
}
// Re-pin a layer to something else (or nothing) without it jumping: it keeps its look at the playhead.
function repin(L, to) {
  let from = followOf(L);
  if ((from || "") === (to || "")) return;
  // surfaces (perspective): a layer is pinned as it looks right now (follow_ref = now); nothing to convert.
  // Leaving one drops it back flat where it was drawn.
  if (from && isSurface(from)) {
    L.follow = null;
    delete L.follow_ref;
    delete L.follow_quad;
    from = null;
    if (!to) return;
  }
  if (to && isSurface(to)) {
    if (from) repin(L, null); // first off any flat follow, keeping its look
    L.follow = to;
    L.follow_camera = false;
    L.follow_ref = snap(T);
    delete L.follow_quad;
    return;
  }
  const Mf = matrixFor(from, T) || [1, 0, 0, 0, 1, 0];
  const Mt = matrixFor(to, T) || [1, 0, 0, 0, 1, 0];
  const Mti = invert(Mt);
  const X = (x, y) => {
    const [a, b] = apply(Mf, (x / 100) * S.width, (y / 100) * S.height);
    const [c, d] = apply(Mti, a, b);
    return [(c / S.width) * 100, (d / S.height) * 100];
  };
  if (L.points) L.points = L.points.map((q) => [...X(q[0], q[1]).map((v) => +v.toFixed(3)), q[2], q[3]]);
  if (L.anchor) L.anchor = X(...L.anchor);
  if (L.box_pct) L.box_pct = [...X(L.box_pct[0], L.box_pct[1]), ...X(L.box_pct[2], L.box_pct[3])];
  const k = L.keys || {};
  if (k.x?.length || k.y?.length) {
    const times = [...new Set([...(k.x || []), ...(k.y || [])].map((q) => q[0]))];
    const st = times.map((t) => keyState(L, t));
    times.forEach((t, i) => {
      const [nx, ny] = X(st[i].x, st[i].y);
      if (k.x) k.x.forEach((q) => near(q[0], t) && (q[1] = nx));
      if (k.y) k.y.forEach((q) => near(q[0], t) && (q[1] = ny));
    });
  }
  L.follow = to || null;
  L.follow_camera = to === "camera";
}

// ---- What you see at time t: the keyframed values (keyState) plus the motions that need no keyframes, an exit
// animation before the layer ends and a looping motion (like the In / Loop / Out presets of Jitter or Firefly).
// The properties panel, keyframing and dragging use keyState, so a wiggle never gets baked into keyframes.
const EXITS = { fade: "fade out", pop: "pop out", drop: "drop out", slide: "slide out", rise: "rise + fade", undraw: "un-draw" };
const LOOPS = { float: "float", pulse: "pulse", wiggle: "wiggle", sway: "sway", spin: "spin" };
function state(L, t) {
  const st = keyState(L, t);
  if (L.loopfx && LOOPS[L.loopfx.mode]) loopMotion(L, t, st);
  const ex = exitAt(L, t);
  if (ex) exitMotion(L, ex, st);
  return st;
}
// the exit running at t: { mode, p } with p 0 -> 1 over its length, ending where the layer ends (its out point,
// else the end of the scene); null when there's none or it hasn't started
function exitAt(L, t) {
  const x = L.exit;
  if (!x || !EXITS[x.mode] || !S) return null;
  const end = L.out ?? S.duration, dur = Math.max(1 / fps(), Math.min(x.dur || 0.5, end - (L.draw?.end ?? 0)));
  const p = (t - (end - dur)) / dur;
  return p > 0 && p <= 1 ? { mode: x.mode, p } : null;
}
function exitMotion(L, { mode, p }, st) {
  const e = ease("in", p);
  if (mode === "fade") st.opacity *= 1 - p;
  else if (mode === "pop") {
    st.scale *= p < 0.3 ? 1 + 0.12 * ease("out", p / 0.3) : 1.12 * (1 - ease("in", (p - 0.3) / 0.7));
    if (p > 0.85) st.opacity *= (1 - p) / 0.15;
  } else if (mode === "drop") {
    st.y += 40 * p * p;
    st.rot += 14 * e;
    st.opacity *= 1 - p ** 3;
  } else if (mode === "slide") {
    st.x -= 60 * e;
    st.opacity *= 1 - p * p;
  } else if (mode === "rise") {
    st.y -= 10 * e;
    st.opacity *= 1 - p;
  } else if (mode === "undraw" && L.type === "image") st.opacity *= 1 - p; // (strokes retract, text unwrites: in their drawing)
}
// smooth random wobble -1..1 (value noise), the same every play (seeded by the layer)
function wobble(seed, u) {
  const h = (n) => {
    const v = Math.sin(n * 127.1 + seed * 311.7) * 43758.5453;
    return (v - Math.floor(v)) * 2 - 1;
  };
  const i = Math.floor(u), f = u - i, s = f * f * (3 - 2 * f);
  return h(i) + (h(i + 1) - h(i)) * s;
}
function loopMotion(L, t, st) {
  const { mode, amt = 1, speed = 1 } = L.loopfx;
  const u = t - (L.draw?.start ?? 0), w = 2 * Math.PI * speed * u;
  if (mode === "float") st.y += 0.8 * amt * Math.sin(w);
  else if (mode === "pulse") st.scale *= 1 + 0.05 * amt * Math.sin(w);
  else if (mode === "sway") st.rot += 5 * amt * Math.sin(w);
  else if (mode === "spin") st.rot += 360 * speed * u;
  else if (mode === "wiggle") {
    const seed = [...String(L.loopfx?.seed || L.id)].reduce((a, c) => a + c.charCodeAt(0), 0);
    st.x += 0.6 * amt * wobble(seed, u * speed * 3);
    st.y += 0.6 * amt * wobble(seed + 17, u * speed * 3);
    st.rot += 2 * amt * wobble(seed + 31, u * speed * 2);
  }
}

// The stroke's points in pixels at time t, already cut to how much is drawn. null = not visible yet.
function strokeNow(L, t) {
  const pts0 = L.points || [];
  if (pts0.length < 2) return null;
  const st = state(L, t);
  const f = tf(L, st),
    M = layerCam(L, t);
  let pts = pts0.map((p) => [...apply(M, ...f(p[0], p[1])), p[2] ?? 0.5, p[3] ?? null]);
  pts = boil(L, t, pts);
  const dr = L.draw || {};
  const a = dr.start || 0,
    b = dr.end || 0;
  if (dr.mode === "measured" && pts.every((p) => p[3] !== null)) {
    const shown = pts.filter((p) => p[3] <= t);
    if (shown.length < 2) return null;
    if (shown.length < pts.length) {
      const nx = pts[shown.length],
        pv = shown[shown.length - 1];
      const fr = (t - pv[3]) / Math.max(nx[3] - pv[3], 1e-6);
      shown.push([0, 1, 2].map((j) => pv[j] + (nx[j] - pv[j]) * fr).concat([t]));
    }
    pts = shown;
  } else if (b > a) {
    if (t < a) return null;
    const fr = ease(dr.ease || "out", (t - a) / (b - a));
    if (fr <= 0) return null;
    pts = cutAt(pts, cumlen(pts).at(-1) * fr);
  } else if (t < a) return null;
  const ex = L.exit?.mode === "undraw" && exitAt(L, t);
  if (ex) {
    const left = 1 - ease("inout", ex.p);
    if (left <= 0.002) return null;
    pts = cutAt(pts, cumlen(pts).at(-1) * left);
  }
  return { pts, st };
}
