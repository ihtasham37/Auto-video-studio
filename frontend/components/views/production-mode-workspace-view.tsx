"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Activity,
  AlertTriangle,
  ArrowLeft,
  Cpu,
  FileCheck2,
  Layers,
  Lock,
  Play,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  Workflow,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { StatusIndicator } from "@/components/common/status-indicator";
import { useStudio } from "@/components/layout/studio-shell";
import { VisualPipelineGraph } from "@/components/production/visual-pipeline-graph";
import { SceneManagerPanel } from "@/components/production/scene-manager-panel";
import { ModelInspectionPanel } from "@/components/production/model-inspection-panel";
import { LiveProductionMonitor } from "@/components/production/live-production-monitor";
import { FinalReviewDeliveryPanel } from "@/components/production/final-review-delivery-panel";
import { ModeWorkspaceModules } from "@/components/production/mode-workspace-modules";
import {
  BackendRequestError,
  approveScriptApi,
  approveVisualScenePlanApi,
  cancelWorkflowApi,
  decideWorkflowApprovalApi,
  fetchEditorWorkspaceApi,
  fetchMonitoringResourcesApi,
  fetchProjectAudioAssetsApi,
  fetchProjectDetail,
  fetchProjectScriptsApi,
  fetchProjectWorkflowsApi,
  fetchThumbnailWorkspaceApi,
  fetchTtsModelsApi,
  fetchVisualModelsApi,
  fetchVisualScenesApi,
  fetchWorkflowEventsApi,
  fetchYouTubeMetadataApi,
  fetchYouTubeOAuthStatusApi,
  pauseWorkflowApi,
  resumeWorkflowApi,
  retryWorkflowApi,
  retryWorkflowStageApi,
  startProjectWorkflowApi,
} from "@/lib/api-client";
import {
  getModeWorkspaceHref,
  getProductionModeSpec,
  type ModePipelineStageSpec,
  type ModeRouteSlug,
} from "@/lib/production-modes";
import type {
  AudioAssetsListResponse,
  EditorWorkspace,
  MonitoringResources,
  ProjectDetailResponse,
  ScriptDetail,
  ThumbnailWorkspace,
  TTSModelsDiscoveryResponse,
  VisualModelsDiscoveryResponse,
  VisualScenesListResponse,
  WorkflowApproval,
  WorkflowEvent,
  WorkflowExecution,
  YouTubeMetadata,
  YouTubeOAuthStatus,
} from "@/types/api";

interface ProductionModeWorkspaceViewProps {
  projectId: string;
  routeSlug?: ModeRouteSlug;
}

type WorkspaceTab =
  | "pipeline"
  | "mode_studio"
  | "scenes"
  | "models"
  | "monitor"
  | "review";

