// Click the timecode to type a time: 0:00:05:12, 5.4 (seconds) or 162f (frames).
$("tc").title = "Click to go to a time: 0:00:05:12, 5.4 (seconds) or 162f (frames)";
$("tc").onclick = () => {
  const inp = document.createElement("input");
  inp.type = "text";
  inp.value = $("tc").textContent;
  inp.style.cssText = "width:120px;font:600 15px Consolas,monospace";
  $("tc").hidden = true;
  $("tc").after(inp);
  inp.select();
  let over = false;
  const done = (go) => {
    if (over) return;
    over = true;
    const v = inp.value.trim();
    inp.remove();
    $("tc").hidden = false;
    if (!go || !v) return;
    let t;
    if (v.includes(":")) {
      const p = v.split(":").map(Number);
      while (p.length < 4) p.unshift(0);
      t = p[0] * 3600 + p[1] * 60 + p[2] + p[3] / Math.round(fps());
    } else if (/f$/i.test(v)) t = parseFloat(v) / fps();
    else t = parseFloat(v);
    if (Number.isFinite(t)) seek(snap(clamp(t, 0, maxT())));
  };
  inp.onkeydown = (e) => {
    e.stopPropagation();
    if (e.key === "Enter") done(true);
    if (e.key === "Escape") done(false);
  };
  inp.onblur = () => done(true);
};

(async () => {
  if (!FOLDER || !GRAB) return toast("Open a project from the Shtudio launcher.", 0);
  $("where").textContent = `${FOLDER} · ${GRAB}`;
  document.title = `${FOLDER} · Shtudio`; // (each project window says which project it is, in the taskbar)
  const r = await post("/api/scene", { action: "load" });
  if (r.error) return (senderFailed = true), toast("⚠ " + esc(r.error), 0);
  S = r.scene;
  S.layers ||= [];
  S.audio ||= { footage_gain: 1, music: null };
  frames = r.frames;
  video = r.video;
  if (video) {
    // (HEVC needs help from the graphics card: without it there's no picture, or only sound)
    const cant = () => toast("⚠ This window can't play the footage, so it shows blank (often HEVC / H.265 video). Tracking and exports still work. To see it here, record or convert it as H.264.", 0);
    vid.onerror = cant;
    vid.onloadedmetadata = () => vid.videoWidth || cant();
    vid.src = fileUrl(video.file);
  }
  if (video) refreshShotName();
  if (!hasFootage() && S.auto_length === undefined) S.auto_length = true; // older blank scenes too
  syncLength();
  document.body.classList.toggle("nofootage", !hasFootage()); // (a blank scene: no footage toggle or Dim)
  buildMenus(); // (footage-only menu items show or hide)
  fitTimeline();
  $("b-font").hidden = !r.fontsheet;
  if (r.fontsheet && !r.saved)
    toast("Font sheet: write one character per box with the pen (zoom in with the wheel). Save as you go, then Build font (top right).", 9000);
  $("p-wv").textContent = (+$("p-width").value).toFixed(2) + "%";
  if (!r.saved) $("status").textContent = "new scene";
  if (SENDER) {
    if (r.unsaved) return (senderFailed = true), toast("it has unsaved work from earlier: open it, recover or drop that, then send again.", 0);
    fitCanvas();
    return (senderReady = true);
  }
  preload(0, 30);
  fitCanvas();
  refreshAll();
  loadSound();
  postJSON("/api/styles", { action: "list" }).then((r) => {
    userStyles = r.styles || {};
    renderProps();
  });
  if (!r.unsaved) findDolly();
  if (r.unsaved)
    toast(
      `Found unsaved work from ${clock(r.unsaved.time)} (${r.unsaved.layers} layers). <a href="#" id="rec-yes">Recover it</a><a href="#" id="rec-no">Keep the saved version</a>`,
      0,
    );
})();
document.addEventListener("click", (e) => {
  if (e.target.id === "rec-yes" || e.target.id === "rec-no") {
    e.preventDefault();
    $("toast").hidden = true;
    if (e.target.id === "rec-yes") recover();
  }
});
