// Updates: the installed app looks at the repo's newest Release, downloads it in the background and installs it when
// Shtudio closes (or at once, from the button on the home page). Works while the repo is public; if it can't be reached
// the app just carries on. SHTUDIO_UPDATE_URL points it somewhere else (try-update.mjs).
const { app } = require("electron");
const EVERY = 4 * 3600 * 1000;
const state = { version: app.getVersion(), next: null, step: "" }; // step: "" | checking | latest | downloading | ready | failed
let up = null;
function start() {
  if (!app.isPackaged || up || process.env.NOUPD) return;
  up = require("electron-updater").autoUpdater;
  up.logger = null;
  up.autoDownload = true;
  up.autoInstallOnAppQuit = true;
  if (process.env.SHTUDIO_UPDATE_URL) up.setFeedURL({ provider: "generic", url: process.env.SHTUDIO_UPDATE_URL });
  up.on("update-available", (i) => Object.assign(state, { step: "downloading", next: i.version }));
  up.on("download-progress", (p) => (state.percent = Math.floor(p.percent)));
  up.on("update-not-available", () => (state.step = "latest"));
  up.on("update-downloaded", (i) => Object.assign(state, { step: "ready", next: i.version }));
  up.on("error", (e) => state.step !== "ready" && Object.assign(state, { step: "failed", why: String(e?.message || e).slice(0, 300) }));
  check();
  setInterval(check, EVERY);
}
function check() {
  if (!up || ["checking", "downloading", "ready"].includes(state.step)) return;
  state.step = "checking";
  up.checkForUpdates().catch(() => {}); // (told by the error event)
}
module.exports = { state, start, check, install: () => up.quitAndInstall(true, true) };