export function ProductionModeWorkspaceView({
  projectId,
  routeSlug,
}: ProductionModeWorkspaceViewProps) {
  const { apiBaseUrl, backend, pushToast } = useStudio();

  const [activeTab, setActiveTab] = useState<WorkspaceTab>("pipeline");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const [projectDetail, setProjectDetail] =
    useState<ProjectDetailResponse | null>(null);
  const [workflows, setWorkflows] = useState<WorkflowExecution[]>([]);
  const [activeWorkflow, setActiveWorkflow] =
    useState<WorkflowExecution | null>(null);
  const [workflowEvents, setWorkflowEvents] = useState<WorkflowEvent[]>([]);
  const [scripts, setScripts] = useState<ScriptDetail[]>([]);
  const [audioAssets, setAudioAssets] =
    useState<AudioAssetsListResponse | null>(null);
  const [ttsModels, setTtsModels] =
    useState<TTSModelsDiscoveryResponse | null>(null);
  const [visualScenes, setVisualScenes] =
    useState<VisualScenesListResponse | null>(null);
  const [visualDiscovery, setVisualDiscovery] =
    useState<VisualModelsDiscoveryResponse | null>(null);
  const [editorWorkspace, setEditorWorkspace] =
    useState<EditorWorkspace | null>(null);
  const [thumbnailWorkspace, setThumbnailWorkspace] =
    useState<ThumbnailWorkspace | null>(null);
  const [youtubeMetadata, setYoutubeMetadata] =
    useState<YouTubeMetadata | null>(null);
  const [youtubeOAuth, setYoutubeOAuth] = useState<YouTubeOAuthStatus | null>(
    null
  );
  const [resources, setResources] = useState<MonitoringResources | null>(null);

  // Launch Workflow Modal with Approval Gate toggles
  const [launchOpen, setLaunchOpen] = useState(false);
  const [gateScript, setGateScript] = useState(true);
  const [gateVoice, setGateVoice] = useState(true);
  const [gateVisual, setGateVisual] = useState(true);
  const [gateEditor, setGateEditor] = useState(true);

  const loadWorkspace = useCallback(async () => {
    setErrorMessage(null);
    try {
      const [
        detailRes,
        wfRes,
        scriptsRes,
        audioRes,
        ttsRes,
        scenesRes,
        visModRes,
        edRes,
        thumbRes,
        ytMetaRes,
        ytOAuthRes,
        monRes,
      ] = await Promise.all([
        fetchProjectDetail(apiBaseUrl, projectId),
        fetchProjectWorkflowsApi(apiBaseUrl, projectId).catch(() => null),
        fetchProjectScriptsApi(apiBaseUrl, projectId).catch(() => null),
        fetchProjectAudioAssetsApi(apiBaseUrl, projectId).catch(() => null),
        fetchTtsModelsApi(apiBaseUrl).catch(() => null),
        fetchVisualScenesApi(apiBaseUrl, projectId).catch(() => null),
        fetchVisualModelsApi(apiBaseUrl).catch(() => null),
        fetchEditorWorkspaceApi(apiBaseUrl, projectId).catch(() => null),
        fetchThumbnailWorkspaceApi(apiBaseUrl, projectId).catch(() => null),
        fetchYouTubeMetadataApi(apiBaseUrl, projectId).catch(() => null),
        fetchYouTubeOAuthStatusApi(apiBaseUrl).catch(() => null),
        fetchMonitoringResourcesApi(apiBaseUrl).catch(() => null),
      ]);

      setProjectDetail(detailRes.data);
      const wfList = wfRes?.data ?? [];
      setWorkflows(wfList);
      const latestWf = wfList[0] ?? null;
      setActiveWorkflow(latestWf);

      if (latestWf) {
        const evRes = await fetchWorkflowEventsApi(
          apiBaseUrl,
          latestWf.workflow_id,
          120
        ).catch(() => null);
        setWorkflowEvents(evRes?.data ?? []);
      } else {
        setWorkflowEvents([]);
      }

      setScripts(scriptsRes?.data.scripts ?? []);
      setAudioAssets(audioRes?.data ?? null);
      setTtsModels(ttsRes?.data ?? null);
      setVisualScenes(scenesRes?.data ?? null);
      setVisualDiscovery(visModRes?.data ?? null);
      setEditorWorkspace(edRes?.data ?? null);
      setThumbnailWorkspace(thumbRes?.data ?? null);
      setYoutubeMetadata(ytMetaRes?.data ?? null);
      setYoutubeOAuth(ytOAuthRes?.data ?? null);
      setResources(monRes?.data ?? null);
    } catch (error) {
      setErrorMessage(
        error instanceof BackendRequestError
          ? error.message
          : "Unable to load production workspace from backend."
      );
    } finally {
      setLoading(false);
    }
  }, [apiBaseUrl, projectId]);

  useEffect(() => {
    void loadWorkspace();
  }, [loadWorkspace]);

  if (loading && !projectDetail) {
    return (
      <Card glass>
        <CardContent className="py-16 text-center space-y-2">
          <RefreshCw
            className="h-6 w-6 animate-spin text-cyan-400 mx-auto"
            aria-hidden="true"
          />
          <p className="text-sm font-medium text-slate-200">
            Loading Mode Production Workspace...
          </p>
        </CardContent>
      </Card>
    );
  }

  if (!projectDetail) {
    return (
      <Card glass>
        <CardContent className="py-16 text-center space-y-4">
          <AlertTriangle
            className="h-8 w-8 text-amber-400 mx-auto"
            aria-hidden="true"
          />
          <h3 className="text-base font-semibold text-slate-100">
            Unable to load project workspace
          </h3>
          <p className="text-xs text-slate-400 max-w-md mx-auto">
            {errorMessage ?? "Verify FastAPI backend connectivity."}
          </p>
          <div className="flex items-center justify-center gap-3">
            <Link href="/projects">
              <Button variant="outline" size="sm">
                Back to Projects
              </Button>
            </Link>
            <Button size="sm" onClick={() => void loadWorkspace()}>
              Retry
            </Button>
          </div>
        </CardContent>
      </Card>
    );
  }

  const { project } = projectDetail;
  const lockedSpec = getProductionModeSpec(project.production_mode);
  const routeMismatch =
    Boolean(routeSlug) && routeSlug !== lockedSpec.routeSlug;

  // Never auto-switch mode if route mismatches locked mode
  if (routeMismatch) {
    return (
      <Card glass>
        <CardHeader>
          <CardTitle className="text-base flex items-center gap-2 text-amber-300">
            <ShieldAlert className="h-5 w-5" aria-hidden="true" />
            <span>Production Mode Lock Guard</span>
          </CardTitle>
          <CardDescription className="text-xs">
            This project is permanently locked to{" "}
            <strong className="text-slate-100">{lockedSpec.label}</strong> (
            <code>{project.production_mode}</code>). Cross-mode switching is
            prohibited to preserve assets and checkpoints.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-wrap items-center gap-3">
          <Link href={getModeWorkspaceHref(projectId, project.production_mode)}>
            <Button size="sm">
              Open Locked {lockedSpec.label} Workspace
            </Button>
          </Link>
          <Link href={`/projects/${encodeURIComponent(projectId)}`}>
            <Button variant="outline" size="sm">
              Back to Project Overview
            </Button>
          </Link>
        </CardContent>
      </Card>
    );
  }

  const handleLaunchWorkflow = async () => {
    setBusy(true);
    try {
      const approvalStages: string[] = [];
      if (gateScript) approvalStages.push("script");
      if (gateVoice) approvalStages.push("voice");
      if (gateVisual) approvalStages.push("visual");
      if (gateEditor) approvalStages.push("editor");

      const res = await startProjectWorkflowApi(apiBaseUrl, projectId, {
        template_key: "full_documentary_pipeline",
        name: `${project.project_name} · ${lockedSpec.label}`,
        approval_stages: approvalStages,
        auto_checkpoint_between_stages: true,
        stop_on_failure: true,
      });
      setLaunchOpen(false);
      setActiveWorkflow(res.data);
      pushToast(
        "Mode workflow started",
        `Launched ${lockedSpec.label} orchestration run with ${approvalStages.length} human approval gate(s).`,
        "success"
      );
      await loadWorkspace();
      setActiveTab("monitor");
    } catch (error) {
      pushToast(
        "Launch failed",
        error instanceof BackendRequestError ? error.message : "Request failed.",
        "error"
      );
    } finally {
      setBusy(false);
    }
  };

  const handleApproveGate = async (
    stageSpec: ModePipelineStageSpec,
    approval: WorkflowApproval | null,
    notes: string
  ) => {
    setBusy(true);
    try {
      if (approval) {
        const res = await decideWorkflowApprovalApi(
          apiBaseUrl,
          approval.approval_id,
          "approve",
          notes || `Approved ${stageSpec.title}`
        );
        setActiveWorkflow(res.data);
      } else if (stageSpec.backendStageType === "script" && scripts[0]) {
        await approveScriptApi(apiBaseUrl, projectId, scripts[0].script_id, {
          change_note: notes || "Approved in Mode Workspace",
        });
      } else if (stageSpec.backendStageType === "visual") {
        await approveVisualScenePlanApi(apiBaseUrl, projectId, {
          script_id: scripts[0]?.script_id ?? null,
          change_note: notes || "Approved in Mode Workspace",
        });
      }
      pushToast(
        "Gate approved",
        `Backend confirmed approval for "${stageSpec.title}".`,
        "success"
      );
      await loadWorkspace();
    } catch (error) {
      pushToast(
        "Approval failed",
        error instanceof BackendRequestError ? error.message : "Request failed.",
        "error"
      );
    } finally {
      setBusy(false);
    }
  };

  const handleRejectGate = async (
    stageSpec: ModePipelineStageSpec,
    approval: WorkflowApproval | null,
    notes: string
  ) => {
    if (!approval) return;
    setBusy(true);
    try {
      const res = await decideWorkflowApprovalApi(
        apiBaseUrl,
        approval.approval_id,
        "reject",
        notes || `Rejected at ${stageSpec.title}`
      );
      setActiveWorkflow(res.data);
      pushToast(
        "Stage rejected",
        `Recorded rejection for "${stageSpec.title}".`,
        "info"
      );
      await loadWorkspace();
    } catch (error) {
      pushToast(
        "Reject failed",
        error instanceof BackendRequestError ? error.message : "Request failed.",
        "error"
      );
    } finally {
      setBusy(false);
    }
  };

  const handleRequestRevisionGate = async (
    stageSpec: ModePipelineStageSpec,
    approval: WorkflowApproval | null,
    notes: string
  ) => {
    if (!approval) return;
    setBusy(true);
    try {
      const res = await decideWorkflowApprovalApi(
        apiBaseUrl,
        approval.approval_id,
        "revision",
        notes || `Revision requested at ${stageSpec.title}`
      );
      setActiveWorkflow(res.data);
      pushToast(
        "Revision requested",
        `Paused at "${stageSpec.title}" for operator edits.`,
        "info"
      );
      await loadWorkspace();
    } catch (error) {
      pushToast(
        "Revision request failed",
        error instanceof BackendRequestError ? error.message : "Request failed.",
        "error"
      );
    } finally {
      setBusy(false);
    }
  };

  const tabs: Array<{
    id: WorkspaceTab;
    label: string;
    icon: typeof Layers;
  }> = [
    { id: "pipeline", label: "Pipeline Flow", icon: Workflow },
    {
      id: "mode_studio",
      label: `${lockedSpec.label} Studio`,
      icon: Sparkles,
    },
    { id: "scenes", label: "Scene Manager", icon: Layers },
    { id: "models", label: "Model & GPU Inspector", icon: Cpu },
    { id: "monitor", label: "Live Monitor", icon: Activity },
    { id: "review", label: "Review & Delivery", icon: FileCheck2 },
  ];

  return (
    <div className="space-y-6">
      {/* Mode Workspace Header Banner */}
      <div className="rounded-lg border border-border bg-[#0C101A] p-5 space-y-4">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
          <div className="space-y-2 min-w-0">
            <div className="flex flex-wrap items-center gap-3 text-xs">
              <Link
                href={`/projects/${encodeURIComponent(projectId)}`}
                className="inline-flex items-center gap-1.5 text-slate-400 hover:text-cyan-300 transition-colors"
              >
                <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Project Overview</span>
              </Link>
              <span aria-hidden="true" className="text-slate-600">
                /
              </span>
              <span
                className={`inline-flex items-center gap-1.5 font-semibold ${lockedSpec.accentTextClass}`}
              >
                <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                <span>
                  {lockedSpec.label} ({lockedSpec.code} · Permanently Locked)
                </span>
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-3">
              <h2 className="text-xl font-semibold tracking-tight text-slate-100">
                {project.project_name}
              </h2>
              <StatusIndicator
                tone={
                  activeWorkflow?.status === "COMPLETED" ||
                  project.project_status === "completed"
                    ? "nominal"
                    : activeWorkflow?.status === "WAITING_FOR_APPROVAL"
                      ? "warning"
                      : activeWorkflow?.status === "FAILED"
                        ? "error"
                        : "neutral"
                }
                label={
                  activeWorkflow
                    ? `Workflow: ${activeWorkflow.status}`
                    : `Project: ${project.project_status}`
                }
              />
            </div>

            <p className="text-xs text-slate-400 max-w-3xl">
              {lockedSpec.tagline} ·{" "}
              <span className="font-mono text-slate-300">
                {project.resolution} · {project.aspect_ratio} ·{" "}
                {project.duration}m
              </span>
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => void loadWorkspace()}
              className="whitespace-nowrap shrink-0"
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Sync State</span>
            </Button>

            <Button
              type="button"
              size="sm"
              disabled={busy}
              onClick={() => setLaunchOpen(true)}
              className="whitespace-nowrap shrink-0"
            >
              <Play className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Launch Mode Workflow</span>
            </Button>
          </div>
        </div>

        {/* Navigation Tabs */}
        <div
          role="tablist"
          aria-label="Production workspace views"
          className="flex flex-wrap items-center gap-2 border-t border-border pt-3"
        >
          {tabs.map((tab) => {
            const Icon = tab.icon;
            const active = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => setActiveTab(tab.id)}
                className={`inline-flex items-center gap-2 rounded-md border px-3 py-1.5 text-xs font-medium transition-colors cursor-pointer whitespace-nowrap shrink-0 ${
                  active
                    ? "border-cyan-400/50 bg-cyan-500/10 text-cyan-200"
                    : "border-transparent bg-transparent text-slate-400 hover:bg-white/5 hover:text-slate-200"
                }`}
              >
                <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{tab.label}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Mode Guardrails Strip */}
      <div className="rounded-md border border-border bg-[#0A0E17] px-4 py-2.5 text-xs text-slate-300 flex flex-wrap items-center justify-between gap-2">
        <span>
          <strong className={lockedSpec.accentTextClass}>
            Mode Rules:
          </strong>{" "}
          {lockedSpec.guardrailRules.join(" · ")}
        </span>
        {workflows.length > 0 && (
          <span className="font-mono text-[11px] text-slate-400 tabular-nums whitespace-nowrap">
            {workflows.length} workflow run(s)
          </span>
        )}
      </div>

      {/* Tab Content */}
      {activeTab === "pipeline" && (
        <VisualPipelineGraph
          projectId={projectId}
          spec={lockedSpec}
          projectDetail={projectDetail}
          activeWorkflow={activeWorkflow}
          scripts={scripts}
          audioAssets={audioAssets}
          visualScenes={visualScenes}
          editorWorkspace={editorWorkspace}
          thumbnailWorkspace={thumbnailWorkspace}
          resources={resources}
          busy={busy}
          onApproveGate={handleApproveGate}
          onRejectGate={handleRejectGate}
          onRequestRevisionGate={handleRequestRevisionGate}
          onRetryWorkflowStage={async (stageId) => {
            if (!activeWorkflow) return;
            setBusy(true);
            try {
              const res = await retryWorkflowStageApi(
                apiBaseUrl,
                activeWorkflow.workflow_id,
                stageId
              );
              setActiveWorkflow(res.data);
              await loadWorkspace();
            } finally {
              setBusy(false);
            }
          }}
          onPauseWorkflow={async () => {
            if (!activeWorkflow) return;
            setBusy(true);
            try {
              const res = await pauseWorkflowApi(
                apiBaseUrl,
                activeWorkflow.workflow_id
              );
              setActiveWorkflow(res.data);
              await loadWorkspace();
            } finally {
              setBusy(false);
            }
          }}
          onResumeWorkflow={async () => {
            if (!activeWorkflow) return;
            setBusy(true);
            try {
              const res = await resumeWorkflowApi(
                apiBaseUrl,
                activeWorkflow.workflow_id
              );
              setActiveWorkflow(res.data);
              await loadWorkspace();
            } finally {
              setBusy(false);
            }
          }}
          onNavigateTab={(next) => setActiveTab(next as WorkspaceTab)}
        />
      )}

      {activeTab === "mode_studio" && (
        <ModeWorkspaceModules
          apiBaseUrl={apiBaseUrl}
          projectId={projectId}
          spec={lockedSpec}
          projectDetail={projectDetail}
          scenesData={visualScenes}
          visualModels={visualDiscovery?.models ?? []}
          ttsModels={ttsModels}
          audioAssets={audioAssets}
          editorWorkspace={editorWorkspace}
          onRefresh={loadWorkspace}
          onNavigateTab={(next) => setActiveTab(next as WorkspaceTab)}
          pushToast={pushToast}
        />
      )}

      {activeTab === "scenes" && (
        <SceneManagerPanel
          apiBaseUrl={apiBaseUrl}
          projectId={projectId}
          spec={lockedSpec}
          scenesData={visualScenes}
          primaryScript={scripts[0] ?? null}
          audioAssets={audioAssets?.assets ?? []}
          visualModels={visualDiscovery?.models ?? []}
          cameraPresets={visualDiscovery?.camera_movement_presets ?? []}
          onRefresh={loadWorkspace}
          pushToast={pushToast}
        />
      )}

      {activeTab === "models" && (
        <ModelInspectionPanel
          apiBaseUrl={apiBaseUrl}
          projectId={projectId}
          scenes={visualScenes?.scenes ?? []}
          visualModels={visualDiscovery?.models ?? []}
          runtimeStatus={backend.runtimeStatus}
        />
      )}

      {activeTab === "monitor" && (
        <LiveProductionMonitor
          apiBaseUrl={apiBaseUrl}
          activeWorkflow={activeWorkflow}
          events={workflowEvents}
          resources={resources}
          busy={busy}
          onRefresh={loadWorkspace}
          onPause={async () => {
            if (!activeWorkflow) return;
            setBusy(true);
            try {
              const res = await pauseWorkflowApi(
                apiBaseUrl,
                activeWorkflow.workflow_id
              );
              setActiveWorkflow(res.data);
              await loadWorkspace();
            } finally {
              setBusy(false);
            }
          }}
          onResume={async () => {
            if (!activeWorkflow) return;
            setBusy(true);
            try {
              const res = await resumeWorkflowApi(
                apiBaseUrl,
                activeWorkflow.workflow_id
              );
              setActiveWorkflow(res.data);
              await loadWorkspace();
            } finally {
              setBusy(false);
            }
          }}
          onCancel={async () => {
            if (!activeWorkflow) return;
            setBusy(true);
            try {
              const res = await cancelWorkflowApi(
                apiBaseUrl,
                activeWorkflow.workflow_id
              );
              setActiveWorkflow(res.data);
              await loadWorkspace();
            } finally {
              setBusy(false);
            }
          }}
          onRetry={async () => {
            if (!activeWorkflow) return;
            setBusy(true);
            try {
              const res = await retryWorkflowApi(
                apiBaseUrl,
                activeWorkflow.workflow_id
              );
              setActiveWorkflow(res.data);
              await loadWorkspace();
            } finally {
              setBusy(false);
            }
          }}
          onStreamUpdate={(updated) => setActiveWorkflow(updated)}
        />
      )}

      {activeTab === "review" && (
        <FinalReviewDeliveryPanel
          apiBaseUrl={apiBaseUrl}
          projectId={projectId}
          editorWorkspace={editorWorkspace}
          thumbnailWorkspace={thumbnailWorkspace}
          youtubeMetadata={youtubeMetadata}
          youtubeOAuth={youtubeOAuth}
          activeWorkflow={activeWorkflow}
          onRefresh={loadWorkspace}
          pushToast={pushToast}
        />
      )}

      {/* Workflow Launcher Modal */}
      <Dialog
        open={launchOpen}
        onOpenChange={setLaunchOpen}
        title={`Launch ${lockedSpec.label} Production Run`}
        description="Configure mandatory human approval gates before starting backend orchestration. Checkpoints save automatically between stages."
        footer={
          <>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setLaunchOpen(false)}
            >
              Cancel
            </Button>
            <Button
              type="button"
              size="sm"
              disabled={busy}
              onClick={() => void handleLaunchWorkflow()}
            >
              <Play className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{busy ? "Launching..." : "Start Orchestrated Run"}</span>
            </Button>
          </>
        }
      >
        <div className="space-y-3 text-xs">
          <p className="text-slate-300">
            Select which stages require explicit human approval before
            advancing:
          </p>
          <label className="flex items-center gap-2.5 text-slate-200 cursor-pointer">
            <input
              type="checkbox"
              checked={gateScript}
              onChange={(e) => setGateScript(e.target.checked)}
            />
            <span>Pause for Script Approval</span>
          </label>
          <label className="flex items-center gap-2.5 text-slate-200 cursor-pointer">
            <input
              type="checkbox"
              checked={gateVoice}
              onChange={(e) => setGateVoice(e.target.checked)}
            />
            <span>Pause for Voice Audio Approval</span>
          </label>
          <label className="flex items-center gap-2.5 text-slate-200 cursor-pointer">
            <input
              type="checkbox"
              checked={gateVisual}
              onChange={(e) => setGateVisual(e.target.checked)}
            />
            <span>Pause for Visual Scene & Clip Approval</span>
          </label>
          <label className="flex items-center gap-2.5 text-slate-200 cursor-pointer">
            <input
              type="checkbox"
              checked={gateEditor}
              onChange={(e) => setGateEditor(e.target.checked)}
            />
            <span>Pause for Final Render Review</span>
          </label>
        </div>
      </Dialog>
    </div>
  );
}
