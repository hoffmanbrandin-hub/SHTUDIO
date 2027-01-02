// Shtudio Sounds: search your sound library, preview with a waveform, tag + favourite, drag out, Freesound.
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
// never throws: a stopped app comes back as { error } like any other failure
async function post(body) {
  let r;
  try {
    r = await fetch("/api/action", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  } catch {
    return { error: "Shtudio Sounds isn't answering. Is its black window still open? (Start it again with start-shtudio.bat.)" };
  }
  try {
    return await r.json();
  } catch {
    return { error: `Shtudio Sounds answered ${r.status} without details.` };
  }
}
// app stopped or restarting: one message that stays up, and the side bar checks back every few seconds
let away = false;
async function getJSON(url, fallback, signal) {
  try {
    const r = await fetch(url, { signal });
    const d = await r.json();
    if (away) (away = false), toast("Connected again.", 1500), setTimeout(() => (url === "/api/overview" ? search() : overview().then(search)));
    return d;
  } catch (e) {
    if (e?.name === "AbortError") return fallback;
    if (!away) (away = true), toast("⚠ Shtudio Sounds isn't answering. Is its black window still open? (Trying again…)", 0), overview();
    return fallback;
  }
}
addEventListener("unhandledrejection", (e) => toast("⚠ Something went wrong: " + esc(e.reason?.message || e.reason), 6000));
const fmt = (s) => (s < 10 ? s.toFixed(1) + " s" : s < 60 ? Math.round(s) + " s" : `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`);
let toastT;
function toast(msg, ms = 2600) {
  $("toast").innerHTML = msg;
  $("toast").hidden = false;
  clearTimeout(toastT);
  if (ms) toastT = setTimeout(() => ($("toast").hidden = true), ms);
}

const st = { view: "all", pack: null, tag: null, sounds: [], sel: -1, over: null, wave: null };
const audio = new Audio();
audio.volume = +(localStorage.getItem("vg-snd-vol") ?? 0.8);
$("vol").value = audio.volume;

// ---------------------------------------------------------------- side bar + list
let pollT; // (one timer: overview() is called from many places, and each call used to start its own poll)
async function overview() {
  clearTimeout(pollT);
  const o = await getJSON("/api/overview", null);
  if (!o) {
    if (away) pollT = setTimeout(overview, 3000);
    return st.over;
  }
  st.over = o;
  $("n-all").textContent = o.total;
  $("n-fav").textContent = o.favs || "";
  const item = (kind, name, n) => `<button type="button" data-${kind}="${esc(name)}" class="${st[kind] === name ? "on" : ""}">${esc(name)} <span>${n}</span></button>`;
  $("packs").innerHTML = Object.entries(o.packs).map(([k, n]) => item("pack", k, n)).join("") || `<p class="hint">None yet</p>`;
  $("tags").innerHTML = Object.entries(o.tags).map(([k, n]) => item("tag", k, n)).join("") || `<p class="hint">Tag a sound to see it here</p>`;
  $("taglist").innerHTML = Object.keys(o.tags).map((t) => `<option value="${esc(t)}">`).join("");
  $("folders").innerHTML = o.folders
    .map((f, i) => `<div title="${esc(f)}">${esc(f)}${i ? `<button type="button" data-unfolder="${esc(f)}" title="Stop searching this folder (files stay)">✕</button>` : "<i>sounds you drop go here</i>"}</div>`)
    .join("");
  if (!o.ffmpeg) $("scan-note").innerHTML = "⚠ <b>ffmpeg isn't installed</b>, so sounds can't be read (no length or waveform). PowerShell: <code>winget install ffmpeg</code>, then restart this app.";
  const sc = o.scanning;
  if (o.ffmpeg) $("scan-note").textContent = sc.running ? `Reading new sounds… ${sc.done} / ${sc.total || "?"}` : "";
  clearTimeout(pollT);
  if (sc.running) pollT = setTimeout(() => overview().then((n) => n && !n.scanning.running && search()), 1200);
  return o;
}

function wavePath(pk) {
  // a mirrored outline: 110 × 24
  if (!pk?.length) return "";
  const w = 110 / pk.length;
  let top = "M0,12",
    bot = "";
  pk.forEach((v, i) => {
    const h = Math.max(0.6, v * 11);
    top += `L${(i * w).toFixed(1)},${(12 - h).toFixed(1)}L${((i + 1) * w).toFixed(1)},${(12 - h).toFixed(1)}`;
    bot = `L${((i + 1) * w).toFixed(1)},${(12 + h).toFixed(1)}L${(i * w).toFixed(1)},${(12 + h).toFixed(1)}` + bot;
  });
  return top + "L110,12" + bot + "Z";
}

let searchSeq = 0;
async function search() {
  if (st.view === "free") return;
  const my = ++searchSeq;
  const p = new URLSearchParams({ q: $("q").value, sort: $("sort").value, max: $("len").value, fav: st.view === "fav" ? "1" : "" });
  if (st.pack) p.set("pack", st.pack);
  if (st.tag) p.set("tag", st.tag);
  const r = await getJSON("/api/search?" + p, null);
  if (!r || my !== searchSeq) return; // a newer search (typing) already went out
  const selKey = st.sounds[st.sel]?.key;
  st.sounds = r.sounds;
  st.sel = st.sounds.findIndex((s) => s.key === selKey);
  if (st.sel < 0) $("player").hidden = true; // (its sound isn't in this list: its buttons would do nothing)
  $("count").textContent = r.count > r.sounds.length ? `${r.sounds.length} of ${r.count}` : `${r.count} sound${r.count === 1 ? "" : "s"}`;
  const f = [st.pack && `pack “${esc(st.pack)}”`, st.tag && `tag “${esc(st.tag)}”`].filter(Boolean);
  $("filter").hidden = !f.length;
  $("filter").innerHTML = f.length ? `Showing ${f.join(" + ")} · <button type="button" class="link" id="clearf">show all</button>` : "";
  paintList();
}

function paintList() {
  const o = st.over;
  if (!st.sounds.length) {
    $("list").innerHTML = `<div class="empty">${
      !o?.total
        ? `No sounds yet. Drop sound files or a .zip pack on this window, or <b>+ Add a folder…</b> (a Splice or downloads folder) on the left, or find free ones in <b>Freesound</b>.${o?.scanning?.running ? "<br>Reading your folders…" : ""}`
        : "Nothing matches."
    }</div>`;
    return;
  }
  $("list").innerHTML = st.sounds
    .map(
      (s, i) => `<div class="row${i === st.sel ? " sel" : ""}${audio.dataset.key === s.key && !audio.paused ? " playing" : ""}" data-i="${i}" draggable="true">
      <span class="pl">${audio.dataset.key === s.key && !audio.paused ? "■" : "▶"}</span>
      <svg viewBox="0 0 110 24" preserveAspectRatio="none"><path d="${wavePath(s.peaks)}"/></svg>
      <span class="nm" title="${esc(s.name)}.${s.ext}">${esc(s.name)}${st.pack ? "" : `<small>${esc(s.pack)}</small>`}${s.info ? ` <span class="lic ${licClass(s.info.license_short)}">${esc(s.info.license_short)}</span>` : ""}</span>
      <span class="tg">${s.tags.map((t) => `<span>${esc(t)}</span>`).join("")}</span>
      <span class="du">${fmt(s.dur)}</span>
      <button type="button" class="st${s.fav ? " on" : ""}" data-fav="${i}" title="Favourite (F)">${s.fav ? "★" : "☆"}</button>
    </div>`,
    )
    .join("");
}
const licClass = (l) => (l === "CC0" ? "cc0" : l === "CC BY" ? "ccby" : /NC/.test(l || "") ? "nc" : "");

// ---------------------------------------------------------------- picking + playing
async function pick(i, play = true) {
  if (i < 0 || i >= st.sounds.length) return;
  st.sel = i;
  const s = st.sounds[i];
  document.querySelectorAll(".row.sel").forEach((r) => r.classList.remove("sel"));
  const row = document.querySelector(`.row[data-i="${i}"]`);
  row?.classList.add("sel");
  row?.scrollIntoView({ block: "nearest" });
  showPlayer(s);
  if (play) playFrom(s, 0);
  // the big waveform: asked for once the arrowing stops (each one can start an ffmpeg), the one before called off
  clearTimeout(waveT);
  waveAbort?.abort();
  waveT = setTimeout(async () => {
    const ac = (waveAbort = new AbortController());
    const w = await getJSON("/api/wave?key=" + encodeURIComponent(s.key), null, ac.signal);
    if (w && !w.error && st.sounds[st.sel]?.key === s.key) (st.wave = w), drawWave();
  }, 150);
}
let waveT, waveAbort;
function showPlayer(s) {
  $("player").hidden = false;
  $("p-name").textContent = s.name;
  $("p-meta").textContent = `${s.pack} · ${s.ext.toUpperCase()} · ${fmt(s.dur)}${s.info ? ` · ${s.info.license_short} by ${s.info.author}` : ""}`;
  $("p-fav").textContent = s.fav ? "★" : "☆";
  $("p-fav").classList.toggle("on", s.fav);
  $("p-credit").hidden = !s.info || s.info.license_short === "CC0";
  paintTags(s);
  if (audio.dataset.key !== s.key) st.wave = null;
  drawWave();
}
function paintTags(s) {
  $("p-tags").innerHTML = s.tags.map((t) => `<span>${esc(t)}<button type="button" data-untag="${esc(t)}" title="Remove">×</button></span>`).join("");
}
function playFrom(s, t) {
  if (audio.dataset.key !== s.key) {
    audio.src = "/audio?key=" + encodeURIComponent(s.key);
    audio.dataset.key = s.key;
  }
  audio.currentTime = t;
  audio.play().catch(() => {});
}
function toggle() {
  const s = st.sounds[st.sel];
  if (!s) return;
  if (audio.dataset.key === s.key && !audio.paused) audio.pause();
  else playFrom(s, audio.dataset.key === s.key && audio.currentTime < audio.duration - 0.05 ? audio.currentTime : 0);
}
["play", "pause", "ended"].forEach((e) =>
  audio.addEventListener(e, () => {
    $("p-play").textContent = audio.paused ? "▶" : "■";
    document.querySelectorAll(".row").forEach((r) => {
      const on = !audio.paused && st.sounds[+r.dataset.i]?.key === audio.dataset.key;
      r.classList.toggle("playing", on);
      r.querySelector(".pl").textContent = on ? "■" : "▶";
    });
    if (!audio.paused) startTick();
    else drawWave();
  }),
);
// one animation loop for the playhead: "play" fires again for every row arrowed onto, and each used to start
// another loop that kept going (30 rows: 30 loops drawing the same waveform)
let ticking = false;
function startTick() {
  if (!ticking) (ticking = true), requestAnimationFrame(tick);
}
function tick() {
  drawWave();
  if (!audio.paused) requestAnimationFrame(tick);
  else ticking = false;
}
function drawWave() {
  const c = $("wave"),
    dpr = devicePixelRatio || 1;
  const W = c.clientWidth,
    H = c.clientHeight;
  if (!W) return;
  if (c.width !== W * dpr) (c.width = W * dpr), (c.height = H * dpr);
  const g = c.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, W, H);
  const s = st.sounds[st.sel];
  const pk = st.wave?.peaks || s?.peaks || [];
  if (!pk.length) return;
  const dur = s?.dur || pk.length / (st.wave?.rate || 1);
  const at = audio.dataset.key === s?.key ? audio.currentTime / (audio.duration || dur) : 0;
  const n = Math.min(pk.length, Math.floor(W / 2));
  for (let x = 0; x < n; x++) {
    const a = Math.floor((x * pk.length) / n),
      b = Math.max(a + 1, Math.floor(((x + 1) * pk.length) / n));
    let v = 0;
    for (let k = a; k < b; k++) v = Math.max(v, pk[k]);
    const h = Math.max(1, v * (H / 2 - 2));
    g.fillStyle = x / n < at ? "#5eead4" : "#5eead466";
    g.fillRect((x * W) / n, H / 2 - h, Math.max(1, W / n - 1), h * 2);
  }
  if (at > 0) (g.fillStyle = "#fff"), g.fillRect(at * W, 0, 1, H);
}
$("wave").addEventListener("pointerdown", (e) => {
  const s = st.sounds[st.sel];
  if (!s) return;
  const r = $("wave").getBoundingClientRect();
  playFrom(s, Math.max(0, ((e.clientX - r.left) / r.width) * (audio.dataset.key === s.key && audio.duration ? audio.duration : s.dur)));
});
addEventListener("resize", drawWave);

