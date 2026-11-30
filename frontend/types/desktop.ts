export interface DesktopSyncConfig {
  backendUrl: string;
  autoSyncEnabled: boolean;
  syncSnapshots: boolean;
  syncIntervalSec: number;
}

export interface DesktopVaultSyncResult {
  synced_at: string;
  vault_dir: string;
  projects_scanned: number;
  files_downloaded: number;
  files_skipped_cached: number;
  scripts_written: number;
  backup_downloaded: string | null;
  errors: string[];
}

export interface DesktopLocalBackupEntry {
  filename: string;
  path: string;
  size_bytes: number;
  modified_at: string;
}

export interface DesktopVaultInfo {
  isDesktop: true;
  version: string;
  vaultDir: string;
  config: DesktopSyncConfig;
  lastSync: DesktopVaultSyncResult | null;
  syncing: boolean;
}

export interface DocuStudioDesktopBridge {
  getInfo: () => Promise<DesktopVaultInfo>;
  setSyncConfig: (partial: Partial<DesktopSyncConfig>) => Promise<DesktopVaultInfo>;
  syncNow: (
    backendUrl?: string,
    includeSnapshotBackup?: boolean
  ) => Promise<DesktopVaultSyncResult>;
  listLocalBackups: () => Promise<DesktopLocalBackupEntry[]>;
  restoreBackupToBackend: (
    backendUrl: string,
    filename?: string
  ) => Promise<Record<string, unknown>>;
  openVaultFolder: () => Promise<{ ok: boolean; path: string }>;
  onSyncStatus: (callback: (status: DesktopVaultInfo) => void) => () => void;
}

declare global {
  interface Window {
    docustudioDesktop?: DocuStudioDesktopBridge;
  }
}
