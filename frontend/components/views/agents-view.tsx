"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  ArrowRight,
  Bot,
  Clock,
  Cpu,
  Lock,
  Play,
  RefreshCw,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Separator } from "@/components/ui/separator";
import { StatusIndicator } from "@/components/common/status-indicator";
import { useStudio } from "@/components/layout/studio-shell";
import { fetchAgentsApi } from "@/lib/api-client";
import { REGISTERED_AGENTS } from "@/lib/constants";
import { formatTimestamp } from "@/lib/formatters";
import type { AgentStatus } from "@/types/api";
import { AgentId } from "@/types/api";

type ComputeFilter = "all" | "gpu" | "cpu";

export function AgentsView() {
  const { apiBaseUrl, backend, projects } = useStudio();
  const [computeFilter, setComputeFilter] = useState<ComputeFilter>("all");
  const [liveAgents, setLiveAgents] = useState<AgentStatus[] | null>(null);
  const [loading, setLoading] = useState(false);

  const loadAgents = useCallback(async () => {
    if (!backend.reachable) {
      setLiveAgents(null);
      return;
    }
    setLoading(true);
    try {
      const resp = await fetchAgentsApi(apiBaseUrl);
      setLiveAgents(resp.data.agents);
    } catch {
      setLiveAgents(null);
    } finally {
      setLoading(false);
    }
  }, [apiBaseUrl, backend.reachable]);

  useEffect(() => {
    void loadAgents();
  }, [loadAgents]);

  const backendRegisteredIds = new Set(backend.systemInfo?.registered_agents ?? []);
  const sourceAgents: AgentStatus[] = liveAgents ?? REGISTERED_AGENTS;

  const visibleAgents = sourceAgents.filter((agent) => {
    if (computeFilter === "gpu") return agent.requires_gpu;
    if (computeFilter === "cpu") return !agent.requires_gpu;
    return true;
  });

  const latestProject = projects[0] ?? null;

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div className="space-y-1">
          <h2 className="text-xl font-semibold tracking-tight text-slate-100">
            AI Pipeline Agents
          </h2>
          <p className="text-sm text-slate-400">
            All six specialized studio agents are active: Script, Voice, Visual Generation, Video
            Editor, Thumbnail Designer, and YouTube Content & Publishing Agents.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => void loadAgents()}
            disabled={loading || !backend.reachable}
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
            <span>Refresh</span>
          </Button>

          <div
            role="tablist"
            aria-label="Filter agents by compute requirement"
            className="flex items-center gap-1 rounded-md border border-border bg-card p-1 w-fit"
          >
            {(
              [
                { id: "all", label: "All (6)" },
                { id: "gpu", label: "GPU Required" },
                { id: "cpu", label: "CPU / API" },
              ] as const
            ).map((tab) => (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={computeFilter === tab.id}
                onClick={() => setComputeFilter(tab.id)}
                className={`rounded px-3 py-1.5 text-xs font-medium transition-colors whitespace-nowrap shrink-0 cursor-pointer ${
                  computeFilter === tab.id
                    ? "bg-primary text-primary-foreground"
                    : "text-slate-400 hover:text-slate-100"
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
        {visibleAgents.map((agent) => {
          const confirmedByApi =
            liveAgents !== null || backendRegisteredIds.has(agent.agent_id);
          const tone = !confirmedByApi
            ? "neutral"
            : agent.state === "running"
              ? "loading"
              : agent.state === "failed"
                ? "error"
                : agent.implemented
                  ? "nominal"
                  : "neutral";

          const statusLabel = !confirmedByApi
            ? "Registered · Awaiting Backend"
            : agent.implemented
              ? `Ready (${agent.state})`
              : `Planned (${agent.planned_phase})`;

          const projectActionHref =
            latestProject && agent.agent_id === AgentId.SCRIPT_AGENT
              ? `/projects/${encodeURIComponent(latestProject.id)}/script`
              : latestProject && agent.agent_id === AgentId.VOICE_AGENT
                ? `/projects/${encodeURIComponent(latestProject.id)}/voice`
                : latestProject && agent.agent_id === AgentId.VISUAL_GENERATION_AGENT
                  ? `/projects/${encodeURIComponent(latestProject.id)}/visual`
                  : latestProject && agent.agent_id === AgentId.VIDEO_EDITOR_AGENT
                    ? `/projects/${encodeURIComponent(latestProject.id)}/editor`
                    : latestProject && agent.agent_id === AgentId.THUMBNAIL_AGENT
                      ? `/projects/${encodeURIComponent(latestProject.id)}/thumbnail`
                      : latestProject && agent.agent_id === AgentId.YOUTUBE_UPLOADER_AGENT
                        ? `/projects/${encodeURIComponent(latestProject.id)}/youtube`
                        : "/projects";

          return (
            <Card
              key={agent.agent_id}
              glass
              className="flex flex-col justify-between"
            >
              <CardHeader className="pb-3">
                <div className="flex items-center justify-between gap-2 text-xs text-slate-400">
                  <span className="font-mono tabular-nums">
                    Stage 0{agent.stage_order} · {agent.planned_phase}
                  </span>
                  <Bot
                    className={`h-4 w-4 ${
                      agent.implemented ? "text-cyan-400" : "text-indigo-400"
                    }`}
                    aria-hidden="true"
                  />
                </div>
                <CardTitle className="pt-1 text-base text-slate-100">
                  {agent.name}
                </CardTitle>
                <CardDescription className="text-xs">
                  {agent.description}
                </CardDescription>
              </CardHeader>

              <CardContent className="space-y-4">
                <div className="space-y-1.5">
                  <p className="text-[11px] font-medium text-slate-500">
                    Capabilities
                  </p>
                  <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-slate-300">
                    {agent.capabilities.map((cap, idx) => (
                      <span key={cap} className="inline-flex items-center gap-2">
                        {idx > 0 && (
                          <span className="text-slate-600" aria-hidden="true">
                            ·
                          </span>
                        )}
                        <span>{cap}</span>
                      </span>
                    ))}
                  </div>
                </div>

                <Separator />

                <div className="space-y-2 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="text-slate-400">Status</span>
                    <StatusIndicator tone={tone} label={statusLabel} />
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="inline-flex items-center gap-1.5 text-slate-400">
                      <Cpu className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>Compute</span>
                    </span>
                    <span className="text-slate-300">
                      {agent.requires_gpu ? "GPU Runtime" : "CPU / Runtime LLM"}
                    </span>
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="inline-flex items-center gap-1.5 text-slate-400">
                      <Clock className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>Last Execution</span>
                    </span>
                    <span className="font-mono text-slate-400 tabular-nums">
                      {agent.last_run_at
                        ? formatTimestamp(agent.last_run_at)
                        : "Never executed"}
                    </span>
                  </div>
                  {agent.error_message && (
                    <div className="flex items-start gap-1.5 text-[11px] text-amber-300 pt-1">
                      <AlertTriangle className="h-3.5 w-3.5 shrink-0 mt-0.5" aria-hidden="true" />
                      <span className="line-clamp-2">{agent.error_message}</span>
                    </div>
                  )}
                </div>

                {agent.implemented ? (
                  <Link href={projectActionHref} className="block">
                    <Button type="button" size="sm" className="w-full">
                      <span>
                        {latestProject
                          ? `Open ${
                              agent.agent_id === AgentId.SCRIPT_AGENT
                                ? "Script Studio"
                                : agent.agent_id === AgentId.VOICE_AGENT
                                  ? "Voice Studio"
                                  : agent.agent_id === AgentId.VISUAL_GENERATION_AGENT
                                    ? "Visual Studio"
                                    : agent.agent_id === AgentId.VIDEO_EDITOR_AGENT
                                      ? "Video Editor"
                                      : agent.agent_id === AgentId.THUMBNAIL_AGENT
                                        ? "Thumbnail Studio"
                                        : "YouTube Studio"
                            }`
                          : "Select a Project"}
                      </span>
                      <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                    </Button>
                  </Link>
                ) : (
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    disabled
                    title={`Scheduled for ${agent.planned_phase}`}
                    className="w-full"
                  >
                    <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                    <Play className="h-3 w-3" aria-hidden="true" />
                    <span>Scheduled ({agent.planned_phase})</span>
                  </Button>
                )}
              </CardContent>
            </Card>
          );
        })}
      </div>
    </div>
  );
}
