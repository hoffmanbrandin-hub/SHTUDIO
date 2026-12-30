// ------------------------------------------------------------------ 27. Speed: faster / slower footage between camera keys
// For a Deadlock Dolly take: the footage is cut into sections at the take's camera keys (Cam 1, Cam 2… from the
// project saved with the take, or the camera's hard cuts), plus any splits you add, and each section plays at its
// own speed. Speeds are shown in GAME time when the take's export speed is known (camera.json's replay time per
// video second): a take exported at 0.5x already plays at half speed, so "1x" plays it at 2x and "0.5x" plays it as
// recorded. The remap lives in S.retime (maths in 01: footT / sceneT go through it, so trackers, heroes, freezes,
// playback and exports all follow). Drawings, markers, freezes and the work area keep their footage moments.
const spd = { cams: null, rate: null, source: "", asked: "", draft: null, err: "" };
const SPEED_PRESETS = [0.25, 0.5, 1, 2];
const spdBody = document.createElement("div");
spdBody.className = "spd";
spdBody.style.cssText = "padding:8px 10px;font-size:12px;display:flex;flex-direction:column;gap:8px;overflow:auto;height:100%;box-sizing:border-box";
spdBody.innerHTML = `<div class="spd-top hint"></div>
<div class="spd-tools" style="display:flex;gap:6px;flex-wrap:wrap">
  <button type="button" data-spd="split" title="Cut the section under the playhead in two">✂ Split at playhead</button>
  <button type="button" data-spd="real" title="Every section at real gameplay speed">▶ Play at real speed</button>
  <button type="button" data-spd="marks" title="A timeline marker at each camera key">⚑ Camera markers</button>
  <button type="button" data-spd="reset" title="Back to the footage as it was recorded">↺ As recorded</button>
</div>
<div class="spd-rows" style="display:flex;flex-direction:column;gap:6px"></div>
<p class="spd-total hint" style="margin:0"></p>`;

