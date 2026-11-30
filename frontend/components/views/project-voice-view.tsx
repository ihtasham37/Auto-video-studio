"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Clapperboard,
  Download,
  FileText,
  Film,
  Layers,
  Mic,
  Play,
  RefreshCw,
  RotateCcw,
  Scissors,
  Sliders,
  Square,
  Volume2,
  WifiOff,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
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
  BackendRequestError,
  cancelAgentTaskApi,
  cancelVoiceJobApi,
  combineProjectAudioApi,
  exportProjectAudioApi,
  fetchAgentTaskStatusApi,
  fetchModelVoicesApi,
  fetchProjectAudioAssetsApi,
  fetchProjectDetail,
  fetchProjectScriptsApi,
  fetchTtsModelsApi,
  fetchVoiceJobStatusApi,
  generateVoiceApi,
  getProjectAssetDownloadUrl,
  normalizeProjectAudioApi,
  previewVoiceApi,
  retryVoiceSectionApi,
  trimSilenceProjectAudioApi,
} from "@/lib/api-client";
import { formatBytes, formatDurationSeconds, formatTimestamp } from "@/lib/formatters";
import type {
  AudioAsset,
  ProjectDetailResponse,
  ScriptDetail,
  TTSModelCapabilities,
  VoiceDescriptor,
  VoiceGenerationJob,
} from "@/types/api";
import { AudioGenerationMode, AudioOutputFormat } from "@/types/api";

interface ProjectVoiceViewProps {
  projectId: string;
}

