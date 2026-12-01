"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Cpu,
  HardDrive,
  RefreshCw,
  Server,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Select } from "@/components/ui/select";
import {
  fetchGpuResourcesApi,
  fetchSceneAttemptsApi,
  fetchVisualFallbackHistoryApi,
} from "@/lib/api-client";
import { formatTimestamp } from "@/lib/formatters";
import type {
  GPUResourcesResponse,
  RuntimeStatus,
  VisualFallbackHistoryResponse,
  VisualGenerationAttempt,
  VisualModelCapabilities,
  VisualScene,
} from "@/types/api";

interface ModelInspectionPanelProps {
  apiBaseUrl: string;
  projectId: string;
  scenes: VisualScene[];
  visualModels: VisualModelCapabilities[];
  runtimeStatus: RuntimeStatus | null;
}

export function ModelInspectionPanel({
  apiBaseUrl,
  projectId,
  scenes,
  visualModels,
  runtimeStatus,
}: ModelInspectionPanelProps) {
  const [selectedSceneId, setSelectedSceneId] = useState<string>(
    scenes[0]?.scene_id ?? ""
  );
  const [attempts, setAttempts] = useState<VisualGenerationAttempt[]>([]);
  const [gpuResources, setGpuResources] = useState<GPUResourcesResponse | null>(
    null
  );
  const [fallbackHistory, setFallbackHistory] =
    useState<VisualFallbackHistoryResponse | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!selectedSceneId && scenes[0]) {
      setSelectedSceneId(scenes[0].scene_id);
    }
  }, [scenes, selectedSceneId]);

  const loadProvenance = useCallback(async () => {
    setLoading(true);
    try {
      const [gpuRes, fbRes] = await Promise.all([
        fetchGpuResourcesApi(apiBaseUrl).catch(() => null),
        fetchVisualFallbackHistoryApi(apiBaseUrl, projectId).catch(() => null),
      ]);
      if (gpuRes) setGpuResources(gpuRes.data);
      if (fbRes) setFallbackHistory(fbRes.data);

      if (selectedSceneId) {
        const attRes = await fetchSceneAttemptsApi(
          apiBaseUrl,
          projectId,
          selectedSceneId
        ).catch(() => null);
        setAttempts(attRes?.data.attempts ?? []);
      } else {
        setAttempts([]);
      }
    } finally {
      setLoading(false);
    }
  }, [apiBaseUrl, projectId, selectedSceneId]);

  useEffect(() => {
    void loadProvenance();
  }, [loadProvenance]);

  const activeGpu = gpuResources?.devices[0] ?? runtimeStatus?.gpus[0] ?? null;

  return (
    <div className="space-y-6">
      {/* Live Worker Hardware & Model Telemetry */}
      <Card glass>
        <CardHeader className="pb-3">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <CardTitle className="text-base flex items-center gap-2">
                <Cpu className="h-4 w-4 text-cyan-400" aria-hidden="true" />
                <span>AI Model & GPU Hardware Provenance Inspector</span>
              </CardTitle>
              <CardDescription className="text-xs mt-1">
                Displays only reported backend GPU telemetry, cached/loaded model
                status, and real execution attempts. Missing metrics show
                &ldquo;Not reported&rdquo;.
              </CardDescription>
            </div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => void loadProvenance()}
              disabled={loading}
              className="whitespace-nowrap shrink-0"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`}
                aria-hidden="true"
              />
              <span>Refresh Telemetry</span>
            </Button>
          </div>
        </CardHeader>

        <CardContent>
          <dl className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4 text-xs">
            <div className="rounded-md border border-border bg-[#0A0E17] p-3">
              <dt className="text-slate-500">Runtime Provider</dt>
              <dd className="text-slate-100 font-medium mt-1 flex items-center gap-1.5">
                <Server className="h-3.5 w-3.5 text-cyan-400 shrink-0" aria-hidden="true" />
                <span>
                  {runtimeStatus?.connected
                    ? `${runtimeStatus.provider.toUpperCase()} (${runtimeStatus.active_worker_label || "Worker"})`
                    : "Disconnected (Local Control Plane)"}
                </span>
              </dd>
            </div>

            <div className="rounded-md border border-border bg-[#0A0E17] p-3">
              <dt className="text-slate-500">Primary GPU Device</dt>
              <dd className="text-slate-100 font-medium mt-1">
                {activeGpu?.name ?? runtimeStatus?.gpu_name ?? "Not reported"}
              </dd>
            </div>

            <div className="rounded-md border border-border bg-[#0A0E17] p-3">
              <dt className="text-slate-500">VRAM Used / Total</dt>
              <dd className="font-mono tabular-nums text-slate-200 mt-1">
                {runtimeStatus?.gpu_memory_total_mb
                  ? `${runtimeStatus.gpu_memory_used_mb ?? 0} MB / ${runtimeStatus.gpu_memory_total_mb} MB`
                  : "Not reported"}
              </dd>
            </div>

            <div className="rounded-md border border-border bg-[#0A0E17] p-3">
              <dt className="text-slate-500">System RAM Available</dt>
              <dd className="font-mono tabular-nums text-slate-200 mt-1 flex items-center gap-1.5">
                <HardDrive className="h-3.5 w-3.5 text-slate-400 shrink-0" aria-hidden="true" />
                <span>
                  {runtimeStatus?.system_ram_total_mb
                    ? `${runtimeStatus.system_ram_available_mb ?? 0} / ${runtimeStatus.system_ram_total_mb} MB`
                    : "Not reported"}
                </span>
              </dd>
            </div>
          </dl>
        </CardContent>
      </Card>

      {/* Discovered Visual Models & Compatibility */}
      <Card glass>
        <CardHeader>
          <CardTitle className="text-base">
            Visual AI Model Availability & Compatibility
          </CardTitle>
          <CardDescription className="text-xs">
            Live compatibility and cache state from the active Visual Model
            Registry.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {visualModels.length === 0 ? (
            <p className="text-xs text-slate-400 py-4 text-center">
              No visual model metadata reported by backend.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-border text-slate-400">
                    <th className="py-2 pr-3 font-medium">Model</th>
                    <th className="py-2 pr-3 font-medium">Category</th>
                    <th className="py-2 pr-3 font-medium">VRAM Min/Rec</th>
                    <th className="py-2 pr-3 font-medium">Cache / Load</th>
                    <th className="py-2 font-medium">Compatibility</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {visualModels.map((m) => (
                    <tr key={m.model_id}>
                      <td className="py-2.5 pr-3">
                        <div className="font-medium text-slate-100">
                          {m.display_name}
                        </div>
                        <div className="font-mono text-[11px] text-slate-500">
                          {m.huggingface_repo}
                        </div>
                      </td>
                      <td className="py-2.5 pr-3 font-mono text-slate-300">
                        {m.category}
                      </td>
                      <td className="py-2.5 pr-3 font-mono tabular-nums text-slate-300 whitespace-nowrap">
                        {m.min_vram_gb} GB / {m.recommended_vram_gb} GB
                      </td>
                      <td className="py-2.5 pr-3 font-mono text-[11px] whitespace-nowrap">
                        <span
                          className={
                            m.loaded
                              ? "text-cyan-300"
                              : m.cached
                                ? "text-emerald-400"
                                : "text-slate-400"
                          }
                        >
                          {m.loaded
                            ? "Loaded in VRAM"
                            : m.cached
                              ? "Cached on Disk"
                              : "Not Downloaded"}
                        </span>
                      </td>
                      <td className="py-2.5 text-slate-300">
                        <span
                          className={
                            m.compatible ? "text-emerald-400" : "text-amber-300"
                          }
                        >
                          {m.compatibility_status}
                        </span>
                        {m.compatibility_reason && (
                          <div className="text-[11px] text-slate-500 mt-0.5 max-w-xs">
                            {m.compatibility_reason}
                          </div>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Per-Scene Generation Attempts & Execution Provenance */}
      <Card glass>
        <CardHeader>
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <CardTitle className="text-base">
                Per-Scene Model Execution & Fallback Log
              </CardTitle>
              <CardDescription className="text-xs">
                Inspect exact model requested vs executed, precision, strategy,
                VRAM reserved, inference time, and fallback reasons.
              </CardDescription>
            </div>
            <div className="w-full sm:w-72">
              <Select
                value={selectedSceneId}
                onChange={(e) => setSelectedSceneId(e.target.value)}
                aria-label="Select scene for model inspection"
              >
                {scenes.length === 0 ? (
                  <option value="">No planned scenes</option>
                ) : (
                  scenes.map((scene) => (
                    <option key={scene.scene_id} value={scene.scene_id}>
                      Scene {scene.scene_number}: {scene.scene_title}
                    </option>
                  ))
                )}
              </Select>
            </div>
          </div>
        </CardHeader>

        <CardContent className="space-y-4">
          {attempts.length === 0 ? (
            <p className="text-xs text-slate-400 py-6 text-center">
              No generation attempts recorded for this scene yet.
            </p>
          ) : (
            <div className="space-y-3">
              {attempts.map((att) => (
                <div
                  key={att.attempt_id}
                  className="rounded-lg border border-border bg-[#0A0E17] p-4 space-y-3 text-xs"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono font-semibold text-slate-100">
                        {att.stage} · {att.generation_mode}
                      </span>
                      <span aria-hidden="true">·</span>
                      <span
                        className={
                          att.status === "completed"
                            ? "text-emerald-400"
                            : att.status === "failed"
                              ? "text-red-400"
                              : "text-cyan-300"
                        }
                      >
                        {att.status}
                      </span>
                      {att.used_fallback && (
                        <>
                          <span aria-hidden="true">·</span>
                          <span className="text-amber-300">Fallback Used</span>
                        </>
                      )}
                    </div>
                    <span className="font-mono text-slate-400 tabular-nums">
                      {formatTimestamp(att.created_at)}
                    </span>
                  </div>

                  <dl className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                    <div>
                      <dt className="text-slate-500">Requested Model</dt>
                      <dd className="font-mono text-slate-200 mt-0.5">
                        {att.requested_model_id ?? "Not reported"}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-slate-500">Actual Executed Model</dt>
                      <dd className="font-mono text-cyan-300 mt-0.5">
                        {att.actual_model_id ?? "Not reported"}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-slate-500">Fallback Reason</dt>
                      <dd className="text-slate-300 mt-0.5">
                        {att.fallback_reason ?? "None"}
                      </dd>
                    </div>
                  </dl>

                  {att.error_message && (
                    <div className="rounded border border-red-500/30 bg-red-500/10 p-2.5 text-red-200 flex items-start gap-2">
                      <AlertTriangle className="h-3.5 w-3.5 text-red-400 shrink-0 mt-0.5" aria-hidden="true" />
                      <span>{att.error_message}</span>
                    </div>
                  )}

                  {att.executions.length > 0 && (
                    <div className="border-t border-border pt-2.5 overflow-x-auto">
                      <table className="w-full text-left text-[11px]">
                        <thead>
                          <tr className="text-slate-500">
                            <th className="py-1 pr-3 font-medium">Model</th>
                            <th className="py-1 pr-3 font-medium">Precision</th>
                            <th className="py-1 pr-3 font-medium">Strategy</th>
                            <th className="py-1 pr-3 font-medium">GPU</th>
                            <th className="py-1 pr-3 font-medium">VRAM</th>
                            <th className="py-1 pr-3 font-medium">Load / Infer</th>
                            <th className="py-1 font-medium">Status</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-border/50 font-mono tabular-nums">
                          {att.executions.map((ex) => (
                            <tr key={ex.execution_id}>
                              <td className="py-1.5 pr-3 text-slate-200">
                                {ex.model_id}
                              </td>
                              <td className="py-1.5 pr-3 text-slate-300">
                                {ex.precision ?? "Not reported"}
                              </td>
                              <td className="py-1.5 pr-3 text-slate-300">
                                {ex.strategy ?? "Not reported"}
                              </td>
                              <td className="py-1.5 pr-3 text-slate-300">
                                {ex.gpu_indices.length > 0
                                  ? ex.gpu_indices.join(",")
                                  : "Not reported"}
                              </td>
                              <td className="py-1.5 pr-3 text-slate-300">
                                {ex.vram_reserved_mb} MB
                              </td>
                              <td className="py-1.5 pr-3 text-slate-300">
                                {ex.load_time_seconds ?? "—"}s /{" "}
                                {ex.inference_time_seconds ?? "—"}s
                              </td>
                              <td className="py-1.5 text-slate-200">
                                {ex.status}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}

          {fallbackHistory && fallbackHistory.fallback_events.length > 0 && (
            <div className="border-t border-border pt-4 space-y-2 text-xs">
              <h4 className="font-semibold text-slate-200">
                Project Fallback Events ({fallbackHistory.fallback_events.length})
              </h4>
              <div className="space-y-1.5">
                {fallbackHistory.fallback_events.slice(0, 5).map((ev) => (
                  <div
                    key={ev.attempt_id}
                    className="rounded border border-amber-400/30 bg-amber-500/5 px-3 py-2 text-amber-200"
                  >
                    <span className="font-mono">
                      {ev.requested_model_id ?? "?"} -&gt;{" "}
                      {ev.actual_model_id ?? "?"}
                    </span>{" "}
                    · {ev.fallback_reason ?? "Fallback triggered"}
                  </div>
                ))}
              </div>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
