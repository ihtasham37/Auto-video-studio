"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Clock,
  FileText,
  Film,
  History,
  Mic,
  RefreshCw,
  RotateCcw,
  Save,
  Sparkles,
  Square,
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
  approveScriptApi,
  BackendRequestError,
  cancelAgentTaskApi,
  fetchAgentTaskStatusApi,
  fetchModels,
  fetchProjectDetail,
  fetchProjectScriptsApi,
  fetchScriptDetailApi,
  fetchScriptVersionsApi,
  generateScriptApi,
  regenerateScriptApi,
  regenerateScriptSectionApi,
  restoreScriptVersionApi,
  updateScriptApi,
} from "@/lib/api-client";
import { formatDurationSeconds, formatTimestamp } from "@/lib/formatters";
import type {
  AgentTaskStatus,
  ModelCatalogItem,
  ProjectDetailResponse,
  ScriptDetail,
  ScriptSection,
  ScriptVersion,
} from "@/types/api";
import { ModelCategory } from "@/types/api";

interface ProjectScriptViewProps {
  projectId: string;
}

function countWords(text: string): number {
  const trimmed = text.trim();
  if (!trimmed) return 0;
  return trimmed.split(/\s+/).length;
}

function estimateSeconds(words: number): number {
  if (words <= 0) return 0;
  return Number(((words / 145) * 60).toFixed(1));
}