// ---------------------------------------------------------------- favourites + tags
async function setFav(i, on) {
  const s = st.sounds[i];
  if (!s) return;
  s.fav = on;
  const r = await post({ action: "fav", key: s.key, on });
  if (r.error) (s.fav = !on), toast("⚠ " + esc(r.error), 5000);
  if (i === st.sel) showPlayer(s);
  if (st.view === "fav" && !on) search();
  else paintList();
  overview();
}
async function setTags(s, change) {
  const r = await post({ action: "tags", key: s.key, ...change });
  if (r.error) return toast("⚠ " + esc(r.error), 5000);
  s.tags = r.tags;
  paintTags(s);
  paintList();
  overview();
}
$("p-tagin").addEventListener("keydown", (e) => {
  const s = st.sounds[st.sel];
  if (e.key === "Enter" && s && e.target.value.trim()) {
    setTags(s, { add: e.target.value.split(",") });
    e.target.value = "";
  }
  if (e.key === "Escape") e.target.blur();
  e.stopPropagation();
});

// ---------------------------------------------------------------- clicks
document.addEventListener("click", async (e) => {
  const t = e.target;
  const v = t.closest("[data-view]");
  if (v) return setView(v.dataset.view);
  const pk = t.closest("[data-pack]"),
    tg = t.closest("[data-tag]");
  if (pk || tg) {
    const kind = pk ? "pack" : "tag",
      val = (pk || tg).dataset[kind];
    st[kind] = st[kind] === val ? null : val;
    if (st.view === "free") setView("all");
    overview();
    return search();
  }
  if (t.id === "clearf") return (st.pack = st.tag = null), overview(), search();
  if (t.closest("[data-fav]")) {
    const i = +t.closest("[data-fav]").dataset.fav;
    return setFav(i, !st.sounds[i].fav);
  }
  const row = t.closest(".row");
  if (row) {
    const i = +row.dataset.i;
    return i === st.sel && audio.dataset.key === st.sounds[i].key ? toggle() : pick(i);
  }
  if (t.closest("[data-untag]")) {
    const s = st.sounds[st.sel];
    return setTags(s, { remove: [t.closest("[data-untag]").dataset.untag] });
  }
  if (t.closest("[data-unfolder]")) {
    await post({ action: "remove_folder", path: t.closest("[data-unfolder]").dataset.unfolder });
    return overview().then(search);
  }
});
$("p-play").onclick = toggle;
$("p-fav").onclick = () => setFav(st.sel, !st.sounds[st.sel]?.fav);
$("p-reveal").onclick = reveal;
$("p-credit").onclick = async () => {
  const r = await post({ action: "credits", keys: [st.sounds[st.sel].key] });
  copy(r.lines.join("\n"), "Credit copied: paste it in the video description.");
};
$("vol").oninput = (e) => localStorage.setItem("vg-snd-vol", (audio.volume = +e.target.value));
async function reveal() {
  const s = st.sounds[st.sel];
  if (!s) return;
  const r = await post({ action: "reveal", key: s.key });
  toast(r.error ? "⚠ " + esc(r.error) : "Opened its folder: drag it from there into CapCut.");
}
function copy(text, msg) {
  navigator.clipboard.writeText(text).then(
    () => toast(msg),
    () => dialog("Copy this", `<textarea readonly>${esc(text)}</textarea>`),
  );
}
async function addFolder(path) {
  const r = await post({ action: "add_folder", path });
  if (r.error) return toast("⚠ " + esc(r.error), 6000), false;
  toast("Reading the folder's sounds…");
  overview();
}
$("add-folder").onclick = () => {
  const desk = window.shtudioDesktop;
  dialog(
    "Add a folder",
    `<p>Pick a folder, or paste its path (in Explorer: click the address bar, Ctrl+C). Every sound in it and its sub-folders becomes searchable; nothing is moved or changed.</p><input type="text" id="dlg-path" placeholder="C:\\Users\\you\\Documents\\Splice\\Samples" spellcheck="false">`,
    () => addFolder($("dlg-path").value),
    "Add folder",
  );
  if (!desk?.pickFolder) return;
  const b = document.createElement("button"); // (the app: pick it in the normal Windows window)
  b.type = "button";
  b.id = "dlg-browse";
  b.textContent = "Browse…";
  b.onclick = async () => {
    const p = await desk.pickFolder("sounds");
    if (p) $("dlg-path").value = p;
    $("dlg-path").focus();
  };
  $("dlg-path").after(b);
};

