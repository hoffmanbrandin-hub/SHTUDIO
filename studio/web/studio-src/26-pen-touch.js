// ------------------------------------------------------------------ 26. pen tablets and touch screens
// A drawing pad (Wacom, XP-Pen, Huion: with or without a screen) and fingers on a touch screen, on top of the mouse:
//   pen      pressure through a curve you choose (Help ▸ Pen & touch), every tablet sample used (coalesced and raw
//            pointer updates), a brush-size ring while the pen hovers, the side (barrel) button does what you pick
//            (right-click menu, colour picker, Select for this drag, move the view), the eraser end deletes the
//            lines it touches, and holding the pen still on the frame is QuickShape, never Windows' right-click.
//   palm     while the pen is near the screen or drawing, touches on the frame are ignored.
//   fingers  one finger works like the mouse (with a drawing tool it draws until a pen is used, then it moves the
//            view); two fingers pinch-zoom and move the frame, the timeline (sideways) and the Graph; holding a
//            finger still for half a second is a right-click; buttons get bigger once a finger is used.
// Settings live in browser storage (vg-pt-*), like the rest of the Studio's preferences.

const PT_DEF = { curve: 1, min: 0, max: 1, sim: "1", barrel: "menu", eraser: "erase", palm: "1", finger: "auto", big: "auto" };
const pt = {};
for (const [k, d] of Object.entries(PT_DEF)) {
  const v = store.get("vg-pt-" + k);
  pt[k] = v === null ? d : typeof d === "number" ? (Number.isFinite(+v) ? clamp(+v, k === "curve" ? 0.3 : 0, k === "curve" ? 3 : 1) : d) : v;
}
const ptSet = (k, v) => ((pt[k] = v), store.set("vg-pt-" + k, String(v)));
let penSeen = store.get("vg-pt-penseen") === "1"; // (a pen has been used here: fingers stop drawing, in "auto")
const EVEN = 0.51; // a mouse / finger line with "thins with speed" off: one steady pressure, so it's an even line
// (just off 0.5, because a stroke whose every point is 0.5 is read as "no pressure": the page and the render then
// thin it by speed. With 0.51 both draw it evenly, and nothing about saved scenes changes.)

// ---- pressure
function penHasPressure(e) {
  return e.pointerType === "pen" || pt.sim !== "1";
}
// the pressure stored with a point: a pen's, through the curve and the lightest / heaviest range
function penPressure(e) {
  if (e.pointerType !== "pen") return pt.sim === "1" ? 0.5 : EVEN;
  return penCurve(e.pressure || 0);
}
function penCurve(raw) {
  const lo = Math.min(pt.min, pt.max), hi = Math.max(pt.min, pt.max);
  return +clamp(lo + (hi - lo) * Math.pow(clamp(raw, 0, 1), pt.curve), 0.02, 1).toFixed(3);
}
// a stroke starts (04): the picture under it is cached afresh (02), the tablet's pressure range is watched
function penStrokeStart(e) {
  penBaseKey = null;
  livePen.rawLo = livePen.rawHi = e.pressure || 0;
  livePen.samples = 1;
  $("p-pressure").textContent =
    e.pointerType === "pen" ? `pen pressure ${(e.pressure || 0).toFixed(2)}` : pt.sim === "1" ? `${e.pointerType}: pressure simulated by speed` : `${e.pointerType}: even line`;
}
// the samples one pointer event carries (a tablet sends 133–300 a second; the screen shows 60): all of them go in
function penCollect(e) {
  if (!livePen || livePen.snapped || e.pointerId !== livePen.pid) return;
  let evs = e.getCoalescedEvents ? e.getCoalescedEvents() : [];
  if (!evs.length) evs = [e]; // (some events, and every synthetic one, carry none)
  const r = cv.getBoundingClientRect(), d = dpr();
  for (const ev of evs) {
    const q = streamPt([((ev.clientX - r.left) * d - view.ox) / view.s, ((ev.clientY - r.top) * d - view.oy) / view.s]);
    const last = livePen.pts.at(-1);
    if (Math.hypot(q[0] - last[0], q[1] - last[1]) <= 0.6) continue;
    livePen.pts.push([...q, penPressure(ev)]);
    if (livePen.pen) {
      const p = ev.pressure || 0;
      livePen.rawLo = Math.min(livePen.rawLo, p);
      livePen.rawHi = Math.max(livePen.rawHi, p);
      livePen.samples++;
    }
  }
}
// where the browser has it, pointerrawupdate hands over samples as soon as the tablet sends them (before the next
// frame's pointermove): the stroke is that much closer behind the pen
if ("onpointerrawupdate" in window)
  cv.addEventListener("pointerrawupdate", (e) => {
    if (!livePen || livePen.snapped || e.pointerId !== livePen.pid) return;
    livePen.rawFed = true;
    penCollect(e);
    drawSoon();
  });
