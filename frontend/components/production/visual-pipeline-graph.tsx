"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  ChevronRight,
  Clock,
  Cpu,
  Edit3,
  ExternalLink,
  Layers,
  Lock,
  Pause,
  Play,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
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
import { Textarea } from "@/components/ui/textarea";
import type {
  ModePipelineStageSpec,
  ProductionModeSpec,
} from "@/lib/production-modes";
import { formatTimestamp } from "@/lib/formatters";
import type {
  AudioAssetsListResponse,
  EditorWorkspace,
  MonitoringResources,
  ProjectDetailResponse,
  ScriptDetail,
  ThumbnailWorkspace,
  VisualScenesListResponse,
  WorkflowApproval,
  WorkflowExecution,
  WorkflowStageExecution,
} from "@/types/api";

export type ResolvedStageState =
  | "completed"
  | "active"
  | "approval_required"
  | "failed"
  | "pending"
  | "locked"
  | "not_supported";

interface ResolvedStageInfo {
  spec: ModePipelineStageSpec;
  state: ResolvedStageState;
  progressPercent: number;
  workflowStage: WorkflowStageExecution | null;
  pendingApproval: WorkflowApproval | null;
  inputDataSummary: string;
  outputDataSummary: string;
  aiModelUsed: string;
  modelType: string;
  hardwareUsed: string;
  durationDisplay: string;
  costSummary: string;
  approvalStatus: string;
  retryCount: number;
  errorMessage: string | null;
}

interface VisualPipelineGraphProps {
  projectId: string;
  spec: ProductionModeSpec;
  projectDetail: ProjectDetailResponse;
  activeWorkflow: WorkflowExecution | null;
  scripts: ScriptDetail[];
  audioAssets: AudioAssetsListResponse | null;
  visualScenes: VisualScenesListResponse | null;
  editorWorkspace: EditorWorkspace | null;
  thumbnailWorkspace: ThumbnailWorkspace | null;
  resources: MonitoringResources | null;
  busy: boolean;
  onApproveGate: (
    specStage: ModePipelineStageSpec,
    approval: WorkflowApproval | null,
    notes: string
  ) => Promise<void>;
  onRejectGate: (
    specStage: ModePipelineStageSpec,
    approval: WorkflowApproval | null,
    notes: string
  ) => Promise<void>;
  onRequestRevisionGate: (
    specStage: ModePipelineStageSpec,
    approval: WorkflowApproval | null,
    notes: string
  ) => Promise<void>;
  onRetryWorkflowStage: (stageId: string) => Promise<void>;
  onPauseWorkflow: () => Promise<void>;
  onResumeWorkflow: () => Promise<void>;
  onNavigateTab: (tab: string) => void;
}

function getStageRouteHref(
  projectId: string,
  backendStageType: ModePipelineStageSpec["backendStageType"]
): string | null {
  const encoded = encodeURIComponent(projectId);
  switch (backendStageType) {
    case "script":
      return `/projects/${encoded}/script`;
    case "voice":
      return `/projects/${encoded}/voice`;
    case "visual":
      return `/projects/${encoded}/visual`;
    case "editor":
      return `/projects/${encoded}/editor`;
    case "thumbnail":
      return `/projects/${encoded}/thumbnail`;
    case "youtube_metadata":
    case "youtube_publish":
      return `/projects/${encoded}/youtube`;
    default:
      return null;
  }
}

function computeDurationLabel(
  startedAt: string | null | undefined,
  completedAt: string | null | undefined
): string {
  if (!startedAt) return "Not reported";
  const startMs = Date.parse(startedAt);
  if (Number.isNaN(startMs)) return "Not reported";
  const endMs = completedAt ? Date.parse(completedAt) : Date.now();
  if (Number.isNaN(endMs) || endMs < startMs) return "Not reported";
  const seconds = Math.round((endMs - startMs) / 1000);
  if (seconds < 60) return `${seconds}s`;
  const mins = Math.floor(seconds / 60);
  const rem = seconds % 60;
  return `${mins}m ${rem}s`;
}

