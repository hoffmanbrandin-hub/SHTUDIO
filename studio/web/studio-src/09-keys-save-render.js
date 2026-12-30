// ------------------------------------------------------------------ 6. keyboard, saving, rendering
function refreshAll() {
  refreshPenFollow();
  renderProps();
  runWinRefresh("refresh"); // (the open windows: layer effects, tracking, and whatever else is mounted)
  renderTimeline();
  $("b-undo").disabled = !undo.length;
  $("b-redo").disabled = !redo.length;
  $("b-save").textContent = dirty ? "Save" : "Saved";
  $("b-save").classList.toggle("dirty", dirty);
  const n = sels.size, L1 = sel && layer();
  $("sb-sel").textContent = n > 1 ? `${n} layers selected` : L1 ? `${L1.name} · ${L1.matte ? "matte" : L1.type}` : "";
  $("sb-size").textContent = `${S.width}×${S.height} · ${+S.fps.toFixed(3)} fps · ${S.layers.length} layer${S.layers.length === 1 ? "" : "s"}`;
}
async function save() {
  dirty = false; // (now, not when it answers: a change made meanwhile isn't in this save)
  const r = await post("/api/scene", { action: "save", scene: S });
  if (r.error) return (dirty = true), refreshAll(), toast("⚠ " + esc(r.error));
  refreshAll();
  restrip();
  toast("Saved", 1200);
}
// ---- Autosave + versions: unsaved work is kept every minute (in its own file, never over your Save),
// and every save/autosave is a version you can go back to.
const clock = (iso) =>
  new Date(iso).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
let autosaving = false;
async function autosave() {
  if (!S || !dirty || autosaving || drag || livePen || playing) return;
  autosaving = true;
  try {
    const r = await post("/api/scene", { action: "autosave", scene: S });
    if (!r.error)
      $("status").textContent =
        "autosaved " + new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  } catch {
    $("status").textContent = "⚠ autosave failed (is Shtudio still running?)";
  } finally {
    autosaving = false;
  }
}
setInterval(autosave, 60_000);
// Swap in a whole scene (recovered or an older version). Undoable, and you still choose whether to Save it.
function replaceScene(sc, note) {
  edit(() => {
    S = sc;
    S.layers ||= [];
    S.audio ||= { footage_gain: 1, music: null };
    select(null);
  });
  loadSound();
  fitView();
  toast(note);
}
async function recover() {
  const r = await post("/api/scene", { action: "recover" });
  if (r.error) return toast("⚠ " + esc(r.error));
  replaceScene(r.scene, "Recovered your unsaved work. Save to keep it.");
}
async function openVersions() {
  const r = await post("/api/scene", { action: "versions" });
  if (r.error) return toast("⚠ " + esc(r.error));
  $("vs-list").innerHTML = r.versions.length
    ? r.versions
        .map(
          (v) =>
            `<div class="vrow"><span>${clock(v.time)}</span><span class="hint">${v.kind} · ${v.layers} layer${v.layers === 1 ? "" : "s"}</span><button data-v="${esc(v.id)}">Restore</button></div>`,
        )
        .join("")
    : `<p class="hint">No versions yet. Every Save (and every minute of unsaved changes) adds one.</p>`;
  $("vs-list")
    .querySelectorAll("[data-v]")
    .forEach(
      (b) =>
        (b.onclick = async () => {
          const v = await post("/api/scene", { action: "version", id: b.dataset.v });
          if (v.error) return toast("⚠ " + esc(v.error));
          $("versions").close();
          replaceScene(v.scene, "Restored that version (Ctrl+Z to undo). Save to keep it.");
        }),
    );
  $("versions").showModal();
}

