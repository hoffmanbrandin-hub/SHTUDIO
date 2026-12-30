// Shtudio launcher (like CapCut's project picker): your projects with a picture of each, new from a video or blank,
// search, and the buttons that open Shtudio Sounds and Shtudio Scout in their own windows.
const $ = (id) => document.getElementById(id),
  esc = (s) =>
    String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const studioUrl = (folder, grab) =>
  `/static/studio.html?folder=${encodeURIComponent(folder)}&grab=${encodeURIComponent(grab)}`;
const NOT_RUNNING = "Shtudio isn't answering. Is its black window still open? (Start it again with start-shtudio.bat.)";

async function post(p, d) {
  let r;
  try {
    r = await fetch(p, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(d || {}) });
  } catch {
    return { error: NOT_RUNNING };
  }
  try {
    return await r.json();
  } catch {
    return { error: "Shtudio didn't answer (is it still running?)" };
  }
}
// each project opens in its own named window: opening it again (or from a second launcher) brings that window to the
// front instead of a second copy on the same project (two copies saving over each other)
const winName = (folder, grab) => "studio:" + folder + "/" + grab;
function showStudio(w, url) {
  let here = "";
  try {
    here = w.location.pathname + w.location.search;
  } catch {
    here = "?"; // (not ours any more)
  }
  const want = new URL(url, location.href); // (the browser writes some characters its own way: ' becomes %27)
  if (here === want.pathname + want.search) return w.focus();
  if (here === "blank" || here === "") return (w.location = url), w.focus();
  window.open(url, "_blank"); // (that window has moved on to something else: leave it alone)
}
// (not called open: a function of that name would replace window.open on this page)
function openStudio(folder, grab) {
  const url = studioUrl(folder, grab);
  const w = window.open("", winName(folder, grab)); // the open one, or a new empty one
  if (!w) return (location = url); // (pop-ups blocked)
  showStudio(w, url);
}

// ---- new projects
async function newScene(size) {
  const name = prompt("Name your project:", "My animation");
  if (name === null) return;
  const [width, height] = size.split("x").map(Number);
  const r = await post("/api/new_scene", { name: name.trim() || "My animation", width, height, fps: 30 });
  if (r.error) return ($("upmsg").textContent = "⚠ " + r.error);
  refresh();
  openStudio(r.folder, r.grab);
}
$("nfbtn").onclick = async () => {
  const name = prompt("Name your handwriting font:", "My Handwriting");
  if (name === null) return;
  const r = await post("/api/new_fontsheet", { name: name.trim() || "My Handwriting" });
  if (r.error) return ($("upmsg").textContent = "⚠ " + r.error);
  refresh();
  openStudio(r.folder, r.grab);
};
document.querySelectorAll(".tile[data-size]").forEach((t) => (t.onclick = () => newScene(t.dataset.size)));
$("upbtn").onclick = () => $("upfile").click();
$("upfile").onchange = () => {
  const f = $("upfile").files[0];
  $("upfile").value = "";
  if (f) addVideo(f);
};
// Import folder: the app is given the folder's place on this PC and reads it there (nothing is uploaded: a take's depth
// frames can be many GB). It finds the take's own video, camera and depth.
async function importFolder(path) {
  $("takes").hidden = true;
  if (!path) return;
  $("upmsg").textContent = "Reading the folder…";
  const r = await post("/api/import_folder", { path });
  if (r.error) return void ($("upmsg").textContent = "⚠ " + r.error);
  if (r.takes) {
    $("upmsg").textContent = `${r.takes.length} takes in there. Which one?`;
    $("takes").innerHTML = "";
    for (const t of r.takes) {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = `${t.name} · ${new Date(t.time * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}`;
      b.title = t.dir;
      b.onclick = () => importFolder(t.dir);
      $("takes").append(b);
    }
    $("takes").hidden = false;
    return;
  }
  $("upmsg").textContent = `${r.linked ? `Imported "${r.name}" with its Dolly camera linked.` : `Imported "${r.name}".`}${r.note ? " ⚠ " + r.note : ""}`;
  refresh();
  openStudio(r.folder, r.grab);
}
$("impbtn").onclick = async () => {
  const desk = window.shtudioDesktop;
  importFolder(desk?.pickFolder ? await desk.pickFolder() : prompt("The take's folder (in Explorer: right-click it ▸ Copy as path, then paste here)", ""));
};
let uploading = false;
function addVideo(f) {
  if (uploading) return ($("upmsg").textContent = "One video at a time: wait for this one to finish.");
  // open the window now, while it's still a click / drop (pop-up blockers); it waits on a blank page
  const win = window.open("", "_blank");
  uploading = true;
  const x = new XMLHttpRequest(); // XHR: reports upload progress
  x.open("POST", "/api/upload?name=" + encodeURIComponent(f.name));
  x.upload.onprogress = (e) => ($("upmsg").textContent = `Adding ${f.name}… ${e.total ? Math.round((e.loaded / e.total) * 100) + "%" : ""}`);
  const fail = (msg) => {
    uploading = false;
    if (win) win.close();
    $("upmsg").textContent = "⚠ " + msg;
  };
  x.onload = async () => {
    let r;
    try {
      r = JSON.parse(x.responseText || "{}");
    } catch {
      r = { error: `Shtudio answered ${x.status} without details.` };
    }
    if (r.error) return fail(r.error);
    uploading = false;
    $("upmsg").textContent = `Added "${r.folder}".`;
    refresh();
    animateVideo(r.folder, win);
  };
  x.onerror = () => fail("Adding the video failed (is Shtudio's black window still open?).");
  x.send(f);
}
$("openroot").onclick = (e) => (e.preventDefault(), post("/api/open", { folder: "" }));

