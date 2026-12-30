// ---- right-click menus
// The open menu's own close: takes the menu away and its click-outside / Esc listeners with it (however it closes),
// so no listener or detached menu is left behind
let closeCtx = null;
function ctxMenu(e, items) {
  e.preventDefault();
  closeCtx?.();
  document.querySelector(".ctxm")?.remove();
  // (opens in the window that was clicked: the page, or a popped-out panel)
  const doc = winDoc(e.target), w = doc.defaultView || window;
  const m = doc.createElement("div");
  m.className = "mlist ctxm";
  m.innerHTML = items
    .filter(Boolean)
    .map((it, i) => (it === "-" ? "<hr>" : `<button class="mi ${it[3] ? "chk" : ""}" data-i="${i}" ${it[2] ? "" : "disabled"}><span>${it[0]}</span><span class="k">${it[1] || ""}</span></button>`))
    .join("");
  doc.body.appendChild(m);
  const r = m.getBoundingClientRect();
  m.style.left = Math.min(e.clientX, w.innerWidth - r.width - 6) + "px";
  m.style.top = Math.min(e.clientY, w.innerHeight - r.height - 6) + "px";
  const list = items.filter(Boolean);
  const close = () => {
    m.remove();
    w.removeEventListener("pointerdown", off, true);
    w.removeEventListener("keydown", esc, true);
    if (closeCtx === close) closeCtx = null;
  };
  // (added at once, not after a timeout: the press that opened the menu has already gone by, and a timeout that
  // fired after the menu closed used to leave its listener on the page for good)
  const off = (ev) => !m.contains(ev.target) && close();
  const esc = (ev) => ev.key === "Escape" && (ev.stopImmediatePropagation(), close());
  w.addEventListener("pointerdown", off, true);
  w.addEventListener("keydown", esc, true);
  closeCtx = close;
  m.querySelectorAll(".mi").forEach((b) => (b.onclick = () => (close(), list[b.dataset.i][2]())));
}
const EASE_ITEMS = (fn, cur) => Object.keys(EASES).map((k) => [EASE_NAMES[k], "", () => fn(k), cur === k]);
function layerMenu(e) {
  const L = layer();
  const n = sels.size;
  ctxMenu(e, [
    n === 1 && ["Rename…", "", () => {
      const v = prompt("Layer name:", L.name);
      if (v) edit(() => (L.name = v));
    }],
    fxWinLayers().length > 0 && ["Layer effects…", "Shift+F3", () => openFxWin()],
    ["Track to footage…", "M", () => startPointTrack(L)],
    n === 1 && trackerOf(L) && ["Unpin from the tracker", "", () => stopPointTrack(L)],
    n === 1 && L.type === "image" && !L.seq && ["Remove background…", "", () => openBgDialog(L)],
    n === 1 && L.type === "image" && !L.seq && ["Turn into shapes…", "", () => openVecDialog(L)],
    ["Save as asset…", "", () => saveAssetPrompt()],
    ["Duplicate", "Ctrl+D", () => press("d", C)],
    ["Delete", "Del", () => press("Delete")],
    "-",
    ["Bring forward", "Ctrl+]", () => press("]", C)],
    ["Send backward", "Ctrl+[", () => press("[", C)],
    "-",
    ["Start at playhead", "Alt+[", () => press("[", { altKey: true })],
    ["End at playhead", "Alt+]", () => press("]", { altKey: true })],
    L && L.out != null && ["Remove end point", "", () => edit(() => selectedLayers().forEach((M) => delete M.out))],
    "-",
    n > 1 && !(L && foldOf(L)) ? ["Combine into one row", "", () => combineSel()] : null,
    n > 1 ? ["Group", "Ctrl+G", () => press("g", C)] : null,
    L && L.group ? ["Ungroup", "Ctrl+Shift+G", () => press("g", { ...C, shiftKey: true })] : null,
    ["Hide", "Ctrl+3", () => press("3", C)],
    ["Lock", "Ctrl+L", () => press("l", C)],
    "-",
    ["Keyframe all properties", "Shift+K", () => press("K", { shiftKey: true })],
    ["Copy keyframes", "Ctrl+Alt+C", () => copyKeys()],
    ["Paste keyframes at playhead", "Ctrl+Alt+V", clip ? () => pasteKeys() : null],
  ]);
}
function keyMenu(e, id, t) {
  const L = layer(id);
  const cur = keyProps(L).map((p) => L.keys[p].find((k) => near(k[0], t))).find(Boolean);
  ctxMenu(e, [
    ["Go to keyframe", "", () => seek(t)],
    ["Delete keyframe", "", () => {
      seek(t);
      edit(() => keyProps(L).forEach((p) => keyIndex(L, p) >= 0 && toggleKey(L, p)));
    }],
    "-",
    ...EASE_ITEMS((k) => edit(() => keyProps(L).forEach((p) => L.keys[p].forEach((q) => near(q[0], t) && (q[2] = k)))), cur && cur[2]),
    "-",
    ["Custom curve…", "", () => {
      seek(t);
      setTimeout(() => $("pp-kease") && openCurve($("pp-kease"), "pp-kease"), 0);
    }],
  ]);
}
cv.addEventListener("contextmenu", (e) => {
  if (!S) return;
  const p = toScene(e);
  const hit = [...S.layers].reverse().find((L) => {
    if (L.visible === false || L.locked) return false;
    const b = bbox(L, T);
    return b && p[0] >= b[0] && p[0] <= b[2] && p[1] >= b[1] && p[1] <= b[3];
  });
  if (hit) {
    if (!sels.has(hit.id)) (select(hit.id), refreshAll());
    return layerMenu(e);
  }
  ctxMenu(e, [
    ["Paste keyframes at playhead", "Ctrl+Alt+V", clip && sels.size ? () => pasteKeys() : null],
    ["Select all", "Ctrl+A", () => press("a", C)],
    "-",
    ["Place picture or video…", "", () => $("f-image").click()],
    "-",
    ["Fit frame", "0", () => press("0")],
    ["100%", "1", () => press("1")],
    "-",
    hasFootage() && ["Show footage", "", toggle("o-bg").run, $("o-bg").checked],
    ["Onion skin", "", toggle("o-onion").run, $("o-onion").checked],
  ]);
});
$("tl-rows").addEventListener("contextmenu", (e) => {
  const d = e.target.closest(".dia");
  if (d) {
    if (!sels.has(d.dataset.id)) (select(d.dataset.id), refreshAll());
    return keyMenu(e, d.dataset.id, +d.dataset.t);
  }
  const r = e.target.closest(".trow[data-id]");
  if (!r) return;
  if (!sels.has(r.dataset.id)) (select(r.dataset.id), refreshAll());
  layerMenu(e);
});

