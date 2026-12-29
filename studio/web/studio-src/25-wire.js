
// ------------------------------------------------------------------ 25. the FX & Assets and Graph windows
// The two panels (23, 24) mounted in the window manager (22): docked, floating or popped out on a second screen.
const fxEl = document.createElement("div");
const fxWin = makeWin({ id: "fx", title: "FX & Assets", key: "F3", icon: "fx", dock: "left", w: 360, h: 560, body: fxEl,
  onShow: () => (fxEl.firstChild ? refreshFxBrowser() : buildFxBrowser(fxEl)) });
addWinRefresh((why) => why !== "seek" && refreshFxBrowser(), "fx"); // (nothing in it depends on the playhead)
const grEl = document.createElement("div");
const grWin = makeWin({ id: "graph", title: "Graph", key: "F4", icon: "curve", dock: "float", w: 760, h: 340, body: grEl,
  onShow: () => (grEl.firstChild ? refreshGraph() : buildGraph(grEl)) });
addWinRefresh(() => refreshGraph(), "graph");
// left open last time: the layout puts them back on load without "showing" them, so fill them in here (they were empty)
if (fxWin.isOpen()) buildFxBrowser(fxEl);
if (grWin.isOpen()) buildGraph(grEl);