// Long jobs run on the server; this polls until done, then shows the result.
async function runJob(action, busy, done, extra = {}) {
  toast(busy, 0);
  const saves = action === "track", was = dirty; // (tracking saves the scene as it is now; the heroes don't)
  if (saves) dirty = false;
  const r = await post("/api/scene", { action, scene: S, ...extra });
  if (r.error) return saves && (dirty ||= was), toast("⚠ " + esc(r.error));
  refreshAll();
  pollJob(r.job, busy, done, saves ? ` <a href="#" class="stopjob" data-job="${esc(r.job)}">Stop</a>` : "");
}
function pollJob(id, busy, done, stop = "") {
  const poll = async () => {
    const st = await (await fetch("/api/state").catch(() => null))?.json().catch(() => null);
    if (!st) return setTimeout(poll, 2000); // (the app is restarting: keep asking)
    const j = st.jobs.find((x) => x.id === id);
    if (!j) return toast("⚠ That was cut off (was Shtudio restarted?). Start it again.", 0);
    if (j.status === "downloading") {
      toast(busy + " " + esc(j.stage) + (j.percent != null ? ` ${j.percent}%` : "") + stop, 0);
      return setTimeout(poll, 1000);
    }
    if (j.status === "error" && j.error === "Stopped.") return toast("Tracking stopped.", 3000);
    toast(j.status === "error" ? "⚠ Failed: " + esc(j.error) : await done(j), 0);
  };
  poll();
}
// Stop on a running track (the tracker gives up at its next progress step and cleans up)
document.addEventListener("click", (e) => {
  const a = e.target.closest?.(".stopjob");
  if (!a) return;
  e.preventDefault();
  a.textContent = "stopping…";
  post("/api/scene", { action: "track_cancel", job: a.dataset.job });
});
async function render() {
  const base = `grabs/${GRAB}/scene/`;
  const ok = await renderInPage("render", "Rendering");
  if (ok)
    toast(
      `Rendered ✓ ${ok} ${frames ? `<a target="_blank" href="${fileUrl(base + "compare.mp4")}">compare</a>` : ""}<a target="_blank" href="${fileUrl(base + "overlay-alpha.mov")}">transparent .mov</a>`,
      0,
    );
}

