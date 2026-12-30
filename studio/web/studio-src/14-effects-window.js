// ---- Effects window (like Photoshop's Layer Style / After Effects' Effects): every effect listed with a tick box.
// Tick to turn one on (it's added with its default settings), untick to turn it off (its settings are kept).
// Click a name to see its settings on the right. The window (22: "Layer effects", Shift+F3) stays open while you work,
// follows the selection, and can be docked or popped out like the others.
// Several layers selected: everything here changes all of them, one undo step each. Their effects are matched by type
// and count: the 1st Blur on one layer goes with the 1st Blur on the others, the 2nd with the 2nd, wherever they sit in
// each layer's order. An effect is named that way: "blur.0" is the 1st Blur. Locked layers and mattes are left out.
let fxPick = null; // the effect shown on the right ("blur.0")
function fxWinLayers() {
  if (sels.size > 1) return selectedLayers().filter((L) => !L.matte && !L.locked);
  const L = sel && layer();
  return L && !L.matte ? [L] : [];
}
const fxNth = (L, key) => {
  const [type, n] = key.split(".");
  return (L.filters || []).filter((f) => f.type === type)[n];
};
function openFxWin() {
  if (!fxWinLayers().length) return toast(sels.size > 1 ? "These layers are all locked or mattes." : "Select a layer first (mattes have no effects).");
  wins.get("effects").show(); // (renders it)
}
// put the effect on a layer that lacks it: a copy from the first layer that has it (settings and keyframes), or a new one
function fxGive(L, key, Ls) {
  const [type, n] = key.split(".");
  for (let i = 0; i <= n; i++) {
    if (fxNth(L, `${type}.${i}`)) continue;
    const M = Ls.find((G) => fxNth(G, `${type}.${i}`)), src = M && fxNth(M, `${type}.${i}`);
    const f = src ? { ...src, id: newId() } : newFx(type);
    (L.filters ||= []).push(f);
    if (src) for (const p of Object.keys(FX[type].params)) if (M.keys?.[fxKey(src, p)]) (L.keys ||= {})[fxKey(f, p)] = structuredClone(M.keys[fxKey(src, p)]);
  }
  fxNth(L, key).on = true;
}
function renderFxWin() {
  const Ls = fxWinLayers(), many = Ls.length > 1;
  const body = $("fxw-body");
  const win = wins.get("effects");
  if (!Ls.length) {
    win?.setTitle("Layer effects");
    body.innerHTML = `<p class="empty">${sels.size > 1 ? "These layers are all locked or mattes." : "Select a layer to see its effects."}</p>`;
    return;
  }
  win?.setTitle(`Layer effects · ${many ? `${Ls.length} layers` : Ls[0].name}`);
  const can = (type) => Ls.filter((L) => FX[type].kind !== "geom" || L.type === "stroke"); // (line boil: drawn lines only)
  const isOn = (L, key) => { const f = fxNth(L, key); return !!f && f.on !== false; };
  const groups = {}, keys = [];
  for (const [k, d] of Object.entries(FX)) {
    if (!can(k).length) continue;
    // (one row per type; with several layers, one more for each time some layer has it again)
    const n = many ? Math.max(1, ...Ls.map((L) => (L.filters || []).filter((f) => f.type === k).length)) : 1;
    for (let i = 0; i < n; i++) (groups[d.group] ||= []).push(`${k}.${i}`), keys.push(`${k}.${i}`);
  }
  const first = Ls.flatMap((L) => L.filters || []).find((f) => FX[f.type]);
  fxPick ||= `${first?.type || Object.keys(FX)[0]}.0`;
  const pick = keys.includes(fxPick) ? fxPick : keys.includes(`${fxPick.split(".")[0]}.0`) ? `${fxPick.split(".")[0]}.0` : keys[0];
  const type = pick.split(".")[0], all = can(type);
  const nameOf = (key) => { const [k, n] = key.split("."); return FX[k].name + (+n ? ` ${+n + 1}` : ""); };
  const list = Object.entries(groups)
    .map(
      ([g, ks]) =>
        `<div class="fxg">${g}</div>` +
        ks
          .map((key) => {
            const k = key.split(".")[0], of = can(k), on = of.filter((L) => isOn(L, key)).length, some = on > 0 && on < of.length;
            return `<div class="fxli ${key === pick ? "on" : ""}" data-pick="${key}"><input type="checkbox" data-fxtype="${k}" ${on === of.length ? "checked" : ""} ${some ? `data-some title="Tick to put it on all ${of.length}"` : ""}><span>${nameOf(key)}</span>${some ? `<span class="fxn">on ${on} of ${of.length}</span>` : ""}</div>`;
          })
          .join(""),
    )
    .join("");
  // the layers that have the picked effect, each with its own copy of it
  const own = () => fxWinLayers().map((L) => [L, fxNth(L, pick)]).filter(([, f]) => f);
  const has = own(), f = has[0]?.[1];
  let right = `<h4>${nameOf(pick)}</h4>`;
  if (many) {
    const on = all.filter((L) => isOn(L, pick)).length;
    // where it runs in each layer's stack (they can differ)
    const at = has.map(([L, g]) => [L.filters.indexOf(g), L.filters.length]);
    const place = shared(at.map(([i, n]) => `${i + 1} of ${n}`));
    if (f)
      right = `<div class="fxhd">${right}<span class="kbtns"><button data-fxgo="-1" title="Run earlier (on every layer)" ${at.some(([i]) => i > 0) ? "" : "disabled"}>${ICON.up}</button><button data-fxgo="1" title="Run later (on every layer)" ${at.some(([i, n]) => i < n - 1) ? "" : "disabled"}>${ICON.down}</button><button data-fxreset title="Back to its default settings, on every layer (removes its keyframes)">Reset</button><button data-fxrm title="Remove it from every layer">${ICON.trash}</button></span></div>
        ${on < all.length ? `<div class="fxpart"><span>${on ? `On ${on} of ${all.length} layers` : "Turned off"}</span><button data-fxall title="Layers that don't have it get a copy, with the same settings">${on ? "Put it on" : "Turn on for"} all ${all.length}</button></div>` : ""}
        ${at.some(([, n]) => n > 1) ? `<p class="hint">Order: ${place || "differs between the layers"}</p>` : ""}`;
    if (all.length < Ls.length) right += `<p class="hint">Drawn lines only: ${all.length} of these ${Ls.length} layers.</p>`;
  }
  if (!f) right += `<p class="hint">Tick it on the left to add it to ${many ? `${all.length === 1 ? "that layer" : `all ${all.length} layers`}` : "this layer"}.</p>`;
  else
    right += Object.entries(FX[type].params)
      .map(([p, spec]) => {
        if (spec.type === "color") {
          const vs = has.map(([, g]) => g[p]);
          return row(spec.label, `<input type="color" data-fxc="${f.id}.${p}" value="${f[p]}">`, mixedBtn(vs, `data-fxsame="${p}"`));
        }
        const v = shared(has.map(([L, g]) => +(+fxVal(L, g, p, T)).toFixed(3)));
        const keyed = has.some(([L, g]) => L.keys?.[fxKey(g, p)]?.length), here = has.every(([L, g]) => keyIndex(L, fxKey(g, p)) >= 0);
        return row(
          spec.label,
          numS(`fxw-${f.id}-${p}`, v, spec.step, spec.min, spec.max, `data-fx="${f.id}.${p}" min="${spec.min}" max="${spec.max}"`),
          keyBtns(fxKey(f, p), keyed, here),
        );
      })
      .join("") + `<p class="hint">◆ keyframes a setting at the playhead${many ? ", on every layer" : ""}.</p>`;
  if (sels.size > 1 && Ls.length < sels.size) right += `<p class="hint">Left out: ${sels.size - Ls.length} locked or matte.</p>`;
  const scroll = body.querySelector(".fxlist")?.scrollTop;
  body.innerHTML = `<div class="fxlist">${list}</div><div class="fxset">${right}</div>`;
  if (scroll) body.querySelector(".fxlist").scrollTop = scroll;

  const each = (sel, fn) => body.querySelectorAll(sel).forEach(fn);
  // change the picked effect on every layer that has it: fn(layer, its effect)
  const change = (fn) => edit(() => own().forEach(([L, g]) => fn(L, g)));
  const give = (key) => edit(() => {
    const Gs = fxWinLayers();
    Gs.filter((L) => FX[key.split(".")[0]].kind !== "geom" || L.type === "stroke").forEach((L) => fxGive(L, key, Gs));
  });
  each("[data-some]", (c) => (c.indeterminate = true)); // (ticking it then puts it on all)
  each("[data-pick]", (d) => {
    d.onclick = (e) => {
      if (e.target.matches("input")) return;
      fxPick = d.dataset.pick;
      renderFxWin();
    };
    const c = d.querySelector("input");
    c.onchange = () => {
      const key = (fxPick = d.dataset.pick);
      if (c.checked) give(key);
      else edit(() => fxWinLayers().forEach((L) => fxNth(L, key) && (fxNth(L, key).on = false)));
    };
  });
  each("[data-fx]", (inp) => {
    const p = inp.dataset.fx.split(".")[1], spec = FX[type].params[p];
    inp.onchange = () => (!many || inp.value !== "") && change((L, g) => setProp(L, fxKey(g, p), clamp(+inp.value, spec.min, spec.max)));
  });
  each("[data-fxc]", (inp) => (inp.onchange = () => change((L, g) => (g[inp.dataset.fxc.split(".")[1]] = inp.value))));
  each("[data-fxsame]", (b) => (b.onclick = () => change((L, g) => (g[b.dataset.fxsame] = f[b.dataset.fxsame]))));
  // ◆: a key on every layer that has none here; when they all have one, it's taken off them all
  each("[data-key]", (b) => {
    const p = b.dataset.key.split(".")[2], here = ([L, g]) => keyIndex(L, fxKey(g, p)) >= 0;
    b.onclick = () => {
      const on = own().every(here);
      edit(() => own().forEach((x) => here(x) === on && toggleKey(x[0], fxKey(x[1], p))));
    };
  });
  each("[data-kprev],[data-knext]", (b) => {
    b.onclick = () => {
      const p = (b.dataset.kprev || b.dataset.knext).split(".")[2];
      const ts = own().flatMap(([L, g]) => (L.keys?.[fxKey(g, p)] || []).map((k) => k[0])).sort((x, y) => x - y);
      const t = b.dataset.kprev ? ts.filter((x) => x < T - 1e-6).at(-1) : ts.find((x) => x > T + 1e-6);
      if (t !== undefined) seek(t);
    };
  });
  each("[data-fxall]", (b) => (b.onclick = () => give(pick)));
  each("[data-fxrm]", (b) => (b.onclick = () => change((L, g) => removeFx(L, g.id))));
  each("[data-fxreset]", (b) => (b.onclick = () => change((L, g) => (dropFxKeys(L, g.id), Object.assign(g, { ...newFx(type), id: g.id, on: g.on })))));
  // earlier / later: one step in each layer's own order (past its own twin, the 1st Blur becomes the 2nd: stay on it)
  each("[data-fxgo]", (b) => {
    b.onclick = () => {
      const d = +b.dataset.fxgo, [L0, g0] = own()[0];
      if (L0.filters[L0.filters.indexOf(g0) + d]?.type === type) fxPick = `${type}.${+pick.split(".")[1] + d}`;
      change((L, g) => {
        const i = L.filters.indexOf(g), j = i + d;
        if (L.filters[j]) [L.filters[i], L.filters[j]] = [L.filters[j], L.filters[i]];
      });
    };
  });
}
