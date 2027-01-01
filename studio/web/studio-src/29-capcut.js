
// ------------------------------------------------------------------ 29. Send to CapCut
// Pick the CapCut project (one you have, or a new one) and send this shot, or all shots in the order of the strip,
// each after the last clip on the project's main track. The project is remembered for this video.
// "All shots": every shot is drawn by its own hidden copy of this page (?send=1), one at a time.
const ccDlg = $("ccdlg"), ccKey = `vg-capcut:${FOLDER}`;
let ccList = [], ccPick = null; // the picked project's id, or null = a new one
const ccAgo = (s) => {
  const d = (Date.now() / 1000 - s) / 86400;
  return d < 1 / 24 ? "just now" : d < 1 ? `${Math.round(d * 24)} h ago` : d < 30 ? `${Math.round(d)} d ago` : new Date(s * 1000).toLocaleDateString();
};
async function openCapcut(all = false) {
  if (rendering) return toast("Already rendering: press Esc to cancel it first.");
  const r = await post("/api/scene", { action: "capcut_projects" });
  if (r.error) return toast("⚠ " + esc(r.error), 6000);
  ccList = r.projects;
  const last = store.get(ccKey);
  ccPick = ccList.some((p) => p.id === last) ? last : null;
  const n = video && shotInfo ? shotInfo.shots.length : 1;
  $("cc-scope").hidden = n < 2;
  $("cc-alln").textContent = n;
  $((all && n > 1) ? "cc-all" : "cc-one").checked = true;
  $("cc-find").value = "";
  $("cc-name").value = FOLDER.replace(/\s*\((my video|studio)\)$/, "").replace(/\s*\[[^\]]*\]$/, "").slice(0, 50);
  renderCc();
  ccDlg.showModal();
  $("cc-list").querySelector(".on")?.scrollIntoView({ block: "nearest" });
  if (ccPick) $("cc-go").focus();
  else $("cc-find").focus();
}
function renderCc() {
  const q = $("cc-find").value.trim().toLowerCase();
  const row = (id, pic, name, sub) =>
    `<button type="button" role="radio" aria-checked="${ccPick === id}" class="ccp ${ccPick === id ? "on" : ""}" data-id="${esc(id ?? "")}">${pic}<span><b>${esc(name)}</b><small>${esc(sub)}</small></span></button>`;
  const show = ccList.filter((p) => !q || p.name.toLowerCase().includes(q) || p.id.toLowerCase().includes(q));
  $("cc-list").innerHTML =
    row(null, `<i class="ccpic">＋</i>`, "New project", "Makes a new CapCut project") +
    show
      .map((p) => row(p.id, p.cover ? `<img class="ccpic" loading="lazy" alt="" src="/api/capcut_cover?id=${encodeURIComponent(p.id)}&v=${Math.round(p.modified)}">` : `<i class="ccpic"></i>`,
        p.name, `${p.duration ? fmtSrc(p.duration) + " long · " : ""}edited ${ccAgo(p.modified)}${p.open ? " · open in CapCut: close it there first" : ""}`))
      .join("") +
    (q && !show.length ? `<p class="hint">No project with that name.</p>` : "");
  $("cc-list").querySelectorAll(".ccp").forEach((b) => {
    b.onclick = () => ((ccPick = b.dataset.id || null), renderCc(), (ccPick ? $("cc-go") : $("cc-name")).focus());
    b.ondblclick = () => $("cc-go").click();
  });
  $("cc-newrow").hidden = !!ccPick;
  const all = $("cc-all").checked && !$("cc-scope").hidden;
  $("cc-go").textContent = all ? `Send ${shotInfo.shots.length} shots` : "Send this shot";
  $("cc-note").textContent = ccPick
    ? `Goes after the last clip on the main track${all ? ", in the order of your shots" : ""}. Nothing already in the project is changed.`
    : all ? "All shots go in, one after another, in the order of your shots." : "";
}
$("cc-find").oninput = renderCc;
$("cc-one").onchange = $("cc-all").onchange = renderCc;
$("cc-cancel").onclick = () => ccDlg.close();
$("cc-form").onsubmit = (e) => {
  e.preventDefault();
  const all = $("cc-all").checked && !$("cc-scope").hidden;
  // (a new project under the name of one you have would become "name 2": the one you have is meant)
  const same = !ccPick && ccList.find((p) => p.name.toLowerCase() === $("cc-name").value.trim().toLowerCase());
  if (same) {
    ccPick = same.id;
    renderCc();
    $("cc-note").textContent = `You already have “${same.name}”, so it's picked now. Press Send to add to it, or pick New project and type another name.`;
    return;
  }
  ccDlg.close();
  const to = ccPick ? { into: ccPick } : { name: $("cc-name").value.trim() || FOLDER };
  if (all) sendAllShots(to);
  else sendShot(to);
};
// what the toast says once it's in, with Undo when it went into a project you had
function ccDone(r, text) {
  store.set(ccKey, r.project);
  toast(`✓ ${esc(text)} · open it in CapCut to see it.${r.backup ? ` <a href="#" id="cc-undo">Undo</a>` : ""}`, 0);
  if ($("cc-undo"))
    $("cc-undo").onclick = async (e) => {
      e.preventDefault();
      const u = await post("/api/scene", { action: "capcut_undo", project: r.project, backup: r.backup });
      toast(u.error ? "⚠ " + esc(u.error) : `“${esc(r.project)}” is back as it was before.`, 7000);
    };
}
async function sendShot(to) {
  lastSent = null;
  await renderInPage("capcut", "Drawing the CapCut overlay", to);
  if (lastSent?.project) ccDone(lastSent, lastSent.message);
}
async function sendAllShots(to) {
  if (rendering) return toast("Already rendering: press Esc to cancel it first.");
  stop();
  const me = (rendering = { cancel: false });
  let sent = 0, last = null, kept = null, err = "";
  try {
    if (dirty) await save();
    if (dirty) throw new Error("Couldn't save this shot first.");
    const shots = shotInfo.shots;
    for (const [i, s] of shots.entries()) {
      if (me.cancel) throw new Error("Cancelled.");
      const head = `Shot ${i + 1} of ${shots.length} (${esc(s.name)})`;
      toast(`${head}: opening… <a href="#" id="rd-cancel">Cancel</a>`, 0);
      const r = await sendByCopy(s.grab, last ? { into: last, backup: false, kept } : to, me, (m) => toast(`${head}: ${m}`, 0));
      if (r.error) throw new Error(`${s.name}: ${r.error}`);
      sent++;
      last = r.project;
      kept ||= r.backup;
    }
  } catch (e) {
    err = e.message || String(e);
  }
  rendering = null;
  restrip();
  if (!sent) return toast("⚠ " + esc(err), 0);
  ccDone({ project: last, backup: kept }, err ? `${sent} shot${sent > 1 ? "s" : ""} went into “${last}”, then it stopped: ${err}` : `${sent} shots in order in “${last}”`);
}
function sendByCopy(grab, to, me, say) {
  return new Promise((ok) => {
    const f = document.createElement("iframe");
    f.className = "sender";
    f.tabIndex = -1;
    f.setAttribute("aria-hidden", "true");
    let over = false, started = false;
    const t0 = Date.now();
    const done = (r) => {
      if (over) return;
      over = true;
      clearInterval(poll);
      f.remove();
      ok(r);
    };
    const poll = setInterval(async () => {
      const w = f.contentWindow?.shotSender;
      if (me.cancel) return started ? w.cancel() : done({ error: "Cancelled." });
      if (started) return say(w.progress());
      if (w?.ready()) {
        started = true;
        try {
          done(await w.send(to));
        } catch (e) {
          done({ error: String(e?.message || e) });
        }
      } else if (w?.failed() || Date.now() - t0 > 60000) done({ error: w?.progress() || "it didn't open." });
    }, 150);
    f.src = `studio.html?folder=${encodeURIComponent(FOLDER)}&grab=${encodeURIComponent(grab)}&send=1`;
    document.body.append(f);
  });
}
// the hidden copy's side
if (SENDER)
  window.shotSender = {
    ready: () => senderReady,
    failed: () => senderFailed,
    progress: () => $("toast").innerHTML.replace(/^⚠ /, ""),
    cancel: () => rendering && (rendering.cancel = true),
    send: async (to) => {
      lastSent = null;
      await renderInPage("capcut", "drawing", to);
      return lastSent?.project ? lastSent : { error: $("toast").textContent.replace(/^⚠ /, "") || "it couldn't be sent." };
    },
  };

