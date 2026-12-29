// ---- Curve editor: any ease as a draggable cubic-bezier curve (like AE's graph editor / CapCut's curves)
const CURVE_PRESETS = [
  ["Linear", "cb:0,0,1,1"],
  ["Smooth", "cb:0.45,0,0.55,1"],
  ["Ease in", "cb:0.55,0.06,0.68,0.19"],
  ["Ease out", "cb:0.22,0.61,0.36,1"],
  ["Snappy", "cb:0.16,1,0.3,1"],
  ["Overshoot", "cb:0.34,1.56,0.64,1"],
  ["Anticipate", "cb:0.6,-0.28,0.74,0.05"],
  ["Wind-up + overshoot", "cb:0.68,-0.6,0.32,1.6"],
];
const BUILTIN_CURVE = { linear: "cb:0,0,1,1", in: "cb:0.5,0,0.75,0", out: "cb:0.25,1,0.5,1", inout: "cb:0.65,0.05,0.36,1", back: "cb:0.34,1.7,0.64,1" };
const userCurves = () => [].concat(store.json("vg-curves", [])).filter((c) => c && typeof c.v === "string");
const curveStr = (c) => "cb:" + c.map((v) => +v.toFixed(3)).join(",");
function setEaseSelect(id, v) {
  const el = $(id);
  if (!el) return;
  if (![...el.options].some((o) => o.value === v)) el.add(new Option("custom curve", v));
  el.value = v;
  el.dispatchEvent(new Event("change"));
}
let closeCurve = null; // the open popup's own close (so opening another closes it properly, undo grouping included)
function openCurve(anchor, id) {
  closeCurve?.();
  const start = $(id).value;
  let c = parseCurve(start) || parseCurve(BUILTIN_CURVE[start]) || [0.25, 0.1, 0.25, 1];
  const endRun = startUndoRun({ open: true }); // the whole curve edit is one undo step
  const W = 200, H = 150, PAD = 48, X0 = 22; // y=0 at PAD+H, y=1 at PAD (room above/below for overshoot)
  const px = (x, y) => [X0 + x * W, PAD + H - y * H];
  // (opens in the window the button is in: the page, or a popped-out panel)
  const doc = winDoc(anchor), w = doc.defaultView || window;
  const pop = doc.createElement("div");
  pop.className = "curvepop";
  pop.innerHTML = `<div class="ch"><b>Ease curve</b><span class="hint">drag the two handles</span><span class="grow"></span><button class="ib" data-x>${ICON.close}</button></div>
    <svg viewBox="0 0 ${W + 2 * X0} ${H + 2 * PAD}" class="cg">
      <rect x="${X0}" y="${PAD}" width="${W}" height="${H}" class="box"/>
      ${[0.25, 0.5, 0.75].map((g) => `<line x1="${X0 + g * W}" y1="${PAD}" x2="${X0 + g * W}" y2="${PAD + H}" class="grid"/><line x1="${X0}" y1="${PAD + g * H}" x2="${X0 + W}" y2="${PAD + g * H}" class="grid"/>`).join("")}
      <line class="arm a1"/><line class="arm a2"/><path class="curve"/>
      <circle class="end" cx="${X0}" cy="${PAD + H}" r="3.5"/><circle class="end" cx="${X0 + W}" cy="${PAD}" r="3.5"/>
      <circle class="hd" data-h="0" r="7"/><circle class="hd" data-h="1" r="7"/>
      <text x="${X0}" y="${PAD + H + 16}" class="lab">time →</text><text x="${X0 - 6}" y="${PAD - 6}" class="lab">↑ progress</text>
    </svg>
    <div class="cprev"><span class="dot"></span></div>
    <input type="text" class="cval" spellcheck="false" title="Paste a cubic-bezier(…) from CapCut, Figma or a website, then Enter">
    <div class="cpre"></div>
    <div class="cbtns"><button data-save>Save curve…</button><span class="grow"></span><button class="go" data-x>Done</button></div>`;
  doc.body.appendChild(pop);
  const r = anchor.getBoundingClientRect();
  const pr = pop.getBoundingClientRect();
  pop.style.left = Math.max(8, Math.min(r.left - pr.width - 12, w.innerWidth - pr.width - 8)) + "px";
  pop.style.top = Math.max(8, Math.min(r.top - 140, w.innerHeight - pr.height - 8)) + "px";
  const svg = pop.querySelector("svg.cg");
  const paint = () => {
    const [h1, h2] = [px(c[0], c[1]), px(c[2], c[3])];
    const p0 = px(0, 0), p1 = px(1, 1);
    pop.querySelector(".curve").setAttribute("d", `M${p0} C${h1} ${h2} ${p1}`);
    const a1 = pop.querySelector(".a1"), a2 = pop.querySelector(".a2");
    [["x1", p0[0]], ["y1", p0[1]], ["x2", h1[0]], ["y2", h1[1]]].forEach(([k, v]) => a1.setAttribute(k, v));
    [["x1", p1[0]], ["y1", p1[1]], ["x2", h2[0]], ["y2", h2[1]]].forEach(([k, v]) => a2.setAttribute(k, v));
    const hs = pop.querySelectorAll(".hd");
    hs[0].setAttribute("cx", h1[0]), hs[0].setAttribute("cy", h1[1]);
    hs[1].setAttribute("cx", h2[0]), hs[1].setAttribute("cy", h2[1]);
    pop.querySelector(".cval").value = `cubic-bezier(${c.map((v) => +v.toFixed(3)).join(", ")})`;
    const cur = curveStr(c);
    pop.querySelector(".cpre").innerHTML =
      CURVE_PRESETS.map(([n, v]) => `<button data-v="${v}" class="${v === cur ? "on" : ""}">${n}</button>`).join("") +
      userCurves().map((u, i) => `<span class="ustyle"><button data-v="${u.v}" class="${u.v === cur ? "on" : ""}">${esc(u.name)}</button><button data-del="${i}" title="Delete">✕</button></span>`).join("");
  };
  const apply = () => (paint(), setEaseSelect(id, curveStr(c)));
  paint();
  let raf = 0;
  const t0 = performance.now();
  const spin = (now) => {
    if (!pop.isConnected) return;
    const f = ((now - t0) / 1200) % 1.4;
    const e = bezierEase(c, Math.min(1, f));
    pop.querySelector(".dot").style.left = `calc(${(e * 100).toFixed(2)}% - 6px)`;
    raf = w.requestAnimationFrame(spin);
  };
  raf = w.requestAnimationFrame(spin);
  svg.addEventListener("pointerdown", (e) => {
    const h = e.target.dataset.h;
    if (h === undefined) return;
    e.preventDefault();
    const box = svg.getBoundingClientRect(), k = (W + 2 * X0) / box.width;
    whileDragging(
      (m) => {
        let x = ((m.clientX - box.left) * k - X0) / W, y = (PAD + H - (m.clientY - box.top) * k) / H;
        if (m.shiftKey) (x = Math.round(x * 20) / 20), (y = Math.round(y * 20) / 20);
        c[h * 2] = clamp(x, 0, 1);
        c[h * 2 + 1] = clamp(y, -1, 2);
        apply();
      },
      () => {},
    );
  });
  pop.querySelector(".cval").onkeydown = (e) => {
    e.stopPropagation();
    if (e.key !== "Enter") return;
    const v = (e.target.value.match(/-?\d*\.?\d+/g) || []).map(Number);
    if (v.length === 4) (c = parseCurve("cb:" + v.join(","))), apply();
  };
  pop.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.v) (c = parseCurve(b.dataset.v)), apply();
    else if (b.dataset.del) {
      const u = userCurves();
      u.splice(+b.dataset.del, 1);
      store.set("vg-curves", JSON.stringify(u));
      paint();
    } else if (b.dataset.save !== undefined) {
      const name = prompt("Name this curve:");
      if (name) store.set("vg-curves", JSON.stringify([...userCurves(), { name, v: curveStr(c) }])), paint();
    } else if (b.dataset.x !== undefined) close();
  });
  const close = () => {
    if (closeCurve !== close) return; // already closed
    closeCurve = null;
    w.cancelAnimationFrame(raf);
    pop.remove();
    endRun();
    w.removeEventListener("pointerdown", outside, true);
    w.removeEventListener("keydown", esc, true);
  };
  closeCurve = close;
  const esc = (e) => e.key === "Escape" && (e.stopImmediatePropagation(), e.preventDefault(), close()); // (closes the popup only, keeps the selection)
  w.addEventListener("keydown", esc, true);
  const outside = (e) => !pop.contains(e.target) && !e.target.closest("[data-curve]") && !e.target.closest(".ctxm") && close();
  setTimeout(() => closeCurve === close && w.addEventListener("pointerdown", outside, true), 0); // (not if it already closed)
}
onDocs("click", (e) => {
  const b = e.target.closest("[data-curve]");
  if (b) openCurve(b, b.dataset.curve);
});