// one redraw per screen frame, however many pointer events come in
let drawQueued = 0;
function drawSoon() {
  if (!drawQueued) drawQueued = requestAnimationFrame(() => ((drawQueued = 0), draw()));
}
// a stroke ends: the pressure range it saw, and a hint once if the pen sends no pressure at all
let noPressureTold = false;
function penStrokeEnd(L) {
  if (!L || !L.pen) return;
  if (L.samples > 20 && L.rawHi - L.rawLo < 0.01) {
    $("p-pressure").textContent = "pen: no pressure coming in";
    if (!noPressureTold) {
      noPressureTold = true;
      toast("Your pen isn't sending pressure to the browser. In the tablet's driver settings turn <b>Windows Ink</b> on, then try again (Help ▸ Pen &amp; touch has a test pad).", 9000);
    }
  } else $("p-pressure").textContent = `pen pressure ${L.rawLo.toFixed(2)}–${L.rawHi.toFixed(2)}`;
}

// ---- the brush ring the pointer becomes while a pen hovers (and a square-ish one for the eraser end)
const ringCache = new Map();
function penRingCursor(e) {
  const eraser = !!(e && e.buttons & 32);
  const hi = Math.max(pt.min, pt.max);
  // perfect-freehand's widest: size × 2 × (0.5 − thinning × (0.5 − pressure)), size = 1.1 × the Width
  const w = eraser ? 7 * dpr() : (+$("p-width").value / 100) * S.width * 1.1 * 2 * (0.5 - 0.55 * (0.5 - hi)) * view.s;
  const px = Math.round(clamp(w / dpr(), 4, 120));
  const key = px + (eraser ? "e" : "");
  if (!ringCache.has(key)) {
    const n = px + 4, c = n / 2, r = px / 2;
    const shape = eraser
      ? `<rect x='2' y='2' width='${px}' height='${px}' rx='3' fill='%23ff5a5a33' stroke='black' stroke-width='2.5'/><rect x='2' y='2' width='${px}' height='${px}' rx='3' fill='none' stroke='white' stroke-width='1'/>`
      : `<circle cx='${c}' cy='${c}' r='${r}' fill='none' stroke='black' stroke-width='2.5'/><circle cx='${c}' cy='${c}' r='${r}' fill='none' stroke='white' stroke-width='1'/><circle cx='${c}' cy='${c}' r='1' fill='white'/>`;
    const svg = `<svg xmlns='http://www.w3.org/2000/svg' width='${n}' height='${n}' viewBox='0 0 ${n} ${n}'>${shape}</svg>`;
    ringCache.set(key, `url("data:image/svg+xml,${svg.replace(/</g, "%3C").replace(/>/g, "%3E")}") ${Math.round(c)} ${Math.round(c)}, crosshair`);
  }
  return ringCache.get(key);
}

// ---- who is touching what
const ptOurs = new WeakSet(); // events this file made itself (passed through untouched)
const penDown = new Set(); // pen pointers in contact
let penNearAt = -Infinity; // last time a pen was seen (hovering or drawing)
let lastDownType = "mouse";
const palmIds = new Set(); // touches ignored as a resting palm
const isField = (el) => !!el?.closest?.("input, textarea, select, [contenteditable=''], [contenteditable='true']");
const penNear = () => penDown.size > 0 || performance.now() - penNearAt < 600;
function swallow(e) {
  e.preventDefault();
  e.stopImmediatePropagation();
  // (the selection bar waits for a pointerup on the page to come back: one swallowed here must not leave it hidden)
  if (e.type !== "pointerup" && e.type !== "pointercancel") return;
  if (selbarHeld) ((selbarHeld = false), drawSoon());
  // (nor leave a two-finger zone waiting for a finger that's gone)
  if (zt && zt.pts.delete(e.pointerId) && !zt.pts.size) zt = null;
}
// (kept first, so nothing below that swallows an event can stop this bookkeeping)
const touchIds = new Set(); // fingers down anywhere
onWins(
  "pointerdown",
  (e) => {
    if (ptOurs.has(e)) return;
    lastDownType = e.pointerType || "mouse";
    if (e.pointerType === "pen") ((penNearAt = performance.now()), penDown.add(e.pointerId));
    else if (e.pointerType === "touch") {
      touchIds.add(e.pointerId);
      if (pt.big !== "never") document.body.classList.add("touch");
    } else if (pt.big === "auto") document.body.classList.remove("touch");
  },
  true,
);
onWins("pointermove", (e) => e.pointerType === "pen" && (penNearAt = performance.now()), true);
for (const t of ["pointerup", "pointercancel"])
  onWins(t, (e) => !ptOurs.has(e) && (touchIds.delete(e.pointerId), penDown.delete(e.pointerId)), true);
