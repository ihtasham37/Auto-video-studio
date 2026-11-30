"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { Activity, RefreshCw, ShieldAlert, Workflow } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { StatusIndicator } from "@/components/common/status-indicator";
import { useStudio } from "@/components/layout/studio-shell";
import { WorkflowApprovalDialog } from "@/components/workflows/workflow-approval-dialog";
import { WorkflowExecutionPanel } from "@/components/workflows/workflow-execution-panel";
import { WorkflowResourceMonitor } from "@/components/workflows/workflow-resource-monitor";
import { WorkflowTemplateSelector } from "@/components/workflows/workflow-template-selector";
import {
  BackendRequestError,
  cancelWorkflowApi,
  createWorkflowDefinitionApi,
  decideWorkflowApprovalApi,
  fetchMonitoringOverviewApi,
  fetchMonitoringResourcesApi,
  fetchWorkflowDefinitionsApi,
  fetchWorkflowEventsApi,
  fetchWorkflowExecutionApi,
  fetchWorkflowTemplatesApi,
  pauseWorkflowApi,
  resumeWorkflowApi,
  retryWorkflowApi,
  retryWorkflowStageApi,
  skipWorkflowStageApi,
  startProjectWorkflowApi,
  validateProjectWorkflowApi,
} from "@/lib/api-client";
import type {
  MonitoringOverview,
  MonitoringResources,
  WorkflowDefinition,
  WorkflowEvent,
  WorkflowExecution,
  WorkflowStartPayload,
  WorkflowTemplate,
  WorkflowValidationResult,
} from "@/types/api";

interface WorkflowsViewProps {
  initialProjectId?: string;
}

