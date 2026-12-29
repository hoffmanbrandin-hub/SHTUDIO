// The few things the pages may ask the desktop shell for.
const { contextBridge, ipcRenderer, webFrame } = require("electron");
contextBridge.exposeInMainWorld("shtudioDesktop", {
  prompt: (message, value) => ipcRenderer.sendSync("prompt", String(message ?? ""), String(value ?? "")),
  dragSound: (key) => ipcRenderer.send("drag-sound", String(key)),
  question: () => ipcRenderer.invoke("question"),
  answer: (v) => ipcRenderer.send("answer", v),
});
webFrame.executeJavaScript("window.prompt = (m, v) => shtudioDesktop.prompt(m, v); 0");
