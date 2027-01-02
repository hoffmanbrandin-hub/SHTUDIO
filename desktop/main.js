// Shtudio's desktop shell. It starts the same Python apps start-shtudio.bat runs (hidden, bundled with their own
// Python and ffmpeg), shows the launcher, and gives every project / Sounds / Scout / popped-out panel a real window.
// Nothing about drawing or rendering lives here: that's all in ../studio.
const { app, BrowserWindow, Menu, dialog, ipcMain, nativeImage, net, shell } = require("electron");
const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");
const updates = require("./updates");

const PORT = +process.env.SHTUDIO_PORT || 8766; // (Sounds and Scout: +2 and +3, as in shtudio.py)
const HOME = `http://127.0.0.1:${PORT}/`;
const ICON = path.join(__dirname, "icon.png");
const PRELOAD = path.join(__dirname, "preload.js");
const RUNTIME = path.join(process.resourcesPath, "runtime"); // python, ffmpeg and the apps (built by build_runtime.py)
const SOURCE = path.join(__dirname, ".."); // running from the code: the apps next to this folder
const ours = (url) => {
  try {
    const u = new URL(url);
    return u.protocol === "http:" && u.hostname === "127.0.0.1" && [PORT, PORT + 2, PORT + 3].includes(+u.port);
  } catch {
    return false;
  }
};

// ---- the apps' server
let server = null, quitting = false, log = "";
const note = (text) => (log = (log + text).slice(-20000)); // (the last of what it said, for the "didn't start" message)
async function answers() {
  try {
    return (await net.fetch(HOME + "api/state")).ok;
  } catch {
    return false;
  }
}
async function startServer() {
  if (await answers()) return; // (already running from start-shtudio.bat: use that one)
  const packed = app.isPackaged;
  const python = packed ? path.join(RUNTIME, "python", "python.exe") : process.env.SHTUDIO_PYTHON || "python";
  const script = path.join(packed ? path.join(RUNTIME, "app") : SOURCE, "shtudio.py");
  const env = { ...process.env, PYTHONUNBUFFERED: "1", PYTHONDONTWRITEBYTECODE: "1", PYTHONIOENCODING: "utf-8" };
  if (packed) {
    const key = Object.keys(env).find((k) => k.toLowerCase() === "path") || "PATH"; // (Windows calls it Path)
    env[key] = path.join(RUNTIME, "ffmpeg", "bin") + path.delimiter + (env[key] || "");
  }
  const args = [script, "--no-browser", "--quit-with-parent", "--port", String(PORT)];
  if (process.env.SHTUDIO_LIBRARY) args.push("-o", process.env.SHTUDIO_LIBRARY);
  server = spawn(python, args, { env, windowsHide: true, stdio: ["pipe", "pipe", "pipe"] });
  server.stdout.on("data", (d) => note(d.toString()));
  server.stderr.on("data", (d) => note(d.toString()));
  let gone = null;
  server.on("error", (e) => (gone = e.message));
  server.on("exit", (code) => {
    gone = `it stopped (code ${code})`;
    if (!quitting && ready) dialog.showErrorBox("Shtudio stopped working", `Restart Shtudio. Your work is autosaved.\n\n${log.slice(-1500)}`);
  });
  for (const end = Date.now() + 60000; Date.now() < end; ) {
    if (await answers()) return;
    if (gone) throw new Error(gone);
    await new Promise((r) => setTimeout(r, 150));
  }
  throw new Error("it didn't answer within a minute");
}

