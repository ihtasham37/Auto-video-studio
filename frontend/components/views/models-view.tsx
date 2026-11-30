"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  Activity,
  AlertTriangle,
  Boxes,
  CheckCircle2,
  Cpu,
  Download,
  GitBranch,
  HardDrive,
  HeartPulse,
  Layers,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldCheck,
  Square,
  Trash2,
  X,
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
import { Progress } from "@/components/ui/progress";
import { Select } from "@/components/ui/select";
import { StatusIndicator, type StatusTone } from "@/components/common/status-indicator";
import { useStudio } from "@/components/layout/studio-shell";
import {
  BackendRequestError,
  cancelModelOperationApi,
  checkModelHealthApi,
  deleteCustomModelApi,
  deleteModelCacheApi,
  downloadModelApi,
  fetchFallbackConfigsApi,
  fetchGpuDevicesApi,
  fetchGpuResourcesApi,
  fetchModelCacheApi,
  fetchModelOperationsApi,
  fetchModels,
  loadModelApi,
  refreshGpuDevicesApi,
  registerCustomModelApi,
  reloadModelApi,
  resolveFallbackChainApi,
  saveFallbackConfigApi,
  unloadModelApi,
} from "@/lib/api-client";
import { formatMemoryMb, formatTimestamp } from "@/lib/formatters";
import {
  ModelCategory,
  ModelCompatibilityStatus,
  ModelLoadStatus,
  ModelOperationStatus,
  PrecisionMode,
  StoragePersistenceType,
  type FallbackConfigItem,
  type FallbackListResponse,
  type GPUDevicesResponse,
  type GPUResourcesResponse,
  type ModelCacheSummaryResponse,
  type ModelCatalogItem,
  type ModelHealthResponse,
  type ModelListResponse,
  type ModelOperation,
} from "@/types/api";

type ManagerTab = "library" | "installed" | "operations" | "gpus" | "fallback";

const CATEGORY_LABELS: Record<ModelCategory, string> = {
  [ModelCategory.TEXT_LLM]: "Text / Script LLM",
  [ModelCategory.IMAGE_GENERATION]: "Image Generation",
  [ModelCategory.IMAGE_TO_VIDEO]: "Image-to-Video",
  [ModelCategory.TEXT_TO_VIDEO]: "Text-to-Video",
  [ModelCategory.AUDIO_GENERATION]: "Audio Generation",
  [ModelCategory.TEXT_TO_SPEECH]: "Text-to-Speech",
  [ModelCategory.VIDEO_UPSCALING]: "Video Upscaling",
  [ModelCategory.VIDEO_ENHANCEMENT]: "Video Enhancement",
};

function formatBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return "0 MB";
  const gb = bytes / (1024 ** 3);
  if (gb >= 1) return `${gb.toFixed(2)} GB`;
  const mb = bytes / (1024 ** 2);
  return `${mb.toFixed(1)} MB`;
}

function getCompatibilityMeta(status: ModelCompatibilityStatus): {
  label: string;
  tone: StatusTone;
} {
  switch (status) {
    case ModelCompatibilityStatus.COMPATIBLE:
      return { label: "Compatible", tone: "nominal" };
    case ModelCompatibilityStatus.COMPATIBLE_WITH_OPTIMIZATION:
      return { label: "Compatible (Optimized)", tone: "warning" };
    case ModelCompatibilityStatus.INSUFFICIENT_VRAM:
      return { label: "Insufficient VRAM", tone: "error" };
    case ModelCompatibilityStatus.INSUFFICIENT_RAM:
      return { label: "Insufficient RAM", tone: "error" };
    case ModelCompatibilityStatus.INSUFFICIENT_DISK:
      return { label: "Insufficient Disk", tone: "error" };
    case ModelCompatibilityStatus.UNSUPPORTED_GPU:
      return { label: "Unsupported GPU", tone: "error" };
    case ModelCompatibilityStatus.MISSING_DEPENDENCIES:
      return { label: "Missing Dependencies", tone: "warning" };
    case ModelCompatibilityStatus.UNKNOWN_COMPATIBILITY:
    default:
      return { label: "Runtime Offline", tone: "neutral" };
  }
}

function getOperationMeta(status: ModelOperationStatus): {
  label: string;
  tone: StatusTone;
} {
  switch (status) {
    case ModelOperationStatus.COMPLETED:
      return { label: "Completed", tone: "nominal" };
    case ModelOperationStatus.RUNNING:
      return { label: "Running", tone: "loading" };
    case ModelOperationStatus.QUEUED:
      return { label: "Queued", tone: "loading" };
    case ModelOperationStatus.CANCELLED:
      return { label: "Cancelled", tone: "neutral" };
    case ModelOperationStatus.INTERRUPTED:
      return { label: "Interrupted", tone: "warning" };
    case ModelOperationStatus.FAILED:
    default:
      return { label: "Failed", tone: "error" };
  }
}

