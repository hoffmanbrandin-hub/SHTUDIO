// ------------------------------------------------------------------ 23. Assets
// One searchable panel of everything ready-made (effects with settings are added in Layer effects, 14), like After Effects' Effects & Presets or FL Studio's
// browser: tabs across the top, a search box over all of them, ★ favourites and a Recent row.
// Double-click (or Enter) applies an item to the selected layers, or adds a new layer for things that make one
// (callouts, text, spotlight, icons). Drag an item onto the frame to add it there (or apply it to the layer you drop on).
// Every list is built from the Studio's own data (EXITS, LOOPS, the callout pack, the icon sets, styles),
// so anything new there shows up here without touching this file.
//   buildFxBrowser(el): fills el (it may live in a popped-out window: only el's own document is used)
//   refreshFxBrowser(): what depends on the selection (dimmed items, "applies to") — cheap, call it after every change
const FXB_TABS = [
  ["callouts", "Callouts"],
  ["text", "Text animations"],
  ["motion", "Motion"],
  ["spot", "Spotlight & Heroes"],
  ["icons", "Icons"],
  ["styles", "Styles"],
];
const FXB_TEXT_MODES = { write: "write on", wipe: "wipe on", fade: "fade in" }; // (the text draw modes besides LETTER_MODES)
const FXB_HEROES = { outline: "Hero outline", glow: "Hero glow", front: "Heroes in front" };
const FXB_MIME = "text/x-vgfx";
const fxbData = { assets: null, icons: null, calloutLayers: new Map() }; // fetched lists (shared by every mount)
const fxbMounts = new Set(); // every built browser: { el, root, tab, q, focusId }
let fxbFavs = store.json("vg-fx-fav", []);
let fxbRecent = store.json("vg-fx-recent", []);
if (!Array.isArray(fxbFavs)) fxbFavs = [];
if (!Array.isArray(fxbRecent)) fxbRecent = [];
const fxbSaveLists = () => (store.set("vg-fx-fav", JSON.stringify(fxbFavs)), store.set("vg-fx-recent", JSON.stringify(fxbRecent)));
function fxbForget(gone) {
  if (!fxbFavs.some(gone) && !fxbRecent.some(gone)) return;
  fxbFavs = fxbFavs.filter((id) => !gone(id));
  fxbRecent = fxbRecent.filter((id) => !gone(id));
  fxbSaveLists();
}
fxbForget((id) => /^fx(win$|:)/.test(id)); // (effects used to be listed here too: they're in Layer effects now)
const SET_LABEL = { heroes: "Heroes", items: "Items", abilities: "Abilities", "hero cards": "Hero cards", ranks: "Ranks" };
const iconName = (set, n) => n.replace(/\.\w+$/, "").replace(set === "ranks" ? /^\d+ / : "", ""); // ("11 Eternus.png": numbered to list in order)

// ---- which layers an item works on (selected, without mattes; some only on text)
const fxbSelected = () => (S ? selectedLayers().filter((L) => !L.matte) : []);
const fxbTargetsOf = (it) => (it.only ? fxbSelected().filter(it.only) : fxbSelected());
const fxbNamesOf = (Ls) => (Ls.length === 1 ? Ls[0].name : `${Ls.length} layers`);
// in the middle of the frame, or where an item was dropped (% of the frame)
const fxbAt = (at) => at || [50, 50];
// with several layers made: move them so their middle sits at the drop point (no extra undo step: called inside edit)
function fxbMoveTo(Ls, at) {
  if (!at || !Ls.length) return;
  const cx = Ls.reduce((s, L) => s + (L.anchor?.[0] ?? 50), 0) / Ls.length;
  const cy = Ls.reduce((s, L) => s + (L.anchor?.[1] ?? 50), 0) / Ls.length;
  Ls.forEach((L) => moveLayer(L, at[0] - cx, at[1] - cy));
}
function fxbNewText(text, draw, extra, at) {
  const [x, y] = fxbAt(at);
  addLayer("text", "text " + text.slice(0, 20), {
    ...surfaceStick(),
    text,
    font: "Montserrat-ExtraBold.ttf",
    color: "#ffffff",
    shear: 0,
    box_pct: [x - 12, y - 4, x + 12, y + 4],
    anchor: [x, y],
    draw: { start: snap(T), end: snap(T + 0.5), ease: "linear", ...draw },
    ...extra,
  });
}

