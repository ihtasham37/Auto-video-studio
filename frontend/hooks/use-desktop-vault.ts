"use client";

import { useCallback, useEffect, useState } from "react";
import type {
  DesktopLocalBackupEntry,
  DesktopSyncConfig,
  DesktopVaultInfo,
  DesktopVaultSyncResult,
} from "@/types/desktop";

export function useDesktopVault(apiBaseUrl: string, backendReachable: boolean) {
  const [info, setInfo] = useState<DesktopVaultInfo | null>(null);
  const [localBackups, setLocalBackups] = useState<DesktopLocalBackupEntry[]>([]);
  const [busy, setBusy] = useState(false);

  const isDesktop =
    typeof window !== "undefined" && Boolean(window.docustudioDesktop);

  const refreshDesktopInfo = useCallback(async () => {
    if (typeof window === "undefined" || !window.docustudioDesktop) return;
    try {
      const [nextInfo, backups] = await Promise.all([
        window.docustudioDesktop.getInfo(),
        window.docustudioDesktop.listLocalBackups(),
      ]);
      setInfo(nextInfo);
      setLocalBackups(backups);
    } catch {
      // Ignore transient bridge errors
    }
  }, []);

  useEffect(() => {
    if (typeof window === "undefined" || !window.docustudioDesktop) return;
    void refreshDesktopInfo();
    const unsubscribe = window.docustudioDesktop.onSyncStatus((status) => {
      setInfo(status);
      void window.docustudioDesktop?.listLocalBackups().then(setLocalBackups).catch(() => {});
    });
    return unsubscribe;
  }, [refreshDesktopInfo]);

  // Keep Electron background vault sync aligned with the active backend URL when reachable
  useEffect(() => {
    if (typeof window === "undefined" || !window.docustudioDesktop) return;
    if (!apiBaseUrl || !backendReachable) return;
    void window.docustudioDesktop
      .setSyncConfig({ backendUrl: apiBaseUrl })
      .then((updated) => setInfo(updated))
      .catch(() => {});
  }, [apiBaseUrl, backendReachable]);

  const updateConfig = useCallback(async (partial: Partial<DesktopSyncConfig>) => {
    if (typeof window === "undefined" || !window.docustudioDesktop) return null;
    const updated = await window.docustudioDesktop.setSyncConfig(partial);
    setInfo(updated);
    return updated;
  }, []);

  const syncNow = useCallback(
    async (includeSnapshotBackup = true): Promise<DesktopVaultSyncResult | null> => {
      if (typeof window === "undefined" || !window.docustudioDesktop) return null;
      setBusy(true);
      try {
        const res = await window.docustudioDesktop.syncNow(apiBaseUrl, includeSnapshotBackup);
        await refreshDesktopInfo();
        return res;
      } finally {
        setBusy(false);
      }
    },
    [apiBaseUrl, refreshDesktopInfo]
  );

  const restoreLatestToBackend = useCallback(
    async (filename?: string) => {
      if (typeof window === "undefined" || !window.docustudioDesktop) {
        throw new Error("Desktop vault is unavailable in browser mode.");
      }
      setBusy(true);
      try {
        return await window.docustudioDesktop.restoreBackupToBackend(apiBaseUrl, filename);
      } finally {
        setBusy(false);
      }
    },
    [apiBaseUrl]
  );

  const openVaultFolder = useCallback(async () => {
    if (typeof window === "undefined" || !window.docustudioDesktop) return;
    await window.docustudioDesktop.openVaultFolder();
  }, []);

  return {
    isDesktop,
    info,
    localBackups,
    busy: busy || Boolean(info?.syncing),
    refreshDesktopInfo,
    updateConfig,
    syncNow,
    restoreLatestToBackend,
    openVaultFolder,
  };
}