export function WorkflowsView({ initialProjectId }: WorkflowsViewProps) {
  const { apiBaseUrl, projects, pushToast } = useStudio();

  const [selectedProjectId, setSelectedProjectId] = useState(
    initialProjectId || projects[0]?.id || ""
  );
  const [templates, setTemplates] = useState<WorkflowTemplate[]>([]);
  const [definitions, setDefinitions] = useState<WorkflowDefinition[]>([]);
  const [overview, setOverview] = useState<MonitoringOverview | null>(null);
  const [resources, setResources] = useState<MonitoringResources | null>(null);
  const [selectedExecutionId, setSelectedExecutionId] = useState<string | null>(null);
  const [selectedExecution, setSelectedExecution] = useState<WorkflowExecution | null>(null);
  const [events, setEvents] = useState<WorkflowEvent[]>([]);
  const [validation, setValidation] = useState<WorkflowValidationResult | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!selectedProjectId && projects.length > 0) {
      setSelectedProjectId(projects[0].id);
    }
  }, [projects, selectedProjectId]);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [tplRes, defRes, ovRes, resRes] = await Promise.all([
        fetchWorkflowTemplatesApi(apiBaseUrl),
        fetchWorkflowDefinitionsApi(apiBaseUrl, selectedProjectId || undefined),
        fetchMonitoringOverviewApi(apiBaseUrl),
        fetchMonitoringResourcesApi(apiBaseUrl),
      ]);
      setTemplates(tplRes.data);
      setDefinitions(defRes.data);
      setOverview(ovRes.data);
      setResources(resRes.data);

      const targetExecId =
        selectedExecutionId || ovRes.data.recent_executions[0]?.workflow_id || null;
      if (targetExecId) {
        setSelectedExecutionId(targetExecId);
        const [exRes, evRes] = await Promise.all([
          fetchWorkflowExecutionApi(apiBaseUrl, targetExecId),
          fetchWorkflowEventsApi(apiBaseUrl, targetExecId, 100),
        ]);
        setSelectedExecution(exRes.data);
        setEvents(evRes.data);
      } else {
        setSelectedExecution(null);
        setEvents([]);
      }
    } catch (error) {
      pushToast(
        "Workflow monitor unavailable",
        error instanceof BackendRequestError ? error.message : "Failed to load workflow state.",
        "error"
      );
    } finally {
      setLoading(false);
    }
  }, [apiBaseUrl, pushToast, selectedExecutionId, selectedProjectId]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  // Auto-poll while an execution is active
  useEffect(() => {
    if (!selectedExecution) return;
    if (["COMPLETED", "FAILED", "CANCELLED"].includes(selectedExecution.status)) {
      return;
    }
    const timer = setInterval(() => {
      void loadAll();
    }, 3000);
    return () => clearInterval(timer);
  }, [loadAll, selectedExecution]);

  const handleValidate = async (payload: WorkflowStartPayload) => {
    if (!selectedProjectId) return;
    setBusy(true);
    try {
      const res = await validateProjectWorkflowApi(apiBaseUrl, selectedProjectId, payload);
      setValidation(res.data);
      pushToast(
        res.data.valid ? "Workflow valid" : "Validation issues found",
        res.data.valid
          ? "DAG validated cleanly against registered agents and assets."
          : "Resolve validation errors before launching.",
        res.data.valid ? "success" : "error"
      );
    } catch (error) {
      pushToast(
        "Validation failed",
        error instanceof BackendRequestError ? error.message : "Request failed.",
        "error"
      );
    } finally {
      setBusy(false);
    }
  };

  const handleStart = async (payload: WorkflowStartPayload) => {
    if (!selectedProjectId) return;
    setBusy(true);
    try {
      const res = await startProjectWorkflowApi(apiBaseUrl, selectedProjectId, payload);
      setValidation(null);
      setSelectedExecutionId(res.data.workflow_id);
      setSelectedExecution(res.data);
      pushToast("Workflow started", `Execution '${res.data.name}' queued.`, "success");
      await loadAll();
    } catch (error) {
      pushToast(
        "Start failed",
        error instanceof BackendRequestError ? error.message : "Request failed.",
        "error"
      );
    } finally {
      setBusy(false);
    }
  };

  const handleSaveDefinition = async (
    payload: WorkflowStartPayload & { project_id?: string | null; name: string; description?: string }
  ) => {
    setBusy(true);
    try {
      const res = await createWorkflowDefinitionApi(apiBaseUrl, payload);
      pushToast("Preset saved", `Saved workflow preset '${res.data.name}'.`, "success");
      await loadAll();
    } catch (error) {
      pushToast(
        "Save failed",
        error instanceof BackendRequestError ? error.message : "Request failed.",
        "error"
      );
    } finally {
      setBusy(false);
    }
  };

  const runAction = async (fn: () => Promise<{ data: WorkflowExecution }>, label: string) => {
    setBusy(true);
    try {
      const res = await fn();
      setSelectedExecution(res.data);
      setSelectedExecutionId(res.data.workflow_id);
      pushToast(label, `Workflow '${res.data.name}' updated.`, "success");
      await loadAll();
    } catch (error) {
      pushToast(
        `${label} failed`,
        error instanceof BackendRequestError ? error.message : "Request failed.",
        "error"
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-2xl font-semibold tracking-tight text-slate-100 flex items-center gap-2.5">
            <Workflow className="h-6 w-6 text-cyan-400" aria-hidden="true" />
            <span>Workflow Orchestration & Monitoring</span>
          </h2>
          <p className="text-sm text-slate-400 mt-1">
            Coordinate script, voice, visual, video editing, thumbnail, and YouTube stages with DAG dependencies, human approvals, and GPU-aware scheduling.
          </p>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <Button variant="outline" size="sm" onClick={() => void loadAll()} disabled={loading || busy}>
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} aria-hidden="true" />
            <span>Refresh Monitor</span>
          </Button>
          <Link href="/projects/new">
            <Button size="sm">New Project</Button>
          </Link>
        </div>
      </div>

      {/* Monitoring Summary Metrics */}
      {overview && (
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-6">
          <Card glass>
            <CardContent className="p-4">
              <p className="text-xs text-slate-400">Total Runs</p>
              <p className="font-mono text-2xl font-semibold text-slate-100 tabular-nums mt-1">
                {overview.total_workflows}
              </p>
            </CardContent>
          </Card>
          <Card glass>
            <CardContent className="p-4">
              <p className="text-xs text-slate-400">Active</p>
              <p className="font-mono text-2xl font-semibold text-cyan-300 tabular-nums mt-1">
                {overview.active_workflows}
              </p>
            </CardContent>
          </Card>
          <Card glass>
            <CardContent className="p-4">
              <p className="text-xs text-slate-400">Awaiting Approval</p>
              <p className="font-mono text-2xl font-semibold text-amber-300 tabular-nums mt-1">
                {overview.waiting_approval_workflows}
              </p>
            </CardContent>
          </Card>
          <Card glass>
            <CardContent className="p-4">
              <p className="text-xs text-slate-400">Paused</p>
              <p className="font-mono text-2xl font-semibold text-slate-200 tabular-nums mt-1">
                {overview.paused_workflows}
              </p>
            </CardContent>
          </Card>
          <Card glass>
            <CardContent className="p-4">
              <p className="text-xs text-slate-400">Completed</p>
              <p className="font-mono text-2xl font-semibold text-emerald-400 tabular-nums mt-1">
                {overview.completed_workflows}
              </p>
            </CardContent>
          </Card>
          <Card glass>
            <CardContent className="p-4">
              <p className="text-xs text-slate-400">Failed</p>
              <p className="font-mono text-2xl font-semibold text-rose-400 tabular-nums mt-1">
                {overview.failed_workflows}
              </p>
            </CardContent>
          </Card>
        </div>
      )}

      {/* Global Pending Approvals Queue */}
      {overview && overview.pending_approvals.length > 0 && (
        <WorkflowApprovalDialog
          approvals={overview.pending_approvals}
          busy={busy}
          onDecide={(approvalId, action, notes) =>
            void runAction(
              () => decideWorkflowApprovalApi(apiBaseUrl, approvalId, action, notes),
              `Approval ${action}`
            )
          }
        />
      )}

      {/* Target Project Selector + Builder */}
      <Card glass>
        <CardContent className="pt-6 space-y-2">
          <Label htmlFor="wf-project-select" className="text-xs text-slate-300">
            Target Production Project
          </Label>
          {projects.length === 0 ? (
            <div className="flex items-center justify-between rounded border border-border bg-[#090D16] p-3 text-xs text-slate-400">
              <span>No projects created yet. Create a project first to launch an orchestrated pipeline.</span>
              <Link href="/projects/new">
                <Button size="sm" variant="outline">Create Project</Button>
              </Link>
            </div>
          ) : (
            <Select
              id="wf-project-select"
              value={selectedProjectId}
              onChange={(e) => {
                setSelectedProjectId(e.target.value);
                setValidation(null);
              }}
            >
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.title} ({p.target_resolution} · {p.status})
                </option>
              ))}
            </Select>
          )}
        </CardContent>
      </Card>

      <WorkflowTemplateSelector
        templates={templates}
        definitions={definitions}
        selectedProjectId={selectedProjectId}
        busy={busy}
        validation={validation}
        onValidate={(payload) => void handleValidate(payload)}
        onStart={(payload) => void handleStart(payload)}
        onSaveDefinition={(payload) => void handleSaveDefinition(payload)}
      />

      {/* Execution Selector / History Table */}
      <Card glass>
        <CardHeader className="pb-3">
          <div className="flex items-center justify-between">
            <div>
              <CardTitle className="text-base flex items-center gap-2">
                <Activity className="h-4 w-4 text-cyan-400" aria-hidden="true" />
                <span>Workflow Execution History ({overview?.recent_executions.length ?? 0})</span>
              </CardTitle>
              <CardDescription className="text-xs">
                Select any execution run to inspect its live DAG, stage states, retries, and timeline.
              </CardDescription>
            </div>
          </div>
        </CardHeader>
        <CardContent>
          {!overview || overview.recent_executions.length === 0 ? (
            <p className="text-xs text-slate-400 py-4">
              No workflow executions recorded yet. Choose a template above and click Start Orchestrated Workflow.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-border text-slate-400">
                  <tr>
                    <th className="py-2 pr-4 font-medium">Workflow</th>
                    <th className="py-2 pr-4 font-medium">Template</th>
                    <th className="py-2 pr-4 font-medium">Status</th>
                    <th className="py-2 pr-4 font-medium">Progress</th>
                    <th className="py-2 pr-4 font-medium">Updated</th>
                    <th className="py-2 font-medium text-right">Inspect</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/60">
                  {overview.recent_executions.map((ex) => {
                    const isSelected = ex.workflow_id === selectedExecution?.workflow_id;
                    return (
                      <tr
                        key={ex.workflow_id}
                        className={isSelected ? "bg-cyan-500/[0.06]" : "hover:bg-white/[0.02]"}
                      >
                        <td className="py-2.5 pr-4">
                          <p className="font-medium text-slate-100">{ex.name}</p>
                          <p className="font-mono text-[11px] text-slate-500">{ex.workflow_id}</p>
                        </td>
                        <td className="py-2.5 pr-4 font-mono text-slate-300">{ex.template_key}</td>
                        <td className="py-2.5 pr-4">
                          <StatusIndicator
                            tone={
                              ex.status === "COMPLETED"
                                ? "nominal"
                                : ex.status === "FAILED" || ex.status === "CANCELLED"
                                  ? "error"
                                  : ex.status === "WAITING_FOR_APPROVAL" || ex.status === "PAUSED"
                                    ? "warning"
                                    : "loading"
                            }
                            label={ex.status}
                          />
                        </td>
                        <td className="py-2.5 pr-4 font-mono tabular-nums text-slate-200">
                          {ex.progress_percent.toFixed(1)}% ({ex.progress_source})
                        </td>
                        <td className="py-2.5 pr-4 font-mono text-slate-400 tabular-nums">
                          {new Date(ex.updated_at).toLocaleString()}
                        </td>
                        <td className="py-2.5 text-right">
                          <Button
                            size="sm"
                            variant={isSelected ? "secondary" : "outline"}
                            onClick={() => setSelectedExecutionId(ex.workflow_id)}
                          >
                            <span>{isSelected ? "Selected" : "Inspect"}</span>
                          </Button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Live Selected Execution Detail */}
      {selectedExecution && (
        <WorkflowExecutionPanel
          execution={selectedExecution}
          events={events}
          busy={busy}
          onRefresh={() => void loadAll()}
          onPause={(id) => void runAction(() => pauseWorkflowApi(apiBaseUrl, id), "Pause workflow")}
          onResume={(id) => void runAction(() => resumeWorkflowApi(apiBaseUrl, id), "Resume workflow")}
          onCancel={(id) => void runAction(() => cancelWorkflowApi(apiBaseUrl, id), "Cancel workflow")}
          onRetryWorkflow={(id) =>
            void runAction(() => retryWorkflowApi(apiBaseUrl, id), "Retry workflow")
          }
          onRetryStage={(wfId, stId) =>
            void runAction(() => retryWorkflowStageApi(apiBaseUrl, wfId, stId), "Retry stage")
          }
          onSkipStage={(wfId, stId) =>
            void runAction(() => skipWorkflowStageApi(apiBaseUrl, wfId, stId), "Skip stage")
          }
          onDecideApproval={(appId, action, notes) =>
            void runAction(
              () => decideWorkflowApprovalApi(apiBaseUrl, appId, action, notes),
              `Approval ${action}`
            )
          }
        />
      )}

      {/* Hardware & Agents Resource Monitor */}
      <WorkflowResourceMonitor resources={resources} />

      <div className="flex items-center gap-2 text-xs text-slate-500">
        <ShieldAlert className="h-3.5 w-3.5 text-slate-500" aria-hidden="true" />
        <span>
          Human approval safety active: YouTube publishing always enforces explicit confirmation before upload.
        </span>
      </div>
    </div>
  );
}