// ---- every item, built from the Studio's data (again only when that data changes: new assets, icons or styles)
let fxbMemo = null;
function fxbItems() {
  const key = [fxbData.assets, fxbData.icons, userStyles, Object.keys(STYLES).length];
  if (fxbMemo && fxbMemo.key.every((v, i) => v === key[i])) return fxbMemo.out;
  const out = [];
  fxbMemo = { key, out };
  const add = (o) => out.push(o);
  // Callouts: the user's saved assets, then the built-in callout pack
  if (fxbData.assets)
    for (const a of fxbData.assets)
      add({
        id: "asset:" + a.name, tab: "callouts", name: a.name, group: a.builtin ? "Callout pack" : "Your assets",
        hint: `${a.builtin ? "Callout" : "Your asset"}: ${a.layers} layer${a.layers === 1 ? "" : "s"}, ${(+a.length || 0).toFixed(1)} s. Added at the playhead.`,
        creates: true, preview: a.builtin ? "callout" : null, asset: a.name, mine: !a.builtin,
        run: (at) => fxbInsertAsset(a.name, at),
      });
  // Text: the draw-on modes (on the selected text, or a new text layer), and count up
  for (const [m, n] of Object.entries({ ...FXB_TEXT_MODES, ...LETTER_MODES }))
    add({
      id: "text:" + m, tab: "text", name: n, group: LETTER_MODES[m] ? "Letter by letter" : "Draw on",
      hint: `Text that appears: ${n}. On the selected text, or a new text layer.`, textItem: true, only: (L) => L.type === "text",
      run: (at) => {
        const Ls = fxbTargetsOf({ only: (L) => L.type === "text" });
        if (!Ls.length) return fxbNewText(LETTER_MODES[m] ? "YOUR TEXT" : "Your text", { mode: m, end: snap(T + (LETTER_MODES[m] ? 0.8 : 0.5)), ease: LETTER_MODES[m] ? "out" : "linear" }, {}, at);
        edit(() => Ls.forEach((L) => {
          L.draw ||= { start: snap(T), end: snap(T + 0.5), ease: "linear" };
          if (L.draw.end - L.draw.start < 0.05) L.draw.end = snap(L.draw.start + 0.5);
          L.draw.mode = m;
        }));
      },
    });
  add({
    id: "text:count", tab: "text", name: "Count up {n}", group: "Numbers",
    hint: "Damage numbers, scores: {n} in the text counts 0 → 1000 over the draw-on (set From → to in Properties).",
    textItem: true, only: (L) => L.type === "text",
    run: (at) => {
      const Ls = fxbTargetsOf({ only: (L) => L.type === "text" });
      const count = (L) => {
        L.count ||= { from: 0, to: 1000, decimals: 0 };
        if (!String(L.text).includes("{n}")) L.text = "{n}";
        if (!L.draw || L.draw.end - L.draw.start < 0.05) L.draw = { ...(L.draw || {}), start: snap(T), end: snap(T + 0.6), ease: "out", mode: "fade" };
      };
      if (!Ls.length) return fxbNewText("{n}", { mode: "fade", end: snap(T + 0.6), ease: "out" }, { count: { from: 0, to: 1000, decimals: 0 } }, at);
      edit(() => Ls.forEach(count));
    },
  });
  // Motion: exits and loops (no keyframes needed), and camera moves of the whole shot
  for (const [m, n] of Object.entries(EXITS))
    add({
      id: "exit:" + m, tab: "motion", name: n, group: "Exits", needs: true,
      hint: `Exit: ${n} just before the layer ends (its end on the timeline, or the end of the scene).`,
      run: (_, Ls) => edit(() => Ls.forEach((L) => (L.exit = { mode: m, dur: L.exit?.dur || 0.5 }))),
    });
  for (const [m, n] of Object.entries(LOOPS))
    add({
      id: "loop:" + m, tab: "motion", name: n, group: "Loops", needs: true,
      hint: `Loop: ${n}, all the time it's on screen (no keyframes; Properties ▸ Exit & loop sets amount and speed).`,
      run: (_, Ls) => edit(() => Ls.forEach((L) => (L.loopfx = { amt: 1, speed: m === "spin" ? 0.25 : 1, ...(L.loopfx || {}), mode: m }))),
    });
  for (const n of Object.keys(CAM_PRESETS))
    add({
      id: "cam:" + n, tab: "motion", name: n, group: "Camera moves",
      hint: `Camera: ${n} of the whole shot, at the playhead (Space to see it).`,
      run: () => addCamPreset(n),
    });
  // Spotlight & heroes
  add({
    id: "spot", tab: "spot", name: "Spotlight", group: "Spotlight", creates: true,
    hint: "Darkens everything outside a soft circle. Drag / scale it over what matters; M pins it to a hero so it follows.",
    run: (at) => {
      addSpotlight();
      const L = layer();
      // (placed at the drop point as part of the same undo step: the step saved before it was added)
      if (at && L && L.spot) (moveLayer(L, at[0] - 50, at[1] - 50), (dirty = true), refreshAll());
    },
  });
  for (const [m, n] of Object.entries(FXB_HEROES))
    add({
      id: "hero:" + m, tab: "spot", name: n + "…", group: "Heroes from Dolly", creates: true, dolly: true,
      hint: `${n}: the linked Dolly take's players, following the footage frame by frame.`,
      run: () => {
        if ($("hr-mode")) $("hr-mode").value = m;
        openHeroes();
      },
    });
  // Icons: the downloaded Deadlock icon sets
  if (fxbData.icons)
    for (const [set, names] of Object.entries(fxbData.icons))
      for (const n of names)
        add({
          id: `icon:${set}/${n}`, tab: "icons", set, name: iconName(set, n), group: SET_LABEL[set] || set, creates: true,
          img: `/kit/${encodeURIComponent(set)}/${encodeURIComponent(n)}`, hint: `${SET_LABEL[set] || set} icon from the Deadlock wiki: pops in at the playhead.`,
          run: (at) => fxbInsertIcon(set, n, at),
        });
  // Styles: the one-click styles, then your saved ones
  for (const n of Object.keys(STYLES))
    add({
      id: "style:" + n, tab: "styles", name: n, group: "Styles", needs: true,
      hint: `Style: ${n}. Sets up the keyframes for you; adjust them after.`,
      run: (_, Ls) => edit(() => Ls.forEach((L) => ((L.keys ||= {}), STYLES[n](L)))),
    });
  for (const n of Object.keys(userStyles).sort())
    add({
      id: "ustyle:" + n, tab: "styles", name: n, group: "Your styles", needs: true,
      hint: `Your style “${n}”: its motion, draw-on timing and look (saved from Properties ▸ Save as style).`,
      run: (_, Ls) => edit(() => Ls.forEach((L) => applyStyle(L, userStyles[n]))),
    });
  return out;
}
const fxbById = (id) => {
  const its = fxbItems();
  if (fxbMemo.byId?.size !== its.length) fxbMemo.byId = new Map(its.map((it) => [it.id, it]));
  return fxbMemo.byId.get(id);
};

