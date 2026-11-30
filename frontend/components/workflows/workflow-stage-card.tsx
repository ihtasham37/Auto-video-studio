"use client";

import { AlertTriangle, CheckCircle2, Clock, FastForward, RotateCcw, ShieldCheck } from "lucide-react";
import { Button } from "@/components/ui/button";
import { StatusIndicator } from "@/components/common/status-indicator";
import { Progress } from "@/components/ui/progress";
import type { WorkflowStageExecution } from "@/types/api";

interface WorkflowStageCardProps {
  stage: WorkflowStageExecution;
  dependencies: string[];
  busy: boolean;
  onRetryStage: (stageId: string) => void;
  onSkipStage: (stageId: string) => void;
}

function mapStageTone(status: string): "nominal" | "loading" | "warning" | "error" | "neutral" {
  switch (status) {
    case "COMPLETED":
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

export function WorkflowStageCard({
  stage,
  dependencies,
  busy,
  onRetryStage,
  onSkipStage,
}: WorkflowStageCardProps) {
  const tone = mapStageTone(stage.status);
  const canRetry = ["FAILED", "CANCELLED", "BLOCKED", "COMPLETED"].includes(stage.status);
  const canSkip =
    stage.optional && !["RUNNING", "COMPLETED", "SKIPPED"].includes(stage.status);

  return (
    <div className="rounded-lg border border-border bg-[#0B101B] p-4 space-y-3">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 space-y-1">
          <div className="flex items-center gap-2">
            <span className="font-mono text-xs text-slate-500 tabular-nums">
              #{stage.stage_order}
            </span>
            <h4 className="text-sm font-semibold text-slate-100 truncate">
              {stage.display_name}
            </h4>
          </div>
          <p className="font-mono text-xs text-slate-400">
            Agent: {stage.agent_id}
            {stage.requires_gpu ? ` · ~${stage.estimated_vram_mb} MB VRAM` : " · CPU/IO"}
          </p>
        </div>

        <StatusIndicator tone={tone} label={stage.status.replaceAll("_", " ")} />
      </div>

      <div className="space-y-1.5">
        <div className="flex items-center justify-between text-xs">
          <span className="text-slate-400">
            Progress source:{" "}
            <span className="font-mono text-slate-300">{stage.progress_source}</span>
          </span>
          <span className="font-mono text-slate-200 tabular-nums">
            {stage.progress_percent.toFixed(0)}%
          </span>
        </div>
        <Progress
          value={stage.progress_percent}
          tone={tone === "error" ? "error" : tone === "warning" ? "warning" : tone === "nominal" ? "success" : "default"}
        />
      </div>

      <dl className="grid grid-cols-2 gap-2 text-xs text-slate-400 pt-1">
        <div>
          <dt className="text-slate-500">Dependencies</dt>
          <dd className="text-slate-300 truncate">
            {dependencies.length > 0 ? dependencies.join(", ") : "None (root stage)"}
          </dd>
        </div>
        <div>
          <dt className="text-slate-500">Retries / Artifacts</dt>
          <dd className="font-mono text-slate-300 tabular-nums">
            {stage.retry_count}/{stage.max_retries} retries · {stage.artifact_ids.length} artifact(s)
          </dd>
        </div>
      </dl>

      {stage.approval_required && (
        <div className="flex items-center gap-1.5 text-xs text-cyan-300">
          <ShieldCheck className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>Explicit human approval gate active</span>
        </div>
      )}

      {stage.error_message && (
        <div className="rounded border border-rose-500/30 bg-rose-500/10 p-2.5 text-xs text-rose-200 space-y-1">
          <div className="flex items-center gap-1.5 font-medium text-rose-300">
            <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>{stage.error_category ?? "execution_error"}</span>
          </div>
          <p className="text-rose-200/90 break-words">{stage.error_message}</p>
        </div>
      )}

      {stage.status === "COMPLETED" && (
        <div className="flex items-center gap-1.5 text-xs text-emerald-400">
          <CheckCircle2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>Completed and checkpointed</span>
        </div>
      )}

      {(canRetry || canSkip) && (
        <div className="flex flex-wrap items-center gap-2 pt-1">
          {canRetry && (
            <Button
              variant="outline"
              size="sm"
              disabled={busy}
              onClick={() => onRetryStage(stage.stage_id)}
            >
              <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Retry Stage</span>
            </Button>
          )}
          {canSkip && (
            <Button
              variant="ghost"
              size="sm"
              disabled={busy}
              onClick={() => onSkipStage(stage.stage_id)}
            >
              <FastForward className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Skip Optional</span>
            </Button>
          )}
        </div>
      )}

      {stage.started_at && (
        <p className="flex items-center gap-1.5 font-mono text-[11px] text-slate-500 tabular-nums">
          <Clock className="h-3 w-3" aria-hidden="true" />
          <span>
            Started {new Date(stage.started_at).toLocaleTimeString()}
            {stage.completed_at
              ? ` · Finished ${new Date(stage.completed_at).toLocaleTimeString()}`
              : ""}
          </span>
        </p>
      )}
    </div>
  );
}
