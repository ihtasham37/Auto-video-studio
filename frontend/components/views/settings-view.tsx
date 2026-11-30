"use client";

import React, { useEffect, useRef, useState } from "react";
import {
  Download,
  FolderDown,
  FolderOpen,
  RefreshCw,
  RotateCcw,
  Save,
  Upload,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { Switch } from "@/components/ui/switch";
import { StatusIndicator } from "@/components/common/status-indicator";
import { useStudio } from "@/components/layout/studio-shell";
import {
  createSystemBackupApi,
  getSystemBackupDownloadUrl,
  uploadAndRestoreBackupApi,
} from "@/lib/api-client";
import { MOTION_STYLES, PRODUCTION_MODES } from "@/lib/constants";
import { AspectRatio, ProductionMode } from "@/types/api";
import type {
  MotionStyle,
  StudioSettings,
  VideoResolution,
} from "@/types/studio";

export function SettingsView() {
  const {
    apiBaseUrl,
    defaultApiBaseUrl,
    updateApiBaseUrl,
    resetApiBaseUrl,
    backend,
    settings,
    saveSettings,
    resetSettings,
    pushToast,
    desktopVault,
    refreshProjects,
  } = useStudio();

  const [draftBackendUrl, setDraftBackendUrl] = useState(apiBaseUrl);
  const [urlError, setUrlError] = useState<string | null>(null);
  const [draftSettings, setDraftSettings] = useState<StudioSettings>(settings);
  const [backupBusy, setBackupBusy] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    setDraftBackendUrl(apiBaseUrl);
  }, [apiBaseUrl]);

  useEffect(() => {
    setDraftSettings(settings);
  }, [settings]);

  const handleTestBackendUrl = () => {
    setUrlError(null);
    const result = updateApiBaseUrl(draftBackendUrl);
    if (!result.ok) {
      setUrlError(result.error);
      pushToast("Invalid Backend URL", result.error, "error");
      return;
    }
    setDraftBackendUrl(result.url);
    void backend.refresh();
  };

  const handleSaveAll = (e: React.FormEvent) => {
    e.preventDefault();
    setUrlError(null);

    const urlResult = updateApiBaseUrl(draftBackendUrl);
    if (!urlResult.ok) {
      setUrlError(urlResult.error);
      pushToast("Invalid Backend URL", urlResult.error, "error");
      return;
    }

    setDraftBackendUrl(urlResult.url);
    saveSettings(draftSettings);
    pushToast(
      "Settings saved",
      `API endpoint set to ${urlResult.url}. Preferences saved locally without secrets.`,
      "success"
    );
  };

  const handleResetAll = () => {
    setUrlError(null);
    resetApiBaseUrl();
    resetSettings();
    setDraftBackendUrl(defaultApiBaseUrl);
    pushToast(
      "Defaults restored",
      `Backend URL reset to ${defaultApiBaseUrl}.`,
      "info"
    );
  };

  const handleDesktopSyncNow = async () => {
    try {
      const res = await desktopVault.syncNow(true);
      if (!res) return;
      pushToast(
        "Laptop Vault Synced",
        `Saved ${res.files_downloaded} file(s) & ${res.scripts_written} script(s) to ${res.vault_dir}.`,
        res.errors.length > 0 ? "info" : "success"
      );
    } catch (err) {
      pushToast(
        "Sync Failed",
        err instanceof Error ? err.message : "Could not sync local vault.",
        "error"
      );
    }
  };

  const handleDesktopRestoreLatest = async (filename?: string) => {
    try {
      const restored = await desktopVault.restoreLatestToBackend(filename);
      pushToast(
        "Backup Restored to Kaggle",
        `Restored ${String(restored.restored_from ?? "snapshot")} cleanly.`,
        "success"
      );
      await backend.refresh();
      await refreshProjects();
    } catch (err) {
      pushToast(
        "Restore Failed",
        err instanceof Error ? err.message : "Could not restore backup.",
        "error"
      );
    }
  };

  const handleBrowserSnapshotDownload = async () => {
    setBackupBusy(true);
    try {
      const created = await createSystemBackupApi(apiBaseUrl);
      const url = getSystemBackupDownloadUrl(apiBaseUrl, created.data.filename);
      const a = document.createElement("a");
      a.href = url;
      a.download = created.data.filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      pushToast(
        "Backup Snapshot Created",
        `Downloading ${created.data.filename}...`,
        "success"
      );
    } catch (err) {
      pushToast(
        "Backup Failed",
        err instanceof Error ? err.message : "Failed to create backup.",
        "error"
      );
    } finally {
      setBackupBusy(false);
    }
  };

  const handleBrowserUploadRestore = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setBackupBusy(true);
    try {
      const res = await uploadAndRestoreBackupApi(apiBaseUrl, file);
      pushToast(
        "Backup Uploaded & Restored",
        `Verified and restored ${String(res.data.restored_from ?? file.name)}.`,
        "success"
      );
      await backend.refresh();
      await refreshProjects();
    } catch (err) {
      pushToast(
        "Upload Restore Failed",
        err instanceof Error ? err.message : "Invalid or unreadable backup archive.",
        "error"
      );
    } finally {
      setBackupBusy(false);
    }
  };

  return (
    <form onSubmit={handleSaveAll} className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div className="space-y-1">
          <h2 className="text-xl font-semibold tracking-tight text-slate-100">
            Studio Settings
          </h2>
          <p className="text-sm text-slate-400">
            Configure API endpoints, runtime and storage defaults, video presets, and
            studio appearance.
          </p>
        </div>

        <div className="flex items-center gap-3 shrink-0">
          <Button type="button" variant="outline" size="sm" onClick={handleResetAll}>
            <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Reset Defaults</span>
          </Button>
          <Button type="submit" size="sm">
            <Save className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Save Settings</span>
          </Button>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {/* API Configuration & Backend URL */}
        <Card glass>
          <CardHeader>
            <div className="flex items-center justify-between gap-2">
              <CardTitle>API Configuration</CardTitle>
              <StatusIndicator
                tone={
                  backend.loading
                    ? "loading"
                    : backend.reachable
                      ? "nominal"
                      : "error"
                }
                label={
                  backend.loading
                    ? "Checking"
                    : backend.reachable
                      ? `Healthy (${backend.health?.application_version ?? "v1"})`
                      : "Unreachable"
                }
              />
            </div>
            <CardDescription>
              Configurable FastAPI endpoint (default{" "}
              <span className="font-mono text-xs">{defaultApiBaseUrl}</span>). Never
              store API keys or tokens in browser storage.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="settings-backend-url">Backend URL</Label>
              <div className="flex gap-2">
                <Input
                  id="settings-backend-url"
                  type="url"
                  value={draftBackendUrl}
                  onChange={(e) => {
                    setDraftBackendUrl(e.target.value);
                    setUrlError(null);
                  }}
                  placeholder="http://localhost:8000"
                  className="font-mono text-xs"
                />
                <Button
                  type="button"
                  variant="outline"
                  onClick={handleTestBackendUrl}
                  disabled={backend.loading}
                >
                  <RefreshCw
                    className={`h-3.5 w-3.5 ${backend.loading ? "animate-spin" : ""}`}
                    aria-hidden="true"
                  />
                  <span>Test</span>
                </Button>
              </div>
              {urlError && (
                <p role="alert" className="text-xs font-medium text-red-400">
                  {urlError}
                </p>
              )}
              {!urlError && backend.errorMessage && !backend.reachable && (
                <p className="text-xs text-slate-400">{backend.errorMessage}</p>
              )}
            </div>

            <div className="flex items-center justify-between gap-4 pt-1">
              <div className="space-y-0.5">
                <Label htmlFor="auto-probe">Probe API on Studio Load</Label>
                <p className="text-xs text-slate-400">
                  Automatically poll /health and /api/v1/runtime/status every 15s.
                </p>
              </div>
              <Switch
                id="auto-probe"
                checked={draftSettings.auto_probe_on_load}
                onCheckedChange={(checked) =>
                  setDraftSettings((prev) => ({
                    ...prev,
                    auto_probe_on_load: checked,
                  }))
                }
              />
            </div>
          </CardContent>
        </Card>

        {/* Runtime Preferences */}
        <Card glass>
          <CardHeader>
            <CardTitle>Runtime Preferences</CardTitle>
            <CardDescription>
              Preferred GPU execution target and non-secret public runtime URL.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="pref-provider">Preferred GPU Provider</Label>
              <Select
                id="pref-provider"
                value={draftSettings.preferred_provider}
                onChange={(e) =>
                  setDraftSettings((prev) => ({
                    ...prev,
                    preferred_provider: e.target.value as "colab" | "kaggle" | "local",
                  }))
                }
              >
                <option value="colab">Google Colab</option>
                <option value="kaggle">Kaggle Notebooks</option>
                <option value="local">Local Workstation</option>
              </Select>
            </div>

            <div className="space-y-2">
              <Label htmlFor="pref-tunnel">Public Runtime Tunnel URL (Optional)</Label>
              <Input
                id="pref-tunnel"
                type="url"
                value={draftSettings.runtime_tunnel_url}
                onChange={(e) =>
                  setDraftSettings((prev) => ({
                    ...prev,
                    runtime_tunnel_url: e.target.value,
                  }))
                }
                placeholder="https://your-runtime-tunnel.example"
                className="font-mono text-xs"
              />
            </div>
          </CardContent>
        </Card>

        {/* Storage Preferences */}
        <Card glass>
          <CardHeader>
            <CardTitle>Storage Preferences</CardTitle>
            <CardDescription>
              Checkpoint persistence target for project recovery across GPU resets.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="space-y-2">
                <Label htmlFor="storage-adapter">Storage Adapter</Label>
                <Select
                  id="storage-adapter"
                  value={draftSettings.storage_adapter}
                  onChange={(e) =>
                    setDraftSettings((prev) => ({
                      ...prev,
                      storage_adapter: e.target.value as "google_drive" | "local",
                    }))
                  }
                >
                  <option value="google_drive">Google Drive</option>
                  <option value="local">Local Filesystem</option>
                </Select>
              </div>

              <div className="space-y-2">
                <Label htmlFor="retention-count">Checkpoints Retained</Label>
                <Input
                  id="retention-count"
                  type="number"
                  min={1}
                  max={25}
                  value={draftSettings.checkpoint_retention_count}
                  onChange={(e) =>
                    setDraftSettings((prev) => ({
                      ...prev,
                      checkpoint_retention_count: Number(e.target.value) || 5,
                    }))
                  }
                  className="font-mono tabular-nums"
                />
              </div>
            </div>

            <div className="flex items-center justify-between gap-4 pt-1">
              <div className="space-y-0.5">
                <Label htmlFor="storage-recovery">Default Auto-Checkpoint Recovery</Label>
                <p className="text-xs text-slate-400">
                  Enable stage-by-stage recovery on newly created projects.
                </p>
              </div>
              <Switch
                id="storage-recovery"
                checked={draftSettings.auto_checkpoint_recovery}
                onCheckedChange={(checked) =>
                  setDraftSettings((prev) => ({
                    ...prev,
                    auto_checkpoint_recovery: checked,
                  }))
                }
              />
            </div>
          </CardContent>
        </Card>

        {/* Default Video Settings */}
        <Card glass>
          <CardHeader>
            <CardTitle>Default Video Settings</CardTitle>
            <CardDescription>
              Pre-populates the New Project Wizard without overriding locked modes.
            </CardDescription>
          </CardHeader>
          <CardContent className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="space-y-2">
              <Label htmlFor="def-mode">Default Production Mode</Label>
              <Select
                id="def-mode"
                value={draftSettings.default_production_mode}
                onChange={(e) =>
                  setDraftSettings((prev) => ({
                    ...prev,
                    default_production_mode: e.target.value as ProductionMode,
                  }))
                }
              >
                {PRODUCTION_MODES.map((mode) => (
                  <option key={mode.id} value={mode.id}>
                    {mode.label}
                  </option>
                ))}
              </Select>
            </div>

            <div className="space-y-2">
              <Label htmlFor="def-res">Default Resolution</Label>
              <Select
                id="def-res"
                value={draftSettings.default_resolution}
                onChange={(e) =>
                  setDraftSettings((prev) => ({
                    ...prev,
                    default_resolution: e.target.value as VideoResolution,
                  }))
                }
              >
                <option value="1080p">1080p Full HD</option>
                <option value="1440p">1440p QHD</option>
                <option value="4K">4K Ultra HD</option>
              </Select>
            </div>

            <div className="space-y-2">
              <Label htmlFor="def-aspect">Default Aspect Ratio</Label>
              <Select
                id="def-aspect"
                value={draftSettings.default_aspect_ratio}
                onChange={(e) =>
                  setDraftSettings((prev) => ({
                    ...prev,
                    default_aspect_ratio: e.target.value as AspectRatio,
                  }))
                }
              >
                <option value={AspectRatio.LANDSCAPE_16_9}>16:9 Landscape</option>
                <option value={AspectRatio.VERTICAL_9_16}>9:16 Vertical</option>
              </Select>
            </div>

            <div className="space-y-2">
              <Label htmlFor="def-motion">Default Motion Style</Label>
              <Select
                id="def-motion"
                value={draftSettings.default_motion_style}
                onChange={(e) =>
                  setDraftSettings((prev) => ({
                    ...prev,
                    default_motion_style: e.target.value as MotionStyle,
                  }))
                }
              >
                {MOTION_STYLES.map((style) => (
                  <option key={style.id} value={style.id}>
                    {style.label}
                  </option>
                ))}
              </Select>
            </div>
          </CardContent>
        </Card>

        {/* Theme Settings */}
        <Card glass className="lg:col-span-2">
          <CardHeader>
            <CardTitle>Theme & Workspace Surface</CardTitle>
            <CardDescription>
              Visual density and dark charcoal canvas preferences.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid grid-cols-1 gap-6 sm:grid-cols-3">
              <div className="space-y-2">
                <Label htmlFor="surface-palette">Dark Surface Tone</Label>
                <Select
                  id="surface-palette"
                  value={draftSettings.surface_palette}
                  onChange={(e) =>
                    setDraftSettings((prev) => ({
                      ...prev,
                      surface_palette: e.target.value as "charcoal" | "obsidian",
                    }))
                  }
                >
                  <option value="charcoal">Deep Charcoal (#080A10)</option>
                  <option value="obsidian">Obsidian Black (#05070B)</option>
                </Select>
              </div>

              <div className="flex items-center justify-between gap-3 pt-2">
                <div className="space-y-0.5">
                  <Label htmlFor="compact-density">Compact Density</Label>
                  <p className="text-xs text-slate-400">Tighter vertical spacing.</p>
                </div>
                <Switch
                  id="compact-density"
                  checked={draftSettings.compact_density}
                  onCheckedChange={(checked) =>
                    setDraftSettings((prev) => ({
                      ...prev,
                      compact_density: checked,
                    }))
                  }
                />
              </div>

              <div className="flex items-center justify-between gap-3 pt-2">
                <div className="space-y-0.5">
                  <Label htmlFor="reduced-motion">Reduce Transitions</Label>
                  <p className="text-xs text-slate-400">Minimize UI motion effects.</p>
                </div>
                <Switch
                  id="reduced-motion"
                  checked={draftSettings.reduced_motion}
                  onCheckedChange={(checked) =>
                    setDraftSettings((prev) => ({
                      ...prev,
                      reduced_motion: checked,
                    }))
                  }
                />
              </div>
            </div>

            <Separator />

            <div className="flex justify-end">
              <Button type="submit">
                <Save className="h-4 w-4" aria-hidden="true" />
                <span>Save Settings</span>
              </Button>
            </div>
          </CardContent>
        </Card>

        {/* Option 1: Laptop Local Vault & Kaggle Snapshot Sync */}
        <Card glass className="lg:col-span-2">
          <CardHeader>
            <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
              <div>
                <CardTitle>Laptop Local Vault &amp; Kaggle Backup Sync (Option 1)</CardTitle>
                <CardDescription>
                  Keep all AI/FFmpeg compute on Kaggle while saving final MP4 renders, thumbnails,
                  scripts, audio, and full SQLite snapshot backups safely on your laptop.
                </CardDescription>
              </div>
              <StatusIndicator
                tone={desktopVault.isDesktop ? "nominal" : "neutral"}
                label={desktopVault.isDesktop ? "Desktop Vault Active" : "Browser Mode"}
              />
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            {desktopVault.isDesktop && desktopVault.info && (
              <>
                <div className="rounded-lg border border-border bg-[#0A0E17] p-4 space-y-3">
                  <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                    <div className="space-y-0.5 min-w-0">
                      <p className="text-xs font-medium text-slate-300">
                        Laptop Vault Directory
                      </p>
                      <p className="font-mono text-xs text-slate-400 truncate">
                        {desktopVault.info.vaultDir}
                      </p>
                    </div>
                    <div className="flex flex-wrap gap-2 shrink-0">
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => void desktopVault.openVaultFolder()}
                      >
                        <FolderOpen className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>Open Folder</span>
                      </Button>
                      <Button
                        type="button"
                        size="sm"
                        disabled={!backend.reachable || desktopVault.busy}
                        onClick={() => void handleDesktopSyncNow()}
                      >
                        <FolderDown className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>{desktopVault.busy ? "Syncing..." : "Sync All Now"}</span>
                      </Button>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 gap-4 pt-2 sm:grid-cols-2">
                    <div className="flex items-center justify-between gap-3">
                      <div className="space-y-0.5">
                        <Label htmlFor="vault-autosync">Auto-Save Projects to Laptop</Label>
                        <p className="text-xs text-slate-400">
                          Automatically sync MP4s, thumbnails, scripts &amp; audio every 45s.
                        </p>
                      </div>
                      <Switch
                        id="vault-autosync"
                        checked={desktopVault.info.config.autoSyncEnabled}
                        onCheckedChange={(checked) =>
                          void desktopVault.updateConfig({ autoSyncEnabled: checked })
                        }
                      />
                    </div>

                    <div className="flex items-center justify-between gap-3">
                      <div className="space-y-0.5">
                        <Label htmlFor="vault-snapshots">Include Full .tar.gz Snapshot</Label>
                        <p className="text-xs text-slate-400">
                          Save full database + asset backup for instant Kaggle session restore.
                        </p>
                      </div>
                      <Switch
                        id="vault-snapshots"
                        checked={desktopVault.info.config.syncSnapshots}
                        onCheckedChange={(checked) =>
                          void desktopVault.updateConfig({ syncSnapshots: checked })
                        }
                      />
                    </div>
                  </div>

                  {desktopVault.info.lastSync && (
                    <p className="text-xs text-slate-400">
                      Last sync: {new Date(desktopVault.info.lastSync.synced_at).toLocaleString()} —{" "}
                      {desktopVault.info.lastSync.projects_scanned} project(s),{" "}
                      {desktopVault.info.lastSync.files_downloaded} downloaded,{" "}
                      {desktopVault.info.lastSync.files_skipped_cached} unchanged.
                    </p>
                  )}
                </div>

                {desktopVault.localBackups.length > 0 && (
                  <div className="space-y-2">
                    <Label>Saved Laptop Snapshots (_Backups)</Label>
                    <div className="space-y-2">
                      {desktopVault.localBackups.slice(0, 3).map((b) => (
                        <div
                          key={b.filename}
                          className="flex flex-col gap-2 rounded-md border border-border bg-[#0A0E17] px-3 py-2 sm:flex-row sm:items-center sm:justify-between"
                        >
                          <div className="min-w-0">
                            <p className="font-mono text-xs text-slate-200 truncate">
                              {b.filename}
                            </p>
                            <p className="text-xs text-slate-400">
                              {(b.size_bytes / (1024 * 1024)).toFixed(2)} MB •{" "}
                              {new Date(b.modified_at).toLocaleString()}
                            </p>
                          </div>
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            disabled={!backend.reachable || desktopVault.busy}
                            onClick={() => void handleDesktopRestoreLatest(b.filename)}
                          >
                            <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>Restore to Kaggle</span>
                          </Button>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </>
            )}

            <div className="flex flex-wrap items-center gap-3 pt-1">
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={!backend.reachable || backupBusy}
                onClick={() => void handleBrowserSnapshotDownload()}
              >
                <Download className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Download Verified Backup (.tar.gz)</span>
              </Button>

              <input
                ref={fileInputRef}
                type="file"
                accept=".tar.gz,application/gzip"
                className="hidden"
                onChange={(e) => void handleBrowserUploadRestore(e)}
              />
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={!backend.reachable || backupBusy}
                onClick={() => fileInputRef.current?.click()}
              >
                <Upload className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Upload &amp; Restore Backup (.tar.gz)</span>
              </Button>
            </div>
          </CardContent>
        </Card>
      </div>
    </form>
  );
}