// ---- adding things that come from the app (callouts, icons)
async function fxbInsertAsset(name, at) {
  const r = await post("/api/assets", { action: "load", name, at: snap(T), folder: FOLDER, grab: GRAB });
  if (r.error) return toast("⚠ " + esc(r.error));
  const group = newId().slice(0, 8);
  edit(() => {
    const made = r.layers.map((L) => ({ ...L, id: newId(), ...(r.layers.length > 1 ? { group } : {}) }));
    fxbMoveTo(made, at);
    S.layers.push(...made);
    sels = new Set(made.map((M) => M.id));
    sel = made.at(-1).id;
  });
  toast(`“${esc(name)}” added at ${timecode(snap(T))}. Drag it into place; Ctrl+Shift+G ungroups it to tweak one part.`);
}
async function fxbInsertIcon(set, n, at) {
  const r = await post("/api/kit", { action: "insert", set, name: n, folder: FOLDER, grab: GRAB });
  if (r.error) return toast("⚠ " + esc(r.error));
  addLayer("image", iconName(set, n), {
    ...surfaceStick(), src: r.src, w_pct: set === "hero cards" ? 16 : set === "ranks" ? 12 : 7, anchor: fxbAt(at),
    draw: { start: snap(T), end: snap(T + 0.25), ease: "back", mode: "pop" },
  });
}
async function fxbLoadAssets() {
  const r = await post("/api/assets", { action: "list" });
  if (r.error) return;
  fxbData.assets = r.assets || [];
  fxbRenderAll();
}
async function fxbDeleteAsset(name) {
  if (!confirm(`Delete the asset “${name}”?`)) return;
  const r = await post("/api/assets", { action: "delete", name });
  if (r.error) return toast("⚠ " + esc(r.error));
  fxbData.assets = r.assets || [];
  fxbForget((id) => id === "asset:" + name);
  fxbRenderAll();
}
async function fxbLoadIcons() {
  const r = await post("/api/kit", { action: "list" });
  if (r.error) return;
  fxbData.icons = r.sets || {};
  fxbRenderAll();
}

const openAssets = () => wins.get("fx").show();

// ---- applying: one undo step each (the run functions use edit / addLayer once)
function fxbApply(id, at = null, onLayer = null) {
  const it = fxbById(id);
  if (!it || !S) return;
  if (onLayer && !it.creates && (!it.textItem || onLayer.type === "text") && !sels.has(onLayer.id)) (select(onLayer.id), refreshAll());
  const Ls = fxbTargetsOf(it);
  if (it.needs && !Ls.length) return toast(`Select a layer first, then apply ${esc(it.name)}.`);
  if (it.dolly && !S.dolly) return toast("Link the Dolly take first (File ▸ Link a Dolly take). Export it in Dolly with Players ticked.", 6000);
  fxbRecent = [id, ...fxbRecent.filter((x) => x !== id)].slice(0, 8);
  fxbSaveLists();
  it.run(at, Ls);
  fxbRenderAll(true); // (the Recent row)
}
function fxbToggleFav(id) {
  fxbFavs = fxbFavs.includes(id) ? fxbFavs.filter((x) => x !== id) : [...fxbFavs, id];
  fxbSaveLists();
  fxbRenderAll(true);
}

