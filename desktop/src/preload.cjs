const { contextBridge, ipcRenderer } = require('electron');

// the same window shows her dashboard later, and a page from a server gets none of this
if (window.location.protocol === 'file:') {
    contextBridge.exposeInMainWorld('app', {
        ask: (what) => ipcRenderer.invoke('app', what),
        onState: (tell) => ipcRenderer.on('state', (_event, state) => tell(state)),
    });
}
