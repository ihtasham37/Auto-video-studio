import { AspectRatio, ProductionMode, ProjectLifecycleState } from "@/types/api";

export type MotionStyle = "realistic" | "cinematic" | "animated" | "mixed";
export type VideoResolution = "1080p" | "1440p" | "4K";
export type SubtitlePreference = "burn_in" | "srt_sidecar" | "none";
export type MusicPreference =
  | "ambient_underscore"
  | "cinematic_score"
  | "minimal_pulse"
  | "none";

export interface StudioProject {
  id: string;
  title: string;
  description: string;
  channel_name: string;
  production_mode: ProductionMode;
  mode_locked: true;
  video_type: string;
  video_style: string;
  target_resolution: VideoResolution;
  target_duration_minutes: number;
  aspect_ratio: AspectRatio;
  motion_style: MotionStyle;
  voice_profile: string;
  subtitle_preference: SubtitlePreference;
  music_preference: MusicPreference;
  auto_checkpoint_recovery: boolean;
  status: ProjectLifecycleState;
  progress: number;
  current_stage: string | null;
  completed_stages: string[];
  last_error: string | null;
  asset_count: number;
  checkpoint_count: number;
  storage_usage_bytes: number;
  latest_checkpoint_id: string | null;
  latest_checkpoint_at: string | null;
  created_at: string;
  updated_at: string;
  last_opened_at: string | null;
}

export interface StudioActivityItem {
  id: string;
  project_id: string | null;
  project_title: string;
  action: string;
  detail: string;
  tone: "nominal" | "warning" | "error" | "neutral";
  timestamp: string;
}

export interface RuntimeLogEntry {
  id: string;
  timestamp: string;
  level: "INFO" | "WARN" | "ERROR";
  source: string;
  message: string;
}

export interface StudioSettings {
  preferred_provider: "colab" | "kaggle" | "local";
  auto_probe_on_load: boolean;
  runtime_tunnel_url: string;
  storage_adapter: "google_drive" | "local";
  auto_checkpoint_recovery: boolean;
  checkpoint_retention_count: number;
  default_production_mode: ProductionMode;
  default_resolution: VideoResolution;
  default_aspect_ratio: AspectRatio;
  default_duration_minutes: number;
  default_motion_style: MotionStyle;
  surface_palette: "charcoal" | "obsidian";
  compact_density: boolean;
  reduced_motion: boolean;
}

export type ToastTone = "success" | "info" | "warning" | "error";

export interface ToastItem {
  id: string;
  title: string;
  description?: string;
  tone: ToastTone;
}
