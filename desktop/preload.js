const { contextBridge, ipcRenderer } = require('electron')

contextBridge.exposeInMainWorld('aliceDesktop', {
  isDesktop: true,
  getInfo: () => ipcRenderer.invoke('desktop:get-info'),
  restartBackend: () => ipcRenderer.invoke('desktop:restart-backend'),
  openDataDir: () => ipcRenderer.invoke('desktop:open-data-dir'),
})
