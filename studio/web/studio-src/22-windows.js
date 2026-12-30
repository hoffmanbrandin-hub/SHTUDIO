// ------------------------------------------------------------------ 22. windows: docked, floating, popped out
// Every panel is a window, like After Effects' panels or FL Studio's plugin windows. A window can be:
//   docked   in the left or right column beside the frame (several stack: click a header to fold it away, drag the
//            line between two to share the height, drag a column's edge for its width)
//   floating over the work (drag the title bar, resize from any edge or corner, Esc closes the one you last used)
//   popped out into its own browser window, e.g. on a second screen (closing that window brings the panel back)
// The Window menu, the buttons in the top bar and each window's key open and close them. Where each one was is
// remembered (a popped-out window comes back floating after a reload: browsers only open windows on a click).
//
// For panel code: makeWin({ id, title, key, icon, w, h, dock, body, onShow, onHide, open }) -> win
//   win = { id, el, body, show(), hide(), toggle(), isOpen(), popOut(), dockTo("left" | "right" | "float"), setTitle(t) }
//   The panel fills win.body and finds its own nodes with win.el.querySelector (or $(), which looks in popped-out
//   windows too). Popping out MOVES the panel's nodes into the new browser window (nothing is copied), so its
//   listeners and state just carry on. Use winDoc(node) / winDoc(node).defaultView for the document / window a node
//   is in right now (sizes, devicePixelRatio, requestAnimationFrame, new elements). addWinRefresh(fn, id) (01): fn
//   runs on every refreshAll() and after a seek, while window `id` is open (and when it's shown or moved).
//   watchSize(el, cb) -> stop(): cb(contentRect) whenever el changes size, in whichever window it's in now (a page's
//   ResizeObserver can't see into another browser window, so this one moves along with the panel).

