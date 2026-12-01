"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  AlertTriangle,
  ArrowLeft,
  BookmarkPlus,
  CheckCircle2,
  Clapperboard,
  Download,
  Edit3,
  FileCheck2,
  FileText,
  Film,
  FolderArchive,
  History,
  Image as ImageIcon,
  Lock,
  Mic,
  Play,
  RefreshCw,
  RotateCcw,
  Save,
  Trash2,
  WifiOff,
  Workflow,
  Youtube,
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
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import { Select } from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { Textarea } from "@/components/ui/textarea";
import { StatusIndicator } from "@/components/common/status-indicator";
import { useStudio } from "@/components/layout/studio-shell";
import {
  BackendRequestError,
  createProjectCheckpoint,
  fetchProjectDetail,
  getProjectAssetDownloadUrl,
  restoreProjectCheckpoint,
  updateProjectApi,
} from "@/lib/api-client";
import {
  formatBytes,
  formatShortDate,
  formatTimestamp,
  getJobStatusDisplay,
  getProductionModeLabel,
  getProjectStatusDisplay,
  getStageStatusDisplay,
} from "@/lib/formatters";
import {
  getModeWorkspaceHref,
  getProductionModeSpec,
} from "@/lib/production-modes";
import type {
  CheckpointResponse,
  ProjectDetailResponse,
} from "@/types/api";
import { ProjectLifecycleState } from "@/types/api";

interface ProjectDetailViewProps {
  projectId: string;
}

