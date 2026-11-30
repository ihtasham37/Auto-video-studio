import type { LocalBackupEntry, VaultSyncResult } from "./vault-sync";

// eslint-disable-next-line @typescript-eslint/no-require-imports
const { contextBridge, ipcRenderer } = require("electron") as {
  contextBridge: {
    exposeInMainWorld: (key: string, api: unknown) => void;
  };
  ipcRenderer: {
    invoke: (channel: string, ...args: unknown[]) => Promise<unknown>;
    on: (channel: string, listener: (_event: unknown, payload: unknown) => void) => void;
    removeListener: (channel: string, listener: (_event: unknown, payload: unknown) => void) => void;
  };
};

export interface DesktopSyncConfig {
  backendUrl: string;
  autoSyncEnabled: boolean;
  syncSnapshots: boolean;
  syncIntervalSec: number;
}

export interface DesktopVaultInfo {
  isDesktop: true;
  version: string;
  vaultDir: string;
  config: DesktopSyncConfig;
  lastSync: VaultSyncResult | null;
  syncing: boolean;
}

const desktopBridge = {
  getInfo: (): Promise<DesktopVaultInfo> =>
    ipcRenderer.invoke("docustudio:get-info") as Promise<DesktopVaultInfo>,

  setSyncConfig: (partial: Partial<DesktopSyncConfig>): Promise<DesktopVaultInfo> =>
    ipcRenderer.invoke("docustudio:set-sync-config", partial) as Promise<DesktopVaultInfo>,

  syncNow: (backendUrl?: string, includeSnapshotBackup = true): Promise<VaultSyncResult> =>
    ipcRenderer.invoke(
      "docustudio:sync-now",
      backendUrl,
      includeSnapshotBackup
    ) as Promise<VaultSyncResult>,

  listLocalBackups: (): Promise<LocalBackupEntry[]> =>
    ipcRenderer.invoke("docustudio:list-local-backups") as Promise<LocalBackupEntry[]>,

  restoreBackupToBackend: (
    backendUrl: string,
    filename?: string
  ): Promise<Record<string, unknown>> =>
    ipcRenderer.invoke(
      "docustudio:restore-backup-to-backend",
      backendUrl,
      filename
    ) as Promise<Record<string, unknown>>,

  openVaultFolder: (): Promise<{ ok: boolean; path: string }> =>
    ipcRenderer.invoke("docustudio:open-vault-folder") as Promise<{ ok: boolean; path: string }>,

  onSyncStatus: (callback: (status: DesktopVaultInfo) => void): (() => void) => {
    const handler = (_event: unknown, payload: unknown) => {
      callback(payload as DesktopVaultInfo);
    };
    ipcRenderer.on("docustudio:sync-status", handler);
    return () => ipcRenderer.removeListener("docustudio:sync-status", handler);
  },
};

contextBridge.exposeInMainWorld("docustudioDesktop", desktopBridge);
