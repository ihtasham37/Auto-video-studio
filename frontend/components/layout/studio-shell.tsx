"use client";

import React, { createContext, useContext, useEffect, useState } from "react";
import { FolderOpen, HardDriveDownload, Link2, RotateCcw } from "lucide-react";
import { Sidebar } from "@/components/layout/sidebar";
import { Topbar } from "@/components/layout/topbar";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ToastViewport } from "@/components/ui/toast";
import { useApiConfig } from "@/hooks/use-api-config";
import {
  useBackendStatus,
  type BackendConnectionSnapshot,
} from "@/hooks/use-backend-status";
import { useDesktopVault } from "@/hooks/use-desktop-vault";
import { useProjects, type NewStudioProjectInput } from "@/hooks/use-projects";
import { useStudioSettings } from "@/hooks/use-studio-settings";
import { useToast } from "@/hooks/use-toast";
import type { ProjectResumeResponse } from "@/types/api";
import type {
  StudioActivityItem,
  StudioProject,
  StudioSettings,
  ToastTone,
} from "@/types/studio";

interface StudioContextValue {
  apiBaseUrl: string;
  defaultApiBaseUrl: string;
  updateApiBaseUrl: (
    url: string
  ) => { ok: true; url: string } | { ok: false; error: string };
  resetApiBaseUrl: () => void;
  backend: BackendConnectionSnapshot & { refresh: () => Promise<void> };
  projects: StudioProject[];
  projectsTotal: number;
  projectsLoading: boolean;
  projectsBackendOffline: boolean;
  projectsError: string | null;
  activities: StudioActivityItem[];
  projectsHydrated: boolean;
  refreshProjects: () => Promise<void>;
  createProject: (input: NewStudioProjectInput) => Promise<StudioProject>;
  deleteProject: (projectId: string) => Promise<void>;
  resumeProject: (
    projectId: string,
    options?: { checkpointId?: string; runtimeSessionId?: string }
  ) => Promise<ProjectResumeResponse>;
  settings: StudioSettings;
  settingsLoaded: boolean;
  saveSettings: (next: StudioSettings) => void;
  resetSettings: () => void;
  pushToast: (title: string, description?: string, tone?: ToastTone) => void;
  desktopVault: ReturnType<typeof useDesktopVault>;
}

const StudioContext = createContext<StudioContextValue | null>(null);

export function useStudio() {
  const ctx = useContext(StudioContext);
  if (!ctx) {
    throw new Error("useStudio must be used inside StudioShell");
  }
  return ctx;
}

