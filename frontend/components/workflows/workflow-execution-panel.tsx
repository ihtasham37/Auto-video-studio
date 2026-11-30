"use client";

import { Pause, Play, RefreshCw, RotateCcw, XCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { StatusIndicator } from "@/components/common/status-indicator";
import { WorkflowApprovalDialog } from "@/components/workflows/workflow-approval-dialog";
import { WorkflowEventTimeline } from "@/components/workflows/workflow-event-timeline";
import { WorkflowGraph } from "@/components/workflows/workflow-graph";
import { WorkflowStageCard } from "@/components/workflows/workflow-stage-card";
import type {
  ExecutionBatch,
  WorkflowEvent,
  WorkflowExecution,
} from "@/types/api";

interface WorkflowExecutionPanelProps {
  execution: WorkflowExecution;
  events: WorkflowEvent[];
  busy: boolean;
  onRefresh: () => void;
  onPause: (id: string) => void;
  onResume: (id: string) => void;
  onCancel: (id: string) => void;
  onRetryWorkflow: (id: string) => void;
  onRetryStage: (workflowId: string, stageId: string) => void;
  onSkipStage: (workflowId: string, stageId: string) => void;
  onDecideApproval: (
    approvalId: string,
    action: "approve" | "reject" | "revision",
    notes: string
  ) => void;
}

function workflowTone(status: string): "nominal" | "loading" | "warning" | "error" | "neutral" {
  switch (status) {
    case "COMPLETED":
      return "nominal";
    case "RUNNING":
    case "QUEUED":
    case "RECOVERING":
    case "VALIDATING":
      return "loading";
    case "WAITING_FOR_APPROVAL":
    case "PAUSED":
    case "PAUSE_REQUESTED":
      return "warning";
    case "FAILED":
    case "CANCEL_REQUESTED":
    case "CANCELLED":
      return "error";
    default:
      return "neutral";
  }
}

export function WorkflowExecutionPanel({
  execution,
  events,
  busy,
  onRefresh,
  onPause,
  onResume,
  onCancel,
  onRetryWorkflow,
  onRetryStage,
  onSkipStage,
  onDecideApproval,
}: WorkflowExecutionPanelProps) {
  const tone = workflowTone(execution.status);
  const pendingApprovals = execution.approvals.filter((a) => a.status === "pending");
  const isTerminal = ["COMPLETED", "FAILED", "CANCELLED"].includes(execution.status);
  const canPause = ["RUNNING", "QUEUED", "WAITING_FOR_APPROVAL"].includes(execution.status);
  const canResume = ["PAUSED", "PAUSE_REQUESTED", "RECOVERING"].includes(execution.status);
  const canRetry = execution.status === "FAILED";
  const canCancel = !isTerminal;

  const depsByStage = new Map<string, string[]>();
  for (const edge of execution.dependencies) {
    const arr = depsByStage.get(edge.stage_type) ?? [];
    arr.push(edge.depends_on_stage_type);
    depsByStage.set(edge.stage_type, arr);
  }

  const planBatches = Array.isArray((execution.execution_plan as { batches?: ExecutionBatch[] })?.batches)
    ? ((execution.execution_plan as { batches?: ExecutionBatch[] }).batches ?? [])
    : undefined;

  return (
    <div className="space-y-6">
      {/* Execution Summary & Lifecycle Controls */}
      <Card glass>
        <CardHeader className="pb-3">
          <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
            <div className="space-y-1.5 min-w-0">
              <div className="flex flex-wrap items-center gap-3">
                <CardTitle className="text-lg">{execution.name}</CardTitle>
                <StatusIndicator tone={tone} label={execution.status.replaceAll("_", " ")} />
              </div>
              <CardDescription className="text-xs font-mono">
                ID: {execution.workflow_id} · Project: {execution.project_id} · Template: {execution.template_key}
              </CardDescription>
            </div>

            <div className="flex flex-wrap items-center gap-2 shrink-0">
              <Button variant="outline" size="sm" disabled={busy} onClick={onRefresh}>
                <RefreshCw className={`h-3.5 w-3.5 ${busy ? "animate-spin" : ""}`} aria-hidden="true" />
                <span>Refresh</span>
              </Button>

              {canPause && (
                <Button
                  variant="outline"
                  size="sm"
                  disabled={busy}
                  onClick={() => onPause(execution.workflow_id)}
                >
                  <Pause className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Pause</span>
                </Button>
              )}

              {canResume && (
                <Button
                  size="sm"
                  disabled={busy}
                  onClick={() => onResume(execution.workflow_id)}
                >
                  <Play className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Resume</span>
                </Button>
              )}

              {canRetry && (
                <Button
                  size="sm"
                  disabled={busy}
                  onClick={() => onRetryWorkflow(execution.workflow_id)}
                >
                  <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Retry Remaining</span>
                </Button>
              )}

              {canCancel && (
                <Button
                  variant="destructive"
                  size="sm"
                  disabled={busy}
                  onClick={() => onCancel(execution.workflow_id)}
                >
                  <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Cancel</span>
                </Button>
              )}
            </div>
          </div>
        </CardHeader>

        <CardContent className="space-y-4">
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <span className="text-slate-400">
                Overall progress source:{" "}
                <span className="font-mono text-slate-200">{execution.progress_source}</span>
                {execution.current_stage_type
                  ? ` · Active stage: ${execution.current_stage_type}`
                  : ""}
              </span>
              <span className="font-mono text-sm font-semibold text-slate-100 tabular-nums">
                {execution.progress_percent.toFixed(1)}%
              </span>
            </div>
            <Progress
              value={execution.progress_percent}
              tone={tone === "error" ? "error" : tone === "warning" ? "warning" : tone === "nominal" ? "success" : "default"}
            />
          </div>

          {execution.error_message && (
            <div className="rounded-md border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">
              <span className="font-mono font-semibold text-rose-300">
                {execution.error_category ?? "workflow_error"}:
              </span>{" "}
              {execution.error_message}
            </div>
          )}

          <WorkflowGraph
            stages={execution.stages}
            dependencies={execution.dependencies}
            batches={planBatches}
          />
        </CardContent>
      </Card>

      {/* Pending Human Approvals */}
      <WorkflowApprovalDialog
        approvals={pendingApprovals}
        busy={busy}
        onDecide={onDecideApproval}
      />

      {/* Per-Stage Detailed Cards */}
      <Card glass>
        <CardHeader className="pb-3">
          <CardTitle className="text-base">
            Stage Executions ({execution.stages.length})
          </CardTitle>
          <CardDescription className="text-xs">
            Inspect per-stage retries, artifacts, failure diagnostics, and targeted stage controls.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
            {execution.stages.map((st) => (
              <WorkflowStageCard
                key={st.stage_id}
                stage={st}
                dependencies={depsByStage.get(st.stage_type) ?? []}
                busy={busy}
                onRetryStage={(stageId) => onRetryStage(execution.workflow_id, stageId)}
                onSkipStage={(stageId) => onSkipStage(execution.workflow_id, stageId)}
              />
            ))}
          </div>
        </CardContent>
      </Card>

      {/* Audit & Checkpoint History */}
      <Card glass>
        <CardHeader className="pb-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle className="text-base">
                Workflow Event Timeline ({events.length})
              </CardTitle>
              <CardDescription className="text-xs">
                Real-time sanitized state transitions, retries, checkpoints, and approval audit trail.
              </CardDescription>
            </div>
            <span className="font-mono text-xs text-slate-400 tabular-nums">
              {execution.checkpoint_refs.length} checkpoint(s) linked
            </span>
          </div>
        </CardHeader>
        <CardContent>
          <WorkflowEventTimeline events={events} />
        </CardContent>
      </Card>
    </div>
  );
}