// ---- the panel
const FXB_CSS = `
.fxb{display:flex;flex-direction:column;height:100%;min-height:0;background:var(--bg1);color:var(--txt);font:12px/1.35 var(--ui);outline:none}
.fxb-tabs{display:flex;flex-wrap:wrap;gap:1px;background:var(--edge);border-bottom:1px solid var(--edge)}
.fxb-tab{flex:1 1 auto;padding:4px 7px;border:0;border-radius:0;background:var(--bg2);color:var(--mut);font:inherit;font-size:11px;cursor:pointer;white-space:nowrap}
.fxb-tab:hover{background:var(--bg3);color:var(--txt)}
.fxb-tab.on{background:var(--bg1);color:var(--txt);box-shadow:inset 0 2px 0 var(--acc)}
.fxb-tab .n{color:var(--dim);margin-left:3px;font-size:10px}
.fxb-top{display:flex;gap:4px;padding:5px 6px;border-bottom:1px solid var(--line2)}
.fxb-q{flex:1;min-width:0;background:var(--bg3);border:1px solid var(--line);color:var(--txt);border-radius:3px;padding:3px 6px;font:inherit}
.fxb-q:focus{border-color:var(--acc);outline:none}
.fxb-rows{padding:3px 6px;border-bottom:1px solid var(--line2);display:flex;flex-direction:column;gap:3px}
.fxb-row{display:flex;align-items:center;gap:3px;overflow-x:auto;scrollbar-width:thin}
.fxb-row>b{color:var(--dim);font-weight:normal;font-size:10px;text-transform:uppercase;letter-spacing:.04em;width:50px;flex:none}
.fxb-chip{padding:1px 7px;border:1px solid var(--line);border-radius:10px;background:var(--bg2);color:var(--txt);font-size:11px;cursor:pointer;flex:none;max-width:130px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.fxb-list{flex:1;min-height:0;overflow:auto;padding:2px 0 6px}
.fxb-g{padding:6px 8px 2px;color:var(--dim);font-size:10px;text-transform:uppercase;letter-spacing:.05em;display:flex;gap:6px;align-items:center}
.fxb-g button{margin-left:auto;background:none;border:0;color:var(--acc2);font:inherit;font-size:10px;cursor:pointer;text-transform:none;letter-spacing:0}
.fxb-it{display:flex;align-items:center;gap:6px;padding:3px 8px;cursor:default;user-select:none;outline:none;border-left:2px solid transparent}
.fxb-it:hover{background:var(--bg3)}
.fxb-it:focus,.fxb-chip:focus{background:var(--bg4);border-left-color:var(--acc);outline:none}
.fxb-chip:focus{border-color:var(--acc)}
.fxb-it.off,.fxb-chip.off{opacity:.42}
.fxb-it .ic{width:18px;height:18px;flex:none;display:grid;place-items:center;color:var(--mut);font-size:10px}
.fxb-it .ic img{width:18px;height:18px;object-fit:contain}
.fxb-it .nm{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.fxb-it .st,.fxb-it .del{background:none;border:0;color:var(--dim);cursor:pointer;padding:0 2px;margin:0;font-size:12px;height:18px;min-height:0;line-height:18px;visibility:hidden}
.fxb-it:hover .st,.fxb-it:focus .st,.fxb-it .st.on,.fxb-it:hover .del,.fxb-it:focus .del{visibility:visible}
.fxb-it .del .ic{width:13px;height:13px;color:inherit;display:block}
.fxb-it .del:hover{color:var(--txt)}
.fxb-it .st.on{color:var(--key)}
.fxb-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(58px,1fr));gap:2px;padding:2px 6px}
.fxb-grid .fxb-it{flex-direction:column;gap:1px;padding:4px 2px;border-left:0;border-radius:3px;font-size:10px;text-align:center}
.fxb-grid .fxb-it .ic,.fxb-grid .fxb-it .ic img{width:36px;height:36px}
.fxb-grid .fxb-it .nm{width:100%}
.fxb-grid .fxb-it{position:relative}
.fxb-grid .fxb-it .st{position:absolute;top:0;right:0}
.fxb-sets{display:flex;flex-wrap:wrap;gap:3px;padding:6px 8px 2px}
.fxb-sets .on{border-color:var(--acc);background:var(--bg4)}
.fxb-sets .n{color:var(--dim);margin-left:3px;font-size:10px}
.fxb-rows[hidden]{display:none}
.fxb-empty{padding:14px 10px;color:var(--mut);text-align:center}
.fxb-empty.sm{padding:2px 8px 4px;font-size:11px;text-align:left}
.fxb-empty .go,.fxb-g .go{background:var(--accbtn);color:#fff;border:0;border-radius:3px;padding:4px 10px;font:inherit;cursor:pointer;margin-top:6px}
.fxb-info{border-top:1px solid var(--line2);padding:5px 8px;min-height:42px;color:var(--mut);display:flex;gap:8px;align-items:flex-start}
.fxb-info .pv{width:44px;height:30px;flex:none;background:#000;border-radius:2px}
.fxb-info .pv:empty{display:none}
.fxb-info .to{color:var(--txt)}
.fxb-info .to.warn{color:var(--key)}
`;
function fxbCss(doc) {
  for (const d of new Set([document, doc]))
    if (!d.getElementById("fxbrowser-css")) {
      const s = d.createElement("style");
      s.id = "fxbrowser-css";
      s.textContent = FXB_CSS;
      d.head.appendChild(s);
    }
}
function buildFxBrowser(el) {
  const doc = el.ownerDocument;
  fxbCss(doc);
  for (const m of fxbMounts) if (m.el === el || !fxbAlive(m)) fxbMounts.delete(m); // (building again: the old one goes)
  const root = doc.createElement("div");
  root.className = "fxb";
  root.tabIndex = -1;
  root.innerHTML = `<div class="fxb-tabs" role="tablist"></div>
    <div class="fxb-top"><input class="fxb-q" type="search" placeholder="Search all  ( / )" spellcheck="false" aria-label="Search assets"></div>
    <div class="fxb-rows"></div><div class="fxb-list" role="listbox"></div>
    <div class="fxb-info"><span class="pv"></span><span class="tx"></span></div>`;
  el.replaceChildren(root);
  const m = { el, root, tab: store.get("vg-fx-tab") || "callouts", set: "", q: "", focusId: null };
  if (!FXB_TABS.some(([k]) => k === m.tab)) m.tab = "callouts";
  fxbMounts.add(m);
  const q = root.querySelector(".fxb-q");
  // listeners live on nodes inside root: building again replaces root, and its listeners go with it
  root.querySelector(".fxb-tabs").addEventListener("click", (e) => {
    const b = e.target.closest("[data-tab]");
    if (!b) return;
    m.tab = b.dataset.tab;
    store.set("vg-fx-tab", m.tab);
    if (m.tab === "callouts") fxbLoadAssets();
    if (m.tab === "icons" && !fxbData.icons) fxbLoadIcons();
    fxbRender(m);
  });
  q.addEventListener("input", () => {
    m.q = q.value.trim().toLowerCase();
    if (m.q && !fxbData.icons) fxbLoadIcons();
    fxbRender(m);
  });
  root.addEventListener("click", (e) => {
    const st = e.target.closest(".st"), del = e.target.closest(".del"), btn = e.target.closest("[data-act]");
    if (st) return fxbToggleFav(st.closest("[data-id]").dataset.id);
    if (del) return fxbDeleteAsset(fxbById(del.closest("[data-id]").dataset.id).asset);
    if (btn) {
      const a = btn.dataset.act;
      if (a === "icon-set") (m.set = btn.dataset.set), fxbRender(m);
      else if (a === "icons-fetch") fetchIcons();
      else if (a === "icons-reload") fxbLoadIcons();
      else if (a === "assets-reload") fxbLoadAssets();
      else if (a === "asset-save") saveAssetPrompt();
      return;
    }
    const it = e.target.closest("[data-id]");
    if (it) it.focus();
  });
  root.addEventListener("dblclick", (e) => {
    const it = e.target.closest("[data-id]");
    if (it && !e.target.closest(".st, .del")) fxbApply(it.dataset.id);
  });
  root.addEventListener("mouseover", (e) => {
    const it = e.target.closest("[data-id]");
    if (it) fxbInfo(m, it.dataset.id);
  });
  root.addEventListener("focusin", (e) => {
    const it = e.target.closest("[data-id]");
    if (it) (m.focusId = it.dataset.id), fxbInfo(m, it.dataset.id);
  });
  root.addEventListener("dragstart", (e) => {
    const it = e.target.closest("[data-id]");
    if (!it) return;
    e.dataTransfer.setData(FXB_MIME, it.dataset.id);
    e.dataTransfer.setData("text/plain", "vgfx:" + it.dataset.id);
    e.dataTransfer.effectAllowed = "copy";
  });
  root.addEventListener("keydown", (e) => {
    const inQ = e.target === q;
    if (e.key === "/" && !inQ) return (e.preventDefault(), e.stopPropagation(), q.focus(), q.select());
    if (inQ && e.key === "Escape" && q.value) return (e.stopPropagation(), (q.value = ""), (m.q = ""), fxbRender(m));
    const items = [...root.querySelectorAll(".fxb-list [data-id]")];
    const cur = e.target.closest?.("[data-id]");
    if (e.key === "Enter" && cur) return (e.preventDefault(), e.stopPropagation(), fxbApply(cur.dataset.id));
    if (inQ && e.key === "Enter" && items.length) return (e.preventDefault(), e.stopPropagation(), fxbApply(items[0].dataset.id));
    const step = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[e.key];
    if (!step || (inQ && (e.key === "ArrowLeft" || e.key === "ArrowRight"))) return;
    e.preventDefault();
    e.stopPropagation(); // (the arrows step frames / nudge layers elsewhere in the Studio)
    if (!items.length) return;
    const i = items.indexOf(cur);
    const next = items[i < 0 ? (step > 0 ? 0 : items.length - 1) : clamp(i + step, 0, items.length - 1)];
    next.focus();
    next.scrollIntoView({ block: "nearest" });
  });
  if (!fxbData.assets) fxbLoadAssets();
  if (m.tab === "icons" && !fxbData.icons) fxbLoadIcons();
  fxbRender(m);
}
// still on screen? (its element taken out, or the popped-out window it was in closed)
const fxbAlive = (m) => m.root.isConnected && !!m.el.ownerDocument.defaultView && !m.el.ownerDocument.defaultView.closed;
function fxbRenderAll(keepFocus) {
  for (const m of [...fxbMounts]) {
    if (!fxbAlive(m)) {
      fxbMounts.delete(m);
      continue;
    }
    fxbRender(m, keepFocus);
  }
}
const fxbChip = (it) =>
  `<button type="button" class="fxb-chip" data-id="${esc(it.id)}" draggable="true" tabindex="-1" title="${esc(it.hint)}">${esc(it.name)}</button>`;