// a copy of a pointer event with a few things changed, sent to the same element (barrel-button actions)
function redispatch(e, init) {
  const ev = new PointerEvent(e.type, {
    pointerId: e.pointerId, pointerType: e.pointerType, isPrimary: e.isPrimary, clientX: e.clientX, clientY: e.clientY, screenX: e.screenX, screenY: e.screenY,
    pressure: e.pressure, tiltX: e.tiltX, tiltY: e.tiltY, width: e.width, height: e.height,
    ctrlKey: e.ctrlKey, shiftKey: e.shiftKey, altKey: e.altKey, metaKey: e.metaKey, bubbles: true, cancelable: true, composed: true, ...init,
  });
  ptOurs.add(ev);
  e.target.dispatchEvent(ev);
}
// a right-click menu where the pointer is (a held finger, the pen's side button), in whichever window it's in
let ownMenuAt = 0;
function openContextAt(target, x, y) {
  const w = winDoc(target).defaultView || window;
  const ev = new w.MouseEvent("contextmenu", { bubbles: true, cancelable: true, composed: true, clientX: x, clientY: y, button: 2, buttons: 0, view: w });
  ownMenuAt = performance.now();
  target.dispatchEvent(ev);
}

// ---- undo whatever a pointer started on the frame (a second finger landed: it was a pinch, not a drag)
function abortCanvasWork(mark, line0) {
  clearTimeout(qsTimer);
  qsAt = null;
  if (liq) (clearInterval(liq.timer), (liq = null));
  if (rec) {
    const r = rec;
    rec = null;
    clearInterval(r.timer);
    stop();
    if (!S.auto_length) S.duration = r.dur;
    $("o-loop").checked = r.loop;
    setRec(false);
  }
  livePen = drag = marquee = shapeDrag = pointDrag = pathDrag = guideDrag = pan = null;
  lineDraft = line0;
  if (trackPick) trackPick.drag = null;
  undoBackTo(mark);
  refreshAll();
}

