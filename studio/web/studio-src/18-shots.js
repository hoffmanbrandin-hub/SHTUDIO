// ------------------------------------------------------------------ 18. shots
// Several shots of one video, each its own Studio scene (its footage In / Out, drawings, trackers, freeze frames).
// The shot name (top bar) opens the Shot panel: switch / add shots, trim this one, and its sound for the final video.
const fmtSrc = (s) => `${Math.floor(s / 60)}:${(s % 60).toFixed(2).padStart(5, "0")}`;
function parseSrc(txt) {
  const m = String(txt).trim().match(/^(?:(\d+):)?(\d+(?:\.\d+)?)$/);
  return m ? (+m[1] || 0) * 60 + +m[2] : NaN;
}
// (shotInfo: 01, the menus ask for it before this part has run)
async function refreshShotName() {
  if (!video) return;
  const r = await post("/api/scene", { action: "shots" });
  if (r.error) return;
  shotInfo = r;
  const cur = r.shots.find((x) => x.current);
  $("where").textContent = `${FOLDER} · ${cur ? cur.name : GRAB} ▾`;
  $("where").classList.add("shotbtn");
  $("where").title = "Shot: switch shots, add one, trim this one, its sound";
  renderStrip();
}
// the Shots window (22): opening it fills it in
function openShots() {
  if (!video) return toast("Shots work on a project made from a video (New from video in the launcher).");
  wins.get("shots").show();
}
async function fillShots() {
  await refreshShotName();
  if (!shotInfo) return;
  const cur = shotInfo.shots.find((x) => x.current) || { name: GRAB, start: video.start, end: video.end };
  $("sh-list").innerHTML =
    shotInfo.shots
      .map((x) => `<div class="shitem ${x.current ? "cur" : ""}"><b>${esc(x.name)}</b><span class="tm">${fmtSrc(x.start)} – ${fmtSrc(x.end)}</span><span class="grow"></span>${x.current ? "<span class=hint>open</span>" : `<button type="button" data-grab="${esc(x.grab)}">Open</button>`}</div>`)
      .join("") + `<div><button id="sh-new" type="button">＋ New shot (starts where this one ends)</button></div>`;
  $("sh-list").querySelectorAll("button[data-grab]").forEach((b) => (b.onclick = () => goShot(b.dataset.grab)));
  $("sh-new").onclick = newShot;
  if (cur.end >= shotInfo.video_length - 0.1) {
    $("sh-new").disabled = true;
    $("sh-new").textContent = "＋ New shot: this one runs to the end of the video (move its Out earlier first)";
  }
  $("sh-name").value = cur.name;
  $("sh-in").value = fmtSrc(cur.start);
  $("sh-out").value = fmtSrc(cur.end);
  const a = S.audio || {};
  $("sh-vol").value = Math.round((a.footage_gain ?? 1) * 100);
  $("sh-volv").textContent = $("sh-vol").value + "%";
  $("sh-fin").value = a.fade_in || 0;
  $("sh-fout").value = a.fade_out || 0;
  shotLen();
}
function shotLen() {
  const a = parseSrc($("sh-in").value), b = parseSrc($("sh-out").value);
  const ok = isFinite(a) && isFinite(b) && b > a;
  $("sh-len").textContent = ok
    ? `${(b - a).toFixed(2)} s of footage${frozenTotal() ? ` + ${frozenTotal().toFixed(1)} s of freeze frames` : ""}. Video is ${fmtSrc(shotInfo.video_length)} long; a shot can be up to ${shotInfo.max} s.`
    : "Times look like 1:05.50 (or just seconds).";
  $("sh-apply").disabled = !ok;
}
// (switching or trimming reloads the page, which would cut a running render / export short)
const busyRendering = () => rendering && (($("sh-len").textContent = "A render or export is running: wait for it to finish (or press Esc to cancel it) first."), true);
async function goShot(grab) {
  if (busyRendering()) return;
  if (dirty) await save();
  location.href = `studio.html?folder=${encodeURIComponent(FOLDER)}&grab=${encodeURIComponent(grab)}`;
}
async function newShot() {
  if (busyRendering()) return;
  const cur = shotInfo.shots.find((x) => x.current);
  const start = cur ? cur.end : video.end;
  if (start >= shotInfo.video_length - 0.1) return toast("This shot already runs to the end of the video: trim it first.");
  const r = await post("/api/scene", { action: "shot_new", start, end: start + 10 });
  if (r.error) return toast("⚠ " + esc(r.error));
  goShot(r.grab);
}
// Right-click a shot ▸ Split: each part becomes its own shot, with the drawings and trackers that show in it
async function splitShot(at) {
  if (busyRendering()) return toast("A render or export is running: wait for it to finish first.");
  if (at.length > 1 || S.layers.length || (S.tracks || []).length) {
    const list = at.map((t) => fmtSrc(t)).slice(0, 12).join(", ") + (at.length > 12 ? "…" : "");
    if (!confirm(`Split this shot into ${at.length + 1} at ${list}? Each part keeps the drawings and trackers that show in it. The scene is saved and reloads (Versions can go back; Ctrl+Z can't).`)) return;
  }
  toast("Splitting…", 0);
  const r = await post("/api/scene", { action: "shot_split", at, scene: S });
  if (r.error) return toast("⚠ " + esc(r.error), 6000);
  dirty = false;
  store.set("vg-said", `✂ Split into ${r.made.length + 1} shots. They're in the strip at the top: click one to open it.`);
  location.reload();
}
function splitAtTimes() {
  const v = prompt("Split this shot at what time? Seconds or m:ss, on this shot's timeline.\nSeveral: put commas between them, like 4.6, 12.5, 20", fmtSrc(T));
  if (!v?.trim()) return;
  const ts = v.split(",").filter((x) => x.trim()).map(parseSrc);
  if (ts.some((t) => !isFinite(t) || t <= 0 || t >= S.duration)) return toast(`⚠ Type times inside this shot (0 to ${fmtSrc(S.duration)}), like 4.6 or 0:04.60.`, 6000);
  splitShot(ts.map((t) => video.start + footT(t)));
}
async function splitAtCuts() {
  toast("Looking for camera cuts…", 0);
  const r = await post("/api/scene", { action: "shot_cuts", scene: S });
  if (r.error) return toast("⚠ " + esc(r.error), 6000);
  if (!r.cuts.length) return toast("No camera cuts found in this shot.");
  $("toast").hidden = true;
  splitShot(r.cuts);
}
function shotMenu(e, grab) {
  const cur = grab === GRAB, i = shotInfo.shots.findIndex((x) => x.grab === grab);
  const move = ["-", ["Move left", "", i > 0 && (() => moveShot(grab, i - 1))], ["Move right", "", i < shotInfo.shots.length - 1 && (() => moveShot(grab, i + 1))]];
  ctxMenu(e, cur
    ? [
        [`Split at the playhead (${fmtSrc(T)})`, "", footT(T) > 0.1 && playheadSrc() < video.end - 0.1 && (() => splitShot([playheadSrc()]))],
        ["Split at a time…", "", splitAtTimes],
        ["Split at every camera cut", "", splitAtCuts],
        "-",
        ["Rename or trim…", "F8", () => openShots()],
        ...move,
      ]
    : [["Open this shot", "", () => goShot(grab)], ["Open it first to split it", "", null], ...move]);
}
const said = !SENDER && store.get("vg-said"); // (a message from before the page reloaded)
if (said) store.set("vg-said", ""), setTimeout(() => toast(said, 7000), 1200);
const playheadSrc = () => video.start + footT(T); // the footage moment on screen, in the video's own time
$("sh-in-ph").onclick = () => (($("sh-in").value = fmtSrc(playheadSrc())), shotLen());
$("sh-out-ph").onclick = () => (($("sh-out").value = fmtSrc(playheadSrc())), shotLen());
$("sh-in").oninput = $("sh-out").oninput = shotLen;
$("sh-close").onclick = () => wins.get("shots").hide();
$("sh-vol").oninput = () => ($("sh-volv").textContent = $("sh-vol").value + "%");
$("sh-vol").onchange = () => edit(() => (S.audio.footage_gain = +$("sh-vol").value / 100));
$("sh-fin").onchange = () => edit(() => (S.audio.fade_in = clamp(+$("sh-fin").value || 0, 0, 10)));
$("sh-fout").onchange = () => edit(() => (S.audio.fade_out = clamp(+$("sh-fout").value || 0, 0, 10)));
$("sh-apply").onclick = async () => {
  if (busyRendering()) return;
  const a = parseSrc($("sh-in").value), b = parseSrc($("sh-out").value);
  const name = $("sh-name").value.trim();
  const cur = shotInfo.shots.find((x) => x.current);
  const same = cur && Math.abs(a - cur.start) < 1e-3 && Math.abs(b - cur.end) < 1e-3;
  if (same && name === cur.name) return wins.get("shots").hide();
  if (!same && !confirm("Trim the shot? Drawings, trackers and freeze frames stay on their footage moments; anything before the new In is cut. The scene is saved and reloads (Versions can go back; Ctrl+Z can't).")) return;
  const r = await post("/api/scene", { action: "shot_trim", start: a, end: b, name, scene: S });
  if (r.error) return toast("⚠ " + esc(r.error));
  dirty = false;
  location.reload();
};
$("where").onclick = () => video && openShots();

