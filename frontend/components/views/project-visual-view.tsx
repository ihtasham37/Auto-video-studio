"use client";

import { ChangeEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  ArrowDown,
  ArrowLeft,
  ArrowUp,
  CheckCircle2,
  Clapperboard,
  Download,
  FileText,
  Film,
  History,
  Image as ImageIcon,
  Layers,
  Merge,
  Mic,
  Play,
  RefreshCw,
  RotateCcw,
  Save,
  Scissors,
  ShieldCheck,
  Sparkles,
  Square,
  Upload,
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
  approveVisualScenePlanApi,
  BackendRequestError,
  cancelVisualJobApi,
  fetchProjectDetail,
  fetchProjectScriptsApi,
  fetchSceneAttemptsApi,
  fetchVisualFallbackHistoryApi,
  fetchVisualJobApi,
  fetchVisualManifestApi,
  fetchVisualModelsApi,
  fetchVisualSceneDetailApi,
  fetchVisualScenesApi,
  generateAllVisualClipsApi,
  generateSceneI2VApi,
  generateSceneReferenceImageApi,
  generateSceneT2VApi,
  getProjectAssetDownloadUrl,
  mergeVisualScenesApi,
  planVisualScenesApi,
  regenerateVisualPromptApi,
  reorderVisualScenesApi,
  retryVisualSceneApi,
  selectPreferredClipApi,
  splitVisualSceneApi,
  updateVisualFallbackConfigApi,
  updateVisualSceneApi,
  uploadSceneReferenceImageApi,
  validateSceneAssetApi,
} from "@/lib/api-client";
import { formatBytes, formatDurationSeconds, formatTimestamp } from "@/lib/formatters";
import type {
  ProjectDetailResponse,
  SceneAsset,
  ScenePromptVersion,
  ScriptDetail,
  VisualGenerationAttempt,
  VisualGenerationJob,
  VisualManifestResponse,
  VisualModelCapabilities,
  VisualScene,
  VisualScenesListResponse,
} from "@/types/api";
import { VisualGenerationMode } from "@/types/api";

interface ProjectVisualViewProps {
  projectId: string;
}