// ---- Rendering. The page draws every frame at full size with the preview's own drawing code and streams the
// raw pixels to the app, which encodes them with ffmpeg (renderer.py). One engine: a render is what you saw.
let rendering = null;
// the footage frame at t, loaded (image-frame grabs) or sought to exactly (video footage), before drawing it
async function footageReady(t) {
  if (video) {
    const want = video.start + footT(t);
    if (Math.abs(vid.currentTime - want) > 1e-3 || vid.readyState < 2) {
      vidWant = null;
      await new Promise((ok) => {
        const done = () => (vid.removeEventListener("seeked", done), ok());
        vid.addEventListener("seeked", done);
        vid.currentTime = want;
        setTimeout(done, 3000);
      });
    }
  } else if (frames) {
    const i = Math.max(0, Math.min(frames - 1, Math.round(footT(t) * fps())));
    bgFrame(i);
    await bgCache.get(i).decode().catch(() => {});
  }
}
async function assetsReady(t = null) {
  const waits = [];
  const want = (src) => (getImg(src), waits.push(imgCache.get(src).decode().catch(() => {})));
  for (const L of S.layers) {
    if (L.type === "image" && L.src) {
      want(L.src);
      if (L.seq && t !== null) want(seqSrc(L, seqIndex(L, t))); // this frame's GIF / clip frame
    }
    const k = t !== null && frontOf(L), front = k && frontSrc(k, t); // (what it goes behind on this frame)
    if (front) want(front);
    if (L.type === "text") fontFamily(L.font || "Montserrat-ExtraBold.ttf");
  }
  await Promise.all([...waits, ...fontLoads.values()]);
}
// Could the picture at t differ from the one a frame earlier? (Holds are common in hand animation: those frames
// are copied instead of drawn.) Anything that follows the camera or a track is treated as always moving.
function changesAt(t, only) {
  const f = 1 / fps(), e = 1e-6;
  if (JSON.stringify(camFxAt(t)) !== JSON.stringify(camFxAt(t - f))) return true; // a camera move is running
  for (const L of S.layers) {
    if (L.visible === false || (only && !only.has(L.id))) continue;
    const d = L.draw;
    if (d && t > d.start - e && t - f < d.end + e) return true;
    for (const ks of Object.values(L.keys || {})) if (ks.length > 1 && t > ks[0][0] + e && t - f < ks.at(-1)[0] + e) return true;
    if (L.out != null && t >= L.out - e && t - f < L.out + e) return true;
    if (L.in != null && t >= L.in - e && t - f < L.in + e) return true;
    if (L.loopfx || exitAt(L, t) || exitAt(L, t - f)) return true; // a loop or exit motion is running
    if (followOf(L)) return true;
    if (L.seq && L.seq.n > 1 && seqIndex(L, t) !== seqIndex(L, t - f)) return true; // GIF / clip: next frame
    if (L.type === "flip" && flipFrameAt(L, t) !== flipFrameAt(L, t - f)) return true; // flipbook: next drawing
    if (activeFx(L).some((f) => FX[f.type].moving)) return true; // grain, line boil: new every frame / redraw
  }
  return false;
}
function renderFrame(rctx, t, only, footage = false) {
  const saved = ctx, v = { ...view };
  ctx = rctx;
  Object.assign(view, { s: 1, ox: 0, oy: 0 });
  try {
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, rctx.canvas.width, rctx.canvas.height);
    if (footage) {
      // finished video: black, the footage frame (with the camera move), then the drawings on top
      ctx.fillStyle = "#000";
      ctx.fillRect(0, 0, rctx.canvas.width, rctx.canvas.height);
      const im = video ? vid : bgFrame(Math.round(footT(t) * fps()));
      if (im) {
        ctx.save();
        applyCamFx(t);
        ctx.drawImage(im, 0, 0, S.width, S.height);
        ctx.restore();
      }
    }
    drawContent(t, false, only);
  } finally {
    ctx = saved;
    Object.assign(view, v);
  }
}
// kind: "render" | "export" | "capcut". Resolves to a short "x frames in y s" note, or null if it failed.
async function renderInPage(kind, label, extra = {}) {
  if (rendering) return toast("Already rendering: press Esc to cancel it first."), null;
  stop();
  const was = dirty;
  dirty = false; // (render_begin saves the scene as it is now)
  rendering = { cancel: false }; // (from here: a second press while the app sets up would start another one)
  const r = await post("/api/scene", { action: "render_begin", kind, scene: S, ...extra });
  if (r.error) return (rendering = null), (dirty ||= was), refreshAll(), toast("⚠ " + esc(r.error)), null;
  refreshAll();
  if (r.message) return (rendering = null), restrip(), toast("✓ " + esc(r.message), 0), null; // nothing to draw (e.g. CapCut with only image clips)
  const only = r.layers ? new Set(r.layers) : null;
  // the finished video: the app lays the drawings on the footage itself when it can (much faster than seeking the
  // footage here for every frame); otherwise the page draws the footage in
  const footage = !!extra.footage && !r.composite;
  const W = S.width, H = S.height, size = W * H * 4;
  const rc = document.createElement("canvas");
  rc.width = W;
  rc.height = H;
  const rctx = rc.getContext("2d", { willReadFrequently: true });
  const batch = Math.max(1, Math.min(8, Math.floor(48e6 / size))); // ~48 MB per request
  const bufs = [new Uint8Array(size * batch), new Uint8Array(size * batch)];
  const i0 = Math.round(r.t0 * fps()), clock = performance.now();
  const hasSeq = S.layers.some((L) => L.seq || frontOf(L));
  let k = 0, which = 0, inflight = null, prev = null;
  const send = (bytes) =>
    fetch(`/api/frames?sid=${r.sid}`, { method: "POST", body: bytes })
      .then((res) => res.json())
      .then((j) => {
        if (j.error) throw new Error(j.error);
      });
  try {
    await assetsReady();
    for (let i = 0; i < r.n; i++) {
      if (rendering.cancel) throw new Error("Cancelled.");
      const t = (i0 + i) / fps();
      if (!prev || footage || changesAt(t, only)) {
        if (hasSeq) await assetsReady(t); // the GIF / clip frames for this moment are loaded before drawing
        if (footage) await footageReady(t);
        renderFrame(rctx, t, only, footage);
        prev = rctx.getImageData(0, 0, W, H).data;
      } // else: nothing moves this frame, so the last frame's pixels are reused (no need to draw it)
      bufs[which].set(prev, k * size);
      if (++k === batch || i === r.n - 1) {
        if (inflight) await inflight; // the app encodes one batch while we draw the next
        inflight = send(bufs[which].subarray(0, k * size));
        which ^= 1;
        k = 0;
        const secs = (performance.now() - clock) / 1000;
        toast(`${label}… ${i + 1}/${r.n} frames · ${((i + 1) / secs).toFixed(0)} fps <a href="#" id="rd-cancel">Cancel</a>`, 0);
      }
    }
    await inflight;
    toast(`${label}… finishing the files`, 0);
    const e = await post("/api/scene", { action: "render_end", sid: r.sid });
    if (e.error) throw new Error(e.error);
    const note = `${r.n} frames in ${((performance.now() - clock) / 1000).toFixed(1)} s`;
    if (e.message && kind !== "render") toast(`✓ ${esc(e.message)} · ${note}`, 0);
    return note;
  } catch (err) {
    post("/api/scene", { action: "render_cancel", sid: r.sid });
    toast("⚠ " + esc(err.message || err));
    return null;
  } finally {
    rendering = null;
    rc.width = rc.height = 1;
    freeSheets();
    restrip(); // (a CapCut export changes the shot's status)
  }
}
// for tests/test_engine.py: the alpha channel of the rendered frame at t (exactly what a render would encode)
window.studioTest = {
  ready: () => !!S,
  busy: () => !!rendering,
  look: (id, t) => state(layer(id), t), // what you see (exit + loop motions included)
  keyLook: (id, t) => keyState(layer(id), t), // the keyframed values only
  box: (id) => bbox(layer(id), T),
  work: () => work,
  now: () => T,
  FX,
  layers: () => JSON.parse(JSON.stringify(S.layers)),
  audio: () => JSON.parse(JSON.stringify(S.audio || {})),
  scene: () => JSON.parse(JSON.stringify(S)),
  stagePoints: (name) => stagePoints(S.layers.find((M) => M.name === name)),
  quad: (id) => quad(layer(id), T),
  glTest: (H) => {
    const c = document.createElement("canvas");
    c.width = 200;
    c.height = 100;
    const g = c.getContext("2d");
    g.fillStyle = "#fff";
    g.fillRect(60, 20, 80, 60);
    const out = glWarp(c, H || H_I);
    if (!out) return "no gl";
    const d = document.createElement("canvas");
    d.width = 200;
    d.height = 100;
    const x = d.getContext("2d");
    x.drawImage(out, 0, 0);
    const a = x.getImageData(0, 0, 200, 100).data;
    let n = 0;
    for (let i = 3; i < a.length; i += 4) n += a[i] > 128;
    return n;
  },
  trackPts: () => {
    const m = cv.getBoundingClientRect();
    return trackPick ? trackPick.pts.map(([x, y]) => [(x * view.s + view.ox) / dpr() + m.left, (y * view.s + view.oy) / dpr() + m.top]) : [];
  },
  select: (id) => (select(id), refreshAll()),
  drawnTrackBoxes: () => (draw(), [...drawnTrackBoxes]),
  seek: (t) => (stop(), seek(t), T),
  footT: (t) => footT(t),
  seqIndex: (t) => seqIndex(S.layers.at(-1), t),
  videoTime: () => vid.currentTime,
  toScreen: (xp, yp) => {
    const r = cv.getBoundingClientRect();
    return [r.left + ((xp / 100) * S.width * view.s + view.ox) / dpr(), r.top + ((yp / 100) * S.height * view.s + view.oy) / dpr()];
  },
  addSlipTracker: (id) =>
    edit(() => {
      const n = 90, z = Array(n).fill(0);
      (S.tracks ||= []).push({ id: "slip1", name: "wall", mode: "two", start: 0, end: 3, box: [40, 40, 60, 60], points: [[40, 40], [60, 60]],
        motion: { x_pct: z, y_pct: z, zoom_pct: z.map(() => 100), rot_deg: z }, quality: z.map((_, i) => (i >= 30 && i < 36 ? 0.2 : 0.95)) });
      layer(id).follow = "slip1";
    }),
  addOldArea: () => edit(() => (S.tracks ||= []).push({ id: newId(), name: "area 1", box: [70, 10, 95, 40], start: 0, end: 1, motion: null })),
  // the right-click / menu commands, for tests
  openBg: (id) => openBgDialog(layer(id)),
  openVec: (id) => openVecDialog(layer(id)),
  saveAsset: () => saveAssetPrompt(),
  openAssets: () => openAssets(),
  frame: (x, t) => renderFrame(x, t, null),
  // ms per frame with only one filter on each layer, for each filter type (to spot slow ones)
  profileFilters(x) {
    const keep = S.layers.map((L) => L.filters), out = {};
    for (const k of Object.keys(FX)) {
      S.layers.forEach((L, i) => keep[i] && (L.filters = keep[i].filter((f) => f.type === k)));
      const t0 = performance.now();
      let ink = 0;
      for (let i = 0; i < 4; i++) {
        renderFrame(x, 2 + i / 30, null);
        const d = x.getImageData(0, 0, x.canvas.width, x.canvas.height).data;
        if (i === 0) for (let j = 3; j < d.length; j += 4) ink += d[j] > 0;
      }
      out[k] = [+((performance.now() - t0) / 4).toFixed(1), ink];
    }
    S.layers.forEach((L, i) => (L.filters = keep[i]));
    return out;
  },
  // a stroke layer's points in page (CSS) pixels
  screenPoints(name) {
    const L = S.layers.find((M) => M.name === name), r = cv.getBoundingClientRect();
    return stagePoints(L).map(([x, y]) => [r.left + (view.ox + x * view.s) / dpr(), r.top + (view.oy + y * view.s) / dpr()]);
  },
  // ---- limit tests (tests/test_page_limits.py): timing and memory, never used by the page itself
  // ms per preview draw() (including the deferred pixel work), stepping the playhead one frame at a time from t0 (footage frame left as it is)
  drawBench(n, t0 = 0, asPlaying = false) {
    const ms = [], was = playing;
    playing = asPlaying || was;
    for (let i = 0; i < n; i++) {
      T = Math.min(S.duration, t0 + i / fps());
      const a = performance.now();
      draw();
      ctx.getImageData(0, 0, 1, 1); // (waits for the drawing to really happen: canvas work can be deferred)
      ms.push(performance.now() - a);
    }
    playing = was;
    ms.sort((a, b) => a - b);
    return { avg: +(ms.reduce((s, v) => s + v, 0) / n).toFixed(2), med: +ms[n >> 1].toFixed(2), max: +ms.at(-1).toFixed(2) };
  },
  // frames actually shown per second while playing for `ms`
  playFps(ms = 2000, from = 1) {
    return new Promise((ok) => {
      seek(from);
      play();
      let n = 0;
      const t0 = performance.now();
      const count = () => {
        if (performance.now() - t0 < ms) return n++, requestAnimationFrame(count);
        stop();
        ok(+((n * 1000) / (performance.now() - t0)).toFixed(1));
      };
      requestAnimationFrame(count);
    });
  },
  cacheOff: (v) => (layerCacheOff = !!v),
  cache: () => ({ layers: layerCache.size, px: layerCachePx }),
  // the preview as drawn now (cache and all) against the same frame drawn with every preview shortcut off: how many
  // colour values differ by more than 8 (tests/test_e2e_page.py: the cache must never show a stale picture)
  staleDiff() {
    const grab = () => ctx.getImageData(0, 0, cv.width, cv.height).data;
    draw();
    const a = grab();
    for (const c of layerCache.values()) c.used = cacheFrame; // (kept through the plain draw below)
    layerCacheOff = true;
    try {
      draw();
    } finally {
      layerCacheOff = false;
    }
    const b = grab();
    let n = 0, max = 0;
    for (let i = 0; i < a.length; i++) {
      const j = i | 3; // (its opacity: a colour counts for as much as it shows)
      const d = i === j ? Math.abs(a[i] - b[i]) : Math.abs(a[i] * a[j] - b[i] * b[j]) / 255;
      if (d > 8) n++;
      if (d > max) max = d;
    }
    return { n, max, cached: layerCache.size };
  },
  edit: (f, o) => edit(() => f(S, { newId, layer }), o),
  undo: () => history(undo, redo),
  redo: () => history(redo, undo),
  history: () => ({ undo: undo.length, redo: redo.length, heavy: heavyStore.size, chars: [...undo, ...redo].reduce((s, x) => s + x.length, 0) }),
  // the main-thread cost of one autosave: turning the scene into text (what post() does before sending)
  saveCost() {
    const a = performance.now();
    const txt = JSON.stringify({ folder: FOLDER, grab: GRAB, action: "autosave", scene: S });
    return { ms: +(performance.now() - a).toFixed(1), chars: txt.length };
  },
  autosave: () => ((dirty = true), autosave()),
  async alpha(t, plain = false) { // (plain: every layer drawn on its own)
    await assetsReady(t);
    layerCacheOff = plain;
    const c = document.createElement("canvas");
    c.width = S.width;
    c.height = S.height;
    const x = c.getContext("2d", { willReadFrequently: true });
    renderFrame(x, t, null);
    layerCacheOff = false;
    const d = x.getImageData(0, 0, S.width, S.height).data;
    return Array.from({ length: S.width * S.height }, (_, i) => d[i * 4 + 3]);
  },
};
document.addEventListener("click", (e) => {
  if (e.target.id === "rd-cancel" && rendering) (e.preventDefault(), (rendering.cancel = true));
});
addEventListener("keydown", (e) => e.key === "Escape" && rendering && (rendering.cancel = true));
// ---- Export: standalone files in a folder you choose (remembered), in the formats you tick
// "Run - Bridge run" for a video's shot (not the folder's "(my video)" or the shot's internal folder name)
const exportName = () => {
  const base = FOLDER.split(" [")[0].replace(/ \((my video|studio[^)]*)\)$/, "").slice(0, 40);
  const shot = shotInfo?.shots.find((x) => x.current);
  return shot ? `${base} - ${shot.name}` : GRAB === "scene" ? base : `${base} ${GRAB}`;
};
// (the Export window, 22: filled each time it opens)
const openExport = () => wins.get("export").show();
async function fillExport() {
  const r = await post("/api/scene", { action: "export_settings" });
  if (r.error) return toast("⚠ " + esc(r.error));
  $("ex-name").value ||= exportName();
  $("ex-dest").value = r.dest;
  $("ex-formats").innerHTML = Object.entries(r.all)
    .map(
      ([f, about]) =>
        `<label class="exf"><input type="checkbox" value="${f}" ${r.formats.includes(f) ? "checked" : ""}> ${esc(about)}</label>`,
    )
    .join("");
  const sync = () => {
    const none = !$("ex-formats").querySelector("input:checked");
    $("ex-go").disabled = none;
    $("ex-go").title = none ? "Tick at least one format above" : "";
  };
  $("ex-formats").onchange = sync;
  sync();
}
async function doExport() {
  const formats = [...$("ex-formats").querySelectorAll("input:checked")].map((i) => i.value);
  wins.get("export").hide();
  const base = { name: $("ex-name").value, dest: $("ex-dest").value };
  // the finished video has the footage drawn in, so it's its own pass after the transparent files
  const overlay = formats.filter((f) => f !== "final");
  let ok = true;
  if (overlay.length) ok = await renderInPage("export", "Exporting", { ...base, formats: overlay });
  if (ok && formats.includes("final")) ok = await renderInPage("export", "Exporting the finished video", { ...base, formats: ["final"], footage: true });
  if (ok) toast($("toast").innerHTML + ` <a href="#" id="ex-open">Open folder</a>`, 0);
}
const openExportFolder = () => post("/api/scene", { action: "open_export" });
document.addEventListener("click", (e) => {
  if (e.target.id === "ex-open") {
    e.preventDefault();
    openExportFolder();
  }
});
function toCapcut() {
  renderInPage("capcut", "Drawing the CapCut overlay").then((ok) => ok && toast($("toast").innerHTML + " · open CapCut to see it.", 0));
}