export function ProjectVoiceView({ projectId }: ProjectVoiceViewProps) {
  const { apiBaseUrl, backend, refreshProjects, pushToast } = useStudio();

  const [projectDetail, setProjectDetail] = useState<ProjectDetailResponse | null>(null);
  const [scripts, setScripts] = useState<ScriptDetail[]>([]);
  const [selectedScriptId, setSelectedScriptId] = useState("");
  const [ttsModels, setTtsModels] = useState<TTSModelCapabilities[]>([]);
  const [mp3ExportAvailable, setMp3ExportAvailable] = useState(false);
  const [ffmpegAvailable, setFfmpegAvailable] = useState(false);
  const [audioAssets, setAudioAssets] = useState<AudioAsset[]>([]);
  const [voiceJobs, setVoiceJobs] = useState<VoiceGenerationJob[]>([]);
  const [activeJob, setActiveJob] = useState<VoiceGenerationJob | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  // Voice & TTS Settings (gated dynamically by selectedModel capabilities)
  const [selectedModelId, setSelectedModelId] = useState("");
  const [voices, setVoices] = useState<VoiceDescriptor[]>([]);
  const [selectedLanguage, setSelectedLanguage] = useState("en");
  const [genderFilter, setGenderFilter] = useState("");
  const [selectedVoiceId, setSelectedVoiceId] = useState("narrator_default");
  const [speed, setSpeed] = useState(1.0);
  const [pitch, setPitch] = useState(0.0);
  const [volume, setVolume] = useState(1.0);
  const [sampleRate, setSampleRate] = useState(24000);
  const [outputFormat, setOutputFormat] = useState<AudioOutputFormat>(AudioOutputFormat.WAV);

  // Voice Preview State
  const [previewText, setPreviewText] = useState(
    "Welcome to DocuStudio AI. Here is a quick voice clarity and pacing sample."
  );
  const [previewLoading, setPreviewLoading] = useState(false);
  const [latestPreviewAsset, setLatestPreviewAsset] = useState<AudioAsset | null>(null);

  // Full / Section Generation Options
  const [generationMode, setGenerationMode] = useState<AudioGenerationMode>(
    AudioGenerationMode.BATCH_COMBINED
  );
  const [pauseBetweenMs, setPauseBetweenMs] = useState(450);
  const [trimSilence, setTrimSilence] = useState(false);
  const [normalizeVolume, setNormalizeVolume] = useState(true);
  const [unloadAfter, setUnloadAfter] = useState(false);
  const [generatingVoice, setGeneratingVoice] = useState(false);
  const [retryingSectionId, setRetryingSectionId] = useState<string | null>(null);

  // Post-processing state
  const [selectedCombineAssetIds, setSelectedCombineAssetIds] = useState<string[]>([]);
  const [processingAssetId, setProcessingAssetId] = useState("");
  const [processingBusy, setProcessingBusy] = useState(false);
  const [normalizeTargetVol, setNormalizeTargetVol] = useState(1.0);
  const [exportFormat, setExportFormat] = useState<AudioOutputFormat>(AudioOutputFormat.WAV);

  const pollTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const selectedModel = useMemo(
    () => ttsModels.find((m) => m.model_id === selectedModelId) ?? ttsModels[0] ?? null,
    [ttsModels, selectedModelId]
  );

  const approvedScripts = useMemo(
    () => scripts.filter((s) => s.is_approved),
    [scripts]
  );

  const selectedApprovedScript = useMemo(
    () => approvedScripts.find((s) => s.script_id === selectedScriptId) ?? approvedScripts[0] ?? null,
    [approvedScripts, selectedScriptId]
  );

  const loadWorkspace = useCallback(
    async (preferredJobId?: string) => {
      setLoading(true);
      setErrorBanner(null);
      try {
        const [detailResp, scriptsResp, ttsResp, audioResp] = await Promise.all([
          fetchProjectDetail(apiBaseUrl, projectId),
          fetchProjectScriptsApi(apiBaseUrl, projectId),
          fetchTtsModelsApi(apiBaseUrl),
          fetchProjectAudioAssetsApi(apiBaseUrl, projectId),
        ]);
        setProjectDetail(detailResp.data);
        setScripts(scriptsResp.data.scripts);
        const approved = scriptsResp.data.scripts.filter((s) => s.is_approved);
        if (approved.length > 0) {
          setSelectedScriptId((prev) =>
            approved.some((a) => a.script_id === prev) ? prev : approved[0].script_id
          );
        }
        setTtsModels(ttsResp.data.models);
        setFfmpegAvailable(ttsResp.data.ffmpeg_available);
        setMp3ExportAvailable(ttsResp.data.mp3_export_available);

        if (ttsResp.data.models.length > 0) {
          setSelectedModelId((prev) => {
            if (prev && ttsResp.data.models.some((m) => m.model_id === prev)) {
              return prev;
            }
            const ready =
              ttsResp.data.models.find((m) => m.cached && m.compatible) ??
              ttsResp.data.models[0];
            return ready.model_id;
          });
        }

        setAudioAssets(audioResp.data.assets);
        setVoiceJobs(audioResp.data.jobs);
        const targetJobId = preferredJobId || activeJob?.voice_job_id;
        const matchedJob =
          audioResp.data.jobs.find((j) => j.voice_job_id === targetJobId) ??
          audioResp.data.jobs[0] ??
          null;
        setActiveJob(matchedJob);

        if (!processingAssetId && audioResp.data.assets.length > 0) {
          setProcessingAssetId(audioResp.data.assets[0].audio_asset_id);
        }
      } catch (error) {
        setErrorBanner(
          error instanceof BackendRequestError
            ? error.message
            : "Unable to load Voice Studio workspace."
        );
      } finally {
        setLoading(false);
      }
    },
    [activeJob?.voice_job_id, apiBaseUrl, processingAssetId, projectId]
  );

  useEffect(() => {
    void loadWorkspace();
    return () => {
      if (pollTimerRef.current) clearTimeout(pollTimerRef.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [apiBaseUrl, projectId]);

  // Keep model defaults & voices synchronized when selectedModel or filters change
  useEffect(() => {
    if (!selectedModel) return;
    if (
      selectedModel.supported_languages.length > 0 &&
      !selectedModel.supported_languages.includes(selectedLanguage)
    ) {
      setSelectedLanguage(selectedModel.supported_languages[0]);
    }
    if (
      selectedModel.supported_sample_rates.length > 0 &&
      !selectedModel.supported_sample_rates.includes(sampleRate)
    ) {
      setSampleRate(selectedModel.supported_sample_rates[0]);
    }
    if (!selectedModel.supports_gender_selection && genderFilter !== "") {
      setGenderFilter("");
    }
    if (
      outputFormat === AudioOutputFormat.MP3 &&
      (!mp3ExportAvailable || !selectedModel.supported_formats.includes("mp3"))
    ) {
      setOutputFormat(AudioOutputFormat.WAV);
    }
  }, [
    selectedModel,
    selectedLanguage,
    sampleRate,
    genderFilter,
    outputFormat,
    mp3ExportAvailable,
  ]);

  useEffect(() => {
    if (!selectedModel) return;
    let cancelled = false;
    const loadVoices = async () => {
      try {
        const resp = await fetchModelVoicesApi(apiBaseUrl, selectedModel.model_id, {
          language: selectedLanguage || undefined,
          gender: selectedModel.supports_gender_selection && genderFilter ? genderFilter : undefined,
        });
        if (cancelled) return;
        const nextVoices = resp.data.voices;
        setVoices(nextVoices);
        if (
          nextVoices.length > 0 &&
          !nextVoices.some((v) => v.voice_id === selectedVoiceId)
        ) {
          setSelectedVoiceId(nextVoices[0].voice_id);
        }
      } catch {
        if (!cancelled) {
          setVoices(selectedModel.voices);
        }
      }
    };
    void loadVoices();
    return () => {
      cancelled = true;
    };
  }, [apiBaseUrl, genderFilter, selectedLanguage, selectedModel, selectedVoiceId]);

  const pollPreviewTask = useCallback(
    async (taskId: string) => {
      if (pollTimerRef.current) clearTimeout(pollTimerRef.current);
      try {
        const resp = await fetchAgentTaskStatusApi(apiBaseUrl, taskId);
        const task = resp.data;
        if (task.status === "queued" || task.status === "running") {
          pollTimerRef.current = setTimeout(() => void pollPreviewTask(taskId), 1500);
          return;
        }
        setPreviewLoading(false);
        if (task.status === "completed") {
          const audioResp = await fetchProjectAudioAssetsApi(apiBaseUrl, projectId);
          setAudioAssets(audioResp.data.assets);
          const createdId = task.result_payload?.audio_asset_id;
          const match =
            audioResp.data.assets.find((a) => a.audio_asset_id === createdId) ??
            audioResp.data.assets.find((a) => a.role === "preview") ??
            null;
          setLatestPreviewAsset(match);
          pushToast("Voice preview ready", task.message, "success");
        } else {
          const msg = task.error_message || task.message || "Voice preview failed.";
          setErrorBanner(task.error_code ? `[${task.error_code}] ${msg}` : msg);
          pushToast("Voice preview failed", msg, "error");
        }
      } catch (error) {
        setPreviewLoading(false);
        pushToast(
          "Preview poll failed",
          error instanceof BackendRequestError ? error.message : "Backend request failed.",
          "error"
        );
      }
    },
    [apiBaseUrl, projectId, pushToast]
  );

  const pollVoiceJob = useCallback(
    async (voiceJobId: string) => {
      if (pollTimerRef.current) clearTimeout(pollTimerRef.current);
      try {
        const resp = await fetchVoiceJobStatusApi(apiBaseUrl, projectId, voiceJobId);
        const job = resp.data;
        setActiveJob(job);
        if (job.status === "queued" || job.status === "running") {
          pollTimerRef.current = setTimeout(() => void pollVoiceJob(voiceJobId), 1500);
          return;
        }
        setGeneratingVoice(false);
        setRetryingSectionId(null);
        await Promise.all([loadWorkspace(job.voice_job_id), refreshProjects()]);
        if (job.status === "completed") {
          pushToast("Narration generated", "All voice sections validated and saved.", "success");
        } else if (job.status === "completed_with_errors") {
          pushToast(
            "Partial voice generation",
            `${job.completed_sections} completed, ${job.failed_sections} failed. You can retry only failed sections.`,
            "info"
          );
        } else if (job.status === "cancelled") {
          pushToast("Voice job cancelled", "Completed section assets remain saved.", "info");
        } else {
          pushToast(
            "Voice generation failed",
            job.error_message || "Voice synthesis failed.",
            "error"
          );
        }
      } catch (error) {
        setGeneratingVoice(false);
        setRetryingSectionId(null);
        setErrorBanner(
          error instanceof BackendRequestError
            ? error.message
            : "Unable to poll voice job status."
        );
      }
    },
    [apiBaseUrl, loadWorkspace, projectId, pushToast, refreshProjects]
  );

  const handlePreviewVoice = async () => {
    if (!selectedModel) return;
    if (previewText.trim().length < 4) {
      pushToast("Sample text required", "Enter at least 4 characters to preview.", "error");
      return;
    }
    setPreviewLoading(true);
    setErrorBanner(null);
    try {
      const resp = await previewVoiceApi(apiBaseUrl, projectId, {
        model_id: selectedModel.model_id,
        voice_id: selectedVoiceId,
        language: selectedLanguage,
        sample_text: previewText.trim(),
        speed: selectedModel.supports_speed ? speed : 1.0,
        pitch: selectedModel.supports_pitch ? pitch : null,
        volume: selectedModel.supports_volume ? volume : 1.0,
        sample_rate: sampleRate,
        output_format: outputFormat,
      });
      if (resp.data.task_id && (resp.data.status === "queued" || resp.data.status === "running")) {
        pushToast("Preview queued on GPU runtime", resp.data.message, "info");
        void pollPreviewTask(resp.data.task_id);
        return;
      }
      if (resp.data.audio_asset) {
        setLatestPreviewAsset(resp.data.audio_asset);
        setAudioAssets((prev) => [resp.data.audio_asset!, ...prev]);
        pushToast("Voice preview generated", resp.data.message, "success");
      }
      setPreviewLoading(false);
    } catch (error) {
      setPreviewLoading(false);
      const msg =
        error instanceof BackendRequestError ? error.message : "Voice preview failed.";
      setErrorBanner(msg);
      pushToast("Voice preview failed", msg, "error");
    }
  };

  const handleGenerateNarration = async () => {
    if (!selectedApprovedScript || !selectedModel) return;
    setGeneratingVoice(true);
    setErrorBanner(null);
    try {
      const resp = await generateVoiceApi(apiBaseUrl, projectId, {
        script_id: selectedApprovedScript.script_id,
        model_id: selectedModel.model_id,
        language: selectedLanguage,
        voice_id: selectedVoiceId,
        gender: selectedModel.supports_gender_selection && genderFilter ? genderFilter : null,
        speed: selectedModel.supports_speed ? speed : 1.0,
        pitch: selectedModel.supports_pitch ? pitch : null,
        volume: selectedModel.supports_volume ? volume : 1.0,
        output_format: outputFormat,
        sample_rate: sampleRate,
        pause_between_sections_ms: pauseBetweenMs,
        mode: generationMode,
        trim_silence: trimSilence,
        normalize_volume: normalizeVolume,
        unload_after: unloadAfter,
      });
      const job = resp.data;
      setActiveJob(job);
      if (job.status === "queued" || job.status === "running") {
        pushToast("Voice narration queued", `Job ${job.voice_job_id} dispatched.`, "info");
        void pollVoiceJob(job.voice_job_id);
        return;
      }
      setGeneratingVoice(false);
      await Promise.all([loadWorkspace(job.voice_job_id), refreshProjects()]);
      if (job.status === "completed") {
        pushToast("Narration generated", "Audio validated and saved.", "success");
      } else {
        pushToast(
          "Voice job finished",
          job.error_message || `Status: ${job.status}`,
          job.status === "failed" ? "error" : "info"
        );
      }
    } catch (error) {
      setGeneratingVoice(false);
      const msg =
        error instanceof BackendRequestError ? error.message : "Voice generation failed.";
      const code = error instanceof BackendRequestError ? error.code : "ERROR";
      setErrorBanner(`[${code}] ${msg}`);
      pushToast("Voice generation failed", msg, "error");
    }
  };

  const handleRetrySection = async (sectionId: string) => {
    if (!activeJob) return;
    setRetryingSectionId(sectionId);
    setErrorBanner(null);
    try {
      const resp = await retryVoiceSectionApi(
        apiBaseUrl,
        projectId,
        activeJob.voice_job_id,
        sectionId,
        {
          model_id: selectedModel?.model_id,
          voice_id: selectedVoiceId,
        }
      );
      const job = resp.data;
      setActiveJob(job);
      if (job.status === "queued" || job.status === "running") {
        void pollVoiceJob(job.voice_job_id);
        return;
      }
      setRetryingSectionId(null);
      await loadWorkspace(job.voice_job_id);
      pushToast("Section retry processed", `Job status: ${job.status}`, "success");
    } catch (error) {
      setRetryingSectionId(null);
      const msg =
        error instanceof BackendRequestError ? error.message : "Section retry failed.";
      setErrorBanner(msg);
      pushToast("Retry failed", msg, "error");
    }
  };

  const handleCancelJob = async () => {
    if (!activeJob) return;
    try {
      if (activeJob.task_id) {
        await cancelAgentTaskApi(apiBaseUrl, activeJob.task_id);
      }
      const resp = await cancelVoiceJobApi(apiBaseUrl, projectId, activeJob.voice_job_id);
      setActiveJob(resp.data);
      setGeneratingVoice(false);
      pushToast("Voice job cancellation requested", "Pending sections halted.", "info");
    } catch (error) {
      pushToast(
        "Cancel failed",
        error instanceof BackendRequestError ? error.message : "Unable to cancel job.",
        "error"
      );
    }
  };

  const handleAudioProcessing = async (
    action: "combine" | "normalize" | "trim" | "export"
  ) => {
    setProcessingBusy(true);
    setErrorBanner(null);
    try {
      let message = "Audio processed";
      if (action === "combine") {
        if (selectedCombineAssetIds.length === 0) {
          pushToast("Select tracks", "Select one or more audio tracks to combine.", "info");
          setProcessingBusy(false);
          return;
        }
        const resp = await combineProjectAudioApi(apiBaseUrl, projectId, {
          audio_asset_ids: selectedCombineAssetIds,
          pause_between_sections_ms: pauseBetweenMs,
          sample_rate: sampleRate,
          output_format: exportFormat,
          normalize_volume: normalizeVolume,
          trim_silence: trimSilence,
          script_id: selectedApprovedScript?.script_id ?? null,
          voice_job_id: activeJob?.voice_job_id ?? null,
        });
        message = resp.data.message;
      } else if (action === "normalize") {
        if (!processingAssetId) {
          pushToast("Select audio asset", "Choose an audio asset first.", "info");
          setProcessingBusy(false);
          return;
        }
        const resp = await normalizeProjectAudioApi(apiBaseUrl, projectId, {
          audio_asset_id: processingAssetId,
          volume: normalizeTargetVol,
        });
        message = resp.data.message;
      } else if (action === "trim") {
        if (!processingAssetId) {
          pushToast("Select audio asset", "Choose an audio asset first.", "info");
          setProcessingBusy(false);
          return;
        }
        const resp = await trimSilenceProjectAudioApi(apiBaseUrl, projectId, {
          audio_asset_id: processingAssetId,
        });
        message = resp.data.message;
      } else {
        if (!processingAssetId) {
          pushToast("Select audio asset", "Choose an audio asset first.", "info");
          setProcessingBusy(false);
          return;
        }
        const resp = await exportProjectAudioApi(apiBaseUrl, projectId, {
          audio_asset_id: processingAssetId,
          output_format: exportFormat,
          sample_rate: sampleRate,
        });
        message = resp.data.message;
      }
      await loadWorkspace(activeJob?.voice_job_id);
      pushToast("Non-destructive audio saved", message, "success");
    } catch (error) {
      const msg =
        error instanceof BackendRequestError ? error.message : "Audio processing failed.";
      setErrorBanner(msg);
      pushToast("Audio processing failed", msg, "error");
    } finally {
      setProcessingBusy(false);
    }
  };

  const previewAssets = useMemo(
    () => audioAssets.filter((a) => a.role === "preview"),
    [audioAssets]
  );

  const runtimeConnected = Boolean(backend.runtimeStatus?.connected);

  if (loading && !projectDetail) {
    return (
      <Card glass>
        <CardContent className="py-16 text-center space-y-2">
          <RefreshCw className="h-6 w-6 animate-spin text-cyan-400 mx-auto" aria-hidden="true" />
          <p className="text-sm text-slate-300">Loading Voice Studio workspace...</p>
        </CardContent>
      </Card>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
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
              {projectDetail?.project.project_name ?? projectId}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <h2 className="text-2xl font-semibold tracking-tight text-slate-100">
              Voice & Audio Generation Studio
            </h2>
            <StatusIndicator
              tone={runtimeConnected ? "nominal" : "warning"}
              label={
                runtimeConnected
                  ? `Runtime Connected (${backend.runtimeStatus?.provider ?? "worker"})`
                  : "Runtime Disconnected"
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
          <Link href={`/projects/${encodeURIComponent(projectId)}/script`}>
            <Button variant="outline" size="sm">
              <FileText className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Open Script Studio</span>
            </Button>
          </Link>
          <Link href={`/projects/${encodeURIComponent(projectId)}/visual`}>
            <Button variant="outline" size="sm">
              <Film className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Open Visual Studio</span>
            </Button>
          </Link>
          <Link href={`/projects/${encodeURIComponent(projectId)}/editor`}>
            <Button variant="outline" size="sm">
              <Clapperboard className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Video Editor</span>
            </Button>
          </Link>
        </div>
      </div>

      {/* Script Approval Guard */}
      {approvedScripts.length === 0 && (
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-xs text-amber-200 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-start gap-2.5">
            <AlertTriangle className="h-4 w-4 text-amber-400 shrink-0 mt-0.5" aria-hidden="true" />
            <div>
              <p className="font-medium text-amber-100">
                Approved script required for full narration synthesis
              </p>
              <p className="text-amber-200/85 mt-0.5">
                {scripts.length === 0
                  ? "No script exists yet for this project. Generate and approve a script in Script Studio first."
                  : "Draft script exists, but it must be approved before full voice synthesis. You can still test Voice Previews below."}
              </p>
            </div>
          </div>
          <Link href={`/projects/${encodeURIComponent(projectId)}/script`} className="shrink-0">
            <Button size="sm" variant="outline">
              Go to Script Studio
            </Button>
          </Link>
        </div>
      )}

      {!runtimeConnected && (
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-xs text-amber-200 flex items-start gap-2.5">
          <WifiOff className="h-4 w-4 text-amber-400 shrink-0 mt-0.5" aria-hidden="true" />
          <p>
            Runtime disconnected. New TTS previews and narration synthesis require an active
            runtime with a downloaded TTS model. Post-processing and downloads on existing
            validated audio assets remain available.
          </p>
        </div>
      )}

      {errorBanner && (
        <div className="rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-xs text-red-200 flex items-start gap-2.5">
          <AlertTriangle className="h-4 w-4 text-red-400 shrink-0 mt-0.5" aria-hidden="true" />
          <p className="break-words">{errorBanner}</p>
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
        {/* Left: TTS Model Discovery, Dynamic Capability Controls & Voice Preview */}
        <div className="xl:col-span-5 space-y-6">
          <Card glass>
            <CardHeader className="pb-3">
              <CardTitle className="text-base flex items-center gap-2">
                <Sliders className="h-4 w-4 text-cyan-400" aria-hidden="true" />
                <span>TTS Model & Voice Controls</span>
              </CardTitle>
              <CardDescription className="text-xs">
                Controls adjust dynamically to match the selected model&apos;s verified capabilities.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4 text-xs">
              <div className="space-y-1.5">
                <Label htmlFor="tts-model">TTS Model</Label>
                <Select
                  id="tts-model"
                  value={selectedModel?.model_id ?? ""}
                  onChange={(e) => setSelectedModelId(e.target.value)}
                >
                  {ttsModels.map((model) => (
                    <option key={model.model_id} value={model.model_id}>
                      {model.display_name} (
                      {model.cached ? "Cached" : "Not Downloaded"} ·{" "}
                      {model.compatible ? "Compatible" : model.compatibility_status})
                    </option>
                  ))}
                </Select>
                {selectedModel && (
                  <p className="text-[11px] text-slate-400">
                    {selectedModel.compatibility_reason}
                  </p>
                )}
              </div>

              {selectedModel && (
                <>
                  <div className="grid grid-cols-2 gap-3">
                    <div className="space-y-1.5">
                      <Label htmlFor="tts-language">Language</Label>
                      <Select
                        id="tts-language"
                        value={selectedLanguage}
                        onChange={(e) => setSelectedLanguage(e.target.value)}
                      >
                        {selectedModel.supported_languages.map((lang) => (
                          <option key={lang} value={lang}>
                            {lang}
                          </option>
                        ))}
                      </Select>
                    </div>

                    {selectedModel.supports_gender_selection && (
                      <div className="space-y-1.5">
                        <Label htmlFor="tts-gender">Gender Filter</Label>
                        <Select
                          id="tts-gender"
                          value={genderFilter}
                          onChange={(e) => setGenderFilter(e.target.value)}
                        >
                          <option value="">All Voices</option>
                          <option value="female">Female</option>
                          <option value="male">Male</option>
                          <option value="neutral">Neutral</option>
                        </Select>
                      </div>
                    )}
                  </div>

                  <div className="space-y-1.5">
                    <Label htmlFor="tts-voice">Voice Preset</Label>
                    <Select
                      id="tts-voice"
                      value={selectedVoiceId}
                      onChange={(e) => setSelectedVoiceId(e.target.value)}
                    >
                      {voices.map((v) => (
                        <option key={v.voice_id} value={v.voice_id}>
                          {v.name}
                          {v.gender ? ` · ${v.gender}` : ""} ({v.style})
                        </option>
                      ))}
                    </Select>
                  </div>

                  {/* Capability-gated tuning sliders */}
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    {selectedModel.supports_speed && (
                      <div className="space-y-1">
                        <div className="flex items-center justify-between">
                          <Label htmlFor="tts-speed">Speaking Speed</Label>
                          <span className="font-mono text-slate-300 tabular-nums">
                            {speed.toFixed(2)}x
                          </span>
                        </div>
                        <input
                          id="tts-speed"
                          type="range"
                          min={0.5}
                          max={2.0}
                          step={0.05}
                          value={speed}
                          onChange={(e) => setSpeed(Number(e.target.value))}
                          className="w-full accent-cyan-400 cursor-pointer"
                        />
                      </div>
                    )}

                    {selectedModel.supports_pitch && (
                      <div className="space-y-1">
                        <div className="flex items-center justify-between">
                          <Label htmlFor="tts-pitch">Pitch Shift</Label>
                          <span className="font-mono text-slate-300 tabular-nums">
                            {pitch > 0 ? `+${pitch}` : pitch} st
                          </span>
                        </div>
                        <input
                          id="tts-pitch"
                          type="range"
                          min={-12}
                          max={12}
                          step={1}
                          value={pitch}
                          onChange={(e) => setPitch(Number(e.target.value))}
                          className="w-full accent-cyan-400 cursor-pointer"
                        />
                      </div>
                    )}

                    {selectedModel.supports_volume && (
                      <div className="space-y-1">
                        <div className="flex items-center justify-between">
                          <Label htmlFor="tts-volume">Gain / Volume</Label>
                          <span className="font-mono text-slate-300 tabular-nums">
                            {volume.toFixed(2)}x
                          </span>
                        </div>
                        <input
                          id="tts-volume"
                          type="range"
                          min={0.2}
                          max={2.0}
                          step={0.05}
                          value={volume}
                          onChange={(e) => setVolume(Number(e.target.value))}
                          className="w-full accent-cyan-400 cursor-pointer"
                        />
                      </div>
                    )}
                  </div>

                  <div className="grid grid-cols-2 gap-3">
                    <div className="space-y-1.5">
                      <Label htmlFor="tts-format">Audio Format</Label>
                      <Select
                        id="tts-format"
                        value={outputFormat}
                        onChange={(e) =>
                          setOutputFormat(e.target.value as AudioOutputFormat)
                        }
                      >
                        {selectedModel.supported_formats.map((fmt) => {
                          const disabledMp3 = fmt === "mp3" && !mp3ExportAvailable;
                          return (
                            <option key={fmt} value={fmt} disabled={disabledMp3}>
                              {fmt.toUpperCase()}
                              {disabledMp3 ? " (FFmpeg MP3 encoder unavailable)" : ""}
                            </option>
                          );
                        })}
                      </Select>
                    </div>

                    <div className="space-y-1.5">
                      <Label htmlFor="tts-rate">Sample Rate</Label>
                      <Select
                        id="tts-rate"
                        value={String(sampleRate)}
                        onChange={(e) => setSampleRate(Number(e.target.value))}
                      >
                        {selectedModel.supported_sample_rates.map((rate) => (
                          <option key={rate} value={String(rate)}>
                            {rate} Hz
                          </option>
                        ))}
                      </Select>
                    </div>
                  </div>
                </>
              )}
            </CardContent>
          </Card>

          {/* Voice Preview Studio */}
          <Card glass>
            <CardHeader className="pb-3">
              <CardTitle className="text-base flex items-center gap-2">
                <Volume2 className="h-4 w-4 text-indigo-400" aria-hidden="true" />
                <span>Voice Preview Sample</span>
              </CardTitle>
              <CardDescription className="text-xs">
                Test voices on a short sample clip before synthesizing the full script.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4 text-xs">
              {selectedModel && !selectedModel.supports_preview ? (
                <p className="text-amber-300">
                  The selected TTS model reports supports_preview=false. Choose another
                  model to generate short previews.
                </p>
              ) : (
                <>
                  <div className="space-y-1.5">
                    <Label htmlFor="preview-text">Preview Sample Text</Label>
                    <Textarea
                      id="preview-text"
                      rows={2}
                      value={previewText}
                      onChange={(e) => setPreviewText(e.target.value)}
                      maxLength={400}
                    />
                  </div>
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={!runtimeConnected || !selectedModel || previewLoading}
                    onClick={() => void handlePreviewVoice()}
                    className="w-full"
                  >
                    <Play className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>
                      {previewLoading ? "Generating Preview..." : "Generate Voice Preview"}
                    </span>
                  </Button>
                </>
              )}

              {latestPreviewAsset && (
                <div className="rounded border border-cyan-500/30 bg-slate-900/70 p-3 space-y-2">
                  <div className="flex items-center justify-between text-[11px] text-slate-300">
                    <span className="font-medium">
                      Latest Preview ({latestPreviewAsset.voice_id})
                    </span>
                    <span className="font-mono tabular-nums text-slate-400">
                      {latestPreviewAsset.audio_format.toUpperCase()} ·{" "}
                      {latestPreviewAsset.sample_rate} Hz ·{" "}
                      {latestPreviewAsset.duration_seconds.toFixed(2)}s
                    </span>
                  </div>
                  <audio
                    controls
                    className="w-full h-8"
                    src={getProjectAssetDownloadUrl(
                      apiBaseUrl,
                      projectId,
                      latestPreviewAsset.asset_id
                    )}
                  />
                </div>
              )}

              {previewAssets.length > 0 && (
                <div className="space-y-2 pt-1">
                  <p className="text-[11px] font-medium text-slate-400">
                    Recent Previews for Comparison ({previewAssets.length})
                  </p>
                  <div className="space-y-2 max-h-48 overflow-y-auto pr-1">
                    {previewAssets.slice(0, 5).map((clip) => (
                      <div
                        key={clip.audio_asset_id}
                        className="rounded border border-border bg-slate-900/50 p-2.5 space-y-1.5"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-[11px] text-slate-200 truncate">
                            {clip.model_id} · {clip.voice_id}
                          </span>
                          <Button
                            size="sm"
                            variant="ghost"
                            className="h-6 px-2 text-[11px]"
                            onClick={() => {
                              if (clip.model_id) setSelectedModelId(clip.model_id);
                              if (clip.voice_id) setSelectedVoiceId(clip.voice_id);
                              pushToast("Voice selected", `Selected ${clip.voice_id}.`, "info");
                            }}
                          >
                            Use Voice
                          </Button>
                        </div>
                        <audio
                          controls
                          className="w-full h-8"
                          src={getProjectAssetDownloadUrl(
                            apiBaseUrl,
                            projectId,
                            clip.asset_id
                          )}
                        />
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </CardContent>
          </Card>
        </div>

        {/* Right: Narration Generation, Section Progress & Post-Processing */}
        <div className="xl:col-span-7 space-y-6">
          <Card glass>
            <CardHeader className="pb-3">
              <CardTitle className="text-base flex items-center gap-2">
                <Mic className="h-4 w-4 text-cyan-400" aria-hidden="true" />
                <span>Narration Synthesis</span>
              </CardTitle>
              <CardDescription className="text-xs">
                Synthesize an approved script in full, section-by-section, or batch-combined mode.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4 text-xs">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div className="space-y-1.5">
                  <Label htmlFor="voice-script-select">Approved Script</Label>
                  <Select
                    id="voice-script-select"
                    value={selectedApprovedScript?.script_id ?? ""}
                    onChange={(e) => setSelectedScriptId(e.target.value)}
                    disabled={approvedScripts.length === 0}
                  >
                    {approvedScripts.length === 0 ? (
                      <option value="">No approved script available</option>
                    ) : (
                      approvedScripts.map((scr) => (
                        <option key={scr.script_id} value={scr.script_id}>
                          {scr.title} (Approved v{scr.approved_version ?? scr.current_version})
                        </option>
                      ))
                    )}
                  </Select>
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor="voice-gen-mode">Generation Mode</Label>
                  <Select
                    id="voice-gen-mode"
                    value={generationMode}
                    onChange={(e) =>
                      setGenerationMode(e.target.value as AudioGenerationMode)
                    }
                  >
                    <option value={AudioGenerationMode.BATCH_COMBINED}>
                      Batch Combined (Per-Section + Master Track)
                    </option>
                    <option value={AudioGenerationMode.SECTION_BY_SECTION}>
                      Section-by-Section (Individual Tracks)
                    </option>
                    <option value={AudioGenerationMode.FULL_SCRIPT}>
                      Full Script (Single Continuous Track)
                    </option>
                  </Select>
                </div>
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <div className="space-y-1.5">
                  <Label htmlFor="pause-ms">Pause Between Sections (ms)</Label>
                  <Input
                    id="pause-ms"
                    type="number"
                    min={0}
                    max={5000}
                    step={50}
                    value={pauseBetweenMs}
                    onChange={(e) => setPauseBetweenMs(Number(e.target.value) || 0)}
                  />
                </div>
                <div className="flex items-center justify-between rounded border border-border px-3 py-2">
                  <Label htmlFor="trim-silence" className="cursor-pointer">
                    Trim Silence
                  </Label>
                  <Switch
                    id="trim-silence"
                    checked={trimSilence}
                    onCheckedChange={setTrimSilence}
                  />
                </div>
                <div className="flex items-center justify-between rounded border border-border px-3 py-2">
                  <Label htmlFor="norm-vol" className="cursor-pointer">
                    Normalize Volume
                  </Label>
                  <Switch
                    id="norm-vol"
                    checked={normalizeVolume}
                    onCheckedChange={setNormalizeVolume}
                  />
                </div>
              </div>

              <div className="flex items-center justify-between">
                <Label htmlFor="unload-tts" className="cursor-pointer text-slate-300">
                  Unload TTS model from GPU after completion
                </Label>
                <Switch
                  id="unload-tts"
                  checked={unloadAfter}
                  onCheckedChange={setUnloadAfter}
                />
              </div>

              <div className="flex flex-wrap items-center gap-2 pt-1">
                <Button
                  size="sm"
                  disabled={
                    !runtimeConnected ||
                    !selectedApprovedScript ||
                    !selectedModel ||
                    generatingVoice
                  }
                  onClick={() => void handleGenerateNarration()}
                >
                  <Mic className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>
                    {generatingVoice ? "Synthesizing Narration..." : "Generate Narration"}
                  </span>
                </Button>

                {activeJob &&
                  (activeJob.status === "queued" || activeJob.status === "running") && (
                    <Button
                      size="sm"
                      variant="destructive"
                      onClick={() => void handleCancelJob()}
                    >
                      <Square className="h-3 w-3" aria-hidden="true" />
                      <span>Cancel Job</span>
                    </Button>
                  )}
              </div>
            </CardContent>
          </Card>

          {/* Active / Selected Voice Job Monitor */}
          {voiceJobs.length > 0 && activeJob && (
            <Card glass>
              <CardHeader className="pb-3">
                <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                  <div>
                    <CardTitle className="text-base">
                      Voice Job Progress & Section Tracks
                    </CardTitle>
                    <CardDescription className="text-xs">
                      Mode: {activeJob.mode} · Model: {activeJob.model_id}
                    </CardDescription>
                  </div>
                  {voiceJobs.length > 1 && (
                    <Select
                      aria-label="Select voice job"
                      value={activeJob.voice_job_id}
                      onChange={(e) => {
                        const found = voiceJobs.find(
                          (j) => j.voice_job_id === e.target.value
                        );
                        if (found) setActiveJob(found);
                      }}
                      className="h-8 text-xs w-56"
                    >
                      {voiceJobs.map((j) => (
                        <option key={j.voice_job_id} value={j.voice_job_id}>
                          {j.voice_job_id} ({j.status})
                        </option>
                      ))}
                    </Select>
                  )}
                </div>
              </CardHeader>
              <CardContent className="space-y-4 text-xs">
                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <StatusIndicator
                      tone={
                        activeJob.status === "completed"
                          ? "nominal"
                          : activeJob.status === "completed_with_errors"
                            ? "warning"
                            : activeJob.status === "failed"
                              ? "error"
                              : activeJob.status === "cancelled"
                                ? "neutral"
                                : "loading"
                      }
                      label={activeJob.status}
                    />
                    <span className="font-mono tabular-nums text-slate-300">
                      {activeJob.completed_sections}/{activeJob.total_sections} sections ·{" "}
                      {Math.round(activeJob.progress)}%
                    </span>
                  </div>
                  <Progress
                    value={activeJob.progress}
                    tone={
                      activeJob.status === "completed"
                        ? "success"
                        : activeJob.status === "failed"
                          ? "error"
                          : activeJob.status === "completed_with_errors"
                            ? "warning"
                            : "default"
                    }
                  />
                </div>

                {activeJob.master_audio_asset && (
                  <div className="rounded-md border border-emerald-500/30 bg-emerald-500/10 p-3 space-y-2">
                    <div className="flex items-center justify-between gap-2">
                      <span className="inline-flex items-center gap-1.5 font-medium text-emerald-200">
                        <CheckCircle2 className="h-4 w-4 text-emerald-400" aria-hidden="true" />
                        <span>Combined Master Narration Ready</span>
                      </span>
                      <a
                        href={getProjectAssetDownloadUrl(
                          apiBaseUrl,
                          projectId,
                          activeJob.master_audio_asset.asset_id
                        )}
                        download
                        className="inline-flex items-center gap-1 text-cyan-300 hover:underline"
                      >
                        <Download className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>Download</span>
                      </a>
                    </div>
                    <audio
                      controls
                      className="w-full h-9"
                      src={getProjectAssetDownloadUrl(
                        apiBaseUrl,
                        projectId,
                        activeJob.master_audio_asset.asset_id
                      )}
                    />
                    <p className="font-mono text-[11px] text-emerald-200/80 tabular-nums">
                      {activeJob.master_audio_asset.audio_format.toUpperCase()} ·{" "}
                      {activeJob.master_audio_asset.sample_rate} Hz ·{" "}
                      {formatDurationSeconds(activeJob.master_audio_asset.duration_seconds)} ·{" "}
                      {formatBytes(activeJob.master_audio_asset.file_size_bytes)}
                    </p>
                  </div>
                )}

                {activeJob.sections.length > 0 && (
                  <div className="divide-y divide-border">
                    {activeJob.sections.map((sec) => (
                      <div key={sec.voice_section_id} className="py-3 space-y-2">
                        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                          <div className="min-w-0">
                            <p className="font-medium text-slate-100 truncate">
                              {sec.section_order}. {sec.section_title}
                            </p>
                            {sec.error_message && (
                              <p className="text-[11px] text-red-300 mt-0.5">
                                {sec.error_message}
                              </p>
                            )}
                          </div>

                          <div className="flex items-center gap-2 shrink-0">
                            <StatusIndicator
                              tone={
                                sec.status === "completed"
                                  ? "nominal"
                                  : sec.status === "failed"
                                    ? "error"
                                    : sec.status === "running"
                                      ? "loading"
                                      : "neutral"
                              }
                              label={sec.status}
                            />
                            {(sec.status === "failed" || sec.status === "cancelled") && (
                              <Button
                                size="sm"
                                variant="outline"
                                disabled={
                                  !runtimeConnected || retryingSectionId === sec.section_id
                                }
                                onClick={() => void handleRetrySection(sec.section_id)}
                              >
                                <RotateCcw className="h-3 w-3" aria-hidden="true" />
                                <span>
                                  {retryingSectionId === sec.section_id
                                    ? "Retrying..."
                                    : "Retry Section"}
                                </span>
                              </Button>
                            )}
                          </div>
                        </div>

                        {sec.audio_asset && (
                          <div className="space-y-1">
                            <audio
                              controls
                              className="w-full h-8"
                              src={getProjectAssetDownloadUrl(
                                apiBaseUrl,
                                projectId,
                                sec.audio_asset.asset_id
                              )}
                            />
                            <div className="flex items-center justify-between text-[11px] text-slate-400 font-mono tabular-nums">
                              <span>
                                {sec.audio_asset.audio_format.toUpperCase()} ·{" "}
                                {sec.audio_asset.sample_rate} Hz ·{" "}
                                {sec.audio_asset.duration_seconds.toFixed(2)}s ·{" "}
                                {formatBytes(sec.audio_asset.file_size_bytes)}
                              </span>
                              <a
                                href={getProjectAssetDownloadUrl(
                                  apiBaseUrl,
                                  projectId,
                                  sec.audio_asset.asset_id
                                )}
                                download
                                className="inline-flex items-center gap-1 text-cyan-300 hover:underline font-sans"
                              >
                                <Download className="h-3 w-3" aria-hidden="true" />
                                <span>Download</span>
                              </a>
                            </div>
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </CardContent>
            </Card>
          )}

          {/* Non-Destructive Audio Post-Processing & Validated Assets Library */}
          <Card glass>
            <CardHeader className="pb-3">
              <CardTitle className="text-base flex items-center gap-2">
                <Layers className="h-4 w-4 text-indigo-400" aria-hidden="true" />
                <span>Audio Post-Processing & Validated Assets</span>
              </CardTitle>
              <CardDescription className="text-xs">
                Non-destructive processing saves new derived assets while preserving originals.
                FFmpeg: {ffmpegAvailable ? "Detected" : "Unavailable"} · MP3 Export:{" "}
                {mp3ExportAvailable ? "Available" : "WAV Only"}
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-5 text-xs">
              {audioAssets.length === 0 ? (
                <p className="text-slate-400 py-4 text-center">
                  No validated audio assets stored yet for this project.
                </p>
              ) : (
                <>
                  {/* Single-Track Post Processing */}
                  <div className="rounded-md border border-border bg-slate-900/50 p-3 space-y-3">
                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                      <div className="space-y-1 sm:col-span-2">
                        <Label htmlFor="proc-asset">Source Audio Asset</Label>
                        <Select
                          id="proc-asset"
                          value={processingAssetId}
                          onChange={(e) => setProcessingAssetId(e.target.value)}
                        >
                          {audioAssets.map((a) => (
                            <option key={a.audio_asset_id} value={a.audio_asset_id}>
                              [{a.role}] {a.audio_asset_id} ({a.audio_format.toUpperCase()} ·{" "}
                              {a.duration_seconds.toFixed(2)}s)
                            </option>
                          ))}
                        </Select>
                      </div>

                      <div className="space-y-1">
                        <Label htmlFor="export-fmt">Export Format</Label>
                        <Select
                          id="export-fmt"
                          value={exportFormat}
                          onChange={(e) =>
                            setExportFormat(e.target.value as AudioOutputFormat)
                          }
                        >
                          <option value={AudioOutputFormat.WAV}>WAV (PCM)</option>
                          <option
                            value={AudioOutputFormat.MP3}
                            disabled={!mp3ExportAvailable}
                          >
                            MP3{!mp3ExportAvailable ? " (Unavailable)" : ""}
                          </option>
                        </Select>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={processingBusy || !processingAssetId}
                        onClick={() => void handleAudioProcessing("trim")}
                      >
                        <Scissors className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>Trim Silence</span>
                      </Button>

                      <div className="inline-flex items-center gap-1.5">
                        <Input
                          aria-label="Target volume multiplier"
                          type="number"
                          min={0.2}
                          max={2.0}
                          step={0.1}
                          value={normalizeTargetVol}
                          onChange={(e) =>
                            setNormalizeTargetVol(Number(e.target.value) || 1.0)
                          }
                          className="h-8 w-20 font-mono text-xs"
                        />
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={processingBusy || !processingAssetId}
                          onClick={() => void handleAudioProcessing("normalize")}
                        >
                          <span>Normalize Volume</span>
                        </Button>
                      </div>

                      <Button
                        size="sm"
                        variant="outline"
                        disabled={processingBusy || !processingAssetId}
                        onClick={() => void handleAudioProcessing("export")}
                      >
                        <Download className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>Export as {exportFormat.toUpperCase()}</span>
                      </Button>

                      <Button
                        size="sm"
                        disabled={processingBusy || selectedCombineAssetIds.length === 0}
                        onClick={() => void handleAudioProcessing("combine")}
                      >
                        <Layers className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>Combine Selected ({selectedCombineAssetIds.length})</span>
                      </Button>
                    </div>
                  </div>

                  <Separator />

                  {/* Audio Assets Table / List */}
                  <div className="space-y-3">
                    {audioAssets.map((asset) => {
                      const checked = selectedCombineAssetIds.includes(
                        asset.audio_asset_id
                      );
                      return (
                        <div
                          key={asset.audio_asset_id}
                          className="rounded-md border border-border bg-slate-900/40 p-3 space-y-2"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <label className="inline-flex items-center gap-2 cursor-pointer">
                              <input
                                type="checkbox"
                                checked={checked}
                                onChange={(e) => {
                                  const isOn = e.target.checked;
                                  setSelectedCombineAssetIds((prev) =>
                                    isOn
                                      ? [...prev, asset.audio_asset_id]
                                      : prev.filter((id) => id !== asset.audio_asset_id)
                                  );
                                }}
                                className="rounded border-border accent-cyan-400"
                              />
                              <span className="font-mono text-slate-200 font-medium">
                                {asset.audio_asset_id}
                              </span>
                              <span className="uppercase font-mono text-[11px] text-cyan-300">
                                {asset.role}
                              </span>
                            </label>

                            <div className="flex items-center gap-3 font-mono text-[11px] text-slate-400 tabular-nums">
                              <span>
                                {asset.audio_format.toUpperCase()} · {asset.sample_rate} Hz ·{" "}
                                {asset.duration_seconds.toFixed(2)}s ·{" "}
                                {formatBytes(asset.file_size_bytes)}
                              </span>
                              <a
                                href={getProjectAssetDownloadUrl(
                                  apiBaseUrl,
                                  projectId,
                                  asset.asset_id
                                )}
                                download
                                className="inline-flex items-center gap-1 text-cyan-300 hover:underline font-sans"
                              >
                                <Download className="h-3 w-3" aria-hidden="true" />
                                <span>Download</span>
                              </a>
                            </div>
                          </div>

                          <audio
                            controls
                            className="w-full h-8"
                            src={getProjectAssetDownloadUrl(
                              apiBaseUrl,
                              projectId,
                              asset.asset_id
                            )}
                          />

                          <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
                            <span>
                              {asset.processing_applied.length > 0
                                ? `Processing: ${asset.processing_applied.join(", ")}`
                                : "Raw validated synthesis"}
                              {asset.source_audio_asset_id
                                ? ` · Source: ${asset.source_audio_asset_id}`
                                : ""}
                            </span>
                            <span className="font-mono">
                              SHA-256 {asset.checksum.slice(0, 12)}… ·{" "}
                              {formatTimestamp(asset.created_at)}
                            </span>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </>
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
