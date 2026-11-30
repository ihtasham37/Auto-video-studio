"use client";

import { useState } from "react";
import Link from "next/link";
import {
  Activity,
  ArrowRight,
  Bot,
  CheckCircle2,
  Cpu,
  FolderKanban,
  FolderPlus,
  History,
  Play,
  RefreshCw,
  Server,
  Settings,
  WifiOff,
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
import { Separator } from "@/components/ui/separator";
import { StatusIndicator } from "@/components/common/status-indicator";
import { useStudio } from "@/components/layout/studio-shell";
import { BackendRequestError } from "@/lib/api-client";
import {
  formatBytes,
  formatDurationSeconds,
  formatMemoryMb,
  formatShortDate,
  formatTimestamp,
  getProductionModeLabel,
  getProjectStatusDisplay,
  getRuntimeProviderLabel,
  getRuntimeStateDisplay,
} from "@/lib/formatters";
import { ProjectLifecycleState } from "@/types/api";

export function DashboardView() {
  const {
    apiBaseUrl,
    backend,
    projects,
    projectsLoading,
    projectsBackendOffline,
    projectsError,
    refreshProjects,
    resumeProject,
    activities,
    pushToast,
  } = useStudio();

  const [resumingId, setResumingId] = useState<string | null>(null);

  const totalCount = projects.length;
  const completedCount = projects.filter(
    (p) => p.status === ProjectLifecycleState.COMPLETED
  ).length;
  const runningCount = projects.filter(
    (p) =>
      p.status === ProjectLifecycleState.IN_PROGRESS ||
      p.status === ProjectLifecycleState.RECOVERABLE
  ).length;
  const failedCount = projects.filter(
    (p) => p.status === ProjectLifecycleState.FAILED
  ).length;

  const recentProjects = projects.slice(0, 4);
  const recentActivity = activities.slice(0, 4);
  const runtime = backend.runtimeStatus;
  const sys = backend.systemInfo;
  const runtimeConnected = Boolean(runtime?.connected);
  const runtimeStateDisplay = getRuntimeStateDisplay(runtime?.runtime_status);

  const handleQuickResume = async (projectId: string, title: string) => {
    setResumingId(projectId);
    try {
      const result = await resumeProject(projectId, {
        runtimeSessionId: runtime?.active_session_id ?? undefined,
      });
      pushToast(
        "Recovery queued",
        result.resumed_from_stage
          ? `"${title}" restored checkpoint and queued stage "${result.resumed_from_stage}".`
          : `"${title}" verified complete across all stages.`,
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

  return (
    <div className="space-y-8">
      {/* Welcome Header */}
      <section className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div className="space-y-1.5 max-w-2xl">
          <h2 className="text-2xl font-semibold tracking-tight text-slate-100 text-balance">
            Welcome back to DocuStudio_AI
          </h2>
          <p className="text-sm text-slate-400 leading-relaxed">
            Orchestrate documentary episodes across six specialized agents with SQLite
            project persistence, checkpoint recovery, and real-time runtime telemetry.
          </p>
        </div>

        <div className="flex items-center gap-3 shrink-0">
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              void backend.refresh();
              void refreshProjects();
            }}
            disabled={backend.loading || projectsLoading}
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${
                backend.loading || projectsLoading ? "animate-spin" : ""
              }`}
              aria-hidden="true"
            />
            <span>Refresh Status</span>
          </Button>
          <Link href="/projects/new">
            <Button size="sm">
              <FolderPlus className="h-4 w-4" aria-hidden="true" />
              <span>Create New Project</span>
            </Button>
          </Link>
        </div>
      </section>

      {/* KPI Summary Strip */}
      <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card glass>
          <CardHeader className="pb-2">
            <div className="flex items-center justify-between">
              <CardTitle className="text-xs font-medium text-slate-400">
                Total Projects
              </CardTitle>
              <FolderKanban className="h-4 w-4 text-indigo-400" aria-hidden="true" />
            </div>
          </CardHeader>
          <CardContent>
            <div className="text-3xl font-semibold text-slate-100 font-mono tabular-nums">
              {totalCount}
            </div>
            <p className="mt-1 text-xs text-slate-500">
              Persisted SQLite workspaces
            </p>
          </CardContent>
        </Card>

        <Card glass>
          <CardHeader className="pb-2">
            <div className="flex items-center justify-between">
              <CardTitle className="text-xs font-medium text-slate-400">
                Completed Projects
              </CardTitle>
              <CheckCircle2 className="h-4 w-4 text-emerald-400" aria-hidden="true" />
            </div>
          </CardHeader>
          <CardContent>
            <div className="text-3xl font-semibold text-slate-100 font-mono tabular-nums">
              {completedCount}
            </div>
            <p className="mt-1 text-xs text-slate-500">
              Rendered & packaged masters
            </p>
          </CardContent>
        </Card>

        <Card glass>
          <CardHeader className="pb-2">
            <div className="flex items-center justify-between">
              <CardTitle className="text-xs font-medium text-slate-400">
                Running & Recoverable
              </CardTitle>
              <Activity className="h-4 w-4 text-cyan-400" aria-hidden="true" />
            </div>
          </CardHeader>
          <CardContent>
            <div className="text-3xl font-semibold text-slate-100 font-mono tabular-nums">
              {runningCount}
            </div>
            <p className="mt-1 text-xs text-slate-500">
              Active or checkpoint-ready
            </p>
          </CardContent>
        </Card>

        <Card glass>
          <CardHeader className="pb-2">
            <div className="flex items-center justify-between">
              <CardTitle className="text-xs font-medium text-slate-400">
                Failed Projects
              </CardTitle>
              <XCircle className="h-4 w-4 text-red-400" aria-hidden="true" />
            </div>
          </CardHeader>
          <CardContent>
            <div className="text-3xl font-semibold text-slate-100 font-mono tabular-nums">
              {failedCount}
            </div>
            <p className="mt-1 text-xs text-slate-500">
              Awaiting stage retry
            </p>
          </CardContent>
        </Card>
      </section>

      {/* Main Content Split: Recent Projects + Live System/Runtime Status */}
      <section className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        {/* Recent Projects */}
        <div className="space-y-4 lg:col-span-2">
          <div className="flex items-center justify-between">
            <div>
              <h3 className="text-base font-semibold text-slate-100">
                Recent Projects
              </h3>
              <p className="text-xs text-slate-400 mt-0.5">
                Stage progress, persisted checkpoints, and locked production modes.
              </p>
            </div>
            <Link
              href="/projects"
              className="inline-flex items-center gap-1 text-xs font-medium text-cyan-400 hover:underline whitespace-nowrap shrink-0"
            >
              <span>All projects</span>
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          </div>

          <Card glass>
            {projectsBackendOffline && recentProjects.length === 0 ? (
              <CardContent className="py-12 text-center space-y-3">
                <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-lg border border-border bg-slate-900 text-amber-400">
                  <WifiOff className="h-5 w-5" aria-hidden="true" />
                </div>
                <p className="text-sm font-medium text-slate-200">
                  Backend database unreachable
                </p>
                <p className="text-xs text-slate-400 max-w-md mx-auto leading-relaxed">
                  {projectsError ??
                    `Start FastAPI at ${apiBaseUrl} to load persisted projects and checkpoints.`}
                </p>
                <div className="flex items-center justify-center gap-3 pt-1">
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => void refreshProjects()}
                    disabled={projectsLoading}
                  >
                    Retry Connection
                  </Button>
                  <Link href="/settings">
                    <Button variant="ghost" size="sm">
                      Configure URL
                    </Button>
                  </Link>
                </div>
              </CardContent>
            ) : recentProjects.length === 0 ? (
              <CardContent className="py-12 text-center space-y-3">
                <p className="text-sm font-medium text-slate-200">
                  {projectsLoading
                    ? "Loading persisted projects..."
                    : "No projects saved yet"}
                </p>
                <p className="text-xs text-slate-400">
                  Launch the project wizard to initialize your first SQLite workspace and
                  checkpoint tree.
                </p>
                <Link href="/projects/new">
                  <Button size="sm">Create Project</Button>
                </Link>
              </CardContent>
            ) : (
              <div className="divide-y divide-border">
                {recentProjects.map((project) => {
                  const statusMeta = getProjectStatusDisplay(project.status);
                  const isResuming = resumingId === project.id;
                  return (
                    <div
                      key={project.id}
                      className="p-4 sm:p-5 space-y-3 hover:bg-white/[0.02] transition-colors"
                    >
                      <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                        <div className="min-w-0 space-y-1">
                          <Link
                            href={`/projects/${project.id}`}
                            className="text-sm font-semibold text-slate-100 hover:text-cyan-300 transition-colors truncate block"
                          >
                            {project.title}
                          </Link>
                          <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-slate-400">
                            <span>{project.channel_name}</span>
                            <span aria-hidden="true">·</span>
                            <span className="text-cyan-300/90">
                              {getProductionModeLabel(project.production_mode)}
                            </span>
                            <span aria-hidden="true">·</span>
                            <span>{project.target_resolution}</span>
                            <span aria-hidden="true">·</span>
                            <span className="font-mono tabular-nums">
                              {project.checkpoint_count} chk · {project.asset_count} assets
                            </span>
                            <span aria-hidden="true">·</span>
                            <span className="font-mono tabular-nums">
                              {formatBytes(project.storage_usage_bytes)}
                            </span>
                            <span aria-hidden="true">·</span>
                            <span className="font-mono tabular-nums">
                              {formatShortDate(project.updated_at)}
                            </span>
                          </div>
                        </div>

                        <div className="flex items-center gap-2 shrink-0">
                          <StatusIndicator
                            tone={statusMeta.tone}
                            label={statusMeta.label}
                          />
                          {project.status !== ProjectLifecycleState.COMPLETED && (
                            <Button
                              variant="outline"
                              size="sm"
                              disabled={isResuming}
                              onClick={() =>
                                void handleQuickResume(project.id, project.title)
                              }
                            >
                              <Play className="h-3 w-3" aria-hidden="true" />
                              <span>{isResuming ? "Resuming..." : "Resume"}</span>
                            </Button>
                          )}
                          <Link href={`/projects/${project.id}`}>
                            <Button variant="ghost" size="sm">
                              <span>Open</span>
                            </Button>
                          </Link>
                        </div>
                      </div>

                      <div className="space-y-1.5">
                        <div className="flex items-center justify-between text-xs">
                          <span className="text-slate-400">
                            {project.current_stage
                              ? `Stage: ${project.current_stage}`
                              : "All stages complete"}
                          </span>
                          <span className="font-mono text-slate-300 tabular-nums">
                            {project.progress}%
                          </span>
                        </div>
                        <Progress
                          value={project.progress}
                          tone={statusMeta.progressTone}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </Card>
        </div>

        {/* Right Column: Real System & Runtime Status + Quick Actions + Activity */}
        <div className="space-y-6">
          <Card glass>
            <CardHeader className="pb-3">
              <div className="flex items-center justify-between gap-2">
                <CardTitle className="text-sm">System & Runtime Status</CardTitle>
                <span className="text-[11px] text-slate-500 font-mono">
                  {backend.isPollingPaused ? "Paused" : "Auto 15s"}
                </span>
              </div>
              <CardDescription className="text-xs">
                Live FastAPI telemetry from <span className="font-mono">{apiBaseUrl}</span>
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3 text-xs">
              <div className="flex items-center justify-between">
                <span className="inline-flex items-center gap-2 text-slate-400">
                  <Server className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Backend API</span>
                </span>
                <StatusIndicator
                  tone={
                    backend.loading
                      ? "loading"
                      : backend.reachable
                        ? "nominal"
                        : "error"
                  }
                  label={
                    backend.loading
                      ? "Checking"
                      : backend.reachable
                        ? `Online (${backend.health?.application_version ?? "v1"})`
                        : "Offline"
                  }
                />
              </div>

              <div className="flex items-center justify-between">
                <span className="inline-flex items-center gap-2 text-slate-400">
                  <Cpu className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>GPU Runtime</span>
                </span>
                <StatusIndicator
                  tone={runtimeStateDisplay.tone}
                  label={
                    runtimeConnected && runtime
                      ? `${runtimeStateDisplay.label} (${getRuntimeProviderLabel(runtime.provider)})`
                      : runtimeStateDisplay.label
                  }
                />
              </div>

              <div className="flex items-center justify-between">
                <span className="text-slate-400">GPU Hardware</span>
                <span className="font-mono text-slate-200 truncate max-w-[180px]">
                  {runtime?.gpu_available
                    ? runtime.gpu_name ?? `${runtime.gpu_count} GPU(s)`
                    : "Unavailable"}
                </span>
              </div>

              <div className="flex items-center justify-between">
                <span className="text-slate-400">Last Heartbeat</span>
                <span className="font-mono text-slate-300 tabular-nums">
                  {runtime?.last_heartbeat
                    ? formatTimestamp(runtime.last_heartbeat)
                    : backend.lastSuccessfulConnection
                      ? formatTimestamp(backend.lastSuccessfulConnection)
                      : "Never"}
                </span>
              </div>

              <Separator />

              {backend.reachable && sys ? (
                <dl className="grid grid-cols-2 gap-2.5 text-xs">
                  <div>
                    <dt className="text-slate-500">OS / Arch</dt>
                    <dd className="font-mono text-slate-200 truncate">
                      {sys.operating_system}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">CPU / Uptime</dt>
                    <dd className="font-mono text-slate-200 tabular-nums">
                      {sys.cpu_cores ?? "?"}c · {formatDurationSeconds(sys.uptime_seconds)}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">System RAM</dt>
                    <dd className="font-mono text-slate-200 tabular-nums">
                      {formatMemoryMb(sys.system_memory_available_mb)} /{" "}
                      {formatMemoryMb(sys.system_memory_total_mb)}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Storage / Agents</dt>
                    <dd className="font-mono text-slate-200 tabular-nums">
                      {sys.storage_backend} · {sys.registered_agents_count}/6
                    </dd>
                  </div>
                </dl>
              ) : (
                <p className="text-xs text-slate-400 leading-relaxed">
                  {backend.errorMessage ??
                    "Backend unreachable. Start FastAPI with Uvicorn or update the Backend URL in Settings."}
                </p>
              )}

              <div className="grid grid-cols-2 gap-2 pt-1">
                <Link href="/runtime">
                  <Button variant="outline" size="sm" className="w-full">
                    <Cpu className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Runtime</span>
                  </Button>
                </Link>
                <Link href="/agents">
                  <Button variant="outline" size="sm" className="w-full">
                    <Bot className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Agents</span>
                  </Button>
                </Link>
                <Link href="/projects">
                  <Button variant="outline" size="sm" className="w-full">
                    <FolderKanban className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Projects</span>
                  </Button>
                </Link>
                <Link href="/settings">
                  <Button variant="outline" size="sm" className="w-full">
                    <Settings className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Settings</span>
                  </Button>
                </Link>
              </div>
            </CardContent>
          </Card>

          <Card glass>
            <CardHeader className="pb-3">
              <div className="flex items-center justify-between gap-2">
                <CardTitle className="text-sm">Recent Activity</CardTitle>
                <History className="h-3.5 w-3.5 text-slate-500" aria-hidden="true" />
              </div>
              <CardDescription className="text-xs">
                Latest persisted workspace updates and recovery checkpoints.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              {recentActivity.length === 0 ? (
                <p className="text-xs text-slate-400">
                  No recent project persistence events recorded yet.
                </p>
              ) : (
                recentActivity.map((item, idx) => (
                  <div key={item.id} className="space-y-1">
                    {idx > 0 && <Separator className="mb-3" />}
                    <div className="flex items-center justify-between gap-2">
                      <StatusIndicator tone={item.tone} label={item.action} />
                      <span className="font-mono text-[11px] text-slate-500 tabular-nums">
                        {formatTimestamp(item.timestamp)}
                      </span>
                    </div>
                    {item.project_id ? (
                      <Link
                        href={`/projects/${item.project_id}`}
                        className="text-xs font-medium text-slate-200 hover:text-cyan-300 truncate block"
                      >
                        {item.project_title}
                      </Link>
                    ) : (
                      <p className="text-xs font-medium text-slate-200 truncate">
                        {item.project_title}
                      </p>
                    )}
                    <p className="text-xs text-slate-400 leading-relaxed">
                      {item.detail}
                    </p>
                  </div>
                ))
              )}
            </CardContent>
          </Card>
        </div>
      </section>
    </div>
  );
}