// ---- windows: each kind remembers its size and place
const BOUNDS = path.join(app.getPath("userData"), "windows.json");
let bounds = {};
try {
  bounds = JSON.parse(fs.readFileSync(BOUNDS, "utf-8"));
} catch {} // (first start)
const SIZES = { launcher: [1180, 820], studio: [1600, 950], sounds: [1200, 820], scout: [1280, 860] };
const kindOf = (name) => (name.startsWith("shtudio-") ? name.slice(8) : "studio");
function look(kind) {
  const b = bounds[kind] || {}, [width, height] = SIZES[kind] || SIZES.studio;
  return {
    width: b.width || width, height: b.height || height, minWidth: 700, minHeight: 480,
    icon: ICON, backgroundColor: "#0a0b0a", autoHideMenuBar: true, title: "Shtudio",
    webPreferences: { preload: PRELOAD, contextIsolation: true, sandbox: true, nodeIntegration: false, backgroundThrottling: false, spellcheck: false }, // (exports keep going behind other windows)
  };
}
function setUp(win, kind) {
  if (kind) {
    if (bounds[kind]?.max) win.maximize();
    win.on("close", () => {
      bounds[kind] = { ...win.getNormalBounds(), max: win.isMaximized() };
      try {
        fs.writeFileSync(BOUNDS, JSON.stringify(bounds));
      } catch {}
    });
  }
  const wc = win.webContents;
  wc.setWindowOpenHandler(({ url, frameName, features }) => {
    if (url && url !== "about:blank" && !ours(url)) {
      if (/^https?:/.test(url)) shell.openExternal(url); // (freesound.org, YouTube...: the normal browser)
      return { action: "deny" };
    }
    const o = look(kindOf(frameName));
    if (features.includes("popup")) delete o.width, delete o.height, (o.minWidth = 240), (o.minHeight = 160); // (a popped-out panel says its own size)
    return { action: "allow", overrideBrowserWindowOptions: o };
  });
  wc.on("did-create-window", (w, { frameName, options }) => setUp(w, frameName.startsWith("vg-win-") ? null : kindOf(frameName)));
  wc.on("will-navigate", (e, url) => {
    if (ours(url)) return;
    e.preventDefault();
    if (/^https?:/.test(url)) shell.openExternal(url);
  });
  // unsaved work, or a render still going: ask (Electron would just refuse to close, without a word)
  wc.on("will-prevent-unload", (e) => {
    const go = dialog.showMessageBoxSync(win, {
      type: "question", buttons: ["Close anyway", "Stay"], defaultId: 1, cancelId: 1, title: "Shtudio",
      message: "Close this window?", detail: "It has changes that aren't saved yet, or something is still rendering.",
    });
    if (go === 0) e.preventDefault(); // (prevents the preventing)
    else quitting = restart = false;
  });
  wc.on("before-input-event", (e, k) => {
    if (k.type !== "keyDown") return;
    if (k.key === "F11") win.setFullScreen(!win.isFullScreen()), e.preventDefault();
    else if (k.key === "F12" && k.control) wc.toggleDevTools(), e.preventDefault();
  });
}

// ---- window.prompt() (Electron has none): a small window of our own, while the page waits for the answer
ipcMain.on("prompt", (e, message, value) => {
  const parent = BrowserWindow.fromWebContents(e.sender);
  const w = new BrowserWindow({
    parent, modal: true, width: 460, height: 190 + 18 * Math.min(8, String(message).split("\n").length), useContentSize: true, resizable: false, minimizable: false, maximizable: false,
    show: false, icon: ICON, title: "Shtudio", backgroundColor: "#1b1c1b", autoHideMenuBar: true,
    webPreferences: { preload: PRELOAD, contextIsolation: true, sandbox: true },
  });
  let answer = null;
  w.webContents.ipc.on("answer", (_e, v) => ((answer = v), w.close()));
  w.webContents.ipc.handle("question", () => [String(message ?? ""), String(value ?? "")]);
  w.once("ready-to-show", () => w.show());
  w.on("closed", () => (e.returnValue = answer));
  w.loadFile(path.join(__dirname, "prompt.html"));
});

