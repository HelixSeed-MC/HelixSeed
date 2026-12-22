import { latest, stageUpdate, launchHelper, type Update, type Staged } from "./updates";
import type { UpdateStatus } from "../shared/contracts";
import { preview, terrain, slice } from "./area";
import { app, BrowserWindow, ipcMain, shell } from "electron";
import { execFile, spawn, type ChildProcessWithoutNullStreams } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import type { SeedTarget, AppContext, ScanExit, ScannerProgress, ScanStartRequest, ScanStartResult } from "../shared/contracts";

let mainWindow: BrowserWindow | null = null;
let docsWindow: BrowserWindow | null = null;
let activeProcess: ChildProcessWithoutNullStreams | null = null;
let stdoutRemainder = "";
let stderrRemainder = "";
let scanError = "";
let killTimer: NodeJS.Timeout | null = null;

const isWindows = process.platform === "win32";

let offer: Update | undefined;
let staged: Staged | undefined;
let updateStatus: UpdateStatus | undefined;
let checked = false;

function reportUpdate(phase: UpdateStatus["phase"], percent?: number, error?: string) {
  if (!offer) return;
  const { version, notes, size } = offer;
  updateStatus = { current: app.getVersion(), version, notes, size, phase, percent, error };
  send("update:status", updateStatus);
}

async function checkUpdates() {
  if (!isWindows || process.arch !== "x64" || !app.isPackaged) return;
  if (updateStatus) return send("update:status", updateStatus);
  if (checked) return;
  checked = true;
  try {
    offer = await latest(app.getVersion());
    if (offer) reportUpdate("available");
  } catch (error) {
    // Offline startup must never interrupt a search.
    console.warn("Update check skipped", error);
  }
}

async function restartWhenIdle() {
  if (!staged || !offer || updateStatus?.phase === "restarting") return;
  if (activeProcess) return reportUpdate("waiting");
  reportUpdate("restarting");
  try {
    await launchHelper(staged);
    releaseStandby();
    inspector?.kill();
    terrain.stop();
    slice.stop();
    app.quit();
  } catch (error) {
    console.warn(error);
    reportUpdate("error", undefined, "Windows could not start the updater. Close other copies and retry.");
  }
}

ipcMain.handle("update:install", async event => {
  if (event.sender !== mainWindow?.webContents || !offer ||
      (updateStatus?.phase !== "available" && updateStatus?.phase !== "error")) return;
  reportUpdate("downloading", 0);
  try {
    staged ??= await stageUpdate(offer, path.dirname(process.execPath), percent =>
      reportUpdate(percent === 100 ? "preparing" : "downloading", percent));
    await restartWhenIdle();
  } catch (error) {
    console.warn(error);
    const message = error instanceof Error && error.message === "Checksum mismatch"
      ? "The download failed verification. Your current version is unchanged."
      : "Could not prepare the update. Check your connection, free space and folder permissions.";
    reportUpdate("error", undefined, message);
  }
});

function appRoot(): string {
  if (app.isPackaged) {
    return process.resourcesPath;
  }
  return path.resolve(__dirname, "..", "..", "..");
}

function scannerPath(root = appRoot()): string {
  return path.join(root, "native", isWindows ? "scanner_native.exe" : "scanner_native");
}

function cubiomesPath(root = appRoot()): string {
  return path.join(root, "cubiomes_26.1.2_fork", "lib", isWindows ? "lib.dll" : "lib.so");
}

function iconPath(root = appRoot()): string | undefined {
  const candidate = app.isPackaged
    ? path.join(root, "HelixSeed.png")
    : path.join(root, "ui-ts", "assets", "HelixSeed.png");
  return fs.existsSync(candidate) ? candidate : undefined;
}