// ---- copy / paste keyframes (times kept relative to the first one; pasted at the playhead)
let clip = null;
function copyKeys() {
  const L = layer();
  if (!L) return;
  const ks = Object.entries(L.keys || {}).filter(([p, v]) => PROPS.includes(p) && v.length);
  if (!ks.length) return toast("This layer has no keyframes to copy.");
  const t0 = Math.min(...ks.flatMap(([, v]) => v.map((k) => k[0])));
  clip = Object.fromEntries(ks.map(([p, v]) => [p, v.map((k) => [k[0] - t0, k[1], k[2]])]));
  toast(`Copied ${ks.reduce((n, [, v]) => n + v.length, 0)} keyframes. Select a layer, move the playhead, Ctrl+Alt+V.`);
}
function pasteKeys() {
  if (!clip || !sels.size) return;
  edit(() =>
    selectedLayers().forEach((L) => {
      L.keys ||= {};
      for (const [p, v] of Object.entries(clip))
        for (const [dt, val, ea] of v) {
          const t = snap(T + dt);
          const ks = (L.keys[p] ||= []);
          const i = ks.findIndex((k) => near(k[0], t));
          if (i >= 0) ks[i] = [t, val, ea];
          else ks.push([t, val, ea]);
          ks.sort((a, b) => a[0] - b[0]);
        }
    }),
  );
}
addEventListener("keydown", (e) => {
  if (!S || isTyping(e.target) || !(e.ctrlKey || e.metaKey) || !e.altKey) return; // Ctrl+Alt+C / V (Ctrl+C / V: layers)
  const k = e.key.toLowerCase();
  if (k === "c" && sels.size) (e.preventDefault(), copyKeys());
  else if (k === "v" && clip && sels.size) (e.preventDefault(), pasteKeys());
});