// ---- the frame: pen buttons, eraser, palm rejection, finger pan / pinch
const cvTouch = new Map(); // touch id -> [x, y] (canvas pixels)
let cvGesture = null; // { s0, ox0, oy0, c0: [x, y], d0 } while two fingers (or a panning finger) move the view
let cvStart = null; // { mark, line0 } when the first finger landed
let erasing = null; // { pid, n0, hits }
let barrelTool = null; // { pid, tool } while the side button borrows the Select tool
const fingerDraws = () => pt.finger === "draw" || (pt.finger === "auto" && !penSeen);
const cvPt = (e) => {
  const r = cv.getBoundingClientRect();
  return [(e.clientX - r.left) * dpr(), (e.clientY - r.top) * dpr()];
};
function gestureStart() {
  const P = [...cvTouch.values()];
  const c0 = [P.reduce((a, q) => a + q[0], 0) / P.length, P.reduce((a, q) => a + q[1], 0) / P.length];
  const d0 = P.length > 1 ? Math.max(1, Math.hypot(P[0][0] - P[1][0], P[0][1] - P[1][1])) : 0;
  cvGesture = { s0: view.s, ox0: view.ox, oy0: view.oy, c0, d0 };
}
function gestureMove() {
  const g = cvGesture, P = [...cvTouch.values()];
  if (!g || !P.length) return;
  const c = [P.reduce((a, q) => a + q[0], 0) / P.length, P.reduce((a, q) => a + q[1], 0) / P.length];
  const s = g.d0 && P.length > 1 ? clamp((g.s0 * Math.hypot(P[0][0] - P[1][0], P[0][1] - P[1][1])) / g.d0, 0.02, 64) : g.s0;
  // the scene point that was under the fingers' middle stays under it
  view.ox = c[0] - ((g.c0[0] - g.ox0) * s) / g.s0;
  view.oy = c[1] - ((g.c0[1] - g.oy0) * s) / g.s0;
  view.s = s;
  view.fit = false;
  showZoom();
  drawSoon();
}
function eraseAt(e) {
  const L = layerAt(toScene(e));
  if (!L || L.type !== "stroke" || L.matte) return;
  S.layers = S.layers.filter((M) => M !== L);
  sels.delete(L.id);
  if (sel === L.id) sel = [...sels].at(-1) || null;
  erasing.hits++;
  dirty = true;
  drawSoon();
}
function eyedrop(e) {
  const [x, y] = cvPt(e);
  const d = ctx.getImageData(clamp(Math.round(x), 0, cv.width - 1), clamp(Math.round(y), 0, cv.height - 1), 1, 1).data;
  const hex = "#" + [d[0], d[1], d[2]].map((v) => v.toString(16).padStart(2, "0")).join("");
  const inp = $("p-color");
  inp.value = hex;
  inp.dispatchEvent(new Event("input", { bubbles: true }));
  inp.dispatchEvent(new Event("change", { bubbles: true }));
  toast(`Picked ${hex} for the pen.`, 1800);
}
function cvPointer(e) {
  if (ptOurs.has(e) || !S) return;
  const type = e.type, id = e.pointerId, pen = e.pointerType === "pen", touch = e.pointerType === "touch";
  if (pen) penNearAt = performance.now();
  // the eraser end: deletes the lines it passes over (one undo step for the whole rub)
  if (erasing && id === erasing.pid) {
    swallow(e);
    if (type === "pointermove") eraseAt(e);
    else if (type === "pointerup" || type === "pointercancel") {
      const n = erasing.hits;
      if (!n) undo.length = erasing.n0;
      erasing = null;
      refreshAll();
      if (n) toast(`Erased ${n} line${n === 1 ? "" : "s"}. Ctrl+Z brings ${n === 1 ? "it" : "them"} back.`, 2200);
    }
    return;
  }
  if (type === "pointerdown" && pen) {
    if (!penSeen) {
      penSeen = true;
      store.set("vg-pt-penseen", "1");
      if (pt.finger === "auto") toast("Pen found: from now on one finger moves the view instead of drawing (Help ▸ Pen &amp; touch to change).", 6000);
    }
    // the pen lands while a finger (a palm, most likely) was doing something on the frame: that's undone
    if (cvTouch.size && pt.palm === "1") {
      if (!cvGesture && cvStart) abortCanvasWork(cvStart.mark, cvStart.line0);
      for (const t of cvTouch.keys()) palmIds.add(t);
      cvTouch.clear();
      cvGesture = cvStart = null;
    }
    if (pt.eraser === "erase" && (e.buttons & 32 || e.button === 5)) {
      swallow(e);
      try {
        cv.setPointerCapture(id);
      } catch {}
      checkpoint();
      erasing = { pid: id, n0: undo.length - 1, hits: 0 };
      eraseAt(e);
      return;
    }
    if (e.button === 2) {
      // the side (barrel) button
      const act = pt.barrel;
      if (act === "menu") return void (swallow(e), openContextAt(cv, e.clientX, e.clientY));
      if (act === "eyedrop") return void (swallow(e), eyedrop(e));
      if (act === "none") return swallow(e);
      swallow(e);
      if (act === "select" && tool !== "select") ((barrelTool = { pid: id, tool }), setTool("select"));
      redispatch(e, act === "pan" ? { button: 1, buttons: 4 } : { button: 0, buttons: 1 });
      return;
    }
    return;
  }
  if (pen && (type === "pointerup" || type === "pointercancel")) {
    if (livePen && livePen.pid === id) penStrokeEnd(livePen);
    return;
  }
  if (!touch) return;
  // ---- fingers
  if (palmIds.has(id)) {
    swallow(e);
    if (type === "pointerup" || type === "pointercancel") palmIds.delete(id);
    return;
  }
  if (type === "pointerdown") {
    if (pt.palm === "1" && penNear()) return (palmIds.add(id), swallow(e));
    cvTouch.set(id, cvPt(e));
    if (cvTouch.size === 1) {
      cvStart = { mark: undoMark(), line0: lineDraft };
      // a drawing tool, with fingers set not to draw: one finger moves the view
      if (PEN_TOOLS.has(tool) && !fingerDraws()) return (swallow(e), gestureStart());
      return; // (the tools take it, like a mouse)
    }
    swallow(e);
    lpCancel();
    if (cvTouch.size === 2 && !cvGesture && cvStart) abortCanvasWork(cvStart.mark, cvStart.line0); // it's a pinch: undo what the first finger began
    gestureStart();
    return;
  }
  if (!cvTouch.has(id)) return;
  if (type === "pointermove") {
    cvTouch.set(id, cvPt(e));
    if (cvGesture) (swallow(e), gestureMove());
    return;
  }
  // up / cancel
  cvTouch.delete(id);
  if (!cvGesture) return void (cvStart = null);
  swallow(e);
  if (cvTouch.size) gestureStart(); // (one finger left: it carries on moving the view)
  else cvGesture = cvStart = null;
}
for (const t of ["pointerdown", "pointermove", "pointerup", "pointercancel"])
  addEventListener(t, (e) => (e.target === cv || erasing?.pid === e.pointerId) && cvPointer(e), true);
// the side button's borrowed Select tool goes back when the pen lifts (after the tools have had the pointerup)
for (const t of ["pointerup", "pointercancel"])
  addEventListener(t, (e) => {
    if (!barrelTool || e.pointerId !== barrelTool.pid) return;
    const was = barrelTool.tool;
    barrelTool = null;
    setTool(was);
  });
// the pen leaving the window: not near any more
addEventListener("pointerout", (e) => e.pointerType === "pen" && !e.relatedTarget && !penDown.size && (penNearAt = -Infinity), true);

// ---- right-click menus: Windows' own press-and-hold ones are turned away where they'd get in the way
// (on the frame holding the pen still is QuickShape; fingers get the Studio's own long-press below)
onWins(
  "contextmenu",
  (e) => {
    if (!e.isTrusted) return; // (ours)
    const kind = e.pointerType || lastDownType;
    const onFrame = e.target === cv || e.target?.closest?.("#viewport");
    const fresh = lastDownType !== "mouse" && performance.now() - ownMenuAt < 1500; // (the same press already opened ours)
    if (fresh || (kind === "touch" && !isField(e.target)) || (kind === "pen" && onFrame)) {
      e.preventDefault();
      e.stopImmediatePropagation();
    }
  },
  true,
);

