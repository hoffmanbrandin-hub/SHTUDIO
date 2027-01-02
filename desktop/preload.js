// The few things the pages may ask the desktop shell for.
const { contextBridge, ipcRenderer, webFrame, webUtils } = require("electron");
contextBridge.exposeInMainWorld("shtudioDesktop", {
  prompt: (message, value) => ipcRenderer.sendSync("prompt", String(message ?? ""), String(value ?? "")),
  dragSound: (key) => ipcRenderer.send("drag-sound", String(key)),
  update: (what) => ipcRenderer.invoke("update", what),
  pickFolder: (what) => ipcRenderer.invoke("pick-folder", what),
  pathOf: (file) => webUtils.getPathForFile(file), // (a dropped folder)
  question: () => ipcRenderer.invoke("question"),
  answer: (v) => ipcRenderer.send("answer", v),
});
webFrame.executeJavaScript("window.prompt = (m, v) => shtudioDesktop.prompt(m, v); 0");