export function ProjectDetailView({ projectId }: ProjectDetailViewProps) {
  const router = useRouter();
  const { apiBaseUrl, backend, deleteProject, resumeProject, refreshProjects, pushToast } =
    useStudio();

  const [detail, setDetail] = useState<ProjectDetailResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [notFound, setNotFound] = useState(false);

  const [resuming, setResuming] = useState(false);
  const [creatingCheckpoint, setCreatingCheckpoint] = useState(false);
  const [checkpointLabel, setCheckpointLabel] = useState("");
  const [restoreTarget, setRestoreTarget] = useState<CheckpointResponse | null>(null);
  const [restoring, setRestoring] = useState(false);
  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);

  const [editingMetadata, setEditingMetadata] = useState(false);
  const [savingMetadata, setSavingMetadata] = useState(false);
  const [draftName, setDraftName] = useState("");
  const [draftChannel, setDraftChannel] = useState("");
  const [draftDescription, setDraftDescription] = useState("");
  const [draftResolution, setDraftResolution] = useState("1080p");

  const loadDetail = useCallback(async () => {
    setLoading(true);
    setErrorMessage(null);
    setNotFound(false);
    try {
      const resp = await fetchProjectDetail(apiBaseUrl, projectId);
      setDetail(resp.data);
      setDraftName(resp.data.project.project_name);
      setDraftChannel(resp.data.project.youtube_channel);
      setDraftDescription(resp.data.project.description);
      setDraftResolution(resp.data.project.resolution);
    } catch (error) {
      if (error instanceof BackendRequestError && error.statusCode === 404) {
        setNotFound(true);
        setErrorMessage(error.message);
      } else {
        setErrorMessage(
          error instanceof BackendRequestError
            ? error.message
            : "Unable to load project details from backend."
        );
      }
    } finally {
      setLoading(false);
    }
  }, [apiBaseUrl, projectId]);

  useEffect(() => {
    void loadDetail();
  }, [loadDetail]);

  const handleResume = async () => {
    if (!detail) return;
    setResuming(true);
    try {
      const result = await resumeProject(projectId, {
        runtimeSessionId: backend.runtimeStatus?.active_session_id ?? undefined,
      });
      pushToast(
        "Project recovery queued",
        result.resumed_from_stage
          ? `Restored checkpoint and queued next stage "${result.resumed_from_stage}".`
          : "All 8 documentary stages verified complete.",
        "success"
      );
      await loadDetail();
    } catch (error) {
      pushToast(
        "Resume failed",
        error instanceof BackendRequestError ? error.message : "Backend request failed.",
        "error"
      );
    } finally {
      setResuming(false);
    }
  };

  const handleCreateCheckpoint = async () => {
    if (!detail) return;
    setCreatingCheckpoint(true);
    try {
      const resp = await createProjectCheckpoint(apiBaseUrl, projectId, {
        checkpoint_name: checkpointLabel.trim() || undefined,
        runtime_session_id: backend.runtimeStatus?.active_session_id ?? undefined,
      });
      setCheckpointLabel("");
      pushToast(
        "Checkpoint saved",
        `Saved "${resp.data.checkpoint_name}" (${resp.data.progress}%).`,
        "success"
      );
      await Promise.all([loadDetail(), refreshProjects()]);
    } catch (error) {
      pushToast(
        "Checkpoint failed",
        error instanceof BackendRequestError ? error.message : "Backend request failed.",
        "error"
      );
    } finally {
      setCreatingCheckpoint(false);
    }
  };

  const confirmRestoreCheckpoint = async () => {
    if (!restoreTarget) return;
    setRestoring(true);
    try {
      const resp = await restoreProjectCheckpoint(
        apiBaseUrl,
        projectId,
        restoreTarget.checkpoint_id
      );
      setDetail(resp.data);
      setRestoreTarget(null);
      pushToast(
        "Checkpoint restored",
        `Restored "${restoreTarget.checkpoint_name}".`,
        "success"
      );
      await refreshProjects();
    } catch (error) {
      pushToast(
        "Restore failed",
        error instanceof BackendRequestError ? error.message : "Backend request failed.",
        "error"
      );
    } finally {
      setRestoring(false);
    }
  };

  const handleSaveMetadata = async () => {
    if (!detail) return;
    if (draftName.trim().length < 3) {
      pushToast("Invalid name", "Project name must be at least 3 characters.", "error");
      return;
    }
    setSavingMetadata(true);
    try {
      await updateProjectApi(apiBaseUrl, projectId, {
        project_name: draftName.trim(),
        youtube_channel: draftChannel.trim(),
        description: draftDescription.trim(),
        resolution: draftResolution,
      });
      setEditingMetadata(false);
      pushToast(
        "Project updated",
        "Metadata persisted while preserving locked production mode.",
        "success"
      );
      await Promise.all([loadDetail(), refreshProjects()]);
    } catch (error) {
      pushToast(
        "Update failed",
        error instanceof BackendRequestError ? error.message : "Backend request failed.",
        "error"
      );
    } finally {
      setSavingMetadata(false);
    }
  };

  const confirmDeleteProject = async () => {
    setDeleting(true);
    try {
      await deleteProject(projectId);
      setDeleteDialogOpen(false);
      pushToast(
        "Project deleted",
        "Removed database record, checkpoints, and saved project assets.",
        "success"
      );
      router.push("/projects");
    } catch (error) {
      pushToast(
        "Delete failed",
        error instanceof BackendRequestError ? error.message : "Backend request failed.",
        "error"
      );
    } finally {
      setDeleting(false);
    }
  };

  if (loading && !detail) {
    return (
      <Card glass>
        <CardContent className="py-16 text-center space-y-2">
          <RefreshCw
            className="h-6 w-6 animate-spin text-cyan-400 mx-auto"
            aria-hidden="true"
          />
          <p className="text-sm font-medium text-slate-200">
            Loading persisted project workspace...
          </p>
        </CardContent>
      </Card>
    );
  }

  if (!detail) {
    return (
      <Card glass>
        <CardContent className="py-16 text-center space-y-4">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-lg border border-border bg-slate-900 text-amber-400">
            <WifiOff className="h-6 w-6" aria-hidden="true" />
          </div>
          <h3 className="text-base font-semibold text-slate-100">
            {notFound ? "Project not found" : "Unable to load project details"}
          </h3>
          <p className="text-sm text-slate-400 max-w-md mx-auto">
            {errorMessage ?? "Verify that the FastAPI backend is online."}
          </p>
          <div className="flex items-center justify-center gap-3">
            <Link href="/projects">
              <Button variant="outline" size="sm">
                <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Back to Projects</span>
              </Button>
            </Link>
            {!notFound && (
              <Button size="sm" onClick={() => void loadDetail()}>
                <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Retry</span>
              </Button>
            )}
          </div>
        </CardContent>
      </Card>
    );
  }

  const { project, stages, assets, history, checkpoints, recovery } = detail;
  const statusMeta = getProjectStatusDisplay(project.project_status);
  const hasIntegrityWarnings =
    recovery.missing_assets.length > 0 || recovery.corrupted_assets.length > 0;

  return (
    <div className="space-y-6">
      {/* Header & Primary Recovery / Lifecycle Controls */}
      <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div className="space-y-2 min-w-0">
          <Link
            href="/projects"
            className="inline-flex items-center gap-1.5 text-xs text-slate-400 hover:text-cyan-300 transition-colors"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Back to Projects</span>
          </Link>

          <div className="flex flex-wrap items-center gap-3">
            <h2 className="text-2xl font-semibold tracking-tight text-slate-100">
              {project.project_name}
            </h2>
            <StatusIndicator tone={statusMeta.tone} label={statusMeta.label} />
          </div>

          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-400">
            <span>{project.youtube_channel}</span>
            <span aria-hidden="true">·</span>
            <span className="inline-flex items-center gap-1 text-cyan-300 font-medium">
              <Lock className="h-3 w-3" aria-hidden="true" />
              <span>{getProductionModeLabel(project.production_mode)} (Locked)</span>
            </span>
            <span aria-hidden="true">·</span>
            <span className="font-mono tabular-nums">
              {project.resolution} · {project.aspect_ratio} · {project.duration}m
            </span>
            <span aria-hidden="true">·</span>
            <span className="font-mono tabular-nums">
              {formatBytes(project.storage_usage_bytes)}
            </span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <Link href={getModeWorkspaceHref(projectId, project.production_mode)}>
            <Button size="sm">
              <Workflow className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Open Mode Studio</span>
            </Button>
          </Link>

          <Link href={`/projects/${encodeURIComponent(projectId)}/script`}>
            <Button variant="outline" size="sm">
              <FileText className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Script Studio</span>
            </Button>
          </Link>

          <Link href={`/projects/${encodeURIComponent(projectId)}/voice`}>
            <Button variant="outline" size="sm">
              <Mic className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Voice Studio</span>
            </Button>
          </Link>

          <Link href={`/projects/${encodeURIComponent(projectId)}/visual`}>
            <Button variant="outline" size="sm">
              <Film className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Visual Studio</span>
            </Button>
          </Link>

          <Link href={`/projects/${encodeURIComponent(projectId)}/editor`}>
            <Button variant="outline" size="sm">
              <Clapperboard className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Video Editor</span>
            </Button>
          </Link>

          <Link href={`/projects/${encodeURIComponent(projectId)}/thumbnail`}>
            <Button variant="outline" size="sm">
              <ImageIcon className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Thumbnail Studio</span>
            </Button>
          </Link>

          <Link href={`/projects/${encodeURIComponent(projectId)}/youtube`}>
            <Button variant="outline" size="sm">
              <Youtube className="h-3.5 w-3.5" aria-hidden="true" />
              <span>YouTube Studio</span>
            </Button>
          </Link>

          <Link href={`/projects/${encodeURIComponent(projectId)}/workflows`}>
            <Button variant="outline" size="sm">
              <Workflow className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Workflows</span>
            </Button>
          </Link>

          <Button
            variant="outline"
            size="sm"
            onClick={() => void loadDetail()}
            disabled={loading}
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
            <span>Refresh</span>
          </Button>

          <Button
            size="sm"
            onClick={() => void handleResume()}
            disabled={
              resuming || project.project_status === ProjectLifecycleState.COMPLETED
            }
          >
            <Play className="h-3.5 w-3.5" aria-hidden="true" />
            <span>
              {project.project_status === ProjectLifecycleState.COMPLETED
                ? "All Stages Complete"
                : resuming
                  ? "Resuming..."
                  : "Resume Project"}
            </span>
          </Button>

          <Button
            variant="destructive"
            size="sm"
            onClick={() => setDeleteDialogOpen(true)}
          >
            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Delete Project</span>
          </Button>
        </div>
      </div>

      {/* Locked Production Mode Control Room Banner */}
      {(() => {
        const modeSpec = getProductionModeSpec(project.production_mode);
        return (
          <Card glass>
            <CardContent className="p-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span
                    className={`inline-flex items-center gap-1.5 font-semibold ${modeSpec.accentTextClass}`}
                  >
                    <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>
                      Locked Production Mode: {modeSpec.label} ({modeSpec.code})
                    </span>
                  </span>
                  <span aria-hidden="true" className="text-slate-600">
                    ·
                  </span>
                  <span className="font-mono text-slate-400">
                    {modeSpec.stages.length}-Stage Visual Workflow
                  </span>
                </div>
                <p className="text-xs text-slate-300">{modeSpec.tagline}</p>
              </div>
              <Link
                href={getModeWorkspaceHref(projectId, project.production_mode)}
                className="shrink-0"
              >
                <Button variant="outline" size="sm">
                  <Workflow className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Open {modeSpec.label} Workspace</span>
                </Button>
              </Link>
            </CardContent>
          </Card>
        );
      })()}

      {/* Recovery Readiness Banner */}
      <Card glass>
        <CardHeader className="pb-3">
          <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <CardTitle className="text-sm">
                Checkpoint & Production Recovery Diagnostics
              </CardTitle>
              <CardDescription className="text-xs mt-0.5">
                {recovery.diagnostic_message}
              </CardDescription>
            </div>
            <span className="font-mono text-sm font-semibold text-slate-100 tabular-nums">
              {project.progress}% complete
            </span>
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          <Progress value={project.progress} tone={statusMeta.progressTone} />

          <dl className="grid grid-cols-2 gap-4 text-xs sm:grid-cols-4">
            <div>
              <dt className="text-slate-500">Latest Valid Checkpoint</dt>
              <dd className="text-slate-200 font-medium mt-0.5 truncate">
                {recovery.latest_checkpoint_name ?? "None saved"}
              </dd>
            </div>
            <div>
              <dt className="text-slate-500">Completed Stages</dt>
              <dd className="font-mono text-slate-200 tabular-nums mt-0.5">
                {recovery.completed_stages.length} / {stages.length}
              </dd>
            </div>
            <div>
              <dt className="text-slate-500">Next Stage to Resume</dt>
              <dd className="text-cyan-300 font-medium mt-0.5">
                {recovery.resume_from_stage ?? "Pipeline Complete"}
              </dd>
            </div>
            <div>
              <dt className="text-slate-500">Asset Integrity</dt>
              <dd
                className={`font-mono tabular-nums mt-0.5 ${
                  hasIntegrityWarnings ? "text-amber-400" : "text-emerald-400"
                }`}
              >
                {recovery.verified_asset_count} verified ·{" "}
                {recovery.missing_assets.length + recovery.corrupted_assets.length} issues
              </dd>
            </div>
          </dl>

          {hasIntegrityWarnings && (
            <div className="rounded-md border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-200 flex items-start gap-2.5">
              <AlertTriangle className="h-4 w-4 text-amber-400 shrink-0 mt-0.5" aria-hidden="true" />
              <div className="space-y-1">
                {recovery.missing_assets.length > 0 && (
                  <p>
                    Missing files on disk: {recovery.missing_assets.join(", ")}
                  </p>
                )}
                {recovery.corrupted_assets.length > 0 && (
                  <p>
                    Checksum mismatch detected: {recovery.corrupted_assets.join(", ")}
                  </p>
                )}
              </div>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Main Split: 8 Production Stages + Project Metadata */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        {/* 8 Canonical Production Stages */}
        <Card glass className="lg:col-span-2">
          <CardHeader>
            <CardTitle className="text-base">
              Documentary Production Stages (8-Stage Pipeline)
            </CardTitle>
            <CardDescription className="text-xs">
              Completed stages are preserved across restarts and skipped automatically on
              resume.
            </CardDescription>
          </CardHeader>
          <CardContent className="divide-y divide-border">
            {stages.map((stage) => {
              const stageMeta = getStageStatusDisplay(stage.stage_status);
              return (
                <div
                  key={stage.stage_id}
                  className="py-3 first:pt-0 last:pb-0 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="flex items-center gap-3 min-w-0">
                    <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-slate-800 font-mono text-xs text-slate-300 tabular-nums">
                      {stage.stage_order}
                    </span>
                    <div className="min-w-0">
                      <p className="text-sm font-medium text-slate-100 truncate">
                        {stage.stage_name}
                      </p>
                      <p className="text-[11px] text-slate-500 font-mono tabular-nums">
                        {stage.completed_at
                          ? `Completed ${formatTimestamp(stage.completed_at)}`
                          : stage.started_at
                            ? `Started ${formatTimestamp(stage.started_at)}`
                            : "Pending execution"}
                      </p>
                    </div>
                  </div>

                  <div className="flex items-center gap-4 shrink-0">
                    <div className="w-24">
                      <Progress
                        value={stage.progress}
                        tone={
                          stage.stage_status === "completed"
                            ? "success"
                            : stage.stage_status === "interrupted"
                              ? "warning"
                              : stage.stage_status === "failed"
                                ? "error"
                                : "default"
                        }
                      />
                    </div>
                    <span className="font-mono text-xs text-slate-300 tabular-nums w-9 text-right">
                      {stage.progress}%
                    </span>
                    <div className="w-24 flex justify-end">
                      <StatusIndicator tone={stageMeta.tone} label={stageMeta.label} />
                    </div>
                  </div>
                </div>
              );
            })}
          </CardContent>
        </Card>

        {/* Project Metadata (Editable non-locked fields only) */}
        <Card glass>
          <CardHeader>
            <div className="flex items-center justify-between gap-2">
              <CardTitle className="text-base">Project Metadata</CardTitle>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setEditingMetadata((prev) => !prev)}
              >
                <Edit3 className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{editingMetadata ? "Cancel" : "Edit"}</span>
              </Button>
            </div>
            <CardDescription className="text-xs">
              Production mode remains locked after creation.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4 text-xs">
            {editingMetadata ? (
              <div className="space-y-3">
                <div className="space-y-1.5">
                  <Label htmlFor="edit-proj-name">Project Name</Label>
                  <Input
                    id="edit-proj-name"
                    value={draftName}
                    onChange={(e) => setDraftName(e.target.value)}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="edit-proj-channel">YouTube Channel</Label>
                  <Input
                    id="edit-proj-channel"
                    value={draftChannel}
                    onChange={(e) => setDraftChannel(e.target.value)}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="edit-proj-res">Target Resolution</Label>
                  <Select
                    id="edit-proj-res"
                    value={draftResolution}
                    onChange={(e) => setDraftResolution(e.target.value)}
                  >
                    <option value="1080p">1080p</option>
                    <option value="1440p">1440p</option>
                    <option value="4K">4K</option>
                  </Select>
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="edit-proj-desc">Description</Label>
                  <Textarea
                    id="edit-proj-desc"
                    value={draftDescription}
                    onChange={(e) => setDraftDescription(e.target.value)}
                  />
                </div>
                <Button
                  size="sm"
                  className="w-full"
                  disabled={savingMetadata}
                  onClick={() => void handleSaveMetadata()}
                >
                  <Save className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{savingMetadata ? "Saving..." : "Save Changes"}</span>
                </Button>
              </div>
            ) : (
              <dl className="space-y-3">
                <div>
                  <dt className="text-slate-500">Description</dt>
                  <dd className="text-slate-200 leading-relaxed mt-0.5">
                    {project.description || "No description provided."}
                  </dd>
                </div>
                <Separator />
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <dt className="text-slate-500">Video Type</dt>
                    <dd className="text-slate-200 mt-0.5">{project.video_type}</dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Visual Style</dt>
                    <dd className="text-slate-200 mt-0.5">{project.video_style}</dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Motion Style</dt>
                    <dd className="text-slate-200 capitalize mt-0.5">
                      {project.motion_style}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Auto Recovery</dt>
                    <dd className="text-slate-200 mt-0.5">
                      {project.auto_checkpoint_recovery ? "Enabled" : "Disabled"}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Created</dt>
                    <dd className="font-mono text-slate-300 tabular-nums mt-0.5">
                      {formatShortDate(project.created_at)}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Last Updated</dt>
                    <dd className="font-mono text-slate-300 tabular-nums mt-0.5">
                      {formatTimestamp(project.updated_at)}
                    </dd>
                  </div>
                </div>
              </dl>
            )}
          </CardContent>
        </Card>
      </div>

      {/* Checkpoint History + Saved Assets */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {/* Checkpoints */}
        <Card glass>
          <CardHeader>
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <BookmarkPlus className="h-4 w-4 text-cyan-400" aria-hidden="true" />
                <CardTitle className="text-base">Checkpoint History</CardTitle>
              </div>
              <span className="font-mono text-xs text-slate-400 tabular-nums">
                {checkpoints.length} saved
              </span>
            </div>
            <CardDescription className="text-xs">
              Create manual recovery snapshots or restore a previous valid state.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="flex gap-2">
              <Input
                value={checkpointLabel}
                onChange={(e) => setCheckpointLabel(e.target.value)}
                placeholder="Optional checkpoint label (e.g., Pre-voiceover check)"
                aria-label="Manual checkpoint name"
              />
              <Button
                variant="outline"
                size="sm"
                disabled={creatingCheckpoint}
                onClick={() => void handleCreateCheckpoint()}
              >
                <BookmarkPlus className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{creatingCheckpoint ? "Saving..." : "Create"}</span>
              </Button>
            </div>

            {checkpoints.length === 0 ? (
              <p className="text-xs text-slate-400 py-4 text-center">
                No checkpoints recorded yet for this project.
              </p>
            ) : (
              <div className="divide-y divide-border">
                {checkpoints.map((chk) => (
                  <div
                    key={chk.checkpoint_id}
                    className="py-3 flex items-center justify-between gap-3"
                  >
                    <div className="min-w-0 space-y-0.5">
                      <div className="flex items-center gap-2">
                        <CheckCircle2
                          className={`h-3.5 w-3.5 shrink-0 ${
                            chk.is_valid ? "text-emerald-400" : "text-red-400"
                          }`}
                          aria-hidden="true"
                        />
                        <p className="text-xs font-medium text-slate-100 truncate">
                          {chk.checkpoint_name}
                        </p>
                      </div>
                      <p className="text-[11px] text-slate-400 font-mono tabular-nums">
                        Stage: {chk.stage_name} ({chk.progress}%) ·{" "}
                        {formatTimestamp(chk.created_at)}
                      </p>
                    </div>

                    <Button
                      variant="outline"
                      size="sm"
                      disabled={!chk.is_valid}
                      onClick={() => setRestoreTarget(chk)}
                    >
                      <RotateCcw className="h-3 w-3" aria-hidden="true" />
                      <span>Restore</span>
                    </Button>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        {/* Saved Assets */}
        <Card glass>
          <CardHeader>
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <FolderArchive className="h-4 w-4 text-indigo-400" aria-hidden="true" />
                <CardTitle className="text-base">Saved Project Assets</CardTitle>
              </div>
              <span className="font-mono text-xs text-slate-400 tabular-nums">
                {assets.length} files · {formatBytes(project.storage_usage_bytes)}
              </span>
            </div>
            <CardDescription className="text-xs">
              Files persisted in structured project storage with SHA-256 verification.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {assets.length === 0 ? (
              <p className="text-xs text-slate-400 py-8 text-center">
                No project assets stored yet. Generated scripts, narration audio, visuals,
                and exports will appear here as stages run.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-border text-slate-400">
                      <th className="py-2 pr-3 font-medium">Asset</th>
                      <th className="py-2 pr-3 font-medium">Type</th>
                      <th className="py-2 pr-3 font-medium">Size</th>
                      <th className="py-2 font-medium text-right">Integrity</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {assets.map((asset) => (
                      <tr key={asset.asset_id}>
                        <td className="py-2.5 pr-3">
                          <div className="font-medium text-slate-200 truncate max-w-[180px]">
                            {asset.filename}
                          </div>
                          <div className="font-mono text-[11px] text-slate-500 truncate max-w-[180px]">
                            {asset.storage_path}
                          </div>
                        </td>
                        <td className="py-2.5 pr-3 uppercase font-mono text-[11px] text-cyan-300">
                          {asset.asset_type}
                        </td>
                        <td className="py-2.5 pr-3 font-mono text-slate-300 tabular-nums whitespace-nowrap">
                          {formatBytes(asset.file_size)}
                        </td>
                        <td className="py-2.5 text-right whitespace-nowrap">
                          {asset.exists_on_disk && asset.checksum_valid ? (
                            <span className="inline-flex items-center gap-2 text-emerald-400">
                              <FileCheck2 className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>SHA-256 OK</span>
                              <a
                                href={getProjectAssetDownloadUrl(
                                  apiBaseUrl,
                                  projectId,
                                  asset.asset_id
                                )}
                                download
                                className="inline-flex items-center gap-1 text-cyan-300 hover:underline"
                                title={`Download ${asset.filename}`}
                              >
                                <Download className="h-3 w-3" aria-hidden="true" />
                                <span>Get</span>
                              </a>
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 text-amber-400">
                              <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>
                                {asset.exists_on_disk ? "Checksum Mismatch" : "Missing"}
                              </span>
                            </span>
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
      </div>

      {/* Execution History */}
      <Card glass>
        <CardHeader>
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <History className="h-4 w-4 text-slate-400" aria-hidden="true" />
              <CardTitle className="text-base">Execution & Recovery History</CardTitle>
            </div>
            <span className="font-mono text-xs text-slate-400 tabular-nums">
              {history.length} job(s)
            </span>
          </div>
          <CardDescription className="text-xs">
            Persisted production and checkpoint recovery job records across backend and
            runtime sessions.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {history.length === 0 ? (
            <p className="text-xs text-slate-400 py-6 text-center">
              No execution jobs recorded yet. Click Resume Project to queue recovery or
              stage execution.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-border text-slate-400">
                    <th className="py-2 pr-4 font-medium">Job</th>
                    <th className="py-2 pr-4 font-medium">Stage</th>
                    <th className="py-2 pr-4 font-medium">Runtime Session</th>
                    <th className="py-2 pr-4 font-medium">Started</th>
                    <th className="py-2 pr-4 font-medium">Progress</th>
                    <th className="py-2 font-medium text-right">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {history.map((job) => {
                    const jobMeta = getJobStatusDisplay(job.status);
                    return (
                      <tr key={job.job_id}>
                        <td className="py-2.5 pr-4">
                          <div className="font-medium text-slate-200">{job.job_type}</div>
                          {job.error_message && (
                            <div className="text-[11px] text-amber-300/90 mt-0.5 max-w-md">
                              {job.error_message}
                            </div>
                          )}
                        </td>
                        <td className="py-2.5 pr-4 text-slate-300">
                          {job.current_stage ?? "—"}
                        </td>
                        <td className="py-2.5 pr-4 font-mono text-slate-400">
                          {job.runtime_session_id ?? "Local control"}
                        </td>
                        <td className="py-2.5 pr-4 font-mono text-slate-400 tabular-nums whitespace-nowrap">
                          {formatTimestamp(job.started_at)}
                        </td>
                        <td className="py-2.5 pr-4 font-mono text-slate-300 tabular-nums">
                          {job.progress}%
                        </td>
                        <td className="py-2.5 text-right whitespace-nowrap">
                          <StatusIndicator tone={jobMeta.tone} label={jobMeta.label} />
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

      {/* Restore Checkpoint Confirmation Modal */}
      <Dialog
        open={restoreTarget !== null}
        onOpenChange={(open) => {
          if (!open && !restoring) setRestoreTarget(null);
        }}
        title="Restore Checkpoint"
        description="Restores saved stage progress and editable configuration from the selected checkpoint while keeping locked production mode unchanged."
        footer={
          <>
            <Button
              variant="outline"
              size="sm"
              disabled={restoring}
              onClick={() => setRestoreTarget(null)}
            >
              Cancel
            </Button>
            <Button
              size="sm"
              disabled={restoring}
              onClick={() => void confirmRestoreCheckpoint()}
            >
              {restoring ? "Restoring..." : "Confirm Restore"}
            </Button>
          </>
        }
      >
        {restoreTarget && (
          <div className="rounded-md border border-border bg-background/70 p-3 text-xs space-y-1">
            <p className="font-semibold text-slate-100">
              {restoreTarget.checkpoint_name}
            </p>
            <p className="text-slate-400">
              Stage: {restoreTarget.stage_name} · {restoreTarget.progress}% ·{" "}
              {formatTimestamp(restoreTarget.created_at)}
            </p>
          </div>
        )}
      </Dialog>

      {/* Delete Project Confirmation Modal */}
      <Dialog
        open={deleteDialogOpen}
        onOpenChange={(open) => {
          if (!open && !deleting) setDeleteDialogOpen(false);
        }}
        title="Delete Project Permanently"
        description="This deletes the SQLite project record, all 8 stage records, execution history, checkpoints, and saved project files on disk."
        footer={
          <>
            <Button
              variant="outline"
              size="sm"
              disabled={deleting}
              onClick={() => setDeleteDialogOpen(false)}
            >
              Cancel
            </Button>
            <Button
              variant="destructive"
              size="sm"
              disabled={deleting}
              onClick={() => void confirmDeleteProject()}
            >
              {deleting ? "Deleting..." : "Delete Project"}
            </Button>
          </>
        }
      >
        <div className="rounded-md border border-border bg-background/70 p-3 text-xs space-y-1">
          <p className="font-semibold text-slate-100">{project.project_name}</p>
          <p className="text-slate-400">
            {project.asset_count} saved asset(s) · {project.checkpoint_count}{" "}
            checkpoint(s) · {formatBytes(project.storage_usage_bytes)}
          </p>
        </div>
      </Dialog>
    </div>
  );
}
