import { spawn, type ChildProcess } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import path from "node:path";
import { LocalVaultSync, validateBackendUrl, type VaultSyncResult } from "./vault-sync";

// eslint-disable-next-line @typescript-eslint/no-require-imports
const electron = require("electron") as {
  app: {
    getName: () => string;
    getVersion: () => string;
    getPath: (name: string) => string;
    isPackaged: boolean;
    commandLine: { appendSwitch: (sw: string, val?: string) => void };
    whenReady: () => Promise<void>;
    quit: () => void;
    on: (event: string, cb: (...args: unknown[]) => void) => void;
  };
  BrowserWindow: new (opts: Record<string, unknown>) => {
    loadURL: (url: string) => Promise<void>;
    isDestroyed: () => boolean;
    webContents: {
      send: (channel: string, payload: unknown) => void;
      setWindowOpenHandler: (fn: (details: { url: string }) => { action: "deny" | "allow" }) => void;
    };
    on: (event: string, cb: () => void) => void;
  };
  ipcMain: {
    handle: (channel: string, listener: (_event: unknown, ...args: unknown[]) => Promise<unknown> | unknown) => void;
  };
  shell: {
    openExternal: (url: string) => Promise<void>;
    openPath: (targetPath: string) => Promise<string>;
  };
};

const { app, BrowserWindow, ipcMain, shell } = electron;

// 4 GB RAM optimizations: cap renderer V8 heap and keep idle memory low
app.commandLine.appendSwitch("js-flags", "--max-old-space-size=256");

interface SyncConfig {
  backendUrl: string;
  autoSyncEnabled: boolean;
  syncSnapshots: boolean;
  syncIntervalSec: number;
}

const DEFAULT_CONFIG: SyncConfig = {
  backendUrl: "",
  autoSyncEnabled: true,
  syncSnapshots: true,
  syncIntervalSec: 45,
};

let mainWindow: InstanceType<typeof BrowserWindow> | null = null;
let nextServerProc: ChildProcess | null = null;
let syncTimer: NodeJS.Timeout | null = null;
let isSyncing = false;
let lastSyncResult: VaultSyncResult | null = null;
let syncConfig: SyncConfig = { ...DEFAULT_CONFIG };
const vault = new LocalVaultSync();

function configFilePath(): string {
  return path.join(app.getPath("userData"), "vault-config.json");
}

function loadSyncConfig(): SyncConfig {
  try {
    const raw = fs.readFileSync(configFilePath(), "utf8");
    const parsed = JSON.parse(raw) as Partial<SyncConfig>;
    let validatedUrl = "";
    if (parsed.backendUrl) {
      try {
        validatedUrl = validateBackendUrl(parsed.backendUrl);
      } catch {
        validatedUrl = "";
      }
    }
    return {
      backendUrl: validatedUrl,
      autoSyncEnabled: parsed.autoSyncEnabled ?? true,
      syncSnapshots: parsed.syncSnapshots ?? true,
      syncIntervalSec: Math.min(300, Math.max(15, Number(parsed.syncIntervalSec) || 45)),
    };
  } catch {
    return { ...DEFAULT_CONFIG };
  }
}

function saveSyncConfig(next: SyncConfig): void {
  fs.mkdirSync(path.dirname(configFilePath()), { recursive: true });
  fs.writeFileSync(configFilePath(), JSON.stringify(next, null, 2), "utf8");
}

function currentStatusPayload() {
  return {
    isDesktop: true as const,
    version: app.getVersion(),
    vaultDir: vault.vaultDir,
    config: syncConfig,
    lastSync: lastSyncResult,
    syncing: isSyncing,
  };
}

function broadcastStatus(): void {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send("docustudio:sync-status", currentStatusPayload());
  }
}

async function runVaultSync(backendUrlOverride?: string, includeSnapshot?: boolean): Promise<VaultSyncResult> {
  const targetUrl = validateBackendUrl(backendUrlOverride || syncConfig.backendUrl);
  if (isSyncing) {
    if (lastSyncResult) return lastSyncResult;
    throw new Error("A vault sync is already in progress.");
  }
  isSyncing = true;
  broadcastStatus();
  try {
    const res = await vault.syncAllAndSnapshot(targetUrl, {
      includeSnapshotBackup: includeSnapshot ?? syncConfig.syncSnapshots,
      maxLocalBackups: 5,
    });
    lastSyncResult = res;
    return res;
  } finally {
    isSyncing = false;
    broadcastStatus();
  }
}

function restartAutoSyncTimer(): void {
  if (syncTimer) {
    clearInterval(syncTimer);
    syncTimer = null;
  }
  if (!syncConfig.autoSyncEnabled || !syncConfig.backendUrl) {
    return;
  }
  const ms = Math.max(15, syncConfig.syncIntervalSec) * 1000;
  syncTimer = setInterval(() => {
    if (!isSyncing && syncConfig.backendUrl) {
      void runVaultSync(syncConfig.backendUrl, syncConfig.syncSnapshots).catch(() => {
        // Silent retry on next interval if Kaggle session is temporarily offline
      });
    }
  }, ms);
}

function findFreePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.unref();
    srv.on("error", reject);
    srv.listen(0, "127.0.0.1", () => {
      const addr = srv.address();
      srv.close(() => {
        if (addr && typeof addr === "object") {
          resolve(addr.port);
        } else {
          reject(new Error("Could not allocate local port"));
        }
      });
    });
  });
}

