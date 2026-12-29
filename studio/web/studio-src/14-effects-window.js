// ---- Effects window (like Photoshop's Layer Style / After Effects' Effects): every effect listed with a tick box.
// Tick to turn one on (it's added with its default settings), untick to turn it off (its settings are kept).
// Click a name to see its settings on the right. The window (22: "Layer effects", Shift+F3) stays open while you work,
// follows the selection, and can be docked or popped out like the others.
let fxPick = null;
function openFxWin() {
  const L = sel && layer();
  if (!L || L.matte) return toast("Select a layer first (mattes have no effects).");
  wins.get("effects").show(); // (renders it)
}
function renderFxWin() {
  const L = sel && layer();
  const body = $("fxw-body");
  const win = wins.get("effects");
  if (!L || L.matte) {
    win?.setTitle("Layer effects");
    body.innerHTML = `<p class="empty">Select a layer to see its effects.</p>`;
    return;
  }
  win?.setTitle(`Layer effects · ${L.name}`);
  const has = (k) => (L.filters || []).find((f) => f.type === k);
  const groups = {};
  for (const [k, d] of Object.entries(FX)) if (d.kind !== "geom" || L.type === "stroke") (groups[d.group] ||= []).push(k);
  if (!fxPick || !FX[fxPick]) fxPick = (L.filters || [])[0]?.type || Object.keys(FX)[0];
  const list = Object.entries(groups)
    .map(
      ([g, ks]) =>
        `<div class="fxg">${g}</div>` +
        ks
          .map((k) => {
            const f = has(k), on = f && f.on !== false;
            return `<div class="fxli ${k === fxPick ? "on" : ""}" data-pick="${k}"><input type="checkbox" data-fxtype="${k}" ${on ? "checked" : ""}><span>${FX[k].name}</span></div>`;
          })
          .join(""),
    )
    .join("");
  const f = has(fxPick);
  let right = `<h4>${FX[fxPick].name}</h4>`;
  if (!f) right += `<p class="hint">Tick it on the left to add it to this layer.</p>`;
  else
    right += Object.entries(FX[fxPick].params)
      .map(([p, spec]) =>
        spec.type === "color"
          ? row(spec.label, `<input type="color" data-fxc="${f.id}.${p}" value="${f[p]}">`)
          : row(
              spec.label,
              `<span class="numsl"><input type="number" id="fxw-${f.id}-${p}" data-fx="${f.id}.${p}" value="${+(+fxVal(L, f, p, T)).toFixed(3)}" step="${spec.step}" min="${spec.min}" max="${spec.max}"><span class="sl" data-for="fxw-${f.id}-${p}" data-min="${spec.min}" data-max="${spec.max}"><i style="width:${clamp(((+fxVal(L, f, p, T) - spec.min) / (spec.max - spec.min)) * 100, 0, 100)}%"></i></span></span>`,
              kbtns(L, `fx.${f.id}.${p}`),
            ),
      )
      .join("") + `<p class="hint">◆ keyframes a setting at the playhead.</p>`;
  body.innerHTML = `<div class="fxlist">${list}</div><div class="fxset">${right}</div>`;
  body.querySelectorAll("[data-pick]").forEach(
    (d) =>
      (d.onclick = (e) => {
        if (e.target.matches("input")) return;
        fxPick = d.dataset.pick;
        renderFxWin();
      }),
  );
  body.querySelectorAll("[data-fxtype]").forEach(
    (c) =>
      (c.onchange = () => {
        const k = c.dataset.fxtype, f2 = has(k);
        fxPick = k;
        edit(() => {
          if (f2) f2.on = c.checked;
          else {
            const nf = { id: newId(), type: k, on: true };
            for (const [p, spec] of Object.entries(FX[k].params)) nf[p] = spec.def;
            (L.filters ||= []).push(nf);
          }
        });
      }),
  );
  body.querySelectorAll("[data-key]").forEach((b) => (b.onclick = () => edit(() => toggleKey(L, b.dataset.key))));
  body.querySelectorAll("[data-kprev],[data-knext]").forEach((b) => {
    b.onclick = () => {
      const p = b.dataset.kprev || b.dataset.knext;
      const ts = ((L.keys || {})[p] || []).map((k) => k[0]);
      const t = b.dataset.kprev ? ts.filter((x) => x < T - 1e-6).at(-1) : ts.find((x) => x > T + 1e-6);
      if (t !== undefined) seek(t);
    };
  });
  wireFilters(body, L);
}
