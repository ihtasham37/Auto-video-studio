"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  BackendRequestError,
  createProjectApi,
  deleteProjectApi,
  fetchProjects,
  resumeProjectApi,
} from "@/lib/api-client";
import { getProductionModeLabel } from "@/lib/formatters";
import {
  ProjectLifecycleState,
  type Project,
  type ProjectCreateRequest,
  type ProjectResumeResponse,
} from "@/types/api";
import type {
  MotionStyle,
  MusicPreference,
  StudioActivityItem,
  StudioProject,
  SubtitlePreference,
  VideoResolution,
} from "@/types/studio";

export type NewStudioProjectInput = Omit<
  StudioProject,
  | "id"
  | "status"
  | "progress"
  | "current_stage"
  | "completed_stages"
  | "last_error"
  | "asset_count"
  | "checkpoint_count"
  | "storage_usage_bytes"
  | "latest_checkpoint_id"
  | "latest_checkpoint_at"
  | "created_at"
  | "updated_at"
  | "last_opened_at"
  | "mode_locked"
>;

export function mapApiProjectToStudio(p: Project): StudioProject {
  const voiceProfile =
    typeof p.voice_settings?.voice_profile === "string"
      ? p.voice_settings.voice_profile
      : "documentary_neutral";
  const subtitlePreference =
    typeof p.subtitle_settings?.preference === "string"
      ? (p.subtitle_settings.preference as SubtitlePreference)
      : "srt_sidecar";
  const musicPreference =
    typeof p.music_settings?.preference === "string"
      ? (p.music_settings.preference as MusicPreference)
      : "ambient_underscore";

  return {
    id: p.project_id || p.id,
    title: p.project_name || p.title,
    description: p.description,
    channel_name: p.youtube_channel || "Main Channel",
    production_mode: p.production_mode,
    mode_locked: true,
    video_type: p.video_type,
    video_style: p.video_style,
    target_resolution: (p.resolution as VideoResolution) || "1080p",
    target_duration_minutes: p.duration,
    aspect_ratio: p.aspect_ratio,
    motion_style: (p.motion_style as MotionStyle) || "cinematic",
    voice_profile: voiceProfile,
    subtitle_preference: subtitlePreference,
    music_preference: musicPreference,
    auto_checkpoint_recovery: p.auto_checkpoint_recovery,
    status: p.project_status || p.status,
    progress: p.progress,
    current_stage: p.current_stage,
    completed_stages: p.completed_stages || [],
    last_error: p.last_error,
    asset_count: p.asset_count ?? 0,
    checkpoint_count: p.checkpoint_count ?? 0,
    storage_usage_bytes: p.storage_usage_bytes ?? 0,
    latest_checkpoint_id: p.latest_checkpoint_id ?? null,
    latest_checkpoint_at: p.latest_checkpoint_at ?? null,
    created_at: p.created_at,
    updated_at: p.updated_at,
    last_opened_at: p.last_opened_at ?? null,
  };
}

function deriveActivityFromProjects(items: StudioProject[]): StudioActivityItem[] {
  return [...items]
    .sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at))
    .slice(0, 8)
    .map((p) => {
      let action = "Project configured";
      let tone: StudioActivityItem["tone"] = "neutral";
      if (p.status === ProjectLifecycleState.COMPLETED) {
        action = "Production completed";
        tone = "nominal";
      } else if (p.status === ProjectLifecycleState.IN_PROGRESS) {
        action = `Running · ${p.current_stage ?? "Pipeline"}`;
        tone = "nominal";
      } else if (p.status === ProjectLifecycleState.RECOVERABLE) {
        action = "Recovery checkpoint ready";
        tone = "warning";
      } else if (p.status === ProjectLifecycleState.FAILED) {
        action = "Stage interrupted";
        tone = "error";
      }

      const detail = p.last_error
        ? p.last_error
        : `${getProductionModeLabel(p.production_mode)} · ${p.checkpoint_count} checkpoint(s) · ${p.asset_count} asset(s)`;

      return {
        id: `proj_act_${p.id}`,
        project_id: p.id,
        project_title: p.title,
        action,
        detail,
        tone,
        timestamp: p.updated_at,
      };
    });
}