// ---- drag a shot along the strip to change the order (mouse or pen; on touch: right-click / long-press ▸ Move)
async function moveShot(grab, to) {
  const order = shotInfo.shots.map((x) => x.grab), from = order.indexOf(grab);
  if (from < 0 || to === from || to < 0 || to >= order.length) return;
  order.splice(to, 0, ...order.splice(from, 1));
  shotInfo.shots.sort((a, b) => order.indexOf(a.grab) - order.indexOf(b.grab)); // (shown right away)
  renderStrip();
  const r = await post("/api/scene", { action: "shot_order", order });
  if (r.error) return toast("⚠ " + esc(r.error)), refreshShotName();
  if (wins.get("shots")?.isOpen()) fillShots();
}
let shotDrag = null; // {grab, el, x, id, on, to}
strip.addEventListener("pointerdown", (e) => {
  const el = e.target.closest(".shot[data-grab]");
  if (el && e.button === 0 && e.pointerType !== "touch" && shotInfo.shots.length > 1) shotDrag = { el, grab: el.dataset.grab, x: e.clientX, id: e.pointerId, on: false, to: -1 };
});
addEventListener("pointermove", (e) => {
  const d = shotDrag;
  if (!d || e.pointerId !== d.id) return;
  if (!d.on && Math.abs(e.clientX - d.x) < 6) return;
  const all = [...strip.querySelectorAll(".shot[data-grab]")], box = strip.querySelector(".shots"), b = box.getBoundingClientRect();
  if (!d.on) {
    d.on = true;
    d.from = all.indexOf(d.el);
    d.el.classList.add("drag");
    document.body.classList.add("shotdrag");
  }
  if (e.clientX < b.left + 30) box.scrollLeft -= 14; // (more shots than fit)
  if (e.clientX > b.right - 30) box.scrollLeft += 14;
  let gap = all.findIndex((x) => e.clientX < x.getBoundingClientRect().left + x.offsetWidth / 2);
  if (gap < 0) gap = all.length;
  all.forEach((x, i) => (x.classList.toggle("before", i === gap), x.classList.toggle("after", gap === all.length && i === gap - 1)));
  d.to = gap > d.from ? gap - 1 : gap;
});
function endShotDrag(keep) {
  const d = shotDrag;
  shotDrag = null;
  if (!d?.on) return;
  document.body.classList.remove("shotdrag");
  strip.querySelectorAll(".shot").forEach((x) => x.classList.remove("drag", "before", "after"));
  strip.addEventListener("click", (e) => (e.stopPropagation(), e.preventDefault()), { capture: true, once: true }); // (the drop isn't a click)
  setTimeout(() => strip.dispatchEvent(new Event("click")), 0); // (…and if no click came, don't eat the next one)
  if (keep) moveShot(d.grab, d.to);
}
addEventListener("pointerup", (e) => shotDrag && e.pointerId === shotDrag.id && endShotDrag(true));
addEventListener("pointercancel", () => endShotDrag(false));
addEventListener("keydown", (e) => e.key === "Escape" && shotDrag && endShotDrag(false));