export function StudioShell({ children }: { children: React.ReactNode }) {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [connectBarOpen, setConnectBarOpen] = useState(false);
  const [draftUrl, setDraftUrl] = useState("");
  const [restoreDismissed, setRestoreDismissed] = useState(false);

  const {
    apiBaseUrl,
    defaultApiBaseUrl,
    isLoaded: apiLoaded,
    updateApiBaseUrl,
    resetApiBaseUrl,
  } = useApiConfig();

  const {
    settings,
    isLoaded: settingsLoaded,
    saveSettings,
    resetSettings,
  } = useStudioSettings();

  const backend = useBackendStatus(
    apiBaseUrl,
    apiLoaded && settingsLoaded && settings.auto_probe_on_load
  );

  const {
    projects,
    total: projectsTotal,
    activities,
    loading: projectsLoading,
    isHydrated: projectsHydrated,
    backendOffline: projectsBackendOffline,
    errorMessage: projectsError,
    refreshProjects,
    createProject,
    deleteProject,
    resumeProject,
  } = useProjects(apiBaseUrl, backend.reachable);

  const desktopVault = useDesktopVault(apiBaseUrl, backend.reachable);
  const { toasts, pushToast, dismissToast } = useToast();

  useEffect(() => {
    setDraftUrl(apiBaseUrl);
  }, [apiBaseUrl]);

  const handleQuickConnect = (e: React.FormEvent) => {
    e.preventDefault();
    const res = updateApiBaseUrl(draftUrl);
    if (!res.ok) {
      pushToast("Invalid URL", res.error, "error");
      return;
    }
    setDraftUrl(res.url);
    setConnectBarOpen(false);
    setRestoreDismissed(false);
    pushToast("Backend URL Updated", `Connecting to ${res.url}...`, "info");
    void backend.refresh();
    void refreshProjects();
  };

  const handleQuickVaultSync = async () => {
    try {
      const res = await desktopVault.syncNow(true);
      if (!res) return;
      pushToast(
        "Saved to Laptop Vault",
        `${res.files_downloaded} file(s) downloaded, ${res.scripts_written} script(s) updated in Documents/DocuStudio_Projects.`,
        res.errors.length > 0 ? "info" : "success"
      );
    } catch (err) {
      pushToast(
        "Vault Sync Failed",
        err instanceof Error ? err.message : "Could not sync to local vault.",
        "error"
      );
    }
  };

  const handleRestoreLatestBackup = async () => {
    try {
      const restored = await desktopVault.restoreLatestToBackend();
      pushToast(
        "Kaggle Session Restored",
        `Restored snapshot ${String(restored.restored_from ?? "")} from your laptop vault.`,
        "success"
      );
      setRestoreDismissed(true);
      await backend.refresh();
      await refreshProjects();
    } catch (err) {
      pushToast(
        "Restore Failed",
        err instanceof Error ? err.message : "Could not restore backup to Kaggle.",
        "error"
      );
    }
  };

  const showConnectBar =
    connectBarOpen || (apiLoaded && !backend.loading && !backend.reachable);
  const showFreshKaggleRestoreBanner =
    desktopVault.isDesktop &&
    backend.reachable &&
    projectsHydrated &&
    !projectsLoading &&
    projects.length === 0 &&
    desktopVault.localBackups.length > 0 &&
    !restoreDismissed;

  return (
    <StudioContext.Provider
      value={{
        apiBaseUrl,
        defaultApiBaseUrl,
        updateApiBaseUrl,
        resetApiBaseUrl,
        backend,
        projects,
        projectsTotal,
        projectsLoading,
        projectsBackendOffline,
        projectsError,
        activities,
        projectsHydrated,
        refreshProjects,
        createProject,
        deleteProject,
        resumeProject,
        settings,
        settingsLoaded,
        saveSettings,
        resetSettings,
        pushToast,
        desktopVault,
      }}
    >
      <div
        className={`min-h-screen text-foreground ${
          settings.surface_palette === "obsidian" ? "bg-[#05070B]" : "bg-background"
        }`}
      >
        <Sidebar
          openMobile={mobileMenuOpen}
          onCloseMobile={() => setMobileMenuOpen(false)}
          backendReachable={backend.reachable}
          runtimeConnected={Boolean(backend.runtimeStatus?.connected)}
          runtimeStatus={backend.runtimeStatus?.runtime_status ?? null}
          projectCount={projects.length}
        />

        <div className="lg:pl-[260px] flex min-h-screen flex-col">
          <Topbar
            onOpenMobileMenu={() => setMobileMenuOpen(true)}
            backendReachable={backend.reachable}
            loading={backend.loading}
            onRefreshStatus={() => {
              void backend.refresh();
              void refreshProjects();
            }}
            connectBarOpen={connectBarOpen}
            onToggleConnectBar={() => setConnectBarOpen((prev) => !prev)}
            isDesktop={desktopVault.isDesktop}
            vaultSyncing={desktopVault.busy}
            onQuickVaultSync={() => void handleQuickVaultSync()}
          />

          {showConnectBar && (
            <div className="border-b border-border bg-[#0C101A] px-4 py-2.5 sm:px-6 lg:px-8">
              <form
                onSubmit={handleQuickConnect}
                className="mx-auto flex max-w-[1280px] flex-col gap-2 sm:flex-row sm:items-center sm:justify-between"
              >
                <div className="flex items-center gap-2 text-xs text-slate-300">
                  <Link2 className="h-4 w-4 text-sky-400 shrink-0" aria-hidden="true" />
                  <span>
                    Paste your Kaggle tunnel URL (e.g.{" "}
                    <span className="font-mono text-slate-200">
                      https://xxxx.trycloudflare.com
                    </span>
                    ):
                  </span>
                </div>
                <div className="flex items-center gap-2 sm:min-w-[440px]">
                  <Input
                    type="url"
                    value={draftUrl}
                    onChange={(e) => setDraftUrl(e.target.value)}
                    placeholder="https://xxxx.trycloudflare.com"
                    className="h-8 font-mono text-xs"
                    aria-label="Kaggle Backend URL"
                  />
                  <Button type="submit" size="sm" disabled={backend.loading}>
                    Connect
                  </Button>
                  {connectBarOpen && backend.reachable && (
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={() => setConnectBarOpen(false)}
                    >
                      Close
                    </Button>
                  )}
                </div>
              </form>
            </div>
          )}

          {showFreshKaggleRestoreBanner && (
            <div className="border-b border-amber-500/30 bg-amber-500/10 px-4 py-2.5 sm:px-6 lg:px-8">
              <div className="mx-auto flex max-w-[1280px] flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                <div className="flex items-center gap-2 text-xs text-amber-200">
                  <HardDriveDownload className="h-4 w-4 shrink-0" aria-hidden="true" />
                  <span>
                    Fresh Kaggle session detected (0 projects), and your Laptop Vault has{" "}
                    <strong>{desktopVault.localBackups.length}</strong> saved backup snapshot(s).
                  </span>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <Button
                    type="button"
                    size="sm"
                    disabled={desktopVault.busy}
                    onClick={() => void handleRestoreLatestBackup()}
                  >
                    <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>
                      {desktopVault.busy ? "Restoring..." : "Restore Latest Backup to Kaggle"}
                    </span>
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => void desktopVault.openVaultFolder()}
                  >
                    <FolderOpen className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Open Folder</span>
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => setRestoreDismissed(true)}
                  >
                    Dismiss
                  </Button>
                </div>
              </div>
            </div>
          )}

          <main
            className={`flex-1 px-4 sm:px-6 lg:px-8 ${
              settings.compact_density ? "py-4" : "py-6"
            }`}
          >
            <div className="mx-auto w-full max-w-[1280px]">{children}</div>
          </main>
        </div>

        <ToastViewport toasts={toasts} onDismiss={dismissToast} />
      </div>
    </StudioContext.Provider>
  );
}
