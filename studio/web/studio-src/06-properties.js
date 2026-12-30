// ------------------------------------------------------------------ 5a. properties panel
function row(label, inner, extra = "") {
  // (extra in one box: "soft <input>" is text + input, which the grid would otherwise split onto two lines)
  return `<div class="row"><span>${label}</span>${inner}<span class="rx">${extra}</span></div>`;
}
// (a value of null: the selected layers differ. The box is empty and says "mixed"; a new value goes to all of them)
const num = (id, v, step = 0.1, attrs = "") =>
  `<input type="number" id="${id}" ${v === null ? `placeholder="mixed"` : `value="${+(+v).toFixed(3)}"`} step="${step}" ${attrs}>`;
// a number with a little slider beside it (drag the slider or type; one drag = one undo step)
const numS = (id, v, step, min, max, attrs) =>
  `<span class="numsl">${num(id, v, step, attrs)}<span class="sl ${v === null ? "mixed" : ""}" data-for="${id}" data-min="${min}" data-max="${max}"><i style="width:${v === null ? 0 : clamp(((+v - min) / (max - min)) * 100, 0, 100)}%"></i></span></span>`;
// what several layers have in common: the value they all share, or null when they differ
const shared = (vs) => (vs.every((v) => Object.is(v, vs[0])) ? vs[0] : null);
// beside a colour box when the layers' colours differ (the box shows the first one's; clicking gives them all that one)
const mixedBtn = (vs, attrs) =>
  shared(vs) === null ? `<button class="mixbtn" ${attrs} title="They have different colours. Pick one, or click to give them all the colour shown">mixed</button>` : "";
const easeSel = (id, v) =>
  `<select id="${id}">${Object.keys(EASES)
    .map((e) => `<option value="${e}" ${e === v ? "selected" : ""}>${EASE_NAMES[e]}</option>`)
    .join("")}${parseCurve(v) ? `<option value="${v}" selected>custom curve</option>` : ""}</select>`;
const curveBtn = (id) => `<button class="ib curvebtn" data-curve="${id}" title="Edit the ease as a curve">${ICON.curve}</button>`;
const kbtns = (L, p) => keyBtns(p, ((L.keys || {})[p] || []).length > 0, keyIndex(L, p) >= 0);
function keyBtns(p, has, here) {
  return `<span class="kbtns"><button data-kprev="${p}" title="Previous keyframe">◂</button><button class="kbtn ${has ? "has" : ""} ${here ? "here" : ""}" data-key="${p}" title="${here ? "Remove" : "Add"} keyframe at the playhead">◆</button><button data-knext="${p}" title="Next keyframe">▸</button></span>`;
}