// ---------------------------------------------------------------- dialog
function dialog(title, html, onOk, okLabel = "OK") {
  $("dlg-title").textContent = title;
  $("dlg-body").innerHTML = html;
  $("dlg-ok").hidden = !onOk;
  $("dlg-ok").textContent = okLabel;
  $("dlg-cancel").textContent = onOk ? "Cancel" : "Close";
  $("dlg-ok").onclick = async () => {
    if ((await onOk()) !== false) $("dlg").close();
  };
  $("dlg-cancel").onclick = () => $("dlg").close();
  $("dlg").showModal();
  const field = $("dlg-body").querySelector("input");
  field?.focus();
  if (onOk && field) field.onkeydown = (e) => e.key === "Enter" && $("dlg-ok").click(); // (Enter = OK)
}

// ---------------------------------------------------------------- keys
document.addEventListener("keydown", (e) => {
  if ($("dlg").open) return;
  const inField = e.target.matches("input, textarea, select");
  if (e.key === "/" && !inField) return e.preventDefault(), $("q").focus();
  if (st.view === "free") return;
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    if (e.target.id !== "q" && inField) return;
    e.preventDefault();
    return pick(Math.max(0, Math.min(st.sounds.length - 1, st.sel + (e.key === "ArrowDown" ? 1 : -1))));
  }
  if (e.key === "Enter" && e.target.id === "q") return e.preventDefault(), st.sel < 0 ? pick(0) : toggle();
  if (inField || e.ctrlKey || e.metaKey || e.altKey) {
    if (e.key === "e" && (e.ctrlKey || e.metaKey) && !inField) e.preventDefault(), reveal();
    return; // (Ctrl+F is the browser's find, not "favourite")
  }
  if (e.key === " ") return e.preventDefault(), toggle();
  if (e.key === "f" || e.key === "F") return setFav(st.sel, !st.sounds[st.sel]?.fav);
  if (e.key === "t" || e.key === "T") return e.preventDefault(), $("p-tagin").focus();
});
let qT;
$("q").addEventListener("input", () => {
  clearTimeout(qT);
  qT = setTimeout(search, 120);
});
$("len").onchange = $("sort").onchange = search;