function getStateDisplay(state: ResolvedStageState): {
  label: string;
  borderClass: string;
  textClass: string;
  bgClass: string;
} {
  switch (state) {
    case "completed":
      return {
        label: "Completed",
        borderClass: "border-emerald-500/45",
        textClass: "text-emerald-300",
        bgClass: "bg-emerald-500/10",
      };
    case "active":
      return {
        label: "Active",
        borderClass: "border-cyan-400/60",
        textClass: "text-cyan-300",
        bgClass: "bg-cyan-500/10",
      };
    case "approval_required":
      return {
        label: "Approval Required",
        borderClass: "border-amber-400/60",
        textClass: "text-amber-300",
        bgClass: "bg-amber-500/10",
      };
    case "failed":
      return {
        label: "Failed",
        borderClass: "border-red-500/60",
        textClass: "text-red-300",
        bgClass: "bg-red-500/10",
      };
    case "locked":
      return {
        label: "Locked (Upstream)",
        borderClass: "border-slate-700/80",
        textClass: "text-slate-500",
        bgClass: "bg-slate-900/60",
      };
    case "not_supported":
      return {
        label: "Not Yet Supported",
        borderClass: "border-slate-700/60 border-dashed",
        textClass: "text-slate-400",
        bgClass: "bg-[#0A0E17]",
      };
    default:
      return {
        label: "Pending",
        borderClass: "border-slate-700",
        textClass: "text-slate-300",
        bgClass: "bg-[#0D121E]",
      };
  }
}