const svgIcon = (d) =>
  `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
const WIN_ICONS = {
  settings: svgIcon('<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>'),
  assets: svgIcon('<rect x="4" y="4" width="6.5" height="6.5" rx="1"/><circle cx="17" cy="7.2" r="3.3"/><path d="M7.2 13.5 11 20H3.5z"/><path d="M17 13.5v6.5M13.7 16.7h6.6"/>'),
  layerfx: svgIcon('<path d="M11 4.5 3.5 8.5l7.5 4 7.5-4z"/><path d="M3.5 12.5l7.5 4 3-1.6M3.5 16.5l7.5 4 2.5-1.3"/><path d="M18.5 13.5v6M15.5 16.5h6"/>'),
  dockL: svgIcon('<rect x="3.5" y="4.5" width="17" height="15" rx="1.5"/><path d="M4.2 5.2H9v13.6H4.2z" fill="currentColor" stroke="none"/>'),
  dockR: svgIcon('<rect x="3.5" y="4.5" width="17" height="15" rx="1.5"/><path d="M15 5.2h4.8v13.6H15z" fill="currentColor" stroke="none"/>'),
  float: svgIcon('<rect x="3.5" y="4.5" width="17" height="15" rx="1.5"/><rect x="8" y="8.5" width="9" height="7" rx="1" fill="currentColor" stroke="none"/>'),
  pop: svgIcon('<path d="M13.5 4.5h6v6M19.5 4.5 11 13"/><path d="M17 14v5.5H4.5V7H10"/>'),
};
const winIcon = (k) => (!k ? "" : ICON[k] || WIN_ICONS[k] || (String(k).startsWith("<svg") ? k : ""));
// the Window menu and the top bar list them in this order (windows made later by other parts slot in by id)
const WIN_ORDER = ["settings", "fx", "graph", "effects", "tracking", "shots", "speed", "export"];
const winRank = (w) => (WIN_ORDER.includes(w.id) ? WIN_ORDER.indexOf(w.id) : 99);
const WIN_STATES = ["hidden", "float", "left", "right", "popped"];
const WIN_MIN_W = 220, WIN_MIN_H = 120;
const winSaved = store.json("vg-wins", {}); // id -> { state, prev, lastDock, x, y, w, h, grow, shut, order, sx, sy, pw, ph }
const dockCols = { left: $("dock-l"), right: $("side") };
const pops = new Map(); // id -> { w: the browser window, doc, timer }
let winOrder = 1 + Math.max(0, ...Object.values(winSaved).map((s) => +s.order || 0));
let winFocus = null; // the window last clicked (Esc closes it if it's floating)
let winUnloading = false;
let trackAuto = false; // (the Tracking window came up by itself with the Track tool: it goes again with it)

function winSave() {
  if (!winUnloading) store.set("vg-wins", JSON.stringify(winSaved));
}

function makeWin({ id, title, key = "", icon = "", w = 360, h = 420, dock = "float", body, onShow, onHide, open = false }) {
  if (wins.has(id)) return wins.get(id);
  const st = (winSaved[id] ||= {});
  st.w = +st.w || w;
  st.h = +st.h || h;
  st.grow = +st.grow || 1;
  if (!WIN_STATES.includes(st.state)) st.state = open ? dock : "hidden";
  if (st.state === "popped") st.state = "float"; // (after a reload: the browser won't reopen it without a click)
  if (!["float", "left", "right"].includes(st.prev)) st.prev = dock;
  if (!["left", "right"].includes(st.lastDock)) st.lastDock = dock === "left" ? "left" : "right";
  st.order ??= winOrder++;

  const el = document.createElement("section");
  el.className = "win";
  el.dataset.win = id;
  el.hidden = true;
  el.innerHTML =
    `<header class="win-h" title="Drag to move · double-click to dock / float"><button type="button" class="ib win-fold" data-wa="fold" title="Fold away / unfold">${ICON.chevron}</button><span class="win-i">${winIcon(icon)}</span>` +
    `<b class="win-t"></b>${key ? `<kbd class="win-k">${esc(key)}</kbd>` : ""}<span class="grow"></span>` +
    `<button type="button" class="ib" data-wa="left" title="Dock on the left">${WIN_ICONS.dockL}</button>` +
    `<button type="button" class="ib" data-wa="right" title="Dock on the right">${WIN_ICONS.dockR}</button>` +
    `<button type="button" class="ib" data-wa="float" title="Float over the work">${WIN_ICONS.float}</button>` +
    `<button type="button" class="ib" data-wa="pop" title="Pop out into its own window (drag it to your second screen)">${WIN_ICONS.pop}</button>` +
    `<button type="button" class="ib" data-wa="close" title="Close${key ? ` (${esc(key)})` : ""}">${ICON.close}</button></header>` +
    ["n", "e", "s", "w", "ne", "nw", "se", "sw"].map((d) => `<span class="win-rz" data-rz="${d}"></span>`).join("");
  body ||= document.createElement("div");
  body.classList.add("win-b");
  el.querySelector(".win-h").after(body);
  el.querySelector(".win-t").textContent = title;
  document.body.append(el);

  const win = {
    id, el, body, title, key, dock, st, onShow, onHide,
    defaults: { w, h, open }, // (for Reset window layout)
    show: () => winShow(win),
    hide: () => winHide(win),
    toggle: () => {
      if (id === "tracking") trackAuto = false;
      win.isOpen() ? winHide(win) : winShow(win);
    },
    isOpen: () => win.st.state !== "hidden",
    popOut: () => (id === "tracking" && (trackAuto = false), winPopOut(win)),
    dockTo: (where) => (id === "tracking" && (trackAuto = false), winDockTo(win, where)),
    setTitle(t) {
      const b = el.querySelector(".win-t");
      if (b.textContent !== t) b.textContent = t;
      const p = pops.get(id);
      if (p) p.doc.title = `${t} · Shtudio`;
    },
  };
  wins.set(id, win);
  winChrome(win);
  if (icon) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "ib";
    b.dataset.winbtn = id;
    b.title = `${title}${key ? ` (${key})` : ""}`;
    b.innerHTML = winIcon(icon);
    b.onclick = () => win.toggle();
    $("winbtns").append(b);
    [...$("winbtns").children].sort((a, c) => winRank(wins.get(a.dataset.winbtn)) - winRank(wins.get(c.dataset.winbtn))).forEach((x) => $("winbtns").append(x));
  }
  if (st.state !== "hidden") winPlace(win, st.state);
  winMenu();
  return win;
}

// ---- where a window goes: "hidden" | "float" | "left" | "right" (popping out is winPopOut)
function winPlace(win, state) {
  const { el, st } = win;
  const was = st.state;
  st.state = state;
  el.dataset.at = state;
  if (state === "hidden") el.hidden = true;
  else {
    st.prev = state; // (where Show brings it back to)
    el.hidden = false;
    el.classList.toggle("float", state === "float");
    el.classList.toggle("docked", state !== "float");
    if (state === "float") {
      st.shut = false; // (only docked windows fold: a folded one floated as an empty title bar)
      el.classList.remove("shut");
      if (el.parentNode !== document.body) document.body.append(el);
      if (st.x == null) [st.x, st.y] = [Math.round((innerWidth - st.w) / 2 + 30 * (winRank(win) % 5)), 80 + 26 * (winRank(win) % 5)];
      winFit(win);
      winFront(win);
    } else {
      st.lastDock = state;
      if (was !== state || el.parentNode !== dockCols[state]) st.order = winOrder++; // (joins the bottom of the column)
      el.style.cssText = "";
    }
  }
  winLayout();
  winSave();
}
function winShow(win) {
  const { st } = win;
  if (!win.isOpen()) winPlace(win, st.prev || win.dock);
  else if (st.state === "float") winFront(win);
  else if (st.state === "popped") pops.get(win.id)?.w.focus();
  else if (st.shut) ((st.shut = false), winLayout(), winSave());
  win.onShow?.(win);
  winRefreshOne(win, "show");
}
function winHide(win) {
  if (!win.isOpen()) return;
  if (win.st.state === "popped") return popBack(win, "hidden");
  winPlace(win, "hidden");
  if (winFocus === win) winFocus = null;
  win.onHide?.(win);
}
function winDockTo(win, where) {
  if (!["left", "right", "float"].includes(where)) return;
  if (win.st.state === "popped") return popBack(win, where);
  if (where === "float" && win.st.state !== "float" && !win.el.hidden) {
    const r = win.el.getBoundingClientRect(); // (floats where it was, at its floating size)
    [win.st.x, win.st.y] = [r.left - Math.max(0, win.st.w - r.width), r.top];
  }
  winPlace(win, where);
  winRefreshOne(win, "show");
}
function winRefreshOne(win, why) {
  for (const [fn, id] of winRefreshers)
    if (id === win.id)
      try {
        fn(why);
      } catch (err) {
        reportBug(err);
      }
}
// a floating window stays inside the page, at least its minimum size
function winFit(win) {
  const { el, st } = win;
  st.w = Math.round(clamp(st.w, WIN_MIN_W, Math.max(WIN_MIN_W, innerWidth - 8)));
  st.h = Math.round(clamp(st.h, WIN_MIN_H, Math.max(WIN_MIN_H, innerHeight - 8)));
  st.x = Math.round(clamp(st.x, 0, Math.max(0, innerWidth - st.w)));
  st.y = Math.round(clamp(st.y, 0, Math.max(0, innerHeight - st.h)));
  Object.assign(el.style, { left: st.x + "px", top: st.y + "px", width: st.w + "px", height: st.h + "px" });
}
// floating windows sit between the tool tips (40) and the menus (50): the one clicked last on top
function winFront(win) {
  const fl = [...wins.values()].filter((w) => w.st.state === "float" && w !== win).sort((a, b) => (+a.el.style.zIndex || 0) - (+b.el.style.zIndex || 0));
  fl.push(win);
  fl.slice(-8).forEach((w, i) => (w.el.style.zIndex = 41 + i));
}
addEventListener("resize", () => wins.forEach((w) => w.st.state === "float" && winFit(w)));

// ---- the dock columns: the docked windows in order, a draggable line between each two
function winLayout() {
  for (const side of ["left", "right"]) {
    const col = dockCols[side];
    const list = [...wins.values()].filter((w) => w.st.state === side).sort((a, b) => a.st.order - b.st.order);
    const want = [];
    list.forEach((w, i) => {
      if (i) {
        w.split ||= winSplit(w);
        w.split.dataset.above = list[i - 1].id;
        want.push(w.split);
      }
      want.push(w.el);
      w.el.classList.toggle("shut", !!w.st.shut);
      w.el.style.flex = w.st.shut ? "0 0 auto" : `${w.st.grow} 1 0px`;
    });
    // (nodes are only moved when the order changed: moving a panel resets its scroll position)
    const have = [...col.children].filter((n) => n.matches(".win:not([hidden]), .win-split"));
    if (have.length !== want.length || have.some((n, i) => n !== want[i])) want.forEach((n) => col.append(n));
    col.querySelectorAll(":scope > .win-split").forEach((s) => !want.includes(s) && s.remove());
    document.body.classList.toggle(side === "left" ? "dl-on" : "dr-off", side === "left" ? list.length > 0 : !list.length);
  }
  winButtons();
}
// the line above a docked window: drag it to share the height with the window above
function winSplit(win) {
  const s = document.createElement("div");
  s.className = "win-split";
  s.title = "Drag to resize";
  s.addEventListener("pointerdown", (e) => {
    const up = wins.get(s.dataset.above);
    if (!up || up.st.shut || win.st.shut || e.button !== 0) return;
    e.preventDefault();
    const ha = up.el.getBoundingClientRect().height, hb = win.el.getBoundingClientRect().height;
    const g = up.st.grow + win.st.grow, y0 = e.clientY;
    s.classList.add("on");
    whileDragging(
      (m) => {
        if (m.pointerId !== e.pointerId) return; // (another finger on the screen doesn't pull the line about)
        const a = clamp(ha + m.clientY - y0, 60, ha + hb - 60);
        up.st.grow = (g * a) / (ha + hb);
        win.st.grow = g - up.st.grow;
        up.el.style.flex = `${up.st.grow} 1 0px`;
        win.el.style.flex = `${win.st.grow} 1 0px`;
      },
      () => (s.classList.remove("on"), winSave()),
    );
  });
  return s;
}
// the left column's width (the right one is #split-h, 11)
{
  const saved = store.get("vg--lw");
  if (saved) document.documentElement.style.setProperty("--lw", saved);
  $("split-l").addEventListener("pointerdown", (e) => {
    e.preventDefault();
    $("split-l").classList.add("on");
    const x0 = $("dock-l").getBoundingClientRect().left;
    whileDragging(
      (m) => document.documentElement.style.setProperty("--lw", Math.round(clamp(m.clientX - x0, 200, innerWidth * 0.4)) + "px"),
      () => {
        $("split-l").classList.remove("on");
        store.set("vg--lw", getComputedStyle(document.documentElement).getPropertyValue("--lw").trim());
      },
    );
  });
  $("split-l").ondblclick = () => (document.documentElement.style.removeProperty("--lw"), store.remove("vg--lw"));
}

// ---- a window's own chrome: the title bar's buttons, drag to move / undock, double-click, resize edges
function winChrome(win) {
  const { el, st } = win;
  const head = el.querySelector(".win-h");
  head.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-wa]");
    if (b) {
      const a = b.dataset.wa;
      if (a === "close") win.hide();
      else if (a === "fold") winFold(win, !st.shut);
      else if (a === "pop") win.popOut();
      else win.dockTo(a);
    }
  });
  head.addEventListener("dblclick", (e) => {
    if (e.target.closest("button") || st.state === "popped") return;
    win.dockTo(st.state === "float" ? st.lastDock : "float");
  });
  head.addEventListener("pointerdown", (e) => {
    if (e.target.closest("button") || e.button !== 0 || st.state === "popped") return;
    e.preventDefault();
    const slop = e.pointerType === "touch" ? 14 : 8; // (a finger's tap wobbles more than a mouse click)
    if (st.state === "float") {
      // move
      const dx = e.clientX - st.x, dy = e.clientY - st.y;
      whileDragging(
        (m) => m.pointerId === e.pointerId && ((st.x = m.clientX - dx), (st.y = m.clientY - dy), winFit(win)),
        () => winSave(),
      );
      return;
    }
    // docked: a drag pulls it out as a floating window (a click on a folded one unfolds it)
    const x0 = e.clientX, y0 = e.clientY;
    let out = false;
    whileDragging(
      (m) => {
        if (m.pointerId !== e.pointerId || (!out && Math.hypot(m.clientX - x0, m.clientY - y0) < slop)) return;
        [st.x, st.y] = [m.clientX - 80, m.clientY - 12];
        if (!out) ((out = true), win.id === "tracking" && (trackAuto = false), winPlace(win, "float"), winRefreshOne(win, "show"));
        else winFit(win);
      },
      () => (out ? winSave() : st.shut && winFold(win, false)),
    );
  });
  el.addEventListener("pointerdown", (e) => {
    const h = e.target.closest(".win-rz");
    if (!h || st.state !== "float" || e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    const d = h.dataset.rz, x0 = e.clientX, y0 = e.clientY, s0 = { x: st.x, y: st.y, w: st.w, h: st.h };
    whileDragging(
      (m) => {
        if (m.pointerId !== e.pointerId) return;
        const dx = m.clientX - x0, dy = m.clientY - y0;
        if (d.includes("e")) st.w = Math.max(WIN_MIN_W, s0.w + dx);
        if (d.includes("s")) st.h = Math.max(WIN_MIN_H, s0.h + dy);
        if (d.includes("w")) ((st.w = Math.max(WIN_MIN_W, s0.w - dx)), (st.x = s0.x + s0.w - st.w));
        if (d.includes("n")) ((st.h = Math.max(WIN_MIN_H, s0.h - dy)), (st.y = s0.y + s0.h - st.h));
        winFit(win);
      },
      () => winSave(),
    );
  });
}
// fold a docked window down to its title bar (the others share the room), or unfold it
function winFold(win, shut) {
  win.st.shut = shut;
  winLayout();
  winSave();
  if (!shut) winRefreshOne(win, "show");
}
// the window clicked last (Esc closes it if it floats); clicking a floating window brings it to the front
addEventListener(
  "pointerdown",
  (e) => {
    winFocus = wins.get(e.target.closest?.(".win")?.dataset.win) || null;
    if (winFocus?.st.state === "float") winFront(winFocus);
  },
  true,
);
addEventListener(
  "keydown",
  (e) => {
    if (e.key !== "Escape" || !winFocus || winFocus.st.state !== "float" || isTyping(e.target) || rendering) return;
    if (document.querySelector(".ctxm, .curvepop, .menu.open")) return; // (those close first)
    e.preventDefault();
    e.stopImmediatePropagation();
    winFocus.hide();
  },
  true,
);
// each window's key (F2 Settings, Shift+F3 Layer effects…): opens / closes it. Function keys work while typing too.
const keyName = (e) => (e.ctrlKey || e.metaKey ? "Ctrl+" : "") + (e.altKey ? "Alt+" : "") + (e.shiftKey ? "Shift+" : "") + (e.key.length === 1 ? e.key.toUpperCase() : e.key);
addEventListener("keydown", (e) => {
  if (e.repeat || e.defaultPrevented) return;
  const k = keyName(e);
  const win = [...wins.values()].find((w) => w.key === k);
  if (!win || document.querySelector("dialog:modal") || (isTyping(e.target) && !/^(Shift\+)?F\d+$/.test(k))) return;
  e.preventDefault();
  win.toggle();
});

// ---- pop out: the panel moves into its own browser window
function winPopOut(win) {
  const { el, st, id } = win;
  if (st.state === "popped") return (pops.get(id).w.focus(), true);
  const r = el.hidden ? null : el.getBoundingClientRect();
  const pw = Math.round(st.pw || Math.max(320, r?.width || st.w)), ph = Math.round(st.ph || Math.max(240, r?.height || st.h));
  const left = Math.round(st.sx ?? screenX + (r ? r.left : 120) + 24), top = Math.round(st.sy ?? screenY + (r ? r.top : 120) + 48);
  let w = null, doc = null;
  try {
    w = window.open("", `vg-win-${id}`, `popup=yes,width=${pw},height=${ph},left=${left},top=${top}`);
    doc = w && !w.closed ? w.document : null;
  } catch {
    doc = null;
  }
  if (!doc || !doc.body) {
    try {
      w?.close();
    } catch {}
    toast("The browser blocked the pop-out window. Allow pop-ups for this page (the blocked-window icon at the right end of the address bar), then press ⧉ pop out again.", 8000);
    return false;
  }
  if (st.state !== "hidden") st.prev = st.state;
  // a fresh page with the Studio's look: every stylesheet copied over (and any added later, below)
  doc.head.replaceChildren();
  doc.body.replaceChildren();
  doc.documentElement.lang = "en";
  doc.title = `${el.querySelector(".win-t").textContent} · Shtudio`;
  const base = doc.createElement("base");
  base.href = location.href;
  doc.head.append(base);
  document.head.querySelectorAll("style, link[rel=stylesheet]").forEach((n) => copyStyle(n, doc));
  mirrorBody(doc);
  doc.body.append(doc.adoptNode(el)); // (moved, not copied: every listener and bit of state comes along)
  rewatch(el);
  el.hidden = false;
  el.classList.remove("float", "docked", "shut");
  el.classList.add("popped");
  el.style.cssText = "";
  el.dataset.at = "popped";
  st.state = "popped";
  popDocs.add(doc);
  for (const [on, type, fn, o] of winHooks) (on === "doc" ? doc : w).addEventListener(type, fn, o);
  w.addEventListener("keydown", forwardKey);
  w.addEventListener("keyup", forwardKey);
  w.addEventListener("pagehide", () => popBack(win, null)); // (its window closed or reloaded: the panel comes home)
  const timer = setInterval(() => w.closed && popBack(win, null), 1000); // (in case the browser skipped pagehide)
  pops.set(id, { w, doc, timer });
  if (winFocus === win) winFocus = null;
  winLayout();
  winSave();
  w.focus();
  win.onShow?.(win);
  winRefreshOne(win, "show");
  return true;
}
// back from its own window: to `to` ("hidden" | "float" | "left" | "right"), or null: where it was before
function popBack(win, to) {
  const p = pops.get(win.id);
  if (!p) return;
  pops.delete(win.id);
  clearInterval(p.timer);
  popDocs.delete(p.doc);
  const { w } = p, st = win.st;
  try {
    if (!w.closed) Object.assign(st, { sx: w.screenX, sy: w.screenY, pw: w.innerWidth, ph: w.innerHeight }); // (it opens there next time)
  } catch {}
  if (winUnloading) return; // (the Studio itself is closing: it's remembered as popped, and floats after a reload)
  document.body.append(document.adoptNode(win.el));
  rewatch(win.el);
  win.el.classList.remove("popped");
  st.state = "hidden";
  const dest = to || st.prev || "float";
  winPlace(win, dest);
  try {
    if (!w.closed) w.close();
  } catch {}
  if (dest === "hidden") win.onHide?.(win);
  else winRefreshOne(win, "show");
}
// ---- sizes of things inside a panel that may move between windows
const sizeWatch = new Set(); // { el, cb, ro }
function watchSize(el, cb) {
  const w = { el, cb, ro: null };
  sizeWatch.add(w);
  reobserve(w);
  return () => (w.ro?.disconnect(), sizeWatch.delete(w));
}
function reobserve(w) {
  w.ro?.disconnect();
  const RO = winDoc(w.el).defaultView?.ResizeObserver || ResizeObserver;
  w.ro = new RO((es) => w.cb(es[0].contentRect, w.el));
  w.ro.observe(w.el);
}
const rewatch = (root) => sizeWatch.forEach((w) => root.contains(w.el) && reobserve(w));
// one stylesheet into a popped-out window's page (the rules as text, so it looks right at once)
function copyStyle(n, doc) {
  let c = null;
  if (n.tagName === "STYLE") {
    c = doc.createElement("style");
    c.textContent = n.textContent;
  } else {
    try {
      const rules = n.sheet?.cssRules;
      if (rules) {
        c = doc.createElement("style");
        c.textContent = Array.from(rules, (r) => r.cssText).join("\n");
      }
    } catch {}
    if (!c) {
      c = doc.createElement("link");
      c.rel = "stylesheet";
      c.href = n.href;
    }
  }
  doc.head.append(c);
}
// the page's body classes (tool, Full tool set, dock…) steer some panel styles: popped-out pages get them too
const mirrorBody = (doc) => {
  doc.body.className = document.body.className + " popwin";
  doc.body.dataset.tool = document.body.dataset.tool || "";
};
new MutationObserver(() => popDocs.forEach(mirrorBody)).observe(document.body, { attributes: true, attributeFilter: ["class", "data-tool"] });
new MutationObserver((ms) => {
  for (const m of ms) for (const n of m.addedNodes) if (n.matches?.("style, link[rel=stylesheet]")) popDocs.forEach((d) => copyStyle(n, d));
}).observe(document.head, { childList: true });
// keys pressed in a popped-out window work the Studio (Space plays, Ctrl+Z undoes…), except while typing in a field
function forwardKey(e) {
  if (e.defaultPrevented || isTyping(e.target) || e.target.isContentEditable) return;
  const ev = new KeyboardEvent(e.type, {
    key: e.key, code: e.code, location: e.location, repeat: e.repeat,
    ctrlKey: e.ctrlKey, shiftKey: e.shiftKey, altKey: e.altKey, metaKey: e.metaKey, bubbles: true, cancelable: true,
  });
  document.body.dispatchEvent(ev);
  if (ev.defaultPrevented || e.key === " " || e.key === "Tab") e.preventDefault(); // (not a click on the focused button)
}
// the Studio closing or reloading: its popped-out windows close too
addEventListener("pagehide", () => {
  winUnloading = true;
  for (const p of pops.values())
    try {
      p.w.close();
    } catch {}
});

// ---- the Window menu (10) and the top bar's window buttons
let winMenuQueued = false;
function winMenu() {
  if (winMenuQueued) return;
  winMenuQueued = true;
  queueMicrotask(() => {
    winMenuQueued = false;
    const items = MENUS.find((m) => m[0] === "Window")[1];
    items.length = 0;
    for (const w of [...wins.values()].sort((a, b) => winRank(a) - winRank(b)))
      items.push([w.title, w.key, null, { chk: () => w.isOpen(), run: () => w.toggle() }]);
    if (!wins.has("speed") && typeof openSpeed === "function") items.push(["Speed", "Shift+S", null, { run: () => openSpeed() }]); // (27: made on first use)
    items.push("-", ["Reset window layout", "", () => resetWins()]);
    buildMenus();
  });
}
function winButtons() {
  for (const b of $("winbtns").children) b.classList.toggle("on", !!wins.get(b.dataset.winbtn)?.isOpen());
}
// Window ▸ Reset window layout: Settings docked on the right, the rest closed, default sizes
function resetWins() {
  for (const w of wins.values()) if (w.st.state === "popped") popBack(w, "hidden");
  for (const k of Object.keys(winSaved)) delete winSaved[k];
  for (const v of ["--lw", "--sw"]) (document.documentElement.style.removeProperty(v), store.remove("vg" + v));
  for (const w of wins.values()) {
    const d = w.defaults;
    for (const k of Object.keys(w.st)) delete w.st[k]; // (the same object: the window's own code holds on to it)
    Object.assign(w.st, { w: d.w, h: d.h, grow: 1, prev: w.dock, lastDock: w.dock === "left" ? "left" : "right", order: winOrder++, state: "hidden" });
    winSaved[w.id] = w.st;
    w.el.style.cssText = "";
    w.el.classList.remove("float", "docked", "shut");
    winPlace(w, d.open ? w.dock : "hidden");
  }
  if (S) refreshAll(); // (a panel that was closed or folded catches up)
  toast("Window layout reset: Settings on the right, everything else closed.");
}

// ---- the windows
// Settings: the tool's options (Select has none) above the selected layer's properties
{
  const b = document.createElement("div");
  b.className = "settings-b";
  b.append($("optbar"), $("props"));
  makeWin({ id: "settings", title: "Settings", key: "F2", icon: "settings", dock: "right", w: 320, h: 560, body: b, open: true });
  addWinRefresh((why) => why === "show" && S && renderProps(), "settings"); // (seeking skips it while it's closed or folded)
}
// Layer effects: the effects of every selected layer (14)
makeWin({ id: "effects", title: "Layer effects", key: "Shift+F3", icon: "layerfx", dock: "float", w: 560, h: 440, body: $("fxwin"), onShow: () => renderFxWin() });
addWinRefresh((why) => why !== "seek" && renderFxWin(), "effects");
// Tracking: the Track tool's bar, and every tracker in the scene (click one to open it in the Track tool)
const trkBody = document.createElement("div");
trkBody.className = "trk";
trkBody.innerHTML = `<div class="trk-bar"></div><p class="hint trk-off">Pick the Track tool (M) to make a tracker, or click one below to check or fix it.</p><div class="trk-list"></div>`;
trkBody.querySelector(".trk-bar").append($("trackbar"));
let trkKey = "";
function renderTrackList() {
  trkBody.querySelector(".trk-off").hidden = tool === "track";
  if (!S) return;
  const ks = (S.tracks || []).filter(isTracker), cur = tool === "track" && trackPick?.editing;
  const rows = ks.map((k) => {
    const kind = k.mode === "surface" ? "Surface" : k.points?.length === 2 ? "2 points" : "1 point";
    const done = !!(k.plane?.length || k.motion);
    const q = Array.isArray(k.quality) && k.quality.length ? Math.round((k.quality.reduce((a, b) => a + b, 0) / k.quality.length) * 100) : null;
    let slips = 0, low = false;
    for (const v of Array.isArray(k.quality) ? k.quality : []) (v < 0.5 && !low && slips++, (low = v < 0.5));
    const n = layersOn(k).length;
    return (
      `<button type="button" class="trk-row ${k.id === cur ? "on" : ""}" data-trk="${esc(k.id)}" title="Open it in the Track tool">` +
      `<b>${esc(k.name)}</b><span class="hint">${kind} · ${n} layer${n === 1 ? "" : "s"}</span>` +
      `<span class="trk-st ${done ? "ok" : "no"}">${done ? "tracked" : "not tracked"}</span>` +
      `<span class="trk-q" title="How well it matched the footage, on average">${q === null ? "–" : q + "%"}</span>` +
      `<span class="trk-sl ${slips ? "bad" : ""}" title="Places where it slipped (orange ticks on the timeline)">${slips} slip${slips === 1 ? "" : "s"}</span></button>`
    );
  });
  const html = rows.length ? rows.join("") : `<p class="empty">No trackers yet. Track tool (M): drag a box over a wall, a sign or a screen, then ⌖ Track.</p>`;
  if (html === trkKey) return;
  trkKey = html;
  trkBody.querySelector(".trk-list").innerHTML = html;
}
trkBody.querySelector(".trk-list").addEventListener("click", (e) => {
  const b = e.target.closest("[data-trk]");
  if (!b || !trackById(b.dataset.trk)) return;
  if (tool !== "track" || !trackPick) startPointTrack(null);
  if (!trackPick) return; // (no footage: startPointTrack said so)
  editTracker(b.dataset.trk);
  syncTrackBar();
  draw();
});
makeWin({ id: "tracking", title: "Tracking", key: "F7", icon: "track", dock: "right", w: 340, h: 380, body: trkBody, onShow: () => renderTrackList() });
addWinRefresh((why) => why !== "seek" && renderTrackList(), "tracking");
// the Track tool brings the Tracking window (where it was last); if it came by itself, it goes with the tool
function winToolChanged(t) {
  const w = wins.get("tracking");
  if (!w) return;
  if (t === "track" && !w.isOpen()) {
    w.show();
    trackAuto = true;
  } else if (t === "track") renderTrackList();
  else if (trackAuto) {
    trackAuto = false;
    if (w.isOpen() && w.st.state !== "popped") w.hide();
  }
}
// Shots: switch shots, add one, trim this one, its sound (18)
makeWin({
  id: "shots", title: "Shots", key: "F8", icon: "footage", dock: "float", w: 560, h: 470, body: $("shotdlg"),
  onShow: (w) => (video ? fillShots() : (toast("Shots work on a video's project (open a video from the launcher)."), queueMicrotask(() => w.hide()))),
});
// Export: standalone files in a folder you choose (09)
makeWin({ id: "export", title: "Export", key: "Ctrl+M", dock: "float", w: 460, h: 420, body: $("export"), onShow: () => fillExport() });

// (for the tests: where each window is, and whether it's playing)
Object.assign(window.studioTest, { wins: () => Object.fromEntries([...wins].map(([k, w]) => [k, w.st.state])), playing: () => playing, watchSize });