function quoteArg(value: string): string {
  if (!/[ \t"]/u.test(value)) {
    return value;
  }
  return `"${value.replace(/\\/gu, "\\\\").replace(/"/gu, '\\"')}"`;
}

function commandLine(program: string, args: string[]): string {
  return [program, ...args].map(quoteArg).join(" ");
}

function send(channel: string, payload: unknown): void {
  if (!mainWindow || mainWindow.isDestroyed()) {
    return;
  }
  mainWindow.webContents.send(channel, payload);
}

function emitStdoutLine(line: string): void {
  const trimmed = line.trim();
  if (!trimmed) {
    return;
  }
  if (trimmed.startsWith("UI_PROGRESS ")) {
    const jsonText = trimmed.slice("UI_PROGRESS ".length).trim();
    try {
      send("scan:progress", JSON.parse(jsonText) as ScannerProgress);
    } catch {
      console.warn("Invalid scanner progress payload");
    }
    return;
  }
  if (trimmed.startsWith("SEED_FOUND ")) {
    send("scan:seed", trimmed.slice("SEED_FOUND ".length).trim());
    return;
  }
  send("scan:line", line);
}

function emitStderrLine(line: string): void {
  send("scan:line", `[stderr] ${line}`);
  const message = line.trim();
  if (message && !message.startsWith("[mixed]") && (!scanError || /^error:/i.test(message))) {
    scanError = message;
  }
}

function emitLines(kind: "stdout" | "stderr", text: string): void {
  const current = kind === "stdout" ? stdoutRemainder + text : stderrRemainder + text;
  const lines = current.split(/\r?\n/u);
  const remainder = lines.pop() ?? "";
  if (kind === "stdout") {
    stdoutRemainder = remainder;
  } else {
    stderrRemainder = remainder;
  }
  for (const line of lines) {
    if (kind === "stdout") {
      if (standby && line === "UI_READY 264") {
        standbyReady = true;
      } else if (standby && line.startsWith("UI_FINISHED ")) {
        // A failed worker exits normally through close, after stderr drains.
        if (line === "UI_FINISHED 0") finishScan(standby, 0, null);
      } else if (activeProcess) {
        emitStdoutLine(line);
      }
    } else if (line.trim()) {
      emitStderrLine(line);
    }
  }
}

function flushRemainders(): void {
  if (stdoutRemainder.trim()) {
    emitStdoutLine(stdoutRemainder);
  }
  if (stderrRemainder.trim()) {
    emitStderrLine(stderrRemainder);
  }
  stdoutRemainder = "";
  stderrRemainder = "";
}

// Keep the GPU context available between compatible desktop searches.
// Only the main process can send a new argv frame. Stop kills the worker
// just as it does a single-use scanner, and an idle worker releases VRAM.
let standby: ChildProcessWithoutNullStreams | null = null;
let standbyReady = false;
let idleTimer: NodeJS.Timeout | undefined;

function supportsStandby(request: ScanStartRequest): boolean {
  const option = (key: string) => {
    const index = request.args.indexOf(key);
    return index >= 0 ? request.args[index + 1] : undefined;
  };
  // The resident worker owns the CUDA context, while each scan builds a
  // fresh placement plan, validation pipeline and result stream.
  const mode = option("--scan-mode");
  return ["26.1","26.1.1","26.1.2","26.2","26.3","26.4","26.4.1"].includes(option("--mc-version") ?? "") && (mode === "placement" || mode === "mixed") &&
    option("--gpu-backend") !== "opencl" && option("--java-cubiomes-validation") !== "strict";
}

function releaseStandby(): void {
  clearTimeout(idleTimer);
  if (standby && standby !== activeProcess) {
    // EOF lets the scanner release its idle Java validator and scratch world.
    standby.stdin.end();
    standby = null;
    standbyReady = false;
  }
}

function scheduleRelease(): void {
  clearTimeout(idleTimer);
  idleTimer = setTimeout(releaseStandby, 120_000);
  idleTimer.unref();
}

function finishScan(child: ChildProcessWithoutNullStreams, code: number | null, signal: NodeJS.Signals | null): void {
  if (child !== activeProcess) return;
  if (killTimer) {
    clearTimeout(killTimer);
    killTimer = null;
  }
  flushRemainders();
  activeProcess = null;
  const exitPayload: ScanExit = { code, signal, stopped: child.killed };
  if (code !== 0 && !child.killed) {
    exitPayload.error = scanError || `Scanner exited unexpectedly (${signal ?? code}).`;
  }
  send("scan:exit", exitPayload);
  if (child === standby) scheduleRelease();
  if (updateStatus?.phase === "waiting") void restartWhenIdle();
}

function spawnScanner(args: string[]): ChildProcessWithoutNullStreams {
  const child = spawn(scannerPath(), args, {
    cwd: appRoot(),
    windowsHide: true,
    env: { ...process.env, SCANNER_CUBIOMES_DLL: cubiomesPath() }
  });
  child.stdout.setEncoding("utf8").on("data", (chunk: string) => {
    if (child === activeProcess || child === standby) emitLines("stdout", chunk);
  });
  child.stderr.setEncoding("utf8").on("data", (chunk: string) => {
    if (child === activeProcess) emitLines("stderr", chunk);
  });
  child.stdin.on("error", () => {
    // Includes a stop racing with a control message.
    if (!child.killed) child.kill();
  });
  child.on("error", (error) => {
    if (child === activeProcess) scanError = `Failed to start scanner: ${error.message}`;
  });
  child.on("close", (code, signal) => {
    if (standby === child) {
      standby = null;
      standbyReady = false;
      clearTimeout(idleTimer);
    }
    finishScan(child, code, signal);
  });
  return child;
}

function prepareStandby(): void {
  if (updateStatus?.phase === "restarting" || !isWindows || activeProcess || standby || process.env.HELIXSEED_DISABLE_STANDBY ||
      !fs.existsSync(scannerPath()) || !fs.existsSync(cubiomesPath())) return;
  standby = spawnScanner(["--desktop-264"]);
  scheduleRelease();
}

function createWindow(): void {
  const root = appRoot();
  mainWindow = new BrowserWindow({
    width: 1480,
    height: 940,
    minWidth: 900,
    minHeight: 620,
    backgroundColor: "#050607",
    icon: iconPath(root),
    title: `HelixSeed ${app.getVersion()}`,
    webPreferences: {
      preload: path.join(__dirname, "..", "preload", "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true
    }
  });

  mainWindow.webContents.on("did-finish-load", checkUpdates);
  mainWindow.on("focus", prepareStandby);
  mainWindow.webContents.once("did-finish-load", prepareStandby);
  if (!app.isPackaged && process.env.VITE_DEV_SERVER_URL) {
    void mainWindow.loadURL(process.env.VITE_DEV_SERVER_URL);
  } else {
    void mainWindow.loadFile(path.join(__dirname, "..", "renderer", "index.html"));
  }

  mainWindow.on("closed", () => {
    mainWindow = null;
  });
}

function createDocsWindow(): void {
  if (docsWindow && !docsWindow.isDestroyed()) {
    if (docsWindow.isMinimized()) {
      docsWindow.restore();
    }
    docsWindow.focus();
    return;
  }

  const root = appRoot();
  docsWindow = new BrowserWindow({
    width: 980,
    height: 820,
    minWidth: 720,
    minHeight: 560,
    backgroundColor: "#080808",
    icon: iconPath(root),
    title: "HelixSeed Documentation",
    parent: mainWindow ?? undefined,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true
    }
  });

  docsWindow.on("closed", () => {
    docsWindow = null;
  });

  if (!app.isPackaged && process.env.VITE_DEV_SERVER_URL) {
    void docsWindow.loadURL(new URL("guide.html", process.env.VITE_DEV_SERVER_URL).toString());
  } else {
    void docsWindow.loadFile(path.join(__dirname, "..", "renderer", "guide.html"));
  }
}

ipcMain.handle("app:get-context", (): AppContext => {
  const root = appRoot();
  const scanner = scannerPath(root);
  return {
    repoRoot: root,
    scannerPath: scanner,
    scannerExists: fs.existsSync(scanner),
    packaged: app.isPackaged
  };
});

ipcMain.handle("app:open-path", async (): Promise<void> => {
  // Always opens the application root, never a renderer-supplied path. shell.openPath
  // hands its target to the OS shell, which on Windows will *launch* executables/scripts.
  // Accepting an arbitrary path here would turn any renderer-side injection into RCE.
  await shell.openPath(appRoot());
});

ipcMain.handle("app:open-external", async (_event, url: string): Promise<void> => {
  if (!/^https?:\/\//iu.test(url)) {
    return;
  }
  await shell.openExternal(url);
});

ipcMain.handle("app:open-docs", (): void => {
  createDocsWindow();
});

// Keep the completed scan available after exit. Inspection must never
// inherit the scan's export path, control channel or seed range.
let inspectionArgs: string[] | undefined;
let inspector: ReturnType<typeof execFile> | undefined;
ipcMain.handle("scan:area", (_event, world:string, target:SeedTarget, version:string, layer:boolean) =>
  preview(appRoot(),world,target,version,layer));
ipcMain.handle("scan:inspect", async (_event, world: string, placement: boolean): Promise<SeedTarget[]> => {
  if (!inspectionArgs || typeof world !== "string" || !/^-?\d{1,20}$/u.test(world)) {
    throw new Error("No matching scan or seed.");
  }
  const root = appRoot();
  if (inspectionArgs.some(v=>["26.1","26.1.1","26.1.2","26.2","26.3","26.4","26.4.1"].includes(v))) terrain.warm(root);
  const args = [...inspectionArgs, "--start", world, "--count", "1",
    placement ? "--inspect-placement" : "--inspect-seed"];
  inspector?.kill();
  const output = await new Promise<string>((resolve, reject) => {
    const child = execFile(scannerPath(root), args, {
      cwd: root, windowsHide: true, timeout: 120000, maxBuffer: 16 * 1024 * 1024,
      encoding: "utf8", env: { ...process.env, SCANNER_CUBIOMES_DLL: cubiomesPath(root) }
    }, (error, stdout, stderr) => {
      if (inspector === child) inspector = undefined;
      if (error) reject(new Error(stderr.trim().split("\n").pop() || "Could not inspect this seed."));
      else resolve(stdout);
    });
    inspector = child;
  });
  const targets = output.split(/\r?\n/u).filter(line => line.startsWith("SEED_TARGET "))
    .map(line => JSON.parse(line.slice("SEED_TARGET ".length)) as SeedTarget);
  if (!targets.length) throw new Error("No matching structure starts were found for this seed.");
  return targets;
});

ipcMain.handle("scan:start", async (_event, request: ScanStartRequest): Promise<ScanStartResult> => {
  if (updateStatus?.phase === "restarting") return { ok: false, error: "Restarting for update." };
  if (activeProcess) {
    return { ok: false, error: "A scan is already running." };
  }

  const root = appRoot();
  const scanner = scannerPath(root);
  const cubiomes = cubiomesPath(root);
  if (!fs.existsSync(scanner)) {
    return { ok: false, error: `Native scanner not found: ${scanner}` };
  }
  if (!fs.existsSync(cubiomes)) {
    return { ok: false, error: `Native cubiomes library not found: ${cubiomes}` };
  }

  const queryDir = path.join(app.getPath("userData"), "queries");
  fs.mkdirSync(queryDir, { recursive: true });
  const queryPath = path.join(queryDir, "active-query.json");
  fs.writeFileSync(queryPath, JSON.stringify(request.query, null, 2), "utf8");

  inspector?.kill();
  inspectionArgs = ["--query-file", queryPath];
  for (const flag of ["--mc-version", "--scan-mode", "--java-cubiomes-validation", "--completeness"]) {
    const i = request.args.indexOf(flag);
    if (i >= 0) inspectionArgs.push(flag, request.args[i + 1]);
  }
  const args = ["--query-file", queryPath, ...request.args, "--control-stdin", "--stream-seeds"];
  scanError = "";

  stdoutRemainder = "";
  stderrRemainder = "";
  const displayCommand = commandLine(scanner, args);
  send("scan:line", `$ ${displayCommand}`);

  if (standby && standbyReady && !standby.killed && standby.exitCode === null && supportsStandby(request)) {
    clearTimeout(idleTimer);
    activeProcess = standby;
    activeProcess.stdin.write(`SCAN ${JSON.stringify(args)}\n`);
  } else {
    releaseStandby();
    activeProcess = spawnScanner(args);
    // After an idle timeout the first scan has its own process. Restore
    // standby after a successful run so subsequent requests can reuse it.
    if (supportsStandby(request)) {
      activeProcess.once("close", code => {
        if (code === 0 && mainWindow && !mainWindow.isDestroyed()) prepareStandby();
      });
    }
  }

  return {
    ok: true,
    command: displayCommand,
    scannerPath: scanner,
    repoRoot: root
  };
});

const CONTROL_COMMANDS = new Set(["pause", "resume", "snapshot"]);

ipcMain.handle("scan:control", (_event, command: "pause" | "resume" | "snapshot"): boolean => {
  if (!activeProcess || activeProcess.killed) {
    return false;
  }
  // Never forward an unvalidated string to the child's stdin control channel.
  if (typeof command !== "string" || !CONTROL_COMMANDS.has(command)) {
    return false;
  }
  activeProcess.stdin.write(`${command}\n`);
  return true;
});

ipcMain.handle("scan:stop", (): boolean => {
  if (!activeProcess || activeProcess.killed) {
    return false;
  }
  // A manual stop discards the context. Warm a fresh one while the user
  // adjusts the next query, without restarting an idle or failed process.
  if (activeProcess === standby) {
    activeProcess.once("close", () => {
      if (mainWindow && !mainWindow.isDestroyed()) prepareStandby();
    });
  }
  activeProcess.kill();
  killTimer = setTimeout(() => {
    if (activeProcess && !activeProcess.killed) {
      activeProcess.kill("SIGKILL");
    }
  }, 3000);
  return true;
});

// Harden every web contents: a renderer (or anything injected into one) must never be
// able to navigate the IPC-privileged window away from our bundled content or spawn an
// uncontrolled child window. External http(s) links are handed to the system browser;
// all other navigations/window.open requests and any <webview> attach are denied.
app.on("web-contents-created", (_event, contents) => {
  contents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//iu.test(url)) {
      void shell.openExternal(url);
    }
    return { action: "deny" };
  });
  contents.on("will-navigate", (event, url) => {
    const devServer = app.isPackaged ? undefined : process.env.VITE_DEV_SERVER_URL;
    if (devServer && url.startsWith(devServer)) {
      return;
    }
    event.preventDefault();
    if (/^https?:\/\//iu.test(url)) {
      void shell.openExternal(url);
    }
  });
  contents.on("will-attach-webview", (event) => {
    event.preventDefault();
  });
});

app.whenReady().then(() => {
  createWindow();
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow();
    }
  });
});

app.on("window-all-closed", () => {
  releaseStandby();
  terrain.stop();
  slice.stop();
  inspector?.kill();
  if (activeProcess && !activeProcess.killed) {
    activeProcess.kill();
  }
  if (process.platform !== "darwin") {
    app.quit();
  }
});