// ---- right-click in a text box: Cut / Copy / Paste (Electron shows nothing by itself). Pages with their own menu keep it
app.on("web-contents-created", (_e, wc) =>
  wc.on("context-menu", (_ev, p) => {
    const items = p.isEditable
      ? [{ role: "cut", enabled: p.editFlags.canCut }, { role: "copy", enabled: p.editFlags.canCopy }, { role: "paste", enabled: p.editFlags.canPaste }, { type: "separator" }, { role: "selectAll" }]
      : p.selectionText.trim() ? [{ role: "copy" }] : [];
    if (items.length) Menu.buildFromTemplate(items).popup({ window: BrowserWindow.fromWebContents(wc) || undefined });
  }));

// ---- the normal Windows folder picker: for a Dolly take (starts where Dolly saves them) or a folder of sounds
ipcMain.handle("pick-folder", async (e, what) => {
  if (!ours(e.senderFrame.url)) return null;
  if (what === "sounds") {
    const s = await dialog.showOpenDialog(BrowserWindow.fromWebContents(e.sender), { title: "Pick a folder of sounds", buttonLabel: "Add folder", properties: ["openDirectory"] });
    return s.canceled ? null : s.filePaths[0];
  }
  const shots = path.join(app.getPath("documents"), "DeadlockDolly", "Shots");
  const r = await dialog.showOpenDialog(BrowserWindow.fromWebContents(e.sender), {
    title: "Pick the Dolly take's folder", buttonLabel: "Import", properties: ["openDirectory"], ...(fs.existsSync(shots) ? { defaultPath: shots } : {}),
  });
  return r.canceled ? null : r.filePaths[0];
});

// ---- dragging a sound out of Sounds drops the real file (CapCut's timeline, Explorer, the desktop)
ipcMain.on("drag-sound", async (e, key) => {
  if (!ours(e.senderFrame.url)) return;
  const r = await net.fetch(`http://127.0.0.1:${PORT + 2}/api/file?key=${encodeURIComponent(String(key))}`).catch(() => null);
  const { path: file } = r?.ok ? await r.json() : {};
  if (file && fs.existsSync(file) && !e.sender.isDestroyed()) e.sender.startDrag({ file, icon: nativeImage.createFromPath(ICON).resize({ width: 32 }) });
});

// ---- start
let launcher = null, ready = false;
async function openLauncher() {
  const win = (launcher = new BrowserWindow(look("launcher")));
  setUp(win, "launcher");
  win.on("closed", () => (launcher = null));
  if (!ready) {
    win.loadFile(path.join(__dirname, "loading.html"));
    try {
      await startServer();
      ready = true;
    } catch (err) {
      dialog.showErrorBox("Shtudio couldn't start", `${err.message}\n\n${log.slice(-1500)}`);
      return app.quit();
    }
  }
  if (!win.isDestroyed()) win.loadURL(HOME).catch(() => {});
  updates.start();
}
// ---- updates: the home page shows where it's at; "Restart" closes everything the normal way (unsaved work still asks)
let restart = false; // install the update and open again
ipcMain.handle("update", (e, what) => {
  if (!ours(e.senderFrame.url)) return null;
  if (what === "check") updates.check();
  if (what === "restart" && updates.state.step === "ready") (restart = true), setImmediate(() => app.quit());
  return updates.state;
});
if (!app.requestSingleInstanceLock()) app.quit();
else {
  app.on("second-instance", () => (launcher ? (launcher.isMinimized() && launcher.restore(), launcher.focus()) : openLauncher()));
  app.whenReady().then(() => {
    Menu.setApplicationMenu(null); // (its shortcuts, like Ctrl+W and Ctrl+R, would get in the way of the Studio's own)
    openLauncher();
  });
  app.on("before-quit", () => (quitting = true));
  app.on("window-all-closed", () => app.quit());
  // the server stops when this closes, or if this crashes (--quit-with-parent). Wait for it, so an update can replace its files
  app.on("will-quit", (e) => {
    if (server && server.exitCode === null && server.pid) {
      e.preventDefault();
      const late = setTimeout(() => server.kill(), 4000);
      server.once("exit", () => (clearTimeout(late), app.quit()));
      return void server.stdin.end();
    }
    if (restart) (restart = false), e.preventDefault(), updates.install();
  });
}