// ---- fingers anywhere: hold still half a second = right-click; bigger buttons once a finger is used
let lp = null; // { id, x, y, target, timer, fired }
function lpCancel() {
  if (lp) clearTimeout(lp.timer);
  lp = null;
}
onWins(
  "pointerdown",
  (e) => {
    if (ptOurs.has(e)) return;
    if (e.pointerType !== "touch" || palmIds.has(e.pointerId)) return lpCancel();
    if (touchIds.size > 1 || !e.isPrimary) return lpCancel();
    const t = e.target;
    if (isField(t) || t.closest?.("[draggable='true'], .ctxm, .mlist")) return; // (text fields keep their own; dragged items drag)
    // on the frame: only where a held finger isn't already doing something (drawing, QuickShape, liquify)
    if (t === cv && !(tool === "select" || (PEN_TOOLS.has(tool) && !fingerDraws()))) return;
    lpCancel();
    const doc = winDoc(t);
    lp = {
      id: e.pointerId, x: e.clientX, y: e.clientY, target: t, fired: false,
      timer: setTimeout(() => {
        if (!lp) return;
        lp.fired = true;
        if (lp.target === cv) {
          if (cvStart && !cvGesture) abortCanvasWork(cvStart.mark, cvStart.line0); // (a press that hadn't moved: nothing to keep)
          cvGesture = null;
          cvTouch.clear();
          cvStart = null;
        }
        // (whatever the press started on a panel ends here, not on lifting the finger off the menu)
        for (const w of allWindows()) {
          const c = new w.PointerEvent("pointercancel", { pointerId: lp.id, pointerType: "touch", bubbles: true });
          ptOurs.add(c);
          w.dispatchEvent(c);
        }
        openContextAt(doc.elementFromPoint(lp.x, lp.y) || lp.target, lp.x, lp.y);
      }, 500),
    };
  },
  true,
);
onWins(
  "pointermove",
  (e) => {
    if (lp && e.pointerId === lp.id && !lp.fired && Math.hypot(e.clientX - lp.x, e.clientY - lp.y) > 10) lpCancel();
  },
  true,
);
for (const t of ["pointerup", "pointercancel"])
  onWins(
    t,
    (e) => {
      if (ptOurs.has(e) || !lp || e.pointerId !== lp.id) return;
      if (lp.fired) {
        // the finger lifting after the menu opened: no click on what's under it
        swallow(e);
        const w = winDoc(e.target).defaultView || window, until = performance.now() + 700;
        const eat = (c) => {
          w.removeEventListener("click", eat, true);
          if (performance.now() < until) (c.preventDefault(), c.stopImmediatePropagation());
        };
        w.addEventListener("click", eat, true);
        setTimeout(() => w.removeEventListener("click", eat, true), 750);
      }
      lpCancel();
    },
    true,
  );
// a finger (or pen) sliding into a menu title doesn't open it on the way: on a touch screen "entering" is the same
// tap that then toggles it, and opened-then-closed looked like the menu didn't work
addEventListener("pointerenter", (e) => e.pointerType !== "mouse" && e.target.matches?.("#menus .menu") && e.stopPropagation(), true);

