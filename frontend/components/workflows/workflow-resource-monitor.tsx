"use client";

import { Bot, Cpu, HardDrive } from "lucide-react";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { StatusIndicator } from "@/components/common/status-indicator";
import type { MonitoringResources } from "@/types/api";

interface WorkflowResourceMonitorProps {
  resources: MonitoringResources | null;
}

export function WorkflowResourceMonitor({ resources }: WorkflowResourceMonitorProps) {
  if (!resources) {
    return null;
  }

  return (
    <Card glass>
      <CardHeader className="pb-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <CardTitle className="text-base">
              GPU, Worker & Registered Agents Monitor
            </CardTitle>
            <CardDescription className="text-xs">
              Live hardware allocation without cross-GPU VRAM pooling, plus active runtime & agent readiness.
            </CardDescription>
          </div>
          <StatusIndicator
            tone={resources.runtime_connected ? "nominal" : "neutral"}
            label={
              resources.runtime_connected
                ? `Worker Connected (${resources.runtime_type ?? "GPU"})`
                : "Local Backend Mode"
            }
          />
        </div>
      </CardHeader>

      <CardContent className="space-y-4">
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 text-xs">
          <div className="rounded-md border border-border bg-[#090D16] p-3">
            <p className="text-slate-500">Detected GPUs</p>
            <p className="font-mono text-lg font-semibold text-slate-100 tabular-nums mt-0.5">
              {resources.gpu_count}
            </p>
          </div>
          <div className="rounded-md border border-border bg-[#090D16] p-3">
            <p className="text-slate-500">Active GPU Reservations</p>
            <p className="font-mono text-lg font-semibold text-slate-100 tabular-nums mt-0.5">
              {resources.active_reservations.length}
            </p>
          </div>
          <div className="rounded-md border border-border bg-[#090D16] p-3">
            <p className="text-slate-500">Cached Models</p>
            <p className="font-mono text-lg font-semibold text-slate-100 tabular-nums mt-0.5">
              {resources.cached_models_count}
            </p>
          </div>
          <div className="rounded-md border border-border bg-[#090D16] p-3">
            <p className="text-slate-500">Loaded in VRAM</p>
            <p className="font-mono text-lg font-semibold text-cyan-300 tabular-nums mt-0.5">
              {resources.loaded_models_count}
            </p>
          </div>
        </div>

        {resources.devices.length > 0 ? (
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {resources.devices.map((dev, idx) => {
              const gpuIdx = Number(dev.gpu_index ?? idx);
              const name = String(dev.device_name ?? dev.name ?? `GPU ${gpuIdx}`);
              const totalMb = Number(dev.total_vram_mb ?? 0);
              const usedMb = Number(dev.used_vram_mb ?? 0);
              const freeMb = Number(dev.free_vram_mb ?? Math.max(0, totalMb - usedMb));
              return (
                <div
                  key={`${gpuIdx}-${name}`}
                  className="rounded-md border border-border bg-[#090D16] p-3 text-xs space-y-1.5"
                >
                  <div className="flex items-center justify-between">
                    <span className="flex items-center gap-1.5 font-medium text-slate-100">
                      <Cpu className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
                      <span>
                        GPU #{gpuIdx}: {name}
                      </span>
                    </span>
                    <span className="font-mono text-emerald-400 tabular-nums">
                      {freeMb} MB free
                    </span>
                  </div>
                  <p className="font-mono text-[11px] text-slate-400 tabular-nums">
                    Used {usedMb} MB / {totalMb} MB total
                  </p>
                </div>
              );
            })}
          </div>
        ) : (
          <div className="flex items-center gap-2 rounded-md border border-border bg-[#090D16] p-3 text-xs text-slate-400">
            <HardDrive className="h-4 w-4 text-slate-500 shrink-0" aria-hidden="true" />
            <span>
              No dedicated GPU device telemetry currently active. Connect a Colab, Kaggle, or local CUDA runtime for GPU-accelerated waves.
            </span>
          </div>
        )}

        <div className="space-y-2">
          <p className="text-xs font-medium text-slate-300 flex items-center gap-1.5">
            <Bot className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
            <span>Registered Pipeline Agents ({resources.agents.length})</span>
          </p>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {resources.agents.map((ag) => {
              const id = String(ag.agent_id ?? "agent");
              const name = String(ag.name ?? id);
              const status = String(ag.status ?? "idle");
              const implemented = Boolean(ag.implemented ?? true);
              return (
                <div
                  key={id}
                  className="flex items-center justify-between rounded-md border border-border bg-[#090D16] px-3 py-2 text-xs"
                >
                  <div className="min-w-0">
                    <p className="font-medium text-slate-200 truncate">{name}</p>
                    <p className="font-mono text-[11px] text-slate-500 truncate">{id}</p>
                  </div>
                  <StatusIndicator
                    tone={
                      status === "running"
                        ? "loading"
                        : status === "error"
                          ? "error"
                          : implemented
                            ? "nominal"
                            : "neutral"
                    }
                    label={status}
                  />
                </div>
              );
            })}
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