function fxbItemHtml(it) {
  const fav = fxbFavs.includes(it.id);
  const ic = it.img ? `<img loading="lazy" src="${it.img}" alt="">` : esc({ callouts: "◯", text: "T", motion: "↝", spot: "◐", styles: "✦" }[it.tab] || "•");
  return `<div class="fxb-it" data-id="${esc(it.id)}" role="option" tabindex="-1" draggable="true"><span class="ic">${ic}</span><span class="nm">${esc(it.name)}</span>${it.mine ? `<button type="button" class="del" tabindex="-1" title="Delete this asset">${ICON.trash}</button>` : ""}<button type="button" class="st ${fav ? "on" : ""}" tabindex="-1" title="${fav ? "Remove from" : "Add to"} favourites">${fav ? "★" : "☆"}</button></div>`;
}
// group a list by its .group, with an optional button in a group's heading
function fxbGroups(items, grid) {
  const groups = new Map();
  for (const it of items) (groups.get(it.group) || groups.set(it.group, []).get(it.group)).push(it);
  return [...groups].map(([g, its]) => `<div class="fxb-g">${esc(g)}</div>${grid ? `<div class="fxb-grid">${its.map(fxbItemHtml).join("")}</div>` : its.map(fxbItemHtml).join("")}`).join("");
}
function fxbRender(m, keepFocus = false) {
  const { root } = m;
  const items = (m.items = fxbItems());
  const counts = {};
  for (const it of items) counts[it.tab] = (counts[it.tab] || 0) + 1;
  root.querySelector(".fxb-tabs").innerHTML = FXB_TABS.map(
    ([k, n]) => `<button type="button" class="fxb-tab ${k === m.tab && !m.q ? "on" : ""}" data-tab="${k}" role="tab" tabindex="-1">${n}${counts[k] ? `<span class="n">${counts[k]}</span>` : ""}</button>`,
  ).join("");
  // favourites + recent: chips on every tab
  const byId = new Map(items.map((it) => [it.id, it]));
  const favs = fxbFavs.map((id) => byId.get(id)).filter(Boolean), rec = fxbRecent.map((id) => byId.get(id)).filter(Boolean);
  const rows = root.querySelector(".fxb-rows");
  rows.hidden = !favs.length && !rec.length;
  rows.innerHTML = (favs.length ? `<div class="fxb-row"><b>★ Favs</b>${favs.map(fxbChip).join("")}</div>` : "") + (rec.length ? `<div class="fxb-row"><b>Recent</b>${rec.map(fxbChip).join("")}</div>` : "");
  // the list: one tab, or the search over all of them
  let html = "";
  if (m.q) {
    const words = m.q.split(/\s+/);
    const hit = items.filter((it) => words.every((w) => `${it.name} ${it.group} ${it.hint}`.toLowerCase().includes(w)));
    for (const [k, n] of FXB_TABS) {
      const its = hit.filter((it) => it.tab === k).slice(0, k === "icons" ? 60 : 200);
      if (its.length) html += `<div class="fxb-g">${esc(n)}</div>` + (k === "icons" ? `<div class="fxb-grid">${its.map(fxbItemHtml).join("")}</div>` : its.map(fxbItemHtml).join(""));
    }
    if (!html) html = `<p class="fxb-empty">Nothing matches “${esc(m.q)}”.<br>Glow, blur, outline and other effects are in Layer effects (Shift+F3).</p>`;
  } else {
    const its = items.filter((it) => it.tab === m.tab);
    if (m.tab === "callouts")
      html = `<div class="fxb-g">Callouts &amp; assets<button type="button" data-act="asset-save" title="Save the selected layers as your own asset (any scene)">＋ Save selected</button><button type="button" data-act="assets-reload" title="Read the list again">↻</button></div>` +
        (fxbData.assets && !its.some((it) => it.mine) ? `<p class="fxb-empty sm">None of your own yet. Select some layers, then ＋ Save selected: you can use them again in any scene.</p>` : "") +
        (fxbData.assets ? fxbGroups(its) || `<p class="fxb-empty">No callouts.</p>` : `<p class="fxb-empty">Loading…</p>`);
    else if (m.tab === "icons") {
      const sets = Object.keys(fxbData.icons || {}), have = sets.length;
      if (!sets.includes(m.set)) m.set = "";
      const pick = (k, n, c) => `<button type="button" class="fxb-chip ${k === m.set ? "on" : ""}" data-act="icon-set" data-set="${esc(k)}">${esc(n)}<span class="n">${c}</span></button>`;
      html = !fxbData.icons
        ? `<p class="fxb-empty">Loading…</p>`
        : have
          ? `<div class="fxb-sets">${pick("", "All", its.length)}${sets.map((k) => pick(k, SET_LABEL[k] || k, fxbData.icons[k].length)).join("")}</div>` +
            fxbGroups(its.filter((it) => !m.set || it.set === m.set), true) + `<div class="fxb-g">From the Deadlock community wiki<button type="button" data-act="icons-fetch">Check for new icons</button><button type="button" data-act="icons-reload" title="Read the list again">↻</button></div>`
          : `<div class="fxb-empty">No Deadlock icons on this PC yet.<br><button type="button" class="go" data-act="icons-fetch">Download Deadlock icons</button><br><span style="font-size:11px">Heroes, items, abilities and ranks from deadlock.wiki (a few minutes, about 50 MB; only once). <a href="#" data-act="icons-reload">Done? Show them</a></span></div>`;
    } else html = fxbGroups(its) || `<p class="fxb-empty">Nothing here yet.</p>`;
  }
  const list = root.querySelector(".fxb-list");
  const hadFocus = keepFocus && root.contains(root.ownerDocument.activeElement) && root.ownerDocument.activeElement.closest("[data-id]");
  const top = list.scrollTop;
  list.innerHTML = html;
  list.scrollTop = top;
  if (hadFocus && m.focusId) {
    const f = [...list.querySelectorAll("[data-id]")].find((x) => x.dataset.id === m.focusId);
    if (f) f.focus({ preventScroll: true });
  }
  fxbRefreshOne(m, byId);
}
// the selection-dependent part: dimmed items and the "applies to" line (no rebuilding, so it can run on every change)
function fxbRefreshOne(m, byId) {
  if (!byId) (fxbById(""), (byId = fxbMemo.byId));
  const sel1 = fxbSelected();
  for (const n of m.root.querySelectorAll("[data-id]")) {
    const it = byId.get(n.dataset.id);
    const off = !!(it && ((it.needs && !sel1.length) || (it.dolly && !S?.dolly)));
    if (n.classList.contains("off") !== off) n.classList.toggle("off", off);
    const tip = !it ? "" : off ? (it.dolly ? "Link a Dolly take first (File menu)" : "Select a layer first") : it.hint;
    if (n.title !== tip) n.title = tip;
  }
  fxbInfo(m, m.focusId, byId);
}
function refreshFxBrowser() {
  for (const m of [...fxbMounts]) {
    if (!fxbAlive(m)) {
      fxbMounts.delete(m);
      continue;
    }
    if (m.items !== fxbItems()) fxbRender(m, true); // (styles saved / deleted since: the lists change too)
    else fxbRefreshOne(m);
  }
}
// the line at the bottom: what the item does and what it will apply to (with a small picture where it's cheap)
function fxbInfo(m, id, byId) {
  const it = id && (byId ? byId.get(id) : fxbById(id));
  const pv = m.root.querySelector(".fxb-info .pv"), tx = m.root.querySelector(".fxb-info .tx");
  if (!it) {
    const Ls = fxbSelected();
    tx.innerHTML = `Double-click or Enter applies · drag onto the frame to place · ☆ keeps a favourite.<br><span class="to">${Ls.length ? "Selected: " + esc(fxbNamesOf(Ls)) : "Nothing selected"}</span>`;
    pv.replaceChildren();
    return;
  }
  const Ls = fxbTargetsOf(it);
  const to = it.dolly && !S?.dolly
    ? `<span class="to warn">Needs a linked Dolly take</span>`
    : it.creates
      ? `<span class="to">Adds a new layer</span>`
      : it.textItem
        ? `<span class="to">${Ls.length ? "Applies to: " + esc(fxbNamesOf(Ls)) : "Adds a new text layer"}</span>`
        : it.needs
          ? Ls.length ? `<span class="to">Applies to: ${esc(fxbNamesOf(Ls))}</span>` : `<span class="to warn">Select a layer first</span>`
          : `<span class="to">The whole shot</span>`;
  tx.innerHTML = `<b>${esc(it.name)}</b> · ${esc(it.hint)}<br>${to}`;
  if (it.img) {
    if (pv.firstChild?.getAttribute?.("src") !== it.img) {
      const im = m.root.ownerDocument.createElement("img");
      im.src = it.img;
      im.style.cssText = "width:100%;height:100%;object-fit:contain";
      pv.replaceChildren(im);
    }
  } else if (it.preview === "callout") fxbCalloutPreview(m, it.asset, pv);
  else pv.replaceChildren();
}
// a built-in callout as a tiny drawing (its lines and text, from the pack's own layers; asked for once each)
async function fxbCalloutPreview(m, name, pv) {
  pv.dataset.for = name;
  let Ls = fxbData.calloutLayers.get(name);
  if (!Ls) {
    pv.replaceChildren();
    fxbData.calloutLayers.set(name, []);
    const r = await post("/api/assets", { action: "load", name, at: 0, folder: FOLDER, grab: GRAB });
    Ls = r.error ? [] : r.layers;
    fxbData.calloutLayers.set(name, Ls);
  }
  if (pv.dataset.for !== name || !Ls.length) return;
  const xs = [], ys = [];
  for (const L of Ls) for (const q of L.points || (L.box_pct ? [[L.box_pct[0], L.box_pct[1]], [L.box_pct[2], L.box_pct[3]]] : [])) (xs.push(q[0]), ys.push(q[1]));
  if (!xs.length) return;
  const x0 = Math.min(...xs) - 2, y0 = Math.min(...ys) - 2, w = Math.max(...xs) - x0 + 2, h = Math.max(...ys) - y0 + 2;
  const parts = Ls.map((L) =>
    L.points
      ? `<polyline points="${L.points.map((q) => `${q[0]},${q[1]}`).join(" ")}" fill="${L.fill || "none"}" stroke="${L.color || "#fff"}" stroke-width="${Math.max(0.4, (L.width_pct || 0.5) * 1.2)}" stroke-linecap="round" stroke-linejoin="round"/>`
      : `<text x="${(L.box_pct[0] + L.box_pct[2]) / 2}" y="${(L.box_pct[1] + L.box_pct[3]) / 2}" fill="${L.color || "#fff"}" font-size="${(L.box_pct[3] - L.box_pct[1]) * 0.6}" text-anchor="middle" dominant-baseline="middle" font-family="sans-serif" font-weight="bold">${esc(String(L.text || "").replace("{n}", "123"))}</text>`,
  );
  pv.innerHTML = `<svg viewBox="${x0} ${y0} ${w} ${h}" width="100%" height="100%" preserveAspectRatio="xMidYMid meet">${parts.join("")}</svg>`;
}