// Several layers selected: what applies to all of them at once.
function renderMulti(el) {
  const Ls = selectedLayers();
  const nonImage = Ls.filter((L) => L.type !== "image");
  const strokes = Ls.filter((L) => L.type === "stroke");
  const colours = nonImage.map((L) => L.color || "#ffffff");
  el.innerHTML = `<h3>${Ls.length} layers selected</h3>
    <p class="hint">Ctrl/Shift+click adds or removes a layer. Drag any of them (canvas or timeline bar) to move them all.
    ${Ls.every((L) => L.group && L.group === Ls[0].group) ? "Grouped: Ctrl+Shift+G ungroups." : "Ctrl+G groups them."}
    The box handles scale, stretch, rotate and (Ctrl+side) skew them as one.</p>
    ${row("Follows", `<select id="mu-follow" title="Pin them all to the camera or to a ⌖ track (e.g. a skewed group on a wall)">${new Set(Ls.map(followOf)).size === 1 ? followOptions(followOf(Ls[0])) : `<option value="__mixed" selected>(mixed)</option>` + followOptions("__none")}</select>`)}
    <h3>Timing</h3>
    ${row("Cascade", num("mu-gap", +(store.get("vg-gap") || 0.1), 0.05), `<button id="mu-cascade" title="Start them one after another, this many seconds apart, in timeline order (top to bottom)">Apply</button>`)}
    <button id="mu-here" style="width:100%" title="Every selected layer starts at the playhead">Start all at the playhead (${T.toFixed(2)}s)</button>
    <button id="mu-done" style="width:100%" title="Every selected layer finishes drawing on at the playhead (each keeps its own start)">Finish all at the playhead (${T.toFixed(2)}s)</button>
    ${row("Draws over", num("mu-dur", +(store.get("vg-dur") || 0.6), 0.05), `<button id="mu-durgo" title="Every selected layer draws on over this many seconds (each keeps its own start)">Apply</button>`)}
    <p class="hint">On the timeline, drag any selected bar's start or end to stretch them all at once.</p>
    <h3>Arrange</h3>
    ${alignRow()}
    <h3>Look</h3>
    ${nonImage.length ? row("Colour", `<input type="color" id="mu-color" value="${colours[0]}">`, mixedBtn(colours, `id="mu-colorall"`)) : ""}
    ${strokes.length ? row("Width", numS("mu-width", shared(strokes.map((L) => L.width_pct)), 0.05, 0.05, 5)) : ""}
    ${row("Opacity", numS("mu-opacity", shared(Ls.map((L) => +state(L, T).opacity.toFixed(3))), 0.05, 0, 1))}
    ${row("Glow", `<span class="kbtns"><button id="mu-glow-on">on</button><button id="mu-glow-off">off</button></span>`)}
    ${strokes.length ? row("Line", `<select id="mu-dash"><option value="">(mixed)</option>${["solid", "dashed", "dotted"].map((d) => `<option>${d}</option>`).join("")}</select>`) : ""}
    <button class="fxopen" title="Glow, blur, outline, gradient…: change them on all the selected layers together (Shift+F3)"><b>fx</b> Layer effects…</button>
    <h3>Styles (applied to each)</h3>
    <div class="styles">${Object.keys(STYLES)
      .map((n) => `<button data-mstyle="${n}">${n}</button>`)
      .join("")}</div>
    ${
      Object.keys(userStyles).length
        ? `<h3>Your styles</h3><div class="styles">${Object.keys(userStyles)
            .sort()
            .map((n) => `<button data-mustyle="${esc(n)}">${esc(n)}</button>`)
            .join("")}</div>`
        : ""
    }
    <h3>Layers</h3>
    <span class="kbtns"><button id="mu-dup" title="Duplicate them (Ctrl+D)">${ICON.copy}Duplicate</button><button id="mu-del" title="Delete them (Del)">${ICON.trash}Delete</button></span>`;
  const on = (id, ev, fn) => $(id) && $(id).addEventListener(ev, fn);
  const all = (fn) => edit(() => selectedLayers().forEach(fn));
  const drawnSel = () => selectedLayers().filter((L) => L.draw && L.type !== "flip");
  on("mu-done", "click", () => edit(() => drawnSel().forEach((L) => (L.draw.end = Math.max(L.draw.start, snap(T))))));
  on("mu-durgo", "click", () => {
    const d = Math.max(0, +$("mu-dur").value || 0);
    store.set("vg-dur", d);
    edit(() => drawnSel().forEach((L) => (L.draw.end = snap(L.draw.start + d))));
  });
  on("mu-cascade", "click", () => {
    const gap = Math.max(0, +$("mu-gap").value || 0);
    store.set("vg-gap", gap);
    // timeline order: top row first
    const order = [...selectedLayers()].reverse();
    const first = Math.min(...order.map(startOf));
    edit(() => order.forEach((L, i) => shiftTime(L, first + i * gap - startOf(L))));
  });
  on("mu-here", "click", () => all((L) => shiftTime(L, snap(T) - startOf(L))));
  on("mu-follow", "change", () => {
    const v = $("mu-follow").value;
    if (v !== "__mixed") all((L) => repin(L, v || null));
  });
  for (const [id, ev] of [["mu-color", "change"], ["mu-colorall", "click"]])
    on(id, ev, () => all((L) => L.type !== "image" && (L.color = $("mu-color").value)));
  // (an emptied box changes nothing)
  on("mu-width", "change", () => $("mu-width").value && all((L) => L.type === "stroke" && (L.width_pct = Math.max(0.02, +$("mu-width").value))));
  on("mu-opacity", "change", () => $("mu-opacity").value && all((L) => setProp(L, "opacity", clamp(+$("mu-opacity").value, 0, 1))));
  el.querySelector(".fxopen").onclick = () => openFxWin();
  on("mu-glow-on", "click", () => all((L) => (L.glow ||= { ...GLOW })));
  on("mu-glow-off", "click", () => all((L) => delete L.glow));
  on("mu-dash", "change", () => $("mu-dash").value && all((L) => L.type === "stroke" && (L.dash = $("mu-dash").value)));
  el.querySelectorAll("[data-mstyle]").forEach(
    (b) => (b.onclick = () => all((L) => ((L.keys ||= {}), STYLES[b.dataset.mstyle](L)))),
  );
  el.querySelectorAll("[data-mustyle]").forEach(
    (b) => (b.onclick = () => all((L) => applyStyle(L, userStyles[b.dataset.mustyle]))),
  );
  on("mu-dup", "click", duplicate);
  on("mu-del", "click", removeSel);
}