export function ModelsView() {
  const { apiBaseUrl, backend, pushToast } = useStudio();

  const [activeTab, setActiveTab] = useState<ManagerTab>("library");
  const [searchQuery, setSearchQuery] = useState("");
  const [categoryFilter, setCategoryFilter] = useState<string>("all");

  const [modelsData, setModelsData] = useState<ModelListResponse | null>(null);
  const [operations, setOperations] = useState<ModelOperation[]>([]);
  const [gpuDevices, setGpuDevices] = useState<GPUDevicesResponse | null>(null);
  const [gpuResources, setGpuResources] = useState<GPUResourcesResponse | null>(null);
  const [cacheSummary, setCacheSummary] = useState<ModelCacheSummaryResponse | null>(null);
  const [fallbackData, setFallbackData] = useState<FallbackListResponse | null>(null);

  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [busyModelId, setBusyModelId] = useState<string | null>(null);
  const [healthReports, setHealthReports] = useState<Record<string, ModelHealthResponse>>({});

  // Per-model GPU & precision overrides when loading
  const [selectedGpuMap, setSelectedGpuMap] = useState<Record<string, string>>({});
  const [selectedPrecisionMap, setSelectedPrecisionMap] = useState<Record<string, PrecisionMode>>({});

  // Custom model registration drawer
  const [showRegisterModal, setShowRegisterModal] = useState(false);
  const [registering, setRegistering] = useState(false);
  const [regModelId, setRegModelId] = useState("");
  const [regDisplayName, setRegDisplayName] = useState("");
  const [regCategory, setRegCategory] = useState<ModelCategory>(ModelCategory.IMAGE_TO_VIDEO);
  const [regRepo, setRegRepo] = useState("");
  const [regDescription, setRegDescription] = useState("");
  const [regDiskGb, setRegDiskGb] = useState("10");
  const [regMinVramGb, setRegMinVramGb] = useState("8");
  const [regRecVramGb, setRegRecVramGb] = useState("16");
  const [regPrecision, setRegPrecision] = useState<PrecisionMode>(PrecisionMode.FP16);
  const [regCpuOffload, setRegCpuOffload] = useState(true);
  const [regRequiresHfToken, setRegRequiresHfToken] = useState(false);

  // Fallback editor state
  const [editingFallbacks, setEditingFallbacks] = useState<Record<string, FallbackConfigItem>>({});
  const [savingTaskKey, setSavingTaskKey] = useState<string | null>(null);

  const loadAll = useCallback(
    async (silent = false) => {
      if (!silent) setLoading(true);
      try {
        const [modelsRes, opsRes, devRes, resRes, cacheRes, fbRes] = await Promise.all([
          fetchModels(apiBaseUrl),
          fetchModelOperationsApi(apiBaseUrl),
          fetchGpuDevicesApi(apiBaseUrl),
          fetchGpuResourcesApi(apiBaseUrl),
          fetchModelCacheApi(apiBaseUrl),
          fetchFallbackConfigsApi(apiBaseUrl),
        ]);
        setModelsData(modelsRes.data);
        setOperations(opsRes.data.operations);
        setGpuDevices(devRes.data);
        setGpuResources(resRes.data);
        setCacheSummary(cacheRes.data);
        setFallbackData(fbRes.data);

        const nextFallbacks: Record<string, FallbackConfigItem> = {};
        for (const cfg of fbRes.data.configs) {
          nextFallbacks[cfg.task_key] = { ...cfg };
        }
        setEditingFallbacks((prev) =>
          Object.keys(prev).length === 0 ? nextFallbacks : prev
        );
      } catch (err) {
        if (!silent) {
          const msg =
            err instanceof BackendRequestError
              ? err.message
              : "Unable to load model manager state from FastAPI.";
          pushToast("Model Manager Offline", msg, "warning");
        }
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [apiBaseUrl, pushToast]
  );

  useEffect(() => {
    void loadAll(false);
  }, [loadAll]);

  // Poll every 3 seconds while downloads or loads are queued/running
  const hasActiveOps = useMemo(
    () =>
      operations.some(
        (op) =>
          op.status === ModelOperationStatus.QUEUED ||
          op.status === ModelOperationStatus.RUNNING
      ),
    [operations]
  );

  useEffect(() => {
    if (!hasActiveOps) return;
    const timer = window.setInterval(() => {
      void loadAll(true);
    }, 3000);
    return () => window.clearInterval(timer);
  }, [hasActiveOps, loadAll]);

  const filteredItems = useMemo(() => {
    const items = modelsData?.items ?? [];
    const term = searchQuery.trim().toLowerCase();
    return items.filter((item) => {
      if (categoryFilter !== "all" && item.model.category !== categoryFilter) {
        return false;
      }
      if (!term) return true;
      return (
        item.model.display_name.toLowerCase().includes(term) ||
        item.model.model_id.toLowerCase().includes(term) ||
        item.model.huggingface_repo.toLowerCase().includes(term) ||
        item.model.description.toLowerCase().includes(term)
      );
    });
  }, [modelsData, categoryFilter, searchQuery]);

  const installedItems = useMemo(() => {
    const items = modelsData?.items ?? [];
    return items.filter((item) => item.cache_entry !== null || item.loaded_instance !== null);
  }, [modelsData]);

  const activeOpsByModel = useMemo(() => {
    const map: Record<string, ModelOperation> = {};
    for (const op of operations) {
      if (
        (op.status === ModelOperationStatus.QUEUED ||
          op.status === ModelOperationStatus.RUNNING) &&
        !map[op.model_id]
      ) {
        map[op.model_id] = op;
      }
    }
    return map;
  }, [operations]);

  const handleRefreshAll = async () => {
    setRefreshing(true);
    try {
      await refreshGpuDevicesApi(apiBaseUrl);
    } catch {
      // Fall back to regular reload if backend unreachable
    }
    await loadAll(false);
  };

  const handleDownload = async (item: ModelCatalogItem) => {
    setBusyModelId(item.model.model_id);
    try {
      const res = await downloadModelApi(apiBaseUrl, item.model.model_id);
      pushToast(
        "Download Initiated",
        res.data.message || `Queued download for ${item.model.display_name}.`,
        "success"
      );
      await loadAll(true);
    } catch (err) {
      pushToast(
        "Download Blocked",
        err instanceof Error ? err.message : "Failed to start download.",
        "error"
      );
    } finally {
      setBusyModelId(null);
    }
  };

  const handleLoad = async (item: ModelCatalogItem) => {
    const modelId = item.model.model_id;
    setBusyModelId(modelId);
    const gpuChoice = selectedGpuMap[modelId];
    const gpuIndex = gpuChoice && gpuChoice !== "auto" ? Number(gpuChoice) : null;
    const precision =
      selectedPrecisionMap[modelId] ??
      item.compatibility.recommended_precision ??
      item.model.default_precision;

    try {
      const res = await loadModelApi(apiBaseUrl, modelId, {
        gpu_index: gpuIndex,
        precision,
        allow_cpu_offload: item.model.supports_cpu_offload,
      });
      pushToast("Load Initiated", res.data.message, "success");
      await loadAll(true);
    } catch (err) {
      pushToast(
        "Load Failed",
        err instanceof Error ? err.message : "Failed to load model.",
        "error"
      );
    } finally {
      setBusyModelId(null);
    }
  };

  const handleUnload = async (item: ModelCatalogItem) => {
    setBusyModelId(item.model.model_id);
    try {
      const res = await unloadModelApi(apiBaseUrl, item.model.model_id);
      pushToast("Unload Initiated", res.data.message, "success");
      await loadAll(true);
    } catch (err) {
      pushToast(
        "Unload Failed",
        err instanceof Error ? err.message : "Failed to unload model.",
        "error"
      );
    } finally {
      setBusyModelId(null);
    }
  };

  const handleReload = async (item: ModelCatalogItem) => {
    const modelId = item.model.model_id;
    setBusyModelId(modelId);
    const gpuChoice = selectedGpuMap[modelId];
    const gpuIndex = gpuChoice && gpuChoice !== "auto" ? Number(gpuChoice) : null;
    const precision =
      selectedPrecisionMap[modelId] ??
      item.compatibility.recommended_precision ??
      item.model.default_precision;
    try {
      const res = await reloadModelApi(apiBaseUrl, modelId, {
        gpu_index: gpuIndex,
        precision,
      });
      pushToast("Reload Initiated", res.data.message, "success");
      await loadAll(true);
    } catch (err) {
      pushToast(
        "Reload Failed",
        err instanceof Error ? err.message : "Failed to reload model.",
        "error"
      );
    } finally {
      setBusyModelId(null);
    }
  };

  const handleHealthCheck = async (modelId: string) => {
    setBusyModelId(modelId);
    try {
      const res = await checkModelHealthApi(apiBaseUrl, modelId);
      setHealthReports((prev) => ({ ...prev, [modelId]: res.data }));
      pushToast(
        res.data.healthy ? "Model Healthy" : "Health Notice",
        res.data.issues.length > 0
          ? res.data.issues[0]
          : `Model verified on GPU(s) ${res.data.gpu_indices.join(", ")}.`,
        res.data.healthy ? "success" : "warning"
      );
    } catch (err) {
      pushToast(
        "Health Check Failed",
        err instanceof Error ? err.message : "Unable to check model health.",
        "error"
      );
    } finally {
      setBusyModelId(null);
    }
  };

  const handleDeleteCache = async (item: ModelCatalogItem) => {
    setBusyModelId(item.model.model_id);
    try {
      const res = await deleteModelCacheApi(apiBaseUrl, item.model.model_id);
      pushToast("Cache Cleanup", res.data.message, "success");
      await loadAll(true);
    } catch (err) {
      pushToast(
        "Cache Delete Failed",
        err instanceof Error ? err.message : "Could not remove cached weights.",
        "error"
      );
    } finally {
      setBusyModelId(null);
    }
  };

  const handleDeleteCustomModel = async (modelId: string) => {
    setBusyModelId(modelId);
    try {
      await deleteCustomModelApi(apiBaseUrl, modelId);
      pushToast(
        "Custom Model Removed",
        `Removed '${modelId}' from registry.`,
        "success"
      );
      await loadAll(true);
    } catch (err) {
      pushToast(
        "Delete Failed",
        err instanceof Error ? err.message : "Unable to remove custom model.",
        "error"
      );
    } finally {
      setBusyModelId(null);
    }
  };

  const handleCancelOperation = async (operationId: string) => {
    try {
      await cancelModelOperationApi(apiBaseUrl, operationId);
      pushToast(
        "Operation Cancelled",
        `Cancellation requested for ${operationId}.`,
        "info"
      );
      await loadAll(true);
    } catch (err) {
      pushToast(
        "Cancel Failed",
        err instanceof Error ? err.message : "Could not cancel operation.",
        "error"
      );
    }
  };

  const handleRegisterSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setRegistering(true);
    try {
      await registerCustomModelApi(apiBaseUrl, {
        model_id: regModelId.trim(),
        display_name: regDisplayName.trim(),
        category: regCategory,
        huggingface_repo: regRepo.trim(),
        description: regDescription.trim(),
        disk_size_gb: Number(regDiskGb) || 0,
        min_vram_gb: Number(regMinVramGb) || 0,
        recommended_vram_gb: Number(regRecVramGb) || 0,
        supported_precisions: [regPrecision],
        default_precision: regPrecision,
        supports_cpu_offload: regCpuOffload,
        requires_hf_token: regRequiresHfToken,
      });
      pushToast(
        "Custom Model Registered",
        `${regDisplayName.trim()} added to the studio catalog.`,
        "success"
      );
      setShowRegisterModal(false);
      setRegModelId("");
      setRegDisplayName("");
      setRegRepo("");
      setRegDescription("");
      await loadAll(true);
    } catch (err) {
      pushToast(
        "Registration Error",
        err instanceof Error ? err.message : "Invalid custom model metadata.",
        "error"
      );
    } finally {
      setRegistering(false);
    }
  };

  const handleSaveFallback = async (taskKey: string) => {
    const cfg = editingFallbacks[taskKey];
    if (!cfg) return;
    setSavingTaskKey(taskKey);
    try {
      await saveFallbackConfigApi(apiBaseUrl, cfg);
      await resolveFallbackChainApi(apiBaseUrl, taskKey, false);
      pushToast(
        "Fallback Chain Saved",
        `Updated priority chain for ${taskKey}.`,
        "success"
      );
      await loadAll(true);
    } catch (err) {
      pushToast(
        "Save Failed",
        err instanceof Error ? err.message : "Could not save fallback chain.",
        "error"
      );
    } finally {
      setSavingTaskKey(null);
    }
  };

  const devices = gpuDevices?.devices ?? [];
  const totalAvailableVramAcrossGpus = devices.reduce(
    (sum, d) => sum + (d.unreserved_available_vram_mb ?? d.available_vram_mb ?? 0),
    0
  );

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
        <div className="space-y-1">
          <h2 className="text-xl font-semibold tracking-tight text-slate-100">
            GPU & AI Model Manager
          </h2>
          <p className="text-sm text-slate-400">
            Discover compatible Hugging Face weights, manage worker-side downloads and cache, and monitor independent per-GPU VRAM reservations.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <Button
            variant="secondary"
            size="sm"
            onClick={() => setShowRegisterModal((prev) => !prev)}
          >
            <Plus className="h-4 w-4" aria-hidden="true" />
            <span>Register Custom Model</span>
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={handleRefreshAll}
            disabled={refreshing || loading}
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
            <span>Refresh Telemetry</span>
          </Button>
        </div>
      </div>

      {/* KPI Summary Strip */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Active GPU Runtime</CardDescription>
            <CardTitle className="flex items-center justify-between text-base">
              <span className="truncate capitalize">
                {gpuDevices?.provider || backend.runtimeStatus?.provider || "none"}
              </span>
              <StatusIndicator
                tone={gpuDevices?.runtime_connected ? "nominal" : "neutral"}
                label={gpuDevices?.runtime_connected ? "Connected" : "Disconnected"}
              />
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-slate-400 tabular-nums">
            {devices.length > 0
              ? `${devices.length} GPU(s) · ${formatMemoryMb(totalAvailableVramAcrossGpus)} unreserved across devices`
              : "No active CUDA GPUs detected"}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Downloaded & Cached</CardDescription>
            <CardTitle className="text-2xl font-semibold tabular-nums">
              {modelsData?.downloaded_count ?? 0}
              <span className="ml-1.5 text-sm font-normal text-slate-400">
                / {modelsData?.total ?? 0}
              </span>
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-slate-400 tabular-nums">
            {cacheSummary
              ? `${formatBytes(cacheSummary.total_cached_bytes)} cached · ${
                  cacheSummary.persistence_type === StoragePersistenceType.TEMPORARY_SESSION
                    ? "Session-temporary storage"
                    : "Persistent local storage"
                }`
              : "Cache telemetry unavailable"}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Loaded in Memory</CardDescription>
            <CardTitle className="text-2xl font-semibold tabular-nums">
              {modelsData?.loaded_count ?? 0}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-slate-400 tabular-nums">
            {gpuResources
              ? `${gpuResources.reservations.length} active per-GPU reservation(s)`
              : "No active VRAM reservations"}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Worker Disk & Queue</CardDescription>
            <CardTitle className="text-2xl font-semibold tabular-nums">
              {operations.filter(
                (o) =>
                  o.status === ModelOperationStatus.QUEUED ||
                  o.status === ModelOperationStatus.RUNNING
              ).length}{" "}
              <span className="text-sm font-normal text-slate-400">active ops</span>
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-slate-400 tabular-nums">
            {gpuDevices?.disk_available_mb != null
              ? `${(gpuDevices.disk_available_mb / 1024).toFixed(1)} GB free disk`
              : "Connect worker for disk telemetry"}
          </CardContent>
        </Card>
      </div>

      {/* Honest Runtime Disconnected Banner */}
      {!loading && !gpuDevices?.runtime_connected && (
        <Card className="border-amber-500/30 bg-amber-500/5">
          <CardContent className="flex flex-col gap-3 py-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-start gap-3">
              <AlertTriangle className="mt-0.5 h-4 w-4 text-amber-400 shrink-0" />
              <div className="space-y-0.5">
                <p className="text-sm font-medium text-slate-100">
                  No GPU Worker Connected
                </p>
                <p className="text-xs text-slate-400">
                  Large video and image weights execute and download exclusively on your paired Colab, Kaggle, or Local worker. Pair a worker to unlock compatibility scoring, downloads, and GPU loading.
                </p>
              </div>
            </div>
            <Link href="/runtime" className="shrink-0">
              <Button size="sm" variant="secondary">
                <Cpu className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Open GPU Runtime</span>
              </Button>
            </Link>
          </CardContent>
        </Card>
      )}

      {/* Custom Model Registration Drawer */}
      {showRegisterModal && (
        <Card className="border-indigo-500/30">
          <CardHeader className="flex flex-row items-start justify-between gap-4 pb-3">
            <div>
              <CardTitle className="text-base">Register Custom Hugging Face Model</CardTitle>
              <CardDescription>
                Provide a verified Hugging Face repository ID (owner/model-name). Tokens for gated models stay strictly in worker environment variable HF_TOKEN.
              </CardDescription>
            </div>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => setShowRegisterModal(false)}
              aria-label="Close custom model form"
            >
              <X className="h-4 w-4" />
            </Button>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleRegisterSubmit} className="grid grid-cols-1 gap-4 md:grid-cols-3">
              <div className="space-y-1.5">
                <Label htmlFor="reg-model-id">Model ID</Label>
                <Input
                  id="reg-model-id"
                  required
                  placeholder="my-custom-ltx-fp8"
                  value={regModelId}
                  onChange={(e) => setRegModelId(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="reg-display-name">Display Name</Label>
                <Input
                  id="reg-display-name"
                  required
                  placeholder="My Custom Model"
                  value={regDisplayName}
                  onChange={(e) => setRegDisplayName(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="reg-repo">Hugging Face Repository (owner/repo)</Label>
                <Input
                  id="reg-repo"
                  required
                  placeholder="Lightricks/LTX-Video"
                  value={regRepo}
                  onChange={(e) => setRegRepo(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="reg-category">Category</Label>
                <Select
                  id="reg-category"
                  value={regCategory}
                  onChange={(e) => setRegCategory(e.target.value as ModelCategory)}
                >
                  {Object.entries(CATEGORY_LABELS).map(([val, label]) => (
                    <option key={val} value={val}>
                      {label}
                    </option>
                  ))}
                </Select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="reg-precision">Default Precision</Label>
                <Select
                  id="reg-precision"
                  value={regPrecision}
                  onChange={(e) => setRegPrecision(e.target.value as PrecisionMode)}
                >
                  {Object.values(PrecisionMode).map((p) => (
                    <option key={p} value={p}>
                      {p.toUpperCase()}
                    </option>
                  ))}
                </Select>
              </div>
              <div className="grid grid-cols-3 gap-2">
                <div className="space-y-1.5">
                  <Label htmlFor="reg-disk">Disk GB</Label>
                  <Input
                    id="reg-disk"
                    type="number"
                    step="0.1"
                    min="0"
                    value={regDiskGb}
                    onChange={(e) => setRegDiskGb(e.target.value)}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="reg-min-vram">Min VRAM</Label>
                  <Input
                    id="reg-min-vram"
                    type="number"
                    step="0.5"
                    min="0"
                    value={regMinVramGb}
                    onChange={(e) => setRegMinVramGb(e.target.value)}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="reg-rec-vram">Rec VRAM</Label>
                  <Input
                    id="reg-rec-vram"
                    type="number"
                    step="0.5"
                    min="0"
                    value={regRecVramGb}
                    onChange={(e) => setRegRecVramGb(e.target.value)}
                  />
                </div>
              </div>
              <div className="space-y-1.5 md:col-span-2">
                <Label htmlFor="reg-desc">Description</Label>
                <Input
                  id="reg-desc"
                  placeholder="Optional architecture and usage notes"
                  value={regDescription}
                  onChange={(e) => setRegDescription(e.target.value)}
                />
              </div>
              <div className="flex flex-wrap items-center gap-4 pt-5">
                <label className="flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={regCpuOffload}
                    onChange={(e) => setRegCpuOffload(e.target.checked)}
                    className="rounded border-border bg-background"
                  />
                  Supports CPU Offload
                </label>
                <label className="flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={regRequiresHfToken}
                    onChange={(e) => setRegRequiresHfToken(e.target.checked)}
                    className="rounded border-border bg-background"
                  />
                  Gated Repo (HF_TOKEN)
                </label>
              </div>
              <div className="md:col-span-3 flex justify-end gap-2">
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => setShowRegisterModal(false)}
                >
                  Cancel
                </Button>
                <Button type="submit" size="sm" disabled={registering}>
                  {registering ? "Registering..." : "Save Custom Model"}
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
      )}

      {/* Navigation Tabs */}
      <div className="flex flex-wrap items-center gap-2 border-b border-border pb-3">
        {[
          { id: "library" as const, label: "Model Library", icon: Layers },
          {
            id: "installed" as const,
            label: `Installed & Loaded (${installedItems.length})`,
            icon: Boxes,
          },
          {
            id: "operations" as const,
            label: `Download Queue (${operations.length})`,
            icon: Download,
          },
          { id: "gpus" as const, label: `GPU Monitor (${devices.length})`, icon: Cpu },
          { id: "fallback" as const, label: "Fallback Chains", icon: GitBranch },
        ].map((tab) => {
          const Icon = tab.icon;
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={`inline-flex items-center gap-2 rounded-md px-3 py-1.5 text-sm font-medium transition-colors cursor-pointer whitespace-nowrap ${
                active
                  ? "bg-primary/15 text-slate-100 border border-primary/30"
                  : "text-slate-400 border border-transparent hover:bg-white/[0.04] hover:text-slate-100"
              }`}
            >
              <Icon className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{tab.label}</span>
            </button>
          );
        })}
      </div>

      {/* Tab 1: Model Library */}
      {activeTab === "library" && (
        <div className="space-y-4">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
            <div className="relative flex-1">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
              <Input
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search models by name, Hugging Face repo, or capability..."
                className="pl-9"
              />
            </div>
            <Select
              value={categoryFilter}
              onChange={(e) => setCategoryFilter(e.target.value)}
              className="sm:w-56"
              aria-label="Filter models by category"
            >
              <option value="all">All 8 Categories</option>
              {Object.entries(CATEGORY_LABELS).map(([val, label]) => (
                <option key={val} value={val}>
                  {label}
                </option>
              ))}
            </Select>
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            {filteredItems.map((item) => {
              const compatMeta = getCompatibilityMeta(item.compatibility.status);
              const activeOp = activeOpsByModel[item.model.model_id];
              const isCached = Boolean(item.cache_entry?.is_complete);
              const isLoaded = item.loaded_instance?.load_status === ModelLoadStatus.LOADED;

              return (
                <Card key={item.model.model_id} className="flex flex-col justify-between">
                  <CardHeader className="pb-3">
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0 space-y-1">
                        <CardTitle className="text-base truncate">
                          {item.model.display_name}
                        </CardTitle>
                        <p className="font-mono text-xs text-slate-400 truncate">
                          {item.model.huggingface_repo} · {CATEGORY_LABELS[item.model.category]}
                        </p>
                      </div>
                      <StatusIndicator tone={compatMeta.tone} label={compatMeta.label} />
                    </div>
                    <CardDescription className="pt-1 text-xs leading-relaxed">
                      {item.model.description}
                    </CardDescription>
                  </CardHeader>

                  <CardContent className="space-y-3 text-xs">
                    {/* Hardware Requirement Grid */}
                    <div className="grid grid-cols-3 gap-2 rounded-md border border-border bg-[#0B0E16] p-2.5 tabular-nums">
                      <div>
                        <p className="text-slate-500">Min / Rec VRAM</p>
                        <p className="font-medium text-slate-200">
                          {item.model.min_vram_gb} / {item.model.recommended_vram_gb} GB
                        </p>
                      </div>
                      <div>
                        <p className="text-slate-500">Disk Footprint</p>
                        <p className="font-medium text-slate-200">
                          ~{item.model.disk_size_gb} GB
                        </p>
                      </div>
                      <div>
                        <p className="text-slate-500">Default Precision</p>
                        <p className="font-medium text-slate-200 uppercase">
                          {item.compatibility.recommended_precision ?? item.model.default_precision}
                        </p>
                      </div>
                    </div>

                    {/* Compatibility Reasons / Optimizations */}
                    {item.compatibility.reasons.length > 0 && (
                      <p className="text-slate-300 leading-relaxed">
                        {item.compatibility.reasons[0]}
                      </p>
                    )}
                    {item.compatibility.optimization_options.length > 0 && (
                      <p className="text-amber-300/90">
                        Optimization: {item.compatibility.optimization_options.join(" · ")}
                      </p>
                    )}

                    {/* Verification & License Note */}
                    <div className="flex flex-wrap items-center justify-between gap-2 text-slate-400 border-t border-border/60 pt-2.5">
                      <span className="truncate">
                        License: {item.model.license_name}
                        {item.model.requires_hf_token ? " · Requires worker HF_TOKEN" : ""}
                      </span>
                      <span className="font-mono text-[11px] text-slate-500">
                        {item.model.specs_verified ? "Specs Checked" : "Estimated Specs"}
                      </span>
                    </div>
                    {item.model.verification_note && (
                      <p className="text-[11px] text-slate-500">
                        {item.model.verification_note}
                      </p>
                    )}

                    {/* Active Operation Progress */}
                    {activeOp && (
                      <div className="space-y-1.5 rounded-md border border-indigo-500/30 bg-indigo-500/5 p-2.5">
                        <div className="flex items-center justify-between text-xs">
                          <span className="text-slate-200">{activeOp.message}</span>
                          <span className="font-mono tabular-nums text-slate-300">
                            {activeOp.progress_percent.toFixed(0)}%
                          </span>
                        </div>
                        <Progress value={activeOp.progress_percent} />
                      </div>
                    )}

                    {/* Action Row */}
                    <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                      <div className="flex items-center gap-3 text-xs">
                        <StatusIndicator
                          tone={isCached ? "nominal" : "neutral"}
                          label={
                            isCached
                              ? `Cached (${formatBytes(item.cache_entry?.size_bytes ?? 0)})`
                              : "Not Downloaded"
                          }
                        />
                        {isLoaded && (
                          <StatusIndicator
                            tone="nominal"
                            label={`Loaded GPU ${item.loaded_instance?.gpu_indices.join(", ")}`}
                          />
                        )}
                      </div>

                      <div className="flex items-center gap-2">
                        {!item.model.is_builtin && (
                          <Button
                            size="sm"
                            variant="ghost"
                            disabled={busyModelId === item.model.model_id}
                            onClick={() => handleDeleteCustomModel(item.model.model_id)}
                          >
                            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>Remove</span>
                          </Button>
                        )}
                        {!isCached && (
                          <Button
                            size="sm"
                            variant="secondary"
                            disabled={
                              busyModelId === item.model.model_id ||
                              Boolean(activeOp) ||
                              !gpuDevices?.runtime_connected
                            }
                            onClick={() => handleDownload(item)}
                          >
                            <Download className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>Download Weights</span>
                          </Button>
                        )}
                        {isCached && !isLoaded && (
                          <Button
                            size="sm"
                            disabled={
                              busyModelId === item.model.model_id ||
                              Boolean(activeOp) ||
                              !item.compatibility.compatible
                            }
                            onClick={() => handleLoad(item)}
                          >
                            <Play className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>Load Model</span>
                          </Button>
                        )}
                        {isLoaded && (
                          <Button
                            size="sm"
                            variant="outline"
                            disabled={busyModelId === item.model.model_id}
                            onClick={() => handleUnload(item)}
                          >
                            <Square className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>Unload</span>
                          </Button>
                        )}
                      </div>
                    </div>
                  </CardContent>
                </Card>
              );
            })}
          </div>
        </div>
      )}

      {/* Tab 2: Installed & Loaded Models */}
      {activeTab === "installed" && (
        <div className="space-y-4">
          {installedItems.length === 0 ? (
            <Card>
              <CardContent className="py-10 text-center space-y-2">
                <Boxes className="mx-auto h-7 w-7 text-slate-500" />
                <p className="text-sm font-medium text-slate-200">
                  No Downloaded Models in Active Cache
                </p>
                <p className="text-xs text-slate-400">
                  Download a compatible model from the Model Library while a GPU worker is connected to inspect weights, SHA-256 verification, and GPU loading controls.
                </p>
              </CardContent>
            </Card>
          ) : (
            <div className="space-y-3">
              {installedItems.map((item) => {
                const cache = item.cache_entry;
                const inst = item.loaded_instance;
                const isLoaded = inst?.load_status === ModelLoadStatus.LOADED;
                const health = healthReports[item.model.model_id];
                const gpuVal = selectedGpuMap[item.model.model_id] ?? "auto";
                const precVal =
                  selectedPrecisionMap[item.model.model_id] ??
                  item.compatibility.recommended_precision ??
                  item.model.default_precision;

                return (
                  <Card key={item.model.model_id}>
                    <CardContent className="pt-5 space-y-4">
                      <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
                        <div className="space-y-1">
                          <div className="flex flex-wrap items-center gap-3">
                            <h3 className="text-base font-semibold text-slate-100">
                              {item.model.display_name}
                            </h3>
                            <StatusIndicator
                              tone={isLoaded ? "nominal" : "neutral"}
                              label={
                                isLoaded
                                  ? `Loaded · GPU ${inst.gpu_indices.join(", ")} (${inst.precision.toUpperCase()})`
                                  : "Not Loaded"
                              }
                            />
                            {cache && (
                              <StatusIndicator
                                tone={cache.checksum_verified ? "nominal" : "warning"}
                                label={
                                  cache.checksum_verified
                                    ? "Checksum Verified"
                                    : "Partial / Unverified"
                                }
                              />
                            )}
                          </div>
                          <p className="font-mono text-xs text-slate-400">
                            {item.model.huggingface_repo} · Version: {cache?.version ?? item.model.version} · Size: {cache ? formatBytes(cache.size_bytes) : "0 MB"} · Storage: {cache?.storage_persistence_type === StoragePersistenceType.TEMPORARY_SESSION ? "Temporary Session" : "Persistent"}
                          </p>
                        </div>

                        <div className="flex flex-wrap items-center gap-2">
                          <Select
                            value={gpuVal}
                            onChange={(e) =>
                              setSelectedGpuMap((prev) => ({
                                ...prev,
                                [item.model.model_id]: e.target.value,
                              }))
                            }
                            className="w-36 h-8 text-xs"
                            aria-label="Target GPU device"
                          >
                            <option value="auto">Auto GPU</option>
                            {devices.map((g) => (
                              <option key={g.index} value={String(g.index)}>
                                GPU {g.index} ({g.name})
                              </option>
                            ))}
                          </Select>

                          <Select
                            value={precVal}
                            onChange={(e) =>
                              setSelectedPrecisionMap((prev) => ({
                                ...prev,
                                [item.model.model_id]: e.target.value as PrecisionMode,
                              }))
                            }
                            className="w-24 h-8 text-xs"
                            aria-label="Precision mode"
                          >
                            {item.model.supported_precisions.map((p) => (
                              <option key={p} value={p}>
                                {p.toUpperCase()}
                              </option>
                            ))}
                          </Select>

                          {!isLoaded ? (
                            <Button
                              size="sm"
                              disabled={
                                busyModelId === item.model.model_id ||
                                !item.compatibility.compatible
                              }
                              onClick={() => handleLoad(item)}
                            >
                              <Play className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>Load</span>
                            </Button>
                          ) : (
                            <>
                              <Button
                                size="sm"
                                variant="secondary"
                                disabled={busyModelId === item.model.model_id}
                                onClick={() => handleReload(item)}
                              >
                                <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                                <span>Reload</span>
                              </Button>
                              <Button
                                size="sm"
                                variant="outline"
                                disabled={busyModelId === item.model.model_id}
                                onClick={() => handleUnload(item)}
                              >
                                <Square className="h-3.5 w-3.5" aria-hidden="true" />
                                <span>Unload</span>
                              </Button>
                            </>
                          )}

                          <Button
                            size="sm"
                            variant="ghost"
                            disabled={busyModelId === item.model.model_id}
                            onClick={() => handleHealthCheck(item.model.model_id)}
                          >
                            <HeartPulse className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>Health</span>
                          </Button>

                          <Button
                            size="sm"
                            variant="ghost"
                            disabled={busyModelId === item.model.model_id}
                            onClick={() => handleDeleteCache(item)}
                          >
                            <Trash2 className="h-3.5 w-3.5 text-red-400" aria-hidden="true" />
                            <span className="text-red-300">Delete Cache</span>
                          </Button>
                        </div>
                      </div>

                      {health && (
                        <div className="rounded-md border border-border bg-[#0B0E16] p-3 text-xs flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <ShieldCheck
                              className={`h-4 w-4 ${health.healthy ? "text-emerald-400" : "text-amber-400"}`}
                            />
                            <span className="text-slate-200">
                              Health: {health.status} · VRAM consumed: {formatMemoryMb(health.vram_consumed_mb)}
                            </span>
                          </div>
                          <span className="text-slate-400">
                            {health.issues.length > 0
                              ? health.issues.join("; ")
                              : `Checked ${formatTimestamp(health.checked_at)}`}
                          </span>
                        </div>
                      )}
                    </CardContent>
                  </Card>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* Tab 3: Download & Operations Manager */}
      {activeTab === "operations" && (
        <div className="space-y-3">
          {operations.length === 0 ? (
            <Card>
              <CardContent className="py-10 text-center space-y-2">
                <Download className="mx-auto h-7 w-7 text-slate-500" />
                <p className="text-sm font-medium text-slate-200">No Model Operations Recorded</p>
                <p className="text-xs text-slate-400">
                  Queued, active, completed, and failed model downloads or GPU loads appear here with live progress and retry controls.
                </p>
              </CardContent>
            </Card>
          ) : (
            operations.map((op) => {
              const meta = getOperationMeta(op.status);
              const isActive =
                op.status === ModelOperationStatus.QUEUED ||
                op.status === ModelOperationStatus.RUNNING;
              return (
                <Card key={op.operation_id}>
                  <CardContent className="pt-4 space-y-3">
                    <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                      <div className="space-y-0.5">
                        <div className="flex flex-wrap items-center gap-2.5">
                          <span className="font-medium text-sm text-slate-100">
                            {op.model_id}
                          </span>
                          <span className="font-mono text-xs text-slate-400">
                            {op.operation_type} ({op.execution_target})
                          </span>
                          <StatusIndicator tone={meta.tone} label={meta.label} />
                        </div>
                        <p className="text-xs text-slate-400">
                          {op.error_message || op.message} · {formatTimestamp(op.updated_at)}
                        </p>
                      </div>

                      <div className="flex items-center gap-2">
                        {isActive && (
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => handleCancelOperation(op.operation_id)}
                          >
                            Cancel
                          </Button>
                        )}
                        {(op.status === ModelOperationStatus.FAILED ||
                          op.status === ModelOperationStatus.CANCELLED) &&
                          op.operation_type === "download_model" && (
                            <Button
                              size="sm"
                              variant="secondary"
                              onClick={() => {
                                const found = modelsData?.items.find(
                                  (i) => i.model.model_id === op.model_id
                                );
                                if (found) void handleDownload(found);
                              }}
                            >
                              Retry Download
                            </Button>
                          )}
                      </div>
                    </div>

                    <div className="space-y-1">
                      <div className="flex items-center justify-between text-xs text-slate-400 tabular-nums">
                        <span>
                          {op.total_bytes
                            ? `${formatBytes(op.downloaded_bytes)} / ${formatBytes(op.total_bytes)}`
                            : op.downloaded_bytes > 0
                              ? formatBytes(op.downloaded_bytes)
                              : op.operation_id}
                          {op.speed_mbps != null ? ` · ${op.speed_mbps.toFixed(1)} MB/s` : ""}
                        </span>
                        <span className="font-mono">{op.progress_percent.toFixed(0)}%</span>
                      </div>
                      <Progress value={op.progress_percent} />
                    </div>
                  </CardContent>
                </Card>
              );
            })
          )}
        </div>
      )}

      {/* Tab 4: Independent Per-GPU Hardware Monitor */}
      {activeTab === "gpus" && (
        <div className="space-y-4">
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            {devices.length === 0 ? (
              <Card className="lg:col-span-2">
                <CardContent className="py-10 text-center space-y-2">
                  <Cpu className="mx-auto h-7 w-7 text-slate-500" />
                  <p className="text-sm font-medium text-slate-200">
                    No CUDA GPUs Detected
                  </p>
                  <p className="text-xs text-slate-400">
                    Pair a Google Colab, Kaggle, or CUDA-enabled Local worker to inspect individual GPU UUIDs, compute capabilities, and independent VRAM budgets.
                  </p>
                </CardContent>
              </Card>
            ) : (
              devices.map((gpu) => {
                const total = gpu.total_vram_mb ?? 0;
                const used = gpu.used_vram_mb ?? 0;
                const reserved = gpu.reserved_vram_mb ?? 0;
                const unreservedFree =
                  gpu.unreserved_available_vram_mb ?? gpu.available_vram_mb ?? 0;
                const usedPct = total > 0 ? Math.min(100, ((used + reserved) / total) * 100) : 0;

                return (
                  <Card key={gpu.index}>
                    <CardHeader className="pb-3">
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <CardTitle className="text-base">
                            GPU {gpu.index} · {gpu.name}
                          </CardTitle>
                          <CardDescription className="font-mono text-xs">
                            Compute: {gpu.compute_capability ?? "Unknown"} · UUID:{" "}
                            {gpu.uuid ?? "Unavailable"}
                          </CardDescription>
                        </div>
                        {gpu.utilization_percent != null && (
                          <span className="font-mono text-xs text-cyan-300 tabular-nums">
                            {gpu.utilization_percent.toFixed(0)}% Util
                          </span>
                        )}
                      </div>
                    </CardHeader>
                    <CardContent className="space-y-3 text-xs">
                      <div className="space-y-1.5">
                        <div className="flex justify-between tabular-nums text-slate-300">
                          <span>
                            Used {formatMemoryMb(used)} + Reserved {formatMemoryMb(reserved)}
                          </span>
                          <span>
                            {formatMemoryMb(unreservedFree)} free / {formatMemoryMb(total)}
                          </span>
                        </div>
                        <Progress value={usedPct} />
                      </div>

                      <div className="border-t border-border/60 pt-2.5 space-y-1.5">
                        <p className="font-medium text-slate-300">
                          Loaded Models on GPU {gpu.index}
                        </p>
                        {gpu.loaded_models.length === 0 ? (
                          <p className="text-slate-500">No models currently loaded on this GPU.</p>
                        ) : (
                          gpu.loaded_models.map((m) => (
                            <div
                              key={m.instance_id}
                              className="flex items-center justify-between rounded border border-border bg-[#0B0E16] px-2.5 py-1.5"
                            >
                              <span className="text-slate-200 font-medium">{m.model_id}</span>
                              <span className="font-mono text-slate-400 tabular-nums">
                                {m.precision.toUpperCase()} · {formatMemoryMb(m.vram_consumed_mb)}
                              </span>
                            </div>
                          ))
                        )}
                      </div>
                    </CardContent>
                  </Card>
                );
              })
            )}
          </div>

          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-base flex items-center gap-2">
                <HardDrive className="h-4 w-4 text-slate-400" />
                <span>Host Memory, CUDA & Cache Storage Summary</span>
              </CardTitle>
            </CardHeader>
            <CardContent className="grid grid-cols-1 gap-3 sm:grid-cols-4 text-xs tabular-nums">
              <div>
                <p className="text-slate-500">CUDA / PyTorch</p>
                <p className="text-slate-200 font-mono">
                  {gpuDevices?.cuda_version ?? "N/A"} / {gpuDevices?.pytorch_version ?? "N/A"}
                </p>
              </div>
              <div>
                <p className="text-slate-500">System RAM Free / Total</p>
                <p className="text-slate-200">
                  {formatMemoryMb(gpuDevices?.system_ram_available_mb ?? null)} /{" "}
                  {formatMemoryMb(gpuDevices?.system_ram_total_mb ?? null)}
                </p>
              </div>
              <div>
                <p className="text-slate-500">Cache Directory</p>
                <p className="text-slate-200 font-mono truncate">
                  {cacheSummary?.cache_dir ?? "./model_cache"}
                </p>
              </div>
              <div>
                <p className="text-slate-500">Disk Free / Total</p>
                <p className="text-slate-200">
                  {gpuDevices?.disk_available_mb != null
                    ? `${(gpuDevices.disk_available_mb / 1024).toFixed(1)} GB`
                    : "N/A"}{" "}
                  /{" "}
                  {gpuDevices?.disk_total_mb != null
                    ? `${(gpuDevices.disk_total_mb / 1024).toFixed(1)} GB`
                    : "N/A"}
                </p>
              </div>
            </CardContent>
          </Card>
        </div>
      )}

      {/* Tab 5: Model Fallback Configuration */}
      {activeTab === "fallback" && (
        <div className="space-y-4">
          {(fallbackData?.configs ?? []).map((cfg) => {
            const draft = editingFallbacks[cfg.task_key] ?? cfg;
            const resolution = fallbackData?.resolutions.find(
              (r) => r.task_key === cfg.task_key
            );
            const categoryModels = (modelsData?.items ?? []).filter(
              (item) => item.model.category === cfg.category
            );

            return (
              <Card key={cfg.task_key}>
                <CardHeader className="pb-3">
                  <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                    <div>
                      <CardTitle className="text-base flex items-center gap-2">
                        <Activity className="h-4 w-4 text-cyan-400" />
                        <span>{CATEGORY_LABELS[cfg.category]}</span>
                        <span className="font-mono text-xs text-slate-500">
                          ({cfg.task_key})
                        </span>
                      </CardTitle>
                      <CardDescription>
                        Selected on current runtime:{" "}
                        <span className="text-slate-200 font-medium">
                          {resolution?.selected_model_id ?? "None compatible"}
                        </span>
                        {resolution?.used_fallback && resolution.fallback_reason
                          ? ` — Fallback triggered (${resolution.fallback_reason})`
                          : ""}
                      </CardDescription>
                    </div>

                    <Button
                      size="sm"
                      disabled={savingTaskKey === cfg.task_key}
                      onClick={() => handleSaveFallback(cfg.task_key)}
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>
                        {savingTaskKey === cfg.task_key ? "Saving..." : "Save Chain"}
                      </span>
                    </Button>
                  </div>
                </CardHeader>
                <CardContent className="grid grid-cols-1 gap-4 md:grid-cols-3 text-xs">
                  <div className="space-y-1.5">
                    <Label htmlFor={`primary-${cfg.task_key}`}>Primary Model</Label>
                    <Select
                      id={`primary-${cfg.task_key}`}
                      value={draft.primary_model_id}
                      onChange={(e) =>
                        setEditingFallbacks((prev) => ({
                          ...prev,
                          [cfg.task_key]: {
                            ...draft,
                            primary_model_id: e.target.value,
                            fallback_model_ids: draft.fallback_model_ids.filter(
                              (id) => id !== e.target.value
                            ),
                          },
                        }))
                      }
                    >
                      {categoryModels.map((item) => (
                        <option key={item.model.model_id} value={item.model.model_id}>
                          {item.model.display_name}
                        </option>
                      ))}
                    </Select>
                  </div>

                  <div className="space-y-1.5">
                    <Label htmlFor={`fallback-${cfg.task_key}`}>Fallback Model</Label>
                    <Select
                      id={`fallback-${cfg.task_key}`}
                      value={draft.fallback_model_ids[0] ?? ""}
                      onChange={(e) =>
                        setEditingFallbacks((prev) => ({
                          ...prev,
                          [cfg.task_key]: {
                            ...draft,
                            fallback_model_ids: e.target.value ? [e.target.value] : [],
                          },
                        }))
                      }
                    >
                      <option value="">No fallback</option>
                      {categoryModels
                        .filter((item) => item.model.model_id !== draft.primary_model_id)
                        .map((item) => (
                          <option key={item.model.model_id} value={item.model.model_id}>
                            {item.model.display_name}
                          </option>
                        ))}
                    </Select>
                  </div>

                  <div className="flex items-end pb-2">
                    <label className="flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={draft.auto_fallback_enabled}
                        onChange={(e) =>
                          setEditingFallbacks((prev) => ({
                            ...prev,
                            [cfg.task_key]: {
                              ...draft,
                              auto_fallback_enabled: e.target.checked,
                            },
                          }))
                        }
                        className="rounded border-border bg-background"
                      />
                      Enable automatic fallback when primary fails compatibility
                    </label>
                  </div>
                </CardContent>
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}