// ---- dropping an item on the frame: added there (or applied to the layer it's dropped on)
cv.addEventListener("dragover", (e) => {
  const ty = [...(e.dataTransfer?.types || [])];
  if (ty.includes(FXB_MIME) || ty.includes("text/plain")) (e.preventDefault(), (e.dataTransfer.dropEffect = "copy"));
});
cv.addEventListener("drop", (e) => {
  const raw = e.dataTransfer.getData(FXB_MIME) || (e.dataTransfer.getData("text/plain").match(/^vgfx:(.+)$/s) || [])[1];
  if (!raw || !S) return;
  e.preventDefault();
  const p = toScene(e);
  const at = pctPt(p).map((v) => +clamp(v, 0, 100).toFixed(3));
  fxbApply(raw, at, layerAt(p));
});

// tests: mount the browser in any element / find out what it did
if (window.studioTest)
  Object.assign(window.studioTest, {
    fxMount: (node) => {
      let d = node;
      if (!d) {
        d = document.getElementById("fxb-test") || document.createElement("div");
        d.id = "fxb-test";
        d.style.cssText = "position:fixed;right:10px;top:60px;width:320px;height:560px;z-index:50;border:1px solid #000";
        document.body.appendChild(d);
      }
      buildFxBrowser(d);
      return true;
    },
    fxRefresh: () => refreshFxBrowser(),
    fxApply: (id, at) => fxbApply(id, at),
    fxMounts: () => fxbMounts.size,
    fxItemIds: () => fxbItems().map((it) => it.id),
    selectMany: (ids) => ((sels = new Set(ids)), (sel = ids.at(-1) || null), refreshAll()),
  });