// ---- Properties sections fold away (click the heading); remembered between sessions
// less-used sections start folded (open them once and that's remembered)
const folded = new Set([].concat(store.json("vg-folded", ["stretch & skew", "styles", "your styles", "stick to"])));
new MutationObserver(() => {
  const el = $("props");
  for (const h of el.querySelectorAll(":scope > h3:not(.fold)")) {
    h.classList.add("fold");
    const key = (h.textContent.split("·")[0] || "").trim().toLowerCase();
    if (!key) continue;
    const box = document.createElement("div");
    box.className = "sec";
    while (h.nextSibling && !(h.nextSibling.nodeType === 1 && h.nextSibling.tagName === "H3")) box.appendChild(h.nextSibling);
    h.after(box);
    h.insertAdjacentHTML("afterbegin", ICON.chevron);
    h.classList.toggle("shut", folded.has(key));
    h.onclick = () => {
      h.classList.toggle("shut");
      h.classList.contains("shut") ? folded.add(key) : folded.delete(key);
      store.set("vg-folded", JSON.stringify([...folded]));
    };
  }
}).observe($("props"), { childList: true });

// ---- drag the panel edges to resize (remembered)
for (const [id, v, min, max, dir] of [["split-v", "--tlh", 120, 0.7, "y"], ["split-h", "--sw", 240, 0.45, "x"]]) {
  const saved = store.get("vg" + v);
  if (saved) document.documentElement.style.setProperty(v, saved);
  $(id).addEventListener("pointerdown", (e) => {
    e.preventDefault();
    $(id).classList.add("on");
    whileDragging(
      (m) => {
        const px = dir === "y" ? innerHeight - m.clientY - 22 : innerWidth - m.clientX;
        const lim = (dir === "y" ? innerHeight : innerWidth) * max;
        document.documentElement.style.setProperty(v, Math.round(clamp(px, min, lim)) + "px");
      },
      () => {
        $(id).classList.remove("on");
        store.set("vg" + v, getComputedStyle(document.documentElement).getPropertyValue(v).trim());
        renderTimeline();
      },
    );
  });
  $(id).ondblclick = () => {
    document.documentElement.style.removeProperty(v);
    store.remove("vg" + v);
    renderTimeline();
  };
}

// ---- Scroll the mouse wheel over any dropdown (font, ease, line style…) to step through its choices and see each
// one live, like Photoshop's font box. A run of wheel steps on one box is one undo step.
let wheelRun = null;
onDocs(
  "wheel",
  (e) => {
    const el = e.target.closest("select");
    if (!el || el.disabled || el.dataset.nowheel !== undefined) return;
    e.preventDefault();
    const opts = [...el.options].filter((o) => !o.disabled && o.value !== "" && o.value !== "__mixed");
    const i = opts.findIndex((o) => o.value === el.value);
    const next = opts[clamp(i + (e.deltaY > 0 ? 1 : -1), 0, opts.length - 1)];
    if (!next || next.value === el.value) return;
    const now = performance.now(), key = el.id || el.dataset.fx || "";
    if (!wheelRun || wheelRun.key !== key || now - wheelRun.at > 1200) wheelRun = { key, open: true };
    wheelRun.at = now;
    el.value = next.value;
    const endRun = startUndoRun(wheelRun);
    el.dispatchEvent(new Event("change", { bubbles: true }));
    endRun();
  },
  { passive: false },
);