// ---- two fingers on the timeline (sideways: move along it, pinch: zoom time, up/down: scroll the layers) and on
// the Graph (pinch: zoom time, or the values when the fingers are one above the other)
const ZONES = [
  {
    sel: ".gr-plot",
    move(z, P, prev) {
      const base = z.el.closest(".gr-plot")?.querySelector(".gr-base");
      if (!base) return;
      const dx = Math.abs(P[0][0] - P[1][0]), dy = Math.abs(P[0][1] - P[1][1]);
      const d = Math.hypot(dx, dy), d0 = Math.hypot(prev[0][0] - prev[1][0], prev[0][1] - prev[1][1]);
      if (d < 1 || d0 < 1 || Math.abs(d - d0) < 0.5) return;
      const w = winDoc(base).defaultView || window;
      const c = [(P[0][0] + P[1][0]) / 2, (P[0][1] + P[1][1]) / 2];
      const ev = new w.WheelEvent("wheel", { deltaY: Math.log(d0 / d) / 0.0015, shiftKey: dy > dx, clientX: c[0], clientY: c[1], bubbles: true, cancelable: true });
      ptOurs.add(ev);
      base.dispatchEvent(ev);
    },
  },
  {
    sel: "#timeline",
    move(z, P, prev) {
      if (!S) return;
      const c = [(P[0][0] + P[1][0]) / 2, (P[0][1] + P[1][1]) / 2], c0 = [(prev[0][0] + prev[1][0]) / 2, (prev[0][1] + prev[1][1]) / 2];
      const d = Math.abs(P[0][0] - P[1][0]), d0 = Math.abs(prev[0][0] - prev[1][0]);
      if (c[0] !== c0[0]) panTimeline(((c0[0] - c[0]) / laneWidth()) * tl.span);
      if (d > 20 && d0 > 20 && Math.abs(d - d0) > 0.5) zoomTimeline(d0 / d, c[0]);
      if (c[1] !== c0[1]) $("tl-rows").scrollTop -= c[1] - c0[1];
    },
  },
];
let zt = null; // { zone, el, pts: Map(id -> [x, y]), mark, on }
onWins(
  "pointerdown",
  (e) => {
    if (e.pointerType !== "touch" || ptOurs.has(e)) return;
    if (!zt) {
      const zone = ZONES.find((z) => e.target.closest?.(z.sel));
      if (!zone) return;
      zt = { zone, el: e.target, pts: new Map(), mark: undoMark(), on: false };
    }
    if (!e.target.closest?.(zt.zone.sel)) return;
    zt.pts.set(e.pointerId, [e.clientX, e.clientY]);
    if (zt.pts.size < 2) return;
    swallow(e);
    if (!zt.on) {
      zt.on = true;
      lpCancel();
      // the first finger's drag ends, and anything it changed goes back
      const first = [...zt.pts.keys()][0];
      for (const w of allWindows()) {
        const c = new w.PointerEvent("pointercancel", { pointerId: first, pointerType: "touch", bubbles: true });
        ptOurs.add(c);
        w.dispatchEvent(c);
        if (zt.el.isConnected && winDoc(zt.el).defaultView === w) {
          const c2 = new w.PointerEvent("pointercancel", { pointerId: first, pointerType: "touch", bubbles: true });
          ptOurs.add(c2);
          zt.el.dispatchEvent(c2);
        }
      }
      if (undoBackTo(zt.mark)) refreshAll();
    }
  },
  true,
);
onWins(
  "pointermove",
  (e) => {
    if (!zt || !zt.pts.has(e.pointerId) || ptOurs.has(e)) return;
    const prev = [...zt.pts.values()].slice(0, 2).map((q) => [...q]);
    zt.pts.set(e.pointerId, [e.clientX, e.clientY]);
    if (!zt.on) return;
    swallow(e);
    zt.zone.move(zt, [...zt.pts.values()].slice(0, 2), prev);
  },
  true,
);
for (const t of ["pointerup", "pointercancel"])
  onWins(
    t,
    (e) => {
      if (!zt || !zt.pts.has(e.pointerId) || ptOurs.has(e)) return;
      zt.pts.delete(e.pointerId);
      if (zt.on) swallow(e);
      if (!zt.pts.size) zt = null;
    },
    true,
  );

// ---- styles: no page zoom or text selection while drawing, room for fingers (body.touch), the settings window
{
  const css = document.createElement("style");
  css.id = "pen-touch-css";
  css.textContent = `
html, body { touch-action: pan-x pan-y; -webkit-tap-highlight-color: transparent; }
#cv, #viewport, #timeline, #ruler, .win-h, .win-rz, .win-split, .split, .sl, #menus, .gr-plot, .gr-plot canvas, .cg, .pt-pad canvas,
#props .row > span:first-child { touch-action: none; }
#cv, #viewport { -webkit-user-select: none; user-select: none; -webkit-touch-callout: none; }
body.touch .menu > .mt { height: 34px; padding: 0 12px; }
body.touch .mlist .mi { height: 40px; }
body.touch #toolbar .tool { width: 40px; height: 40px; }
body.touch #toolbar .tool:hover::after { display: none; }
body.touch button.ib { min-width: 36px; min-height: 36px; }
body.touch .win-h { height: 42px; }
body.touch .win-h .ib { width: 38px; height: 38px; }
body.touch .win-rz[data-rz="n"] { top: -2px; height: 12px; left: 28px; right: 28px; }
body.touch .win-rz[data-rz="s"] { bottom: -2px; height: 16px; left: 28px; right: 28px; }
body.touch .win-rz[data-rz="e"] { right: -2px; width: 16px; top: 28px; bottom: 28px; }
body.touch .win-rz[data-rz="w"] { left: -2px; width: 16px; top: 28px; bottom: 28px; }
body.touch .win-rz[data-rz="ne"], body.touch .win-rz[data-rz="nw"], body.touch .win-rz[data-rz="se"], body.touch .win-rz[data-rz="sw"] { width: 30px; height: 30px; }
body.touch .win-rz[data-rz="ne"], body.touch .win-rz[data-rz="nw"] { height: 12px; }
body.touch .win-split { height: 14px; }
body.touch .split::before { content: ""; position: absolute; inset: -8px; }
body.touch .lane .dia::before { content: ""; position: absolute; inset: -9px; }
body.touch .trow { height: 36px; }
body.touch .lane .dia { top: 13px; }
body.touch .fxb-it, body.touch .trk-row, body.touch #shotstrip .shot { min-height: 40px; }
body.touch select, body.touch input[type="number"], body.touch input[type="text"] { min-height: 32px; }
body.touch input[type="range"] { height: 28px; }
.pt-b { padding: 8px 10px 12px; overflow: auto; display: flex; flex-direction: column; gap: 10px; }
.pt-b h4 { margin: 4px 0 2px; font-size: 12px; color: var(--mut); text-transform: uppercase; letter-spacing: .04em; }
.pt-b label { display: flex; align-items: center; gap: 8px; min-height: 28px; }
.pt-b label > input[type="range"] { flex: 1; }
.pt-b label > select { flex: 1; }
.pt-b .v { width: 3.2em; text-align: right; font-variant-numeric: tabular-nums; }
.pt-row { display: flex; gap: 10px; align-items: stretch; }
.pt-graph { width: 96px; height: 96px; flex: none; background: #1b1b1b; border: 1px solid #333; border-radius: 4px; }
.pt-pad { position: relative; flex: 1; min-height: 96px; }
.pt-pad canvas { width: 100%; height: 100%; display: block; background: #1b1b1b; border: 1px dashed #444; border-radius: 4px; cursor: crosshair; }
.pt-pad span { position: absolute; left: 6px; bottom: 4px; pointer-events: none; font-size: 11px; color: var(--mut); }
`;
  document.head.append(css);
  if (pt.big === "always") document.body.classList.add("touch");
}