function resolveFrontendStandaloneRoot(): string {
  const electronResourcesPath = (process as NodeJS.Process & { resourcesPath?: string }).resourcesPath || "";
  const resourcesBase = app.isPackaged
    ? path.join(electronResourcesPath, "frontend-standalone")
    : path.resolve(__dirname, "..", "resources", "frontend-standalone");
  if (fs.existsSync(path.join(resourcesBase, "server.js"))) {
    return resourcesBase;
  }
  const nested = path.join(resourcesBase, "frontend");
  if (fs.existsSync(path.join(nested, "server.js"))) {
    return nested;
  }
  throw new Error(`Standalone Next.js server.js not found under ${resourcesBase}`);
}

async function waitForLocalServer(port: number): Promise<void> {
  for (let i = 0; i < 60; i++) {
    const ready = await new Promise<boolean>((resolve) => {
      const req = http.get(`http://127.0.0.1:${port}/`, (res) => {
        res.resume();
        resolve(res.statusCode !== undefined && res.statusCode < 500);
      });
      req.on("error", () => resolve(false));
      req.setTimeout(1000, () => {
        req.destroy();
        resolve(false);
      });
    });
    if (ready) return;
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error("Timed out waiting for local Next.js standalone UI server.");
}

async function startFrontendServer(): Promise<string> {
  const devOverrideUrl = process.env.DOCUSTUDIO_DESKTOP_DEV_URL;
  if (devOverrideUrl) {
    return validateBackendUrl(devOverrideUrl);
  }

  const standaloneRoot = resolveFrontendStandaloneRoot();
  const port = await findFreePort();

  nextServerProc = spawn(process.execPath, [path.join(standaloneRoot, "server.js")], {
    cwd: standaloneRoot,
    windowsHide: true,
    env: {
      ...process.env,
      ELECTRON_RUN_AS_NODE: "1",
      NODE_ENV: "production",
      HOSTNAME: "127.0.0.1",
      PORT: String(port),
    },
    stdio: "ignore",
  });

  await waitForLocalServer(port);
  return `http://127.0.0.1:${port}`;
}

function registerIpcHandlers(): void {
  ipcMain.handle("docustudio:get-info", () => currentStatusPayload());

  ipcMain.handle("docustudio:set-sync-config", (_evt, partialRaw) => {
    const partial = (partialRaw || {}) as Partial<SyncConfig>;
    let nextUrl = syncConfig.backendUrl;
    if (typeof partial.backendUrl === "string") {
      nextUrl = partial.backendUrl.trim() ? validateBackendUrl(partial.backendUrl) : "";
    }
    syncConfig = {
      backendUrl: nextUrl,
      autoSyncEnabled:
        typeof partial.autoSyncEnabled === "boolean"
          ? partial.autoSyncEnabled
          : syncConfig.autoSyncEnabled,
      syncSnapshots:
        typeof partial.syncSnapshots === "boolean"
          ? partial.syncSnapshots
          : syncConfig.syncSnapshots,
      syncIntervalSec: Math.min(
        300,
        Math.max(15, Number(partial.syncIntervalSec ?? syncConfig.syncIntervalSec) || 45)
      ),
    };
    saveSyncConfig(syncConfig);
    restartAutoSyncTimer();
    broadcastStatus();
    return currentStatusPayload();
  });

  ipcMain.handle("docustudio:sync-now", async (_evt, urlArg, snapshotArg) => {
    const urlStr = typeof urlArg === "string" && urlArg.trim() ? urlArg : syncConfig.backendUrl;
    return runVaultSync(urlStr, typeof snapshotArg === "boolean" ? snapshotArg : true);
  });

  ipcMain.handle("docustudio:list-local-backups", () => vault.listLocalBackups());

  ipcMain.handle("docustudio:restore-backup-to-backend", async (_evt, urlArg, fileArg) => {
    const targetUrl = validateBackendUrl(
      typeof urlArg === "string" && urlArg.trim() ? urlArg : syncConfig.backendUrl
    );
    const filename = typeof fileArg === "string" && fileArg.trim() ? fileArg : undefined;
    return vault.uploadAndRestoreBackup(targetUrl, filename);
  });

  ipcMain.handle("docustudio:open-vault-folder", async () => {
    await shell.openPath(vault.vaultDir);
    return { ok: true, path: vault.vaultDir };
  });
}

app.whenReady().then(async () => {
  syncConfig = loadSyncConfig();
  registerIpcHandlers();
  restartAutoSyncTimer();

  const uiUrl = await startFrontendServer();

  mainWindow = new BrowserWindow({
    width: 1360,
    height: 860,
    minWidth: 960,
    minHeight: 640,
    title: "DocuStudio_AI — Studio & Local Vault",
    backgroundColor: "#080A10",
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      backgroundThrottling: true,
    },
  });

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    try {
      const parsed = new URL(url);
      if (parsed.protocol === "https:" || parsed.protocol === "http:") {
        void shell.openExternal(url);
      }
    } catch {
      // Block malformed external URLs
    }
    return { action: "deny" };
  });

  await mainWindow.loadURL(uiUrl);

  mainWindow.on("closed", () => {
    mainWindow = null;
  });
});

app.on("before-quit", () => {
  if (syncTimer) {
    clearInterval(syncTimer);
    syncTimer = null;
  }
  if (nextServerProc && !nextServerProc.killed) {
    nextServerProc.kill();
    nextServerProc = null;
  }
});

app.on("window-all-closed", () => {
  app.quit();
});
