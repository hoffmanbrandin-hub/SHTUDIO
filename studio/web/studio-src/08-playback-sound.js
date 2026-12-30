// ------------------------------------------------------------------ playback
let propsQueued = false;
function seek(t) {
  T = snap(clamp(t, 0, maxT()));
  if (!playing) syncVideo(T, true);
  // keep the playhead on screen: jumping to 0:30 scrolls the timeline there (so new drawings' bars are visible)
  if (!playing && (T < tl.t0 - 1e-6 || T > tl.t0 + tl.span + 1e-6)) panTimeline(T - tl.t0 - tl.span * 0.2);
  preload(Math.round(footT(T) * fps()), 6);
  // the panel is rebuilt once per screen frame at most (scrubbing fires many seeks per frame)
  if (!propsQueued) (propsQueued = true), requestAnimationFrame(() => ((propsQueued = false), winShown("settings") && renderProps(), runWinRefresh("seek")));
  draw();
}
// ---- Sound: the footage's own audio and an optional song, as a timing guide (exports stay silent).
const snd = {
  footage: new Audio(),
  music: new Audio(),
  musicSrc: null,
  footOn: true,
  waves: { footage: null, music: null },
};
const footBase = () => snd.waves.footage?.start ?? 0;
const music = () => S.audio?.music || null;
function startFootageSound(t) {
  if (!snd.waves.footage || !snd.footOn) return;
  snd.footage.currentTime = footBase() + footT(t);
  snd.footage.volume = Math.min(1, S.audio?.footage_gain ?? 1);
  speedTick(t);
  if (!inFreeze(t)) snd.footage.play().catch(() => {}); // (silent while the frame is frozen)
}
function startSound(t) {
  startFootageSound(t);
  const m = music();
  clearTimeout(snd.musicTimer);
  if (m && snd.music.src) {
    // start_at: where in the song the scene's 0:00 is. Negative: the song comes in that many seconds into the scene
    const at = m.start_at + t;
    snd.music.volume = Math.min(1, m.gain ?? 0.8);
    snd.music.currentTime = Math.max(0, at);
    if (at >= 0) snd.music.play().catch(() => {});
    else snd.musicTimer = setTimeout(() => playing && snd.music.play().catch(() => {}), -at * 1000);
  }
}
function stopSound() {
  clearTimeout(snd.musicTimer);
  snd.footage.pause();
  snd.music.pause();
}
function soundClock() {
  if (freezeList().length || S.retime) return musicClock(); // footage clocks stop during freezes (and change speed with Speed): the system clock (or the song) leads
  if (snd.waves.footage && snd.footOn && !snd.footage.paused) return snd.footage.currentTime - footBase();
  const m = music();
  if (m && !snd.music.paused && snd.music.currentTime < snd.music.duration - 0.05)
    return snd.music.currentTime - m.start_at;
  if (video && !vid.paused) return vid.currentTime - video.start;
  return null;
}
function musicClock() {
  const m = music();
  return m && !snd.music.paused && snd.music.currentTime < snd.music.duration - 0.05 ? snd.music.currentTime - m.start_at : null;
}
// Speed (27): the footage and its sound play at the section's speed (the sound keeps its pitch, like the export)
let lastRate = 1;
function speedTick(t) {
  const r = S.retime ? clamp(speedAtFoot(footT(t)), 0.0625, 16) : 1;
  if (Math.abs(r - lastRate) < 0.01 && vid.playbackRate === r) return;
  lastRate = r;
  for (const m of [vid, snd.footage]) {
    m.preservesPitch = true;
    try {
      m.playbackRate = r;
    } catch {
      /* (a rate the browser won't play: it stays as it was, the picture is still re-synced) */
    }
  }
}
// entering / leaving a freeze frame while playing: hold the picture and the footage's sound, then carry on
let wasFrozen = false;
function freezeTick(t) {
  const fz = !!inFreeze(t);
  if (fz === wasFrozen) return;
  wasFrozen = fz;
  if (fz) {
    vid.pause();
    snd.footage.pause();
    syncVideo(t, true);
  } else {
    syncVideo(t, true);
    if (video) vid.play().catch(() => {});
    startFootageSound(t);
  }
}
let soundAsk = 0;
async function loadSound() {
  const ask = ++soundAsk;
  const r = await post("/api/scene", { action: "waveform", scene: S });
  if (r.error || ask !== soundAsk) return; // (asked again since, e.g. two quick undos: only the newest answer counts)
  snd.waves = r;
  if (r.footage && !snd.footage.src) snd.footage.src = fileUrl(r.footage.file);
  const m = music();
  if ((m?.src || null) !== snd.musicSrc) {
    snd.musicSrc = m?.src || null;
    if (m) snd.music.src = fileUrl(`grabs/${GRAB}/${m.src}`);
    else snd.music.removeAttribute("src");
  }
  $("a-foot").hidden = !r.footage;
  $("a-music").innerHTML = m ? esc(m.name.slice(0, 16)) : `${ICON.plus}`;
  $("a-hint").hidden = !!m;
  $("a-music").title = m
    ? `${songWhere(m)}. Click to replace it; drag its waveform to line it up.`
    : "Add a song to time your animation to (exports stay silent)";
  $("a-unmusic").hidden = !m;
  drawWave();
}
const songWhere = (m) => (m.start_at < 0 ? `Song comes in at ${fmtTime(-m.start_at)}` : `Song plays from ${fmtTime(m.start_at)} into it`);
const fmtTime = (s) => `${Math.floor(s / 60)}:${(s % 60).toFixed(1).padStart(4, "0")}`;
function drawWave() {
  const c = $("wave");
  const w = laneWidth(),
    h = 30,
    k = dpr();
  c.style.width = w + "px";
  c.width = Math.round(w * k);
  c.height = h * k;
  const g = c.getContext("2d");
  g.scale(k, k);
  const bars = (wave, from, colour) => {
    // `from`: where in the sound the scene starts (seconds)
    if (!wave) return;
    g.fillStyle = colour;
    for (let x = 0; x < w; x += 2) {
      const i = Math.floor((from + tl.t0 + (x / w) * tl.span) * wave.rate);
      const v = wave.peaks[i] || 0;
      g.fillRect(x, h / 2 - (v * h) / 2, 1.5, Math.max(1, v * h));
    }
  };
  if (snd.waves.footage) {
    // the footage's sound in footage time: silent (no bars) during freeze frames
    const wv = snd.waves.footage;
    g.fillStyle = "rgba(139,147,165,0.75)";
    for (let x = 0; x < w; x += 2) {
      const ts = tl.t0 + (x / w) * tl.span;
      if (inFreeze(ts)) continue;
      const v = wv.peaks[Math.floor(footT(ts) * wv.rate)] || 0;
      g.fillRect(x, h / 2 - (v * h) / 2, 1.5, Math.max(1, v * h));
    }
  }
  $("a-hint").hidden = !!music() || freezeList().length > 0; // (the "drop a song" hint would sit on the freezes)
  for (const f of freezeList()) {
    const x0 = laneX(f.at), x1 = laneX(f.at + f.dur);
    if (x1 < 0 || x0 > w) continue;
    const on = selFreeze !== null && Math.abs(selFreeze - f.at) < 1e-6;
    g.fillStyle = on ? "rgba(110,180,255,0.45)" : "rgba(110,180,255,0.25)";
    g.fillRect(x0, 1, x1 - x0, h - 2);
    g.fillStyle = "#9ccbff";
    g.fillRect(x1 - 3, 1, 3, h - 2); // the handle: drag to change the length
    g.font = "11px system-ui";
    g.fillStyle = "#e6f2ff";
    if (x1 - x0 > 40) g.fillText(`❄ ${f.dur.toFixed(1)}s`, x0 + 5, h / 2 + 4);
  }
  const m = music();
  if (m && snd.waves.music) bars(snd.waves.music, m.start_at, "rgba(62,207,142,0.7)");
}
// ---- Freeze frames (F): the footage holds on a frame for a while (for a callout), then carries on.
// every time in the scene that follows the footage: layer times and camera-move keyframes
function mapSceneTimes(fn) {
  S.layers.forEach((L) => mapTimes(L, fn));
  for (const ks of Object.values(S.cam_fx || {})) for (const k of ks) k[0] = snap(fn(k[0]));
}
function addFreeze(at = T, dur = 2) {
  if (!hasFootage()) return toast("Freeze frames hold the footage: this scene has none. (Make a long pause with keyframes instead.)");
  at = snap(at);
  if (inFreeze(at) || freezeList().some((f) => at > f.at - 1e-6 && at < f.at + f.dur)) return toast("This frame is already frozen.");
  if (at >= S.duration - 1 / fps()) return toast("Move the playhead into the footage first.");
  edit(() => {
    mapSceneTimes((v) => (v >= at - 1e-6 ? v + dur : v)); // what comes after waits for the footage
    S.freezes = [...freezeList(), { at, dur }].sort((a, b) => a.at - b.at);
    S.duration = +(S.duration + dur).toFixed(4);
    selFreeze = at;
  });
  renderTimeline();
  toast(`❄ Freeze frame: ${dur.toFixed(1)} s held here. Draw your callout on it; drag its right edge on the sound row to change the length.`, 6000);
}
function setFreezeDur(at, dur) {
  const f = freezeList().find((x) => Math.abs(x.at - at) < 1e-6);
  if (!f) return;
  dur = Math.max(1 / fps(), snap(dur));
  const next = freezeList().find((x) => x.at > f.at);
  if (next) dur = Math.min(dur, next.at - f.at); // (never into the next one)
  const d = dur - f.dur, end = f.at + f.dur, newEnd = f.at + dur;
  mapSceneTimes((v) => (v >= end - 1e-6 ? v + d : v > newEnd ? newEnd : v));
  freezeList().forEach((x) => x.at > f.at && (x.at = snap(x.at + d)));
  f.dur = dur;
  S.duration = +(S.duration + d).toFixed(4);
}
function deleteFreeze(at) {
  const f = freezeList().find((x) => Math.abs(x.at - at) < 1e-6);
  if (!f) return;
  edit(() => {
    const end = f.at + f.dur;
    mapSceneTimes((v) => (v >= end - 1e-6 ? v - f.dur : v > f.at ? f.at : v));
    S.freezes = freezeList().filter((x) => x !== f).map((x) => (x.at > f.at ? { ...x, at: snap(x.at - f.dur) } : x));
    if (!S.freezes.length) delete S.freezes;
    S.duration = +(S.duration - f.dur).toFixed(4);
    selFreeze = null;
  });
  seek(Math.min(T, maxT()));
  renderTimeline();
  toast("Freeze frame removed (Ctrl+Z to undo).");
}
const laneT = (clientX) => tl.t0 + ((clientX - $("wave").getBoundingClientRect().left) / laneWidth()) * tl.span;
// freezes on the sound row: drag the right edge to change the length, click to select (Delete removes it)
$("wave").addEventListener("pointerdown", (e) => {
  const t = laneT(e.clientX), x = e.clientX - $("wave").getBoundingClientRect().left;
  const f = freezeList().find((q) => t >= q.at - 1e-6 && x <= laneX(q.at + q.dur) + 6);
  if (!f || t < f.at) return;
  e.stopImmediatePropagation();
  stop();
  selFreeze = f.at;
  if (Math.abs(x - laneX(f.at + f.dur)) > 7) return (seek(Math.max(T, 0)), drawWave());
  const at = f.at, d0 = f.dur, x0 = e.clientX;
  checkpoint();
  const orig = JSON.stringify(S);
  whileDragging(
    (ev) => {
      const keep = JSON.parse(orig);
      S.layers = keep.layers;
      if (keep.cam_fx) S.cam_fx = keep.cam_fx;
      S.freezes = keep.freezes;
      S.duration = keep.duration;
      setFreezeDur(at, d0 + ((ev.clientX - x0) / laneWidth()) * tl.span);
      dirty = true;
      drawWave();
      $("status").textContent = `❄ Freeze: ${freezeList().find((q) => q.at === at).dur.toFixed(2)} s`;
    },
    () => (dropEmptyCheckpoint(), refreshAll()),
  );
}, true);
// drag the song's waveform: right = the song starts later in the scene (so an earlier part of it plays at 0)
$("wave").addEventListener("pointerdown", (e) => {
  const m = music();
  if (!m) return;
  stop();
  const x0 = e.clientX,
    s0 = m.start_at;
  // with the song selected together with layers (box-select / Ctrl+click), they all move in time together
  const group = selAudio ? selectedLayers() : [];
  const orig = new Map(group.map((L) => [L.id, JSON.stringify(L)]));
  const earliest = group.length ? Math.min(...group.map(startOf)) : 0;
  checkpoint();
  whileDragging(
    (ev) => {
      let d = ((ev.clientX - x0) / laneWidth()) * tl.span; // + = later in the scene
      if (group.length) d = snap(Math.max(-earliest, d)); // whole frames, like the layers
      m.start_at = +Math.max(-600, s0 - d).toFixed(3);
      for (const [id, o] of orig) Object.assign(layer(id), JSON.parse(o));
      group.forEach((L) => shiftTime(L, d));
      dirty = true;
      drawWave();
      if (group.length) renderTimeline();
      $("status").textContent = songWhere(m);
    },
    () => {
      dropEmptyCheckpoint();
      refreshAll();
    },
  );
});
$("a-foot").onclick = () => {
  snd.footOn = !snd.footOn;
  $("a-foot").textContent = snd.footOn ? "🔊" : "🔇";
  if (!snd.footOn) snd.footage.pause();
  else if (playing) startSound(T);
};
$("a-music").onclick = () => $("f-music").click();
$("a-unmusic").onclick = () => {
  edit(() => (S.audio.music = null));
  loadSound();
};
$("f-music").onchange = () => {
  const f = $("f-music").files[0];
  $("f-music").value = "";
  if (f) uploadMusic(f);
};
// drop a song / sound file onto the timeline
for (const ev of ["dragover", "drop"])
  $("timeline").addEventListener(ev, (e) => {
    const f = e.dataTransfer?.files?.[0];
    if (!e.dataTransfer?.types?.includes("Files")) return;
    e.preventDefault();
    $("tl-audio").classList.toggle("dropping", ev === "dragover");
    if (ev !== "drop" || !f) return;
    const fs = [...e.dataTransfer.files];
    if (fs.some(isMedia)) {
      $("tl-audio").classList.remove("dropping");
      return addMediaFiles(fs, { time: e.clientX > lanesLeft() ? xToTime(e.clientX) : T });
    }
    uploadMusic(f);
  });
