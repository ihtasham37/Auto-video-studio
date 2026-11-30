import { AspectRatio, ProductionMode } from "@/types/api";
import type {
  RuntimeLogEntry,
  StudioSettings,
} from "@/types/studio";

export const DEFAULT_STUDIO_SETTINGS: StudioSettings = {
  preferred_provider: "colab",
  auto_probe_on_load: true,
  runtime_tunnel_url: "",
  storage_adapter: "google_drive",
  auto_checkpoint_recovery: true,
  checkpoint_retention_count: 5,
  default_production_mode: ProductionMode.AI_CINEMATIC,
  default_resolution: "1080p",
  default_aspect_ratio: AspectRatio.LANDSCAPE_16_9,
  default_duration_minutes: 10,
  default_motion_style: "cinematic",
  surface_palette: "charcoal",
  compact_density: false,
  reduced_motion: false,
};

export const INITIAL_RUNTIME_LOGS: RuntimeLogEntry[] = [
  {
    id: "log_1",
    timestamp: "2026-11-25T12:00:00Z",
    level: "INFO",
    source: "runtime-bridge",
    message: "Studio frontend initialized. External GPU runtime is disconnected.",
  },
  {
    id: "log_2",
    timestamp: "2026-11-25T12:00:01Z",
    level: "WARN",
    source: "gpu-probe",
    message: "No active Colab or Kaggle tunnel attached. GPU telemetry unavailable.",
  },
];