// typing into a field keeps its keys; everything else is a shortcut. While a window like Keyboard shortcuts or
// Assets is open over the page, its keys stay in it (Delete used to delete the layers behind it, P changed the tool).
const isTyping = (el) =>
  !!document.querySelector("dialog:modal") ||
  el.tagName === "TEXTAREA" ||
  el.tagName === "SELECT" ||
  (el.tagName === "INPUT" && !["checkbox", "color", "button"].includes(el.type));
// after clicking a button or checkbox, give the keyboard back to the workspace (so Space still plays/pans)
onDocs("click", (e) => e.target.matches("button, input[type=checkbox]") && e.target.blur()); // (in popped-out windows too)
document.addEventListener("keydown", (e) => {
  if (!S || isTyping(e.target)) return;
  const k = e.key.toLowerCase();
  const mod = e.ctrlKey || e.metaKey;
  if (mod && k === "z") history(e.shiftKey ? redo : undo, e.shiftKey ? undo : redo);
  else if (mod && k === "y") history(redo, undo);
  else if (mod && k === "s") save();
  else if (mod && e.shiftKey && k === "d") splitSel();
  else if (mod && k === "d") duplicate();
  else if (mod && e.altKey && k === "g") toggleClip(); // clipping mask (Photoshop)
  else if (mod && k === "g") e.shiftKey ? ungroupSel() : groupSel();
  else if (mod && k === "j") duplicate(); // Photoshop
  else if (e.altKey && k === "]" && sels.size)
    // end the selection at the playhead (After Effects)
    edit(() => selectedLayers().forEach((L) => (L.out = +Math.max(startOf(L) + 1 / S.fps, snap(T)).toFixed(4))));
  else if (e.altKey && k === "[" && sels.size)
    // start the selection at the playhead (keeps its own timing)
    edit(() => selectedLayers().forEach((L) => shiftTime(L, snap(T) - startOf(L))));
  else if (mod && k === "t") {
    setTool("select"); // free transform: the box with handles
    if (!sel) toast("Click a drawing: drag corners to scale, sides to stretch, Ctrl+side to skew, the knob to rotate.");
  } else if (mod && (k === "]" || k === "[")) {
    // bring forward / send back (Shift: all the way)
    if (e.shiftKey) for (let i = 0; i < S.layers.length; i++) reorder(k === "]" ? 1 : -1);
    else reorder(k === "]" ? 1 : -1);
  } else if (mod && k === "0") (fitView(), draw());
  else if (mod && k === "1") zoomAt(dpr() / view.s);
  else if (mod && k === "3") {
    // hide / show the selection
    if (sels.size) edit(() => selectedLayers().forEach((L) => (L.visible = L.visible === false)));
  } else if (mod && k === "l") {
    // lock / unlock the selection
    if (sels.size) {
      const lock = !selectedLayers().every((L) => L.locked);
      edit(() => selectedLayers().forEach((L) => (lock ? (L.locked = true) : delete L.locked)));
      if (lock) (select(null), refreshAll());
      toast(lock ? "Locked: unlock with the 🔒 on its row" : "Unlocked");
    }
  } else if (mod && k === "a") {
    sels = new Set(S.layers.filter((l) => !l.locked).map((l) => l.id));
    sel = S.layers.at(-1)?.id || null;
    refreshAll();
  } else if (mod) return;
  else if (k === "i" && !e.altKey) workIn();
  else if (k === "o" && !e.altKey) workOut();
  else if (k === "n" && !e.altKey) addMarker();
  else if (k === " ") {
    if (!e.repeat) {
      spaceHeld = true;
      spacePanned = false;
      cv.style.cursor = "grab";
    }
  } else if (k === "0") (fitView(), draw());
  else if (k === "1") zoomAt(dpr() / view.s);
  else if (k === "=" || k === "+") zoomAt(1.25);
  else if (k === "-") zoomAt(0.8);
  else if (k === "arrowleft") stepF(e.shiftKey ? -10 : -1);
  else if (k === "arrowright") stepF(e.shiftKey ? 10 : 1);
  else if (k === "home") seek(0);
  else if (k === "end") seek(S.duration);
  else if (k === "\\") (fitTimeline(), renderTimeline());
  else if (k === "v") setTool("select");
  else if (k === "a") setTool("direct"); // Direct Selection (Illustrator)
  else if (k === "w" && e.shiftKey) // Forward Warp (Photoshop's Liquify; Full tool set only: never a trim by mistake)
    fullTools ? setTool("liquify") : toast("Liquify (Shift+W) is in the Full tool set: View ▸ Full tool set.");
  else if (k === "q" && !e.altKey) trimSel("start");
  else if (k === "w" && !e.altKey) trimSel("end");
  else if ((k === "," || k === ".") && assistOn()) stepFlip(k === "." ? 1 : -1);
  else if (k === "u") setTool("shape"); // Shape (Photoshop)
  else if (k === "l") setTool("line");
  else if (k === "backspace" && lineDraft) (lineDraft = null), draw();
  else if ((k === "delete" || k === "backspace") && tool === "direct" && pointSel) deleteSelectedPoint();
  else if ((k === "delete" || k === "backspace") && keySel.size) deleteSelectedKeys();
  else if (k === "escape" && (lineDraft || shapeDrag)) (lineDraft = shapeDrag = null), draw();
  else if (k === "r" && !e.shiftKey) setRec(!recArmed);
  else if (k === "p" || k === "b") setTool("pen"); // P pen (Illustrator) · B brush (Photoshop)
  else if (k === "t") setTool("text");
  else if (k === "m") startPointTrack(sel && layer()); // track the selected layer to the footage
  else if (k === "h") {
    // hand: hold H (like Space) and drag to pan
    if (!e.repeat) {
      spaceHeld = true;
      spacePanned = true;
      cv.style.cursor = "grab";
    }
  } else if ((k === "[" || k === "]") && tool === "direct") {
    const w = $("d-warp");
    w.value = clamp(+w.value + (k === "]" ? 1 : -1), +w.min, +w.max);
    $("d-wv").textContent = w.value + "%";
    draw();
  } else if (k === "[" || k === "]") {
    // pen size (Photoshop / Illustrator)
    const w = $("p-width");
    w.value = Math.max(+w.min, Math.min(+w.max, +w.value * (k === "]" ? 1.2 : 1 / 1.2))).toFixed(2);
    w.oninput();
    toast("Pen width " + (+w.value).toFixed(2) + "%", 900);
  } else if (k === "j" || (k === "k" && !e.shiftKey)) {
    // previous / next keyframe of the selection (After Effects)
    const ts = [...new Set((sels.size ? selectedLayers() : S.layers).flatMap(keyTimes))].sort((a, b) => a - b);
    const t = k === "j" ? ts.filter((x) => x < T - 1e-6).at(-1) : ts.find((x) => x > T + 1e-6);
    if (t !== undefined) seek(t);
  } else if (k === "k" && sels.size)
    // Shift+K: key everything at the playhead
    edit(() => selectedLayers().forEach((L) => PROPS.forEach((p) => keyIndex(L, p) < 0 && setKey(L, p, restOf(L, p)))));
  else if (e.key === "F9" && sels.size)
    // easy ease: keyframes at the playhead arrive smoothly (After Effects)
    edit(() => selectedLayers().forEach((L) => keyProps(L).forEach((p) => L.keys[p].forEach((q) => near(q[0], T) && (q[2] = "inout")))));
  else if (k === "arrowup" || k === "arrowdown") {
    // nudge the selection up/down (Shift: 10x)
    if (sels.size) edit(() => selectedLayers().forEach((L) => setProp(L, "y", +(state(L, T).y + (k === "arrowup" ? -1 : 1) * (e.shiftKey ? 1 : 0.1)).toFixed(3))));
  }
  else if ((k === "delete" || k === "backspace") && !sels.size && selFreeze !== null) deleteFreeze(selFreeze);
  else if ((k === "delete" || k === "backspace") && !sels.size && selTrack && trackById(selTrack)) deleteOldArea(trackById(selTrack));
  else if (k === "f" && !e.shiftKey && !mod && !e.altKey) addFreeze(T); // freeze frame at the playhead
  else if (k === "delete" || k === "backspace") removeSel();
  else if (k === "escape") {
    selTrack = null;
    select(null);
    refreshAll();
  } else return;
  e.preventDefault();
});