// the panel remembers where you'd scrolled for each layer (back to the same spot when you reselect it)
const propsScroll = new Map();
let propsKey = null;
// (kept up to date as you scroll, and only set back when the panel switches to another layer: reading or setting
// scrollTop on every rebuild forced the whole page to lay out again, once per frame while scrubbing)
$("props").addEventListener("scroll", () => propsKey !== null && propsScroll.set(propsKey, $("props").scrollTop), { passive: true });
function renderProps() {
  const el = $("props");
  const key = (selTrack && "t:" + selTrack) || (sels.size > 1 && "multi") || sel || "scene";
  const moved = key !== propsKey;
  propsKey = key;
  renderPropsInner(el);
  if (moved) el.scrollTop = propsScroll.get(key) || 0;
}
function renderPropsInner(el) {
  const k = selTrack && trackById(selTrack);
  if (k) return renderTrackPanel(el, k);
  if (sels.size > 1) return renderMulti(el);
  const L = sel && layer();
  if (!L) {
    const sizes = ["1920x1080", "1080x1920", "1080x1080", "3840x2160"];
    const cur = `${S.width}x${S.height}`;
    el.innerHTML = `<h3>Scene</h3>
      <p class="hint">${
        hasFootage()
          ? `Length ${S.duration.toFixed(2)} s: the footage${video && video.end - video.start >= MAX_LENGTH - 0.01 ? " (its first 2 minutes)" : ""}${frozenTotal() ? ` + ${frozenTotal().toFixed(1)} s of freeze frames` : ""}. ${S.width}×${S.height} at ${+S.fps.toFixed(3)} fps.`
          : `Length ${S.duration.toFixed(2)} s, automatic: it ends just after your last animation (the timeline goes up to 2 min).`
      }</p>
      ${
        hasFootage()
          ? ""
          : row(
              "Size",
              `<select id="sc-size">${[...new Set([cur, ...sizes])].map((z) => `<option ${z === cur ? "selected" : ""}>${z}</option>`).join("")}</select>`,
            ) +
            row(
              "FPS",
              `<select id="sc-fps">${[24, 25, 30, 50, 60].map((f) => `<option ${f === S.fps ? "selected" : ""}>${f}</option>`).join("")}</select>`,
            )
      }
      <p class="hint" style="margin-top:14px">Select a layer, or pick the pen (P) and draw. Draw or place a layer, move the playhead, change it, and Shtudio fills in every frame between.</p>
      <button id="sc-keys" style="width:100%">Keyboard shortcuts…</button>`;
    const sc = (id, fn) =>
      $(id) &&
      $(id).addEventListener("change", () => {
        edit(fn);
        fitCanvas();
      });
    sc("sc-size", () => {
      // layers are stored in % of the frame, so they keep their place; strokes keep their width relative to the width
      [S.width, S.height] = $("sc-size").value.split("x").map(Number);
    });
    sc("sc-fps", () => (S.fps = +$("sc-fps").value));
    $("sc-keys").onclick = openKeys;
    return;
  }
  const st = keyState(L, T);
  const kt = keyTimes(L).find((t) => near(t, T));
  const keyEase =
    kt !== undefined ? keyProps(L).map((p) => L.keys[p].find((k) => near(k[0], T))).find(Boolean)?.[2] : null;
  const dr = L.draw;
  el.innerHTML = `
    <div class="phead"><span class="ty">${L.matte ? ICON.matte : { stroke: ICON.pen, image: ICON.image, text: ICON.text, flip: ICON.flip }[L.type]}</span><b title="Double-click the name in the timeline to rename">${esc(L.name)}</b>${followOf(L) ? `<span class="hint">follows ${followOf(L) === "camera" ? "the camera" : "⌖ " + esc(trackById(followOf(L))?.name || "")}</span>` : ""}</div>
    ${
      L.type === "text"
        ? `<h3>Text</h3>${row("Text", `<textarea id="pp-text" rows="2" title="Enter starts a new line">${esc(L.text)}</textarea>`)}${row("Font", `<select id="pp-font">${FONTS.map((f) => `<option value="${f}" ${f === L.font ? "selected" : ""}>${f.replace(/[-_]\w*\.ttf$/, "").replace(/\.ttf$/, "")}</option>`).join("")}</select>`)}${row("Colour", `<input type="color" id="pp-color" value="${L.color || "#ffffff"}">`)}${row("Slant", numS("pp-shear", L.shear || 0, 0.02, -1, 1))}${row("Count up", `<label class="chk"><input type="checkbox" id="pp-count" ${L.count ? "checked" : ""}> {n} counts</label>`)}${L.count ? row("From → to", `<input type="number" id="pp-cfrom" value="${L.count.from}" style="width:70px"> <input type="number" id="pp-cto" value="${L.count.to}" style="width:80px">`) + `<p class="hint">{n} in the text counts over the draw-on time (Draw on: Starts → Done).</p>` : ""}`
        : ""
    }
    ${L.type === "flip" ? `<h3>Flipbook</h3>${row("Frames", `<span>${(L.frames || []).length}</span>`)}${row("Hold", numS("pp-hold", L.hold || 2, 1, 1, 12), "video frames each")}${row("Loop", `<label><input type="checkbox" id="pp-floop" ${L.loop ? "checked" : ""}> repeat until it ends</label>`)}<p class="hint">Pen ▸ Animation Assist draws into it (, and . step frames).</p>` : ""}
    <h3>Transform · at ${T.toFixed(2)}s</h3>
    ${row("X %", numS("pp-x", st.x, 0.1, 0, 100), kbtns(L, "x"))}
    ${row("Y %", numS("pp-y", st.y, 0.1, 0, 100), kbtns(L, "y"))}
    ${row("Scale", numS("pp-scale", st.scale, 0.05, 0, 4), kbtns(L, "scale"))}
    ${row("Rotate °", numS("pp-rot", st.rot, 1, -180, 180), kbtns(L, "rot"))}
    ${row("Opacity", numS("pp-opacity", st.opacity, 0.05, 0, 1), kbtns(L, "opacity"))}
    ${kt !== undefined ? row("Ease in", easeSel("pp-kease", keyEase || "inout"), curveBtn("pp-kease")) + `<p class="hint">How the motion arrives at this keyframe.</p>` : `<p class="hint">◆ adds a keyframe. Once a property has one, changing it adds another at the playhead.</p>`}
    ${L.matte ? "" : `<h3>3D tilt</h3>
    ${row("Tilt X °", numS("pp-tx", st.tx, 1, -80, 80), kbtns(L, "tx"))}
    ${row("Tilt Y °", numS("pp-ty", st.ty, 1, -80, 80), kbtns(L, "ty"))}
    <p class="hint">Turns it in 3D like a card, in real perspective (stays sharp). X leans the top away / toward you, Y turns it left / right. Keyframe them for flips; on a ⌖ surface it tilts against the wall.</p>`}
    <h3>Stretch & skew</h3>
    ${row("Stretch W", numS("pp-sx", st.sx, 0.05, 0, 3), kbtns(L, "sx"))}
    ${row("Stretch H", numS("pp-sy", st.sy, 0.05, 0, 3), kbtns(L, "sy"))}
    ${row("Skew X °", numS("pp-kx", st.kx, 1, -60, 60), kbtns(L, "kx"))}
    ${row("Skew Y °", numS("pp-ky", st.ky, 1, -60, 60), kbtns(L, "ky"))}
    ${
      dr && L.type !== "flip"
        ? `<h3>${L.type === "image" ? "Appear" : "Draw on"}</h3>
      ${row("Starts", num("pp-ds", dr.start, 1 / fps()), `<button id="pp-ds-here" title="Start at the playhead (several selected: the first one starts there, the rest keep their spacing)">⤓</button>`)}
      ${row("Done", num("pp-de", dr.end, 1 / fps()), `<button id="pp-de-here" title="Finish at the playhead (every selected layer)">⤓</button>`)}
      ${row("Ease", easeSel("pp-dease", dr.ease || "linear"), curveBtn("pp-dease"))}
      ${L.type === "stroke" ? row("Mode", `<select id="pp-dmode"><option value="draw" ${dr.mode !== "measured" ? "selected" : ""}>draw along the line</option>${(L.points || []).every((p) => p[3] !== null) ? `<option value="measured" ${dr.mode === "measured" ? "selected" : ""}>measured timing</option>` : ""}</select>`) : ""}
      ${L.type === "image" ? row("Mode", `<select id="pp-dmode">${[["fade", "fade in"], ["pop", "pop in"], ["brush", "paint on (brush)"], ["sketch", "sketch, then fill"], ["trace", "trace outline (cut-outs)"]].map(([v, n]) => `<option value="${v}" ${(["pop", "brush", "sketch", "trace"].includes(dr.mode) ? dr.mode : "fade") === v ? "selected" : ""}>${n}</option>`).join("")}</select>`) : ""}
      ${L.type === "image" && dr.mode === "trace" ? row("Line colour", `<input type="color" id="pp-dcolor" value="${dr.color || "#ffffff"}">`) : ""}
      ${L.type === "text" ? row("Mode", `<select id="pp-dmode">${[["write", "write"], ["wipe", "wipe"], ["fade", "fade"], ...Object.entries(LETTER_MODES)].map(([m, n]) => `<option value="${m}" ${dr.mode === m ? "selected" : ""}>${n}</option>`).join("")}</select>`) : ""}`
        : ""
    }
    ${L.matte ? "" : `<h3>Exit &amp; loop</h3>
    ${row("Exit", `<select id="pp-exit"><option value="">none (just ends)</option>${Object.entries(EXITS).map(([v, n]) => `<option value="${v}" ${L.exit?.mode === v ? "selected" : ""}>${n}</option>`).join("")}</select>`, L.exit ? `${num("pp-exitd", L.exit.dur, 0.05)} s` : "")}
    ${row("Loop", `<select id="pp-loop"><option value="">none</option>${Object.entries(LOOPS).map(([v, n]) => `<option value="${v}" ${L.loopfx?.mode === v ? "selected" : ""}>${n}</option>`).join("")}</select>`)}
    ${L.loopfx ? row(L.loopfx.mode === "spin" ? "Turns / s" : "Amount", L.loopfx.mode === "spin" ? numS("pp-loops", L.loopfx.speed, 0.05, 0.05, 5) : numS("pp-loopa", L.loopfx.amt, 0.1, 0.1, 10)) + (L.loopfx.mode === "spin" ? "" : row("Speed", numS("pp-loops", L.loopfx.speed, 0.05, 0.05, 5), "per s")) : ""}
    <p class="hint">No keyframes needed. The exit plays just before the layer ends (its ◀ end on the timeline, or the end of the scene).</p>`}
    <h3>Look</h3>
    ${L.type === "stroke" ? row("Colour", `<input type="color" id="pp-color" value="${L.color || "#ffffff"}">`) : ""}
    ${L.type === "stroke" ? row("Width", numS("pp-width", L.width_pct, 0.05, 0.05, 5)) + row("Line", `<select id="pp-dash">${["solid", "dashed", "dotted"].map((d) => `<option ${L.dash === d ? "selected" : ""}>${d}</option>`).join("")}</select>`) : ""}
    ${L.type === "image" ? row("Width %", num("pp-wpct", L.w_pct, 1)) : ""}
    ${L.seq ? row("Plays", `<select id="pp-sloop"><option value="1">on a loop</option><option value="0" ${L.seq.loop === false ? "selected" : ""}>once (then holds)</option></select>`) + row("Speed ×", numS("pp-sspeed", L.seq.speed || 1, 0.05, 0.1, 4)) + `<p class="hint">${L.seq.n} frames at ${L.seq.fps} fps (${(L.seq.n / L.seq.fps).toFixed(2)} s).</p>` : ""}
    ${L.type === "stroke" && L.closed ? row("Fill", `<label><input type="checkbox" id="pp-fill" ${L.fill ? "checked" : ""}> on</label>`, `<input type="color" id="pp-fillc" value="${L.fill || "#378ef0"}">`) + row("Outline", `<label><input type="checkbox" id="pp-line" ${L.noline ? "" : "checked"}> on</label>`) : ""}
    ${L.type === "stroke" && !L.closed && !L.matte ? row("Arrow", `<select id="pp-arrow">${[["", "none"], ["end", "at the end"], ["start", "at the start"], ["both", "both ends"]].map(([v, n]) => `<option value="${v}" ${(L.arrow || "") === v ? "selected" : ""}>${n}</option>`).join("")}</select>`) : ""}
    ${L.type === "stroke" && !L.matte ? row("Style", `<select id="pp-crisp"><option value="">pen (tapered)</option><option value="1" ${L.crisp ? "selected" : ""}>even line</option></select>`) : ""}
    ${L.type === "stroke" ? row("Matte", `<label title="Fill this outline and hide every drawing BELOW it in the layer list (e.g. draw around a character so it passes in front of your text). Let it follow a ⌖ track."><input type="checkbox" id="pp-matte" ${L.matte ? "checked" : ""}> cut out below</label>`, L.matte ? `soft ${num("pp-feather", L.feather_pct || 0, 0.05)}` : "") : ""}
    ${row("Glow", `<label><input type="checkbox" id="pp-glow" ${L.glow ? "checked" : ""}> on</label>`, L.glow ? num("pp-glowr", L.glow.radius_pct, 0.1) : "")}
    ${L.matte ? "" : row("Motion blur", `<label title="Smears the layer along its movement while it moves fast (like a real camera's shutter)"><input type="checkbox" id="pp-mblur" ${L.mblur ? "checked" : ""}> on</label>`, L.mblur ? `<select id="pp-shutter" title="How long the shutter stays open: longer = more smear">${[[0.25, "light"], [0.5, "normal"], [1, "heavy"]].map(([v, n]) => `<option value="${v}" ${((L.mblur && L.mblur.shutter) || 0.5) === v ? "selected" : ""}>${n}</option>`).join("")}</select>` : "")}
    ${L.matte ? "" : `<h3>Mask</h3>${row("Clip", `<label title="Show this layer only inside the layer below it (Ctrl+Alt+G). Hide that layer's eye to use it purely as a mask."><input type="checkbox" id="pp-clip" ${L.clip ? "checked" : ""}> only inside the layer below</label>`)}${L.clip ? row("Soft edge", numS("pp-cfeather", L.clip.feather_pct || 0, 0.1, 0, 10)) + row("Invert", `<label><input type="checkbox" id="pp-cinv" ${L.clip.invert ? "checked" : ""}> show only outside it</label>`) : ""}`}
    <h3>Stick to</h3>
    ${
      trackerOf(L)
        ? `<p class="hint">⌖ On <b>${esc(trackerOf(L).name)}</b> (${trackerOf(L).mode === "surface" ? "surface, in perspective" : `${trackerOf(L).points.length} point${trackerOf(L).points.length > 1 ? "s" : ""}`})${trackerOf(L).plane || trackerOf(L).motion ? "" : " · not tracked yet"}.</p><span class="kbtns"><button id="pp-retrack" title="Open the tracker: check it, fix a slip, pin more layers (M)">⌖ Edit tracker</button><button id="pp-untrack" title="Stop following it">Unpin</button></span>`
        : hasFootage() ? `<button id="pp-track" style="width:100%" title="Pin this (and any other selected layers) to a wall / surface or points in the footage (M)">⌖ Track to footage…</button>` : ""
    }
    ${row("Stick to", `<select id="pp-follow" title="Pin this layer to the measured camera or to a ⌖ track, so it moves with the footage">${followOptions(followOf(L))}</select>`)}
    ${canGoBehind([L]) ? row("Behind", `<label title="Goes behind whatever is in front of the surface (people, pillars, furniture), using the Dolly take's depth"><input type="checkbox" id="pp-behind" ${L.behind ? "checked" : ""}> people &amp; objects</label>`) : ""}
    ${row("Parent", `<select id="pp-parent" title="Parenting: this layer moves, turns and scales along with the parent (it can still move on its own too)"><option value="">none</option>${S.layers.filter((M) => M.id !== L.id && !isDescendant(M, L)).map((M) => `<option value="${M.id}" ${L.parent === M.id ? "selected" : ""}>${esc(M.name)}</option>`).join("")}</select>`)}
    ${L.matte ? "" : filtersHtml(L)}
    <h3>Styles</h3>
    <div class="styles">${Object.keys(STYLES)
      .map((s) => `<button data-style="${s}">${s}</button>`)
      .join("")}</div>
    ${
      Object.keys(userStyles).length
        ? `<h3>Your styles</h3><div class="styles">${Object.keys(userStyles)
            .sort()
            .map(
              (n) =>
                `<span class="ustyle"><button data-ustyle="${esc(n)}">${esc(n)}</button><button data-udel="${esc(n)}" title="Delete this style">✕</button></span>`,
            )
            .join("")}</div>`
        : ""
    }
    <button id="pp-savestyle" title="Save this layer's motion, draw-on timing, glow and line type as a one-click style for any layer">＋ Save as style</button>
    <p class="hint">A style sets up the keyframes for you; adjust them after. Your styles work in every scene.</p>`;

  const on = (id, ev, fn) => $(id) && $(id).addEventListener(ev, fn);
  const val = (id) => +$(id).value;
  on("pp-behind", "change", () => goBehind(selectedLayers(), $("pp-behind").checked));
  on("pp-follow", "change", () => edit(() => repin(L, $("pp-follow").value || null)));
  on("pp-track", "click", () => startPointTrack(L));
  on("pp-retrack", "click", () => startPointTrack(L));
  on("pp-untrack", "click", () => stopPointTrack(L));
  on("pp-parent", "change", () => edit(() => setParent(L, $("pp-parent").value || null)));
  on("pp-mblur", "change", () => edit(() => ($("pp-mblur").checked ? (L.mblur = { shutter: 0.5 }) : delete L.mblur)));
  on("pp-shutter", "change", () => edit(() => (L.mblur = { shutter: +$("pp-shutter").value })));
  on("pp-clip", "change", () => {
    if ($("pp-clip").checked && S.layers.indexOf(L) === 0) return toast("The bottom layer has nothing below it to clip to."), renderProps();
    edit(() => ($("pp-clip").checked ? (L.clip = { feather_pct: 0, invert: false }) : delete L.clip));
  });
  on("pp-cfeather", "change", () => edit(() => (L.clip.feather_pct = clamp(+$("pp-cfeather").value || 0, 0, 10))));
  on("pp-cinv", "change", () => edit(() => (L.clip.invert = $("pp-cinv").checked)));
  on("pp-hold", "change", () => edit(() => (L.hold = clamp(Math.round(+$("pp-hold").value || 2), 1, 12))));
  on("pp-floop", "change", () => edit(() => (L.loop = $("pp-floop").checked)));
  for (const p of PROPS) on("pp-" + p, "change", () => edit(() => setProp(L, p, val("pp-" + p))));
  on("pp-kease", "change", () =>
    edit(() => keyProps(L).forEach((p) => L.keys[p].forEach((k) => near(k[0], T) && (k[2] = $("pp-kease").value)))),
  );
  // Draw-on timing works on every selected layer at once (with several selected, typed times shift them all by the
  // same amount, so their stagger is kept; Done ⤓ ends them all at the playhead)
  const drawn = () => (sels.has(L.id) ? selectedLayers() : [L]).filter((G) => G.draw && G.type !== "flip");
  on("pp-ds", "change", () =>
    edit(() => {
      const dt = snap(Math.max(0, val("pp-ds"))) - L.draw.start;
      for (const G of drawn()) {
        const d = G.draw.end - G.draw.start;
        G.draw.start = snap(Math.max(0, G.draw.start + dt));
        G.draw.end = snap(G.draw.start + d);
      }
    }),
  );
  on("pp-de", "change", () =>
    edit(() => {
      const dt = snap(val("pp-de")) - L.draw.end;
      for (const G of drawn()) G.draw.end = Math.max(G.draw.start, snap(G.draw.end + dt));
    }),
  );
  on("pp-ds-here", "click", () =>
    edit(() => {
      // the earliest of them starts at the playhead; the others keep their spacing
      const Gs = drawn(), dt = snap(T) - Math.min(...Gs.map((G) => G.draw.start));
      for (const G of Gs) (G.draw.start = snap(G.draw.start + dt)), (G.draw.end = snap(G.draw.end + dt));
    }),
  );
  on("pp-de-here", "click", () => edit(() => drawn().forEach((G) => (G.draw.end = Math.max(G.draw.start, snap(T))))));
  on("pp-dease", "change", () => edit(() => drawn().forEach((G) => (G.draw.ease = $("pp-dease").value))));
  on("pp-sloop", "change", () => edit(() => (L.seq.loop = $("pp-sloop").value === "1")));
  on("pp-sspeed", "change", () => edit(() => (L.seq.speed = clamp(+$("pp-sspeed").value || 1, 0.1, 4))));
  on("pp-dmode", "change", () => edit(() => (L.draw.mode = $("pp-dmode").value)));
  on("pp-exit", "change", () =>
    edit(() => selectedLayers().forEach((M) => ($("pp-exit").value ? (M.exit = { mode: $("pp-exit").value, dur: M.exit?.dur || 0.5 }) : delete M.exit))),
  );
  on("pp-exitd", "change", () => edit(() => L.exit && (L.exit.dur = Math.min(5, Math.max(0.05, val("pp-exitd"))))));
  on("pp-loop", "change", () =>
    edit(() => selectedLayers().forEach((M) => ($("pp-loop").value ? (M.loopfx = { amt: 1, speed: $("pp-loop").value === "spin" ? 0.25 : 1, ...(M.loopfx || {}), mode: $("pp-loop").value }) : delete M.loopfx))),
  );
  on("pp-loopa", "change", () => edit(() => L.loopfx && (L.loopfx.amt = Math.min(10, Math.max(0.1, val("pp-loopa"))))));
  on("pp-loops", "change", () => edit(() => L.loopfx && (L.loopfx.speed = Math.min(5, Math.max(0.05, val("pp-loops"))))));
  on("pp-dcolor", "change", () => edit(() => (L.draw.color = $("pp-dcolor").value)));
  on("pp-color", "change", () => edit(() => (L.color = $("pp-color").value)));
  on("pp-width", "change", () => edit(() => (L.width_pct = Math.max(0.02, val("pp-width")))));
  on("pp-dash", "change", () => edit(() => (L.dash = $("pp-dash").value)));
  on("pp-wpct", "change", () => edit(() => (L.w_pct = Math.max(0.5, val("pp-wpct")))));
  on("pp-text", "change", () => edit(() => (L.text = $("pp-text").value)));
  on("pp-count", "change", () =>
    edit(() => {
      if (!$("pp-count").checked) return delete L.count;
      L.count = { from: 0, to: 1000, decimals: 0 };
      if (!String(L.text).includes("{n}")) L.text = "{n}";
      if (!L.draw || L.draw.end - L.draw.start < 0.05) L.draw = { ...(L.draw || {}), start: snap(T), end: snap(T + 0.6), ease: "out", mode: "fade" };
    }),
  );
  on("pp-cfrom", "change", () => edit(() => (L.count.from = +$("pp-cfrom").value || 0)));
  on("pp-cto", "change", () => edit(() => (L.count.to = +$("pp-cto").value || 0)));
  on("pp-font", "change", () => edit(() => (L.font = $("pp-font").value)));
  on("pp-fill", "change", () => edit(() => ($("pp-fill").checked ? (L.fill = $("pp-fillc").value) : delete L.fill)));
  on("pp-fillc", "change", () => edit(() => (L.fill = $("pp-fillc").value)));
  on("pp-line", "change", () => edit(() => ($("pp-line").checked ? delete L.noline : (L.noline = true))));
  on("pp-arrow", "change", () => edit(() => ($("pp-arrow").value ? (L.arrow = $("pp-arrow").value) : delete L.arrow)));
  on("pp-crisp", "change", () => edit(() => ($("pp-crisp").value ? (L.crisp = true) : delete L.crisp)));
  on("pp-shear", "change", () => edit(() => (L.shear = val("pp-shear"))));
  on("pp-matte", "change", () =>
    edit(() => {
      if ($("pp-matte").checked) {
        L.matte = true;
        L.feather_pct = L.feather_pct || 0.2;
        toast("Matte: it hides drawings below it in the layer list. Put it above your text (▲), then let it follow the thing passing in front.", 8000);
      } else delete L.matte;
    }),
  );
  on("pp-feather", "change", () => edit(() => (L.feather_pct = Math.max(0, Math.min(10, val("pp-feather"))))));
  on("pp-glow", "change", () => edit(() => ($("pp-glow").checked ? (L.glow = { ...GLOW }) : delete L.glow)));
  on("pp-glowr", "change", () => edit(() => (L.glow.radius_pct = Math.max(0.05, val("pp-glowr")))));
  el.querySelectorAll("[data-key]").forEach((b) => (b.onclick = () => edit(() => toggleKey(L, b.dataset.key))));
  wireFilters(el, L);
  el.querySelectorAll("[data-kprev],[data-knext]").forEach((b) => {
    b.onclick = () => {
      const p = b.dataset.kprev || b.dataset.knext;
      const ts = ((L.keys || {})[p] || []).map((k) => k[0]);
      const t = b.dataset.kprev ? ts.filter((x) => x < T - 1e-6).at(-1) : ts.find((x) => x > T + 1e-6);
      if (t !== undefined) seek(t);
    };
  });
  el.querySelectorAll("[data-style]").forEach(
    (b) =>
      (b.onclick = () =>
        edit(() => {
          L.keys ||= {};
          STYLES[b.dataset.style](L);
        })),
  );
  el.querySelectorAll("[data-ustyle]").forEach(
    (b) => (b.onclick = () => edit(() => applyStyle(L, userStyles[b.dataset.ustyle]))),
  );
  el.querySelectorAll("[data-udel]").forEach(
    (b) =>
      (b.onclick = async () => {
        if (!confirm(`Delete the style "${b.dataset.udel}"?`)) return;
        const r = await postJSON("/api/styles", { action: "delete", name: b.dataset.udel });
        if (!r.error) ((userStyles = r.styles), renderProps());
      }),
  );
  on("pp-savestyle", "click", async () => {
    const name = prompt("Name this style (e.g. Map label pop):", L.name);
    if (!name) return;
    if (userStyles[name] && !confirm(`Replace your style "${name}"?`)) return;
    const r = await postJSON("/api/styles", { action: "save", name, style: makeStyle(L) });
    if (r.error) return toast("⚠ " + esc(r.error));
    userStyles = r.styles;
    renderProps();
    toast(`Saved style "${esc(name)}". It's under Your styles for every layer, in every scene.`);
  });
}