// the take's export speed (game seconds per footage second), or null: speeds are then relative to the video
const spdRate = () => S.retime?.rate ?? spd.rate ?? null;
const footLen = () => rawT(Math.max(0, S.duration - frozenTotal())); // the shot's recorded footage, seconds
// the sections now: splits + footage speeds (a draft from the camera keys until a speed changes)
function spdModel() {
  if (S.retime) return { splits: [...S.retime.splits], speeds: [...S.retime.speeds], eases: [...S.retime.eases] };
  const F = footLen();
  if (!spd.draft) {
    const ts = (spd.cams || []).map((c) => c.t).filter((t) => t > 0.05 && t < F - 0.05);
    spd.draft = [...new Set(ts.map((t) => +t.toFixed(3)))].sort((a, b) => a - b).filter((t, i, a) => !i || t - a[i - 1] >= 0.05);
  }
  return { splits: [...spd.draft], speeds: spd.draft.map(() => 1).concat(1), eases: spd.draft.map(() => "hold") };
}
// a new remap, keeping every drawing, marker, freeze and the work area on the footage moment it was on
function applyRetime(m) {
  const oldRt = S.retime || null;
  const keep = m.speeds.some((v) => Math.abs(v - 1) > 1e-6);
  const newRt = keep ? { splits: m.splits.map((v) => +v.toFixed(4)), speeds: m.speeds.map((v) => +clamp(v, 0.05, 16).toFixed(4)), eases: m.eases } : null;
  if (newRt && spdRate()) newRt.rate = spdRate();
  if (!keep) spd.draft = [...m.splits];
  const F = rawT(Math.max(0, S.duration - frozenTotal()), oldRt);
  const fz = freezeList();
  let off = 0;
  const held = fz.map((f) => {
    const h = rawT(f.at - off, oldRt);
    off += f.dur;
    return h;
  });
  off = 0;
  const newAt = fz.map((f, i) => {
    const a = retimedT(held[i], newRt) + off;
    off += f.dur;
    return a;
  });
  const move = (v) => {
    let before = 0;
    for (let i = 0; i < fz.length; i++) {
      const f = fz[i];
      if (v >= f.at - 1e-9 && v < f.at + f.dur - 1e-9) return newAt[i] + (v - f.at); // (inside a freeze: rides with it)
      if (v >= f.at + f.dur - 1e-9) before += f.dur;
    }
    return retimedT(rawT(v - before, oldRt), newRt) + before;
  };
  mapSceneTimes(move);
  if (S.markers) S.markers = S.markers.map((k) => (k.beat ? k : { ...k, t: +move(k.t).toFixed(4) })).sort((a, b) => a.t - b.t);
  if (fz.length) S.freezes = fz.map((f, i) => ({ at: snap(newAt[i]), dur: f.dur }));
  if (newRt) S.retime = newRt;
  else delete S.retime;
  S.duration = +(retimedT(F, newRt) + frozenTotal()).toFixed(4);
  if (work) {
    work = [snap(move(work[0])), snap(move(work[1]))];
    store.set(`vg-work:${FOLDER}/${GRAB}`, JSON.stringify(work));
  }
}
function spdSet(fn) {
  const m = spdModel();
  if (fn(m) === false) return;
  edit(() => applyRetime(m));
  seek(Math.min(T, maxT()));
  renderTimeline();
  loadSound(); // (the footage's waveform covers more or less of the video now)
  renderSpeed();
}
async function spdFetch() {
  if (!S.dolly || spd.asked === S.dolly.dir) return;
  spd.asked = S.dolly.dir; // (asked once per linked take)
  spd.cams = null;
  const r = await post("/api/scene", { action: "dolly_timing", scene: S });
  if (r.error) return ((spd.err = r.error), renderSpeed());
  Object.assign(spd, { cams: r.cams || [], rate: r.rate || null, source: r.source || "", err: "" });
  spd.draft = null;
  // a marker at each camera key on the timeline (once per take: they're yours to move or delete after)
  if (spd.cams.length && !markers().some((k) => /^(Cam|Cut) \d+$/.test(k.label))) spdMarkers(true);
  renderSpeed();
}
function spdMarkers(quiet) {
  const add = (spd.cams || []).map((c) => ({ t: snap(sceneT(c.t)), label: c.label })).filter((c) => c.t > 0 && c.t < S.duration && !markers().some((k) => near(k.t, c.t)));
  if (!add.length) return quiet || toast(spd.cams?.length ? "The camera markers are already there." : "No camera keys found in this take.");
  edit(() => (S.markers = [...markers(), ...add].sort((a, b) => a.t - b.t)), { quiet: true });
  renderTimeline();
  toast(`⚑ ${add.length} camera marker${add.length === 1 ? "" : "s"} on the timeline (they follow the Speed changes).`);
}
const fmtX = (v) => (v >= 10 ? v.toFixed(0) : +v.toFixed(2)) + "x";
function renderSpeed() {
  if (!S || !spdBody.isConnected) return;
  const top = spdBody.querySelector(".spd-top"), rowsEl = spdBody.querySelector(".spd-rows");
  if (!video) {
    top.textContent = "Speed works on a video's project (open the take's video with New from video).";
    rowsEl.innerHTML = "";
    return;
  }
  if (S.dolly) spdFetch();
  const rate = spdRate(), F = footLen(), m = spdModel();
  const camAt = (t) => (spd.cams || []).find((c) => Math.abs(c.t - t) < 0.06)?.label;
  top.innerHTML = !S.dolly
    ? "No Dolly take linked (File ▸ Link a Dolly take): add splits by hand with ✂. Speeds are relative to the video."
    : spd.err
      ? "⚠ " + esc(spd.err)
      : spd.cams === null
        ? "Reading the take's camera…"
        : (rate ? `Speeds are in game time: this take was exported at <b>${fmtX(rate)}</b>, so 1x = real gameplay speed.` : "Couldn't tell the take's export speed: speeds are relative to the video.") +
          (spd.cams.length ? ` ${spd.cams.length} camera key${spd.cams.length === 1 ? "" : "s"} ${spd.source ? `from ${esc(spd.source)}` : "found as cuts in the camera"}.` : " No camera keys found: add splits with ✂ (save a project copy with the take in Dolly to get them).");
  spdBody.querySelector('[data-spd="real"]').hidden = !(rate && rate < 0.999);
  const edges = [0, ...m.splits, F];
  rowsEl.innerHTML = m.speeds
    .map((v, i) => {
      const a = edges[i], b = Math.max(edges[i], edges[i + 1]), g = rate ? v * rate : v;
      const shown = retimedT(b, S.retime) - retimedT(a, S.retime);
      const name = `${i ? camAt(a) || "Split " + i : "Start"} → ${i < m.splits.length ? camAt(b) || "Split " + (i + 1) : "End"}`;
      const note = v < 0.999
        ? `<span style="color:#ffb35c">⚠ slower than recorded: frames repeat (${Math.round(v * 100)}% real). ${rate ? `For smooth slow motion re-record this stretch in Dolly at Export speed ${fmtX(g)}.` : "Re-record this stretch in Dolly at a lower export speed."}</span>`
        : `real frames${v > 1.001 ? ` (every ${fmtX(v).replace("x", "")}th recorded frame)` : ""}`;
      return `<div class="spd-row" data-i="${i}" style="border:1px solid rgba(255,255,255,.12);border-radius:6px;padding:6px;display:flex;flex-direction:column;gap:4px">
  <div style="display:flex;gap:6px;align-items:center"><b style="flex:1">${esc(name)}</b><span class="hint">${(b - a).toFixed(2)} s → ${shown.toFixed(2)} s</span>${i ? `<button type="button" data-del="${i}" title="Remove the split before this section">✕</button>` : ""}</div>
  <div style="display:flex;gap:4px;align-items:center;flex-wrap:wrap">
    <input type="number" data-sp="${i}" min="0.1" max="4" step="0.05" value="${+g.toFixed(3)}" style="width:64px" title="Speed (${rate ? "game time" : "of the video"})">x
    ${SPEED_PRESETS.map((p) => `<button type="button" data-pre="${i}" data-v="${p}" class="${Math.abs(g - p) < 1e-3 ? "on" : ""}">${p}x</button>`).join("")}
    ${i ? `<select data-ease="${i}" title="How the speed changes from the section before"><option value="hold">jump</option><option value="ramp" ${m.eases[i - 1] === "ramp" ? "selected" : ""}>ramp</option></select>` : ""}
  </div>
  <div class="hint">${note}</div></div>`;
    })
    .join("");
  const total = retimedT(F, S.retime);
  spdBody.querySelector(".spd-total").innerHTML =
    `Footage ${F.toFixed(2)} s as recorded → <b>${total.toFixed(2)} s</b> on screen${frozenTotal() ? ` (+ ${frozenTotal().toFixed(1)} s of freeze frames = ${S.duration.toFixed(2)} s)` : ""}. ` +
    "Game sound follows the speed (pitch kept); your song stays on the scene's time. Ctrl+Z undoes.";
}
const spdToFoot = (g) => clamp(g, 0.1, 4) / (spdRate() || 1);
spdBody.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b || !S) return;
  if (b.dataset.pre) return spdSet((m) => void (m.speeds[+b.dataset.pre] = spdToFoot(+b.dataset.v)));
  if (b.dataset.del) return spdSet((m) => void (m.splits.splice(+b.dataset.del - 1, 1), m.eases.splice(+b.dataset.del - 1, 1), m.speeds.splice(+b.dataset.del, 1)));
  const k = b.dataset.spd;
  if (k === "split")
    spdSet((m) => {
      const f = +footT(T).toFixed(3);
      if (f < 0.05 || f > footLen() - 0.05 || m.splits.some((s) => Math.abs(s - f) < 0.05)) return (toast("Move the playhead inside a section first."), false);
      const i = m.splits.filter((s) => s < f).length;
      m.splits.splice(i, 0, f);
      m.eases.splice(i, 0, "hold");
      m.speeds.splice(i, 0, m.speeds[i]);
    });
  else if (k === "real") spdSet((m) => void (m.speeds = m.speeds.map(() => spdToFoot(1))));
  else if (k === "reset") spdSet((m) => void (m.speeds = m.speeds.map(() => 1)));
  else if (k === "marks") spdMarkers(false);
});
spdBody.addEventListener("change", (e) => {
  const t = e.target;
  if (t.dataset.sp) spdSet((m) => void (m.speeds[+t.dataset.sp] = spdToFoot(+t.value || 1)));
  else if (t.dataset.ease) spdSet((m) => void (m.eases[+t.dataset.ease - 1] = t.value));
});
// made the first time it's opened (Shift+S, Window ▸ Speed), like Pen & touch: then its key and menu entry are the window's own
let spdWin = null;
function openSpeed() {
  if (!spdWin) {
    spdWin = makeWin({ id: "speed", title: "Speed", key: "Shift+S", icon: "footage", dock: "float", w: 440, h: 480, body: spdBody, onShow: () => renderSpeed() });
    addWinRefresh((why) => why !== "seek" && renderSpeed(), "speed");
  }
  spdWin.show();
  renderSpeed();
}
addEventListener("keydown", (e) => {
  if (spdWin || e.repeat || e.defaultPrevented || keyName(e) !== "Shift+S" || document.querySelector("dialog:modal") || isTyping(e.target)) return;
  e.preventDefault();
  openSpeed();
});
if (["float", "left", "right"].includes(winSaved.speed?.state)) openSpeed(); // (it was open last time)
winMenu();