// ---------------------------------------------------------------- drag out (to a folder / the desktop) + drop in
document.addEventListener("dragstart", (e) => {
  const row = e.target.closest?.(".row");
  if (!row) return;
  const s = st.sounds[+row.dataset.i];
  if (window.shtudioDesktop) return e.preventDefault(), shtudioDesktop.dragSound(s.key); // (the real file: CapCut takes it)
  const url = `${location.origin}/audio?key=${encodeURIComponent(s.key)}&dl=1`;
  e.dataTransfer.setData("DownloadURL", `audio/${s.ext === "mp3" ? "mpeg" : s.ext}:${s.name}.${s.ext}:${url}`);
  e.dataTransfer.setData("text/uri-list", url);
  e.dataTransfer.effectAllowed = "copy";
});
let dragIn = 0;
const filesDrag = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
addEventListener("dragenter", (e) => filesDrag(e) && (dragIn++, ($("drop").hidden = false)));
addEventListener("dragleave", (e) => filesDrag(e) && --dragIn <= 0 && ((dragIn = 0), ($("drop").hidden = true)));
addEventListener("dragover", (e) => filesDrag(e) && e.preventDefault());
addEventListener("drop", async (e) => {
  if (!filesDrag(e)) return;
  e.preventDefault();
  dragIn = 0;
  $("drop").hidden = true;
  let n = 0;
  for (const f of e.dataTransfer.files) {
    toast(`Adding ${esc(f.name)}…`, 0);
    let r;
    try {
      r = await (await fetch(`/api/upload?name=${encodeURIComponent(f.name)}`, { method: "POST", body: f })).json();
    } catch {
      r = { error: "the app didn't answer (is its black window still open?)" };
    }
    if (r.error) toast(`⚠ ${esc(f.name)}: ${esc(r.error)}`, 4000);
    else n += r.added;
  }
  if (n) toast(`Added ${n} sound${n === 1 ? "" : "s"}.`);
  await overview();
  search();
});

