const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('api', {
  listDisks: () => ipcRenderer.invoke('list-disks'),
  workdir: () => ipcRenderer.invoke('workdir'),
  hasDmg: () => ipcRenderer.invoke('has-dmg'),
  startFlow: (cfg) => ipcRenderer.invoke('start-flow', cfg),
  pkexecConfirm: () => ipcRenderer.invoke('pkexec-confirm'),
  eject: (dev) => ipcRenderer.invoke('eject', dev),
  unmount: (dev) => ipcRenderer.invoke('unmount', dev),
  openFolder: (p) => ipcRenderer.invoke('open-folder', p),
  cleanCache: (dir) => ipcRenderer.invoke('clean-cache', dir),
  saveLog: (text) => ipcRenderer.invoke('save-log', text),
  selectFiles: (kind) => ipcRenderer.invoke('select-files', kind),
  windowClose: () => ipcRenderer.send('win-close'),
  windowMinimize: () => ipcRenderer.send('win-min'),
  windowMaximize: () => ipcRenderer.send('win-max'),
  onLog: (cb) => ipcRenderer.on('log', (_e, msg) => cb(msg)),
  onProgress: (cb) => ipcRenderer.on('progress', (_e, p) => cb(p)),
  systemDark: () => ipcRenderer.invoke('system-dark'),
  onThemeUpdated: (cb) => ipcRenderer.on('theme-updated', (_e, dark) => cb(dark)),
});