// ---- Your styles: a layer's motion, saved so any other layer can do the same thing.
// Times are stored from when the layer starts; x/y as offsets from where the layer sits, so a style
// works wherever the next layer is.
let userStyles = {};
const postJSON = async (path, data) =>
  (
    await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) })
  ).json();
function makeStyle(L) {
  const ks = L.keys || {};
  const times = [...(L.draw ? [L.draw.start] : []), ...PROPS.flatMap((p) => (ks[p] || []).map((k) => k[0]))];
  const t0 = times.length ? Math.min(...times) : 0;
  const [ax, ay] = L.anchor || [50, 50];
  const keys = {};
  for (const p of PROPS)
    if (ks[p]?.length)
      keys[p] = ks[p].map(([t, v, e]) => [+(t - t0).toFixed(4), p === "x" ? v - ax : p === "y" ? v - ay : v, e]);
  const st = { keys };
  if (L.draw)
    st.draw = {
      at: +(L.draw.start - t0).toFixed(4),
      dur: +(L.draw.end - L.draw.start).toFixed(4),
      ease: L.draw.ease,
      mode: L.draw.mode,
    };
  if (L.glow) st.glow = { ...L.glow };
  if (L.type === "stroke") st.dash = L.dash || "solid";
  return st;
}
const MODES = { stroke: ["draw"], text: ["write", "wipe", "fade"], image: ["fade"] };
function applyStyle(L, st) {
  // starts where this layer starts (its draw-on), or at the playhead
  const t0 = L.draw ? L.draw.start : snap(T);
  const [ax, ay] = L.anchor || [50, 50];
  L.keys = {};
  for (const [p, ks] of Object.entries(st.keys || {}))
    L.keys[p] = ks.map(([dt, v, e]) => [snap(t0 + dt), p === "x" ? ax + v : p === "y" ? ay + v : v, e]);
  if (st.draw) {
    const start = snap(t0 + st.draw.at);
    const mode = MODES[L.type].includes(st.draw.mode) ? st.draw.mode : L.draw?.mode || MODES[L.type][0];
    L.draw = { start, end: snap(start + st.draw.dur), ease: st.draw.ease, mode };
  }
  if (st.glow) L.glow = { ...st.glow };
  else delete L.glow;
  if (L.type === "stroke" && st.dash) L.dash = st.dash;
}
function reorder(d) {
  const i = S.layers.findIndex((l) => l.id === sel);
  const j = i + d;
  if (i < 0 || j < 0 || j >= S.layers.length) return;
  edit(() => ([S.layers[i], S.layers[j]] = [S.layers[j], S.layers[i]]));
}
function duplicate() {
  const Ls = selectedLayers();
  if (!Ls.length) return;
  edit(() => {
    const copies = Ls.map((L) => {
      const c = JSON.parse(JSON.stringify(L));
      c.id = newId();
      c.name = L.name + " copy";
      S.layers.splice(S.layers.indexOf(L) + 1, 0, c);
      return c.id;
    });
    sels = new Set(copies);
    sel = copies.at(-1);
  });
}
function removeSel() {
  if (!sels.size) return;
  edit(() => {
    S.layers = S.layers.filter((l) => !sels.has(l.id));
    select(null);
  });
}