// ---------------------------------------------------------------- Freesound
const fs = { results: [], page: 1, q: "" };
function setView(v) {
  st.view = v;
  document.querySelectorAll("#views button").forEach((b) => b.classList.toggle("on", b.dataset.view === v));
  $("list").hidden = v === "free";
  $("free").hidden = v !== "free";
  $("bar").hidden = v === "free";
  $("filter").hidden = true;
  $("player").hidden = v === "free" || st.sel < 0; // (Freesound results have their own play buttons)
  if (v === "free") {
    const max = $("len").selectedOptions[0];
    $("fs-len").textContent = $("len").value ? `Only sounds ${max.text.toLowerCase()} (length filter in All sounds)` : "";
    $("fs-key").hidden = !!st.over?.freesound;
    $("fs-main").hidden = !st.over?.freesound;
    ($("fs-main").hidden ? $("fs-keyin") : $("fs-q")).focus();
  } else search();
}
$("fs-keysave").onclick = async () => {
  await post({ action: "settings", freesound_key: $("fs-keyin").value });
  await overview();
  setView("free");
};
$("fs-keyedit").onclick = () => (($("fs-key").hidden = false), ($("fs-main").hidden = true));
async function fsSearch(more = false) {
  fs.page = more ? fs.page + 1 : 1;
  fs.q = more ? fs.q : $("fs-q").value.trim();
  if (!fs.q) return;
  $("fs-go").disabled = true;
  const r = await post({ action: "freesound_search", q: fs.q, page: fs.page, max: +$("len").value || null });
  $("fs-go").disabled = false;
  if (r.error) return toast("⚠ " + esc(r.error), 5000);
  fs.results = more ? fs.results.concat(r.results) : r.results;
  $("fs-more").hidden = !r.more;
  paintFs(r.count);
}
function paintFs(count) {
  $("fs-list").innerHTML = fs.results.length
    ? fs.results
        .map(
          (r, i) => `<div class="fs"><button type="button" class="ib" data-fsplay="${i}">▶</button>
        <span class="nm">${esc(r.name)}<small>by ${esc(r.author)} · ${r.downloads} downloads</small></span>
        <span class="lic ${licClass(r.license_short)}" title="${esc(r.license)}">${esc(r.license_short)}</span>
        <span class="du">${fmt(r.dur)}</span>
        <button type="button" data-fssave="${i}" ${r.saved ? "disabled" : ""}>${r.saved ? "Saved" : "Save"}</button></div>`,
        )
        .join("")
    : `<div class="empty">No results${count === 0 ? " — try another word" : ""}.</div>`;
}
$("fs-go").onclick = () => fsSearch();
$("fs-more").onclick = () => fsSearch(true);
$("fs-q").addEventListener("keydown", (e) => e.key === "Enter" && fsSearch());
$("fs-list").addEventListener("click", async (e) => {
  const p = e.target.closest("[data-fsplay]"),
    sv = e.target.closest("[data-fssave]");
  if (p) {
    const r = fs.results[+p.dataset.fsplay];
    if (audio.dataset.key === "fs" + r.id && !audio.paused) return audio.pause();
    audio.src = r.preview;
    audio.dataset.key = "fs" + r.id;
    audio.play().catch(() => {});
  }
  if (sv) {
    const r = fs.results[+sv.dataset.fssave];
    if (/NC/.test(r.license_short) && !confirm("This sound is non-commercial (CC BY-NC): not allowed on a monetised channel. Save it anyway?")) return;
    sv.disabled = true;
    sv.textContent = "Saving…";
    const res = await post({ action: "freesound_save", result: r });
    if (res.error) return toast("⚠ " + esc(res.error)), (sv.disabled = false), (sv.textContent = "Save");
    r.saved = true;
    sv.textContent = "Saved";
    toast(`Saved to Sounds ▸ Freesound${res.sound.info.license_short === "CC BY" ? " (CC BY: it's in Credits)" : ""}.`);
    overview();
  }
});
$("fs-credits").onclick = async () => {
  const r = await post({ action: "credits" });
  dialog(
    "Credits for the video description",
    r.lines.length
      ? `<p class="hint">Freesound sounds you saved that need a credit (CC0 ones don't). Keep the lines for the sounds you used.</p><textarea readonly>Sounds from freesound.org:\n${esc(r.lines.join("\n"))}</textarea>`
      : `<p>No saved sounds need a credit.</p>`,
  );
};

// ---------------------------------------------------------------- start
// back to this window: show what another window of the app (or a scan) changed meanwhile
addEventListener("visibilitychange", () => !document.hidden && !away && overview().then(search));
overview().then(search);
window.soundsTest = { state: () => st, audio: () => audio };
