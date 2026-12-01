"use client";

import { useEffect, useState } from "react";
import {
  Activity,
  Pause,
  Play,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  XCircle,
} from "lucide-react";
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
import { formatTimestamp } from "@/lib/formatters";
import type {
  MonitoringResources,
  WorkflowEvent,
  WorkflowExecution,
} from "@/types/api";

interface LiveProductionMonitorProps {
  apiBaseUrl: string;
  activeWorkflow: WorkflowExecution | null;
  events: WorkflowEvent[];
  resources: MonitoringResources | null;
  busy: boolean;
  onRefresh: () => Promise<void>;
  onPause: () => Promise<void>;
  onResume: () => Promise<void>;
  onCancel: () => Promise<void>;
  onRetry: () => Promise<void>;
  onStreamUpdate: (execution: WorkflowExecution) => void;
}

export function LiveProductionMonitor({
  apiBaseUrl,
  activeWorkflow,
  events,
  resources,
  busy,
  onRefresh,
  onPause,
  onResume,
  onCancel,
  onRetry,
  onStreamUpdate,
}: LiveProductionMonitorProps) {
  const [streamStatus, setStreamStatus] = useState<
    "idle" | "connected" | "closed" | "error"
  >("idle");

  useEffect(() => {
    if (!activeWorkflow) {
      setStreamStatus("idle");
      return;
    }

    const terminalStates = ["COMPLETED", "FAILED", "CANCELLED"];
    if (terminalStates.includes(activeWorkflow.status)) {
      setStreamStatus("closed");
      return;
    }

    const cleanBase = apiBaseUrl.replace(/\/+$/, "");
    const streamUrl = `${cleanBase}/api/v1/workflows/executions/${encodeURIComponent(
      activeWorkflow.workflow_id
    )}/stream`;

    let source: EventSource | null = null;
    try {
      source = new EventSource(streamUrl);
      source.onopen = () => setStreamStatus("connected");
      source.addEventListener("workflow_update", (event: MessageEvent) => {
        try {
          const parsed = JSON.parse(event.data) as WorkflowExecution;
          if (parsed && parsed.workflow_id) {
            onStreamUpdate(parsed);
          }
        } catch {
          // Ignore malformed SSE frame
        }
      });
      source.onerror = () => {
        setStreamStatus("error");
      };
    } catch {
      setStreamStatus("error");
    }

    return () => {
      source?.close();
    };
  }, [activeWorkflow, apiBaseUrl, onStreamUpdate]);

  const pendingApprovals = (activeWorkflow?.approvals ?? []).filter(
    (a) => a.status.toLowerCase() === "pending"
  );

  return (
    <div className="space-y-6">
      {/* Live Execution Control Card */}
      <Card glass>
        <CardHeader className="pb-3">
          <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
            <div>
              <CardTitle className="text-base flex items-center gap-2">
                <Activity className="h-4 w-4 text-cyan-400" aria-hidden="true" />
                <span>Live Production Monitor</span>
              </CardTitle>
              <CardDescription className="text-xs mt-1">
                Streams backend Server-Sent Events (`/workflows/executions/
                {"{id}"}/stream`) and polls real execution checkpoints.
              </CardDescription>
            </div>

            <div className="flex flex-wrap items-center gap-2 shrink-0">
              <span className="font-mono text-xs text-slate-400 mr-2">
                SSE:{" "}
                <strong
                  className={
                    streamStatus === "connected"
                      ? "text-emerald-400"
                      : streamStatus === "error"
                        ? "text-amber-300"
                        : "text-slate-300"
                  }
                >
                  {streamStatus.toUpperCase()}
                </strong>
              </span>

              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={busy}
                onClick={() => void onRefresh()}
                className="whitespace-nowrap shrink-0"
              >
                <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Refresh</span>
              </Button>

              {activeWorkflow && (
                <>
                  {activeWorkflow.status === "PAUSED" ? (
                    <Button
                      type="button"
                      size="sm"
                      disabled={busy}
                      onClick={() => void onResume()}
                      className="whitespace-nowrap shrink-0"
                    >
                      <Play className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>Resume</span>
                    </Button>
                  ) : (
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      disabled={
                        busy ||
                        ["COMPLETED", "FAILED", "CANCELLED"].includes(
                          activeWorkflow.status
                        )
                      }
                      onClick={() => void onPause()}
                      className="whitespace-nowrap shrink-0"
                    >
                      <Pause className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>Pause</span>
                    </Button>
                  )}

                  {activeWorkflow.status === "FAILED" && (
                    <Button
                      type="button"
                      size="sm"
                      disabled={busy}
                      onClick={() => void onRetry()}
                      className="whitespace-nowrap shrink-0"
                    >
                      <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>Retry</span>
                    </Button>
                  )}

                  {!["COMPLETED", "CANCELLED"].includes(
                    activeWorkflow.status
                  ) && (
                    <Button
                      type="button"
                      variant="destructive"
                      size="sm"
                      disabled={busy}
                      onClick={() => void onCancel()}
                      className="whitespace-nowrap shrink-0"
                    >
                      <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>Cancel</span>
                    </Button>
                  )}
                </>
              )}
            </div>
          </div>
        </CardHeader>

        <CardContent className="space-y-4">
          {!activeWorkflow ? (
            <div className="rounded-lg border border-border bg-[#0A0E17] p-6 text-center text-xs text-slate-400">
              No workflow orchestration run has been launched yet for this
              project. Use &ldquo;Launch Mode Workflow&rdquo; in the workspace
              header to start an orchestrated run with live SSE telemetry.
            </div>
          ) : (
            <>
              <div className="space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                  <div className="flex items-center gap-2.5">
                    <span className="font-semibold text-slate-100">
                      {activeWorkflow.name}
                    </span>
                    <StatusIndicator
                      tone={
                        activeWorkflow.status === "COMPLETED"
                          ? "nominal"
                          : activeWorkflow.status === "FAILED"
                            ? "error"
                            : activeWorkflow.status === "WAITING_FOR_APPROVAL"
                              ? "warning"
                              : "loading"
                      }
                      label={activeWorkflow.status}
                    />
                  </div>
                  <span className="font-mono tabular-nums text-slate-200">
                    {activeWorkflow.progress_percent}% ({activeWorkflow.progress_source})
                  </span>
                </div>
                <Progress value={activeWorkflow.progress_percent} />
              </div>

              <dl className="grid grid-cols-1 gap-3 sm:grid-cols-4 text-xs">
                <div className="rounded border border-border bg-[#0A0E17] p-3">
                  <dt className="text-slate-500">Current Active Stage</dt>
                  <dd className="font-mono text-cyan-300 mt-0.5">
                    {activeWorkflow.current_stage_type ?? "Idle / Done"}
                  </dd>
                </div>
                <div className="rounded border border-border bg-[#0A0E17] p-3">
                  <dt className="text-slate-500">Pending Approvals</dt>
                  <dd className="font-mono tabular-nums text-amber-300 mt-0.5">
                    {pendingApprovals.length} gate(s)
                  </dd>
                </div>
                <div className="rounded border border-border bg-[#0A0E17] p-3">
                  <dt className="text-slate-500">Runtime Session</dt>
                  <dd className="font-mono text-slate-300 mt-0.5 truncate">
                    {activeWorkflow.runtime_session_id ??
                      resources?.runtime_session_id ??
                      "Local Control"}
                  </dd>
                </div>
                <div className="rounded border border-border bg-[#0A0E17] p-3">
                  <dt className="text-slate-500">Checkpoints Linked</dt>
                  <dd className="font-mono tabular-nums text-slate-200 mt-0.5">
                    {activeWorkflow.checkpoint_refs.length}
                  </dd>
                </div>
              </dl>

              {pendingApprovals.length > 0 && (
                <div className="rounded-md border border-amber-400/40 bg-amber-500/10 p-3 text-xs text-amber-200 flex items-center gap-2.5">
                  <ShieldAlert
                    className="h-4 w-4 text-amber-400 shrink-0"
                    aria-hidden="true"
                  />
                  <span>
                    Workflow is paused at human approval gate:{" "}
                    <strong>
                      {pendingApprovals.map((a) => a.stage_type).join(", ")}
                    </strong>
                    . Open the Pipeline Flow tab to approve, request revision,
                    or reject.
                  </span>
                </div>
              )}
            </>
          )}
        </CardContent>
      </Card>

      {/* Event Log Stream */}
      <Card glass>
        <CardHeader>
          <CardTitle className="text-base">
            Workflow Execution Event Log
          </CardTitle>
          <CardDescription className="text-xs">
            Chronological audit log emitted by the backend orchestrator.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {events.length === 0 ? (
            <p className="text-xs text-slate-400 py-6 text-center">
              No workflow events recorded yet.
            </p>
          ) : (
            <div className="max-h-96 overflow-y-auto divide-y divide-border rounded border border-border bg-[#080B12]">
              {events.map((ev) => (
                <div
                  key={ev.event_id}
                  className="px-3.5 py-2.5 flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between text-xs"
                >
                  <div className="space-y-0.5 min-w-0">
                    <div className="flex items-center gap-2 font-mono text-[11px]">
                      <span
                        className={
                          ev.severity === "error"
                            ? "text-red-400"
                            : ev.severity === "warning"
                              ? "text-amber-300"
                              : "text-cyan-300"
                        }
                      >
                        {ev.event_type}
                      </span>
                      {ev.stage_type && (
                        <>
                          <span aria-hidden="true">·</span>
                          <span className="text-slate-400">{ev.stage_type}</span>
                        </>
                      )}
                    </div>
                    <p className="text-slate-200">{ev.message}</p>
                  </div>
                  <span className="font-mono text-[11px] text-slate-500 tabular-nums whitespace-nowrap shrink-0">
                    {formatTimestamp(ev.created_at)}
                  </span>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
