"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import {
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  FolderOpen,
  LayoutGrid,
  List,
  Lock,
  Play,
  Plus,
  RefreshCw,
  Search,
  Trash2,
  WifiOff,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Progress } from "@/components/ui/progress";
import { Select } from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { StatusIndicator } from "@/components/common/status-indicator";
import { useStudio } from "@/components/layout/studio-shell";
import { BackendRequestError } from "@/lib/api-client";
import { PRODUCTION_MODES } from "@/lib/constants";
import {
  formatBytes,
  formatShortDate,
  formatTimestamp,
  getProductionModeLabel,
  getProjectStatusDisplay,
} from "@/lib/formatters";
import { ProductionMode, ProjectLifecycleState } from "@/types/api";
import type { StudioProject } from "@/types/studio";

type ViewLayout = "grid" | "list";
type StatusFilter = "all" | ProjectLifecycleState;
type ModeFilter = "all" | ProductionMode;

const PAGE_SIZE = 9;

const STATUS_TABS: { value: StatusFilter; label: string }[] = [
  { value: "all", label: "All" },
  { value: ProjectLifecycleState.CONFIGURED, label: "Configured" },
  { value: ProjectLifecycleState.IN_PROGRESS, label: "Running" },
  { value: ProjectLifecycleState.RECOVERABLE, label: "Recoverable" },
  { value: ProjectLifecycleState.COMPLETED, label: "Completed" },
  { value: ProjectLifecycleState.FAILED, label: "Failed" },
];

