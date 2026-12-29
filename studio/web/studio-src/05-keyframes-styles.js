// ------------------------------------------------------------------ keyframes
const near = (a, b) => Math.abs(a - b) < 0.5 / fps();
function keyIndex(L, prop, t = T) {
  return ((L.keys || {})[prop] || []).findIndex((k) => near(k[0], t));
}
function setKey(L, prop, v, t = T) {
  const ks = ((L.keys ||= {})[prop] ||= []);
  const i = keyIndex(L, prop, t);
  if (i >= 0) ks[i][1] = v;
  else ks.push([snap(t), v, "inout"]);
  ks.sort((a, b) => a[0] - b[0]);
}
// a filter setting ("fx.<id>.<setting>") as [filter, setting], or null for the transform properties
function fxOf(L, prop) {
  if (!prop.startsWith("fx.")) return null;
  const [, id, p] = prop.split(".");
  const f = (L.filters || []).find((g) => g.id === id);
  return f ? [f, p] : null;
}
const keyProps = (L) => Object.keys(L.keys || {});
function restOf(L, prop) {
  const fx = fxOf(L, prop);
  if (fx) return fxVal(L, fx[0], fx[1], T);
  const st = keyState(L, T);
  return st[prop];
}
// Changing a value from the panel: with keyframes -> key at the playhead; without -> the rest value.
function setProp(L, prop, v) {
  const has = ((L.keys || {})[prop] || []).length > 0;
  if (has) return setKey(L, prop, v);
  const fx = fxOf(L, prop);
  if (fx) return void (fx[0][fx[1]] = v);
  if (prop === "x" || prop === "y") {
    const st = keyState(L, T);
    return moveLayer(L, prop === "x" ? v - st.x : 0, prop === "y" ? v - st.y : 0);
  }
  (L.rest ||= {})[prop] = v;
}
function toggleKey(L, prop) {
  const i = keyIndex(L, prop);
  if (i >= 0) {
    const v = restOf(L, prop);
    L.keys[prop].splice(i, 1);
    if (!L.keys[prop].length) {
      delete L.keys[prop];
      const fx = fxOf(L, prop);
      if (fx) fx[0][fx[1]] = v; // the last key's value stays as the setting
      else if (prop !== "x" && prop !== "y") (L.rest ||= {})[prop] = v;
    }
  } else setKey(L, prop, restOf(L, prop));
}
function keyTimes(L) {
  const ts = [];
  for (const p of keyProps(L)) for (const k of L.keys[p]) if (!ts.some((x) => near(x, k[0]))) ts.push(k[0]);
  return ts.sort((a, b) => a - b);
}

// ------------------------------------------------------------------ styles: one click starting points
// Draw on over `secs` with `easing` (measured timing is replaced by a plain draw along the line).
function drawSpeed(L, secs, easing) {
  if (!L.draw) return;
  const mode = L.type === "text" ? "write" : L.draw.mode === "measured" ? "draw" : L.draw.mode;
  Object.assign(L.draw, { end: snap(L.draw.start + secs), ease: easing, mode });
}
const STYLES = {
  "Slow draw": (L) => drawSpeed(L, 2, "inout"),
  "Quick draw": (L) => drawSpeed(L, 0.35, "out"),
  "Pop in": (L) => {
    const t0 = L.draw ? L.draw.start : snap(T);
    if (L.draw && L.type !== "image") L.draw.end = L.draw.start; // appears whole, the scale does the motion
    L.keys.scale = [
      [t0, 0, "linear"],
      [snap(t0 + 0.35), 1, "back"],
    ];
    L.keys.opacity = [
      [t0, 0, "linear"],
      [snap(t0 + 0.12), 1, "out"],
    ];
  },
  "Fade in": (L) => {
    const t0 = L.draw ? L.draw.start : snap(T);
    L.keys.opacity = [
      [t0, 0, "linear"],
      [snap(t0 + 0.4), 1, "inout"],
    ];
  },
  Wiggle: (L) => {
    const t0 = L.draw ? L.draw.end : snap(T);
    L.keys.rot = [0, 1, 2, 3, 4, 5].map((i) => [snap(t0 + i * 0.08), [0, -4, 3.5, -2.5, 1.5, 0][i], "inout"]);
  },
  Glow: (L) => (L.glow ? delete L.glow : (L.glow = { ...GLOW })),
  Dotted: (L) => L.type === "stroke" && (L.dash = L.dash === "dotted" ? "solid" : "dotted"),
  Dashed: (L) => L.type === "stroke" && (L.dash = L.dash === "dashed" ? "solid" : "dashed"),
};