export function VisualPipelineGraph({
  projectId,
  spec,
  projectDetail,
  activeWorkflow,
  scripts,
  audioAssets,
  visualScenes,
  editorWorkspace,
  thumbnailWorkspace,
  resources,
  busy,
  onApproveGate,
  onRejectGate,
  onRequestRevisionGate,
  onRetryWorkflowStage,
  onPauseWorkflow,
  onResumeWorkflow,
  onNavigateTab,
}: VisualPipelineGraphProps) {
  const [selectedStageKey, setSelectedStageKey] = useState<string>(
    spec.stages[0]?.key ?? "project_config"
  );
  const [gateNotes, setGateNotes] = useState("");
  const [pauseBetweenStages, setPauseBetweenStages] = useState(
    Boolean(activeWorkflow?.pause_requested)
  );

  const primaryScript = scripts[0] ?? null;

  const resolvedStages = useMemo<ResolvedStageInfo[]>(() => {
    const stateMap = new Map<string, ResolvedStageState>();
    const wfStageMap = new Map<string, WorkflowStageExecution>();
    for (const wfStage of activeWorkflow?.stages ?? []) {
      wfStageMap.set(wfStage.stage_type, wfStage);
    }
    const approvalMap = new Map<string, WorkflowApproval>();
    for (const appr of activeWorkflow?.approvals ?? []) {
      if (appr.status.toLowerCase() === "pending") {
        approvalMap.set(appr.stage_type, appr);
      }
    }
    const projectStageMap = new Map(
      projectDetail.stages.map((s) => [s.stage_name.toLowerCase(), s])
    );

    const activeGpuName =
      typeof resources?.devices?.[0]?.name === "string"
        ? String(resources.devices[0].name)
        : resources?.runtime_connected
          ? resources.runtime_type || "Connected Worker"
          : "Not reported";

    return spec.stages.map((stageSpec) => {
      const wfStage =
        stageSpec.backendStageType && stageSpec.backendStageType !== "project_config"
          ? wfStageMap.get(stageSpec.backendStageType) ?? null
          : null;
      const pendingApproval =
        stageSpec.backendStageType && stageSpec.backendStageType !== "project_config"
          ? approvalMap.get(stageSpec.backendStageType) ?? null
          : null;

      let state: ResolvedStageState = "pending";
      let progressPercent = 0;

      if (!stageSpec.backendSupported) {
        state = "not_supported";
        progressPercent = 0;
      } else if (stageSpec.backendStageType === "project_config") {
        state = "completed";
        progressPercent = 100;
      } else if (wfStage) {
        if (wfStage.status === "COMPLETED") {
          state = "completed";
          progressPercent = 100;
        } else if (wfStage.status === "WAITING_FOR_APPROVAL" || pendingApproval) {
          state = "approval_required";
          progressPercent = wfStage.progress_percent;
        } else if (wfStage.status === "RUNNING" || wfStage.status === "QUEUED" || wfStage.status === "RETRYING") {
          state = "active";
          progressPercent = wfStage.progress_percent;
        } else if (wfStage.status === "FAILED") {
          state = "failed";
          progressPercent = wfStage.progress_percent;
        } else {
          state = "pending";
          progressPercent = wfStage.progress_percent;
        }
      } else {
        // Derive accurately from domain state when no workflow DAG run is active
        if (stageSpec.key === "script_generation") {
          state = primaryScript ? "completed" : "pending";
          progressPercent = primaryScript ? 100 : 0;
        } else if (stageSpec.key === "script_approval") {
          state = primaryScript?.is_approved
            ? "completed"
            : primaryScript
              ? "approval_required"
              : "locked";
          progressPercent = primaryScript?.is_approved ? 100 : 0;
        } else if (
          stageSpec.key === "scene_image_generation" ||
          stageSpec.key === "ai_scene_image_generation" ||
          stageSpec.key === "scene_breakdown" ||
          stageSpec.key === "ai_character_scene_generation"
        ) {
          const total = visualScenes?.total_scenes ?? 0;
          const withRef =
            visualScenes?.scenes.filter((s) => Boolean(s.active_reference_asset_id))
              .length ?? 0;
          if (total > 0 && stageSpec.key === "scene_breakdown") {
            state = "completed";
            progressPercent = 100;
          } else if (total > 0 && withRef === total) {
            state = "completed";
            progressPercent = 100;
          } else if (withRef > 0) {
            state = "active";
            progressPercent = Math.round((withRef / Math.max(total, 1)) * 100);
          } else {
            state = primaryScript?.is_approved ? "pending" : "locked";
          }
        } else if (
          stageSpec.key === "scene_image_approval" ||
          stageSpec.key === "ai_scene_approval" ||
          stageSpec.key === "footage_approval" ||
          stageSpec.key === "stock_broll_approval"
        ) {
          if (visualScenes?.plan_approved) {
            state = "completed";
            progressPercent = 100;
          } else if ((visualScenes?.total_scenes ?? 0) > 0) {
            state = "approval_required";
          } else {
            state = "locked";
          }
        } else if (
          stageSpec.key === "ltx_i2v_generation" ||
          stageSpec.key === "hero_scene_ai_animation" ||
          stageSpec.key === "optional_ai_character_animation"
        ) {
          const total = visualScenes?.total_scenes ?? 0;
          const withVideo =
            visualScenes?.scenes.filter((s) => Boolean(s.active_video_asset_id))
              .length ?? 0;
          if (total > 0 && withVideo === total) {
            state = "completed";
            progressPercent = 100;
          } else if (withVideo > 0) {
            state = "completed";
            progressPercent = Math.round((withVideo / Math.max(total, 1)) * 100);
          } else if (visualScenes?.failed_scenes) {
            state = "failed";
          } else {
            state = visualScenes?.plan_approved ? "pending" : "locked";
          }
        } else if (stageSpec.key === "voice_generation") {
          const hasAudio = (audioAssets?.assets.length ?? 0) > 0;
          state = hasAudio ? "completed" : primaryScript ? "pending" : "locked";
          progressPercent = hasAudio ? 100 : 0;
        } else if (stageSpec.key === "voice_approval") {
          const hasAudio = (audioAssets?.assets.length ?? 0) > 0;
          state = hasAudio ? "approval_required" : "locked";
        } else if (
          stageSpec.backendStageType === "editor" &&
          stageSpec.key !== "final_render" &&
          stageSpec.key !== "final_review"
        ) {
          const hasTimeline = Boolean(editorWorkspace?.timeline);
          state = hasTimeline ? "completed" : "pending";
          progressPercent = hasTimeline ? 100 : 0;
        } else if (
          stageSpec.key === "thumbnail" ||
          stageSpec.key === "thumbnail_generation"
        ) {
          const approvedThumb = Boolean(thumbnailWorkspace?.approved_thumbnail_id);
          const hasDesign = (thumbnailWorkspace?.designs.length ?? 0) > 0;
          state = approvedThumb ? "completed" : hasDesign ? "active" : "pending";
          progressPercent = approvedThumb ? 100 : hasDesign ? 60 : 0;
        } else if (stageSpec.key === "final_render") {
          const hasRender = (editorWorkspace?.render_assets.length ?? 0) > 0;
          state = hasRender ? "completed" : editorWorkspace?.timeline ? "pending" : "locked";
          progressPercent = hasRender ? 100 : 0;
        } else if (stageSpec.key === "final_review") {
          const hasRender = (editorWorkspace?.render_assets.length ?? 0) > 0;
          const approvedChk = projectDetail.checkpoints.some((c) =>
            c.checkpoint_name.toLowerCase().includes("final-video-approved")
          );
          state = approvedChk ? "completed" : hasRender ? "approval_required" : "locked";
          progressPercent = approvedChk ? 100 : 0;
        } else if (stageSpec.key === "delivery") {
          const ytStage = projectStageMap.get("youtube_publish");
          state = ytStage?.stage_status === "completed" ? "completed" : "pending";
          progressPercent = ytStage?.progress ?? 0;
        }
      }

      // Check upstream dependency lock for supported pending stages
      if (state === "pending" && stageSpec.dependsOn.length > 0) {
        const upstreamIncomplete = stageSpec.dependsOn.some((depKey) => {
          const depState = stateMap.get(depKey);
          return (
            depState &&
            depState !== "completed" &&
            depState !== "not_supported"
          );
        });
        if (upstreamIncomplete && !wfStage) {
          state = "locked";
        }
      }

      stateMap.set(stageSpec.key, state);

      // Build truthful input/output/model summaries without fabricating metrics
      let inputDataSummary = "Not reported";
      let outputDataSummary = "Not reported";
      let aiModelUsed = "Not reported";
      const modelType = stageSpec.modelCategoryHint;
      const hardwareUsed = stageSpec.requiresGpu ? activeGpuName : "CPU / Control Plane";
      let approvalStatus = stageSpec.requiresApproval ? "Pending Human Review" : "Not required";

      if (stageSpec.key === "project_config") {
        inputDataSummary = `${projectDetail.project.project_name} (${projectDetail.project.resolution}, ${projectDetail.project.aspect_ratio})`;
        outputDataSummary = `Locked mode: ${spec.label}`;
        approvalStatus = "Locked";
      } else if (stageSpec.backendStageType === "script") {
        inputDataSummary = `Topic brief (${projectDetail.project.duration} min target)`;
        outputDataSummary = primaryScript
          ? `${primaryScript.total_word_count} words · ${primaryScript.sections.length} sections (v${primaryScript.current_version})`
          : "No script generated yet";
        aiModelUsed =
          typeof primaryScript?.model_info?.model_id === "string"
            ? primaryScript.model_info.model_id
            : "Not reported";
        approvalStatus = primaryScript?.is_approved
          ? `Approved (v${primaryScript.approved_version ?? primaryScript.current_version})`
          : stageSpec.requiresApproval
            ? "Awaiting Approval"
            : "Not required";
      } else if (stageSpec.backendStageType === "voice") {
        inputDataSummary = primaryScript
          ? `Script "${primaryScript.title}" (${primaryScript.sections.length} sections)`
          : "Approved script required";
        const assetCount = audioAssets?.assets.length ?? 0;
        const latestJob = audioAssets?.jobs[0];
        outputDataSummary =
          assetCount > 0 ? `${assetCount} audio asset(s) saved` : "No audio rendered yet";
        aiModelUsed = latestJob?.model_id ?? audioAssets?.assets[0]?.model_id ?? "Not reported";
      } else if (stageSpec.backendStageType === "visual") {
        const scenes = visualScenes?.scenes ?? [];
        inputDataSummary = primaryScript
          ? `${primaryScript.sections.length} script sections`
          : "Approved script required";
        const refCount = scenes.filter((s) => Boolean(s.active_reference_asset_id)).length;
        const vidCount = scenes.filter((s) => Boolean(s.active_video_asset_id)).length;
        outputDataSummary =
          scenes.length > 0
            ? `${scenes.length} scenes · ${refCount} ref images · ${vidCount} video clips`
            : "No scene plan created yet";
        const usedModel = scenes.find((s) => s.selected_model_id)?.selected_model_id;
        aiModelUsed = usedModel ?? "Not reported";
        if (stageSpec.requiresApproval) {
          approvalStatus = visualScenes?.plan_approved
            ? "Scene Plan Approved"
            : scenes.length > 0
              ? "Awaiting Scene Plan Approval"
              : "Locked";
        }
      } else if (stageSpec.backendStageType === "editor") {
        inputDataSummary = `${visualScenes?.completed_scenes ?? 0} completed scene(s) + ${audioAssets?.assets.length ?? 0} audio track(s)`;
        const renderCount = editorWorkspace?.render_assets.length ?? 0;
        const latestRender = editorWorkspace?.render_assets[0];
        outputDataSummary =
          latestRender
            ? `MP4 ${latestRender.width}x${latestRender.height} (${latestRender.fps}fps) · ${renderCount} export(s)`
            : editorWorkspace?.timeline
              ? `Timeline v${editorWorkspace.timeline.current_version} (${editorWorkspace.timeline.tracks.length} tracks)`
              : "Timeline not built yet";
        aiModelUsed = "FFmpeg Deterministic Compositor";
      } else if (stageSpec.backendStageType === "thumbnail") {
        inputDataSummary = editorWorkspace?.render_assets[0]
          ? "Rendered master video keyframes"
          : "Project visual context";
        outputDataSummary = thumbnailWorkspace?.designs.length
          ? `${thumbnailWorkspace.designs.length} concept(s) · Approved: ${thumbnailWorkspace.approved_thumbnail_id ? "Yes" : "No"}`
          : "No thumbnails generated";
      } else if (stageSpec.backendStageType === "youtube_publish") {
        inputDataSummary = editorWorkspace?.render_assets[0]
          ? "Verified Master MP4 + Approved Thumbnail"
          : "Pending Master MP4";
        outputDataSummary = "Requires explicit manual publish confirmation";
      }

      if (pendingApproval) {
        approvalStatus = "Pending Operator Decision";
      }

      if (!stageSpec.backendSupported) {
        approvalStatus = stageSpec.requiresApproval
          ? "Planned Human Gate (Not yet supported)"
          : "Not applicable (Planned stage)";
      }

      return {
        spec: stageSpec,
        state,
        progressPercent,
        workflowStage: wfStage,
        pendingApproval,
        inputDataSummary:
          wfStage && Object.keys(wfStage.stage_config || {}).length > 0
            ? `${inputDataSummary}`
            : inputDataSummary,
        outputDataSummary:
          wfStage && Object.keys(wfStage.output_summary || {}).length > 0
            ? JSON.stringify(wfStage.output_summary)
            : outputDataSummary,
        aiModelUsed,
        modelType,
        hardwareUsed,
        durationDisplay: computeDurationLabel(
          wfStage?.started_at,
          wfStage?.completed_at
        ),
        costSummary: wfStage?.estimated_vram_mb
          ? `Est. ${wfStage.estimated_vram_mb} MB VRAM`
          : "Not reported",
        approvalStatus,
        retryCount: wfStage?.retry_count ?? 0,
        errorMessage: wfStage?.error_message ?? null,
      };
    });
  }, [
    activeWorkflow,
    audioAssets,
    editorWorkspace,
    primaryScript,
    projectDetail.checkpoints,
    projectDetail.project.aspect_ratio,
    projectDetail.project.project_name,
    projectDetail.project.duration,
    projectDetail.project.resolution,
    projectDetail.stages,
    resources,
    spec.label,
    spec.stages,
    thumbnailWorkspace,
    visualScenes,
  ]);

  const selectedStage =
    resolvedStages.find((item) => item.spec.key === selectedStageKey) ??
    resolvedStages[0];

  const completedCount = resolvedStages.filter(
    (s) => s.state === "completed"
  ).length;
  const supportedCount = resolvedStages.filter(
    (s) => s.spec.backendSupported
  ).length;
  const approvalWaitingCount = resolvedStages.filter(
    (s) => s.state === "approval_required"
  ).length;

  const stageHref = selectedStage
    ? getStageRouteHref(projectId, selectedStage.spec.backendStageType)
    : null;

  return (
    <div className="space-y-6">
      {/* Pipeline Summary & Human Pause Toggle */}
      <Card glass>
        <CardHeader className="pb-3">
          <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
            <div>
              <CardTitle className="text-base flex items-center gap-2">
                <Layers className="h-4 w-4 text-cyan-400" aria-hidden="true" />
                <span>
                  {spec.label} · {spec.stages.length}-Stage Visual Workflow Graph
                </span>
              </CardTitle>
              <CardDescription className="text-xs mt-1">
                Click any node below to inspect live backend inputs, outputs, AI
                model provenance, and human approval gates.
              </CardDescription>
            </div>

            <div className="flex flex-wrap items-center gap-3 shrink-0">
              <div className="flex items-center gap-4 text-xs font-mono tabular-nums text-slate-300">
                <span>
                  {completedCount}/{spec.stages.length} complete
                </span>
                <span aria-hidden="true">·</span>
                <span>{supportedCount} live backend stages</span>
                <span aria-hidden="true">·</span>
                <span
                  className={
                    approvalWaitingCount > 0
                      ? "text-amber-300"
                      : "text-slate-400"
                  }
                >
                  {approvalWaitingCount} gate(s) awaiting review
                </span>
              </div>

              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={busy || !activeWorkflow}
                onClick={async () => {
                  if (!activeWorkflow) return;
                  if (
                    activeWorkflow.status === "PAUSED" ||
                    pauseBetweenStages
                  ) {
                    setPauseBetweenStages(false);
                    await onResumeWorkflow();
                  } else {
                    setPauseBetweenStages(true);
                    await onPauseWorkflow();
                  }
                }}
                className="whitespace-nowrap shrink-0"
              >
                {activeWorkflow?.status === "PAUSED" || pauseBetweenStages ? (
                  <>
                    <Play className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Resume Execution</span>
                  </>
                ) : (
                  <>
                    <Pause className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Pause Between Stages</span>
                  </>
                )}
              </Button>
            </div>
          </div>
        </CardHeader>

        <CardContent>
          {/* Connected Node Matrix (Left-to-right flow in 4-per-row waves on xl) */}
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-4">
            {resolvedStages.map((item, idx) => {
              const display = getStateDisplay(item.state);
              const isSelected = selectedStage?.spec.key === item.spec.key;
              const isLast = idx === resolvedStages.length - 1;

              return (
                <div key={item.spec.key} className="relative flex items-stretch gap-1.5">
                  <button
                    type="button"
                    onClick={() => setSelectedStageKey(item.spec.key)}
                    className={`w-full rounded-lg border p-3.5 text-left transition-colors cursor-pointer flex flex-col justify-between gap-2 ${
                      display.bgClass
                    } ${display.borderClass} ${
                      isSelected
                        ? "ring-2 ring-cyan-400/70 bg-[#12192B]"
                        : "hover:border-slate-500"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex items-center gap-2 min-w-0">
                        <span className="font-mono text-[11px] font-semibold text-slate-400 tabular-nums shrink-0">
                          {String(item.spec.stageNumber).padStart(2, "0")}
                        </span>
                        <span className="text-xs font-semibold text-slate-100 leading-snug truncate">
                          {item.spec.title}
                        </span>
                      </div>

                      {item.state === "completed" && (
                        <CheckCircle2
                          className="h-3.5 w-3.5 text-emerald-400 shrink-0 mt-0.5"
                          aria-hidden="true"
                        />
                      )}
                      {item.state === "active" && (
                        <RefreshCw
                          className="h-3.5 w-3.5 text-cyan-400 animate-spin shrink-0 mt-0.5"
                          aria-hidden="true"
                        />
                      )}
                      {item.state === "approval_required" && (
                        <ShieldAlert
                          className="h-3.5 w-3.5 text-amber-400 shrink-0 mt-0.5"
                          aria-hidden="true"
                        />
                      )}
                      {item.state === "failed" && (
                        <XCircle
                          className="h-3.5 w-3.5 text-red-400 shrink-0 mt-0.5"
                          aria-hidden="true"
                        />
                      )}
                      {item.state === "locked" && (
                        <Lock
                          className="h-3.5 w-3.5 text-slate-500 shrink-0 mt-0.5"
                          aria-hidden="true"
                        />
                      )}
                      {item.state === "not_supported" && (
                        <Clock
                          className="h-3.5 w-3.5 text-slate-500 shrink-0 mt-0.5"
                          aria-hidden="true"
                        />
                      )}
                    </div>

                    <div className="flex items-center justify-between gap-2 text-[11px]">
                      <span className={`${display.textClass} font-medium truncate`}>
                        {display.label}
                      </span>
                      <span className="font-mono text-slate-400 tabular-nums shrink-0">
                        {item.spec.backendSupported
                          ? `${item.progressPercent}%`
                          : "Planned"}
                      </span>
                    </div>

                    <div className="flex items-center justify-between gap-2 text-[10px] text-slate-500 border-t border-white/5 pt-1.5">
                      <span className="truncate">{item.spec.modelCategoryHint}</span>
                      {item.spec.requiresApproval && (
                        <span className="text-amber-300/90 font-medium whitespace-nowrap shrink-0">
                          Human Gate
                        </span>
                      )}
                    </div>
                  </button>

                  {!isLast && (
                    <div
                      className="hidden xl:flex items-center justify-center text-slate-600 shrink-0"
                      aria-hidden="true"
                    >
                      <ChevronRight className="h-3.5 w-3.5" />
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </CardContent>
      </Card>

      {/* Stage Inspection Side/Detail Panel */}
      {selectedStage && (
        <Card glass>
          <CardHeader>
            <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-2.5 text-xs font-mono text-slate-400">
                  <span>
                    Stage {String(selectedStage.spec.stageNumber).padStart(2, "0")}
                  </span>
                  <span aria-hidden="true">·</span>
                  <span
                    className={
                      getStateDisplay(selectedStage.state).textClass
                    }
                  >
                    {getStateDisplay(selectedStage.state).label}
                  </span>
                  <span aria-hidden="true">·</span>
                  <span>
                    {selectedStage.spec.backendSupported
                      ? "Live FastAPI Endpoint Mapped"
                      : "Planned Contract (Not Yet Implemented)"}
                  </span>
                </div>
                <CardTitle className="text-lg">
                  {selectedStage.spec.title}
                </CardTitle>
                <CardDescription className="text-xs max-w-3xl">
                  {selectedStage.spec.description}
                </CardDescription>
              </div>

              <div className="flex flex-wrap items-center gap-2 shrink-0">
                {stageHref && (
                  <Link href={stageHref}>
                    <Button variant="outline" size="sm" className="whitespace-nowrap shrink-0">
                      <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>Open Stage Studio</span>
                    </Button>
                  </Link>
                )}

                {selectedStage.spec.backendStageType === "visual" && (
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => onNavigateTab("scenes")}
                    className="whitespace-nowrap shrink-0"
                  >
                    <Edit3 className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Open Scene Manager</span>
                  </Button>
                )}

                {selectedStage.workflowStage &&
                  selectedStage.state === "failed" && (
                    <Button
                      type="button"
                      size="sm"
                      disabled={busy}
                      onClick={() =>
                        void onRetryWorkflowStage(
                          selectedStage.workflowStage!.stage_id
                        )
                      }
                      className="whitespace-nowrap shrink-0"
                    >
                      <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>Retry Stage</span>
                    </Button>
                  )}
              </div>
            </div>
          </CardHeader>

          <CardContent className="space-y-6">
            {/* 15 Requested Stage Inspection Fields (Real Data or "Not reported") */}
            <dl className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 text-xs">
              <div className="rounded-md border border-border bg-[#0A0E17] p-3">
                <dt className="text-slate-500">1. Stage Name</dt>
                <dd className="text-slate-100 font-medium mt-1">
                  {selectedStage.spec.title}
                </dd>
              </div>
              <div className="rounded-md border border-border bg-[#0A0E17] p-3">
                <dt className="text-slate-500">2. Mode Relevance</dt>
                <dd className="text-slate-200 mt-1">
                  {spec.label} ({spec.code})
                </dd>
              </div>
              <div className="rounded-md border border-border bg-[#0A0E17] p-3">
                <dt className="text-slate-500">3. Status & 4. Progress %</dt>
                <dd className="font-mono tabular-nums text-slate-100 mt-1">
                  {getStateDisplay(selectedStage.state).label} ·{" "}
                  {selectedStage.spec.backendSupported
                    ? `${selectedStage.progressPercent}%`
                    : "Not reported"}
                </dd>
              </div>
              <div className="rounded-md border border-border bg-[#0A0E17] p-3">
                <dt className="text-slate-500">5. Input Data</dt>
                <dd className="text-slate-200 mt-1 break-words">
                  {selectedStage.inputDataSummary}
                </dd>
              </div>
              <div className="rounded-md border border-border bg-[#0A0E17] p-3">
                <dt className="text-slate-500">6. Output Data</dt>
                <dd className="text-slate-200 mt-1 break-words">
                  {selectedStage.outputDataSummary}
                </dd>
              </div>
              <div className="rounded-md border border-border bg-[#0A0E17] p-3">
                <dt className="text-slate-500">7. AI Model Used</dt>
                <dd className="font-mono text-cyan-300 mt-1 break-words">
                  {selectedStage.aiModelUsed}
                </dd>
              </div>
              <div className="rounded-md border border-border bg-[#0A0E17] p-3">
                <dt className="text-slate-500">8. Model Type</dt>
                <dd className="text-slate-200 mt-1">
                  {selectedStage.modelType}
                </dd>
              </div>
              <div className="rounded-md border border-border bg-[#0A0E17] p-3">
                <dt className="text-slate-500">9. GPU / Hardware Used</dt>
                <dd className="text-slate-200 mt-1 flex items-center gap-1.5">
                  <Cpu className="h-3.5 w-3.5 text-slate-400 shrink-0" aria-hidden="true" />
                  <span>{selectedStage.hardwareUsed}</span>
                </dd>
              </div>
              <div className="rounded-md border border-border bg-[#0A0E17] p-3">
                <dt className="text-slate-500">10. Duration</dt>
                <dd className="font-mono tabular-nums text-slate-200 mt-1">
                  {selectedStage.durationDisplay}
                </dd>
              </div>
              <div className="rounded-md border border-border bg-[#0A0E17] p-3">
                <dt className="text-slate-500">11. Resource / VRAM Estimate</dt>
                <dd className="font-mono tabular-nums text-slate-200 mt-1">
                  {selectedStage.costSummary}
                </dd>
              </div>
              <div className="rounded-md border border-border bg-[#0A0E17] p-3">
                <dt className="text-slate-500">12. Approval Status</dt>
                <dd className="text-amber-300 font-medium mt-1">
                  {selectedStage.approvalStatus}
                </dd>
              </div>
              <div className="rounded-md border border-border bg-[#0A0E17] p-3">
                <dt className="text-slate-500">13. Retry Count & Timestamps</dt>
                <dd className="font-mono tabular-nums text-slate-200 mt-1">
                  {selectedStage.retryCount} retries
                  {selectedStage.workflowStage?.completed_at
                    ? ` · ${formatTimestamp(selectedStage.workflowStage.completed_at)}`
                    : ""}
                </dd>
              </div>
            </dl>

            {/* 14. Error Message if present */}
            {selectedStage.errorMessage && (
              <div className="rounded-md border border-red-500/40 bg-red-500/10 p-3 text-xs text-red-200 flex items-start gap-2.5">
                <AlertTriangle
                  className="h-4 w-4 text-red-400 shrink-0 mt-0.5"
                  aria-hidden="true"
                />
                <div>
                  <p className="font-semibold text-red-300">
                    Stage Failure Diagnostic
                  </p>
                  <p className="mt-0.5">{selectedStage.errorMessage}</p>
                </div>
              </div>
            )}

            {/* Planned Backend Contract Notice when unsupported */}
            {!selectedStage.spec.backendSupported &&
              selectedStage.spec.plannedContract && (
                <div className="rounded-lg border border-dashed border-amber-400/40 bg-amber-500/5 p-4 space-y-2 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-amber-300">
                      Not Yet Supported by Backend — Documented Planned Contract
                    </span>
                    <span className="font-mono text-slate-400">
                      Execution Disabled
                    </span>
                  </div>
                  <p className="text-slate-300">
                    The current FastAPI backend does not implement this stage yet. No
                    fake simulation will run. Required backend API contract:
                  </p>
                  <div className="rounded border border-border bg-[#080B12] p-3 font-mono text-[11px] space-y-1 text-slate-300">
                    <div>
                      <span className="text-cyan-300">
                        {selectedStage.spec.plannedContract.method}
                      </span>{" "}
                      <span>{selectedStage.spec.plannedContract.endpoint}</span>
                    </div>
                    <div className="text-slate-400">
                      Request: {selectedStage.spec.plannedContract.requestSummary}
                    </div>
                    <div className="text-slate-400">
                      Response: {selectedStage.spec.plannedContract.responseSummary}
                    </div>
                  </div>
                </div>
              )}

            {/* 15. Human Approval Gate & Action Controls */}
            {selectedStage.spec.requiresApproval &&
              selectedStage.spec.backendSupported && (
                <div className="rounded-lg border border-amber-400/35 bg-[#12151F] p-4 space-y-3">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <ShieldCheck
                        className="h-4 w-4 text-amber-300"
                        aria-hidden="true"
                      />
                      <h4 className="text-sm font-semibold text-slate-100">
                        Human Approval Gate
                      </h4>
                    </div>
                    <span className="text-xs font-mono text-slate-400">
                      {selectedStage.pendingApproval
                        ? `Workflow Gate ID: ${selectedStage.pendingApproval.approval_id.slice(0, 8)}`
                        : "Direct Stage Review"}
                    </span>
                  </div>

                  <p className="text-xs text-slate-300">
                    {selectedStage.pendingApproval?.prompt_message ??
                      "Review generated artifacts before authorizing the next downstream production stage. Nothing advances without backend confirmation."}
                  </p>

                  <Textarea
                    value={gateNotes}
                    onChange={(e) => setGateNotes(e.target.value)}
                    placeholder="Optional review notes or revision instructions..."
                    rows={2}
                    className="text-xs"
                  />

                  <div className="flex flex-wrap items-center gap-2">
                    <Button
                      type="button"
                      size="sm"
                      disabled={busy}
                      onClick={() =>
                        void onApproveGate(
                          selectedStage.spec,
                          selectedStage.pendingApproval,
                          gateNotes
                        )
                      }
                      className="whitespace-nowrap shrink-0"
                    >
                      <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>Approve & Continue</span>
                    </Button>

                    {stageHref && (
                      <Link href={stageHref}>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          className="whitespace-nowrap shrink-0"
                        >
                          <Edit3 className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>Edit Output</span>
                        </Button>
                      </Link>
                    )}

                    {selectedStage.pendingApproval && (
                      <>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          disabled={busy}
                          onClick={() =>
                            void onRequestRevisionGate(
                              selectedStage.spec,
                              selectedStage.pendingApproval,
                              gateNotes
                            )
                          }
                          className="whitespace-nowrap shrink-0"
                        >
                          <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>Request Revision</span>
                        </Button>

                        <Button
                          type="button"
                          variant="destructive"
                          size="sm"
                          disabled={busy}
                          onClick={() =>
                            void onRejectGate(
                              selectedStage.spec,
                              selectedStage.pendingApproval,
                              gateNotes
                            )
                          }
                          className="whitespace-nowrap shrink-0"
                        >
                          <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>Reject</span>
                        </Button>
                      </>
                    )}
                  </div>
                </div>
              )}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