$("timeline").addEventListener("dragleave", () => $("tl-audio").classList.remove("dropping"));
function uploadMusic(f) {
  $("tl-audio").classList.remove("dropping");
  if (!/^audio\//.test(f.type) && !/\.(mp3|wav|m4a|aac|flac|ogg|opus)$/i.test(f.name)) return toast("That isn't a sound file.");
  const x = new XMLHttpRequest();
  x.open(
    "POST",
    `/api/upload_music?folder=${encodeURIComponent(FOLDER)}&grab=${encodeURIComponent(GRAB)}&name=${encodeURIComponent(f.name)}`,
  );
  x.upload.onprogress = (e) => toast(`Adding ${esc(f.name)}… ${Math.round((e.loaded / e.total) * 100)}%`, 0);
  x.onload = () => {
    const r = JSON.parse(x.responseText || "{}");
    if (r.error) return toast("⚠ " + esc(r.error));
    toast("Song added. Drag its green waveform to line it up.");
    edit(() => (S.audio.music = { src: r.src, name: f.name.replace(/\.\w+$/, ""), start_at: 0, gain: 0.8 }));
    loadSound();
  };
  x.onerror = () => toast("⚠ Couldn't add the song.");
  x.send(f);
};

let playFrom = 0,
  playT0 = 0;
// each play() gets its own number: a stop and play in the same frame (Record motion does that) used to leave the
// old frame loop running next to the new one, drawing every frame twice (or more, once per quick restart)
let playRun = 0;
function play() {
  if (playing) return stop();
  playing = true;
  const run = ++playRun;
  $("b-play").innerHTML = ICON.pause;
  if (T >= S.duration - 1e-6) T = 0;
  const w0 = workNow(); // (a work area: play just that)
  if (w0 && (T < w0[0] - 1e-6 || T >= w0[1] - 1e-6)) T = w0[0];
  playFrom = T;
  playT0 = performance.now();
  startSound(T);
  wasFrozen = !!inFreeze(T);
  if (video) {
    syncVideo(T, true);
    if (!wasFrozen) vid.play().catch(() => {});
  }
  const tick = (now) => {
    if (!playing || run !== playRun) return;
    // the clock: the playing sound if there is one (so pictures stay in sync with what you hear), else the system clock
    // The sound's clock is trusted only once it has settled on where we started (right after play / a skip it can
    // still report the old position for a moment, which used to yank the video back and forth).
    const sys = playFrom + (now - playT0) / 1000;
    const m = now - playT0 > 200 && !snd.footage.seeking && !snd.music.seeking ? soundClock() : null;
    let t = m !== null && Math.abs(m - sys) < 0.35 ? m : sys;
    if (t === m) (playFrom = m), (playT0 = now); // keep the system clock lined up with the sound
    const wk = workNow(), end = wk ? Math.min(wk[1], S.duration) : S.duration, back = wk ? wk[0] : 0;
    if (t > end) {
      if (!wk && !$("o-loop").checked) return stop(S.duration);
      playFrom = back; // (the work area always loops)
      playT0 = now;
      t = back;
      startSound(back);
      syncVideo(back, true);
      wasFrozen = !inFreeze(back);
      freezeTick(back);
    }
    T = t;
    freezeTick(T);
    speedTick(T);
    if (!wasFrozen) syncVideo(T);
    if (T > tl.t0 + tl.span || T < tl.t0) panTimeline(T - tl.t0 - tl.span * 0.1); // keep the playhead in view
    preload(Math.round(footT(T) * fps()));
    playTick = true;
    try {
      draw();
    } finally {
      playTick = false;
    }
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}
function stop(at) {
  if (!playing) return;
  playing = false;
  stopSound();
  vid.pause();
  $("b-play").innerHTML = ICON.play;
  seek(at ?? T);
}
const stepF = (n) => {
  stop();
  seek(T + n / fps());
};
