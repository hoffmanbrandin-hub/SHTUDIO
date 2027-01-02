// Does the real app work? Starts it, makes a project, draws, pops a panel out, exports, and closes it.
//   node smoke.mjs                     the code in this folder (needs SHTUDIO_PYTHON and ffmpeg on the PATH)
//   node smoke.mjs dist/.../Shtudio.exe   a built app
import { _electron as electron } from "playwright-core";
import { spawnSync } from "child_process";
import fs from "fs";
import os from "os";
import path from "path";
import { fileURLToPath } from "url";

const here = path.dirname(fileURLToPath(import.meta.url)), exe = process.argv[2];
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "shtudio-smoke-")), lib = path.join(tmp, "library"), out = path.join(tmp, "out");
const profile = "--user-data-dir=" + path.join(tmp, "profile"); // (its own: window layouts are remembered between runs)
const PORT = 8791, home = `http://127.0.0.1:${PORT}`;
fs.mkdirSync(path.join(lib, "Sounds"), { recursive: true }), fs.mkdirSync(out);
const ok = (what, yes, more = "") => {
  console.log((yes ? "ok    " : "FAIL  ") + what, more);
  if (!yes) process.exitCode = 1;
};
const until = async (what, fn, secs = 60) => {
  for (const end = Date.now() + secs * 1000; Date.now() < end; await new Promise((r) => setTimeout(r, 250))) if (await fn().catch(() => 0)) return ok(what, true);
  ok(what, false, `(not within ${secs} s)`);
};
const t0 = Date.now();
const app = await electron.launch({
  ...(exe ? { executablePath: path.resolve(exe), args: [profile] } : { args: [here, profile, ...(process.platform === "linux" ? ["--no-sandbox"] : [])] }),
  env: { ...process.env, SHTUDIO_PORT: String(PORT), SHTUDIO_LIBRARY: lib },
});
const pid = await app.evaluate(() => process.pid); // (asked now: Playwright can lose the app later; its own app.process() is a wrapper on Windows)
const alive = () => { try { return process.kill(pid, 0); } catch { return false; } };
const errs = [];
app.on("window", (w) => (w.on("pageerror", (e) => errs.push(String(e))), w.on("dialog", () => {}))); // (dialogs: the app asks, not Playwright)
try {
  const launcher = await app.firstWindow();
  await launcher.waitForURL(home + "/**", { timeout: 60000 });
  ok("launcher opens", true, `${((Date.now() - t0) / 1000).toFixed(1)} s`);
  const st = await launcher.evaluate(() => fetch("/api/state").then((r) => r.json()));
  ok("finds its own ffmpeg", st.ffmpeg);

  // Import folder: the folder picker's answer -> a project with the take's camera linked, in its own window
  {
    const take = path.join(tmp, "Shots", "TAKE1");
    fs.mkdirSync(path.join(take, "depth", "exr"), { recursive: true });
    const one = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];
    fs.writeFileSync(path.join(take, "depth", "camera.json"), JSON.stringify({ format: "deadlock-dolly-camera", version: 1, width: 320, height: 180, complete: true,
      records: Array.from({ length: 30 }, (_, frame) => ({ frame, state: "complete", replay_time: frame / 30, projection: one, view: one })) }));
    const ff = exe ? path.join(path.dirname(path.resolve(exe)), "resources", "runtime", "ffmpeg", "bin", "ffmpeg.exe") : "ffmpeg";
    const enc = spawnSync(ff, ["-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x180:r=30:d=1", "-pix_fmt", "yuv420p", path.join(take, "TAKE1.mp4")]);
    if (enc.status !== 0) console.log("clip:", String(enc.error || enc.stderr));
    await app.evaluate(({ dialog }, dir) => void (dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [dir] })), take);
    const opened = app.waitForEvent("window");
    await launcher.click("#impbtn");
    const w = await opened;
    await w.waitForFunction(() => window.studioTest?.ready(), null, { timeout: 60000 });
    ok("imports a take's folder with its camera", (await w.evaluate(() => window.studioTest.scene().dolly))?.dir === take);
    await w.close();
  }

  // New blank project: asks for a name (our own prompt window), then opens the Studio in a window
  const asked = app.waitForEvent("window");
  launcher.click('.tile[data-size="1920x1080"]').catch(() => {});
  const ask = await asked;
  await ask.waitForSelector("#v");
  await ask.waitForFunction(() => document.getElementById("m").textContent);
  ok("asks for a name", (await ask.textContent("#m")).includes("Name your project"));
  await ask.fill("#v", "Smoke test");
  await ask.click('button[type="submit"]').catch(() => {});
  let studio;
  await until("the project opens in its own window", async () => (studio = app.windows().find((w) => w.url().includes("studio.html"))));
  await studio.waitForFunction(() => window.studioTest?.ready(), null, { timeout: 60000 });
  ok("the name was kept", decodeURIComponent(studio.url()).includes("Smoke test"));

  await studio.waitForTimeout(1000); // (the new window settles into its size)
  const at = (x, y) => studio.evaluate(([a, b]) => window.studioTest.toScreen(a, b), [x, y]);
  await until("draws a line", async () => { // (again if the first press only gave the new window the focus)
    await studio.click('#t-pen');
    await studio.mouse.move(...(await at(20, 30)));
    await studio.mouse.down();
    await studio.mouse.move(...(await at(70, 60)), { steps: 12 });
    await studio.mouse.up();
    await studio.waitForTimeout(300);
    return studio.evaluate(() => window.studioTest.scene().layers.length > 0);
  }, 20);

  const n = app.windows().length;
  await studio.keyboard.press("F4");
  await studio.waitForTimeout(400);
  ok("Graph window opens", await studio.evaluate(() => !!document.querySelector(".win-t")));
  await studio.evaluate(() => [...document.querySelectorAll('[data-wa="pop"]')].filter((b) => b.offsetParent).at(-1).click());
  await until("a panel pops out to its own window", async () => app.windows().length === n + 1, 10);

  await studio.keyboard.press("Control+s");
  await studio.waitForTimeout(800);
  for (const k of ["sounds", "scout"]) {
    await launcher.click(`.app[data-app="${k}"]`);
    await until(`${k} opens`, async () => app.windows().some((w) => w.url().includes(`:${PORT + (k === "sounds" ? 2 : 3)}/`)), 20);
  }
  // Sounds ▸ Add a folder: Browse fills the path in, Ctrl+V pastes one, and right-click has a Paste
  {
    const snd = app.windows().find((w) => w.url().includes(`:${PORT + 2}/`)), dir = path.join(tmp, "SOUND BANK");
    fs.mkdirSync(dir);
    await app.evaluate(({ dialog, clipboard, Menu }, d) => {
      dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [d] });
      clipboard.writeText(d);
      const real = Menu.buildFromTemplate;
      globalThis.menus = [];
      Menu.buildFromTemplate = (t) => (globalThis.menus.push(t.map((x) => x.role || "-").join(" ")), { popup() {} });
      globalThis.menuBack = () => (Menu.buildFromTemplate = real);
    }, dir);
    await snd.click("#add-folder");
    await snd.click("#dlg-browse");
    await snd.waitForFunction((d) => document.getElementById("dlg-path").value === d, dir, { timeout: 10000 });
    ok("Sounds: Browse picks a folder", true);
    await snd.fill("#dlg-path", "");
    await snd.click("#dlg-path", { button: "right" });
    await until("right-click in a text box offers Paste", () => app.evaluate(() => globalThis.menus.some((m) => m.includes("paste"))), 10);
    await app.evaluate(() => globalThis.menuBack());
    await snd.focus("#dlg-path");
    await snd.keyboard.press("Control+v");
    await until("Ctrl+V pastes the path", async () => (await snd.inputValue("#dlg-path")) === dir, 10);
    await snd.click("#dlg-ok");
    await until("the folder is added", async () => (await snd.textContent("#folders")).includes("SOUND BANK"), 10);
  }
  // tracking a video whose last frame is a hair short of its length (the tracker once waited at 99% for ever here)
  const post = (p, body, type = "application/json") => fetch(home + p, { method: "POST", headers: { "Content-Type": type }, body }).then((r) => r.json());
  const ff = exe ? path.join(path.dirname(path.resolve(exe)), "resources", "runtime", "ffmpeg", "bin", "ffmpeg.exe") : "ffmpeg", clip = path.join(tmp, "clip.mp4");
  spawnSync(ff, ["-v", "error", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=2", "-pix_fmt", "yuv420p", clip]);
  const { folder } = await post("/api/upload?name=clip.mp4", fs.readFileSync(clip), "application/octet-stream");
  await post("/api/studio_open", JSON.stringify({ folder }));
  const scene = { version: 1, width: 640, height: 360, fps: 30, duration: 2, layers: [], tracks: [{ id: "smoke1", name: "Wall", mode: "surface", box: [20, 20, 70, 70], corners: [[20, 20], [70, 20], [70, 70], [20, 70]], start: 0, end: 2, ref: 0 }] };
  const { job, error } = await post("/api/scene", JSON.stringify({ action: "track", folder, grab: "studio", scene, track: "smoke1" }));
  let state = error || "";
  await until("tracking finishes", async () => {
    const j = (await fetch(home + "/api/state").then((r) => r.json())).jobs.find((x) => x.id === job);
    state = j ? `${j.status} ${j.percent}% ${j.error || ""}` : state;
    return j?.status === "done";
  }, 45);
  console.log("      " + state);
  const snd = await fetch(`http://127.0.0.1:${PORT + 2}/api/file?key=nope`);
  ok("Sounds answers for a missing file", snd.status === 404);
  await app.evaluate(({ dialog }) => { globalThis.asked = 0; dialog.showMessageBoxSync = () => (globalThis.asked++, 1); });
  await studio.evaluate(() => window.studioTest.edit((S) => (S.layers[0].name = "changed")));
  await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().find((w) => w.webContents.getURL().includes("studio.html")).close());
  await studio.waitForTimeout(500);
  ok("closing with unsaved work asks first, and Stay keeps it open", (await app.evaluate(() => globalThis.asked)) === 1 && !studio.isClosed());
  await app.evaluate(({ dialog }) => { dialog.showMessageBoxSync = () => 0; });
  if (process.argv[3]) await studio.screenshot({ path: process.argv[3] });
  // the export goes last, driven from the app's own side: Playwright loses the page while frames stream out of it
  const inStudio = (js) => app.evaluate(({ BrowserWindow }, js) => BrowserWindow.getAllWindows().find((w) => w.webContents.getURL().includes("studio.html")).webContents.executeJavaScript(js), js);
  await inStudio(`document.getElementById("b-export").click()`);
  await until("export window fills in", () => inStudio(`document.querySelectorAll("#ex-formats input").length > 2`), 15);
  await inStudio(`document.querySelectorAll("#ex-formats input").forEach((i) => (i.checked = ["mov", "webm", "green"].includes(i.value)));
    document.getElementById("ex-dest").value = ${JSON.stringify(out)}; document.getElementById("ex-name").value = "smoke";
    document.getElementById("ex-go").disabled = false; document.getElementById("ex-go").click()`);
  let last = "";
  await until("exports finish", async () => /✓/.test((last = await inStudio(`document.getElementById("toast").textContent`))), 180);
  const files = fs.readdirSync(out).map((f) => `${f} ${(fs.statSync(path.join(out, f)).size / 1024).toFixed(0)} KB`);
  ok("ProRes, green screen and WebM files", files.length === 3 && !files.some((f) => / 0 KB$/.test(f)), files.join(", "));
  ok("no page errors", !errs.length, errs.join(" | "));
} catch (e) {
  ok("smoke test ran to the end", false, e.stack);
} finally {
  await Promise.race([app.close().catch(() => {}), new Promise((r) => setTimeout(r, 15000))]);
  // Playwright can lose the app during the export; its close() then does nothing. Close the windows from outside instead,
  // like pressing their X (the app has to quit by itself: nothing is forced here).
  for (let i = 0; i < 6 && alive(); i++) {
    if (process.platform === "win32") spawnSync("taskkill", ["/PID", String(pid)]);
    else process.kill(pid, "SIGTERM");
    await new Promise((r) => setTimeout(r, 1500));
  }
}
await until("closing it stops the server", async () => !alive() && !(await fetch(home + "/api/state").then(() => true, () => false)), 15);
process.exit();
