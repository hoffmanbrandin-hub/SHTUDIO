// Shtudio Scout: scan YouTube for what's working in a niche; outliers, patterns, and an idea list.
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
// never throws: a stopped app comes back as { error } like any other failure
async function post(body) {
  let r;
  try {
    r = await fetch("/api/action", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  } catch {
    return { error: "Shtudio Scout isn't answering. Is its black window still open? (Start it again with start-shtudio.bat.)" };
  }
  try {
    return await r.json();
  } catch {
    return { error: `Shtudio Scout answered ${r.status} without details.` };
  }
}
// app stopped or restarting: one message that stays up while refresh() checks back every few seconds
let away = false;
async function getJSON(url, fallback) {
  try {
    const r = await fetch(url);
    const d = await r.json();
    if (away) (away = false), toast("Connected again.", 1500);
    return d;
  } catch {
    if (!away) (away = true), toast("⚠ Shtudio Scout isn't answering. Is its black window still open? (Trying again…)", 0);
    return fallback;
  }
}
addEventListener("unhandledrejection", (e) => toast("⚠ Something went wrong: " + esc(e.reason?.message || e.reason), 6000));
const nice = (n) => (n == null ? "?" : n >= 1e6 ? (n / 1e6).toFixed(1) + "M" : n >= 1e4 ? Math.round(n / 1e3) + "K" : n >= 1e3 ? (n / 1e3).toFixed(1) + "K" : String(Math.round(n)));
const len = (s) => (s >= 3600 ? `${Math.floor(s / 3600)}:${String(Math.floor(s / 60) % 60).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}` : `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`);
const age = (d) => (d < 1 ? Math.round(d * 24) + "h" : d < 14 ? Math.round(d) + "d" : d < 60 ? Math.round(d / 7) + "w" : Math.round(d / 30) + "mo");
const xs = (x) => (x == null ? `<span class="x">?</span>` : `<span class="x ${x >= 10 ? "fire" : x >= 3 ? "hot" : ""}">${x >= 100 ? Math.round(x) : x.toFixed(x < 0.1 ? 2 : 1)}×</span>`);
let toastT;
function toast(m, ms = 3500) {
  $("toast").innerHTML = m;
  $("toast").hidden = false;
  clearTimeout(toastT);
  if (ms) toastT = setTimeout(() => ($("toast").hidden = true), ms);
}

const st = { state: null, scan: null, file: null, tab: "videos", kind: "", pkind: "" };

let pollT; // (one timer: Scan pressed again, or in a second window, used to start another poll each time)
async function refresh() {
  clearTimeout(pollT);
  const s = await getJSON("/api/state", null);
  if (!s) {
    if (away) pollT = setTimeout(refresh, 3000);
    return st.state;
  }
  st.state = s;
  $("query").value ||= s.settings.query;
  $("days").value = s.settings.days;
  $("pages").value = s.settings.pages;
  $("baselines").checked = s.settings.baselines;
  $("quota").textContent = `${s.quota.toLocaleString()} / ${s.quota_max.toLocaleString()} today`;
  $("n-ideas").textContent = s.ideas.length || "";
  $("setup").hidden = s.has_key;
  document.querySelectorAll(".tab").forEach((t) => (t.hidden = !s.has_key || t.id !== st.tab));
  $("history").innerHTML = s.scans.length
    ? s.scans.map((x) => `<option value="${esc(x.file)}">${esc(x.query)} · ${x.videos} videos · ${new Date(x.at).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}</option>`).join("")
    : `<option value="">No scans yet</option>`;
  const j = s.job;
  $("scan").disabled = j.running;
  $("job").textContent = j.running ? j.say : j.error ? "⚠ " + j.error : "";
  clearTimeout(pollT);
  if (j.running) pollT = setTimeout(refresh, 900);
  else if (j.file && j.file !== st.lastJobFile) {
    st.lastJobFile = j.file;
    await open(j.file);
    toast(j.say);
  } else if (!st.file && s.scans.length) await open(s.scans[0].file);
  if (st.tab === "ideas") paintIdeas();
  return s;
}

let openSeq = 0;
async function open(file) {
  const my = ++openSeq;
  const r = await post({ action: "load", file });
  if (my !== openSeq) return; // (another scan was picked meanwhile)
  if (r.error) return toast("⚠ " + esc(r.error));
  st.scan = r;
  st.file = file;
  $("history").value = file;
  paintVideos();
  if (st.tab === "patterns") loadPatterns();
}

// ---------------------------------------------------------------- videos
function shown() {
  if (!st.scan) return [];
  const q = $("find").value.trim().toLowerCase(),
    max = +$("size").value,
    sort = $("sort").value;
  let vs = st.scan.videos.filter(
    (v) =>
      (!st.kind || (st.kind === "long" ? v.secs >= 240 : v.secs < 240)) &&
      (!max || (v.subs != null && v.subs < max)) &&
      (!q || v.title.toLowerCase().includes(q) || v.channel.toLowerCase().includes(q)),
  );
  return vs.sort((a, b) => (sort === "age_days" ? a.age_days - b.age_days : (b[sort] ?? -1) - (a[sort] ?? -1)));
}
function paintVideos() {
  if (!st.scan) {
    $("vlist").innerHTML = `<div class="empty">Type your niche's words at the top (e.g. <b>deadlock</b>) and press <b>Scan</b>.</div>`;
    return;
  }
  const vs = shown();
  const ideas = new Set(st.state.ideas.map((i) => i.id));
  $("vcount").textContent = `${vs.length} of ${st.scan.videos.length} videos · “${st.scan.query}”, last ${st.scan.days} days`;
  const sort = $("sort").value;
  $("vlist").innerHTML =
    `<div class="v head"><span></span><span>Video</span><span class="n${sort === "views" ? " on" : ""}" data-sort="views">Views</span><span class="n${sort === "per_day" ? " on" : ""}" data-sort="per_day">Per day</span><span class="n${sort === "x_normal" ? " on" : ""}" data-sort="x_normal" title="Views compared with the channel's normal (median of its recent uploads)">× normal</span><span class="n${sort === "x_subs" ? " on" : ""}" data-sort="x_subs" title="Views compared with the channel's subscribers">× subs</span><span class="n">Length</span><span class="n${sort === "age_days" ? " on" : ""}" data-sort="age_days">Age</span><span></span></div>` +
    (vs
      .map(
        (v) => `<div class="v" data-id="${v.id}">
      <a href="https://youtu.be/${v.id}" target="_blank" rel="noopener"><img loading="lazy" src="${esc(v.thumb)}" alt=""></a>
      <div class="t"><a href="https://youtu.be/${v.id}" target="_blank" rel="noopener">${esc(v.title)}</a><small>${esc(v.channel)} · ${v.subs == null ? "hidden" : nice(v.subs)} subs · normal ${nice(v.normal)}${v.normal_est ? " (est.)" : ""}</small></div>
      <span class="n">${nice(v.views)}</span><span class="n">${nice(v.per_day)}</span>
      <span class="n">${xs(v.x_normal)}</span><span class="n">${xs(v.x_subs)}</span>
      <span class="n">${len(v.secs)}</span><span class="n hint">${age(v.age_days)}</span>
      <button type="button" class="star${ideas.has(v.id) ? " on" : ""}" data-idea="${v.id}" title="Add to Ideas">${ideas.has(v.id) ? "★" : "☆"}</button></div>`,
      )
      .join("") || `<div class="empty">Nothing matches these filters.</div>`);
}

// ---------------------------------------------------------------- patterns
let patSeq = 0;
async function loadPatterns() {
  if (!st.file) return ($("pbody").innerHTML = `<div class="empty">Scan first.</div>`);
  $("pbody").innerHTML = `<div class="empty">Working it out…</div>`;
  const my = ++patSeq;
  const p = await post({ action: "patterns", file: st.file, score: $("pscore").value, kind: st.pkind, tz: -new Date().getTimezoneOffset() });
  if (my !== patSeq) return; // (the score or kind was changed again before this answer came: the newer one wins)
  if (p.error) return toast("⚠ " + esc(p.error));
  if (p.note) return ($("pbody").innerHTML = `<div class="empty">${esc(p.note)}</div>`);
  const score = { x_normal: "× normal", x_subs: "× subs", per_day: "views/day" }[p.score];
  const fx = (x) => (p.score === "per_day" ? nice(x) : x == null ? "–" : x.toFixed(1) + "×");
  const liftCell = (r) => `<td><span class="bar ${r.lift >= 1.3 ? "up" : ""}" style="width:${Math.min(120, r.lift * 40)}px"></span> ${r.lift.toFixed(1)}×</td>`;
  const card = (title, sub, head, rows) =>
    `<div class="card"><h3>${title}</h3>${sub ? `<p class="hint">${sub}</p>` : ""}<table><tr class="hint">${head.map((h) => `<td>${h}</td>`).join("")}</tr>${rows.join("") || `<tr><td class="hint" colspan="9">Not enough to say yet.</td></tr>`}</table></div>`;
  const best = (rows, key) => rows.filter((r) => r[key] != null).sort((a, b) => b[key] - a[key])[0];
  const bl = best(p.lengths, "median_x"),
    bd = best(p.days.filter((d) => d.videos >= 3), "median_x");
  $("pbody").innerHTML =
    `<p class="hint">${p.n} videos; the <b>${p.top_n}</b> with the biggest ${score} are the "winners". Lift 2× = twice as common among winners as among the rest.${bl ? ` Best length: <b>${esc(bl.length)}</b>.` : ""}${bd ? ` Best upload day: <b>${bd.day}</b>.` : ""}</p><div class="cards">` +
    card("Title shapes", "What winning titles do more (or less) often.", ["", "winners", "rest", "lift"], p.shapes.map((r) => `<tr><td>${esc(r.shape)}</td><td>${r.top_pct}%</td><td>${r.rest_pct}%</td>${liftCell(r)}</tr>`)) +
    card("Title words", "Words in 3+ titles, most over-represented among winners first.", ["word", "winners", "rest", "lift"], p.words.slice(0, 15).map((r) => `<tr><td><b>${esc(r.word)}</b></td><td>${r.top}</td><td>${r.rest}</td>${liftCell(r)}</tr>`)) +
    card("Heroes in titles", `${st.state.heroes} hero names${st.state.heroes > 36 ? " from your Deadlock kit" : ""}. Heroes in 2+ titles, best median first.`, ["hero", "videos", `median ${score}`, "views/day"], p.heroes.map((r) => `<tr><td>${esc(r.hero)}</td><td>${r.videos}</td><td>${fx(r.median_x)}</td><td>${nice(r.median_per_day)}</td></tr>`)) +
    card("Length", "", ["length", "videos", "winners", `median ${score}`], p.lengths.map((r) => `<tr><td>${r.length}</td><td>${r.videos}</td><td>${r.in_top}</td><td>${fx(r.median_x)}</td></tr>`)) +
    card("Upload day (your time)", "", ["day", "videos", "winners", `median ${score}`], p.days.map((r) => `<tr><td>${r.day}</td><td>${r.videos}</td><td>${r.in_top}</td><td>${fx(r.median_x)}</td></tr>`)) +
    card("Upload time (your time)", "", ["hours", "videos", "winners", `median ${score}`], p.hours.map((r) => `<tr><td>${r.hours}</td><td>${r.videos}</td><td>${r.in_top}</td><td>${fx(r.median_x)}</td></tr>`)) +
    `<div class="card" style="grid-column:1/-1"><h3>Winning titles</h3>${p.top_titles.map((t) => `<p>${xs(p.score === "per_day" ? null : t.x)} <a href="https://youtu.be/${t.id}" target="_blank" rel="noopener">${esc(t.title)}</a></p>`).join("")}</div></div>`;
}

// ---------------------------------------------------------------- ideas
function paintIdeas() {
  const ids = st.state.ideas;
  $("ilist").innerHTML = ids.length
    ? ids
        .map(
          (i) => `<div class="idea" data-id="${i.id}"><a href="https://youtu.be/${i.id}" target="_blank" rel="noopener"><img src="${esc(i.thumb)}" alt=""></a>
      <div><a href="https://youtu.be/${i.id}" target="_blank" rel="noopener"><b>${esc(i.title)}</b></a><br><span class="hint">${esc(i.channel)} · ${nice(i.views)} views · ${xs(i.x_normal)} normal · ${xs(i.x_subs)} subs · ${len(i.secs || 0)} · saved ${esc(i.added)}</span>
      <textarea data-note="${i.id}" placeholder="Your angle: how would you do it differently?">${esc(i.note)}</textarea></div>
      <button type="button" class="star on" data-unidea="${i.id}" title="Remove">★</button></div>`,
        )
        .join("")
    : `<div class="empty">Star (☆) videos in the Videos tab to keep them here, with a note on your own angle.</div>`;
}

// ---------------------------------------------------------------- events
document.addEventListener("click", async (e) => {
  const t = e.target;
  const tab = t.closest("[data-tab]");
  if (tab) {
    st.tab = tab.dataset.tab;
    document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("on", b === tab));
    document.querySelectorAll(".tab").forEach((s) => (s.hidden = !st.state.has_key || s.id !== st.tab));
    if (st.tab === "patterns") loadPatterns();
    if (st.tab === "ideas") paintIdeas();
    return;
  }
  const kd = t.closest("[data-kind]");
  if (kd) {
    const seg = kd.parentElement;
    seg.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b === kd));
    if (seg.id === "kind") (st.kind = kd.dataset.kind), paintVideos();
    else (st.pkind = kd.dataset.kind), loadPatterns();
    return;
  }
  const so = t.closest("[data-sort]");
  if (so) return ($("sort").value = so.dataset.sort), paintVideos();
  const id = t.closest("[data-idea]")?.dataset.idea;
  if (id) {
    const v = st.scan.videos.find((x) => x.id === id);
    const on = !st.state.ideas.some((i) => i.id === id);
    st.state.ideas = (await post({ action: "idea", video: v, on })).ideas;
    $("n-ideas").textContent = st.state.ideas.length || "";
    return paintVideos();
  }
  const un = t.closest("[data-unidea]")?.dataset.unidea;
  if (un) {
    st.state.ideas = (await post({ action: "idea", video: { id: un }, on: false })).ideas;
    $("n-ideas").textContent = st.state.ideas.length || "";
    return paintIdeas();
  }
});
$("ilist").addEventListener("change", async (e) => {
  const id = e.target.dataset.note;
  if (!id) return;
  const i = st.state.ideas.find((x) => x.id === id);
  st.state.ideas = (await post({ action: "idea", video: i, on: true, note: e.target.value })).ideas;
  toast("Note saved.", 1500);
});
const saveSettings = () => post({ action: "settings", query: $("query").value, days: +$("days").value, pages: +$("pages").value, baselines: $("baselines").checked });
$("days").onchange = $("pages").onchange = $("baselines").onchange = () => saveSettings().then(units);
function units() {
  const p = +$("pages").value;
  const n = 100 * p + 4 + ($("baselines").checked ? 70 * p : 0); // (same as scout.scan_cost)
  $("scan").title = `Uses about ${n} of today's ${st.state?.quota_max ?? 10000} units`;
}
$("scan").onclick = async () => {
  await saveSettings();
  const r = await post({ action: "scan" });
  if (r.error) return toast("⚠ " + esc(r.error), 6000);
  refresh();
};
$("query").addEventListener("keydown", (e) => e.key === "Enter" && $("scan").click());
$("history").onchange = () => $("history").value && open($("history").value);
$("keybtn").onclick = () => {
  $("setup").hidden = !$("setup").hidden;
  document.querySelectorAll(".tab").forEach((s) => (s.hidden = !$("setup").hidden || s.id !== st.tab));
};
$("keysave").onclick = async () => {
  await post({ action: "settings", key: $("keyin").value });
  $("keyin").value = "";
  await refresh();
  toast(st.state?.has_key ? "Key saved. Press Scan." : "Key removed.");
};
["find", "size", "sort"].forEach((id) => $(id).addEventListener("input", paintVideos));
$("pscore").onchange = loadPatterns;
$("csv").onclick = async () => {
  if (!st.file) return;
  let r;
  try {
    r = await fetch("/api/action", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "csv", file: st.file }) });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || r.status);
  } catch (e) {
    return toast("⚠ Couldn't export: " + esc(e.message || e));
  }
  const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(await r.blob()), download: st.file.replace(/\.json$/, ".csv") });
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
};

// back to this window: ideas starred and scans made in another window show up
addEventListener("visibilitychange", () => !document.hidden && !away && refresh());
refresh().then(() => (units(), paintVideos()));
window.scoutTest = { state: () => st };