// ---- Help ▸ Pen & touch: the settings window, with a test pad
let ptWin = null;
function openPenTouch() {
  if (!ptWin) {
    const b = document.createElement("div");
    b.className = "pt-b";
    const opt = (k, list) => list.map(([v, t]) => `<option value="${v}" ${String(pt[k]) === v ? "selected" : ""}>${t}</option>`).join("");
    b.innerHTML = `
<h4>Pressure</h4>
<label title="How hard you need to press for a thick line">Feel <select data-pt="preset">${opt("curve", [["0.55", "Soft: light touch is thick"], ["1", "Normal"], ["1.8", "Firm: press harder for thick"], ["", "Custom"]])}</select></label>
<label title="Below 1: thick sooner · above 1: needs more pressure">Curve <input type="range" data-pt="curve" min="0.3" max="3" step="0.05" value="${pt.curve}"><span class="v"></span></label>
<label title="The thinnest a line gets at the lightest touch">Lightest <input type="range" data-pt="min" min="0" max="1" step="0.05" value="${pt.min}"><span class="v"></span></label>
<label title="The thickest a line gets when pressing hard">Heaviest <input type="range" data-pt="max" min="0" max="1" step="0.05" value="${pt.max}"><span class="v"></span></label>
<div class="pt-row"><canvas class="pt-graph" title="Pressure in (across) → line weight (up)"></canvas><div class="pt-pad"><canvas title="Draw here to test your pen"></canvas><span>Draw here to test pressure</span></div></div>
<label title="With a mouse or a finger there's no pressure: fast moves thin the line, or every line is even"><input type="checkbox" data-pt="sim" ${pt.sim === "1" ? "checked" : ""}> Mouse &amp; finger: line thins when you move fast</label>
<h4>Pen buttons</h4>
<label>Side button <select data-pt="barrel">${opt("barrel", [["menu", "Right-click menu"], ["eyedrop", "Pick a colour from the frame"], ["select", "Select tool while held"], ["pan", "Move the view while held"], ["none", "Nothing"]])}</select></label>
<label>Eraser end <select data-pt="eraser">${opt("eraser", [["erase", "Erases the lines it touches"], ["none", "Nothing"]])}</select></label>
<h4>Touch</h4>
<label><input type="checkbox" data-pt="palm" ${pt.palm === "1" ? "checked" : ""}> Ignore my palm while the pen is near the screen</label>
<label title="With the Pen, Shape or Line tool">One finger on the frame <select data-pt="finger">${opt("finger", [["auto", "Draws until a pen is used, then moves the view"], ["draw", "Draws"], ["pan", "Moves the view"]])}</select></label>
<label>Bigger buttons <select data-pt="big">${opt("big", [["auto", "When a finger is used"], ["always", "Always"], ["never", "Never"]])}</select></label>
<p class="hint">Two fingers: pinch to zoom and drag to move the frame, the timeline (sideways; up and down scrolls the layers) or the Graph. Hold a finger still for half a second for the right-click menu.</p>`;
    const graph = b.querySelector(".pt-graph"), pad = b.querySelector(".pt-pad canvas"), padNote = b.querySelector(".pt-pad span");
    const paint = () => {
      b.querySelectorAll("input[type=range]").forEach((r) => (r.nextElementSibling.textContent = (+r.value).toFixed(2)));
      const pre = b.querySelector("[data-pt=preset]");
      pre.value = ["0.55", "1", "1.8"].includes(String(pt.curve)) ? String(pt.curve) : "";
      const w = winDoc(graph).defaultView || window, d = w.devicePixelRatio || 1;
      const W = Math.round((graph.clientWidth || 96) * d), H = Math.round((graph.clientHeight || 96) * d);
      if (graph.width !== W) ((graph.width = W), (graph.height = H));
      const g = graph.getContext("2d");
      g.clearRect(0, 0, W, H);
      g.strokeStyle = "#333";
      g.beginPath();
      g.moveTo(0, H), g.lineTo(W, 0);
      g.stroke();
      g.strokeStyle = "#7fd18b";
      g.lineWidth = 2 * d;
      g.beginPath();
      for (let i = 0; i <= 40; i++) {
        const x = (i / 40) * W, y = H - penCurve(i / 40) * H;
        i ? g.lineTo(x, y) : g.moveTo(x, y);
      }
      g.stroke();
    };
    b.addEventListener("input", (e) => {
      const k = e.target.dataset?.pt;
      if (!k) return;
      if (k === "preset") return void (e.target.value && ((b.querySelector("[data-pt=curve]").value = e.target.value), ptSet("curve", +e.target.value), paint()));
      if (e.target.type === "range") ptSet(k, +e.target.value);
      else if (e.target.type === "checkbox") ptSet(k, e.target.checked ? "1" : "0");
      else ptSet(k, e.target.value);
      if (k === "big") document.body.classList.toggle("touch", pt.big === "always" || (pt.big === "auto" && lastDownType === "touch"));
      ringCache.clear();
      paint();
    });
    // the test pad: draw with the pen and see what it sends, through the curve
    let padPts = null;
    const padDraw = () => {
      const w = winDoc(pad).defaultView || window, d = w.devicePixelRatio || 1, g = pad.getContext("2d");
      g.clearRect(0, 0, pad.width, pad.height);
      if (!padPts || padPts.length < 2) return;
      const out = penOutline(padPts, 7 * d, padPts.pressure);
      g.fillStyle = "#e8e8e8";
      g.beginPath();
      out.forEach((q, i) => (i ? g.lineTo(q[0], q[1]) : g.moveTo(q[0], q[1])));
      g.fill();
    };
    const padAt = (e) => {
      const r = pad.getBoundingClientRect(), d = (winDoc(pad).defaultView || window).devicePixelRatio || 1;
      return [(e.clientX - r.left) * d, (e.clientY - r.top) * d, penPressure(e)];
    };
    const padRead = (e) => {
      const tilt = e.pointerType === "pen" ? ` · tilt ${Math.round(e.tiltX || 0)}° / ${Math.round(e.tiltY || 0)}°` : "";
      padNote.textContent = e.pointerType === "pen" ? `pen pressure ${(e.pressure || 0).toFixed(2)} → ${penPressure(e).toFixed(2)}${tilt}` : `${e.pointerType}: no pressure (${pt.sim === "1" ? "thins with speed" : "even line"})`;
    };
    pad.addEventListener("pointerdown", (e) => {
      if (e.button > 0) return;
      e.preventDefault();
      try {
        pad.setPointerCapture(e.pointerId);
      } catch {}
      const d = (winDoc(pad).defaultView || window).devicePixelRatio || 1;
      pad.width = Math.round(pad.clientWidth * d);
      pad.height = Math.round(pad.clientHeight * d);
      padPts = [padAt(e)];
      padPts.pressure = penHasPressure(e);
      padPts.pid = e.pointerId;
      padRead(e);
    });
    pad.addEventListener("pointermove", (e) => {
      if (!padPts || e.pointerId !== padPts.pid) return e.pointerType === "pen" && padRead(e);
      let evs = e.getCoalescedEvents ? e.getCoalescedEvents() : [];
      if (!evs.length) evs = [e];
      for (const ev of evs) padPts.push(padAt(ev));
      padRead(e);
      padDraw();
    });
    for (const t of ["pointerup", "pointercancel"]) pad.addEventListener(t, (e) => padPts && e.pointerId === padPts.pid && (padPts.pid = null));
    ptWin = makeWin({ id: "pentouch", title: "Pen & touch", dock: "float", w: 400, h: 600, body: b, onShow: () => requestAnimationFrame(paint) });
    addWinRefresh((why) => why === "show" && paint(), "pentouch");
  }
  ptWin.show();
}
// where to find it: Help ▸ Pen & touch, and a button beside the pen's pressure note
MENUS.find((m) => m[0] === "Help")[1].push(["Pen & touch settings…", "", () => openPenTouch()]);
buildMenus();
{
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "ib";
  btn.id = "p-pentouch";
  btn.title = "Pen & touch: pressure curve, pen buttons, palm and finger settings, a pressure test pad";
  btn.innerHTML = WIN_ICONS.settings;
  btn.onclick = () => openPenTouch();
  $("p-pressure").after(btn);
}
if (["float", "left", "right"].includes(winSaved.pentouch?.state)) openPenTouch(); // (it was open last time)

if (window.studioTest) Object.assign(window.studioTest, {
    penTouch: () => ({ ...pt, penSeen, touchUi: document.body.classList.contains("touch") }),
    openPenTouch,
    // what's being tracked right now (all empty once every finger and pen has lifted)
    pointersHeld: () => ({ touches: touchIds.size, pens: penDown.size, palms: palmIds.size, frame: cvTouch.size, zone: zt ? zt.pts.size : 0, longPress: !!lp, gesture: !!cvGesture }),
  });