// ------------------------------------------------------------------ heroes from the linked Dolly take
// Effects ▸ Heroes from Dolly…: the take's Players layer as an outline, a glow, or the heroes themselves in front of
// your drawings (so a callout pinned to a wall goes behind whoever walks past). Follows the footage frame by frame.
function openHeroes() {
  if (!S.dolly) return toast("Link the Dolly take first (File ▸ Link a Dolly take). Export it in Dolly with Players ticked.", 6000);
  $("hero-dlg").showModal();
  heroSync();
}
const heroSync = () => {
  const m = $("hr-mode").value;
  $("hr-color-row").hidden = m === "front";
  $("hr-width-row").hidden = m !== "outline";
  $("hr-glow-row").hidden = m === "front";
};
$("hr-mode").onchange = heroSync;
$("hr-cancel").onclick = () => $("hero-dlg").close();
$("hr-go").onclick = () => {
  const mode = $("hr-mode").value;
  const name = { outline: "Hero outline", glow: "Hero glow", front: "Heroes in front" }[mode];
  $("hero-dlg").close();
  runJob(
    "hero_layer",
    `🎥 ${name}:`,
    async (j) => {
      const r = j.result;
      addLayer("image", name, { src: r.src, seq: r.seq, w_pct: r.w_pct, anchor: [50, 50], draw: { start: 0, end: 0, ease: "out", mode: "fade" } });
      return `🎥 ${esc(name)} added (${r.seq.n} frames, follows the footage).${mode === "front" ? " Keep it on top: drawings below it pass behind the heroes." : ""}`;
    },
    { mode, color: $("hr-color").value, width: +$("hr-width").value, glow: +$("hr-glow").value },
  );
};

// What's new: shown once after an update (not to automated test browsers)
try {
  if (!SENDER && !navigator.webdriver && store.get("vg-whatsnew") !== "2027-01-01") {
    store.set("vg-whatsnew", "2027-01-01");
    if (store.get("vg-start")) setTimeout(() => $("whatsnew").showModal(), 900); // (the first time, Start here opens instead)
  }
} catch {}