export function ProjectVisualView({ projectId }: ProjectVisualViewProps) {
  const { apiBaseUrl, backend, refreshProjects, pushToast } = useStudio();

  const [projectDetail, setProjectDetail] = useState<ProjectDetailResponse | null>(null);
  const [scripts, setScripts] = useState<ScriptDetail[]>([]);
  const [selectedScriptId, setSelectedScriptId] = useState("");
  const [scenesData, setScenesData] = useState<VisualScenesListResponse | null>(null);
  const [selectedSceneId, setSelectedSceneId] = useState("");
  const [promptVersions, setPromptVersions] = useState<ScenePromptVersion[]>([]);
  const [sceneImages, setSceneImages] = useState<SceneAsset[]>([]);
  const [sceneClips, setSceneClips] = useState<SceneAsset[]>([]);
  const [sceneAttempts, setSceneAttempts] = useState<VisualGenerationAttempt[]>([]);
  const [previewClipId, setPreviewClipId] = useState<string | null>(null);

  const [visualModels, setVisualModels] = useState<VisualModelCapabilities[]>([]);
  const [stylePresets, setStylePresets] = useState<string[]>([
    "Cinematic",
    "Documentary",
    "Photorealistic",
    "Realistic",
    "Historical Reconstruction",
  ]);
  const [cameraPresets, setCameraPresets] = useState<string[]>([
    "static",
    "slow_zoom_in",
    "slow_zoom_out",
    "pan_left",
    "pan_right",
    "tracking",
    "dolly",
    "aerial",
  ]);
  const [motionPresets, setMotionPresets] = useState<string[]>([
    "environmental_motion",
    "subtle_atmospheric",
    "camera_drift",
    "subject_walking",
    "static",
  ]);
  const [ffmpegAvailable, setFfmpegAvailable] = useState(false);

  const [loading, setLoading] = useState(true);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  // Scene planning controls
  const [planStyle, setPlanStyle] = useState("Cinematic");
  const [planAspectRatio, setPlanAspectRatio] = useState("16:9");
  const [planResolution, setPlanResolution] = useState("480p");
  const [planMode, setPlanMode] = useState<VisualGenerationMode>(
    VisualGenerationMode.IMAGE_TO_VIDEO
  );
  const [planSceneDuration, setPlanSceneDuration] = useState(12);
  const [allowUnapprovedScript, setAllowUnapprovedScript] = useState(false);
  const [planningBusy, setPlanningBusy] = useState(false);
  const [approvingPlan, setApprovingPlan] = useState(false);

  // Selected Scene Draft Editor
  const [draftTitle, setDraftTitle] = useState("");
  const [draftNarration, setDraftNarration] = useState("");
  const [draftVisualDesc, setDraftVisualDesc] = useState("");
  const [draftImagePrompt, setDraftImagePrompt] = useState("");
  const [draftVideoPrompt, setDraftVideoPrompt] = useState("");
  const [draftNegativePrompt, setDraftNegativePrompt] = useState("");
  const [draftCamera, setDraftCamera] = useState("slow_zoom_in");
  const [draftMotion, setDraftMotion] = useState("environmental_motion");
  const [draftStyle, setDraftStyle] = useState("Cinematic");
  const [draftLighting, setDraftLighting] = useState("");
  const [draftAtmosphere, setDraftAtmosphere] = useState("");
  const [draftTimeOfDay, setDraftTimeOfDay] = useState("");
  const [draftEnvironment, setDraftEnvironment] = useState("");
  const [draftClipDuration, setDraftClipDuration] = useState(3.0);
  const [draftAspectRatio, setDraftAspectRatio] = useState("16:9");
  const [savingScene, setSavingScene] = useState(false);
  const [regenPromptBusy, setRegenPromptBusy] = useState(false);
  const [regenInstructions, setRegenInstructions] = useState("");

  // Image Generation & Upload
  const [selectedImageModelId, setSelectedImageModelId] = useState("");
  const [imageSteps, setImageSteps] = useState(20);
  const [imageGuidance, setImageGuidance] = useState(3.5);
  const [imageSeed, setImageSeed] = useState("");
  const [imageBusy, setImageBusy] = useState(false);
  const [uploadingImage, setUploadingImage] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  // Video Generation Controls (strict I2V vs T2V capability-driven)
  const [videoMode, setVideoMode] = useState<VisualGenerationMode>(
    VisualGenerationMode.IMAGE_TO_VIDEO
  );
  const [selectedVideoModelId, setSelectedVideoModelId] = useState("");
  const [fallback1ModelId, setFallback1ModelId] = useState("");
  const [fallback2ModelId, setFallback2ModelId] = useState("");
  const [autoFallback, setAutoFallback] = useState(true);
  const [allowModeFallback, setAllowModeFallback] = useState(false);
  const [executionMode, setExecutionMode] = useState<"sequential" | "batch">("sequential");
  const [videoResolution, setVideoResolution] = useState("480p");
  const [videoFps, setVideoFps] = useState(24);
  const [videoDuration, setVideoDuration] = useState(3.0);
  const [videoSteps, setVideoSteps] = useState(24);
  const [videoGuidance, setVideoGuidance] = useState(3.5);
  const [videoMotionIntensity, setVideoMotionIntensity] = useState(0.5);
  const [videoSeed, setVideoSeed] = useState("");
  const [unloadAfter, setUnloadAfter] = useState(false);
  const [videoBusy, setVideoBusy] = useState(false);

  // Active Job Polling & Fallback History
  const [activeJob, setActiveJob] = useState<VisualGenerationJob | null>(null);
  const [fallbackConfigs, setFallbackConfigs] = useState<Array<Record<string, unknown>>>([]);
  const [manifestData, setManifestData] = useState<VisualManifestResponse | null>(null);
  const [manifestDialogOpen, setManifestDialogOpen] = useState(false);
  const [promptHistoryOpen, setPromptHistoryOpen] = useState(false);

  const pollTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const scenes = useMemo(() => scenesData?.scenes ?? [], [scenesData]);
  const selectedScene = useMemo(
    () => scenes.find((s) => s.scene_id === selectedSceneId) ?? scenes[0] ?? null,
    [scenes, selectedSceneId]
  );

  const imageModels = useMemo(
    () => visualModels.filter((m) => m.supported_modes.includes(VisualGenerationMode.REFERENCE_IMAGE_ONLY)),
    [visualModels]
  );
  const videoModelsForMode = useMemo(
    () => visualModels.filter((m) => m.supported_modes.includes(videoMode)),
    [visualModels, videoMode]
  );

  const activeImageModel = useMemo(
    () => imageModels.find((m) => m.model_id === selectedImageModelId) ?? imageModels[0] ?? null,
    [imageModels, selectedImageModelId]
  );
  const activeVideoModel = useMemo(
    () =>
      videoModelsForMode.find((m) => m.model_id === selectedVideoModelId) ??
      videoModelsForMode[0] ??
      null,
    [videoModelsForMode, selectedVideoModelId]
  );

  const syncDraftFromScene = useCallback((scene: VisualScene | null) => {
    if (!scene) return;
    setDraftTitle(scene.scene_title);
    setDraftNarration(scene.narration_text);
    setDraftVisualDesc(scene.visual_description);
    setDraftImagePrompt(scene.image_prompt);
    setDraftVideoPrompt(scene.video_prompt);
    setDraftNegativePrompt(scene.negative_prompt);
    setDraftCamera(scene.camera_movement);
    setDraftMotion(scene.subject_movement);
    setDraftStyle(scene.visual_style);
    setDraftLighting(scene.lighting);
    setDraftAtmosphere(scene.atmosphere);
    setDraftTimeOfDay(scene.time_of_day);
    setDraftEnvironment(scene.environment_description);
    setDraftClipDuration(scene.target_clip_duration_seconds || 3.0);
    setDraftAspectRatio(scene.aspect_ratio || "16:9");
  }, []);

  const loadSceneDetails = useCallback(
    async (sceneId: string) => {
      if (!sceneId) return;
      try {
        const [detailResp, attemptsResp] = await Promise.all([
          fetchVisualSceneDetailApi(apiBaseUrl, projectId, sceneId),
          fetchSceneAttemptsApi(apiBaseUrl, projectId, sceneId),
        ]);
        setPromptVersions(detailResp.data.prompt_versions);
        setSceneImages(detailResp.data.reference_images);
        setSceneClips(detailResp.data.video_clips);
        setSceneAttempts(attemptsResp.data.attempts);
        setPreviewClipId(detailResp.data.scene.active_video_asset_id ?? detailResp.data.video_clips[0]?.scene_asset_id ?? null);
      } catch {
        // Non-fatal scene detail fetch issue
      }
    },
    [apiBaseUrl, projectId]
  );

  const loadWorkspace = useCallback(
    async (preferredSceneId?: string) => {
      setLoading(true);
      setErrorBanner(null);
      try {
        const [detailResp, scriptsResp, scenesResp, modelsResp, fbResp, manResp] = await Promise.all([
          fetchProjectDetail(apiBaseUrl, projectId),
          fetchProjectScriptsApi(apiBaseUrl, projectId),
          fetchVisualScenesApi(apiBaseUrl, projectId),
          fetchVisualModelsApi(apiBaseUrl),
          fetchVisualFallbackHistoryApi(apiBaseUrl, projectId),
          fetchVisualManifestApi(apiBaseUrl, projectId),
        ]);
        setProjectDetail(detailResp.data);
        setPlanAspectRatio(detailResp.data.project.aspect_ratio || "16:9");
        setScripts(scriptsResp.data.scripts);
        if (scriptsResp.data.scripts.length > 0) {
          const approved = scriptsResp.data.scripts.find((s) => s.is_approved) ?? scriptsResp.data.scripts[0];
          setSelectedScriptId((prev) =>
            scriptsResp.data.scripts.some((s) => s.script_id === prev) ? prev : approved.script_id
          );
        }

        setScenesData(scenesResp.data);
        setVisualModels(modelsResp.data.models);
        setFfmpegAvailable(modelsResp.data.ffmpeg_available);
        if (modelsResp.data.style_presets.length > 0) setStylePresets(modelsResp.data.style_presets);
        if (modelsResp.data.camera_movement_presets.length > 0) setCameraPresets(modelsResp.data.camera_movement_presets);
        if (modelsResp.data.motion_direction_presets.length > 0) setMotionPresets(modelsResp.data.motion_direction_presets);
        setFallbackConfigs(fbResp.data.configs);
        setManifestData(manResp.data);

        const nextImgModels = modelsResp.data.models.filter((m) =>
          m.supported_modes.includes(VisualGenerationMode.REFERENCE_IMAGE_ONLY)
        );
        if (nextImgModels.length > 0) {
          setSelectedImageModelId((prev) =>
            prev && nextImgModels.some((m) => m.model_id === prev)
              ? prev
              : (nextImgModels.find((m) => m.cached && m.compatible) ?? nextImgModels[0]).model_id
          );
        }

        const list = scenesResp.data.scenes;
        const targetSid =
          preferredSceneId && list.some((s) => s.scene_id === preferredSceneId)
            ? preferredSceneId
            : selectedSceneId && list.some((s) => s.scene_id === selectedSceneId)
              ? selectedSceneId
              : list[0]?.scene_id ?? "";
        setSelectedSceneId(targetSid);
        const chosen = list.find((s) => s.scene_id === targetSid) ?? null;
        syncDraftFromScene(chosen);
        if (chosen) {
          await loadSceneDetails(chosen.scene_id);
        }
      } catch (error) {
        setErrorBanner(
          error instanceof BackendRequestError ? error.message : "Unable to load Visual Studio workspace."
        );
      } finally {
        setLoading(false);
      }
    },
    [apiBaseUrl, loadSceneDetails, projectId, selectedSceneId, syncDraftFromScene]
  );

  useEffect(() => {
    void loadWorkspace();
    return () => {
      if (pollTimerRef.current) clearTimeout(pollTimerRef.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [apiBaseUrl, projectId]);

  // Keep selectedVideoModelId & parameter defaults synced to chosen mode's supported capabilities
  useEffect(() => {
    if (videoModelsForMode.length === 0) {
      setSelectedVideoModelId("");
      return;
    }
    const valid = videoModelsForMode.some((m) => m.model_id === selectedVideoModelId);
    const chosen = valid
      ? videoModelsForMode.find((m) => m.model_id === selectedVideoModelId)!
      : videoModelsForMode.find((m) => m.cached && m.compatible) ?? videoModelsForMode[0];
    if (chosen.model_id !== selectedVideoModelId) {
      setSelectedVideoModelId(chosen.model_id);
    }
    const taskKey = videoMode === VisualGenerationMode.IMAGE_TO_VIDEO ? "image_to_video" : "text_to_video";
    const fbCfg = fallbackConfigs.find((c) => c.task_key === taskKey);
    const fbList = Array.isArray(fbCfg?.fallback_model_ids) ? (fbCfg.fallback_model_ids as string[]) : [];
    setFallback1ModelId(fbList[0] ?? "");
    setFallback2ModelId(fbList[1] ?? "");
  }, [fallbackConfigs, selectedVideoModelId, videoMode, videoModelsForMode]);

  useEffect(() => {
    if (!activeVideoModel) return;
    const arPool = activeVideoModel.supported_resolutions.filter(
      (r) => r.aspect_ratio === draftAspectRatio
    );
    const pool = arPool.length > 0 ? arPool : activeVideoModel.supported_resolutions;
    if (pool.length > 0) {
      setVideoResolution((prev) => (pool.some((r) => r.label === prev) ? prev : pool[0].label));
    }
    if (activeVideoModel.supported_fps.length > 0) {
      setVideoFps((prev) =>
        activeVideoModel.supported_fps.includes(prev) ? prev : activeVideoModel.supported_fps[0]
      );
    }
    setVideoSteps(activeVideoModel.default_steps);
    setVideoGuidance(activeVideoModel.default_guidance_scale);
    setVideoDuration((prev) =>
      Math.max(activeVideoModel.min_duration_seconds, Math.min(activeVideoModel.max_duration_seconds, prev))
    );
  }, [activeVideoModel, draftAspectRatio]);

  const pollVisualJob = useCallback(
    async (jobId: string, sceneToRefresh?: string) => {
      if (pollTimerRef.current) clearTimeout(pollTimerRef.current);
      try {
        const resp = await fetchVisualJobApi(apiBaseUrl, projectId, jobId);
        const job = resp.data;
        setActiveJob(job);
        if (job.status === "queued" || job.status === "running") {
          pollTimerRef.current = setTimeout(() => void pollVisualJob(jobId, sceneToRefresh), 1500);
          return;
        }
        setImageBusy(false);
        setVideoBusy(false);
        await Promise.all([loadWorkspace(sceneToRefresh || selectedSceneId), refreshProjects()]);
        if (job.status === "completed") {
          pushToast("Visual generation complete", `Completed ${job.completed_scenes}/${job.total_scenes} scene(s).`, "success");
        } else if (job.status === "completed_with_errors") {
          pushToast("Partial visual completion", `${job.completed_scenes} completed, ${job.failed_scenes} failed. Retry failed scenes individually.`, "info");
        } else if (job.status === "cancelled") {
          pushToast("Visual job cancelled", "Completed scene clips remain preserved.", "info");
        } else {
          pushToast("Visual generation failed", job.error_message || "Generation failed.", "error");
        }
      } catch (error) {
        setImageBusy(false);
        setVideoBusy(false);
        setErrorBanner(error instanceof BackendRequestError ? error.message : "Failed to poll visual job.");
      }
    },
    [apiBaseUrl, loadWorkspace, projectId, pushToast, refreshProjects, selectedSceneId]
  );

  const handleSelectScene = (scene: VisualScene) => {
    setSelectedSceneId(scene.scene_id);
    syncDraftFromScene(scene);
    void loadSceneDetails(scene.scene_id);
  };

  const handlePlanScenes = async () => {
    if (!selectedScriptId) {
      pushToast("Script required", "Generate a script in Script Studio first.", "info");
      return;
    }
    setPlanningBusy(true);
    setErrorBanner(null);
    try {
      const resp = await planVisualScenesApi(apiBaseUrl, projectId, {
        script_id: selectedScriptId,
        aspect_ratio: planAspectRatio,
        target_resolution: planResolution,
        visual_style: planStyle,
        generation_mode: planMode,
        model_id: selectedVideoModelId || null,
        target_scene_duration_seconds: planSceneDuration,
        allow_unapproved: allowUnapprovedScript,
        replace_existing: true,
      });
      setScenesData(resp.data);
      const first = resp.data.scenes[0] ?? null;
      if (first) {
        setSelectedSceneId(first.scene_id);
        syncDraftFromScene(first);
        await loadSceneDetails(first.scene_id);
      }
      await refreshProjects();
      pushToast("Scene plan generated", `Created ${resp.data.total_scenes} documentary scenes.`, "success");
    } catch (error) {
      const msg = error instanceof BackendRequestError ? error.message : "Scene planning failed.";
      setErrorBanner(msg);
      pushToast("Scene planning failed", msg, "error");
    } finally {
      setPlanningBusy(false);
    }
  };

  const handleApprovePlan = async () => {
    setApprovingPlan(true);
    try {
      const resp = await approveVisualScenePlanApi(apiBaseUrl, projectId, {
        script_id: selectedScriptId || null,
      });
      setScenesData(resp.data);
      await refreshProjects();
      pushToast("Scene plan approved", "Stage 4 Scene planning checkpoint recorded.", "success");
    } catch (error) {
      pushToast("Approval failed", error instanceof BackendRequestError ? error.message : "Failed.", "error");
    } finally {
      setApprovingPlan(false);
    }
  };

  const handleSaveScene = async () => {
    if (!selectedScene) return;
    setSavingScene(true);
    try {
      await updateVisualSceneApi(apiBaseUrl, projectId, selectedScene.scene_id, {
        scene_title: draftTitle,
        narration_text: draftNarration,
        visual_description: draftVisualDesc,
        image_prompt: draftImagePrompt,
        video_prompt: draftVideoPrompt,
        negative_prompt: draftNegativePrompt,
        camera_movement: draftCamera,
        subject_movement: draftMotion,
        visual_style: draftStyle,
        lighting: draftLighting,
        atmosphere: draftAtmosphere,
        time_of_day: draftTimeOfDay,
        environment_description: draftEnvironment,
        target_clip_duration_seconds: draftClipDuration,
        aspect_ratio: draftAspectRatio,
        change_note: "Edited in Visual Studio",
      });
      await loadWorkspace(selectedScene.scene_id);
      pushToast("Scene saved", `Saved prompt version snapshot for Scene ${selectedScene.scene_number}.`, "success");
    } catch (error) {
      pushToast("Save failed", error instanceof BackendRequestError ? error.message : "Save failed.", "error");
    } finally {
      setSavingScene(false);
    }
  };

  const handleRegeneratePrompt = async () => {
    if (!selectedScene) return;
    setRegenPromptBusy(true);
    try {
      const resp = await regenerateVisualPromptApi(apiBaseUrl, projectId, selectedScene.scene_id, {
        instructions: regenInstructions,
        model_id: selectedVideoModelId || null,
        change_note: regenInstructions.trim() ? `Prompt tweak: ${regenInstructions.trim().slice(0, 60)}` : "Regenerated scene prompt",
      });
      setRegenInstructions("");
      syncDraftFromScene(resp.data);
      await loadWorkspace(selectedScene.scene_id);
      pushToast("Prompts regenerated", `Scene ${selectedScene.scene_number} prompts updated to v${resp.data.current_prompt_version}.`, "success");
    } catch (error) {
      pushToast("Prompt regeneration failed", error instanceof BackendRequestError ? error.message : "Failed.", "error");
    } finally {
      setRegenPromptBusy(false);
    }
  };

  const handleSplitScene = async (scene: VisualScene) => {
    try {
      const resp = await splitVisualSceneApi(apiBaseUrl, projectId, scene.scene_id, {});
      setScenesData(resp.data);
      await loadWorkspace(scene.scene_id);
      pushToast("Scene split", `Split Scene ${scene.scene_number} into two sequential scenes.`, "success");
    } catch (error) {
      pushToast("Split failed", error instanceof BackendRequestError ? error.message : "Unable to split scene.", "error");
    }
  };

  const handleMergeWithNext = async (scene: VisualScene, index: number) => {
    const nextScene = scenes[index + 1];
    if (!nextScene) return;
    try {
      const resp = await mergeVisualScenesApi(apiBaseUrl, projectId, scene.scene_id, {
        target_scene_id: nextScene.scene_id,
      });
      setScenesData(resp.data);
      await loadWorkspace(scene.scene_id);
      pushToast("Scenes merged", `Merged Scene ${scene.scene_number} and Scene ${nextScene.scene_number}.`, "success");
    } catch (error) {
      pushToast("Merge failed", error instanceof BackendRequestError ? error.message : "Unable to merge scenes.", "error");
    }
  };

  const handleMoveScene = async (index: number, direction: -1 | 1) => {
    const swapIdx = index + direction;
    if (swapIdx < 0 || swapIdx >= scenes.length) return;
    const copy = [...scenes];
    const [item] = copy.splice(index, 1);
    copy.splice(swapIdx, 0, item);
    try {
      const resp = await reorderVisualScenesApi(apiBaseUrl, projectId, {
        ordered_scene_ids: copy.map((s) => s.scene_id),
      });
      setScenesData(resp.data);
    } catch (error) {
      pushToast("Reorder failed", error instanceof BackendRequestError ? error.message : "Failed.", "error");
    }
  };

  const handleGenerateReferenceImage = async () => {
    if (!selectedScene) return;
    setImageBusy(true);
    setErrorBanner(null);
    try {
      const resp = await generateSceneReferenceImageApi(apiBaseUrl, projectId, selectedScene.scene_id, {
        model_id: selectedImageModelId || null,
        prompt: draftImagePrompt,
        negative_prompt: activeImageModel?.supports_negative_prompt ? draftNegativePrompt : undefined,
        aspect_ratio: draftAspectRatio,
        steps: activeImageModel?.supports_steps ? imageSteps : undefined,
        guidance_scale: activeImageModel?.supports_guidance_scale ? imageGuidance : undefined,
        seed: activeImageModel?.supports_seed && imageSeed.trim() ? Number(imageSeed) : undefined,
        unload_after: unloadAfter,
      });
      setActiveJob(resp.data);
      if (resp.data.status === "queued" || resp.data.status === "running") {
        void pollVisualJob(resp.data.visual_job_id, selectedScene.scene_id);
      } else {
        setImageBusy(false);
        await loadWorkspace(selectedScene.scene_id);
        pushToast("Reference image ready", `Generated scene ${selectedScene.scene_number} image.`, "success");
      }
    } catch (error) {
      setImageBusy(false);
      const msg = error instanceof BackendRequestError ? error.message : "Image generation failed.";
      setErrorBanner(msg);
      pushToast("Image generation failed", msg, "error");
    }
  };

  const handleUploadReferenceImage = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file || !selectedScene) return;
    setUploadingImage(true);
    try {
      await uploadSceneReferenceImageApi(apiBaseUrl, projectId, selectedScene.scene_id, file);
      await loadWorkspace(selectedScene.scene_id);
      pushToast("Reference image uploaded", `Validated & saved "${file.name}".`, "success");
    } catch (error) {
      const msg = error instanceof BackendRequestError ? error.message : "Image upload failed.";
      pushToast("Upload rejected", msg, "error");
    } finally {
      setUploadingImage(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  const handleSaveFallbackChain = async () => {
    if (!selectedVideoModelId) return;
    const taskKey = videoMode === VisualGenerationMode.IMAGE_TO_VIDEO ? "image_to_video" : "text_to_video";
    const fbChain = [fallback1ModelId, fallback2ModelId].filter(
      (id) => Boolean(id) && id !== selectedVideoModelId
    );
    try {
      const resp = await updateVisualFallbackConfigApi(apiBaseUrl, projectId, {
        task_key: taskKey,
        primary_model_id: selectedVideoModelId,
        fallback_model_ids: fbChain,
        auto_fallback_enabled: autoFallback,
      });
      setFallbackConfigs(resp.data.configs);
      pushToast("Fallback chain saved", `Saved ${taskKey} fallback order.`, "success");
    } catch (error) {
      pushToast("Fallback update failed", error instanceof BackendRequestError ? error.message : "Failed.", "error");
    }
  };

  const handleGenerateSceneVideo = async () => {
    if (!selectedScene) return;
    setVideoBusy(true);
    setErrorBanner(null);
    const fbChain = [fallback1ModelId, fallback2ModelId].filter(
      (id) => Boolean(id) && id !== selectedVideoModelId
    );
    const payload = {
      model_id: selectedVideoModelId || null,
      fallback_model_ids: fbChain,
      allow_fallback: autoFallback,
      allow_mode_fallback: allowModeFallback,
      video_prompt: draftVideoPrompt,
      negative_prompt: activeVideoModel?.supports_negative_prompt ? draftNegativePrompt : undefined,
      reference_asset_id: selectedScene.active_reference_asset_id,
      aspect_ratio: draftAspectRatio,
      target_resolution: videoResolution,
      duration_seconds: videoDuration,
      fps: videoFps,
      motion_intensity: activeVideoModel?.supports_motion_intensity ? videoMotionIntensity : undefined,
      camera_movement: draftCamera,
      seed: activeVideoModel?.supports_seed && videoSeed.trim() ? Number(videoSeed) : undefined,
      steps: activeVideoModel?.supports_steps ? videoSteps : undefined,
      guidance_scale: activeVideoModel?.supports_guidance_scale ? videoGuidance : undefined,
      unload_after: unloadAfter,
    };
    try {
      const resp =
        videoMode === VisualGenerationMode.IMAGE_TO_VIDEO
          ? await generateSceneI2VApi(apiBaseUrl, projectId, selectedScene.scene_id, payload)
          : await generateSceneT2VApi(apiBaseUrl, projectId, selectedScene.scene_id, payload);
      setActiveJob(resp.data);
      if (resp.data.status === "queued" || resp.data.status === "running") {
        void pollVisualJob(resp.data.visual_job_id, selectedScene.scene_id);
      } else {
        setVideoBusy(false);
        await Promise.all([loadWorkspace(selectedScene.scene_id), refreshProjects()]);
        pushToast("Scene clip ready", `Validated clip for Scene ${selectedScene.scene_number}.`, "success");
      }
    } catch (error) {
      setVideoBusy(false);
      const msg = error instanceof BackendRequestError ? error.message : "Video generation failed.";
      setErrorBanner(msg);
      pushToast("Video generation failed", msg, "error");
    }
  };

  const handleRetryScene = async (scene: VisualScene) => {
    setVideoBusy(true);
    setErrorBanner(null);
    try {
      const resp = await retryVisualSceneApi(apiBaseUrl, projectId, scene.scene_id, {
        model_id: selectedVideoModelId || null,
        allow_fallback: autoFallback,
        allow_mode_fallback: allowModeFallback,
        target_resolution: videoResolution,
        duration_seconds: videoDuration,
        fps: videoFps,
      });
      setActiveJob(resp.data);
      if (resp.data.status === "queued" || resp.data.status === "running") {
        void pollVisualJob(resp.data.visual_job_id, scene.scene_id);
      } else {
        setVideoBusy(false);
        await loadWorkspace(scene.scene_id);
      }
    } catch (error) {
      setVideoBusy(false);
      pushToast("Scene retry failed", error instanceof BackendRequestError ? error.message : "Failed.", "error");
    }
  };

  const handleGenerateAll = async (onlyFailed = false) => {
    const targetIds = onlyFailed
      ? scenes.filter((s) => s.generation_status === "failed" || s.generation_status === "interrupted").map((s) => s.scene_id)
      : undefined;
    if (onlyFailed && (!targetIds || targetIds.length === 0)) {
      pushToast("Nothing to retry", "No failed or interrupted scenes to retry.", "info");
      return;
    }
    setVideoBusy(true);
    setErrorBanner(null);
    const fbChain = [fallback1ModelId, fallback2ModelId].filter(
      (id) => Boolean(id) && id !== selectedVideoModelId
    );
    try {
      const resp = await generateAllVisualClipsApi(apiBaseUrl, projectId, {
        generation_mode: videoMode,
        execution_mode: executionMode,
        model_id: selectedVideoModelId || null,
        fallback_model_ids: fbChain,
        allow_fallback: autoFallback,
        allow_mode_fallback: allowModeFallback,
        scene_ids: targetIds ?? null,
        aspect_ratio: draftAspectRatio,
        target_resolution: videoResolution,
        duration_seconds: videoDuration,
        fps: videoFps,
        unload_after: unloadAfter,
      });
      setActiveJob(resp.data);
      if (resp.data.status === "queued" || resp.data.status === "running") {
        void pollVisualJob(resp.data.visual_job_id, selectedSceneId);
      } else {
        setVideoBusy(false);
        await Promise.all([loadWorkspace(selectedSceneId), refreshProjects()]);
        pushToast("Batch generation complete", `Processed ${resp.data.total_scenes} scene(s).`, "success");
      }
    } catch (error) {
      setVideoBusy(false);
      const msg = error instanceof BackendRequestError ? error.message : "Batch generation failed.";
      setErrorBanner(msg);
      pushToast("Batch generation failed", msg, "error");
    }
  };

  const handleCancelJob = async () => {
    if (!activeJob) return;
    try {
      const resp = await cancelVisualJobApi(apiBaseUrl, projectId, activeJob.visual_job_id);
      setActiveJob(resp.data);
      pushToast("Cancellation requested", "Stopping visual generation while keeping completed scenes.", "info");
    } catch (error) {
      pushToast("Cancel failed", error instanceof BackendRequestError ? error.message : "Failed.", "error");
    }
  };

  const handleSelectPreferredAsset = async (sceneAssetId: string) => {
    if (!selectedScene) return;
    try {
      await selectPreferredClipApi(apiBaseUrl, projectId, selectedScene.scene_id, sceneAssetId);
      await loadWorkspace(selectedScene.scene_id);
      pushToast("Preferred asset updated", "Updated active scene asset for Phase 9 manifest.", "success");
    } catch (error) {
      pushToast("Update failed", error instanceof BackendRequestError ? error.message : "Failed.", "error");
    }
  };

  const handleValidateAsset = async (sceneAssetId: string) => {
    try {
      const resp = await validateSceneAssetApi(apiBaseUrl, projectId, sceneAssetId);
      await loadSceneDetails(selectedSceneId);
      pushToast("Clip validated", `${resp.data.width}x${resp.data.height} verified cleanly.`, "success");
    } catch (error) {
      pushToast("Validation failed", error instanceof BackendRequestError ? error.message : "Corrupt or invalid media.", "error");
    }
  };

  const activePreviewClip = useMemo(() => {
    if (sceneClips.length === 0) return null;
    return sceneClips.find((c) => c.scene_asset_id === previewClipId) ?? sceneClips[0];
  }, [previewClipId, sceneClips]);

  const runtimeConnected = Boolean(backend.runtimeStatus?.connected);
  const approvedScript = scripts.find((s) => s.is_approved) ?? null;

  if (loading && !projectDetail) {
    return (
      <Card glass>
        <CardContent className="py-16 text-center space-y-2">
          <RefreshCw className="h-6 w-6 animate-spin text-cyan-400 mx-auto" aria-hidden="true" />
          <p className="text-sm text-slate-300">Loading Visual Generation Studio...</p>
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
              Visual Generation Studio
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
            onClick={() => void loadWorkspace(selectedSceneId)}
            disabled={loading}
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} aria-hidden="true" />
            <span>Refresh</span>
          </Button>
          <Link href={`/projects/${encodeURIComponent(projectId)}/script`}>
            <Button variant="outline" size="sm">
              <FileText className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Script Studio</span>
            </Button>
          </Link>
          <Link href={`/projects/${encodeURIComponent(projectId)}/voice`}>
            <Button variant="outline" size="sm">
              <Mic className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Voice Studio</span>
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

      {!runtimeConnected && (
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-xs text-amber-200 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-start gap-2.5">
            <WifiOff className="h-4 w-4 text-amber-400 shrink-0 mt-0.5" aria-hidden="true" />
            <div>
              <p className="font-medium text-amber-100">GPU Worker Runtime Disconnected</p>
              <p className="text-amber-200/80 mt-0.5">
                You can plan scenes, edit visual prompts, upload reference images, and review saved video clips offline. Connect Colab, Kaggle, or Local GPU to synthesize new AI visuals.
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
            <p className="font-medium text-red-100">Visual Generation Notice</p>
            <p className="text-red-200/90 break-words">{errorBanner}</p>
          </div>
        </div>
      )}

      {/* KPI Summary Strip */}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <Card glass>
          <CardContent className="p-4 space-y-1">
            <p className="text-[11px] text-slate-400">Scene Queue</p>
            <p className="text-lg font-semibold font-mono tabular-nums text-slate-100">
              {scenesData?.completed_scenes ?? 0} / {scenesData?.total_scenes ?? 0} Ready
            </p>
            <p className="text-[11px] text-slate-500 font-mono tabular-nums">
              {scenesData?.pending_scenes ?? 0} pending · {scenesData?.failed_scenes ?? 0} failed
            </p>
          </CardContent>
        </Card>
        <Card glass>
          <CardContent className="p-4 space-y-1">
            <p className="text-[11px] text-slate-400">Script & Plan</p>
            <p className="text-sm font-semibold text-slate-100 truncate">
              {approvedScript ? approvedScript.title : "Unapproved Draft"}
            </p>
            <p className="text-[11px] text-slate-500">
              {scenesData?.plan_approved ? "Scene Plan Approved" : "Awaiting Plan Approval"}
            </p>
          </CardContent>
        </Card>
        <Card glass>
          <CardContent className="p-4 space-y-1">
            <p className="text-[11px] text-slate-400">Video Model</p>
            <p className="text-sm font-semibold text-slate-100 truncate">
              {activeVideoModel?.display_name ?? "None Selected"}
            </p>
            <p className="text-[11px] text-slate-500 font-mono tabular-nums">
              {activeVideoModel
                ? `${activeVideoModel.min_vram_gb} GB min VRAM · ${videoResolution}`
                : videoMode}
            </p>
          </CardContent>
        </Card>
        <Card glass>
          <CardContent className="p-4 space-y-1">
            <p className="text-[11px] text-slate-400">Validation Engine</p>
            <p className="text-sm font-semibold text-slate-100">
              {ffmpegAvailable ? "FFmpeg + FFprobe Ready" : "FFprobe Required"}
            </p>
            <p className="text-[11px] text-slate-500">
              Strict video stream & SHA-256 check
            </p>
          </CardContent>
        </Card>
        <Card glass>
          <CardContent className="p-4 space-y-1">
            <p className="text-[11px] text-slate-400">Project Storage</p>
            <p className="text-lg font-semibold font-mono tabular-nums text-slate-100">
              {formatBytes(projectDetail?.project.storage_usage_bytes ?? 0)}
            </p>
            <p className="text-[11px] text-slate-500 font-mono tabular-nums">
              {manifestData?.completed_video_scenes ?? 0} manifest clips
            </p>
          </CardContent>
        </Card>
      </div>

      {/* Active Generation Job Progress */}
      {activeJob && (activeJob.status === "queued" || activeJob.status === "running") && (
        <Card glass>
          <CardContent className="p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <RefreshCw className="h-4 w-4 animate-spin text-cyan-400" aria-hidden="true" />
                <span className="text-sm font-medium text-slate-100">
                  Visual Generation Active ({activeJob.generation_mode})
                </span>
                <span className="text-xs font-mono tabular-nums text-cyan-300">
                  {activeJob.completed_scenes}/{activeJob.total_scenes} scenes · {activeJob.progress.toFixed(0)}%
                </span>
              </div>
              <Button variant="destructive" size="sm" onClick={() => void handleCancelJob()}>
                <Square className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Cancel Job</span>
              </Button>
            </div>
            <Progress value={activeJob.progress} />
          </CardContent>
        </Card>
      )}

      {/* Script Breakdown & Scene Planning Controls */}
      <Card glass>
        <CardHeader className="pb-3">
          <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <CardTitle className="text-base">Scene Planning from Approved Script</CardTitle>
              <CardDescription className="text-xs">
                Break narration sections into ordered visual scenes with prompts, camera direction, and duration estimates.
              </CardDescription>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Button
                variant="outline"
                size="sm"
                onClick={() => setManifestDialogOpen(true)}
                disabled={!manifestData}
              >
                <Layers className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Phase 9 Manifest ({manifestData?.completed_video_scenes ?? 0})</span>
              </Button>
              <Button
                size="sm"
                onClick={() => void handleApprovePlan()}
                disabled={approvingPlan || scenes.length === 0}
              >
                <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{scenesData?.plan_approved ? "Scene Plan Approved" : "Approve Scene Plan"}</span>
              </Button>
            </div>
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          {scripts.length === 0 ? (
            <div className="rounded-md border border-border bg-slate-950/50 p-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <p className="text-xs text-slate-300">
                No documentary script exists yet. Create and approve a script in Script Studio to plan scenes.
              </p>
              <Link href={`/projects/${encodeURIComponent(projectId)}/script`}>
                <Button size="sm">Open Script Studio</Button>
              </Link>
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-3 md:grid-cols-6 items-end">
              <div className="md:col-span-2 space-y-1.5">
                <Label htmlFor="vis-script-select">Source Script</Label>
                <Select
                  id="vis-script-select"
                  value={selectedScriptId}
                  onChange={(e) => setSelectedScriptId(e.target.value)}
                >
                  {scripts.map((s) => (
                    <option key={s.script_id} value={s.script_id}>
                      {s.title} ({s.is_approved ? "Approved" : "Draft"} · {s.sections.length} sections)
                    </option>
                  ))}
                </Select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="vis-plan-style">Visual Style</Label>
                <Select
                  id="vis-plan-style"
                  value={planStyle}
                  onChange={(e) => setPlanStyle(e.target.value)}
                >
                  {stylePresets.map((st) => (
                    <option key={st} value={st}>
                      {st}
                    </option>
                  ))}
                </Select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="vis-plan-mode">Default Mode</Label>
                <Select
                  id="vis-plan-mode"
                  value={planMode}
                  onChange={(e) => setPlanMode(e.target.value as VisualGenerationMode)}
                >
                  <option value={VisualGenerationMode.IMAGE_TO_VIDEO}>Image-to-Video (I2V)</option>
                  <option value={VisualGenerationMode.TEXT_TO_VIDEO}>Text-to-Video (T2V)</option>
                </Select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="vis-plan-dur">Target Scene Sec</Label>
                <Input
                  id="vis-plan-dur"
                  type="number"
                  min={4}
                  max={45}
                  value={planSceneDuration}
                  onChange={(e) => setPlanSceneDuration(Number(e.target.value) || 12)}
                />
              </div>
              <div className="flex flex-col gap-2">
                <label className="flex items-center gap-2 text-[11px] text-slate-400 cursor-pointer">
                  <Switch
                    checked={allowUnapprovedScript}
                    onCheckedChange={setAllowUnapprovedScript}
                  />
                  <span>Allow unapproved</span>
                </label>
                <Button onClick={() => void handlePlanScenes()} disabled={planningBusy}>
                  <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{planningBusy ? "Planning..." : scenes.length > 0 ? "Re-Plan Scenes" : "Plan Scenes"}</span>
                </Button>
              </div>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Main 2-Column Studio Workspace */}
      {scenes.length > 0 && (
        <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
          {/* Left Column: Ordered Scene Queue + Batch Controls */}
          <div className="xl:col-span-4 space-y-4">
            <Card glass>
              <CardHeader className="pb-3">
                <CardTitle className="text-sm">Scene Queue ({scenes.length})</CardTitle>
                <CardDescription className="text-xs">
                  Ordered scenes mapped to narration & validated clips.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-3">
                <div className="flex flex-wrap gap-2">
                  <Button
                    size="sm"
                    onClick={() => void handleGenerateAll(false)}
                    disabled={videoBusy || !runtimeConnected}
                    className="flex-1"
                  >
                    <Play className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Generate All Pending</span>
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => void handleGenerateAll(true)}
                    disabled={videoBusy || !runtimeConnected}
                  >
                    <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Retry Failed</span>
                  </Button>
                </div>

                <Separator />

                <div className="space-y-2 max-h-[680px] overflow-y-auto pr-1">
                  {scenes.map((scene, index) => {
                    const active = scene.scene_id === selectedScene?.scene_id;
                    const tone =
                      scene.generation_status === "completed"
                        ? "nominal"
                        : scene.generation_status === "failed" || scene.generation_status === "interrupted"
                          ? "error"
                          : scene.generation_status === "generating_image" || scene.generation_status === "generating_video"
                            ? "loading"
                            : "neutral";
                    return (
                      <div
                        key={scene.scene_id}
                        className={`rounded-md border p-3 transition-colors ${
                          active
                            ? "border-cyan-500/60 bg-cyan-950/20"
                            : "border-border bg-slate-950/40 hover:border-slate-700"
                        }`}
                      >
                        <button
                          type="button"
                          onClick={() => handleSelectScene(scene)}
                          className="w-full text-left space-y-1.5 cursor-pointer"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-xs font-mono tabular-nums text-cyan-300">
                              Scene {String(scene.scene_number).padStart(2, "0")}
                            </span>
                            <StatusIndicator tone={tone} label={scene.generation_status} />
                          </div>
                          <p className="text-xs font-medium text-slate-100 truncate">
                            {scene.scene_title}
                          </p>
                          <p className="text-[11px] text-slate-400 line-clamp-2">
                            {scene.narration_text}
                          </p>
                          <div className="flex items-center justify-between text-[11px] text-slate-500 font-mono tabular-nums pt-1">
                            <span>
                              {scene.generation_mode === VisualGenerationMode.IMAGE_TO_VIDEO ? "I2V" : "T2V"} ·{" "}
                              {scene.estimated_duration_seconds.toFixed(1)}s
                            </span>
                            <span>
                              {scene.active_reference_asset ? "IMG Ready" : "No IMG"} ·{" "}
                              {scene.active_video_asset ? "CLIP Ready" : "No CLIP"}
                            </span>
                          </div>
                        </button>

                        <div className="flex items-center justify-end gap-1 pt-2 mt-2 border-t border-border/60">
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => void handleMoveScene(index, -1)}
                            disabled={index === 0}
                            title="Move up"
                          >
                            <ArrowUp className="h-3 w-3" aria-hidden="true" />
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => void handleMoveScene(index, 1)}
                            disabled={index === scenes.length - 1}
                            title="Move down"
                          >
                            <ArrowDown className="h-3 w-3" aria-hidden="true" />
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => void handleSplitScene(scene)}
                            title="Split scene"
                          >
                            <Scissors className="h-3 w-3" aria-hidden="true" />
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => void handleMergeWithNext(scene, index)}
                            disabled={index >= scenes.length - 1}
                            title="Merge with next scene"
                          >
                            <Merge className="h-3 w-3" aria-hidden="true" />
                          </Button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </CardContent>
            </Card>
          </div>

          {/* Right Column: Selected Scene Inspector, Reference Image, Video Generator & Clip Comparison */}
          {selectedScene && (
            <div className="xl:col-span-8 space-y-6">
              {/* Scene Direction & Prompt Editor */}
              <Card glass>
                <CardHeader className="pb-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <CardTitle className="text-base">
                        Scene {selectedScene.scene_number}: {selectedScene.scene_title}
                      </CardTitle>
                      <CardDescription className="text-xs">
                        Source: {selectedScene.source_section_title} · Prompt v{selectedScene.current_prompt_version}
                      </CardDescription>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <Button variant="outline" size="sm" onClick={() => setPromptHistoryOpen(true)}>
                        <History className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>Prompt Versions ({promptVersions.length})</span>
                      </Button>
                      <Button size="sm" onClick={() => void handleSaveScene()} disabled={savingScene}>
                        <Save className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>{savingScene ? "Saving..." : "Save Scene"}</span>
                      </Button>
                    </div>
                  </div>
                </CardHeader>
                <CardContent className="space-y-4">
                  <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
                    <div className="md:col-span-2 space-y-1.5">
                      <Label htmlFor="scn-title">Scene Title</Label>
                      <Input
                        id="scn-title"
                        value={draftTitle}
                        onChange={(e) => setDraftTitle(e.target.value)}
                      />
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="scn-style">Visual Style</Label>
                      <Select
                        id="scn-style"
                        value={draftStyle}
                        onChange={(e) => setDraftStyle(e.target.value)}
                      >
                        {stylePresets.map((st) => (
                          <option key={st} value={st}>
                            {st}
                          </option>
                        ))}
                      </Select>
                    </div>
                  </div>

                  <div className="space-y-1.5">
                    <Label htmlFor="scn-narration">Narration Text</Label>
                    <Textarea
                      id="scn-narration"
                      rows={2}
                      value={draftNarration}
                      onChange={(e) => setDraftNarration(e.target.value)}
                    />
                  </div>

                  <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                    <div className="space-y-1.5">
                      <Label htmlFor="scn-cam">Camera Movement</Label>
                      <Select
                        id="scn-cam"
                        value={draftCamera}
                        onChange={(e) => setDraftCamera(e.target.value)}
                      >
                        {cameraPresets.map((c) => (
                          <option key={c} value={c}>
                            {c}
                          </option>
                        ))}
                      </Select>
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="scn-motion">Subject Motion</Label>
                      <Select
                        id="scn-motion"
                        value={draftMotion}
                        onChange={(e) => setDraftMotion(e.target.value)}
                      >
                        {motionPresets.map((m) => (
                          <option key={m} value={m}>
                            {m}
                          </option>
                        ))}
                      </Select>
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="scn-lighting">Lighting</Label>
                      <Input
                        id="scn-lighting"
                        value={draftLighting}
                        onChange={(e) => setDraftLighting(e.target.value)}
                      />
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="scn-aspect">Aspect Ratio</Label>
                      <Select
                        id="scn-aspect"
                        value={draftAspectRatio}
                        onChange={(e) => setDraftAspectRatio(e.target.value)}
                      >
                        <option value="16:9">16:9 (Landscape)</option>
                        <option value="9:16">9:16 (Vertical)</option>
                        <option value="1:1">1:1 (Square)</option>
                      </Select>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                    <div className="space-y-1.5">
                      <Label htmlFor="scn-img-prompt">Image Prompt (Keyframe / Reference)</Label>
                      <Textarea
                        id="scn-img-prompt"
                        rows={3}
                        value={draftImagePrompt}
                        onChange={(e) => setDraftImagePrompt(e.target.value)}
                      />
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="scn-vid-prompt">Video Prompt (Motion & Camera)</Label>
                      <Textarea
                        id="scn-vid-prompt"
                        rows={3}
                        value={draftVideoPrompt}
                        onChange={(e) => setDraftVideoPrompt(e.target.value)}
                      />
                    </div>
                  </div>

                  <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
                    <Input
                      placeholder="Optional guidance to refine prompts (e.g. emphasize aerial fog, slower pan)..."
                      value={regenInstructions}
                      onChange={(e) => setRegenInstructions(e.target.value)}
                    />
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => void handleRegeneratePrompt()}
                      disabled={regenPromptBusy}
                      className="shrink-0"
                    >
                      <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>{regenPromptBusy ? "Regenerating..." : "Regenerate Prompts"}</span>
                    </Button>
                  </div>
                </CardContent>
              </Card>

              {/* Reference Image Generation & User Upload */}
              <Card glass>
                <CardHeader className="pb-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <CardTitle className="text-base">Scene Reference Image (I2V Keyframe)</CardTitle>
                      <CardDescription className="text-xs">
                        Generate a frame with SDXL/FLUX or upload your own PNG/JPEG/WEBP image. User uploads never overwrite AI history.
                      </CardDescription>
                    </div>
                    <div className="flex items-center gap-2">
                      <input
                        ref={fileInputRef}
                        type="file"
                        accept="image/png,image/jpeg,image/webp"
                        className="hidden"
                        onChange={(e) => void handleUploadReferenceImage(e)}
                      />
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => fileInputRef.current?.click()}
                        disabled={uploadingImage}
                      >
                        <Upload className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>{uploadingImage ? "Uploading..." : "Upload Image"}</span>
                      </Button>
                      <Button
                        size="sm"
                        onClick={() => void handleGenerateReferenceImage()}
                        disabled={imageBusy || !runtimeConnected}
                      >
                        <ImageIcon className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>{imageBusy ? "Generating..." : "Generate Image"}</span>
                      </Button>
                    </div>
                  </div>
                </CardHeader>
                <CardContent className="space-y-4">
                  <div className="grid grid-cols-1 gap-3 md:grid-cols-4 items-end">
                    <div className="md:col-span-2 space-y-1.5">
                      <Label htmlFor="vis-img-model">Image Model</Label>
                      <Select
                        id="vis-img-model"
                        value={selectedImageModelId}
                        onChange={(e) => setSelectedImageModelId(e.target.value)}
                      >
                        {imageModels.map((m) => (
                          <option key={m.model_id} value={m.model_id}>
                            {m.display_name} · {m.cached ? "Cached" : "Not Cached"} ·{" "}
                            {m.compatible ? "Compatible" : m.compatibility_status}
                          </option>
                        ))}
                      </Select>
                    </div>
                    {activeImageModel?.supports_steps && (
                      <div className="space-y-1.5">
                        <Label htmlFor="vis-img-steps">Steps</Label>
                        <Input
                          id="vis-img-steps"
                          type="number"
                          min={activeImageModel.min_steps}
                          max={activeImageModel.max_steps}
                          value={imageSteps}
                          onChange={(e) => setImageSteps(Number(e.target.value) || 20)}
                        />
                      </div>
                    )}
                    {activeImageModel?.supports_guidance_scale && (
                      <div className="space-y-1.5">
                        <Label htmlFor="vis-img-cfg">Guidance Scale</Label>
                        <Input
                          id="vis-img-cfg"
                          type="number"
                          step="0.5"
                          value={imageGuidance}
                          onChange={(e) => setImageGuidance(Number(e.target.value) || 3.5)}
                        />
                      </div>
                    )}
                    {activeImageModel?.supports_seed && (
                      <div className="space-y-1.5">
                        <Label htmlFor="vis-img-seed">Seed (Optional)</Label>
                        <Input
                          id="vis-img-seed"
                          placeholder="Random"
                          value={imageSeed}
                          onChange={(e) => setImageSeed(e.target.value)}
                        />
                      </div>
                    )}
                  </div>

                  {sceneImages.length > 0 ? (
                    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                      {sceneImages.map((img) => (
                        <div
                          key={img.scene_asset_id}
                          className={`rounded-md border p-2 space-y-2 ${
                            img.is_preferred
                              ? "border-cyan-500/60 bg-cyan-950/15"
                              : "border-border bg-slate-950/40"
                          }`}
                        >
                          <img
                            src={getProjectAssetDownloadUrl(apiBaseUrl, projectId, img.asset_id)}
                            alt={`Scene ${selectedScene.scene_number} reference`}
                            className="w-full h-28 object-cover rounded border border-border/50 bg-slate-900"
                          />
                          <div className="text-[11px] space-y-1">
                            <p className="text-slate-200 font-medium truncate">
                              {img.is_user_upload ? "User Upload" : img.model_id || "Generated"}
                            </p>
                            <p className="font-mono tabular-nums text-slate-400">
                              {img.width}x{img.height} · {formatBytes(img.file_size_bytes)}
                            </p>
                            {!img.is_preferred ? (
                              <Button
                                variant="outline"
                                size="sm"
                                onClick={() => void handleSelectPreferredAsset(img.scene_asset_id)}
                                className="w-full h-7 text-[11px]"
                              >
                                Use as Active
                              </Button>
                            ) : (
                              <span className="block text-cyan-300 font-medium">Active Reference</span>
                            )}
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="text-xs text-slate-500">
                      No reference image yet. Generate one above, upload an image, or switch to Text-to-Video mode below.
                    </p>
                  )}
                </CardContent>
              </Card>

              {/* Video Generation & Capability Controls */}
              <Card glass>
                <CardHeader className="pb-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <CardTitle className="text-base">AI Video Generation & Fallback Chain</CardTitle>
                      <CardDescription className="text-xs">
                        Model list and controls adapt strictly to the chosen generation mode and model capabilities.
                      </CardDescription>
                    </div>
                    <div
                      role="tablist"
                      aria-label="Video generation mode"
                      className="flex items-center gap-1 rounded-md border border-border bg-slate-950/60 p-1"
                    >
                      <button
                        type="button"
                        role="tab"
                        aria-selected={videoMode === VisualGenerationMode.IMAGE_TO_VIDEO}
                        onClick={() => setVideoMode(VisualGenerationMode.IMAGE_TO_VIDEO)}
                        className={`rounded px-3 py-1 text-xs font-medium cursor-pointer ${
                          videoMode === VisualGenerationMode.IMAGE_TO_VIDEO
                            ? "bg-primary text-primary-foreground"
                            : "text-slate-400 hover:text-slate-100"
                        }`}
                      >
                        Image-to-Video
                      </button>
                      <button
                        type="button"
                        role="tab"
                        aria-selected={videoMode === VisualGenerationMode.TEXT_TO_VIDEO}
                        onClick={() => setVideoMode(VisualGenerationMode.TEXT_TO_VIDEO)}
                        className={`rounded px-3 py-1 text-xs font-medium cursor-pointer ${
                          videoMode === VisualGenerationMode.TEXT_TO_VIDEO
                            ? "bg-primary text-primary-foreground"
                            : "text-slate-400 hover:text-slate-100"
                        }`}
                      >
                        Text-to-Video
                      </button>
                    </div>
                  </div>
                </CardHeader>
                <CardContent className="space-y-4">
                  <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
                    <div className="space-y-1.5">
                      <Label htmlFor="vis-vid-model">Primary Video Model ({videoMode === VisualGenerationMode.IMAGE_TO_VIDEO ? "I2V" : "T2V"})</Label>
                      <Select
                        id="vis-vid-model"
                        value={selectedVideoModelId}
                        onChange={(e) => setSelectedVideoModelId(e.target.value)}
                      >
                        {videoModelsForMode.map((m) => (
                          <option key={m.model_id} value={m.model_id}>
                            {m.display_name} · {m.cached ? "Cached" : "Not Cached"} ·{" "}
                            {m.compatible ? "Compatible" : m.compatibility_status}
                          </option>
                        ))}
                      </Select>
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="vis-fb1">Fallback 1</Label>
                      <Select
                        id="vis-fb1"
                        value={fallback1ModelId}
                        onChange={(e) => setFallback1ModelId(e.target.value)}
                      >
                        <option value="">None</option>
                        {videoModelsForMode
                          .filter((m) => m.model_id !== selectedVideoModelId)
                          .map((m) => (
                            <option key={m.model_id} value={m.model_id}>
                              {m.display_name}
                            </option>
                          ))}
                      </Select>
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="vis-fb2">Fallback 2</Label>
                      <Select
                        id="vis-fb2"
                        value={fallback2ModelId}
                        onChange={(e) => setFallback2ModelId(e.target.value)}
                      >
                        <option value="">None</option>
                        {videoModelsForMode
                          .filter((m) => m.model_id !== selectedVideoModelId && m.model_id !== fallback1ModelId)
                          .map((m) => (
                            <option key={m.model_id} value={m.model_id}>
                              {m.display_name}
                            </option>
                          ))}
                      </Select>
                    </div>
                  </div>

                  {activeVideoModel && (
                    <div className="rounded-md border border-border bg-slate-950/50 p-3 text-xs space-y-1">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-medium text-slate-200">
                          {activeVideoModel.display_name} ({activeVideoModel.huggingface_repo})
                        </span>
                        <span className="font-mono tabular-nums text-slate-400">
                          Min {activeVideoModel.min_vram_gb} GB VRAM · {activeVideoModel.compatible ? "Hardware Compatible" : activeVideoModel.compatibility_status}
                        </span>
                      </div>
                      <p className="text-slate-400">{activeVideoModel.compatibility_reason}</p>
                      {activeVideoModel.verification_note && (
                        <p className="text-[11px] text-slate-500">{activeVideoModel.verification_note}</p>
                      )}
                    </div>
                  )}

                  {/* Capability-Driven Video Parameters */}
                  {activeVideoModel && (
                    <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
                      <div className="space-y-1.5">
                        <Label htmlFor="vid-res">Resolution</Label>
                        <Select
                          id="vid-res"
                          value={videoResolution}
                          onChange={(e) => setVideoResolution(e.target.value)}
                        >
                          {activeVideoModel.supported_resolutions.map((r) => (
                            <option key={`${r.label}_${r.width}x${r.height}`} value={r.label}>
                              {r.label} ({r.width}x{r.height})
                            </option>
                          ))}
                        </Select>
                      </div>
                      <div className="space-y-1.5">
                        <Label htmlFor="vid-fps">FPS</Label>
                        <Select
                          id="vid-fps"
                          value={String(videoFps)}
                          onChange={(e) => setVideoFps(Number(e.target.value))}
                        >
                          {activeVideoModel.supported_fps.map((f) => (
                            <option key={f} value={String(f)}>
                              {f} fps
                            </option>
                          ))}
                        </Select>
                      </div>
                      <div className="space-y-1.5">
                        <Label htmlFor="vid-dur">Clip Duration (s)</Label>
                        <Input
                          id="vid-dur"
                          type="number"
                          step="0.5"
                          min={activeVideoModel.min_duration_seconds}
                          max={activeVideoModel.max_duration_seconds}
                          value={videoDuration}
                          onChange={(e) => setVideoDuration(Number(e.target.value) || activeVideoModel.min_duration_seconds)}
                        />
                      </div>
                      {activeVideoModel.supports_steps && (
                        <div className="space-y-1.5">
                          <Label htmlFor="vid-steps">Steps</Label>
                          <Input
                            id="vid-steps"
                            type="number"
                            min={activeVideoModel.min_steps}
                            max={activeVideoModel.max_steps}
                            value={videoSteps}
                            onChange={(e) => setVideoSteps(Number(e.target.value) || activeVideoModel.default_steps)}
                          />
                        </div>
                      )}
                      {activeVideoModel.supports_seed && (
                        <div className="space-y-1.5">
                          <Label htmlFor="vid-seed">Seed</Label>
                          <Input
                            id="vid-seed"
                            placeholder="Random"
                            value={videoSeed}
                            onChange={(e) => setVideoSeed(e.target.value)}
                          />
                        </div>
                      )}
                      {activeVideoModel.supports_guidance_scale && (
                        <div className="space-y-1.5">
                          <Label htmlFor="vid-cfg">Guidance Scale</Label>
                          <Input
                            id="vid-cfg"
                            type="number"
                            step="0.5"
                            value={videoGuidance}
                            onChange={(e) => setVideoGuidance(Number(e.target.value) || activeVideoModel.default_guidance_scale)}
                          />
                        </div>
                      )}
                      {activeVideoModel.supports_motion_intensity && (
                        <div className="space-y-1.5">
                          <Label htmlFor="vid-motion">Motion Intensity</Label>
                          <Input
                            id="vid-motion"
                            type="number"
                            step="0.1"
                            min={0.1}
                            max={2.0}
                            value={videoMotionIntensity}
                            onChange={(e) => setVideoMotionIntensity(Number(e.target.value) || 0.5)}
                          />
                        </div>
                      )}
                      <div className="space-y-1.5">
                        <Label htmlFor="vid-exec">Batch Execution</Label>
                        <Select
                          id="vid-exec"
                          value={executionMode}
                          onChange={(e) => setExecutionMode(e.target.value as "sequential" | "batch")}
                        >
                          <option value="sequential">Sequential (VRAM Safe)</option>
                          <option value="batch">Batch (Multi-GPU)</option>
                        </Select>
                      </div>
                    </div>
                  )}

                  {activeVideoModel?.supports_negative_prompt && (
                    <div className="space-y-1.5">
                      <Label htmlFor="vid-neg">Negative Prompt</Label>
                      <Input
                        id="vid-neg"
                        value={draftNegativePrompt}
                        onChange={(e) => setDraftNegativePrompt(e.target.value)}
                      />
                    </div>
                  )}

                  <div className="flex flex-wrap items-center justify-between gap-4 pt-2 border-t border-border/60">
                    <div className="flex flex-wrap items-center gap-4 text-xs text-slate-300">
                      <label className="flex items-center gap-2 cursor-pointer">
                        <Switch checked={autoFallback} onCheckedChange={setAutoFallback} />
                        <span>Auto-fallback within mode</span>
                      </label>
                      <label className="flex items-center gap-2 cursor-pointer">
                        <Switch checked={allowModeFallback} onCheckedChange={setAllowModeFallback} />
                        <span>Allow I2V→T2V fallback</span>
                      </label>
                      <label className="flex items-center gap-2 cursor-pointer">
                        <Switch checked={unloadAfter} onCheckedChange={setUnloadAfter} />
                        <span>Unload VRAM after clip</span>
                      </label>
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      <Button variant="outline" size="sm" onClick={() => void handleSaveFallbackChain()}>
                        Save Fallback Chain
                      </Button>
                      {(selectedScene.generation_status === "failed" ||
                        selectedScene.generation_status === "interrupted") && (
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => void handleRetryScene(selectedScene)}
                          disabled={videoBusy || !runtimeConnected}
                        >
                          <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>Retry Scene</span>
                        </Button>
                      )}
                      <Button
                        size="sm"
                        onClick={() => void handleGenerateSceneVideo()}
                        disabled={videoBusy || !runtimeConnected}
                      >
                        <Film className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>
                          {videoBusy
                            ? "Generating..."
                            : `Generate ${videoMode === VisualGenerationMode.IMAGE_TO_VIDEO ? "I2V" : "T2V"} Clip`}
                        </span>
                      </Button>
                    </div>
                  </div>
                </CardContent>
              </Card>

              {/* Clip Preview, Comparison & Attempt Provenance */}
              <Card glass>
                <CardHeader className="pb-3">
                  <CardTitle className="text-base">
                    Validated Video Clip Preview & Generation History
                  </CardTitle>
                  <CardDescription className="text-xs">
                    Play generated clips, compare regenerations, select the preferred clip for Phase 9, and inspect fallback provenance.
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-4">
                  {activePreviewClip ? (
                    <div className="space-y-3">
                      <video
                        key={activePreviewClip.scene_asset_id}
                        controls
                        preload="metadata"
                        src={getProjectAssetDownloadUrl(apiBaseUrl, projectId, activePreviewClip.asset_id)}
                        className="w-full max-h-[360px] rounded-md border border-border bg-black"
                      />
                      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 font-mono tabular-nums text-slate-300">
                          <span>{activePreviewClip.model_id || "model"}</span>
                          <span>·</span>
                          <span>{activePreviewClip.width}x{activePreviewClip.height}</span>
                          <span>·</span>
                          <span>{activePreviewClip.fps?.toFixed(1) ?? "?"} fps</span>
                          <span>·</span>
                          <span>{activePreviewClip.frame_count ?? "?"} frames</span>
                          <span>·</span>
                          <span>{formatDurationSeconds(activePreviewClip.duration_seconds ?? 0)}</span>
                          <span>·</span>
                          <span>{activePreviewClip.video_codec || activePreviewClip.container_format}</span>
                          <span>·</span>
                          <span>{formatBytes(activePreviewClip.file_size_bytes)}</span>
                        </div>
                        <div className="flex items-center gap-2">
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => void handleValidateAsset(activePreviewClip.scene_asset_id)}
                          >
                            <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>{activePreviewClip.validated ? "Re-Validate" : "Validate"}</span>
                          </Button>
                          {!activePreviewClip.is_preferred && (
                            <Button
                              size="sm"
                              onClick={() => void handleSelectPreferredAsset(activePreviewClip.scene_asset_id)}
                            >
                              Set Preferred Clip
                            </Button>
                          )}
                          <a
                            href={getProjectAssetDownloadUrl(apiBaseUrl, projectId, activePreviewClip.asset_id)}
                            download
                          >
                            <Button variant="outline" size="sm">
                              <Download className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>Download</span>
                            </Button>
                          </a>
                        </div>
                      </div>
                    </div>
                  ) : (
                    <p className="text-xs text-slate-500">
                      No validated video clips generated for Scene {selectedScene.scene_number} yet.
                    </p>
                  )}

                  {sceneClips.length > 1 && (
                    <div className="space-y-2">
                      <p className="text-xs font-medium text-slate-300">
                        Generated Clip Versions ({sceneClips.length})
                      </p>
                      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                        {sceneClips.map((clip) => (
                          <button
                            key={clip.scene_asset_id}
                            type="button"
                            onClick={() => setPreviewClipId(clip.scene_asset_id)}
                            className={`rounded-md border p-2.5 text-left text-xs cursor-pointer ${
                              activePreviewClip?.scene_asset_id === clip.scene_asset_id
                                ? "border-cyan-500/60 bg-cyan-950/20"
                                : "border-border bg-slate-950/40"
                            }`}
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-medium text-slate-100">{clip.model_id}</span>
                              {clip.is_preferred && (
                                <span className="text-[11px] text-cyan-300 font-medium">Preferred</span>
                              )}
                            </div>
                            <p className="font-mono tabular-nums text-[11px] text-slate-400 mt-1">
                              {clip.width}x{clip.height} · {clip.duration_seconds?.toFixed(2) ?? 0}s ·{" "}
                              {formatTimestamp(clip.created_at)}
                            </p>
                          </button>
                        ))}
                      </div>
                    </div>
                  )}

                  {sceneAttempts.length > 0 && (
                    <div className="space-y-2 pt-2 border-t border-border/60">
                      <p className="text-xs font-medium text-slate-300">
                        Attempt & Fallback Provenance ({sceneAttempts.length})
                      </p>
                      <div className="space-y-2 max-h-60 overflow-y-auto">
                        {sceneAttempts.map((att) => (
                          <div
                            key={att.attempt_id}
                            className="rounded border border-border bg-slate-950/50 p-2.5 text-[11px] space-y-1"
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <span className="font-mono text-slate-200">
                                {att.stage.toUpperCase()} ({att.generation_mode}) · Requested:{" "}
                                {att.requested_model_id || "auto"} → Actual:{" "}
                                {att.actual_model_id || "none"}
                              </span>
                              <span
                                className={
                                  att.status === "completed"
                                    ? "text-emerald-400 font-medium"
                                    : att.status === "failed" || att.status === "interrupted"
                                      ? "text-red-400 font-medium"
                                      : "text-amber-300 font-medium"
                                }
                              >
                                {att.status}
                              </span>
                            </div>
                            {att.used_fallback && (
                              <p className="text-amber-300">
                                Fallback triggered: {att.fallback_reason || "Primary model unavailable or failed"}
                              </p>
                            )}
                            {att.error_message && (
                              <p className="text-red-300">{att.error_message}</p>
                            )}
                            {att.executions.map((ex) => (
                              <p key={ex.execution_id} className="font-mono tabular-nums text-slate-400">
                                Execution {ex.model_id}: {ex.precision} · {ex.strategy} · GPU{" "}
                                {JSON.stringify(ex.gpu_indices)} · {ex.vram_reserved_mb} MB ·{" "}
                                {ex.inference_time_seconds ?? 0}s
                              </p>
                            ))}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </CardContent>
              </Card>
            </div>
          )}
        </div>
      )}

      {/* Prompt Version History Dialog */}
      <Dialog
        open={promptHistoryOpen}
        onOpenChange={setPromptHistoryOpen}
        title={`Prompt Versions · Scene ${selectedScene?.scene_number ?? ""}`}
        description="Immutable prompt revision snapshots preserved across edits and regenerations."
      >
        <div className="space-y-3 max-h-96 overflow-y-auto pr-1">
          {promptVersions.map((pv) => (
            <div key={pv.prompt_version_id} className="rounded border border-border bg-slate-950/50 p-3 text-xs space-y-1.5">
              <div className="flex items-center justify-between font-mono text-slate-300">
                <span>v{pv.version_number} · {pv.change_note}</span>
                <span className="text-slate-500">{formatTimestamp(pv.created_at)}</span>
              </div>
              <p className="text-slate-400"><strong className="text-slate-200">Image:</strong> {pv.image_prompt}</p>
              <p className="text-slate-400"><strong className="text-slate-200">Video:</strong> {pv.video_prompt}</p>
            </div>
          ))}
        </div>
      </Dialog>

      {/* Phase 9 Manifest Readiness Dialog */}
      <Dialog
        open={manifestDialogOpen}
        onOpenChange={setManifestDialogOpen}
        title="Phase 9 Scene Handoff Manifest"
        description="Structured ordered manifest exposing validated scene clips, checksums, durations, and script/audio links for Phase 9."
      >
        <div className="space-y-3">
          {manifestData && (
            <pre className="max-h-96 overflow-auto rounded-md border border-border bg-slate-950 p-3 text-[11px] font-mono text-slate-300">
              {JSON.stringify(manifestData, null, 2)}
            </pre>
          )}
        </div>
      </Dialog>
    </div>
  );
}
