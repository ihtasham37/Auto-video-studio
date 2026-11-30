import {
  ProductionMode,
  ProjectLifecycleState,
  RuntimeConnectionState,
  RuntimeProvider,
} from "@/types/api";
import type { StatusTone } from "@/components/common/status-indicator";

export function formatShortDate(iso: string): string {
  try {
    return new Intl.DateTimeFormat("en-US", {
      month: "short",
      day: "numeric",
      year: "numeric",
    }).format(new Date(iso));
  } catch {
    return iso;
  }
}

export function formatTimestamp(iso: string): string {
  try {
    return new Intl.DateTimeFormat("en-US", {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    }).format(new Date(iso));
  } catch {
    return iso;
  }
}

export function getProductionModeLabel(mode: ProductionMode): string {
  switch (mode) {
    case ProductionMode.AI_VIDEO:
      return "AI Video";
    case ProductionMode.AI_CINEMATIC:
      return "AI Cinematic";
    case ProductionMode.STOCK_VIDEO:
      return "Stock Video";
    case ProductionMode.HYBRID:
      return "Hybrid";
  }
}

export function getProjectStatusDisplay(status: ProjectLifecycleState): {
  label: string;
  tone: StatusTone;
  progressTone: "default" | "success" | "warning" | "error";
} {
  switch (status) {
    case ProjectLifecycleState.COMPLETED:
      return { label: "Completed", tone: "nominal", progressTone: "success" };
    case ProjectLifecycleState.IN_PROGRESS:
      return { label: "Running", tone: "loading", progressTone: "default" };
    case ProjectLifecycleState.RECOVERABLE:
      return { label: "Recoverable", tone: "warning", progressTone: "warning" };
    case ProjectLifecycleState.FAILED:
      return { label: "Failed", tone: "error", progressTone: "error" };
    case ProjectLifecycleState.CONFIGURED:
      return { label: "Configured", tone: "neutral", progressTone: "default" };
    case ProjectLifecycleState.DRAFT:
    default:
      return { label: "Draft", tone: "neutral", progressTone: "default" };
  }
}

export function getRuntimeStateDisplay(
  state?: RuntimeConnectionState | string | null
): {
  label: string;
  tone: StatusTone;
} {
  switch (state) {
    case RuntimeConnectionState.CONNECTED:
      return { label: "Connected", tone: "nominal" };
    case RuntimeConnectionState.WAITING_FOR_PAIRING:
      return { label: "Waiting for Pairing", tone: "loading" };
    case RuntimeConnectionState.CONNECTING:
      return { label: "Connecting", tone: "loading" };
    case RuntimeConnectionState.RECONNECTING:
      return { label: "Reconnecting", tone: "warning" };
    case RuntimeConnectionState.DISCONNECTED:
      return { label: "Disconnected", tone: "neutral" };
    case RuntimeConnectionState.REVOKED:
      return { label: "Revoked", tone: "error" };
    case RuntimeConnectionState.EXPIRED:
      return { label: "Expired", tone: "warning" };
    case RuntimeConnectionState.ERROR:
      return { label: "Error", tone: "error" };
    case RuntimeConnectionState.NOT_CONNECTED:
    default:
      return { label: "Not Connected", tone: "neutral" };
  }
}

export function getRuntimeProviderLabel(
  provider?: RuntimeProvider | string | null
): string {
  switch (provider) {
    case RuntimeProvider.COLAB:
      return "Google Colab";
    case RuntimeProvider.KAGGLE:
      return "Kaggle Notebook";
    case RuntimeProvider.LOCAL:
      return "Local Host";
    case RuntimeProvider.NONE:
    default:
      return "None";
  }
}

export function formatDurationSeconds(totalSeconds: number): string {
  const secs = Math.max(0, Math.floor(totalSeconds));
  const hours = Math.floor(secs / 3600);
  const mins = Math.floor((secs % 3600) / 60);
  const rem = secs % 60;
  if (hours > 0) return `${hours}h ${mins}m ${rem}s`;
  if (mins > 0) return `${mins}m ${rem}s`;
  return `${rem}s`;
}

export function formatMemoryMb(mb: number | null | undefined): string {
  if (mb === null || mb === undefined) return "Unavailable";
  if (mb >= 1024) {
    return `${(mb / 1024).toFixed(1)} GB`;
  }
  return `${mb} MB`;
}

export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || bytes < 0) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(1)} KB`;
  const mb = kb / 1024;
  if (mb < 1024) return `${mb.toFixed(1)} MB`;
  return `${(mb / 1024).toFixed(2)} GB`;
}

export function getStageStatusDisplay(status: string): {
  label: string;
  tone: StatusTone;
} {
  switch (status) {
    case "completed":
      return { label: "Completed", tone: "nominal" };
    case "running":
      return { label: "Running", tone: "loading" };
    case "interrupted":
      return { label: "Interrupted", tone: "warning" };
    case "failed":
      return { label: "Failed", tone: "error" };
    case "skipped":
      return { label: "Skipped", tone: "neutral" };
    case "pending":
    default:
      return { label: "Pending", tone: "neutral" };
  }
}

export function getJobStatusDisplay(status: string): {
  label: string;
  tone: StatusTone;
} {
  switch (status) {
    case "completed":
      return { label: "Completed", tone: "nominal" };
    case "running":
      return { label: "Running", tone: "loading" };
    case "queued":
      return { label: "Queued", tone: "loading" };
    case "interrupted":
      return { label: "Interrupted", tone: "warning" };
    case "failed":
      return { label: "Failed", tone: "error" };
    case "cancelled":
    default:
      return { label: "Cancelled", tone: "neutral" };
  }
}

