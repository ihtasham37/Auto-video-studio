"use client";

import { ChangeEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clapperboard,
  Copy,
  Download,
  Eye,
  EyeOff,
  FileText,
  Film,
  Image as ImageIcon,
  Layers,
  Lock,
  Mic,
  Music,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
  Scissors,
  Sliders,
  Square,
  Subtitles,
  Trash2,
  Type,
  Unlock,
  Upload,
  Volume2,
  VolumeX,
  Wand2,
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
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { StatusIndicator } from "@/components/common/status-indicator";
import { useStudio } from "@/components/layout/studio-shell";
import {
  addEditorOverlayApi,
  addTimelineClipApi,
  BackendRequestError,
  buildEditorTimelineApi,
  cancelEditorRenderApi,
  deleteEditorOverlayApi,
  duplicateTimelineClipApi,
  extractRenderKeyframeApi,
  fetchEditorRenderJobApi,
  fetchEditorWorkspaceApi,
  generateEditorSubtitlesApi,
  previewEditorAudioMixApi,
  removeTimelineClipApi,
  restoreEditorTimelineVersionApi,
  retryEditorRenderApi,
  saveEditorTimelineVersionApi,
  setTimelineTransitionApi,
  splitTimelineClipApi,
  startEditorRenderApi,
  undoEditorTimelineApi,
  updateEditorAudioMixApi,
  updateEditorSubtitlesApi,
  updateEditorTimelineApi,
  updateEditorTrackApi,
  updateTimelineClipApi,
  uploadEditorAudioApi,
  uploadEditorSubtitlesApi,
  validateHttpUrl,
} from "@/lib/api-client";
import { formatBytes, formatTimestamp, getJobStatusDisplay } from "@/lib/formatters";
import type {
  AudioMixSettings,
  AudioPreviewResponse,
  EditorTimeline,
  EditorTrack,
  EditorWorkspace,
  RenderAsset,
  RenderJob,
  SubtitleCueItemRequest,
  TimelineClip,
} from "@/types/api";

interface ProjectEditorViewProps {
  projectId: string;
}

type InspectorTab = "clip" | "transitions" | "audio" | "subtitles" | "render";
type StagePreviewMode = "render" | "clip" | "audio_mix";

function formatTimecodeMs(ms: number): string {
  const safe = Math.max(0, Math.round(ms));
  const totalSeconds = Math.floor(safe / 1000);
  const tenths = Math.floor((safe % 1000) / 100);
  const mins = Math.floor(totalSeconds / 60);
  const secs = totalSeconds % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}.${tenths}`;
}

function resolveMediaUrl(apiBaseUrl: string, pathOrUrl: string | null | undefined): string {
  if (!pathOrUrl) return "";
  if (pathOrUrl.startsWith("http://") || pathOrUrl.startsWith("https://")) {
    return pathOrUrl;
  }
  try {
    const base = validateHttpUrl(apiBaseUrl);
    return `${base}${pathOrUrl.startsWith("/") ? pathOrUrl : `/${pathOrUrl}`}`;
  } catch {
    return pathOrUrl;
  }
}

const DEFAULT_AUDIO_MIX: AudioMixSettings = {
  master_volume: 1.0,
  narration_volume: 1.0,
  music_volume: 0.28,
  sfx_volume: 0.85,
  ducking_enabled: true,
  ducking_amount_db: -10.0,
  ducking_threshold: 0.02,
  ducking_attack_ms: 80,
  ducking_release_ms: 450,
  loudness_normalize: true,
  target_lufs: -14.0,
  peak_limit_db: -1.5,
};

export function ProjectEditorView({ projectId }: ProjectEditorViewProps) {
  const { apiBaseUrl, backend, refreshProjects, pushToast } = useStudio();

  const [workspace, setWorkspace] = useState<EditorWorkspace | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  // Selection & navigation state
  const [activeTab, setActiveTab] = useState<InspectorTab>("clip");
  const [previewMode, setPreviewMode] = useState<StagePreviewMode>("render");
  const [selectedClipId, setSelectedClipId] = useState<string>("");
  const [selectedRenderAssetId, setSelectedRenderAssetId] = useState<string>("");
  const [playheadMs, setPlayheadMs] = useState<number>(0);
  const [zoomPxPerSec, setZoomPxPerSec] = useState<number>(48);

  // Build Timeline Dialog / Options
  const [buildDialogOpen, setBuildDialogOpen] = useState(false);
  const [buildFitMode, setBuildFitMode] = useState("fit_pad");
  const [buildGenSubtitles, setBuildGenSubtitles] = useState(true);
  const [buildReplaceExisting, setBuildReplaceExisting] = useState(false);
  const [buildingTimeline, setBuildingTimeline] = useState(false);

  // Version checkpoint state
  const [checkpointNote, setCheckpointNote] = useState("Manual editor checkpoint");
  const [versionBusy, setVersionBusy] = useState(false);

  // Selected Clip Drafts
  const [clipLabel, setClipLabel] = useState("");
  const [clipInMs, setClipInMs] = useState(0);
  const [clipDurationMs, setClipDurationMs] = useState(3000);
  const [clipSpeed, setClipSpeed] = useState(1.0);
  const [clipVolume, setClipVolume] = useState(1.0);
  const [clipMuted, setClipMuted] = useState(false);
  const [clipLoop, setClipLoop] = useState(false);
  const [clipFitMode, setClipFitMode] = useState("fit_pad");
  const [clipFadeInMs, setClipFadeInMs] = useState(0);
  const [clipFadeOutMs, setClipFadeOutMs] = useState(0);
  const [fxBrightness, setFxBrightness] = useState(0.0);
  const [fxContrast, setFxContrast] = useState(1.0);
  const [fxSaturation, setFxSaturation] = useState(1.0);
  const [fxBlur, setFxBlur] = useState(0.0);
  const [fxSharpen, setFxSharpen] = useState(0.0);
  const [fxVignette, setFxVignette] = useState(false);
  const [splitOffsetMs, setSplitOffsetMs] = useState(1500);
  const [clipBusy, setClipBusy] = useState(false);

  // Add Media Asset to Track
  const [addAssetId, setAddAssetId] = useState("");
  const [addTrackType, setAddTrackType] = useState("video");
  const [addingAsset, setAddingAsset] = useState(false);

  // Transition Controls
  const [transFromClipId, setTransFromClipId] = useState("");
  const [transToClipId, setTransToClipId] = useState("");
  const [transType, setTransType] = useState("crossfade");
  const [transDurationMs, setTransDurationMs] = useState(600);
  const [transBusy, setTransBusy] = useState(false);

  // Audio Mix & Upload Controls
  const [audioMix, setAudioMix] = useState<AudioMixSettings>(DEFAULT_AUDIO_MIX);
  const [audioBusy, setAudioBusy] = useState(false);
  const [audioPreview, setAudioPreview] = useState<AudioPreviewResponse | null>(null);
  const [uploadRole, setUploadRole] = useState("music");
  const [uploadLoop, setUploadLoop] = useState(true);
  const [uploadVolume, setUploadVolume] = useState(0.35);
  const [uploadingAudio, setUploadingAudio] = useState(false);
  const audioFileRef = useRef<HTMLInputElement | null>(null);

  // Subtitles & Text Overlays Controls
  const [subtitleMode, setSubtitleMode] = useState("soft_subtitles");
  const [rawSubtitleText, setRawSubtitleText] = useState("");
  const [draftCues, setDraftCues] = useState<SubtitleCueItemRequest[]>([]);
  const [subtitleBusy, setSubtitleBusy] = useState(false);
  const subtitleFileRef = useRef<HTMLInputElement | null>(null);

  const [overlayText, setOverlayText] = useState("Chapter Title");
  const [overlayStartMs, setOverlayStartMs] = useState(0);
  const [overlayEndMs, setOverlayEndMs] = useState(4000);
  const [overlayPosition, setOverlayPosition] = useState("bottom_center");
  const [overlayFontSize, setOverlayFontSize] = useState(42);
  const [overlayFontColor, setOverlayFontColor] = useState("#FFFFFF");
  const [overlayBgColor, setOverlayBgColor] = useState("#000000");
  const [overlayBox, setOverlayBox] = useState(true);
  const [overlayOpacity, setOverlayOpacity] = useState(1.0);
  const [overlayBusy, setOverlayBusy] = useState(false);

  // Export & Render Controls
  const [renderProfileId, setRenderProfileId] = useState("youtube_landscape_1080p");
  const [renderQuality, setRenderQuality] = useState("standard");
  const [renderSubtitleOverride, setRenderSubtitleOverride] = useState("");
  const [renderCustomWidth, setRenderCustomWidth] = useState(1920);
  const [renderCustomHeight, setRenderCustomHeight] = useState(1080);
  const [renderCustomFps, setRenderCustomFps] = useState(30);
  const [renderCustomAspect, setRenderCustomAspect] = useState("16:9");
  const [renderTarget, setRenderTarget] = useState<"local" | "worker">("local");
  const [activeRenderJob, setActiveRenderJob] = useState<RenderJob | null>(null);
  const [renderBusy, setRenderBusy] = useState(false);
  const [extractingFrameId, setExtractingFrameId] = useState<string | null>(null);

  const pollTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const timeline: EditorTimeline | null = workspace?.timeline ?? null;
  const catalog = workspace?.catalog ?? null;

  const videoClips = useMemo(() => {
    const track = timeline?.tracks.find((t) => t.track_type === "video");
    return track?.clips ?? [];
  }, [timeline]);

  const allClips = useMemo(() => {
    if (!timeline) return [];
    return timeline.tracks.flatMap((t) => t.clips);
  }, [timeline]);

  const selectedClip: TimelineClip | null = useMemo(() => {
    if (allClips.length === 0) return null;
    return allClips.find((c) => c.clip_id === selectedClipId) ?? allClips[0];
  }, [allClips, selectedClipId]);

  const activeRenderAsset: RenderAsset | null = useMemo(() => {
    const assets = workspace?.render_assets ?? [];
    if (assets.length === 0) return null;
    return (
      assets.find((a) => a.render_asset_id === selectedRenderAssetId) ??
      assets.find((a) => a.is_latest) ??
      assets[0]
    );
  }, [selectedRenderAssetId, workspace?.render_assets]);

  const syncFromTimeline = useCallback((tl: EditorTimeline | null) => {
    if (!tl) return;
    setAudioMix(tl.audio_mix);
    setSubtitleMode(tl.subtitle_mode || "soft_subtitles");
    setDraftCues(
      tl.subtitles.map((c) => ({
        cue_id: c.cue_id,
        start_ms: c.start_ms,
        end_ms: c.end_ms,
        text: c.text,
        timing_source: c.timing_source,
      }))
    );
    const vClips = tl.tracks.find((t) => t.track_type === "video")?.clips ?? [];
    if (vClips.length >= 2) {
      setTransFromClipId((prev) =>
        vClips.some((c) => c.clip_id === prev) ? prev : vClips[0].clip_id
      );
      setTransToClipId((prev) =>
        vClips.some((c) => c.clip_id === prev) ? prev : vClips[1].clip_id
      );
    }
  }, []);

  const syncClipDrafts = useCallback((clip: TimelineClip | null) => {
    if (!clip) return;
    setClipLabel(clip.label);
    setClipInMs(clip.in_point_ms);
    setClipDurationMs(clip.duration_ms);
    setClipSpeed(clip.speed);
    setClipVolume(clip.volume);
    setClipMuted(clip.muted);
    setClipLoop(clip.loop_enabled);
    setClipFitMode(clip.fit_mode || "fit_pad");
    setClipFadeInMs(clip.fade_in_ms);
    setClipFadeOutMs(clip.fade_out_ms);
    setFxBrightness(clip.effects?.brightness ?? 0.0);
    setFxContrast(clip.effects?.contrast ?? 1.0);
    setFxSaturation(clip.effects?.saturation ?? 1.0);
    setFxBlur(clip.effects?.blur ?? 0.0);
    setFxSharpen(clip.effects?.sharpen ?? 0.0);
    setFxVignette(Boolean(clip.effects?.vignette));
    setSplitOffsetMs(Math.max(100, Math.floor(clip.duration_ms / 2)));
  }, []);

  const loadWorkspace = useCallback(async () => {
    setLoading(true);
    setErrorBanner(null);
    try {
      const resp = await fetchEditorWorkspaceApi(apiBaseUrl, projectId);
      setWorkspace(resp.data);
      syncFromTimeline(resp.data.timeline);
      if (resp.data.media_library.length > 0 && !addAssetId) {
        setAddAssetId(resp.data.media_library[0].asset_id);
      }
      if (resp.data.render_assets.length > 0) {
        setPreviewMode((prev) => (prev === "clip" ? prev : "render"));
      }
      const runningJob =
        resp.data.render_jobs.find(
          (j) => j.status === "queued" || j.status === "running"
        ) ??
        resp.data.render_jobs[0] ??
        null;
      setActiveRenderJob(runningJob);
    } catch (error) {
      setErrorBanner(
        error instanceof BackendRequestError
          ? error.message
          : "Unable to load Video Editor workspace."
      );
    } finally {
      setLoading(false);
    }
  }, [addAssetId, apiBaseUrl, projectId, syncFromTimeline]);

  useEffect(() => {
    void loadWorkspace();
    return () => {
      if (pollTimerRef.current) clearTimeout(pollTimerRef.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [apiBaseUrl, projectId]);

  useEffect(() => {
    syncClipDrafts(selectedClip);
  }, [selectedClip, syncClipDrafts]);

  const pollRenderJob = useCallback(
    async (jobId: string) => {
      if (pollTimerRef.current) clearTimeout(pollTimerRef.current);
      try {
        const resp = await fetchEditorRenderJobApi(apiBaseUrl, projectId, jobId);
        setActiveRenderJob(resp.data);
        if (resp.data.status === "queued" || resp.data.status === "running") {
          pollTimerRef.current = setTimeout(() => void pollRenderJob(jobId), 1500);
          return;
        }
        setRenderBusy(false);
        await Promise.all([loadWorkspace(), refreshProjects()]);
        if (resp.data.status === "completed") {
          setPreviewMode("render");
          if (resp.data.output_render_asset_id) {
            setSelectedRenderAssetId(resp.data.output_render_asset_id);
          }
          pushToast(
            "Video render completed",
            `Validated MP4 saved (${resp.data.profile_id}).`,
            "success"
          );
        } else if (resp.data.status === "cancelled") {
          pushToast("Render cancelled", "Video render stopped safely.", "info");
        } else if (resp.data.status === "failed") {
          pushToast(
            "Render failed",
            resp.data.error_message || "FFmpeg render failed.",
            "error"
          );
        }
      } catch (error) {
        setRenderBusy(false);
        setErrorBanner(
          error instanceof BackendRequestError
            ? error.message
            : "Render status polling failed."
        );
      }
    },
    [apiBaseUrl, loadWorkspace, projectId, pushToast, refreshProjects]
  );

  // Auto-resume polling if workspace loaded while a render job is active
  useEffect(() => {
    if (
      activeRenderJob &&
      (activeRenderJob.status === "queued" || activeRenderJob.status === "running")
    ) {
      setRenderBusy(true);
      pollTimerRef.current = setTimeout(
        () => void pollRenderJob(activeRenderJob.render_job_id),
        1500
      );
    }
    return () => {
      if (pollTimerRef.current) clearTimeout(pollTimerRef.current);
    };
  }, [activeRenderJob?.render_job_id, activeRenderJob?.status, pollRenderJob]);

  const applyTimelineResponse = useCallback(
    (tl: EditorTimeline) => {
      setWorkspace((prev) => (prev ? { ...prev, timeline: tl } : prev));
      syncFromTimeline(tl);
    },
    [syncFromTimeline]
  );

  const handleBuildTimeline = async () => {
    setBuildingTimeline(true);
    setErrorBanner(null);
    try {
      const resp = await buildEditorTimelineApi(apiBaseUrl, projectId, {
        replace_existing: buildReplaceExisting,
        fit_mode: buildFitMode,
        generate_estimated_subtitles: buildGenSubtitles,
      });
      setBuildDialogOpen(false);
      await loadWorkspace();
      const clips = resp.data.tracks.flatMap((t) => t.clips);
      if (clips.length > 0) setSelectedClipId(clips[0].clip_id);
      pushToast(
        "Timeline assembled",
        `Built timeline v${resp.data.current_version} (${formatTimecodeMs(resp.data.duration_ms)}).`,
        "success"
      );
    } catch (error) {
      const msg =
        error instanceof BackendRequestError ? error.message : "Failed to assemble timeline.";
      setErrorBanner(msg);
      pushToast("Timeline build failed", msg, "error");
    } finally {
      setBuildingTimeline(false);
    }
  };

  const handleUndo = async () => {
    setVersionBusy(true);
    try {
      const resp = await undoEditorTimelineApi(apiBaseUrl, projectId);
      applyTimelineResponse(resp.data);
      pushToast("Reverted timeline", `Restored v${resp.data.current_version}.`, "success");
    } catch (error) {
      pushToast(
        "Undo failed",
        error instanceof BackendRequestError ? error.message : "Nothing to undo.",
        "error"
      );
    } finally {
      setVersionBusy(false);
    }
  };

  const handleSaveVersion = async () => {
    setVersionBusy(true);
    try {
      const resp = await saveEditorTimelineVersionApi(
        apiBaseUrl,
        projectId,
        checkpointNote.trim() || "Manual timeline checkpoint"
      );
      applyTimelineResponse(resp.data);
      pushToast("Checkpoint saved", `Saved timeline v${resp.data.current_version}.`, "success");
    } catch (error) {
      pushToast(
        "Save failed",
        error instanceof BackendRequestError ? error.message : "Failed to save checkpoint.",
        "error"
      );
    } finally {
      setVersionBusy(false);
    }
  };

  const handleRestoreVersion = async (versionNumber: number) => {
    if (!Number.isFinite(versionNumber) || versionNumber <= 0) return;
    setVersionBusy(true);
    try {
      const resp = await restoreEditorTimelineVersionApi(
        apiBaseUrl,
        projectId,
        versionNumber
      );
      applyTimelineResponse(resp.data);
      pushToast("Version restored", `Restored v${versionNumber}.`, "success");
    } catch (error) {
      pushToast(
        "Restore failed",
        error instanceof BackendRequestError ? error.message : "Failed to restore version.",
        "error"
      );
    } finally {
      setVersionBusy(false);
    }
  };

  const handleToggleTrackFlag = async (
    track: EditorTrack,
    patch: { muted?: boolean; visible?: boolean; locked?: boolean }
  ) => {
    try {
      const resp = await updateEditorTrackApi(apiBaseUrl, projectId, track.track_id, patch);
      applyTimelineResponse(resp.data);
    } catch (error) {
      pushToast(
        "Track update failed",
        error instanceof BackendRequestError ? error.message : "Failed.",
        "error"
      );
    }
  };

  const handleApplyClipChanges = async () => {
    if (!selectedClip) return;
    setClipBusy(true);
    try {
      const resp = await updateTimelineClipApi(apiBaseUrl, projectId, selectedClip.clip_id, {
        label: clipLabel.trim() || selectedClip.label,
        in_point_ms: clipInMs,
        duration_ms: clipDurationMs,
        speed: clipSpeed,
        volume: clipVolume,
        muted: clipMuted,
        loop_enabled: clipLoop,
        fit_mode: clipFitMode,
        fade_in_ms: clipFadeInMs,
        fade_out_ms: clipFadeOutMs,
        effects: {
          brightness: fxBrightness,
          contrast: fxContrast,
          saturation: fxSaturation,
          blur: fxBlur,
          sharpen: fxSharpen,
          vignette: fxVignette,
          fade_in_ms: clipFadeInMs,
          fade_out_ms: clipFadeOutMs,
          fit_mode: clipFitMode,
        },
      });
      applyTimelineResponse(resp.data);
      pushToast("Clip updated", `Updated "${clipLabel || selectedClip.label}".`, "success");
    } catch (error) {
      pushToast(
        "Clip update failed",
        error instanceof BackendRequestError ? error.message : "Invalid clip edit.",
        "error"
      );
    } finally {
      setClipBusy(false);
    }
  };

  const handleReorderClip = async (clip: TimelineClip, delta: -1 | 1) => {
    const nextIndex = Math.max(0, clip.position_index + delta);
    if (nextIndex === clip.position_index) return;
    setClipBusy(true);
    try {
      const resp = await updateTimelineClipApi(apiBaseUrl, projectId, clip.clip_id, {
        position_index: nextIndex,
      });
      applyTimelineResponse(resp.data);
    } catch (error) {
      pushToast(
        "Reorder failed",
        error instanceof BackendRequestError ? error.message : "Cannot move clip.",
        "error"
      );
    } finally {
      setClipBusy(false);
    }
  };

  const handleSplitClip = async () => {
    if (!selectedClip) return;
    setClipBusy(true);
    try {
      const resp = await splitTimelineClipApi(apiBaseUrl, projectId, selectedClip.clip_id, {
        split_offset_ms: splitOffsetMs,
      });
      applyTimelineResponse(resp.data);
      pushToast("Clip split", "Created two non-destructive segments.", "success");
    } catch (error) {
      pushToast(
        "Split failed",
        error instanceof BackendRequestError ? error.message : "Invalid split offset.",
        "error"
      );
    } finally {
      setClipBusy(false);
    }
  };

  const handleDuplicateClip = async () => {
    if (!selectedClip) return;
    setClipBusy(true);
    try {
      const resp = await duplicateTimelineClipApi(apiBaseUrl, projectId, selectedClip.clip_id);
      applyTimelineResponse(resp.data);
      pushToast("Clip duplicated", `Duplicated "${selectedClip.label}".`, "success");
    } catch (error) {
      pushToast(
        "Duplicate failed",
        error instanceof BackendRequestError ? error.message : "Failed.",
        "error"
      );
    } finally {
      setClipBusy(false);
    }
  };

  const handleRemoveClip = async (clipId?: string) => {
    const targetId = clipId || selectedClip?.clip_id;
    if (!targetId) return;
    setClipBusy(true);
    try {
      const resp = await removeTimelineClipApi(apiBaseUrl, projectId, targetId);
      applyTimelineResponse(resp.data);
      if (selectedClipId === targetId) setSelectedClipId("");
      pushToast("Clip removed", "Removed clip and reflowed track.", "success");
    } catch (error) {
      pushToast(
        "Remove failed",
        error instanceof BackendRequestError ? error.message : "Cannot remove clip.",
        "error"
      );
    } finally {
      setClipBusy(false);
    }
  };

  const handleAddMediaAsset = async () => {
    if (!addAssetId) return;
    setAddingAsset(true);
    try {
      const resp = await addTimelineClipApi(apiBaseUrl, projectId, {
        asset_id: addAssetId,
        track_type: addTrackType,
        start_ms: playheadMs,
        fit_mode: clipFitMode,
      });
      applyTimelineResponse(resp.data);
      pushToast("Asset added", `Added clip to ${addTrackType} track.`, "success");
    } catch (error) {
      pushToast(
        "Add clip failed",
        error instanceof BackendRequestError ? error.message : "Unable to add asset.",
        "error"
      );
    } finally {
      setAddingAsset(false);
    }
  };

  const handleSetTransition = async () => {
    if (!transFromClipId || !transToClipId) return;
    setTransBusy(true);
    try {
      const resp = await setTimelineTransitionApi(apiBaseUrl, projectId, {
        from_clip_id: transFromClipId,
        to_clip_id: transToClipId,
        transition_type: transType,
        duration_ms: transType === "cut" ? 0 : transDurationMs,
      });
      applyTimelineResponse(resp.data);
      pushToast("Transition applied", `Set ${transType} (${transDurationMs}ms).`, "success");
    } catch (error) {
      pushToast(
        "Transition invalid",
        error instanceof BackendRequestError ? error.message : "Cannot set transition.",
        "error"
      );
    } finally {
      setTransBusy(false);
    }
  };

  const handleSaveAudioMix = async () => {
    setAudioBusy(true);
    try {
      const resp = await updateEditorAudioMixApi(apiBaseUrl, projectId, audioMix);
      applyTimelineResponse(resp.data);
      pushToast("Audio mix saved", "Updated track levels, ducking, and loudness settings.", "success");
    } catch (error) {
      pushToast(
        "Save failed",
        error instanceof BackendRequestError ? error.message : "Failed to update audio mix.",
        "error"
      );
    } finally {
      setAudioBusy(false);
    }
  };

  const handlePreviewAudioMix = async () => {
    setAudioBusy(true);
    try {
      const resp = await previewEditorAudioMixApi(apiBaseUrl, projectId);
      setAudioPreview(resp.data);
      setPreviewMode("audio_mix");
      pushToast("Audio mix preview ready", "Play mixed narration & underscore track above.", "success");
    } catch (error) {
      pushToast(
        "Audio preview failed",
        error instanceof BackendRequestError ? error.message : "FFmpeg audio mix failed.",
        "error"
      );
    } finally {
      setAudioBusy(false);
    }
  };

  const handleUploadAudioFile = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadingAudio(true);
    try {
      const resp = await uploadEditorAudioApi(apiBaseUrl, projectId, file, {
        role: uploadRole,
        addToTimeline: true,
        loopEnabled: uploadLoop,
        volume: uploadVolume,
      });
      setWorkspace(resp.data);
      syncFromTimeline(resp.data.timeline);
      pushToast("Audio uploaded", `Added "${file.name}" to ${uploadRole} track.`, "success");
    } catch (error) {
      pushToast(
        "Audio upload failed",
        error instanceof BackendRequestError ? error.message : "Invalid audio file.",
        "error"
      );
    } finally {
      setUploadingAudio(false);
      if (audioFileRef.current) audioFileRef.current.value = "";
    }
  };

  const handleUploadSubtitleFile = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const text = await file.text();
    setRawSubtitleText(text);
    if (subtitleFileRef.current) subtitleFileRef.current.value = "";
  };

  const handleImportSubtitleText = async () => {
    if (!rawSubtitleText.trim()) return;
    setSubtitleBusy(true);
    try {
      const resp = await uploadEditorSubtitlesApi(apiBaseUrl, projectId, {
        raw_text: rawSubtitleText,
        subtitle_mode: subtitleMode,
      });
      applyTimelineResponse(resp.data);
      pushToast(
        "Subtitles imported",
        `Parsed ${resp.data.subtitles.length} cues.`,
        "success"
      );
    } catch (error) {
      pushToast(
        "Subtitle import failed",
        error instanceof BackendRequestError ? error.message : "Invalid SRT or WebVTT format.",
        "error"
      );
    } finally {
      setSubtitleBusy(false);
    }
  };

  const handleGenerateSubtitles = async () => {
    setSubtitleBusy(true);
    try {
      const resp = await generateEditorSubtitlesApi(apiBaseUrl, projectId, {
        subtitle_mode: subtitleMode,
      });
      applyTimelineResponse(resp.data);
      pushToast(
        "Estimated subtitles generated",
        `Generated ${resp.data.subtitles.length} script-aligned cues (marked estimated_from_script).`,
        "success"
      );
    } catch (error) {
      pushToast(
        "Generation failed",
        error instanceof BackendRequestError ? error.message : "Unable to generate cues.",
        "error"
      );
    } finally {
      setSubtitleBusy(false);
    }
  };

  const handleSaveSubtitles = async () => {
    setSubtitleBusy(true);
    try {
      const resp = await updateEditorSubtitlesApi(apiBaseUrl, projectId, {
        subtitle_mode: subtitleMode,
        cues: draftCues,
      });
      applyTimelineResponse(resp.data);
      pushToast("Subtitles saved", `Saved ${resp.data.subtitles.length} cues.`, "success");
    } catch (error) {
      pushToast(
        "Subtitle save failed",
        error instanceof BackendRequestError ? error.message : "Invalid subtitle timing.",
        "error"
      );
    } finally {
      setSubtitleBusy(false);
    }
  };

  const handleUpdateTimelineSubtitleMode = async (mode: string) => {
    setSubtitleMode(mode);
    if (!timeline) return;
    try {
      const resp = await updateEditorTimelineApi(apiBaseUrl, projectId, {
        subtitle_mode: mode,
        change_note: `Set subtitle render mode to ${mode}`,
      });
      applyTimelineResponse(resp.data);
    } catch {
      // Saved on explicit Save Subtitles or Render start
    }
  };

  const handleAddOverlay = async () => {
    if (!overlayText.trim()) return;
    setOverlayBusy(true);
    try {
      const resp = await addEditorOverlayApi(apiBaseUrl, projectId, {
        text: overlayText.trim(),
        start_ms: overlayStartMs,
        end_ms: Math.max(overlayStartMs + 200, overlayEndMs),
        position_preset: overlayPosition,
        font_size: overlayFontSize,
        font_color: overlayFontColor,
        bg_color: overlayBgColor,
        box_enabled: overlayBox,
        opacity: overlayOpacity,
      });
      applyTimelineResponse(resp.data);
      pushToast("Text overlay added", `Added "${overlayText.trim()}".`, "success");
    } catch (error) {
      pushToast(
        "Overlay failed",
        error instanceof BackendRequestError ? error.message : "Failed to add text overlay.",
        "error"
      );
    } finally {
      setOverlayBusy(false);
    }
  };

  const handleDeleteOverlay = async (overlayId: string) => {
    setOverlayBusy(true);
    try {
      const resp = await deleteEditorOverlayApi(apiBaseUrl, projectId, overlayId);
      applyTimelineResponse(resp.data);
    } catch (error) {
      pushToast(
        "Delete failed",
        error instanceof BackendRequestError ? error.message : "Failed to remove overlay.",
        "error"
      );
    } finally {
      setOverlayBusy(false);
    }
  };

  const handleStartRender = async () => {
    setRenderBusy(true);
    setErrorBanner(null);
    try {
      const resp = await startEditorRenderApi(apiBaseUrl, projectId, {
        profile_id: renderProfileId,
        quality_preset: renderQuality,
        subtitle_mode: renderSubtitleOverride || null,
        custom_width: renderProfileId === "custom" ? renderCustomWidth : null,
        custom_height: renderProfileId === "custom" ? renderCustomHeight : null,
        custom_fps: renderProfileId === "custom" ? renderCustomFps : null,
        custom_aspect_ratio: renderProfileId === "custom" ? renderCustomAspect : null,
        execution_target: renderTarget,
      });
      setActiveRenderJob(resp.data);
      pushToast("Render started", `Queued ${renderProfileId} (${renderQuality}).`, "info");
      if (resp.data.status === "queued" || resp.data.status === "running") {
        void pollRenderJob(resp.data.render_job_id);
      } else {
        setRenderBusy(false);
        await loadWorkspace();
      }
    } catch (error) {
      setRenderBusy(false);
      const msg =
        error instanceof BackendRequestError ? error.message : "Unable to start render.";
      setErrorBanner(msg);
      pushToast("Render rejected", msg, "error");
    }
  };

  const handleCancelRender = async () => {
    if (!activeRenderJob) return;
    try {
      const resp = await cancelEditorRenderApi(
        apiBaseUrl,
        projectId,
        activeRenderJob.render_job_id
      );
      setActiveRenderJob(resp.data);
      pushToast("Cancellation requested", "Stopping render safely...", "info");
    } catch (error) {
      pushToast(
        "Cancel failed",
        error instanceof BackendRequestError ? error.message : "Failed.",
        "error"
      );
    }
  };

  const handleRetryRender = async (renderJobId: string) => {
    setRenderBusy(true);
    try {
      const resp = await retryEditorRenderApi(apiBaseUrl, projectId, renderJobId);
      setActiveRenderJob(resp.data);
      void pollRenderJob(resp.data.render_job_id);
    } catch (error) {
      setRenderBusy(false);
      pushToast(
        "Retry failed",
        error instanceof BackendRequestError ? error.message : "Failed to retry render.",
        "error"
      );
    }
  };

  const handleExtractKeyframe = async (asset: RenderAsset) => {
    setExtractingFrameId(asset.render_asset_id);
    try {
      const ts = Math.max(0.5, Math.min(asset.duration_ms / 2000, 3.0));
      const resp = await extractRenderKeyframeApi(
        apiBaseUrl,
        projectId,
        asset.render_asset_id,
        Number(ts.toFixed(1))
      );
      pushToast(
        "Keyframe extracted",
        `Extracted ${String(resp.data.width ?? "?")}x${String(resp.data.height ?? "?")} frame for Phase 10 handoff.`,
        "success"
      );
      await loadWorkspace();
    } catch (error) {
      pushToast(
        "Extraction failed",
        error instanceof BackendRequestError ? error.message : "FFmpeg frame extract failed.",
        "error"
      );
    } finally {
      setExtractingFrameId(null);
    }
  };

  const ffmpegReady = Boolean(catalog?.ffmpeg_available && catalog?.ffprobe_available);
  const runtimeConnected = Boolean(backend.runtimeStatus?.connected);
  const timelineTotalMs = Math.max(timeline?.duration_ms ?? 10000, 10000);
  const timelineWidthPx = Math.max(720, Math.ceil((timelineTotalMs / 1000) * zoomPxPerSec) + 80);

  const narrationWarnings = useMemo(
    () =>
      (timeline?.narration_sync_report ?? []).filter(
        (item) => item.status !== "aligned"
      ),
    [timeline?.narration_sync_report]
  );

  const adjacentClipPairs = useMemo(() => {
    const pairs: Array<{ from: TimelineClip; to: TimelineClip }> = [];
    for (let i = 0; i < videoClips.length - 1; i += 1) {
      pairs.push({ from: videoClips[i], to: videoClips[i + 1] });
    }
    return pairs;
  }, [videoClips]);

  if (loading && !workspace) {
    return (
      <Card glass>
        <CardContent className="py-16 text-center space-y-2">
          <RefreshCw className="h-6 w-6 animate-spin text-cyan-400 mx-auto" aria-hidden="true" />
          <p className="text-sm text-slate-300">Loading Video Editor Studio...</p>
        </CardContent>
      </Card>
    );
  }

  return (
    <div className="space-y-6">
      {/* Studio Header */}
      <div className="flex flex-col gap-4 xl:flex-row xl:items-center xl:justify-between">
        <div className="space-y-1.5 min-w-0">
          <div className="flex flex-wrap items-center gap-3 text-xs text-slate-400">
            <Link
              href={`/projects/${encodeURIComponent(projectId)}`}
              className="inline-flex items-center gap-1.5 hover:text-cyan-300 transition-colors"
            >
              <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Project Overview</span>
            </Link>
            <span aria-hidden="true">·</span>
            <span className="truncate text-slate-300 font-medium">
              {workspace?.project_name ?? projectId}
            </span>
            {timeline && (
              <>
                <span aria-hidden="true">·</span>
                <span className="font-mono tabular-nums text-slate-400">
                  v{timeline.current_version} · {timeline.width}x{timeline.height} ·{" "}
                  {timeline.fps} fps
                </span>
              </>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <h2 className="text-2xl font-semibold tracking-tight text-slate-100">
              Video Editor Studio
            </h2>
            <StatusIndicator
              tone={ffmpegReady ? "nominal" : "warning"}
              label={
                ffmpegReady
                  ? catalog?.ffmpeg_version
                    ? `FFmpeg Ready (${catalog.ffmpeg_version})`
                    : "FFmpeg Ready"
                  : "FFmpeg Unavailable"
              }
            />
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <Button
            variant="outline"
            size="sm"
            onClick={() => void loadWorkspace()}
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
            onClick={() => {
              setBuildReplaceExisting(Boolean(timeline));
              setBuildDialogOpen(true);
            }}
            disabled={buildingTimeline}
          >
            <Clapperboard className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{timeline ? "Rebuild Timeline" : "Build Timeline"}</span>
          </Button>

          {timeline && (
            <>
              <Button
                variant="outline"
                size="sm"
                onClick={() => void handleUndo()}
                disabled={versionBusy || timeline.current_version <= 1}
              >
                <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Undo</span>
              </Button>

              <Input
                aria-label="Timeline checkpoint note"
                value={checkpointNote}
                onChange={(e) => setCheckpointNote(e.target.value)}
                placeholder="Checkpoint note"
                className="h-9 w-40 text-xs"
              />
              <Button
                variant="outline"
                size="sm"
                onClick={() => void handleSaveVersion()}
                disabled={versionBusy}
              >
                <Save className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Checkpoint</span>
              </Button>

              {timeline.versions.length > 0 && (
                <Select
                  aria-label="Restore saved timeline version"
                  className="h-9 w-40 text-xs"
                  value={String(timeline.current_version)}
                  onChange={(e) => void handleRestoreVersion(Number(e.target.value))}
                  disabled={versionBusy}
                >
                  {timeline.versions.map((ver) => (
                    <option key={ver.version_id} value={String(ver.version_number)}>
                      v{ver.version_number}: {ver.change_note.slice(0, 22)}
                    </option>
                  ))}
                </Select>
              )}
            </>
          )}

          <Link href={`/projects/${encodeURIComponent(projectId)}/script`}>
            <Button variant="outline" size="sm">
              <FileText className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Script</span>
            </Button>
          </Link>
          <Link href={`/projects/${encodeURIComponent(projectId)}/voice`}>
            <Button variant="outline" size="sm">
              <Mic className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Voice</span>
            </Button>
          </Link>
          <Link href={`/projects/${encodeURIComponent(projectId)}/visual`}>
            <Button variant="outline" size="sm">
              <Film className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Visual</span>
            </Button>
          </Link>
        </div>
      </div>

      {/* Honest FFmpeg / Error Notices */}
      {catalog && !ffmpegReady && (
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-xs text-amber-200 flex items-start gap-2.5">
          <AlertTriangle className="h-4 w-4 text-amber-400 shrink-0 mt-0.5" aria-hidden="true" />
          <div>
            <p className="font-medium text-amber-100">
              FFmpeg / FFprobe binaries not detected on backend host
            </p>
            <p className="text-amber-200/85 mt-0.5">
              Timeline editing remains available, or dispatch renders to a connected Colab/Kaggle
              worker runtime with FFmpeg installed.
            </p>
          </div>
        </div>
      )}

      {errorBanner && (
        <div className="rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-xs text-red-200 flex items-start gap-2.5">
          <AlertTriangle className="h-4 w-4 text-red-400 shrink-0 mt-0.5" aria-hidden="true" />
          <p className="break-words">{errorBanner}</p>
        </div>
      )}

      {/* Empty Timeline Onboarding State */}
      {!timeline ? (
        <Card glass>
          <CardContent className="py-14 text-center space-y-4">
            <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-lg border border-border bg-slate-900 text-cyan-400">
              <Clapperboard className="h-6 w-6" aria-hidden="true" />
            </div>
            <div className="space-y-1 max-w-lg mx-auto">
              <h3 className="text-base font-semibold text-slate-100">
                No Editor Timeline Assembled Yet
              </h3>
              <p className="text-sm text-slate-400">
                Assemble a synchronized multi-track timeline automatically from your validated
                Phase 8 scene clips/images and Phase 7 narration audio.
              </p>
            </div>
            <div className="flex flex-wrap items-center justify-center gap-3">
              <Button
                onClick={() => {
                  setBuildReplaceExisting(false);
                  setBuildDialogOpen(true);
                }}
              >
                <Clapperboard className="h-4 w-4" aria-hidden="true" />
                <span>Assemble Initial Timeline</span>
              </Button>
              <Link href={`/projects/${encodeURIComponent(projectId)}/visual`}>
                <Button variant="outline">
                  <Film className="h-4 w-4" aria-hidden="true" />
                  <span>Review Visual Scenes</span>
                </Button>
              </Link>
            </div>
          </CardContent>
        </Card>
      ) : (
        <>
          {/* Top Stage: Preview Player (left 7 cols) + Inspector Tabs (right 5 cols) */}
          <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
            {/* Preview Stage + Sync Summary */}
            <div className="xl:col-span-7 space-y-4">
              <Card glass>
                <CardHeader className="pb-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <CardTitle className="text-base">Preview Monitor</CardTitle>
                      <CardDescription className="text-xs font-mono tabular-nums">
                        Playhead {formatTimecodeMs(playheadMs)} /{" "}
                        {formatTimecodeMs(timeline.duration_ms)} · {timeline.aspect_ratio} ·{" "}
                        {timeline.subtitle_mode}
                      </CardDescription>
                    </div>
                    <div
                      role="tablist"
                      aria-label="Preview monitor source"
                      className="flex items-center gap-1 rounded-md border border-border bg-slate-950/60 p-1"
                    >
                      {(
                        [
                          { id: "render", label: "Master Render" },
                          { id: "clip", label: "Selected Clip" },
                          { id: "audio_mix", label: "Audio Mix" },
                        ] as const
                      ).map((mode) => (
                        <button
                          key={mode.id}
                          type="button"
                          role="tab"
                          aria-selected={previewMode === mode.id}
                          onClick={() => setPreviewMode(mode.id)}
                          className={`rounded px-2.5 py-1 text-xs font-medium whitespace-nowrap shrink-0 cursor-pointer transition-colors ${
                            previewMode === mode.id
                              ? "bg-primary text-primary-foreground"
                              : "text-slate-400 hover:text-slate-100"
                          }`}
                        >
                          {mode.label}
                        </button>
                      ))}
                    </div>
                  </div>
                </CardHeader>

                <CardContent className="space-y-4">
                  <div className="rounded-lg border border-border bg-black/80 overflow-hidden aspect-video flex items-center justify-center">
                    {previewMode === "render" ? (
                      activeRenderAsset ? (
                        <video
                          key={activeRenderAsset.render_asset_id}
                          controls
                          preload="metadata"
                          className="h-full w-full object-contain"
                          src={resolveMediaUrl(apiBaseUrl, activeRenderAsset.download_url)}
                        />
                      ) : (
                        <div className="p-6 text-center space-y-2">
                          <Film className="h-8 w-8 text-slate-600 mx-auto" aria-hidden="true" />
                          <p className="text-sm text-slate-300 font-medium">
                            No rendered master MP4 yet
                          </p>
                          <p className="text-xs text-slate-500">
                            Use the Export & Render tab or switch to Selected Clip to inspect scenes.
                          </p>
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => setActiveTab("render")}
                          >
                            Go to Export & Render
                          </Button>
                        </div>
                      )
                    ) : previewMode === "clip" ? (
                      selectedClip && selectedClip.download_url ? (
                        selectedClip.source_type === "image" ? (
                          <img
                            src={resolveMediaUrl(apiBaseUrl, selectedClip.download_url)}
                            alt={selectedClip.label}
                            referrerPolicy="no-referrer"
                            className="h-full w-full object-contain"
                          />
                        ) : selectedClip.source_type === "audio" ? (
                          <div className="p-6 w-full max-w-md space-y-3 text-center">
                            <Volume2
                              className="h-8 w-8 text-cyan-400 mx-auto"
                              aria-hidden="true"
                            />
                            <p className="text-sm font-medium text-slate-200">
                              {selectedClip.label}
                            </p>
                            <audio
                              key={selectedClip.clip_id}
                              controls
                              className="w-full"
                              src={resolveMediaUrl(apiBaseUrl, selectedClip.download_url)}
                            />
                          </div>
                        ) : (
                          <video
                            key={selectedClip.clip_id}
                            controls
                            preload="metadata"
                            className="h-full w-full object-contain"
                            src={resolveMediaUrl(apiBaseUrl, selectedClip.download_url)}
                          />
                        )
                      ) : (
                        <p className="text-xs text-slate-400">
                          Select a clip on the timeline to preview it here.
                        </p>
                      )
                    ) : audioPreview ? (
                      <div className="p-6 w-full max-w-md space-y-3 text-center">
                        <Music className="h-8 w-8 text-cyan-400 mx-auto" aria-hidden="true" />
                        <p className="text-sm font-medium text-slate-200">
                          Mixed Stereo Audio Preview ({formatTimecodeMs(audioPreview.duration_ms)})
                        </p>
                        <audio
                          key={audioPreview.asset_id}
                          controls
                          className="w-full"
                          src={resolveMediaUrl(apiBaseUrl, audioPreview.download_url)}
                        />
                      </div>
                    ) : (
                      <div className="p-6 text-center space-y-2">
                        <Music className="h-8 w-8 text-slate-600 mx-auto" aria-hidden="true" />
                        <p className="text-xs text-slate-400">
                          Generate a mixed audio preview from the Audio Mix tab.
                        </p>
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => void handlePreviewAudioMix()}
                          disabled={audioBusy || !ffmpegReady}
                        >
                          Generate Audio Mix Preview
                        </Button>
                      </div>
                    )}
                  </div>

                  {/* Active Render Progress Bar when rendering */}
                  {activeRenderJob &&
                    (activeRenderJob.status === "queued" ||
                      activeRenderJob.status === "running") && (
                      <div className="rounded-lg border border-cyan-500/30 bg-cyan-500/10 p-3 space-y-2">
                        <div className="flex items-center justify-between gap-2 text-xs">
                          <span className="font-medium text-cyan-200">
                            Rendering {activeRenderJob.profile_id} · {activeRenderJob.current_step}
                          </span>
                          <span className="font-mono tabular-nums text-cyan-300">
                            {activeRenderJob.progress_percent.toFixed(0)}%
                          </span>
                        </div>
                        <Progress value={activeRenderJob.progress_percent} />
                        <div className="flex justify-end">
                          <Button
                            size="sm"
                            variant="destructive"
                            onClick={() => void handleCancelRender()}
                          >
                            <Square className="h-3 w-3" aria-hidden="true" />
                            <span>Cancel Render</span>
                          </Button>
                        </div>
                      </div>
                    )}

                  {/* Narration Sync Report Summary */}
                  {timeline.narration_sync_report.length > 0 && (
                    <div className="rounded-lg border border-border bg-slate-950/40 p-3 space-y-2">
                      <div className="flex items-center justify-between text-xs">
                        <span className="font-medium text-slate-200">
                          Narration & Scene Sync Report
                        </span>
                        <span className="font-mono tabular-nums text-slate-400">
                          {narrationWarnings.length === 0
                            ? `${timeline.narration_sync_report.length} aligned`
                            : `${narrationWarnings.length} duration notice(s)`}
                        </span>
                      </div>
                      {narrationWarnings.length > 0 && (
                        <div className="space-y-1 max-h-28 overflow-y-auto pr-1">
                          {narrationWarnings.map((item, idx) => (
                            <div
                              key={`${item.scene_id ?? idx}`}
                              className="flex items-start gap-2 text-[11px] text-amber-300"
                            >
                              <AlertTriangle
                                className="h-3.5 w-3.5 shrink-0 mt-0.5"
                                aria-hidden="true"
                              />
                              <span>
                                Scene {item.scene_number ?? "?"}: narration{" "}
                                {formatTimecodeMs(item.audio_duration_ms)} vs visual{" "}
                                {formatTimecodeMs(item.scene_duration_ms)} — {item.recommendation}
                              </span>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )}
                </CardContent>
              </Card>
            </div>

            {/* Right Inspector Panel (5 cols) */}
            <div className="xl:col-span-5">
              <Card glass className="h-full flex flex-col">
                <CardHeader className="pb-3">
                  <div
                    role="tablist"
                    aria-label="Video editor inspector sections"
                    className="flex flex-wrap items-center gap-1 rounded-md border border-border bg-slate-950/60 p-1"
                  >
                    {(
                      [
                        { id: "clip", label: "Clip & FX", icon: Sliders },
                        { id: "transitions", label: "Transitions", icon: Layers },
                        { id: "audio", label: "Audio", icon: Volume2 },
                        { id: "subtitles", label: "Text & Subtitles", icon: Subtitles },
                        { id: "render", label: "Export", icon: Clapperboard },
                      ] as const
                    ).map((tab) => {
                      const Icon = tab.icon;
                      return (
                        <button
                          key={tab.id}
                          type="button"
                          role="tab"
                          aria-selected={activeTab === tab.id}
                          onClick={() => setActiveTab(tab.id)}
                          className={`inline-flex items-center gap-1.5 rounded px-2.5 py-1.5 text-xs font-medium whitespace-nowrap shrink-0 cursor-pointer transition-colors ${
                            activeTab === tab.id
                              ? "bg-primary text-primary-foreground"
                              : "text-slate-400 hover:text-slate-100"
                          }`}
                        >
                          <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>{tab.label}</span>
                        </button>
                      );
                    })}
                  </div>
                </CardHeader>

                <CardContent className="space-y-4 text-xs flex-1 overflow-y-auto max-h-[640px]">
                  {/* TAB 1: CLIP & EFFECTS */}
                  {activeTab === "clip" && (
                    <div className="space-y-4">
                      {selectedClip ? (
                        <>
                          <div className="flex items-center justify-between gap-2">
                            <p className="font-semibold text-slate-100 truncate">
                              {selectedClip.label}
                            </p>
                            <span className="font-mono tabular-nums text-slate-400 shrink-0">
                              {selectedClip.source_type} · src{" "}
                              {formatTimecodeMs(selectedClip.source_duration_ms)}
                            </span>
                          </div>

                          <div className="grid grid-cols-2 gap-3">
                            <div className="space-y-1">
                              <Label htmlFor="clip-label">Clip Label</Label>
                              <Input
                                id="clip-label"
                                value={clipLabel}
                                onChange={(e) => setClipLabel(e.target.value)}
                              />
                            </div>
                            <div className="space-y-1">
                              <Label htmlFor="clip-fit">Aspect Fit Mode</Label>
                              <Select
                                id="clip-fit"
                                value={clipFitMode}
                                onChange={(e) => setClipFitMode(e.target.value)}
                              >
                                {(catalog?.fit_modes ?? ["fit_pad", "crop_fill", "stretch"]).map(
                                  (mode) => (
                                    <option key={mode} value={mode}>
                                      {mode}
                                    </option>
                                  )
                                )}
                              </Select>
                            </div>
                          </div>

                          <div className="grid grid-cols-3 gap-2">
                            <div className="space-y-1">
                              <Label htmlFor="clip-in">In Point (ms)</Label>
                              <Input
                                id="clip-in"
                                type="number"
                                min={0}
                                step={100}
                                value={clipInMs}
                                onChange={(e) => setClipInMs(Number(e.target.value))}
                              />
                            </div>
                            <div className="space-y-1">
                              <Label htmlFor="clip-dur">Duration (ms)</Label>
                              <Input
                                id="clip-dur"
                                type="number"
                                min={100}
                                step={100}
                                value={clipDurationMs}
                                onChange={(e) => setClipDurationMs(Number(e.target.value))}
                              />
                            </div>
                            <div className="space-y-1">
                              <Label htmlFor="clip-speed">Speed (x)</Label>
                              <Input
                                id="clip-speed"
                                type="number"
                                min={0.25}
                                max={4.0}
                                step={0.05}
                                value={clipSpeed}
                                onChange={(e) => setClipSpeed(Number(e.target.value))}
                              />
                            </div>
                          </div>

                          <div className="grid grid-cols-3 gap-2">
                            <div className="space-y-1">
                              <Label htmlFor="clip-vol">Volume</Label>
                              <Input
                                id="clip-vol"
                                type="number"
                                min={0}
                                max={3}
                                step={0.05}
                                value={clipVolume}
                                onChange={(e) => setClipVolume(Number(e.target.value))}
                              />
                            </div>
                            <div className="space-y-1">
                              <Label htmlFor="clip-fi">Fade In (ms)</Label>
                              <Input
                                id="clip-fi"
                                type="number"
                                min={0}
                                max={10000}
                                step={100}
                                value={clipFadeInMs}
                                onChange={(e) => setClipFadeInMs(Number(e.target.value))}
                              />
                            </div>
                            <div className="space-y-1">
                              <Label htmlFor="clip-fo">Fade Out (ms)</Label>
                              <Input
                                id="clip-fo"
                                type="number"
                                min={0}
                                max={10000}
                                step={100}
                                value={clipFadeOutMs}
                                onChange={(e) => setClipFadeOutMs(Number(e.target.value))}
                              />
                            </div>
                          </div>

                          <div className="flex items-center justify-between gap-4 pt-1">
                            <div className="flex items-center gap-2">
                              <Switch checked={clipMuted} onCheckedChange={setClipMuted} />
                              <span className="text-slate-300">Mute Clip</span>
                            </div>
                            <div className="flex items-center gap-2">
                              <Switch checked={clipLoop} onCheckedChange={setClipLoop} />
                              <span className="text-slate-300">Loop Clip</span>
                            </div>
                          </div>

                          <Separator />

                          <div className="space-y-2.5">
                            <p className="font-medium text-slate-200">
                              Color & Visual Filters (Applied in FFmpeg)
                            </p>
                            <div className="grid grid-cols-2 gap-3">
                              <div className="space-y-1">
                                <div className="flex justify-between text-[11px] text-slate-400">
                                  <span>Brightness</span>
                                  <span className="font-mono tabular-nums">
                                    {fxBrightness.toFixed(2)}
                                  </span>
                                </div>
                                <input
                                  type="range"
                                  min={-0.5}
                                  max={0.5}
                                  step={0.05}
                                  value={fxBrightness}
                                  onChange={(e) => setFxBrightness(Number(e.target.value))}
                                  className="w-full accent-cyan-400"
                                />
                              </div>
                              <div className="space-y-1">
                                <div className="flex justify-between text-[11px] text-slate-400">
                                  <span>Contrast</span>
                                  <span className="font-mono tabular-nums">
                                    {fxContrast.toFixed(2)}
                                  </span>
                                </div>
                                <input
                                  type="range"
                                  min={0.5}
                                  max={2.0}
                                  step={0.05}
                                  value={fxContrast}
                                  onChange={(e) => setFxContrast(Number(e.target.value))}
                                  className="w-full accent-cyan-400"
                                />
                              </div>
                              <div className="space-y-1">
                                <div className="flex justify-between text-[11px] text-slate-400">
                                  <span>Saturation</span>
                                  <span className="font-mono tabular-nums">
                                    {fxSaturation.toFixed(2)}
                                  </span>
                                </div>
                                <input
                                  type="range"
                                  min={0.0}
                                  max={2.0}
                                  step={0.05}
                                  value={fxSaturation}
                                  onChange={(e) => setFxSaturation(Number(e.target.value))}
                                  className="w-full accent-cyan-400"
                                />
                              </div>
                              <div className="space-y-1">
                                <div className="flex justify-between text-[11px] text-slate-400">
                                  <span>Sharpen / Blur</span>
                                  <span className="font-mono tabular-nums">
                                    {fxSharpen.toFixed(1)} / {fxBlur.toFixed(1)}
                                  </span>
                                </div>
                                <div className="grid grid-cols-2 gap-1.5">
                                  <Input
                                    type="number"
                                    min={0}
                                    max={3}
                                    step={0.2}
                                    value={fxSharpen}
                                    onChange={(e) => setFxSharpen(Number(e.target.value))}
                                    aria-label="Sharpen amount"
                                  />
                                  <Input
                                    type="number"
                                    min={0}
                                    max={10}
                                    step={0.5}
                                    value={fxBlur}
                                    onChange={(e) => setFxBlur(Number(e.target.value))}
                                    aria-label="Blur amount"
                                  />
                                </div>
                              </div>
                            </div>
                            <div className="flex items-center gap-2 pt-1">
                              <Switch checked={fxVignette} onCheckedChange={setFxVignette} />
                              <span className="text-slate-300">Documentary Vignette</span>
                            </div>
                          </div>

                          <div className="flex flex-wrap gap-2 pt-1">
                            <Button
                              size="sm"
                              onClick={() => void handleApplyClipChanges()}
                              disabled={clipBusy}
                            >
                              <Save className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>Apply Clip & FX</span>
                            </Button>
                            <Button
                              size="sm"
                              variant="outline"
                              onClick={() => void handleDuplicateClip()}
                              disabled={clipBusy}
                            >
                              <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>Duplicate</span>
                            </Button>
                            <Button
                              size="sm"
                              variant="destructive"
                              onClick={() => void handleRemoveClip()}
                              disabled={clipBusy}
                            >
                              <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>Remove</span>
                            </Button>
                          </div>

                          <div className="flex items-end gap-2 pt-1">
                            <div className="space-y-1 flex-1">
                              <Label htmlFor="split-offset">Split Offset (ms from clip start)</Label>
                              <Input
                                id="split-offset"
                                type="number"
                                min={100}
                                max={Math.max(100, selectedClip.duration_ms - 100)}
                                step={100}
                                value={splitOffsetMs}
                                onChange={(e) => setSplitOffsetMs(Number(e.target.value))}
                              />
                            </div>
                            <Button
                              size="sm"
                              variant="outline"
                              onClick={() => void handleSplitClip()}
                              disabled={clipBusy || selectedClip.duration_ms < 250}
                            >
                              <Scissors className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>Split Clip</span>
                            </Button>
                          </div>
                        </>
                      ) : (
                        <p className="text-slate-400">
                          Click any clip on the timeline below to inspect or edit trim & effects.
                        </p>
                      )}

                      <Separator />

                      <div className="space-y-2">
                        <p className="font-medium text-slate-200">
                          Insert Asset from Project Library
                        </p>
                        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                          <Select
                            aria-label="Target track"
                            value={addTrackType}
                            onChange={(e) => setAddTrackType(e.target.value)}
                          >
                            <option value="video">Video Track</option>
                            <option value="narration">Narration Track</option>
                            <option value="music">Music Track</option>
                            <option value="sfx">SFX Track</option>
                          </Select>
                          <div className="sm:col-span-2">
                            <Select
                              aria-label="Project asset"
                              value={addAssetId}
                              onChange={(e) => setAddAssetId(e.target.value)}
                            >
                              {(workspace?.media_library ?? []).map((item) => (
                                <option key={item.asset_id} value={item.asset_id}>
                                  [{item.asset_type}] {item.filename} (
                                  {formatTimecodeMs(item.duration_ms)})
                                </option>
                              ))}
                            </Select>
                          </div>
                        </div>
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => void handleAddMediaAsset()}
                          disabled={addingAsset || !addAssetId}
                        >
                          <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>Add Asset at Playhead ({formatTimecodeMs(playheadMs)})</span>
                        </Button>
                      </div>
                    </div>
                  )}

                  {/* TAB 2: TRANSITIONS */}
                  {activeTab === "transitions" && (
                    <div className="space-y-4">
                      {adjacentClipPairs.length === 0 ? (
                        <p className="text-slate-400">
                          At least two sequential video clips are needed to add transitions.
                        </p>
                      ) : (
                        <>
                          <div className="space-y-1.5">
                            <Label htmlFor="trans-pair">Adjacent Clip Boundary</Label>
                            <Select
                              id="trans-pair"
                              value={`${transFromClipId}::${transToClipId}`}
                              onChange={(e) => {
                                const [fromId, toId] = e.target.value.split("::");
                                setTransFromClipId(fromId || "");
                                setTransToClipId(toId || "");
                              }}
                            >
                              {adjacentClipPairs.map((pair) => (
                                <option
                                  key={`${pair.from.clip_id}::${pair.to.clip_id}`}
                                  value={`${pair.from.clip_id}::${pair.to.clip_id}`}
                                >
                                  {pair.from.label} → {pair.to.label}
                                </option>
                              ))}
                            </Select>
                          </div>

                          <div className="grid grid-cols-2 gap-3">
                            <div className="space-y-1.5">
                              <Label htmlFor="trans-type">Transition Type</Label>
                              <Select
                                id="trans-type"
                                value={transType}
                                onChange={(e) => setTransType(e.target.value)}
                              >
                                {(catalog?.transitions ?? []).map((t) => (
                                  <option key={t.id} value={t.id}>
                                    {t.label}
                                  </option>
                                ))}
                              </Select>
                            </div>
                            <div className="space-y-1.5">
                              <Label htmlFor="trans-dur">Duration (ms)</Label>
                              <Input
                                id="trans-dur"
                                type="number"
                                min={0}
                                max={3000}
                                step={100}
                                value={transType === "cut" ? 0 : transDurationMs}
                                disabled={transType === "cut"}
                                onChange={(e) => setTransDurationMs(Number(e.target.value))}
                              />
                            </div>
                          </div>

                          <Button
                            size="sm"
                            onClick={() => void handleSetTransition()}
                            disabled={transBusy || !transFromClipId || !transToClipId}
                          >
                            <Layers className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>Apply Transition</span>
                          </Button>

                          <Separator />

                          <div className="space-y-2">
                            <p className="font-medium text-slate-200">Active Transitions</p>
                            {timeline.transitions.length === 0 ? (
                              <p className="text-slate-500">
                                Direct hard cuts between all scenes.
                              </p>
                            ) : (
                              <div className="space-y-1.5">
                                {timeline.transitions.map((tr) => {
                                  const fromClip = videoClips.find(
                                    (c) => c.clip_id === tr.from_clip_id
                                  );
                                  const toClip = videoClips.find(
                                    (c) => c.clip_id === tr.to_clip_id
                                  );
                                  return (
                                    <div
                                      key={tr.transition_id}
                                      className="flex items-center justify-between rounded border border-border bg-slate-950/40 px-3 py-2"
                                    >
                                      <span className="truncate text-slate-200">
                                        {fromClip?.label ?? "Clip A"} → {toClip?.label ?? "Clip B"}
                                      </span>
                                      <span className="font-mono tabular-nums text-cyan-300 shrink-0">
                                        {tr.transition_type} · {tr.duration_ms}ms
                                      </span>
                                    </div>
                                  );
                                })}
                              </div>
                            )}
                          </div>
                        </>
                      )}
                    </div>
                  )}

                  {/* TAB 3: AUDIO MIX & UPLOAD */}
                  {activeTab === "audio" && (
                    <div className="space-y-4">
                      <div className="grid grid-cols-2 gap-3">
                        <div className="space-y-1">
                          <Label htmlFor="mix-master">Master Volume</Label>
                          <Input
                            id="mix-master"
                            type="number"
                            min={0}
                            max={3}
                            step={0.05}
                            value={audioMix.master_volume}
                            onChange={(e) =>
                              setAudioMix((m) => ({
                                ...m,
                                master_volume: Number(e.target.value),
                              }))
                            }
                          />
                        </div>
                        <div className="space-y-1">
                          <Label htmlFor="mix-narration">Narration Gain</Label>
                          <Input
                            id="mix-narration"
                            type="number"
                            min={0}
                            max={3}
                            step={0.05}
                            value={audioMix.narration_volume}
                            onChange={(e) =>
                              setAudioMix((m) => ({
                                ...m,
                                narration_volume: Number(e.target.value),
                              }))
                            }
                          />
                        </div>
                        <div className="space-y-1">
                          <Label htmlFor="mix-music">Background Music</Label>
                          <Input
                            id="mix-music"
                            type="number"
                            min={0}
                            max={3}
                            step={0.05}
                            value={audioMix.music_volume}
                            onChange={(e) =>
                              setAudioMix((m) => ({
                                ...m,
                                music_volume: Number(e.target.value),
                              }))
                            }
                          />
                        </div>
                        <div className="space-y-1">
                          <Label htmlFor="mix-sfx">SFX Gain</Label>
                          <Input
                            id="mix-sfx"
                            type="number"
                            min={0}
                            max={3}
                            step={0.05}
                            value={audioMix.sfx_volume}
                            onChange={(e) =>
                              setAudioMix((m) => ({
                                ...m,
                                sfx_volume: Number(e.target.value),
                              }))
                            }
                          />
                        </div>
                      </div>

                      <div className="space-y-2.5">
                        <div className="flex items-center justify-between">
                          <span className="text-slate-200 font-medium">
                            Auto-Duck Music Under Narration
                          </span>
                          <Switch
                            checked={audioMix.ducking_enabled}
                            onCheckedChange={(checked) =>
                              setAudioMix((m) => ({ ...m, ducking_enabled: checked }))
                            }
                          />
                        </div>
                        {audioMix.ducking_enabled && (
                          <div className="grid grid-cols-3 gap-2">
                            <div className="space-y-1">
                              <Label htmlFor="duck-db">Amount (dB)</Label>
                              <Input
                                id="duck-db"
                                type="number"
                                min={-30}
                                max={-1}
                                step={1}
                                value={audioMix.ducking_amount_db}
                                onChange={(e) =>
                                  setAudioMix((m) => ({
                                    ...m,
                                    ducking_amount_db: Number(e.target.value),
                                  }))
                                }
                              />
                            </div>
                            <div className="space-y-1">
                              <Label htmlFor="duck-att">Attack (ms)</Label>
                              <Input
                                id="duck-att"
                                type="number"
                                min={5}
                                max={500}
                                step={10}
                                value={audioMix.ducking_attack_ms}
                                onChange={(e) =>
                                  setAudioMix((m) => ({
                                    ...m,
                                    ducking_attack_ms: Number(e.target.value),
                                  }))
                                }
                              />
                            </div>
                            <div className="space-y-1">
                              <Label htmlFor="duck-rel">Release (ms)</Label>
                              <Input
                                id="duck-rel"
                                type="number"
                                min={20}
                                max={2000}
                                step={20}
                                value={audioMix.ducking_release_ms}
                                onChange={(e) =>
                                  setAudioMix((m) => ({
                                    ...m,
                                    ducking_release_ms: Number(e.target.value),
                                  }))
                                }
                              />
                            </div>
                          </div>
                        )}

                        <div className="flex items-center justify-between">
                          <span className="text-slate-200 font-medium">
                            Loudness Normalize (-14 LUFS) + Limiter
                          </span>
                          <Switch
                            checked={audioMix.loudness_normalize}
                            onCheckedChange={(checked) =>
                              setAudioMix((m) => ({ ...m, loudness_normalize: checked }))
                            }
                          />
                        </div>
                      </div>

                      <div className="flex flex-wrap gap-2">
                        <Button
                          size="sm"
                          onClick={() => void handleSaveAudioMix()}
                          disabled={audioBusy}
                        >
                          <Save className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>Save Audio Mix</span>
                        </Button>
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => void handlePreviewAudioMix()}
                          disabled={audioBusy || !ffmpegReady}
                        >
                          <Play className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>Render Audio Preview</span>
                        </Button>
                      </div>

                      <Separator />

                      <div className="space-y-2.5">
                        <p className="font-medium text-slate-200">
                          Upload Background Music or SFX Track
                        </p>
                        <div className="grid grid-cols-3 gap-2">
                          <Select
                            aria-label="Audio upload role"
                            value={uploadRole}
                            onChange={(e) => setUploadRole(e.target.value)}
                          >
                            <option value="music">Music</option>
                            <option value="sfx">SFX</option>
                            <option value="narration">Narration</option>
                          </Select>
                          <Input
                            type="number"
                            min={0}
                            max={2}
                            step={0.05}
                            value={uploadVolume}
                            onChange={(e) => setUploadVolume(Number(e.target.value))}
                            aria-label="Initial volume"
                          />
                          <div className="flex items-center gap-2">
                            <Switch checked={uploadLoop} onCheckedChange={setUploadLoop} />
                            <span className="text-slate-300">Loop</span>
                          </div>
                        </div>
                        <input
                          ref={audioFileRef}
                          type="file"
                          accept="audio/*"
                          onChange={(e) => void handleUploadAudioFile(e)}
                          className="hidden"
                        />
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => audioFileRef.current?.click()}
                          disabled={uploadingAudio}
                        >
                          <Upload className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>
                            {uploadingAudio ? "Uploading..." : "Upload Audio & Add to Track"}
                          </span>
                        </Button>
                      </div>
                    </div>
                  )}

                  {/* TAB 4: SUBTITLES & TEXT OVERLAYS */}
                  {activeTab === "subtitles" && (
                    <div className="space-y-4">
                      <div className="space-y-1.5">
                        <Label htmlFor="sub-mode">Subtitle Render Mode</Label>
                        <Select
                          id="sub-mode"
                          value={subtitleMode}
                          onChange={(e) => void handleUpdateTimelineSubtitleMode(e.target.value)}
                        >
                          {(
                            catalog?.subtitle_modes ?? ["none", "soft_subtitles", "hard_burn_in"]
                          ).map((m) => (
                            <option key={m} value={m}>
                              {m}
                            </option>
                          ))}
                        </Select>
                      </div>

                      <div className="flex flex-wrap gap-2">
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => void handleGenerateSubtitles()}
                          disabled={subtitleBusy}
                        >
                          <Wand2 className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>Generate Estimated Script Subtitles</span>
                        </Button>

                        <input
                          ref={subtitleFileRef}
                          type="file"
                          accept=".srt,.vtt,.txt"
                          onChange={(e) => void handleUploadSubtitleFile(e)}
                          className="hidden"
                        />
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => subtitleFileRef.current?.click()}
                        >
                          <Upload className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>Load .SRT / .VTT</span>
                        </Button>
                      </div>

                      <div className="space-y-1.5">
                        <Label htmlFor="raw-srt">Paste SRT or WebVTT Content</Label>
                        <Textarea
                          id="raw-srt"
                          rows={3}
                          placeholder="1&#10;00:00:00,000 --> 00:00:03,000&#10;Documentary narration caption"
                          value={rawSubtitleText}
                          onChange={(e) => setRawSubtitleText(e.target.value)}
                        />
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => void handleImportSubtitleText()}
                          disabled={subtitleBusy || !rawSubtitleText.trim()}
                        >
                          <span>Import SRT/VTT Cues</span>
                        </Button>
                      </div>

                      <div className="space-y-2">
                        <div className="flex items-center justify-between">
                          <span className="font-medium text-slate-200">
                            Subtitle Cues ({draftCues.length})
                          </span>
                          <div className="flex items-center gap-2">
                            <Button
                              size="sm"
                              variant="outline"
                              onClick={() =>
                                setDraftCues((prev) => [
                                  ...prev,
                                  {
                                    start_ms: playheadMs,
                                    end_ms: playheadMs + 2500,
                                    text: "New caption line",
                                    timing_source: "manual",
                                  },
                                ])
                              }
                            >
                              <Plus className="h-3 w-3" aria-hidden="true" />
                              <span>Cue</span>
                            </Button>
                            <Button
                              size="sm"
                              onClick={() => void handleSaveSubtitles()}
                              disabled={subtitleBusy}
                            >
                              <Save className="h-3 w-3" aria-hidden="true" />
                              <span>Save Cues</span>
                            </Button>
                          </div>
                        </div>

                        {draftCues.length > 0 && (
                          <div className="space-y-2 max-h-40 overflow-y-auto pr-1">
                            {draftCues.map((cue, idx) => (
                              <div
                                key={`${cue.cue_id ?? idx}`}
                                className="rounded border border-border bg-slate-950/40 p-2 space-y-1.5"
                              >
                                <div className="flex items-center gap-1.5">
                                  <Input
                                    type="number"
                                    min={0}
                                    step={100}
                                    value={cue.start_ms}
                                    onChange={(e) => {
                                      const val = Number(e.target.value);
                                      setDraftCues((prev) =>
                                        prev.map((c, i) =>
                                          i === idx ? { ...c, start_ms: val } : c
                                        )
                                      );
                                    }}
                                    className="h-8 text-[11px] font-mono"
                                  />
                                  <span className="text-slate-500">→</span>
                                  <Input
                                    type="number"
                                    min={100}
                                    step={100}
                                    value={cue.end_ms}
                                    onChange={(e) => {
                                      const val = Number(e.target.value);
                                      setDraftCues((prev) =>
                                        prev.map((c, i) =>
                                          i === idx ? { ...c, end_ms: val } : c
                                        )
                                      );
                                    }}
                                    className="h-8 text-[11px] font-mono"
                                  />
                                  <span className="text-[10px] text-slate-500 whitespace-nowrap">
                                    {cue.timing_source === "estimated_from_script"
                                      ? "est."
                                      : cue.timing_source}
                                  </span>
                                  <button
                                    type="button"
                                    onClick={() =>
                                      setDraftCues((prev) => prev.filter((_, i) => i !== idx))
                                    }
                                    aria-label="Delete subtitle cue"
                                    className="p-1 text-slate-400 hover:text-red-400 cursor-pointer"
                                  >
                                    <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                                  </button>
                                </div>
                                <Input
                                  value={cue.text}
                                  onChange={(e) => {
                                    const val = e.target.value;
                                    setDraftCues((prev) =>
                                      prev.map((c, i) =>
                                        i === idx ? { ...c, text: val } : c
                                      )
                                    );
                                  }}
                                  className="h-8 text-xs"
                                />
                              </div>
                            ))}
                          </div>
                        )}
                      </div>

                      <Separator />

                      <div className="space-y-2">
                        <p className="font-medium text-slate-200 flex items-center gap-1.5">
                          <Type className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
                          <span>Timed Text Overlays ({timeline.text_overlays.length})</span>
                        </p>
                        <Input
                          value={overlayText}
                          onChange={(e) => setOverlayText(e.target.value)}
                          placeholder="Title or lower-third text"
                        />
                        <div className="grid grid-cols-3 gap-2">
                          <Input
                            type="number"
                            min={0}
                            step={100}
                            value={overlayStartMs}
                            onChange={(e) => setOverlayStartMs(Number(e.target.value))}
                            aria-label="Overlay start ms"
                          />
                          <Input
                            type="number"
                            min={100}
                            step={100}
                            value={overlayEndMs}
                            onChange={(e) => setOverlayEndMs(Number(e.target.value))}
                            aria-label="Overlay end ms"
                          />
                          <Select
                            aria-label="Overlay position"
                            value={overlayPosition}
                            onChange={(e) => setOverlayPosition(e.target.value)}
                          >
                            <option value="bottom_center">Bottom Center</option>
                            <option value="top_center">Top Center</option>
                            <option value="center">Center</option>
                            <option value="lower_third_left">Lower Third Left</option>
                          </Select>
                        </div>
                        <div className="grid grid-cols-4 gap-2 items-center">
                          <Input
                            type="number"
                            min={12}
                            max={160}
                            value={overlayFontSize}
                            onChange={(e) => setOverlayFontSize(Number(e.target.value))}
                            aria-label="Font size"
                          />
                          <Input
                            type="text"
                            value={overlayFontColor}
                            onChange={(e) => setOverlayFontColor(e.target.value)}
                            aria-label="Font color"
                          />
                          <Input
                            type="text"
                            value={overlayBgColor}
                            onChange={(e) => setOverlayBgColor(e.target.value)}
                            aria-label="Background box color"
                          />
                          <div className="flex items-center gap-2">
                            <Input
                              type="number"
                              min={0.1}
                              max={1.0}
                              step={0.1}
                              value={overlayOpacity}
                              onChange={(e) => setOverlayOpacity(Number(e.target.value))}
                              aria-label="Overlay opacity"
                              className="w-16"
                            />
                            <Switch checked={overlayBox} onCheckedChange={setOverlayBox} />
                            <span className="text-[11px] text-slate-300">Box</span>
                          </div>
                        </div>
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => void handleAddOverlay()}
                          disabled={overlayBusy || !overlayText.trim()}
                        >
                          <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>Add Text Overlay</span>
                        </Button>

                        {timeline.text_overlays.length > 0 && (
                          <div className="space-y-1.5">
                            {timeline.text_overlays.map((ov) => (
                              <div
                                key={ov.overlay_id}
                                className="flex items-center justify-between rounded border border-border bg-slate-950/40 px-2.5 py-1.5"
                              >
                                <div className="min-w-0">
                                  <p className="text-slate-200 truncate">{ov.text}</p>
                                  <p className="text-[11px] text-slate-500 font-mono tabular-nums">
                                    {formatTimecodeMs(ov.start_ms)} → {formatTimecodeMs(ov.end_ms)} ·{" "}
                                    {ov.position_preset}
                                  </p>
                                </div>
                                <button
                                  type="button"
                                  onClick={() => void handleDeleteOverlay(ov.overlay_id)}
                                  aria-label="Delete text overlay"
                                  className="p-1 text-slate-400 hover:text-red-400 cursor-pointer"
                                >
                                  <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                                </button>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    </div>
                  )}

                  {/* TAB 5: EXPORT & RENDER */}
                  {activeTab === "render" && (
                    <div className="space-y-4">
                      <div className="space-y-1.5">
                        <Label htmlFor="exp-profile">Export Profile</Label>
                        <Select
                          id="exp-profile"
                          value={renderProfileId}
                          onChange={(e) => setRenderProfileId(e.target.value)}
                        >
                          {(catalog?.export_profiles ?? []).map((p) => (
                            <option key={p.profile_id} value={p.profile_id}>
                              {p.label} ({p.width}x{p.height} · {p.fps}fps)
                            </option>
                          ))}
                          <option value="custom">Custom Resolution & FPS</option>
                        </Select>
                      </div>

                      {renderProfileId === "custom" && (
                        <div className="grid grid-cols-4 gap-2">
                          <Input
                            type="number"
                            min={128}
                            max={3840}
                            step={2}
                            value={renderCustomWidth}
                            onChange={(e) => setRenderCustomWidth(Number(e.target.value))}
                            aria-label="Custom width"
                          />
                          <Input
                            type="number"
                            min={128}
                            max={3840}
                            step={2}
                            value={renderCustomHeight}
                            onChange={(e) => setRenderCustomHeight(Number(e.target.value))}
                            aria-label="Custom height"
                          />
                          <Input
                            type="number"
                            min={12}
                            max={60}
                            value={renderCustomFps}
                            onChange={(e) => setRenderCustomFps(Number(e.target.value))}
                            aria-label="Custom FPS"
                          />
                          <Select
                            aria-label="Custom aspect ratio"
                            value={renderCustomAspect}
                            onChange={(e) => setRenderCustomAspect(e.target.value)}
                          >
                            <option value="16:9">16:9</option>
                            <option value="9:16">9:16</option>
                            <option value="1:1">1:1</option>
                          </Select>
                        </div>
                      )}

                      <div className="grid grid-cols-3 gap-2">
                        <div className="space-y-1">
                          <Label htmlFor="exp-quality">Quality</Label>
                          <Select
                            id="exp-quality"
                            value={renderQuality}
                            onChange={(e) => setRenderQuality(e.target.value)}
                          >
                            {(
                              catalog?.quality_presets ?? ["draft", "standard", "high", "archive"]
                            ).map((q) => (
                              <option key={q} value={q}>
                                {q}
                              </option>
                            ))}
                          </Select>
                        </div>
                        <div className="space-y-1">
                          <Label htmlFor="exp-sub">Subtitles</Label>
                          <Select
                            id="exp-sub"
                            value={renderSubtitleOverride}
                            onChange={(e) => setRenderSubtitleOverride(e.target.value)}
                          >
                            <option value="">Timeline ({timeline.subtitle_mode})</option>
                            <option value="none">none</option>
                            <option value="soft_subtitles">soft_subtitles</option>
                            <option value="hard_burn_in">hard_burn_in</option>
                          </Select>
                        </div>
                        <div className="space-y-1">
                          <Label htmlFor="exp-target">Executor</Label>
                          <Select
                            id="exp-target"
                            value={renderTarget}
                            onChange={(e) =>
                              setRenderTarget(e.target.value as "local" | "worker")
                            }
                          >
                            <option value="local">Local Host FFmpeg</option>
                            <option value="worker" disabled={!runtimeConnected}>
                              Worker {runtimeConnected ? "(Connected)" : "(Offline)"}
                            </option>
                          </Select>
                        </div>
                      </div>

                      <Button
                        className="w-full"
                        onClick={() => void handleStartRender()}
                        disabled={
                          renderBusy ||
                          (renderTarget === "local" && !ffmpegReady) ||
                          (renderTarget === "worker" && !runtimeConnected)
                        }
                      >
                        <Clapperboard className="h-4 w-4" aria-hidden="true" />
                        <span>{renderBusy ? "Rendering Master Video..." : "Start Master Render"}</span>
                      </Button>

                      {activeRenderJob && (
                        <div className="rounded-lg border border-border bg-slate-950/40 p-3 space-y-2">
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-medium text-slate-200">
                              Latest Render Job
                            </span>
                            <StatusIndicator
                              tone={getJobStatusDisplay(activeRenderJob.status).tone}
                              label={getJobStatusDisplay(activeRenderJob.status).label}
                            />
                          </div>
                          <p className="text-[11px] text-slate-400 font-mono tabular-nums">
                            {activeRenderJob.profile_id} · {activeRenderJob.quality_preset} ·{" "}
                            {activeRenderJob.progress_percent.toFixed(0)}% ·{" "}
                            {activeRenderJob.current_step}
                          </p>
                          {activeRenderJob.error_message && (
                            <p className="text-[11px] text-red-300 break-words">
                              {activeRenderJob.error_message}
                            </p>
                          )}
                          {activeRenderJob.warnings.length > 0 && (
                            <ul className="space-y-1 text-[11px] text-amber-300">
                              {activeRenderJob.warnings.map((w, idx) => (
                                <li key={idx}>• {w}</li>
                              ))}
                            </ul>
                          )}
                          {activeRenderJob.logs.length > 0 && (
                            <div className="max-h-24 overflow-y-auto rounded bg-black/50 p-2 font-mono text-[10px] text-slate-400 space-y-0.5">
                              {activeRenderJob.logs.slice(-8).map((line, idx) => (
                                <div key={idx}>{line}</div>
                              ))}
                            </div>
                          )}
                          {(activeRenderJob.status === "failed" ||
                            activeRenderJob.status === "cancelled" ||
                            activeRenderJob.status === "interrupted") && (
                            <Button
                              size="sm"
                              variant="outline"
                              onClick={() =>
                                void handleRetryRender(activeRenderJob.render_job_id)
                              }
                            >
                              <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>Retry Render</span>
                            </Button>
                          )}
                        </div>
                      )}
                    </div>
                  )}
                </CardContent>
              </Card>
            </div>
          </div>

          {/* Multi-Track Interactive Timeline */}
          <Card glass>
            <CardHeader className="pb-3">
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <CardTitle className="text-base">Multi-Track Timeline</CardTitle>
                  <CardDescription className="text-xs font-mono tabular-nums">
                    Total {formatTimecodeMs(timeline.duration_ms)} · Click ruler to set playhead,
                    click clip to edit, click badge between video clips to configure transition
                  </CardDescription>
                </div>
                <div className="flex items-center gap-3">
                  <span className="text-xs text-slate-400 whitespace-nowrap">Zoom</span>
                  <input
                    type="range"
                    min={20}
                    max={140}
                    step={5}
                    value={zoomPxPerSec}
                    onChange={(e) => setZoomPxPerSec(Number(e.target.value))}
                    aria-label="Timeline horizontal zoom"
                    className="w-28 accent-cyan-400"
                  />
                  <span className="font-mono text-xs tabular-nums text-slate-300 w-16">
                    {zoomPxPerSec}px/s
                  </span>
                </div>
              </div>
            </CardHeader>

            <CardContent className="overflow-x-auto pb-4">
              <div className="min-w-[820px]" style={{ width: `${timelineWidthPx + 184}px` }}>
                {/* Ruler Row */}
                <div className="flex border-b border-border pb-1.5 mb-2">
                  <div className="w-[184px] shrink-0 text-[11px] font-medium text-slate-400 px-2">
                    Tracks ({timeline.tracks.length})
                  </div>
                  <div
                    role="slider"
                    aria-label="Timeline playhead ruler"
                    aria-valuemin={0}
                    aria-valuemax={timelineTotalMs}
                    aria-valuenow={playheadMs}
                    tabIndex={0}
                    onClick={(e) => {
                      const rect = e.currentTarget.getBoundingClientRect();
                      const relX = Math.max(0, e.clientX - rect.left);
                      const clickedMs = Math.round((relX / zoomPxPerSec) * 1000);
                      setPlayheadMs(Math.min(timelineTotalMs, clickedMs));
                    }}
                    className="relative h-6 flex-1 cursor-pointer bg-slate-950/60 rounded-r border border-border/60"
                  >
                    {Array.from({
                      length: Math.ceil(timelineTotalMs / 5000) + 1,
                    }).map((_, idx) => {
                      const tickMs = idx * 5000;
                      const leftPx = (tickMs / 1000) * zoomPxPerSec;
                      return (
                        <div
                          key={tickMs}
                          style={{ left: `${leftPx}px` }}
                          className="absolute top-0 bottom-0 border-l border-slate-700 pl-1 text-[10px] font-mono tabular-nums text-slate-500"
                        >
                          {formatTimecodeMs(tickMs)}
                        </div>
                      );
                    })}
                    <div
                      style={{ left: `${(playheadMs / 1000) * zoomPxPerSec}px` }}
                      className="absolute top-0 bottom-0 w-0.5 bg-cyan-400 pointer-events-none"
                    />
                  </div>
                </div>

                {/* Track Rows */}
                <div className="space-y-2">
                  {timeline.tracks.map((track) => (
                    <div key={track.track_id} className="flex items-stretch gap-2">
                      {/* Track Header */}
                      <div className="w-[176px] shrink-0 rounded-md border border-border bg-slate-950/70 px-2.5 py-2 flex flex-col justify-between gap-1.5">
                        <div className="flex items-center justify-between gap-1">
                          <span className="text-xs font-medium text-slate-200 truncate">
                            {track.name}
                          </span>
                          <span className="text-[10px] text-slate-500 font-mono">
                            {track.track_type}
                          </span>
                        </div>
                        <div className="flex items-center gap-1">
                          <button
                            type="button"
                            onClick={() =>
                              void handleToggleTrackFlag(track, { muted: !track.muted })
                            }
                            aria-label={track.muted ? "Unmute track" : "Mute track"}
                            className={`rounded p-1 cursor-pointer ${
                              track.muted
                                ? "bg-red-500/20 text-red-300"
                                : "text-slate-400 hover:bg-slate-800"
                            }`}
                          >
                            {track.muted ? (
                              <VolumeX className="h-3.5 w-3.5" aria-hidden="true" />
                            ) : (
                              <Volume2 className="h-3.5 w-3.5" aria-hidden="true" />
                            )}
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              void handleToggleTrackFlag(track, { visible: !track.visible })
                            }
                            aria-label={track.visible ? "Hide track" : "Show track"}
                            className={`rounded p-1 cursor-pointer ${
                              !track.visible
                                ? "bg-amber-500/20 text-amber-300"
                                : "text-slate-400 hover:bg-slate-800"
                            }`}
                          >
                            {track.visible ? (
                              <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                            ) : (
                              <EyeOff className="h-3.5 w-3.5" aria-hidden="true" />
                            )}
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              void handleToggleTrackFlag(track, { locked: !track.locked })
                            }
                            aria-label={track.locked ? "Unlock track" : "Lock track"}
                            className={`rounded p-1 cursor-pointer ${
                              track.locked
                                ? "bg-cyan-500/20 text-cyan-300"
                                : "text-slate-400 hover:bg-slate-800"
                            }`}
                          >
                            {track.locked ? (
                              <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                            ) : (
                              <Unlock className="h-3.5 w-3.5" aria-hidden="true" />
                            )}
                          </button>
                        </div>
                      </div>

                      {/* Track Lane */}
                      <div className="relative flex-1 min-h-[60px] rounded-md border border-border/80 bg-slate-950/40 overflow-hidden">
                        {/* Playhead hairline */}
                        <div
                          style={{ left: `${(playheadMs / 1000) * zoomPxPerSec}px` }}
                          className="absolute top-0 bottom-0 w-px bg-cyan-400/70 z-10 pointer-events-none"
                        />

                        {track.clips.map((clip, cIdx) => {
                          const leftPx = Math.max(0, (clip.start_ms / 1000) * zoomPxPerSec);
                          const widthPx = Math.max(
                            64,
                            (clip.duration_ms / 1000) * zoomPxPerSec
                          );
                          const isSelected = selectedClip?.clip_id === clip.clip_id;
                          const nextClip =
                            track.track_type === "video" ? track.clips[cIdx + 1] : null;
                          const pairTransition = nextClip
                            ? timeline.transitions.find(
                                (t) =>
                                  t.from_clip_id === clip.clip_id &&
                                  t.to_clip_id === nextClip.clip_id
                              )
                            : null;

                          return (
                            <div
                              key={clip.clip_id}
                              style={{ left: `${leftPx}px`, width: `${widthPx}px` }}
                              onClick={() => {
                                setSelectedClipId(clip.clip_id);
                                setActiveTab("clip");
                                setPreviewMode("clip");
                              }}
                              className={`absolute top-1.5 bottom-1.5 rounded border px-2 py-1 text-left cursor-pointer transition-colors flex flex-col justify-between ${
                                isSelected
                                  ? "border-cyan-400 bg-cyan-500/20 text-slate-100"
                                  : track.track_type === "video"
                                    ? "border-indigo-500/40 bg-indigo-500/15 text-slate-200 hover:border-indigo-400"
                                    : track.track_type === "narration"
                                      ? "border-emerald-500/40 bg-emerald-500/15 text-slate-200 hover:border-emerald-400"
                                      : "border-slate-700 bg-slate-800/70 text-slate-200 hover:border-slate-500"
                              }`}
                            >
                              <div className="flex items-center justify-between gap-1">
                                <span className="text-[11px] font-medium truncate">
                                  {clip.label}
                                </span>
                                {track.track_type === "video" && isSelected && (
                                  <div
                                    className="flex items-center gap-0.5 shrink-0"
                                    onClick={(ev) => ev.stopPropagation()}
                                  >
                                    <button
                                      type="button"
                                      onClick={() => void handleReorderClip(clip, -1)}
                                      disabled={clip.position_index === 0 || clipBusy}
                                      aria-label="Move clip earlier"
                                      className="rounded p-0.5 hover:bg-slate-800 disabled:opacity-30 cursor-pointer"
                                    >
                                      <ChevronLeft className="h-3 w-3" aria-hidden="true" />
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => void handleReorderClip(clip, 1)}
                                      disabled={
                                        clip.position_index >= track.clips.length - 1 || clipBusy
                                      }
                                      aria-label="Move clip later"
                                      className="rounded p-0.5 hover:bg-slate-800 disabled:opacity-30 cursor-pointer"
                                    >
                                      <ChevronRight className="h-3 w-3" aria-hidden="true" />
                                    </button>
                                  </div>
                                )}
                              </div>
                              <div className="flex items-center justify-between text-[10px] font-mono tabular-nums text-slate-400">
                                <span>{formatTimecodeMs(clip.duration_ms)}</span>
                                {track.track_type === "video" && nextClip && (
                                  <button
                                    type="button"
                                    onClick={(ev) => {
                                      ev.stopPropagation();
                                      setTransFromClipId(clip.clip_id);
                                      setTransToClipId(nextClip.clip_id);
                                      setTransType(pairTransition?.transition_type ?? "crossfade");
                                      setTransDurationMs(pairTransition?.duration_ms ?? 600);
                                      setActiveTab("transitions");
                                    }}
                                    className="rounded bg-slate-900/90 px-1 py-0.5 text-[9px] text-cyan-300 border border-cyan-500/30 hover:bg-cyan-500/20 cursor-pointer"
                                  >
                                    {pairTransition
                                      ? `${pairTransition.transition_type}`
                                      : "Cut"}
                                  </button>
                                )}
                              </div>
                            </div>
                          );
                        })}

                        {/* Text Overlay Lane Blocks */}
                        {track.track_type === "text_overlay" &&
                          timeline.text_overlays.map((ov) => (
                            <button
                              key={ov.overlay_id}
                              type="button"
                              onClick={() => setActiveTab("subtitles")}
                              style={{
                                left: `${(ov.start_ms / 1000) * zoomPxPerSec}px`,
                                width: `${Math.max(56, ((ov.end_ms - ov.start_ms) / 1000) * zoomPxPerSec)}px`,
                              }}
                              className="absolute top-1.5 bottom-1.5 rounded border border-amber-400/40 bg-amber-500/15 px-2 py-1 text-left cursor-pointer"
                            >
                              <p className="text-[11px] font-medium text-amber-200 truncate">
                                {ov.text}
                              </p>
                              <p className="text-[10px] font-mono tabular-nums text-amber-300/80">
                                {ov.position_preset}
                              </p>
                            </button>
                          ))}

                        {/* Subtitles Lane Blocks */}
                        {track.track_type === "subtitles" &&
                          timeline.subtitles.map((cue) => (
                            <button
                              key={cue.cue_id}
                              type="button"
                              onClick={() => setActiveTab("subtitles")}
                              style={{
                                left: `${(cue.start_ms / 1000) * zoomPxPerSec}px`,
                                width: `${Math.max(48, ((cue.end_ms - cue.start_ms) / 1000) * zoomPxPerSec)}px`,
                              }}
                              className="absolute top-2 bottom-2 rounded border border-slate-600 bg-slate-800/80 px-1.5 text-left cursor-pointer"
                            >
                              <p className="text-[10px] text-slate-200 truncate">{cue.text}</p>
                            </button>
                          ))}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </CardContent>
          </Card>

          {/* Render Assets History + Phase 10 Handoff Summary */}
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
            <Card glass className="lg:col-span-8">
              <CardHeader className="pb-3">
                <CardTitle className="text-base">Rendered Master Videos</CardTitle>
                <CardDescription className="text-xs">
                  Previous completed renders are preserved alongside newer exports.
                </CardDescription>
              </CardHeader>
              <CardContent>
                {(workspace?.render_assets ?? []).length === 0 ? (
                  <p className="text-xs text-slate-400 py-4">
                    No completed MP4 exports yet. Start a render in the Export tab.
                  </p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="border-b border-border text-slate-400">
                        <tr>
                          <th className="py-2 pr-3 font-medium">Profile</th>
                          <th className="py-2 pr-3 font-medium">Resolution</th>
                          <th className="py-2 pr-3 font-medium">Duration</th>
                          <th className="py-2 pr-3 font-medium">Size</th>
                          <th className="py-2 pr-3 font-medium">Codecs</th>
                          <th className="py-2 pr-3 font-medium">Created</th>
                          <th className="py-2 text-right font-medium">Actions</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border/60">
                        {(workspace?.render_assets ?? []).map((asset) => (
                          <tr key={asset.render_asset_id} className="hover:bg-slate-900/40">
                            <td className="py-2.5 pr-3">
                              <span className="font-medium text-slate-200">
                                {asset.profile_id}
                              </span>
                              {asset.is_latest && (
                                <span className="text-[11px] text-cyan-300 ml-1.5">· Latest</span>
                              )}
                              {asset.upscaled && (
                                <span className="text-[11px] text-amber-300 ml-1.5">
                                  · Upscaled
                                </span>
                              )}
                            </td>
                            <td className="py-2.5 pr-3 font-mono tabular-nums text-slate-300">
                              {asset.width}x{asset.height} · {asset.fps}fps
                            </td>
                            <td className="py-2.5 pr-3 font-mono tabular-nums text-slate-300">
                              {formatTimecodeMs(asset.duration_ms)}
                            </td>
                            <td className="py-2.5 pr-3 font-mono tabular-nums text-slate-300">
                              {formatBytes(asset.file_size_bytes)}
                            </td>
                            <td className="py-2.5 pr-3 font-mono text-slate-400">
                              {asset.video_codec ?? "h264"} / {asset.audio_codec ?? "aac"}
                            </td>
                            <td className="py-2.5 pr-3 font-mono tabular-nums text-slate-400">
                              {formatTimestamp(asset.created_at)}
                            </td>
                            <td className="py-2.5 text-right">
                              <div className="inline-flex items-center gap-1.5">
                                <Button
                                  size="sm"
                                  variant="outline"
                                  onClick={() => {
                                    setSelectedRenderAssetId(asset.render_asset_id);
                                    setPreviewMode("render");
                                  }}
                                >
                                  <Play className="h-3 w-3" aria-hidden="true" />
                                  <span>Play</span>
                                </Button>
                                <a
                                  href={resolveMediaUrl(apiBaseUrl, asset.download_url)}
                                  download
                                >
                                  <Button size="sm" variant="outline">
                                    <Download className="h-3 w-3" aria-hidden="true" />
                                    <span>MP4</span>
                                  </Button>
                                </a>
                                <Button
                                  size="sm"
                                  variant="outline"
                                  onClick={() => void handleExtractKeyframe(asset)}
                                  disabled={extractingFrameId === asset.render_asset_id}
                                >
                                  <ImageIcon className="h-3 w-3" aria-hidden="true" />
                                  <span>
                                    {extractingFrameId === asset.render_asset_id
                                      ? "..."
                                      : "Frame"}
                                  </span>
                                </Button>
                              </div>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </CardContent>
            </Card>

            {/* Phase 10 Handoff Summary (Metadata Hook Only) */}
            <Card glass className="lg:col-span-4">
              <CardHeader className="pb-3">
                <CardTitle className="text-base">Phase 10 Handoff Manifest</CardTitle>
                <CardDescription className="text-xs">
                  Structured export package prepared for Thumbnail & Publishing (Phase 10).
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-3 text-xs">
                {workspace?.phase10_handoff ? (
                  <>
                    <div className="space-y-1.5">
                      <div className="flex justify-between">
                        <span className="text-slate-400">Status</span>
                        <span className="inline-flex items-center gap-1 text-emerald-300 font-medium">
                          <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>Ready for Phase 10</span>
                        </span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-slate-400">Aspect / Resolution</span>
                        <span className="font-mono tabular-nums text-slate-200">
                          {String(workspace.phase10_handoff.aspect_ratio ?? "-")} ·{" "}
                          {String(workspace.phase10_handoff.resolution ?? "-")}
                        </span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-slate-400">Chapters</span>
                        <span className="font-mono tabular-nums text-slate-200">
                          {Array.isArray(workspace.phase10_handoff.chapter_markers)
                            ? workspace.phase10_handoff.chapter_markers.length
                            : 0}
                        </span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-slate-400">SHA-256</span>
                        <span className="font-mono tabular-nums text-slate-400">
                          {String(workspace.phase10_handoff.checksum ?? "").slice(0, 12)}…
                        </span>
                      </div>
                    </div>
                    {Array.isArray(workspace.phase10_handoff.chapter_markers) &&
                      workspace.phase10_handoff.chapter_markers.length > 0 && (
                        <div className="rounded border border-border bg-slate-950/40 p-2 space-y-1 max-h-32 overflow-y-auto">
                          {(
                            workspace.phase10_handoff.chapter_markers as Array<{
                              timestamp?: string;
                              title?: string;
                            }>
                          ).map((ch, idx) => (
                            <div
                              key={idx}
                              className="flex items-center gap-2 text-[11px] text-slate-300"
                            >
                              <span className="font-mono tabular-nums text-cyan-300">
                                {ch.timestamp}
                              </span>
                              <span className="truncate">{ch.title}</span>
                            </div>
                          ))}
                        </div>
                      )}
                  </>
                ) : (
                  <p className="text-slate-400">
                    Complete a master video render to populate the Phase 10 handoff metadata and
                    chapter markers.
                  </p>
                )}
                <div className="flex flex-wrap gap-2 pt-2">
                  <Link
                    href={`/projects/${encodeURIComponent(projectId)}/thumbnail`}
                    className="flex-1"
                  >
                    <Button variant="outline" size="sm" className="w-full">
                      <ImageIcon className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>Thumbnail Studio</span>
                    </Button>
                  </Link>
                  <Link
                    href={`/projects/${encodeURIComponent(projectId)}/youtube`}
                    className="flex-1"
                  >
                    <Button size="sm" className="w-full">
                      <Youtube className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>YouTube Studio</span>
                    </Button>
                  </Link>
                </div>
              </CardContent>
            </Card>
          </div>
        </>
      )}

      {/* Build / Rebuild Timeline Dialog */}
      <Dialog
        open={buildDialogOpen}
        onOpenChange={setBuildDialogOpen}
        title={timeline ? "Rebuild Editor Timeline" : "Assemble Editor Timeline"}
        description="Build synchronized video, narration, music, SFX, text, and subtitle tracks from Phase 7 & Phase 8 project assets."
        footer={
          <>
            <Button
              variant="outline"
              size="sm"
              onClick={() => setBuildDialogOpen(false)}
              disabled={buildingTimeline}
            >
              Cancel
            </Button>
            <Button
              size="sm"
              onClick={() => void handleBuildTimeline()}
              disabled={buildingTimeline}
            >
              <Clapperboard className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{buildingTimeline ? "Assembling..." : "Assemble Timeline"}</span>
            </Button>
          </>
        }
      >
        <div className="space-y-4 text-xs">
          <div className="space-y-1.5">
            <Label htmlFor="build-fit">Default Clip Aspect Fit</Label>
            <Select
              id="build-fit"
              value={buildFitMode}
              onChange={(e) => setBuildFitMode(e.target.value)}
            >
              <option value="fit_pad">fit_pad (preserve aspect with padding)</option>
              <option value="crop_fill">crop_fill (center crop to fill frame)</option>
              <option value="stretch">stretch</option>
            </Select>
          </div>

          <div className="flex items-center justify-between">
            <span className="text-slate-300">
              Generate estimated script-aligned subtitles
            </span>
            <Switch
              checked={buildGenSubtitles}
              onCheckedChange={setBuildGenSubtitles}
            />
          </div>

          {timeline && (
            <div className="flex items-center justify-between">
              <span className="text-amber-200">
                Replace existing timeline edits (checkpoint saved first)
              </span>
              <Switch
                checked={buildReplaceExisting}
                onCheckedChange={setBuildReplaceExisting}
              />
            </div>
          )}
        </div>
      </Dialog>
    </div>
  );
}
