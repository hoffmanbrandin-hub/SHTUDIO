
// ------------------------------------------------------------------ 28. Start here
// The first things to learn, in order, in a small window beside the work: each step ticks itself off once the scene has
// it. Opens by itself the first time (then Help ▸ Start here); nothing runs while it's closed.
const START_STEPS = [
  ["Open a Dolly take", "Export the take in Dolly with <b>Depth master</b> and <b>EXR sequence</b> ticked, then press <b>Import folder</b> on the home page and pick the take. Its video, camera and depth are linked for you.",
    () => !!S.dolly, "Link a take", () => linkDolly(), () => !!video],
  ["Split it into shots", "Right-click the shot in the strip at the top ▸ <b>Split at every camera cut</b>, or pick a time. Animate one shot at a time.",
    () => shotInfo?.shots.length > 1, "Split at cuts", () => splitAtCuts(), () => !!video],
  ["Put a surface on a wall", "Press <kbd>M</kbd> and drag a box over a flat wall. Fit the corners, then press <b>Place on Dolly camera</b>. Play it: the box should stay glued.",
    () => (S.tracks || []).some((k) => k.mode === "surface" && k.plane?.length), "Track tool", () => trackPick || press("m"), () => !!video],
  ["Draw a line on it", "With the surface open, press <b>✎ Draw on it</b>, then draw with the pen (<kbd>P</kbd>) or line (<kbd>L</kbd>). It sticks to the wall in perspective.",
    () => S.layers.some((L) => L.follow && isSurface(L.follow)), "Pen", () => press("p")],
  ["Make it draw itself", "Click the line, then set <b>Draw on</b> in the right panel. Drag its bar on the timeline to change when it starts.",
    () => S.layers.some((L) => L.draw && L.draw.end > L.draw.start + 0.02 && L.type !== "text"), "", null],
  ["Add a label", "Press <kbd>T</kbd>, click and type. Assets (<kbd>F3</kbd>) has ready-made callouts and text animations: double-click one.",
    () => S.layers.some((L) => L.type === "text"), "Assets", () => openWin("fx")],
  ["Make it leave", "Select a layer, then <b>Exit</b> on the bar above it. No keyframes needed.",
    () => S.layers.some((L) => L.out != null || L.exit), "", null],
  ["Send it to CapCut", "<b>Send this shot to CapCut</b> at the top right and pick your project, or <b>Send all</b> to put every shot in one project in order. Edit the sounds and music there.",
    () => ["capcut", "changed"].includes(shotInfo?.shots.find((x) => x.current)?.status), "", null, () => !!video],
];
const startBody = document.createElement("div");
startBody.className = "startw";
let startHtml = "";
function renderStart() {
  if (!S || !startBody.isConnected) return;
  const steps = START_STEPS.filter((s) => !s[5] || s[5]());
  const done = steps.map((s) => !!s[2]()), at = done.indexOf(false);
  const html =
    `<p class="hint">Learn these first, in this order. They're one whole animation, from the take to CapCut. ${done.filter(Boolean).length} of ${steps.length} done.</p><ol>` +
    steps.map((s, i) => `<li class="${done[i] ? "done" : i === at ? "now" : ""}"><b>${s[0]}</b><p>${s[1]}</p>${s[4] && !done[i] ? `<button type="button" data-st="${START_STEPS.indexOf(s)}">${esc(s[3])}</button>` : ""}</li>`).join("") +
    `</ol><p class="hint"><b>After that:</b> Speed (<kbd>Shift+S</kbd>), Freeze frame (<kbd>F</kbd>), Spotlight (Effects menu), Graph (<kbd>F4</kbd>). Leave the rest until you need it. <kbd>Ctrl+/</kbd> lists every key.</p>`;
  if (html !== startHtml) startBody.innerHTML = startHtml = html; // (only when something changed)
}
startBody.addEventListener("click", (e) => {
  const b = e.target.closest("[data-st]");
  if (b) START_STEPS[b.dataset.st][4]();
});
const openWin = (id) => wins.get(id)?.show();
let startWin = null;
function openStart() {
  if (!startWin) {
    startWin = makeWin({ id: "start", title: "Start here", icon: "text", dock: "left", w: 320, h: 560, body: startBody, onShow: () => renderStart() });
    addWinRefresh((why) => why !== "seek" && renderStart(), "start");
  }
  startWin.show();
  startHtml = "";
  renderStart();
}
if (!SENDER && !navigator.webdriver && (!store.get("vg-start") || ["float", "left", "right"].includes(winSaved.start?.state))) {
  store.set("vg-start", "1");
  const wait = setInterval(() => S && (clearInterval(wait), setTimeout(openStart, 600)), 200);
}