export function useProjects(apiBaseUrl: string, backendReachable: boolean) {
  const [projects, setProjects] = useState<StudioProject[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [isHydrated, setIsHydrated] = useState(false);
  const [backendOffline, setBackendOffline] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [recentEvents, setRecentEvents] = useState<StudioActivityItem[]>([]);

  const refreshProjects = useCallback(async () => {
    setLoading(true);
    try {
      const resp = await fetchProjects(apiBaseUrl, { limit: 100, offset: 0 });
      const mapped = resp.data.items.map(mapApiProjectToStudio);
      setProjects(mapped);
      setTotal(resp.data.total);
      setBackendOffline(false);
      setErrorMessage(null);
    } catch (error) {
      const msg =
        error instanceof BackendRequestError
          ? error.message
          : "Unable to load persisted projects from backend.";
      setBackendOffline(true);
      setErrorMessage(msg);
    } finally {
      setLoading(false);
      setIsHydrated(true);
    }
  }, [apiBaseUrl]);

  useEffect(() => {
    void refreshProjects();
  }, [refreshProjects]);

  // Automatically resync when backend transitions from offline -> online
  useEffect(() => {
    if (backendReachable && backendOffline) {
      void refreshProjects();
    }
  }, [backendOffline, backendReachable, refreshProjects]);

  const createProject = useCallback(
    async (input: NewStudioProjectInput): Promise<StudioProject> => {
      const payload: ProjectCreateRequest = {
        project_name: input.title,
        description: input.description,
        youtube_channel: input.channel_name,
        production_mode: input.production_mode,
        mode_locked: true,
        video_type: input.video_type,
        video_style: input.video_style,
        resolution: input.target_resolution,
        duration: input.target_duration_minutes,
        aspect_ratio: input.aspect_ratio,
        motion_style: input.motion_style,
        voice_settings: { voice_profile: input.voice_profile },
        subtitle_settings: { preference: input.subtitle_preference },
        music_settings: { preference: input.music_preference },
        auto_checkpoint_recovery: input.auto_checkpoint_recovery,
      };

      const resp = await createProjectApi(apiBaseUrl, payload);
      const created = mapApiProjectToStudio(resp.data);
      setProjects((prev) => [created, ...prev.filter((p) => p.id !== created.id)]);
      setTotal((prev) => prev + 1);
      setBackendOffline(false);
      setErrorMessage(null);
      setRecentEvents((prev) =>
        [
          {
            id: `act_${Date.now().toString(36)}`,
            project_id: created.id,
            project_title: created.title,
            action: "Project persisted to SQLite",
            detail: `Locked mode: ${getProductionModeLabel(created.production_mode)}`,
            tone: "nominal" as const,
            timestamp: created.created_at,
          },
          ...prev,
        ].slice(0, 8)
      );
      return created;
    },
    [apiBaseUrl]
  );

  const deleteProject = useCallback(
    async (projectId: string): Promise<void> => {
      const target = projects.find((p) => p.id === projectId);
      await deleteProjectApi(apiBaseUrl, projectId);
      setProjects((prev) => prev.filter((p) => p.id !== projectId));
      setTotal((prev) => Math.max(0, prev - 1));
      if (target) {
        setRecentEvents((prev) =>
          [
            {
              id: `act_${Date.now().toString(36)}`,
              project_id: null,
              project_title: target.title,
              action: "Project & storage removed",
              detail: "Deleted from database and disk workspace",
              tone: "neutral" as const,
              timestamp: new Date().toISOString(),
            },
            ...prev,
          ].slice(0, 8)
        );
      }
    },
    [apiBaseUrl, projects]
  );

  const resumeProject = useCallback(
    async (
      projectId: string,
      options: { checkpointId?: string; runtimeSessionId?: string } = {}
    ): Promise<ProjectResumeResponse> => {
      const resp = await resumeProjectApi(apiBaseUrl, projectId, {
        checkpoint_id: options.checkpointId ?? null,
        runtime_session_id: options.runtimeSessionId ?? null,
      });
      const updated = mapApiProjectToStudio(resp.data.project);
      setProjects((prev) =>
        prev.map((item) => (item.id === updated.id ? updated : item))
      );
      setRecentEvents((prev) =>
        [
          {
            id: `act_${Date.now().toString(36)}`,
            project_id: updated.id,
            project_title: updated.title,
            action: "Checkpoint recovery queued",
            detail: resp.data.resumed_from_stage
              ? `Next incomplete stage: ${resp.data.resumed_from_stage}`
              : "All stages verified complete",
            tone: "nominal" as const,
            timestamp: new Date().toISOString(),
          },
          ...prev,
        ].slice(0, 8)
      );
      return resp.data;
    },
    [apiBaseUrl]
  );

  const activities = useMemo(() => {
    const derived = deriveActivityFromProjects(projects);
    const merged = [...recentEvents, ...derived];
    const seen = new Set<string>();
    return merged.filter((item) => {
      const key = `${item.project_id ?? "none"}:${item.action}:${item.timestamp}`;
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
  }, [projects, recentEvents]);

  return {
    projects,
    total,
    activities,
    loading,
    isHydrated,
    backendOffline,
    errorMessage,
    refreshProjects,
    createProject,
    deleteProject,
    resumeProject,
  };
}
