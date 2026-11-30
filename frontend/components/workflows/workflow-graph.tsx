"use client";

import { ArrowRight, Layers } from "lucide-react";
import { StatusIndicator } from "@/components/common/status-indicator";
import type { ExecutionBatch, WorkflowDependencyEdge, WorkflowStageExecution } from "@/types/api";

interface WorkflowGraphProps {
  stages: WorkflowStageExecution[];
  dependencies: WorkflowDependencyEdge[];
  batches?: ExecutionBatch[];
}

function toneForState(status: string): "nominal" | "loading" | "warning" | "error" | "neutral" {
  switch (status) {
    case "COMPLETED":
    case "SKIPPED":
      return "nominal";
    case "RUNNING":
    case "QUEUED":
    case "RETRYING":
      return "loading";
    case "WAITING_FOR_APPROVAL":
    case "BLOCKED":
      return "warning";
    case "FAILED":
      return "error";
    default:
      return "neutral";
  }
}

export function WorkflowGraph({ stages, dependencies, batches }: WorkflowGraphProps) {
  const stageMap = new Map(stages.map((s) => [s.stage_type, s]));

  // Derive waves from batches or fallback to stage.batch_index
  const waveNumbers = Array.from(new Set(stages.map((s) => s.batch_index))).sort((a, b) => a - b);
  const resolvedBatches: ExecutionBatch[] =
    batches && batches.length > 0
      ? batches
      : waveNumbers.map((idx) => {
          const items = stages.filter((s) => s.batch_index === idx).map((s) => s.stage_type);
          return {
            batch_index: idx,
            stages: items,
            parallelizable: items.length > 1,
          };
        });

  const depsByTarget = new Map<string, string[]>();
  for (const edge of dependencies) {
    const list = depsByTarget.get(edge.stage_type) ?? [];
    list.push(edge.depends_on_stage_type);
    depsByTarget.set(edge.stage_type, list);
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between text-xs text-slate-400">
        <span className="flex items-center gap-1.5 font-medium text-slate-300">
          <Layers className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
          <span>Topological Execution DAG ({resolvedBatches.length} wave(s))</span>
        </span>
        <span className="font-mono text-slate-500">
          Left-to-right dependency waves; stacked items run concurrently when GPU/worker capacity permits
        </span>
      </div>

      <div className="flex flex-col gap-3 lg:flex-row lg:items-stretch lg:overflow-x-auto pb-2">
        {resolvedBatches.map((batch, waveIdx) => (
          <div key={batch.batch_index} className="flex items-center gap-2 shrink-0">
            <div className="min-w-[210px] rounded-lg border border-border bg-[#090D16] p-3 space-y-2.5">
              <div className="flex items-center justify-between text-[11px] font-mono text-slate-500">
                <span>WAVE {batch.batch_index + 1}</span>
                <span>{batch.stages.length > 1 ? "PARALLEL LANE" : "SEQUENTIAL"}</span>
              </div>

              <div className="space-y-2">
                {batch.stages.map((stKey) => {
                  const st = stageMap.get(stKey);
                  if (!st) return null;
                  const upstream = depsByTarget.get(stKey) ?? [];
                  return (
                    <div
                      key={st.stage_id}
                      className="rounded-md border border-white/[0.08] bg-[#101726] p-2.5 space-y-1.5"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-medium text-slate-100 truncate">
                          {st.display_name}
                        </span>
                        <span className="font-mono text-[11px] text-slate-400 tabular-nums">
                          {st.progress_percent.toFixed(0)}%
                        </span>
                      </div>
                      <StatusIndicator
                        tone={toneForState(st.status)}
                        label={st.status.replaceAll("_", " ")}
                      />
                      {upstream.length > 0 && (
                        <p className="font-mono text-[10px] text-slate-500 truncate">
                          After: {upstream.join(", ")}
                        </p>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>

            {waveIdx < resolvedBatches.length - 1 && (
              <ArrowRight
                className="hidden lg:block h-4 w-4 text-slate-600 shrink-0"
                aria-hidden="true"
              />
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