export function ProjectsView() {
  const {
    apiBaseUrl,
    backend,
    projects,
    projectsLoading,
    projectsBackendOffline,
    projectsError,
    refreshProjects,
    deleteProject,
    resumeProject,
    pushToast,
  } = useStudio();

  const [viewLayout, setViewLayout] = useState<ViewLayout>("grid");
  const [searchQuery, setSearchQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [modeFilter, setModeFilter] = useState<ModeFilter>("all");
  const [page, setPage] = useState(1);
  const [deleteTarget, setDeleteTarget] = useState<StudioProject | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);
  const [resumingId, setResumingId] = useState<string | null>(null);

  const filteredProjects = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return projects.filter((project) => {
      if (statusFilter !== "all" && project.status !== statusFilter) {
        return false;
      }
      if (modeFilter !== "all" && project.production_mode !== modeFilter) {
        return false;
      }
      if (q) {
        const haystack =
          `${project.title} ${project.description} ${project.channel_name} ${project.video_type}`.toLowerCase();
        if (!haystack.includes(q)) return false;
      }
      return true;
    });
  }, [modeFilter, projects, searchQuery, statusFilter]);

  const totalPages = Math.max(1, Math.ceil(filteredProjects.length / PAGE_SIZE));
  const safePage = Math.min(page, totalPages);
  const paginatedProjects = useMemo(() => {
    const start = (safePage - 1) * PAGE_SIZE;
    return filteredProjects.slice(start, start + PAGE_SIZE);
  }, [filteredProjects, safePage]);

  const handleResume = async (project: StudioProject) => {
    setResumingId(project.id);
    try {
      const result = await resumeProject(project.id, {
        runtimeSessionId: backend.runtimeStatus?.active_session_id ?? undefined,
      });
      pushToast(
        "Project recovery queued",
        result.resumed_from_stage
          ? `"${project.title}" restored checkpoint and queued "${result.resumed_from_stage}".`
          : `"${project.title}" verified complete across all stages.`,
        "success"
      );
    } catch (error) {
      const message =
        error instanceof BackendRequestError
          ? error.message
          : "Unable to resume project while backend is unreachable.";
      pushToast("Resume failed", message, "error");
    } finally {
      setResumingId(null);
    }
  };

  const confirmDelete = async () => {
    if (!deleteTarget) return;
    const removedTitle = deleteTarget.title;
    setIsDeleting(true);
    try {
      await deleteProject(deleteTarget.id);
      setDeleteTarget(null);
      pushToast(
        "Project deleted",
        `"${removedTitle}" and its storage workspace were removed.`,
        "success"
      );
    } catch (error) {
      const message =
        error instanceof BackendRequestError
          ? error.message
          : "Unable to delete project while backend is unreachable.";
      pushToast("Delete failed", message, "error");
    } finally {
      setIsDeleting(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div className="space-y-1">
          <h2 className="text-xl font-semibold tracking-tight text-slate-100">
            Production Projects
          </h2>
          <p className="text-sm text-slate-400">
            Persisted SQLite episodes, stage checkpoints, asset verification, and locked
            production modes.
          </p>
        </div>

        <div className="flex items-center gap-3 shrink-0">
          <Button
            variant="outline"
            size="sm"
            onClick={() => void refreshProjects()}
            disabled={projectsLoading}
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${projectsLoading ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
            <span>Refresh</span>
          </Button>
          <Link href="/projects/new">
            <Button size="sm">
              <Plus className="h-4 w-4" aria-hidden="true" />
              <span>New Project</span>
            </Button>
          </Link>
        </div>
      </div>

      {/* Controls Bar: Search, Mode Dropdown, View Switch */}
      <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center flex-1">
          <div className="relative w-full sm:max-w-xs">
            <Search
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500"
              aria-hidden="true"
            />
            <Input
              type="search"
              value={searchQuery}
              onChange={(e) => {
                setSearchQuery(e.target.value);
                setPage(1);
              }}
              placeholder="Search title, channel, or type..."
              className="pl-9"
              aria-label="Search projects"
            />
          </div>

          <div className="w-full sm:w-48">
            <Select
              aria-label="Filter by production mode"
              value={modeFilter}
              onChange={(e) => {
                setModeFilter(e.target.value as ModeFilter);
                setPage(1);
              }}
            >
              <option value="all">All Production Modes</option>
              {PRODUCTION_MODES.map((mode) => (
                <option key={mode.id} value={mode.id}>
                  {mode.label}
                </option>
              ))}
            </Select>
          </div>
        </div>

        <div className="flex items-center justify-between gap-3 sm:justify-end">
          <span className="font-mono text-xs text-slate-400 tabular-nums">
            {filteredProjects.length} of {projects.length} projects
          </span>

          <div
            role="group"
            aria-label="Layout view mode"
            className="inline-flex items-center rounded-md border border-border bg-card p-1"
          >
            <button
              type="button"
              onClick={() => setViewLayout("grid")}
              aria-pressed={viewLayout === "grid"}
              aria-label="Grid view"
              className={`rounded p-1.5 transition-colors cursor-pointer ${
                viewLayout === "grid"
                  ? "bg-primary text-primary-foreground"
                  : "text-slate-400 hover:text-slate-100"
              }`}
            >
              <LayoutGrid className="h-4 w-4" aria-hidden="true" />
            </button>
            <button
              type="button"
              onClick={() => setViewLayout("list")}
              aria-pressed={viewLayout === "list"}
              aria-label="List view"
              className={`rounded p-1.5 transition-colors cursor-pointer ${
                viewLayout === "list"
                  ? "bg-primary text-primary-foreground"
                  : "text-slate-400 hover:text-slate-100"
              }`}
            >
              <List className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        </div>
      </div>

      {/* Status Filter Tabs */}
      <div
        role="tablist"
        aria-label="Filter projects by status"
        className="flex flex-wrap items-center gap-1 rounded-md border border-border bg-card p-1 w-fit max-w-full"
      >
        {STATUS_TABS.map((tab) => (
          <button
            key={tab.value}
            type="button"
            role="tab"
            aria-selected={statusFilter === tab.value}
            onClick={() => {
              setStatusFilter(tab.value);
              setPage(1);
            }}
            className={`rounded px-3 py-1.5 text-xs font-medium transition-colors whitespace-nowrap shrink-0 cursor-pointer ${
              statusFilter === tab.value
                ? "bg-primary text-primary-foreground"
                : "text-slate-400 hover:text-slate-100"
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {/* Backend Offline State */}
      {projectsBackendOffline && projects.length === 0 ? (
        <Card glass>
          <CardContent className="flex flex-col items-center justify-center py-16 text-center">
            <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-lg border border-border bg-slate-900 text-amber-400">
              <WifiOff className="h-6 w-6" aria-hidden="true" />
            </div>
            <h3 className="text-base font-semibold text-slate-100">
              Unable to reach FastAPI persistence service
            </h3>
            <p className="mt-2 max-w-md text-sm text-slate-400 leading-relaxed">
              {projectsError ??
                `Start the FastAPI backend at ${apiBaseUrl} to inspect persisted projects, assets, and recovery checkpoints.`}
            </p>
            <div className="mt-6 flex flex-wrap items-center justify-center gap-3">
              <Button
                variant="outline"
                size="sm"
                onClick={() => void refreshProjects()}
                disabled={projectsLoading}
              >
                <RefreshCw
                  className={`h-3.5 w-3.5 ${projectsLoading ? "animate-spin" : ""}`}
                  aria-hidden="true"
                />
                <span>Retry Connection</span>
              </Button>
              <Link href="/settings">
                <Button size="sm">Configure Backend URL</Button>
              </Link>
            </div>
          </CardContent>
        </Card>
      ) : filteredProjects.length === 0 ? (
        /* Empty State */
        <Card glass>
          <CardContent className="flex flex-col items-center justify-center py-16 text-center">
            <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-lg border border-border bg-slate-900 text-slate-400">
              <FolderOpen className="h-6 w-6" aria-hidden="true" />
            </div>
            <h3 className="text-base font-semibold text-slate-100">
              {projectsLoading
                ? "Loading persisted projects..."
                : projects.length === 0
                  ? "No projects created yet"
                  : "No projects match your active filters"}
            </h3>
            <p className="mt-2 max-w-md text-sm text-slate-400 leading-relaxed">
              {projects.length === 0
                ? "Create your first AI documentary project using the wizard to initialize its SQLite record, 8 stages, and checkpoint workspace."
                : "Adjust your search query, status filter, or production mode filter to inspect other workspace projects."}
            </p>
            <div className="mt-6 flex flex-wrap items-center justify-center gap-3">
              {(searchQuery || statusFilter !== "all" || modeFilter !== "all") && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    setSearchQuery("");
                    setStatusFilter("all");
                    setModeFilter("all");
                    setPage(1);
                  }}
                >
                  Clear Filters
                </Button>
              )}
              <Link href="/projects/new">
                <Button size="sm">
                  <Plus className="h-4 w-4" aria-hidden="true" />
                  <span>Create New Project</span>
                </Button>
              </Link>
            </div>
          </CardContent>
        </Card>
      ) : viewLayout === "grid" ? (
        /* Grid View */
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
          {paginatedProjects.map((project) => {
            const statusMeta = getProjectStatusDisplay(project.status);
            const isResuming = resumingId === project.id;
            return (
              <Card
                key={project.id}
                glass
                className="flex flex-col justify-between hover:border-slate-700/80 transition-colors"
              >
                <CardHeader className="pb-3 space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs text-slate-400 truncate">
                      {project.channel_name}
                    </span>
                    <StatusIndicator tone={statusMeta.tone} label={statusMeta.label} />
                  </div>
                  <Link href={`/projects/${project.id}`} className="group block">
                    <CardTitle className="text-base text-slate-100 group-hover:text-cyan-300 transition-colors leading-snug">
                      {project.title}
                    </CardTitle>
                  </Link>
                  <p className="text-xs text-slate-400 line-clamp-2 leading-relaxed">
                    {project.description || "No description provided."}
                  </p>
                </CardHeader>

                <CardContent className="space-y-4">
                  <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-slate-400">
                    <span className="inline-flex items-center gap-1 text-cyan-300/90">
                      <Lock className="h-3 w-3" aria-hidden="true" />
                      <span>{getProductionModeLabel(project.production_mode)}</span>
                    </span>
                    <span aria-hidden="true">·</span>
                    <span>{project.target_resolution}</span>
                    <span aria-hidden="true">·</span>
                    <span className="font-mono tabular-nums">
                      {project.target_duration_minutes}m
                    </span>
                    <span aria-hidden="true">·</span>
                    <span className="font-mono tabular-nums">
                      {project.asset_count} assets
                    </span>
                    <span aria-hidden="true">·</span>
                    <span className="font-mono tabular-nums">
                      {project.checkpoint_count} chk
                    </span>
                  </div>

                  <div className="grid grid-cols-2 gap-2 rounded-md border border-border/70 bg-background/40 px-3 py-2 text-[11px] text-slate-400">
                    <div>
                      <span className="text-slate-500 block">Created</span>
                      <span className="font-mono text-slate-300 tabular-nums">
                        {formatShortDate(project.created_at)}
                      </span>
                    </div>
                    <div>
                      <span className="text-slate-500 block">Modified · Disk</span>
                      <span className="font-mono text-slate-300 tabular-nums">
                        {formatShortDate(project.updated_at)} ·{" "}
                        {formatBytes(project.storage_usage_bytes)}
                      </span>
                    </div>
                  </div>

                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between text-xs">
                      <span className="text-slate-400 truncate">
                        {project.current_stage ?? "All stages complete"}
                      </span>
                      <span className="font-mono text-slate-200 tabular-nums">
                        {project.progress}%
                      </span>
                    </div>
                    <Progress value={project.progress} tone={statusMeta.progressTone} />
                  </div>

                  {project.last_error && (
                    <p className="text-xs text-amber-300/90 leading-relaxed line-clamp-2">
                      {project.last_error}
                    </p>
                  )}

                  <Separator />

                  <div className="flex items-center justify-between gap-2 pt-1">
                    <div className="flex items-center gap-2">
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => void handleResume(project)}
                        disabled={
                          isResuming || project.status === ProjectLifecycleState.COMPLETED
                        }
                      >
                        <Play className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>
                          {project.status === ProjectLifecycleState.COMPLETED
                            ? "Completed"
                            : isResuming
                              ? "Resuming..."
                              : "Resume"}
                        </span>
                      </Button>

                      <Link href={`/projects/${project.id}`}>
                        <Button variant="ghost" size="sm">
                          <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>Details</span>
                        </Button>
                      </Link>
                    </div>

                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => setDeleteTarget(project)}
                      aria-label={`Delete ${project.title}`}
                      className="text-slate-400 hover:text-red-400"
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                    </Button>
                  </div>
                </CardContent>
              </Card>
            );
          })}
        </div>
      ) : (
        /* List View */
        <Card glass>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-border text-xs text-slate-400">
                  <th className="px-4 py-3 font-medium">Project</th>
                  <th className="px-4 py-3 font-medium">Mode</th>
                  <th className="px-4 py-3 font-medium">Assets / Chk</th>
                  <th className="px-4 py-3 font-medium">Modified</th>
                  <th className="px-4 py-3 font-medium">Progress</th>
                  <th className="px-4 py-3 font-medium">Status</th>
                  <th className="px-4 py-3 font-medium text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {paginatedProjects.map((project) => {
                  const statusMeta = getProjectStatusDisplay(project.status);
                  const isResuming = resumingId === project.id;
                  return (
                    <tr
                      key={project.id}
                      className="hover:bg-white/[0.02] transition-colors"
                    >
                      <td className="px-4 py-3 min-w-[220px]">
                        <Link
                          href={`/projects/${project.id}`}
                          className="font-medium text-slate-100 hover:text-cyan-300 transition-colors block"
                        >
                          {project.title}
                        </Link>
                        <div className="text-xs text-slate-400">
                          {project.channel_name} · {project.target_resolution} ·{" "}
                          {project.target_duration_minutes}m
                        </div>
                      </td>
                      <td className="px-4 py-3 text-xs text-cyan-300/90 whitespace-nowrap">
                        <span className="inline-flex items-center gap-1">
                          <Lock className="h-3 w-3" aria-hidden="true" />
                          <span>{getProductionModeLabel(project.production_mode)}</span>
                        </span>
                      </td>
                      <td className="px-4 py-3 font-mono text-xs text-slate-300 whitespace-nowrap tabular-nums">
                        {project.asset_count} · {project.checkpoint_count} chk ·{" "}
                        {formatBytes(project.storage_usage_bytes)}
                      </td>
                      <td className="px-4 py-3 font-mono text-xs text-slate-400 whitespace-nowrap tabular-nums">
                        {formatTimestamp(project.updated_at)}
                      </td>
                      <td className="px-4 py-3 min-w-[140px]">
                        <div className="flex items-center gap-2">
                          <Progress
                            value={project.progress}
                            tone={statusMeta.progressTone}
                            className="flex-1"
                          />
                          <span className="font-mono text-xs text-slate-300 tabular-nums w-9 text-right">
                            {project.progress}%
                          </span>
                        </div>
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap">
                        <StatusIndicator
                          tone={statusMeta.tone}
                          label={statusMeta.label}
                        />
                      </td>
                      <td className="px-4 py-3 text-right whitespace-nowrap">
                        <div className="inline-flex items-center gap-2">
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => void handleResume(project)}
                            disabled={
                              isResuming ||
                              project.status === ProjectLifecycleState.COMPLETED
                            }
                          >
                            <Play className="h-3 w-3" aria-hidden="true" />
                            <span>{isResuming ? "..." : "Resume"}</span>
                          </Button>
                          <Link href={`/projects/${project.id}`}>
                            <Button variant="ghost" size="sm">
                              <span>Open</span>
                            </Button>
                          </Link>
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => setDeleteTarget(project)}
                            aria-label={`Delete ${project.title}`}
                            className="text-slate-400 hover:text-red-400"
                          >
                            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                          </Button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {/* Pagination */}
      {totalPages > 1 && (
        <div className="flex items-center justify-between pt-2">
          <span className="font-mono text-xs text-slate-400 tabular-nums">
            Page {safePage} of {totalPages}
          </span>
          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              disabled={safePage <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
            >
              <ChevronLeft className="h-4 w-4" aria-hidden="true" />
              <span>Previous</span>
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={safePage >= totalPages}
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
            >
              <span>Next</span>
              <ChevronRight className="h-4 w-4" aria-hidden="true" />
            </Button>
          </div>
        </div>
      )}

      {/* Delete Confirmation Modal */}
      <Dialog
        open={deleteTarget !== null}
        onOpenChange={(open) => {
          if (!open && !isDeleting) setDeleteTarget(null);
        }}
        title="Delete Project & Storage Workspace"
        description="This permanently deletes the project database record, stage progress, checkpoints, and saved assets from local storage."
        footer={
          <>
            <Button
              variant="outline"
              size="sm"
              disabled={isDeleting}
              onClick={() => setDeleteTarget(null)}
            >
              Cancel
            </Button>
            <Button
              variant="destructive"
              size="sm"
              disabled={isDeleting}
              onClick={() => void confirmDelete()}
            >
              {isDeleting ? "Deleting..." : "Delete Project"}
            </Button>
          </>
        }
      >
        {deleteTarget && (
          <div className="rounded-md border border-border bg-background/70 p-3 text-xs space-y-1">
            <p className="font-semibold text-slate-100">{deleteTarget.title}</p>
            <p className="text-slate-400">
              {deleteTarget.channel_name} ·{" "}
              {getProductionModeLabel(deleteTarget.production_mode)} ·{" "}
              {deleteTarget.asset_count} asset(s) · {deleteTarget.checkpoint_count}{" "}
              checkpoint(s)
            </p>
          </div>
        )}
      </Dialog>
    </div>
  );
}