$("t-select").onclick = () => setTool("select");
$("t-pen").onclick = () => setTool("pen");
$("t-direct").onclick = () => setTool("direct");
$("t-liquify").onclick = () => setTool("liquify");
$("t-shape").onclick = () => setTool("shape");
$("t-line").onclick = () => setTool("line");
$("d-warp").oninput = () => ($("d-wv").textContent = $("d-warp").value + "%");
$("s-kind").onchange = () => ($("s-sides-l").hidden = !["polygon", "star"].includes($("s-kind").value), ($("s-inner-l").hidden = $("s-kind").value !== "star"));
$("t-text").onclick = () => setTool("text");
$("t-track").onclick = () => startPointTrack(sel && layer());
$("b-undo").onclick = () => history(undo, redo);
$("b-redo").onclick = () => history(redo, undo);
$("b-save").onclick = save;
$("b-render").onclick = render;
$("b-capcut").onclick = toCapcut;
$("b-export").onclick = openExport;
$("b-versions").onclick = openVersions;
$("vs-close").onclick = () => $("versions").close();
$("ex-go").onclick = doExport;
$("ex-cancel").onclick = () => wins.get("export").hide();
$("ex-openf").onclick = openExportFolder;
$("b-fit").onclick = () => (fitView(), draw());
$("b-rec").onclick = () => setRec(!recArmed);
$("tz-in").onclick = () => zoomTimeline(0.6);
$("tz-out").onclick = () => zoomTimeline(1.6);
$("tz-fit").onclick = () => (fitTimeline(), renderTimeline());
$("o-onion").onchange = draw;
// Space: tap to play/pause, hold and drag to pan
document.addEventListener("keyup", (e) => {
  if (e.key.toLowerCase() === "h" && spaceHeld) {
    spaceHeld = false;
    cv.style.cursor = "";
    return;
  }
  if (e.key !== " " || !spaceHeld) return;
  spaceHeld = false;
  cv.style.cursor = "";
  if (!spacePanned && !isTyping(e.target)) play();
});
$("b-play").onclick = play;
$("b-start").onclick = () => {
  stop();
  seek(0);
};
$("b-back").onclick = () => stepF(-1);
$("b-fwd").onclick = () => stepF(1);
$("o-bg").onchange = draw;
$("o-dim").oninput = draw;
$("o-ghost").onchange = draw;
$("p-width").oninput = () => ($("p-wv").textContent = (+$("p-width").value).toFixed(2) + "%");
document.querySelectorAll(".eases").forEach(
  (s) =>
    (s.innerHTML = Object.keys(EASES)
      .map((e) => `<option value="${e}" ${e === "out" ? "selected" : ""}>${EASE_NAMES[e]}</option>`)
      .join("")),
);
$("b-font").onclick = async () => {
  await save(); // the font is built from the saved sheet
  const family = prompt("Font name:", (FOLDER || "My Handwriting").replace(/\s*\(font sheet.*\)$/, ""));
  if (!family) return;
  const w = prompt("Thickness: 1 = as you drew it, 2–5 = bolder (captions usually want 2–3)", "2");
  if (w === null) return;
  toast("Building your font…", 0);
  const r = await post("/api/scene", { action: "build_font", family, weight: Math.max(1, Math.min(5, +w || 2)) });
  if (r.error) return toast("⚠ " + esc(r.error), 8000);
  toast(esc(r.message), 15000);
};
addEventListener("beforeunload", (e) => (dirty || rendering) && e.preventDefault()); // (leaving mid-render loses it)
// refit whenever the workspace changes size (window resize, pen bar shown/hidden)
new ResizeObserver(() => S && (fitCanvas(), renderTimeline())).observe($("viewport"));