// a new effect of this type, with its default settings
const newFx = (type) => ({ id: newId(), type, on: true, ...Object.fromEntries(Object.entries(FX[type].params).map(([p, spec]) => [p, spec.def])) });
function dropFxKeys(L, id) {
  for (const k of keyProps(L)) if (k.startsWith(`fx.${id}.`)) delete L.keys[k];
}
function removeFx(L, id) {
  L.filters = L.filters.filter((f) => f.id !== id);
  dropFxKeys(L, id);
  if (!L.filters.length) delete L.filters;
}
// ---- Filters section: the stack in order (top runs first), each with its settings; any number can be keyframed
function filtersHtml(L) {
  const groups = {};
  for (const [k, d] of Object.entries(FX))
    if (d.kind !== "geom" || L.type === "stroke") (groups[d.group] ||= []).push(`<option value="${k}">${d.name}</option>`);
  const add = `<select id="fx-add" data-nowheel><option value="">＋ Add an effect…</option>${Object.entries(groups)
    .map(([g, o]) => `<optgroup label="${g}">${o.join("")}</optgroup>`)
    .join("")}</select>`;
  const list = (L.filters || [])
    .map((f, i) => {
      const d = FX[f.type];
      const rows = Object.entries(d.params)
        .map(([p, spec]) =>
          spec.type === "color"
            ? row(spec.label, `<input type="color" data-fxc="${f.id}.${p}" value="${f[p]}">`)
            : row(spec.label, numS(`fx-${f.id}-${p}`, fxVal(L, f, p, T), spec.step, spec.min, spec.max, `data-fx="${f.id}.${p}" min="${spec.min}" max="${spec.max}"`), kbtns(L, `fx.${f.id}.${p}`)),
        )
        .join("");
      return `<div class="fxitem ${f.on === false ? "off" : ""}"><div class="fxhead"><label title="On / off"><input type="checkbox" data-fxon="${f.id}" ${f.on !== false ? "checked" : ""}> ${d.name}</label><span class="kbtns"><button data-fxmove="${i},-1" title="Run earlier">${ICON.up}</button><button data-fxmove="${i},1" title="Run later">${ICON.down}</button><button data-fxdel="${f.id}" title="Remove">${ICON.trash}</button></span></div>${rows}</div>`;
    })
    .join("");
  return `<h3>Effects</h3><button class="fxopen" title="All effects in one window: tick to turn on, untick to turn off"><b>fx</b> All effects…</button>${list}${row("", add)}${L.filters?.length ? "" : `<p class="hint">Photoshop-style effects on this layer. Every number can be keyframed (◆), e.g. a blur that clears as it appears.</p>`}`;
}
function wireFilters(el, L) {
  el.querySelectorAll(".fxopen").forEach((b) => (b.onclick = () => openFxWin()));
  const fxById = (id) => (L.filters || []).find((f) => f.id === id);
  const add = $("fx-add");
  if (add)
    add.onchange = () => {
      const type = add.value;
      if (!type) return;
      edit(() => (L.filters ||= []).push(newFx(type)));
    };
  el.querySelectorAll("[data-fx]").forEach(
    (inp) =>
      (inp.onchange = () => {
        const [id, p] = inp.dataset.fx.split(".");
        const spec = FX[fxById(id).type].params[p];
        edit(() => setProp(L, `fx.${id}.${p}`, clamp(+inp.value, spec.min, spec.max)));
      }),
  );
  el.querySelectorAll("[data-fxc]").forEach(
    (inp) =>
      (inp.onchange = () => {
        const [id, p] = inp.dataset.fxc.split(".");
        edit(() => (fxById(id)[p] = inp.value));
      }),
  );
  el.querySelectorAll("[data-fxon]").forEach((c) => (c.onchange = () => edit(() => (fxById(c.dataset.fxon).on = c.checked))));
  el.querySelectorAll("[data-fxdel]").forEach(
    (b) => (b.onclick = () => edit(() => removeFx(L, b.dataset.fxdel))),
  );
  el.querySelectorAll("[data-fxmove]").forEach(
    (b) =>
      (b.onclick = () => {
        const [i, d] = b.dataset.fxmove.split(",").map(Number);
        const j = i + d;
        if (j < 0 || j >= L.filters.length) return;
        edit(() => ([L.filters[i], L.filters[j]] = [L.filters[j], L.filters[i]]));
      }),
  );
}