// a video dropped anywhere on the launcher: a new project from it
const isFiles = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
let dragDepth = 0;
addEventListener("dragenter", (e) => isFiles(e) && (dragDepth++, ($("drop").hidden = false)));
addEventListener("dragleave", () => (dragDepth = Math.max(0, dragDepth - 1)) || ($("drop").hidden = true));
addEventListener("dragover", (e) => isFiles(e) && e.preventDefault());
addEventListener("drop", (e) => {
  if (!isFiles(e)) return;
  e.preventDefault();
  dragDepth = 0;
  $("drop").hidden = true;
  const dir = [...e.dataTransfer.items].find((x) => x.webkitGetAsEntry?.()?.isDirectory);
  if (dir) {
    const p = window.shtudioDesktop?.pathOf?.(dir.getAsFile());
    if (p) importFolder(p);
    else $("upmsg").textContent = "⚠ A browser can't tell where a dropped folder is. Press Import folder instead.";
    return;
  }
  const f = [...e.dataTransfer.files].find((x) => /^video\//.test(x.type) || /\.(mp4|mov|mkv|webm)$/i.test(x.name));
  if (!f) return ($("upmsg").textContent = "⚠ That isn't a video (.mp4, .mov, .mkv or .webm).");
  addVideo(f);
});

// the project on a video is its "studio" scene (made the first time it's opened). win: a window opened already
async function animateVideo(folder, win) {
  win = win || window.open("", winName(folder, "studio")); // open now, while it's still a click (pop-up blockers)
  const r = await post("/api/studio_open", { folder });
  if (r.error) {
    try {
      if (win && !win.location.href.includes("studio.html")) win.close();
    } catch {
      /* (not ours any more) */
    }
    return ($("upmsg").textContent = "⚠ " + r.error);
  }
  if (!win) return (location = studioUrl(folder, r.grab));
  try {
    win.name = winName(folder, r.grab); // (so opening this project again brings this window to the front)
  } catch {
    /* (not ours any more) */
  }
  showStudio(win, studioUrl(folder, r.grab));
}

// ---- the other apps: each in its own window (start-shtudio.bat keeps their servers running)
const APP_NAMES = { sounds: "Shtudio Sounds", scout: "Shtudio Scout" },
  APP_SIZES = { sounds: "width=1100,height=800", scout: "width=1300,height=850" };
let apps = { sounds: { url: "http://127.0.0.1:8768/" }, scout: { url: "http://127.0.0.1:8769/" } },
  appUp = {};
async function checkApps() {
  for (const k of Object.keys(APP_NAMES)) {
    try {
      await fetch(apps[k].url, { mode: "no-cors", cache: "no-store" }); // (only asks whether it answers)
      appUp[k] = true;
    } catch {
      appUp[k] = false;
    }
    const b = $("app-" + k);
    b.classList.toggle("down", !appUp[k]);
    b.querySelector(".dot").title = appUp[k] ? "Running" : "Not running";
  }
}
function appMessage(k) {
  const why = apps[k].error ? ` It failed to start: ${apps[k].error}` : "";
  return `${APP_NAMES[k]} isn't running.${why} Start everything with start-shtudio.bat (in the main folder), or the app on its own with its start-windows.bat.`;
}
document.querySelectorAll(".app").forEach(
  (b) =>
    (b.onclick = async () => {
      const k = b.dataset.app;
      const w = window.open("", "shtudio-" + k, APP_SIZES[k]); // (now, while it's a click: pop-up blockers)
      await checkApps();
      if (!appUp[k]) {
        if (w) w.close();
        $("appmsg").hidden = false;
        $("appmsg").textContent = appMessage(k);
        return;
      }
      $("appmsg").hidden = true;
      if (!w) return window.open(apps[k].url, "_blank");
      let here = "";
      try {
        here = w.location.href;
      } catch {
        here = "?"; // (already showing the app: another port, so it can't be read)
      }
      if (here === "about:blank" || here === "") w.location = apps[k].url;
      w.focus();
    }),
);

// ---- the project list
const FOLDER_ICON =
  '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><path d="M3 6.5A1.5 1.5 0 0 1 4.5 5h4l2 2.5h9A1.5 1.5 0 0 1 21 9v8.5a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 17.5z"/></svg>';
const when = (t) => new Date(t * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
const sceneName = (g) => (g.font ? "Font sheet" : g.grab === "studio" ? "On the video" : g.grab === "scene" ? "Animation" : g.grab);
const kindOf = (it) => (it.media ? "video" : it.scenes.some((g) => g.font) ? "font" : "blank");
let lib = [],
  filt = { q: "", kind: "" };
function card(it) {
  const scenes = [...it.scenes].sort((a, b) => b.saved - a.saved),
    main = scenes[0],
    kind = kindOf(it),
    saved = main ? when(main.saved) : "Not opened yet";
  const shape = main && main.w && main.h ? `aspect-ratio:${main.w}/${main.h}` : "aspect-ratio:16/9";
  const pic = it.media
    ? `<img loading="lazy" alt="" src="/api/thumb?folder=${encodeURIComponent(it.folder)}" onerror="this.replaceWith(Object.assign(document.createElement('span'),{className:'noimg',textContent:'▶'}))">`
    : `<span class="blank" style="${shape}">${kind === "font" ? "Aa" : main && main.w ? `${main.w}×${main.h}` : ""}</span>`;
  const chips =
    scenes.length > 1
      ? `<div class="chips">${scenes.map((g) => `<a class="sc" href="${studioUrl(it.folder, g.grab)}" target="_blank" data-f="${esc(it.folder)}" data-g="${esc(g.grab)}" title="Saved ${when(g.saved)}">${esc(sceneName(g))}</a>`).join("")}</div>`
      : "";
  const tag = { video: "Video", blank: "Blank", font: "Font sheet" }[kind];
  return `<div class="proj" data-f="${esc(it.folder)}" data-g="${main ? esc(main.grab) : ""}" tabindex="0" title="Open ${esc(it.folder)}">
    <div class="thumb">${pic}<span class="kind">${tag}</span></div>
    <div class="meta"><div class="t">${esc(it.folder.replace(/ \((studio|my video|font sheet)\)$/, ""))}</div><small>${main ? "Saved " + saved : saved}</small>
    <button type="button" class="more" data-open="${esc(it.folder)}" title="Show in folder" aria-label="Show in folder">${FOLDER_ICON}</button></div>${chips}</div>`;
}
function draw() {
  const q = filt.q.toLowerCase();
  const shown = lib.filter((it) => (!filt.kind || kindOf(it) === filt.kind) && (!q || it.folder.toLowerCase().includes(q)));
  $("count").textContent = lib.length ? (shown.length === lib.length ? lib.length : `${shown.length} of ${lib.length}`) : "";
  $("lib").innerHTML = shown.length
    ? shown.map(card).join("")
    : lib.length
      ? '<p class="empty">No project matches. Clear the search or pick All.</p>'
      : '<p class="empty">No projects yet. Press <b>New from video</b> (or drop a video on this window) to draw over a recording, or pick a size for a blank one.</p>';
}
$("q").oninput = () => ((filt.q = $("q").value.trim()), draw());
$("kind").onclick = (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  filt.kind = b.dataset.kind;
  $("kind").querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
  draw();
};
addEventListener("keydown", (e) => {
  if (e.key === "/" && document.activeElement !== $("q")) e.preventDefault(), $("q").focus();
  if (e.key === "Escape" && document.activeElement === $("q")) ($("q").value = ""), (filt.q = ""), draw();
});

let sig = "",
  away = false;
async function refresh() {
  let s;
  try {
    s = await (await fetch("/api/state")).json();
  } catch {
    // stopped or restarting: say so once (the list below may be out of date); the next check that works clears it
    if (!away) (away = true), ($("warn").innerHTML = `<div class="warn">${NOT_RUNNING.replace("? (", "? (Trying again… ")}</div>`);
    return;
  }
  away = false;
  $("sub").textContent = "Library: " + s.out_dir;
  $("sub").title = s.out_dir;
  $("warn").innerHTML = s.ffmpeg ? "" : '<div class="warn">ffmpeg not found: videos, pictures of projects and exports need it (winget install ffmpeg).</div>';
  if (s.apps) apps = { ...apps, ...s.apps };
  const ns = JSON.stringify(s.library);
  if (ns === sig) return;
  sig = ns;
  lib = s.library;
  draw();
}
// one set of click handlers for the list (it's redrawn whenever the library changes)
function openProject(el) {
  if (el.dataset.g) return openStudio(el.dataset.f, el.dataset.g);
  animateVideo(el.dataset.f); // (a video that has no project yet: make it)
}
$("lib").addEventListener("click", (e) => {
  const a = e.target.closest("a.sc, [data-open], .proj");
  if (!a) return;
  if (a.dataset.open !== undefined) return post("/api/open", { folder: a.dataset.open });
  if (a.classList.contains("sc")) {
    if (e.button || e.ctrlKey || e.metaKey || e.shiftKey) return; // (a new tab on purpose: as asked)
    e.preventDefault();
    return openStudio(a.dataset.f, a.dataset.g);
  }
  openProject(a);
});
$("lib").addEventListener("keydown", (e) => {
  const p = e.target.closest(".proj");
  if (p && e.target === p && (e.key === "Enter" || e.key === " ")) e.preventDefault(), openProject(p);
});
// ---- updates (the desktop app only)
async function showUpdate(what) {
  const u = await window.shtudioDesktop?.update?.(what);
  if (!u) return;
  $("ver").hidden = false;
  $("ver").textContent = `Shtudio ${u.version}` + ({ checking: " · looking for updates…", latest: " · up to date", downloading: ` · getting ${u.next}… ${u.percent || 0}%`, failed: " · couldn't check for updates" }[u.step] || "");
  $("ver").title = u.step === "failed" ? u.why || "" : "";
  $("updbar").hidden = u.step !== "downloading";
  $("updbar").value = u.percent || 0;
  $("upd").hidden = u.step !== "ready";
  $("upd").textContent = `Update to ${u.next}`;
  $("upd").title = "Closes Shtudio, updates it and opens it again. Or just carry on: it updates by itself when you close it.";
}
$("upd").onclick = () => {
  $("ver").textContent = "Closing to update. It opens again by itself…";
  showUpdate("restart");
};
showUpdate();
setInterval(() => !document.hidden && showUpdate(), 2000);
refresh().then(checkApps);
setInterval(() => !document.hidden && refresh(), 3000);
setInterval(() => !document.hidden && checkApps(), 15000);
addEventListener("visibilitychange", () => !document.hidden && (refresh(), checkApps())); // (back from a project: saved times now)
// Start here: opens by itself the first time (not in automated test browsers), then from the left bar
$("starthere").onclick = (e) => (e.preventDefault(), $("startdlg").showModal());
$("startok").onclick = () => $("startdlg").close();
try {
  if (!navigator.webdriver && !localStorage.getItem("vg-start-home")) localStorage.setItem("vg-start-home", "1"), $("startdlg").showModal();
} catch {}
