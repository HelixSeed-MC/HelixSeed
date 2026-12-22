import { contextBridge, ipcRenderer } from "electron";
import type { UpdateStatus, AreaMap, SeedTarget, AppContext, ScanExit, ScannerProgress, ScanStartRequest, ScanStartResult } from "../shared/contracts";

const api = {
  installUpdate: (): Promise<void> => ipcRenderer.invoke("update:install"),
  onUpdate(callback: (status: UpdateStatus) => void) {
    ipcRenderer.on("update:status", (_event, status: UpdateStatus) => callback(status));
  },
  getContext: (): Promise<AppContext> => ipcRenderer.invoke("app:get-context"),
  openPath: (): Promise<void> => ipcRenderer.invoke("app:open-path"),
  openExternal: (url: string): Promise<void> => ipcRenderer.invoke("app:open-external", url),
  openDocs: (): Promise<void> => ipcRenderer.invoke("app:open-docs"),
  startScan: (request: ScanStartRequest): Promise<ScanStartResult> => ipcRenderer.invoke("scan:start", request),
  previewArea: (world:string,target:SeedTarget,version:string,layer:boolean):Promise<AreaMap|string> =>
    ipcRenderer.invoke("scan:area",world,target,version,layer),
  inspectSeed: (world: string, placement: boolean): Promise<SeedTarget[]> =>
    ipcRenderer.invoke("scan:inspect", world, placement),
  stopScan: (): Promise<boolean> => ipcRenderer.invoke("scan:stop"),
  sendControl: (command: "pause" | "resume" | "snapshot"): Promise<boolean> =>
    ipcRenderer.invoke("scan:control", command),
  onProgress: (callback: (payload: ScannerProgress) => void): (() => void) => {
    const listener = (_event: Electron.IpcRendererEvent, payload: ScannerProgress) => callback(payload);
    ipcRenderer.on("scan:progress", listener);
    return () => ipcRenderer.removeListener("scan:progress", listener);
  },
  onLine: (callback: (line: string) => void): (() => void) => {
    const listener = (_event: Electron.IpcRendererEvent, line: string) => callback(line);
    ipcRenderer.on("scan:line", listener);
    return () => ipcRenderer.removeListener("scan:line", listener);
  },
  onSeed: (callback: (seed: string) => void): (() => void) => {
    const listener = (_event: Electron.IpcRendererEvent, seed: string) => callback(seed);
    ipcRenderer.on("scan:seed", listener);
    return () => ipcRenderer.removeListener("scan:seed", listener);
  },
  onExit: (callback: (payload: ScanExit) => void): (() => void) => {
    const listener = (_event: Electron.IpcRendererEvent, payload: ScanExit) => callback(payload);
    ipcRenderer.on("scan:exit", listener);
    return () => ipcRenderer.removeListener("scan:exit", listener);
  }
};

contextBridge.exposeInMainWorld("helixSeed", api);

export type HelixSeedApi = typeof api;
