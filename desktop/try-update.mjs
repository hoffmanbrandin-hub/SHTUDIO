// Does updating really work? Installs one build, points it at a newer one, presses "Update" on the home page and
// waits for the newer version to be installed and running.   node try-update.mjs <old dist> <new dist>   (Windows)
import { _electron as electron } from "playwright-core";
import { spawnSync } from "child_process";
import fs from "fs";
import http from "http";
import os from "os";
import path from "path";

const [oldDist, newDist] = process.argv.slice(2).map((d) => path.resolve(d));
const setup = fs.readdirSync(oldDist).find((f) => /^Shtudio-Setup-.*\.exe$/.test(f));
const next = /version: (.+)/.exec(fs.readFileSync(path.join(newDist, "latest.yml"), "utf-8"))[1].trim();
const feed = http.createServer((q, r) => {
  const f = path.join(newDist, path.basename(decodeURIComponent(q.url.split("?")[0])));
  if (!fs.existsSync(f)) return r.writeHead(404).end();
  const size = fs.statSync(f).size, m = /bytes=(\d+)-(\d*)$/.exec(q.headers.range || "");
  const a = m ? +m[1] : 0, b = m && m[2] ? +m[2] : size - 1;
  r.writeHead(m ? 206 : 200, { "Content-Length": b - a + 1, ...(m ? { "Content-Range": `bytes ${a}-${b}/${size}` } : {}) });
  fs.createReadStream(f, { start: a, end: b }).pipe(r);
});
await new Promise((ok) => feed.listen(8790, "127.0.0.1", ok));
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (what, fn, secs) => {
  for (const end = Date.now() + secs * 1000; Date.now() < end; await wait(1000)) {
    const v = await Promise.resolve().then(fn).catch(() => null);
    if (v) return console.log("ok    " + what, v === true ? "" : v), v;
  }
  throw new Error(`${what}: not within ${secs} s`);
};
let code = 0;
try {
  spawnSync(path.join(oldDist, setup), ["/S"], { stdio: "inherit" });
  const dir = path.join(process.env.LOCALAPPDATA, "Programs"), exe = await until("installs", () => fs.readdirSync(dir).map((d) => path.join(dir, d, "Shtudio.exe")).find((f) => fs.existsSync(f)), 120);
  const lib = fs.mkdtempSync(path.join(os.tmpdir(), "shtudio-upd-"));
  const app = await electron.launch({ executablePath: exe, args: [], env: { ...process.env, SHTUDIO_UPDATE_URL: "http://127.0.0.1:8790", SHTUDIO_LIBRARY: lib } });
  const old = await app.evaluate(({ app }) => app.getVersion());
  const page = await app.firstWindow();
  await page.waitForURL("http://127.0.0.1:8766/**", { timeout: 60000 });
  await until(`${old} finds and downloads ${next}`, async () => (await page.evaluate(() => window.shtudioDesktop.update())).step === "ready", 240);
  await page.waitForSelector("#upd:not([hidden])");
  console.log("ok    the button says:", await page.textContent("#upd"));
  await page.evaluate(() => document.getElementById("startdlg").close());
  await page.click("#upd").catch(() => {});
  // the installer's progress window: seen while it works, and photographed (into the log: "SHOT <base64 jpg>" lines)
  let seen = "";
  const look = () => {
    const r = spawnSync("powershell", ["-NoProfile", "-c", `$w = Get-Process | Where-Object { $_.MainWindowHandle -ne 0 -and $_.ProcessName -match 'setup|installer|shtudio' -and $_.Path -ne '${exe}' };
      if ($w) { Add-Type -AssemblyName System.Windows.Forms, System.Drawing; $b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds;
        $i = New-Object System.Drawing.Bitmap $b.Width, $b.Height; $g = [System.Drawing.Graphics]::FromImage($i); $g.CopyFromScreen(0, 0, 0, 0, $i.Size);
        $m = New-Object System.IO.MemoryStream; $i.Save($m, [System.Drawing.Imaging.ImageFormat]::Jpeg);
        "$($w[0].ProcessName) '$($w[0].MainWindowTitle)'|" + [Convert]::ToBase64String($m.ToArray()) }`], { encoding: "utf-8", maxBuffer: 64e6 });
    const [name, pic] = r.stdout.trim().split("|");
    if (pic) (seen = name), fs.writeFileSync("update-window.jpg", Buffer.from(pic, "base64"));
    return !!pic;
  };
  await until("a progress window shows while it updates", () => look() && seen, 60);
  await wait(2500);
  look();
  for (const part of fs.readFileSync("update-window.jpg").toString("base64").match(/.{1,3000}/g)) console.log("SHOT " + part); // (short lines: the log cuts a huge one off, and all after it)
  const ver = () => spawnSync("powershell", ["-NoProfile", "-c", `(Get-Item '${exe}').VersionInfo.ProductVersion`], { encoding: "utf-8" }).stdout.trim();
  await until("the newer version is installed", () => ver().startsWith(next) && ver(), 180);
  await until("and opened again by itself, with its server", async () => (await fetch("http://127.0.0.1:8766/api/state")).ok, 90);
} catch (e) {
  console.log("FAIL  " + e.stack);
  code = 1;
}
spawnSync("taskkill", ["/F", "/T", "/IM", "Shtudio.exe"]);
process.exit(code);