export function ProjectScriptView({ projectId }: ProjectScriptViewProps) {
  const { apiBaseUrl, backend, refreshProjects, pushToast } = useStudio();

  const [projectDetail, setProjectDetail] = useState<ProjectDetailResponse | null>(null);
  const [scripts, setScripts] = useState<ScriptDetail[]>([]);
  const [activeScript, setActiveScript] = useState<ScriptDetail | null>(null);
  const [formatPresets, setFormatPresets] = useState<string[]>([
    "Documentary",
    "Storytelling",
    "Educational",
    "Listicle",
    "Tutorial",
    "Analysis",
    "News / Commentary",
  ]);
  const [tonePresets, setTonePresets] = useState<string[]>([
    "Professional",
    "Engaging",
    "Dramatic",
    "Conversational",
    "Investigative",
    "Inspirational",
  ]);
  const [stylePresets, setStylePresets] = useState<string[]>([
    "Analytical Documentary",
    "Narrative Cinema",
    "Clear & Structured",
    "Fast-Paced Briefing",
  ]);
  const [textModels, setTextModels] = useState<ModelCatalogItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  // Generation settings form
  const [topic, setTopic] = useState("");
  const [titleInput, setTitleInput] = useState("");
  const [language, setLanguage] = useState("en");
  const [targetAudience, setTargetAudience] = useState("Curious general audience");
  const [category, setCategory] = useState("Documentary");
  const [targetDurationMinutes, setTargetDurationMinutes] = useState(8);
  const [writingStyle, setWritingStyle] = useState("Analytical Documentary");
  const [tone, setTone] = useState("Professional");
  const [scriptFormat, setScriptFormat] = useState("Documentary");
  const [additionalInstructions, setAdditionalInstructions] = useState("");
  const [includeCta, setIncludeCta] = useState(true);
  const [selectedModelId, setSelectedModelId] = useState("");
  const [allowFallback, setAllowFallback] = useState(true);

  // Active worker task polling
  const [activeTask, setActiveTask] = useState<AgentTaskStatus | null>(null);
  const [generating, setGenerating] = useState(false);

  // Editable script draft state
  const [draftTitle, setDraftTitle] = useState("");
  const [draftIntroduction, setDraftIntroduction] = useState("");
  const [draftConclusion, setDraftConclusion] = useState("");
  const [draftSections, setDraftSections] = useState<ScriptSection[]>([]);
  const [changeNote, setChangeNote] = useState("Manual script edit");
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [approving, setApproving] = useState(false);
  const [focusedAnchor, setFocusedAnchor] = useState<string>("intro");

  // Section regeneration dialog
  const [regenTarget, setRegenTarget] = useState<ScriptSection | null>(null);
  const [regenInstructions, setRegenInstructions] = useState("");
  const [regenLoading, setRegenLoading] = useState(false);

  // Version history dialog
  const [versionsOpen, setVersionsOpen] = useState(false);
  const [versions, setVersions] = useState<ScriptVersion[]>([]);
  const [loadingVersions, setLoadingVersions] = useState(false);
  const [restoringVersion, setRestoringVersion] = useState<number | null>(null);

  const pollTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const syncDraftFromScript = useCallback((script: ScriptDetail | null) => {
    if (!script) {
      setDraftTitle("");
      setDraftIntroduction("");
      setDraftConclusion("");
      setDraftSections([]);
      setDirty(false);
      return;
    }
    setDraftTitle(script.title);
    setDraftIntroduction(script.introduction);
    setDraftConclusion(script.conclusion);
    setDraftSections(script.sections.map((sec) => ({ ...sec })));
    setDirty(false);
  }, []);

  const loadWorkspace = useCallback(
    async (preferredScriptId?: string) => {
      setLoading(true);
      setErrorBanner(null);
      try {
        const [detailResp, scriptsResp, modelsResp] = await Promise.all([
          fetchProjectDetail(apiBaseUrl, projectId),
          fetchProjectScriptsApi(apiBaseUrl, projectId),
          fetchModels(apiBaseUrl, { category: ModelCategory.TEXT_LLM }),
        ]);
        setProjectDetail(detailResp.data);
        setScripts(scriptsResp.data.scripts);
        if (scriptsResp.data.formats.length > 0) {
          setFormatPresets(scriptsResp.data.formats);
        }
        if (scriptsResp.data.tones.length > 0) {
          setTonePresets(scriptsResp.data.tones);
        }
        if (scriptsResp.data.writing_styles.length > 0) {
          setStylePresets(scriptsResp.data.writing_styles);
        }
        setTextModels(modelsResp.data.items);

        // Pre-fill prompt fields from project defaults if topic empty
        setTopic((prev) =>
          prev.trim()
            ? prev
            : detailResp.data.project.description || detailResp.data.project.project_name
        );
        setCategory((prev) => prev || detailResp.data.project.video_type || "Documentary");
        setTargetDurationMinutes((prev) => prev || detailResp.data.project.duration || 8);

        const targetId =
          preferredScriptId ||
          activeScript?.script_id ||
          scriptsResp.data.scripts[0]?.script_id;
        const chosen =
          scriptsResp.data.scripts.find((s) => s.script_id === targetId) ??
          scriptsResp.data.scripts[0] ??
          null;
        setActiveScript(chosen);
        syncDraftFromScript(chosen);
      } catch (error) {
        setErrorBanner(
          error instanceof BackendRequestError
            ? error.message
            : "Unable to load script studio workspace."
        );
      } finally {
        setLoading(false);
      }
    },
    [activeScript?.script_id, apiBaseUrl, projectId, syncDraftFromScript]
  );

  useEffect(() => {
    void loadWorkspace();
    return () => {
      if (pollTimerRef.current) clearTimeout(pollTimerRef.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [apiBaseUrl, projectId]);

  const pollAgentTask = useCallback(
    async (taskId: string, fallbackScriptId?: string | null) => {
      if (pollTimerRef.current) clearTimeout(pollTimerRef.current);
      try {
        const resp = await fetchAgentTaskStatusApi(apiBaseUrl, taskId);
        const task = resp.data;
        setActiveTask(task);
        if (task.status === "queued" || task.status === "running") {
          pollTimerRef.current = setTimeout(() => {
            void pollAgentTask(taskId, fallbackScriptId);
          }, 1500);
          return;
        }
        setGenerating(false);
        setRegenLoading(false);
        if (task.status === "completed") {
          const resultingScriptId =
            typeof task.result_payload?.script_id === "string"
              ? task.result_payload.script_id
              : fallbackScriptId ?? undefined;
          pushToast("Script generation completed", task.message, "success");
          await Promise.all([loadWorkspace(resultingScriptId), refreshProjects()]);
        } else if (task.status === "cancelled") {
          pushToast("Script task cancelled", task.message, "info");
        } else {
          const msg = task.error_message || task.message || "Script task failed.";
          setErrorBanner(
            task.error_code ? `[${task.error_code}] ${msg}` : msg
          );
          pushToast("Script generation failed", msg, "error");
        }
      } catch (error) {
        setGenerating(false);
        setRegenLoading(false);
        setErrorBanner(
          error instanceof BackendRequestError
            ? error.message
            : "Failed to poll script generation task."
        );
      }
    },
    [apiBaseUrl, loadWorkspace, pushToast, refreshProjects]
  );

  const handleSelectScript = async (scriptId: string) => {
    try {
      const resp = await fetchScriptDetailApi(apiBaseUrl, projectId, scriptId);
      setActiveScript(resp.data);
      syncDraftFromScript(resp.data);
    } catch (error) {
      pushToast(
        "Unable to load script",
        error instanceof BackendRequestError ? error.message : "Backend request failed.",
        "error"
      );
    }
  };

  const handleGenerateScript = async (isRegenerate = false) => {
    if (topic.trim().length < 5) {
      pushToast("Topic required", "Enter a topic of at least 5 characters.", "error");
      return;
    }
    setErrorBanner(null);
    setGenerating(true);
    setActiveTask(null);

    const payload = {
      topic: topic.trim(),
      title: titleInput.trim() || null,
      language: language.trim() || "en",
      target_audience: targetAudience.trim() || "Curious general audience",
      category: category.trim() || "Documentary",
      target_duration_minutes: Math.max(1, Number(targetDurationMinutes) || 8),
      writing_style: writingStyle.trim() || "Analytical Documentary",
      tone: tone.trim() || "Professional",
      script_format: scriptFormat.trim() || "Documentary",
      additional_instructions: additionalInstructions.trim(),
      include_cta: includeCta,
      model_id: selectedModelId || null,
      allow_fallback: allowFallback,
      unload_after: false,
    };

    try {
      const resp =
        isRegenerate && activeScript
          ? await regenerateScriptApi(apiBaseUrl, projectId, activeScript.script_id, payload)
          : await generateScriptApi(apiBaseUrl, projectId, payload);

      const dispatch = resp.data;
      if (dispatch.task_id && (dispatch.status === "queued" || dispatch.status === "running")) {
        pushToast(
          "Dispatched to GPU Worker",
          dispatch.message,
          "info"
        );
        void pollAgentTask(dispatch.task_id, dispatch.script_id);
        return;
      }

      if (dispatch.script) {
        setActiveScript(dispatch.script);
        syncDraftFromScript(dispatch.script);
        pushToast("Script generated", dispatch.message, "success");
        await Promise.all([loadWorkspace(dispatch.script.script_id), refreshProjects()]);
      }
      setGenerating(false);
    } catch (error) {
      setGenerating(false);
      const msg =
        error instanceof BackendRequestError ? error.message : "Script generation failed.";
      const code = error instanceof BackendRequestError ? error.code : "ERROR";
      setErrorBanner(`[${code}] ${msg}`);
      pushToast("Script generation failed", msg, "error");
    }
  };

  const handleSaveEdits = async () => {
    if (!activeScript) return;
    if (draftTitle.trim().length < 2) {
      pushToast("Title too short", "Script title must be at least 2 characters.", "error");
      return;
    }
    setSaving(true);
    setErrorBanner(null);
    try {
      const resp = await updateScriptApi(apiBaseUrl, projectId, activeScript.script_id, {
        title: draftTitle.trim(),
        introduction: draftIntroduction,
        conclusion: draftConclusion,
        sections: draftSections.map((sec, index) => ({
          section_id: sec.section_id,
          section_title: sec.section_title.trim() || `Section ${index + 1}`,
          narration_text: sec.narration_text.trim() || " ",
          section_order: index + 1,
          section_type: sec.section_type || "body",
        })),
        change_note: changeNote.trim() || "Manual script edit",
      });
      setActiveScript(resp.data);
      syncDraftFromScript(resp.data);
      pushToast(
        "Script changes saved",
        `Saved as v${resp.data.current_version}. Previous versions preserved.`,
        "success"
      );
      await loadWorkspace(resp.data.script_id);
    } catch (error) {
      pushToast(
        "Save failed",
        error instanceof BackendRequestError ? error.message : "Unable to save script.",
        "error"
      );
    } finally {
      setSaving(false);
    }
  };

  const handleRegenerateSection = async () => {
    if (!activeScript || !regenTarget) return;
    setRegenLoading(true);
    setErrorBanner(null);
    try {
      const resp = await regenerateScriptSectionApi(
        apiBaseUrl,
        projectId,
        activeScript.script_id,
        regenTarget.section_id,
        {
          instructions: regenInstructions.trim(),
          model_id: selectedModelId || null,
          allow_fallback: allowFallback,
        }
      );
      const dispatch = resp.data;
      if (dispatch.task_id && (dispatch.status === "queued" || dispatch.status === "running")) {
        setRegenTarget(null);
        setRegenInstructions("");
        pushToast("Section regeneration queued", dispatch.message, "info");
        void pollAgentTask(dispatch.task_id, activeScript.script_id);
        return;
      }
      if (dispatch.script) {
        setActiveScript(dispatch.script);
        syncDraftFromScript(dispatch.script);
        setRegenTarget(null);
        setRegenInstructions("");
        pushToast(
          "Section regenerated",
          `Updated "${regenTarget.section_title}" as v${dispatch.script.current_version}.`,
          "success"
        );
        await loadWorkspace(dispatch.script.script_id);
      }
      setRegenLoading(false);
    } catch (error) {
      setRegenLoading(false);
      const msg =
        error instanceof BackendRequestError
          ? error.message
          : "Section regeneration failed.";
      setErrorBanner(msg);
      pushToast("Section regeneration failed", msg, "error");
    }
  };

  const handleApproveScript = async () => {
    if (!activeScript) return;
    if (dirty) {
      pushToast(
        "Unsaved edits detected",
        "Save your script edits before approving for voice generation.",
        "info"
      );
      return;
    }
    setApproving(true);
    try {
      const resp = await approveScriptApi(apiBaseUrl, projectId, activeScript.script_id, {
        change_note: "Approved in Script Studio for Voice Generation",
      });
      setActiveScript(resp.data);
      syncDraftFromScript(resp.data);
      pushToast(
        "Script approved",
        `Script v${resp.data.approved_version} approved and checkpointed.`,
        "success"
      );
      await Promise.all([loadWorkspace(resp.data.script_id), refreshProjects()]);
    } catch (error) {
      pushToast(
        "Approval failed",
        error instanceof BackendRequestError ? error.message : "Backend request failed.",
        "error"
      );
    } finally {
      setApproving(false);
    }
  };

  const openVersionHistory = async () => {
    if (!activeScript) return;
    setVersionsOpen(true);
    setLoadingVersions(true);
    try {
      const resp = await fetchScriptVersionsApi(
        apiBaseUrl,
        projectId,
        activeScript.script_id
      );
      setVersions(resp.data.versions);
    } catch (error) {
      pushToast(
        "Unable to load version history",
        error instanceof BackendRequestError ? error.message : "Backend request failed.",
        "error"
      );
    } finally {
      setLoadingVersions(false);
    }
  };

  const handleRestoreVersion = async (versionNumber: number) => {
    if (!activeScript) return;
    setRestoringVersion(versionNumber);
    try {
      const resp = await restoreScriptVersionApi(
        apiBaseUrl,
        projectId,
        activeScript.script_id,
        versionNumber,
        { change_note: `Restored v${versionNumber}` }
      );
      setActiveScript(resp.data);
      syncDraftFromScript(resp.data);
      setVersionsOpen(false);
      pushToast(
        "Version restored",
        `Restored v${versionNumber} cleanly as v${resp.data.current_version}.`,
        "success"
      );
      await loadWorkspace(resp.data.script_id);
    } catch (error) {
      pushToast(
        "Restore failed",
        error instanceof BackendRequestError ? error.message : "Backend request failed.",
        "error"
      );
    } finally {
      setRestoringVersion(null);
    }
  };

  const handleCancelActiveTask = async () => {
    if (!activeTask) return;
    try {
      const resp = await cancelAgentTaskApi(apiBaseUrl, activeTask.task_id);
      setActiveTask(resp.data);
      pushToast("Cancellation requested", resp.data.message, "info");
    } catch (error) {
      pushToast(
        "Cancel failed",
        error instanceof BackendRequestError ? error.message : "Unable to cancel task.",
        "error"
      );
    }
  };

  const liveMetrics = useMemo(() => {
    const introWords = countWords(draftIntroduction);
    const bodyWords = draftSections.reduce(
      (sum, sec) => sum + countWords(sec.narration_text),
      0
    );
    const conclWords = countWords(draftConclusion);
    const totalWords = introWords + bodyWords + conclWords;
    return {
      introWords,
      conclWords,
      totalWords,
      estimatedSeconds: estimateSeconds(totalWords),
    };
  }, [draftIntroduction, draftSections, draftConclusion]);

  const runtimeConnected = Boolean(backend.runtimeStatus?.connected);

  if (loading && !projectDetail) {
    return (
      <Card glass>
        <CardContent className="py-16 text-center space-y-2">
          <RefreshCw className="h-6 w-6 animate-spin text-cyan-400 mx-auto" aria-hidden="true" />
          <p className="text-sm text-slate-300">Loading Script Studio workspace...</p>
        </CardContent>
      </Card>
    );
  }

  return (
    <div className="space-y-6">
      {/* Top Workspace Header */}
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
              Script Generation Studio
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
          <Link href={`/projects/${encodeURIComponent(projectId)}/voice`}>
            <Button size="sm" variant="outline">
              <Mic className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Open Voice Studio</span>
            </Button>
          </Link>
          <Link href={`/projects/${encodeURIComponent(projectId)}/visual`}>
            <Button size="sm" variant="outline">
              <Film className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Open Visual Studio</span>
            </Button>
          </Link>
        </div>
      </div>

      {!runtimeConnected && (
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-xs text-amber-200 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-start gap-2.5">
            <WifiOff className="h-4 w-4 text-amber-400 shrink-0 mt-0.5" aria-hidden="true" />
            <div>
              <p className="font-medium text-amber-100">
                No active GPU or local compute runtime connected
              </p>
              <p className="text-amber-200/80 mt-0.5">
                AI script generation requires an active runtime with a downloaded text LLM.
                Existing saved scripts can still be edited, restored, and approved offline.
              </p>
            </div>
          </div>
          <Link href="/runtime" className="shrink-0">
            <Button size="sm" variant="outline">
              Connect Runtime
            </Button>
          </Link>
        </div>
      )}

      {errorBanner && (
        <div className="rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-xs text-red-200 flex items-start gap-2.5">
          <AlertTriangle className="h-4 w-4 text-red-400 shrink-0 mt-0.5" aria-hidden="true" />
          <div className="space-y-0.5">
            <p className="font-medium text-red-100">Script Generation Notice</p>
            <p className="text-red-200/90 break-words">{errorBanner}</p>
          </div>
        </div>
      )}

      {activeTask && (activeTask.status === "queued" || activeTask.status === "running") && (
        <Card glass>
          <CardContent className="py-4 space-y-3">
            <div className="flex items-center justify-between gap-3">
              <div className="space-y-0.5">
                <p className="text-xs font-medium text-slate-100">
                  {activeTask.task_type === "script_regenerate_section"
                    ? "Regenerating Script Section on Runtime"
                    : "Generating Structured Script on Runtime"}
                </p>
                <p className="text-xs text-slate-400">{activeTask.message}</p>
              </div>
              <div className="flex items-center gap-3">
                <span className="font-mono text-xs text-cyan-300 tabular-nums">
                  {Math.round(activeTask.progress_percent)}%
                </span>
                <Button
                  size="sm"
                  variant="destructive"
                  onClick={() => void handleCancelActiveTask()}
                >
                  <Square className="h-3 w-3" aria-hidden="true" />
                  <span>Cancel</span>
                </Button>
              </div>
            </div>
            <Progress value={activeTask.progress_percent} tone="default" />
          </CardContent>
        </Card>
      )}

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
        {/* Left Configuration & Navigation Rail */}
        <div className="xl:col-span-4 space-y-6">
          <Card glass>
            <CardHeader className="pb-3">
              <CardTitle className="text-base flex items-center gap-2">
                <Sparkles className="h-4 w-4 text-cyan-400" aria-hidden="true" />
                <span>Script Configuration</span>
              </CardTitle>
              <CardDescription className="text-xs">
                Structured output with introduction, ordered narration sections, and conclusion.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4 text-xs">
              <div className="space-y-1.5">
                <Label htmlFor="script-topic">Video Topic & Core Premise</Label>
                <Textarea
                  id="script-topic"
                  rows={3}
                  value={topic}
                  onChange={(e) => setTopic(e.target.value)}
                  placeholder="Describe the documentary subject, thesis, or central story..."
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="script-title-opt">Optional Title Override</Label>
                <Input
                  id="script-title-opt"
                  value={titleInput}
                  onChange={(e) => setTitleInput(e.target.value)}
                  placeholder="Leave blank to let the model propose a title"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div className="space-y-1.5">
                  <Label htmlFor="script-lang">Language</Label>
                  <Input
                    id="script-lang"
                    value={language}
                    onChange={(e) => setLanguage(e.target.value)}
                    placeholder="en"
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="script-duration">Target Duration (min)</Label>
                  <Input
                    id="script-duration"
                    type="number"
                    min={1}
                    max={120}
                    value={targetDurationMinutes}
                    onChange={(e) => setTargetDurationMinutes(Number(e.target.value) || 8)}
                  />
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div className="space-y-1.5">
                  <Label htmlFor="script-category">Category</Label>
                  <Input
                    id="script-category"
                    value={category}
                    onChange={(e) => setCategory(e.target.value)}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="script-audience">Target Audience</Label>
                  <Input
                    id="script-audience"
                    value={targetAudience}
                    onChange={(e) => setTargetAudience(e.target.value)}
                  />
                </div>
              </div>

              {/* Extensible Script Format */}
              <div className="space-y-1.5">
                <Label htmlFor="script-format">Script Format (Preset or Custom)</Label>
                <Input
                  id="script-format"
                  value={scriptFormat}
                  onChange={(e) => setScriptFormat(e.target.value)}
                />
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {formatPresets.map((preset) => (
                    <button
                      key={preset}
                      type="button"
                      onClick={() => setScriptFormat(preset)}
                      className={`rounded border px-2 py-0.5 text-[11px] transition-colors cursor-pointer ${
                        scriptFormat === preset
                          ? "border-cyan-500/60 bg-cyan-500/15 text-cyan-200"
                          : "border-border bg-slate-900/60 text-slate-400 hover:text-slate-200"
                      }`}
                    >
                      {preset}
                    </button>
                  ))}
                </div>
              </div>

              {/* Extensible Tone */}
              <div className="space-y-1.5">
                <Label htmlFor="script-tone">Tone (Preset or Custom)</Label>
                <Input
                  id="script-tone"
                  value={tone}
                  onChange={(e) => setTone(e.target.value)}
                />
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {tonePresets.map((preset) => (
                    <button
                      key={preset}
                      type="button"
                      onClick={() => setTone(preset)}
                      className={`rounded border px-2 py-0.5 text-[11px] transition-colors cursor-pointer ${
                        tone === preset
                          ? "border-indigo-500/60 bg-indigo-500/15 text-indigo-200"
                          : "border-border bg-slate-900/60 text-slate-400 hover:text-slate-200"
                      }`}
                    >
                      {preset}
                    </button>
                  ))}
                </div>
              </div>

              {/* Extensible Writing Style */}
              <div className="space-y-1.5">
                <Label htmlFor="script-style">Writing Style</Label>
                <Input
                  id="script-style"
                  value={writingStyle}
                  onChange={(e) => setWritingStyle(e.target.value)}
                />
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {stylePresets.map((preset) => (
                    <button
                      key={preset}
                      type="button"
                      onClick={() => setWritingStyle(preset)}
                      className={`rounded border px-2 py-0.5 text-[11px] transition-colors cursor-pointer ${
                        writingStyle === preset
                          ? "border-cyan-500/60 bg-cyan-500/15 text-cyan-200"
                          : "border-border bg-slate-900/60 text-slate-400 hover:text-slate-200"
                      }`}
                    >
                      {preset}
                    </button>
                  ))}
                </div>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="script-model">Text LLM Model</Label>
                <Select
                  id="script-model"
                  value={selectedModelId}
                  onChange={(e) => setSelectedModelId(e.target.value)}
                >
                  <option value="">Auto-select (Primary + Fallback Chain)</option>
                  {textModels.map((item) => (
                    <option key={item.model.model_id} value={item.model.model_id}>
                      {item.model.display_name} (
                      {item.cache_entry?.is_complete ? "Cached" : "Not Downloaded"} ·{" "}
                      {item.compatibility.compatible ? "Compatible" : item.compatibility.status})
                    </option>
                  ))}
                </Select>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="script-instructions">Additional Instructions</Label>
                <Textarea
                  id="script-instructions"
                  rows={2}
                  value={additionalInstructions}
                  onChange={(e) => setAdditionalInstructions(e.target.value)}
                  placeholder="Optional constraints, facts to emphasize, pacing notes..."
                />
              </div>

              <div className="flex items-center justify-between pt-1">
                <Label htmlFor="script-cta" className="cursor-pointer">
                  Include Call-To-Action in Conclusion
                </Label>
                <Switch id="script-cta" checked={includeCta} onCheckedChange={setIncludeCta} />
              </div>

              <div className="flex items-center justify-between">
                <Label htmlFor="script-fallback" className="cursor-pointer">
                  Allow Model Fallback Chain
                </Label>
                <Switch
                  id="script-fallback"
                  checked={allowFallback}
                  onCheckedChange={setAllowFallback}
                />
              </div>

              <div className="pt-2 flex flex-col gap-2">
                <Button
                  size="sm"
                  disabled={!runtimeConnected || generating}
                  onClick={() => void handleGenerateScript(false)}
                  className="w-full"
                >
                  <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{generating ? "Generating Script..." : "Generate New Script"}</span>
                </Button>

                {activeScript && (
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={!runtimeConnected || generating}
                    onClick={() => void handleGenerateScript(true)}
                    className="w-full"
                  >
                    <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Regenerate Full Script (New Version)</span>
                  </Button>
                )}
              </div>
            </CardContent>
          </Card>

          {/* Script Selector & Section Outline Navigation */}
          {scripts.length > 0 && (
            <Card glass>
              <CardHeader className="pb-3">
                <CardTitle className="text-sm">Project Scripts & Outline</CardTitle>
                <CardDescription className="text-xs">
                  {scripts.length} persisted script record(s)
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-3 text-xs">
                {scripts.length > 1 && (
                  <Select
                    aria-label="Select project script"
                    value={activeScript?.script_id ?? ""}
                    onChange={(e) => void handleSelectScript(e.target.value)}
                  >
                    {scripts.map((scr) => (
                      <option key={scr.script_id} value={scr.script_id}>
                        {scr.title} (v{scr.current_version}
                        {scr.is_approved ? " · Approved" : ""})
                      </option>
                    ))}
                  </Select>
                )}

                {activeScript && (
                  <div className="space-y-1">
                    <button
                      type="button"
                      onClick={() => setFocusedAnchor("intro")}
                      className={`w-full flex items-center justify-between rounded px-2.5 py-1.5 text-left transition-colors cursor-pointer ${
                        focusedAnchor === "intro"
                          ? "bg-slate-800 text-cyan-300"
                          : "text-slate-300 hover:bg-slate-900"
                      }`}
                    >
                      <span className="truncate">Introduction / Hook</span>
                      <span className="font-mono text-[11px] text-slate-400 tabular-nums">
                        {liveMetrics.introWords}w
                      </span>
                    </button>

                    {draftSections.map((sec, idx) => {
                      const anchor = `sec-${sec.section_id}`;
                      const words = countWords(sec.narration_text);
                      return (
                        <button
                          key={sec.section_id}
                          type="button"
                          onClick={() => setFocusedAnchor(anchor)}
                          className={`w-full flex items-center justify-between rounded px-2.5 py-1.5 text-left transition-colors cursor-pointer ${
                            focusedAnchor === anchor
                              ? "bg-slate-800 text-cyan-300"
                              : "text-slate-300 hover:bg-slate-900"
                          }`}
                        >
                          <span className="truncate">
                            {idx + 1}. {sec.section_title}
                          </span>
                          <span className="font-mono text-[11px] text-slate-400 tabular-nums shrink-0 ml-2">
                            {words}w
                          </span>
                        </button>
                      );
                    })}

                    <button
                      type="button"
                      onClick={() => setFocusedAnchor("conclusion")}
                      className={`w-full flex items-center justify-between rounded px-2.5 py-1.5 text-left transition-colors cursor-pointer ${
                        focusedAnchor === "conclusion"
                          ? "bg-slate-800 text-cyan-300"
                          : "text-slate-300 hover:bg-slate-900"
                      }`}
                    >
                      <span className="truncate">Conclusion & Outro</span>
                      <span className="font-mono text-[11px] text-slate-400 tabular-nums">
                        {liveMetrics.conclWords}w
                      </span>
                    </button>
                  </div>
                )}
              </CardContent>
            </Card>
          )}
        </div>

        {/* Right Structured Script Editor */}
        <div className="xl:col-span-8 space-y-6">
          {!activeScript ? (
            <Card glass>
              <CardContent className="py-16 text-center space-y-3">
                <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-lg border border-border bg-slate-900 text-cyan-400">
                  <FileText className="h-6 w-6" aria-hidden="true" />
                </div>
                <h3 className="text-base font-semibold text-slate-100">
                  No script generated for this project yet
                </h3>
                <p className="text-xs text-slate-400 max-w-md mx-auto">
                  Configure your topic, format, tone, and text LLM on the left, then click
                  Generate New Script while a runtime is connected.
                </p>
              </CardContent>
            </Card>
          ) : (
            <>
              {/* Script Toolbar & Provenance Bar */}
              <Card glass>
                <CardContent className="py-4 space-y-4">
                  <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-2.5">
                        <StatusIndicator
                          tone={activeScript.is_approved ? "nominal" : "neutral"}
                          label={
                            activeScript.is_approved
                              ? `Approved (v${activeScript.approved_version ?? activeScript.current_version})`
                              : `Draft v${activeScript.current_version}`
                          }
                        />
                        <span className="font-mono text-xs text-slate-400 tabular-nums">
                          {liveMetrics.totalWords} words
                        </span>
                        <span aria-hidden="true" className="text-slate-600">
                          ·
                        </span>
                        <span className="inline-flex items-center gap-1 font-mono text-xs text-slate-300 tabular-nums">
                          <Clock className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
                          <span>{formatDurationSeconds(liveMetrics.estimatedSeconds)} est.</span>
                        </span>
                        {dirty && (
                          <span className="text-xs font-medium text-amber-300">
                            Unsaved edits
                          </span>
                        )}
                      </div>
                      <p className="text-[11px] text-slate-400">
                        Model:{" "}
                        <span className="font-mono text-slate-300">
                          {String(activeScript.model_info?.model_id ?? "unknown")}
                        </span>
                        {activeScript.model_info?.used_fallback ? (
                          <span className="text-amber-300 ml-2">
                            (Fallback:{" "}
                            {String(activeScript.model_info?.fallback_reason ?? "resolved")})
                          </span>
                        ) : null}
                      </p>
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => void openVersionHistory()}
                      >
                        <History className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>Versions (v{activeScript.current_version})</span>
                      </Button>

                      <Button
                        variant="outline"
                        size="sm"
                        disabled={!dirty || saving}
                        onClick={() => void handleSaveEdits()}
                      >
                        <Save className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>{saving ? "Saving..." : "Save Edits"}</span>
                      </Button>

                      <Button
                        size="sm"
                        disabled={approving || dirty}
                        onClick={() => void handleApproveScript()}
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>
                          {approving
                            ? "Approving..."
                            : activeScript.is_approved
                              ? "Re-Approve Current"
                              : "Approve Script"}
                        </span>
                      </Button>
                    </div>
                  </div>

                  {dirty && (
                    <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
                      <Label htmlFor="script-change-note" className="text-xs text-slate-400 shrink-0">
                        Version Note
                      </Label>
                      <Input
                        id="script-change-note"
                        value={changeNote}
                        onChange={(e) => setChangeNote(e.target.value)}
                        placeholder="Describe what you edited..."
                        className="h-8 text-xs"
                      />
                    </div>
                  )}
                </CardContent>
              </Card>

              {/* Editable Title & Introduction */}
              <Card glass>
                <CardHeader className="pb-3">
                  <CardTitle className="text-sm">Title & Introduction</CardTitle>
                </CardHeader>
                <CardContent className="space-y-4 text-xs">
                  <div className="space-y-1.5">
                    <Label htmlFor="edit-script-title">Video Title</Label>
                    <Input
                      id="edit-script-title"
                      value={draftTitle}
                      onChange={(e) => {
                        setDraftTitle(e.target.value);
                        setDirty(true);
                      }}
                    />
                  </div>
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between">
                      <Label htmlFor="edit-script-intro">Introduction Narration</Label>
                      <span className="font-mono text-[11px] text-slate-400 tabular-nums">
                        {liveMetrics.introWords} words ·{" "}
                        {formatDurationSeconds(estimateSeconds(liveMetrics.introWords))}
                      </span>
                    </div>
                    <Textarea
                      id="edit-script-intro"
                      rows={4}
                      value={draftIntroduction}
                      onChange={(e) => {
                        setDraftIntroduction(e.target.value);
                        setDirty(true);
                      }}
                    />
                  </div>
                </CardContent>
              </Card>

              {/* Ordered Narration Sections */}
              <div className="space-y-4">
                {draftSections.map((section, idx) => {
                  const words = countWords(section.narration_text);
                  const isHighlighted = focusedAnchor === `sec-${section.section_id}`;
                  return (
                    <Card
                      key={section.section_id}
                      glass
                      className={isHighlighted ? "border-cyan-500/50" : undefined}
                    >
                      <CardHeader className="pb-3">
                        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                          <div className="flex items-center gap-2.5 min-w-0 flex-1">
                            <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-slate-800 font-mono text-xs text-cyan-300 tabular-nums">
                              {idx + 1}
                            </span>
                            <Input
                              aria-label={`Section ${idx + 1} title`}
                              value={section.section_title}
                              onChange={(e) => {
                                const value = e.target.value;
                                setDraftSections((prev) =>
                                  prev.map((item) =>
                                    item.section_id === section.section_id
                                      ? { ...item, section_title: value }
                                      : item
                                  )
                                );
                                setDirty(true);
                              }}
                              className="h-8 text-sm font-medium"
                            />
                          </div>

                          <div className="flex items-center gap-3 shrink-0">
                            <span className="font-mono text-[11px] text-slate-400 tabular-nums">
                              {words}w · {formatDurationSeconds(estimateSeconds(words))}
                            </span>
                            <Button
                              variant="outline"
                              size="sm"
                              disabled={!runtimeConnected || generating || regenLoading}
                              onClick={() => {
                                setRegenTarget(section);
                                setRegenInstructions("");
                              }}
                            >
                              <RotateCcw className="h-3 w-3" aria-hidden="true" />
                              <span>Regenerate</span>
                            </Button>
                          </div>
                        </div>
                      </CardHeader>
                      <CardContent>
                        <Textarea
                          aria-label={`Section ${idx + 1} narration text`}
                          rows={5}
                          value={section.narration_text}
                          onChange={(e) => {
                            const value = e.target.value;
                            setDraftSections((prev) =>
                              prev.map((item) =>
                                item.section_id === section.section_id
                                  ? { ...item, narration_text: value }
                                  : item
                              )
                            );
                            setDirty(true);
                          }}
                        />
                      </CardContent>
                    </Card>
                  );
                })}
              </div>

              {/* Conclusion */}
              <Card
                glass
                className={focusedAnchor === "conclusion" ? "border-cyan-500/50" : undefined}
              >
                <CardHeader className="pb-3">
                  <div className="flex items-center justify-between">
                    <CardTitle className="text-sm">Conclusion & Outro</CardTitle>
                    <span className="font-mono text-[11px] text-slate-400 tabular-nums">
                      {liveMetrics.conclWords} words ·{" "}
                      {formatDurationSeconds(estimateSeconds(liveMetrics.conclWords))}
                    </span>
                  </div>
                </CardHeader>
                <CardContent>
                  <Textarea
                    id="edit-script-conclusion"
                    rows={4}
                    value={draftConclusion}
                    onChange={(e) => {
                      setDraftConclusion(e.target.value);
                      setDirty(true);
                    }}
                  />
                </CardContent>
              </Card>
            </>
          )}
        </div>
      </div>

      {/* Section Regeneration Dialog */}
      <Dialog
        open={regenTarget !== null}
        onOpenChange={(open) => {
          if (!open && !regenLoading) setRegenTarget(null);
        }}
        title="Regenerate Script Section"
        description="Rewrites only the selected section using the active runtime while saving the prior version in immutable history."
        footer={
          <>
            <Button
              variant="outline"
              size="sm"
              disabled={regenLoading}
              onClick={() => setRegenTarget(null)}
            >
              Cancel
            </Button>
            <Button
              size="sm"
              disabled={regenLoading}
              onClick={() => void handleRegenerateSection()}
            >
              {regenLoading ? "Regenerating..." : "Regenerate Section"}
            </Button>
          </>
        }
      >
        {regenTarget && (
          <div className="space-y-3 text-xs">
            <div className="rounded border border-border bg-slate-900/70 p-2.5">
              <p className="font-medium text-slate-200">{regenTarget.section_title}</p>
              <p className="text-slate-400 mt-0.5 line-clamp-2">
                {regenTarget.narration_text}
              </p>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="regen-instructions">Optional Refinement Instructions</Label>
              <Textarea
                id="regen-instructions"
                rows={3}
                value={regenInstructions}
                onChange={(e) => setRegenInstructions(e.target.value)}
                placeholder="e.g., Make the opening transition punchier and tighten pacing..."
              />
            </div>
          </div>
        )}
      </Dialog>

      {/* Immutable Version History Dialog */}
      <Dialog
        open={versionsOpen}
        onOpenChange={setVersionsOpen}
        title="Script Version History"
        description="Every generation, edit, regeneration, and restore creates an immutable snapshot."
        className="max-w-2xl"
      >
        {loadingVersions ? (
          <div className="py-8 text-center text-xs text-slate-400">
            Loading script versions...
          </div>
        ) : versions.length === 0 ? (
          <div className="py-8 text-center text-xs text-slate-400">
            No version snapshots recorded yet.
          </div>
        ) : (
          <div className="max-h-[420px] overflow-y-auto divide-y divide-border pr-1">
            {versions.map((ver) => (
              <div
                key={ver.version_id}
                className="py-3 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between"
              >
                <div className="space-y-1 min-w-0">
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <span className="font-mono font-semibold text-cyan-300">
                      v{ver.version_number}
                    </span>
                    <span className="font-medium text-slate-100 truncate">{ver.title}</span>
                    {ver.is_approved_snapshot && (
                      <span className="text-[11px] font-medium text-emerald-400">
                        Approved Snapshot
                      </span>
                    )}
                  </div>
                  <p className="text-[11px] text-slate-400">
                    {ver.change_note} ·{" "}
                    <span className="font-mono tabular-nums">
                      {ver.total_word_count}w · {formatDurationSeconds(ver.estimated_duration_seconds)}
                    </span>{" "}
                    · {formatTimestamp(ver.created_at)}
                  </p>
                </div>

                <Button
                  variant="outline"
                  size="sm"
                  disabled={restoringVersion !== null}
                  onClick={() => void handleRestoreVersion(ver.version_number)}
                  className="shrink-0"
                >
                  <RotateCcw className="h-3 w-3" aria-hidden="true" />
                  <span>
                    {restoringVersion === ver.version_number ? "Restoring..." : "Restore"}
                  </span>
                </Button>
              </div>
            ))}
          </div>
        )}
      </Dialog>
    </div>
  );
}
