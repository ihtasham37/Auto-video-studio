"use client";

import { useCallback, useMemo, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Edit3,
  Eye,
  Film,
  Image as ImageIcon,
  Layers,
  Lock,
  Play,
  RefreshCw,
  RotateCcw,
  Save,
  ShieldCheck,
  Sparkles,
  Upload,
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
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { StatusIndicator } from "@/components/common/status-indicator";
import {
  BackendRequestError,
  approveVisualScenePlanApi,
  fetchVisualSceneDetailApi,
  generateSceneI2VApi,
  generateSceneReferenceImageApi,
  planVisualScenesApi,
  regenerateVisualPromptApi,
  retryVisualSceneApi,
  selectPreferredClipApi,
  updateVisualSceneApi,
  uploadSceneReferenceImageApi,
} from "@/lib/api-client";
import type { ProductionModeSpec } from "@/lib/production-modes";
import { formatTimestamp } from "@/lib/formatters";
import type {
  AudioAsset,
  ScriptDetail,
  VisualModelCapabilities,
  VisualScene,
  VisualSceneDetailResponse,
  VisualScenesListResponse,
} from "@/types/api";
import { ProductionMode, VisualGenerationMode } from "@/types/api";

interface SceneManagerPanelProps {
  apiBaseUrl: string;
  projectId: string;
  spec: ProductionModeSpec;
  scenesData: VisualScenesListResponse | null;
  primaryScript: ScriptDetail | null;
  audioAssets: AudioAsset[];
  visualModels: VisualModelCapabilities[];
  cameraPresets: string[];
  onRefresh: () => Promise<void>;
  pushToast: (title: string, message: string, tone?: "info" | "success" | "error") => void;
}

function getSceneAssetFullUrl(apiBaseUrl: string, downloadUrl: string): string {
  if (downloadUrl.startsWith("http://") || downloadUrl.startsWith("https://")) {
    return downloadUrl;
  }
  const cleanBase = apiBaseUrl.replace(/\/+$/, "");
  return `${cleanBase}${downloadUrl.startsWith("/") ? "" : "/"}${downloadUrl}`;
}

function deriveModeSceneLabel(mode: ProductionMode, scene: VisualScene): string {
  if (mode === ProductionMode.STOCK_VIDEO) return "Stock Footage Scene";
  if (mode === ProductionMode.AI_CINEMATIC) {
    return scene.generation_mode === "image_to_video"
      ? "Hero Scene · AI Video"
      : "FFmpeg Camera Motion";
  }
  if (mode === ProductionMode.HYBRID) {
    if (scene.camera_movement.toLowerCase().includes("stock")) {
      return "Stock B-Roll Scene";
    }
    return scene.generation_mode === "image_to_video"
      ? "AI Animated Character"
      : "AI Character Scene";
  }
  return "AI Video (I2V)";
}

export function SceneManagerPanel({
  apiBaseUrl,
  projectId,
  spec,
  scenesData,
  primaryScript,
  audioAssets,
  visualModels,
  cameraPresets,
  onRefresh,
  pushToast,
}: SceneManagerPanelProps) {
  const [busyId, setBusyId] = useState<string | null>(null);
  const [selectedImageModelId, setSelectedImageModelId] = useState<string>(
    visualModels.find((m) => m.category === "image_generation")?.model_id ?? ""
  );
  const [selectedVideoModelId, setSelectedVideoModelId] = useState<string>(
    visualModels.find(
      (m) =>
        m.category === "image_to_video" || m.category === "text_to_video"
    )?.model_id ?? ""
  );

  // Scene Inspection & Comparison Modal
  const [inspectSceneDetail, setInspectSceneDetail] =
    useState<VisualSceneDetailResponse | null>(null);
  const [inspectLoading, setInspectLoading] = useState(false);

  // Inline Edit Prompt Modal
  const [editingScene, setEditingScene] = useState<VisualScene | null>(null);
  const [draftTitle, setDraftTitle] = useState("");
  const [draftNarration, setDraftNarration] = useState("");
  const [draftImagePrompt, setDraftImagePrompt] = useState("");
  const [draftVideoPrompt, setDraftVideoPrompt] = useState("");
  const [draftNegativePrompt, setDraftNegativePrompt] = useState("");
  const [draftCamera, setDraftCamera] = useState("");

  // Explicit confirmation dialog before regenerating an approved/completed scene
  const [confirmRegen, setConfirmRegen] = useState<{
    scene: VisualScene;
    action: "prompt" | "image" | "i2v" | "retry";
  } | null>(null);

  const scenes = scenesData?.scenes ?? [];
  const allowAiVisualGeneration = spec.id !== ProductionMode.STOCK_VIDEO;
  const allowAiVideoGeneration =
    spec.id === ProductionMode.AI_VIDEO ||
    spec.id === ProductionMode.AI_CINEMATIC ||
    spec.id === ProductionMode.HYBRID;

  const audioBySectionId = useMemo(() => {
    const map = new Map<string, AudioAsset>();
    for (const asset of audioAssets) {
      if (asset.section_id && !map.has(asset.section_id)) {
        map.set(asset.section_id, asset);
      }
    }
    return map;
  }, [audioAssets]);

  const handlePlanScenes = async () => {
    setBusyId("plan");
    try {
      await planVisualScenesApi(apiBaseUrl, projectId, {
        script_id: primaryScript?.script_id ?? null,
        generation_mode:
          spec.id === ProductionMode.AI_VIDEO
            ? VisualGenerationMode.IMAGE_TO_VIDEO
            : VisualGenerationMode.REFERENCE_IMAGE_ONLY,
        allow_unapproved: true,
        replace_existing: false,
      });
      pushToast(
        "Scenes planned",
        "Generated structured scene breakdown from active script.",
        "success"
      );
      await onRefresh();
    } catch (error) {
      pushToast(
        "Scene planning failed",
        error instanceof BackendRequestError
          ? error.message
          : "Unable to plan visual scenes.",
        "error"
      );
    } finally {
      setBusyId(null);
    }
  };

  const handleApprovePlan = async () => {
    setBusyId("approve-plan");
    try {
      await approveVisualScenePlanApi(apiBaseUrl, projectId, {
        script_id: primaryScript?.script_id ?? null,
        change_note: `Approved in ${spec.label} Mode Studio`,
      });
      pushToast(
        "Scene plan approved",
        "All scenes locked and approved for downstream video assembly.",
        "success"
      );
      await onRefresh();
    } catch (error) {
      pushToast(
        "Approval failed",
        error instanceof BackendRequestError
          ? error.message
          : "Unable to approve scene plan.",
        "error"
      );
    } finally {
      setBusyId(null);
    }
  };

  const openInspectModal = useCallback(
    async (sceneId: string) => {
      setInspectLoading(true);
      try {
        const res = await fetchVisualSceneDetailApi(
          apiBaseUrl,
          projectId,
          sceneId
        );
        setInspectSceneDetail(res.data);
      } catch (error) {
        pushToast(
          "Inspection failed",
          error instanceof BackendRequestError
            ? error.message
            : "Unable to load scene detail.",
          "error"
        );
      } finally {
        setInspectLoading(false);
      }
    },
    [apiBaseUrl, projectId, pushToast]
  );

  const openEditModal = (scene: VisualScene) => {
    setEditingScene(scene);
    setDraftTitle(scene.scene_title);
    setDraftNarration(scene.narration_text);
    setDraftImagePrompt(scene.image_prompt);
    setDraftVideoPrompt(scene.video_prompt);
    setDraftNegativePrompt(scene.negative_prompt);
    setDraftCamera(scene.camera_movement);
  };

  const handleSaveEdit = async () => {
    if (!editingScene) return;
    setBusyId(editingScene.scene_id);
    try {
      await updateVisualSceneApi(
        apiBaseUrl,
        projectId,
        editingScene.scene_id,
        {
          scene_title: draftTitle,
          narration_text: draftNarration,
          image_prompt: draftImagePrompt,
          video_prompt: draftVideoPrompt,
          negative_prompt: draftNegativePrompt,
          camera_movement: draftCamera,
          change_note: `Edited in ${spec.label} Scene Manager`,
        }
      );
      setEditingScene(null);
      pushToast(
        "Scene updated",
        `Saved prompt & narration changes for Scene ${editingScene.scene_number}.`,
        "success"
      );
      await onRefresh();
    } catch (error) {
      pushToast(
        "Update failed",
        error instanceof BackendRequestError
          ? error.message
          : "Unable to save scene edits.",
        "error"
      );
    } finally {
      setBusyId(null);
    }
  };

  const executeSceneAction = async (
    scene: VisualScene,
    action: "prompt" | "image" | "i2v" | "retry"
  ) => {
    setBusyId(scene.scene_id);
    try {
      if (action === "prompt") {
        await regenerateVisualPromptApi(
          apiBaseUrl,
          projectId,
          scene.scene_id,
          { change_note: "Regenerated via Scene Manager" }
        );
        pushToast(
          "Prompt regenerated",
          `Updated visual prompt for Scene ${scene.scene_number}.`,
          "success"
        );
      } else if (action === "image") {
        if (!allowAiVisualGeneration) {
          throw new Error(
            "AI image generation is prohibited in Stock Video mode."
          );
        }
        await generateSceneReferenceImageApi(
          apiBaseUrl,
          projectId,
          scene.scene_id,
          {
            model_id: selectedImageModelId || undefined,
            prompt: scene.image_prompt,
            negative_prompt: scene.negative_prompt,
          }
        );
        pushToast(
          "Reference image queued",
          `Started reference generation for Scene ${scene.scene_number}.`,
          "success"
        );
      } else if (action === "i2v") {
        if (!allowAiVideoGeneration) {
          throw new Error(
            "AI video generation is prohibited in Stock Video mode."
          );
        }
        await generateSceneI2VApi(apiBaseUrl, projectId, scene.scene_id, {
          model_id: selectedVideoModelId || undefined,
          video_prompt: scene.video_prompt,
          negative_prompt: scene.negative_prompt,
          reference_asset_id: scene.active_reference_asset_id ?? undefined,
          camera_movement: scene.camera_movement,
        });
        pushToast(
          "LTX-Video I2V queued",
          `Started video animation for Scene ${scene.scene_number}.`,
          "success"
        );
      } else if (action === "retry") {
        await retryVisualSceneApi(apiBaseUrl, projectId, scene.scene_id, {});
        pushToast(
          "Scene retried",
          `Retried visual generation for Scene ${scene.scene_number}.`,
          "success"
        );
      }
      await onRefresh();
    } catch (error) {
      pushToast(
        "Scene action failed",
        error instanceof BackendRequestError
          ? error.message
          : error instanceof Error
            ? error.message
            : "Request failed.",
        "error"
      );
    } finally {
      setBusyId(null);
    }
  };

  const triggerProtectedSceneAction = (
    scene: VisualScene,
    action: "prompt" | "image" | "i2v" | "retry"
  ) => {
    const isProtected =
      scene.plan_approved &&
      (scene.generation_status === "completed" ||
        Boolean(scene.active_reference_asset_id) ||
        Boolean(scene.active_video_asset_id));

    if (isProtected && action !== "retry") {
      setConfirmRegen({ scene, action });
      return;
    }
    void executeSceneAction(scene, action);
  };

  const handleUploadCustomAsset = async (scene: VisualScene, file: File) => {
    setBusyId(scene.scene_id);
    try {
      await uploadSceneReferenceImageApi(
        apiBaseUrl,
        projectId,
        scene.scene_id,
        file
      );
      pushToast(
        "Asset uploaded",
        `Uploaded custom visual for Scene ${scene.scene_number}.`,
        "success"
      );
      await onRefresh();
    } catch (error) {
      pushToast(
        "Upload failed",
        error instanceof BackendRequestError ? error.message : "Upload failed.",
        "error"
      );
    } finally {
      setBusyId(null);
    }
  };

  const handleSelectPreferredClip = async (
    sceneId: string,
    sceneAssetId: string
  ) => {
    setBusyId(sceneId);
    try {
      await selectPreferredClipApi(
        apiBaseUrl,
        projectId,
        sceneId,
        sceneAssetId
      );
      pushToast(
        "Preferred asset selected",
        "Updated active visual asset for this scene.",
        "success"
      );
      await Promise.all([onRefresh(), openInspectModal(sceneId)]);
    } catch (error) {
      pushToast(
        "Selection failed",
        error instanceof BackendRequestError ? error.message : "Request failed.",
        "error"
      );
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="space-y-6">
      {/* Header & Model Controls */}
      <Card glass>
        <CardHeader className="pb-3">
          <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
            <div>
              <CardTitle className="text-base flex items-center gap-2">
                <Layers className="h-4 w-4 text-cyan-400" aria-hidden="true" />
                <span>
                  Scene-by-Scene Production Manager · {spec.label}
                </span>
              </CardTitle>
              <CardDescription className="text-xs mt-1">
                Every scene maintains its own ID, narration, prompt versions,
                assets, duration, and human approval protection.
              </CardDescription>
            </div>

            <div className="flex flex-wrap items-center gap-2 shrink-0">
              {scenes.length === 0 && (
                <Button
                  type="button"
                  size="sm"
                  disabled={busyId === "plan" || !primaryScript}
                  onClick={() => void handlePlanScenes()}
                  className="whitespace-nowrap shrink-0"
                >
                  <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>
                    {busyId === "plan"
                      ? "Planning..."
                      : "Plan Scenes From Script"}
                  </span>
                </Button>
              )}

              {scenes.length > 0 && (
                <Button
                  type="button"
                  size="sm"
                  variant={scenesData?.plan_approved ? "outline" : "default"}
                  disabled={busyId === "approve-plan"}
                  onClick={() => void handleApprovePlan()}
                  className="whitespace-nowrap shrink-0"
                >
                  <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>
                    {scenesData?.plan_approved
                      ? "Scene Plan Approved"
                      : busyId === "approve-plan"
                        ? "Approving..."
                        : "Approve Scene Plan"}
                  </span>
                </Button>
              )}
            </div>
          </div>
        </CardHeader>

        <CardContent className="space-y-4">
          <dl className="grid grid-cols-2 gap-3 sm:grid-cols-5 text-xs font-mono tabular-nums">
            <div className="rounded border border-border bg-[#0A0E17] p-2.5">
              <dt className="text-slate-500">Total Scenes</dt>
              <dd className="text-base font-semibold text-slate-100 mt-0.5">
                {scenesData?.total_scenes ?? 0}
              </dd>
            </div>
            <div className="rounded border border-border bg-[#0A0E17] p-2.5">
              <dt className="text-slate-500">Completed</dt>
              <dd className="text-base font-semibold text-emerald-400 mt-0.5">
                {scenesData?.completed_scenes ?? 0}
              </dd>
            </div>
            <div className="rounded border border-border bg-[#0A0E17] p-2.5">
              <dt className="text-slate-500">Pending</dt>
              <dd className="text-base font-semibold text-slate-200 mt-0.5">
                {scenesData?.pending_scenes ?? 0}
              </dd>
            </div>
            <div className="rounded border border-border bg-[#0A0E17] p-2.5">
              <dt className="text-slate-500">Failed</dt>
              <dd className="text-base font-semibold text-red-400 mt-0.5">
                {scenesData?.failed_scenes ?? 0}
              </dd>
            </div>
            <div className="rounded border border-border bg-[#0A0E17] p-2.5">
              <dt className="text-slate-500">Plan Gate</dt>
              <dd
                className={`text-sm font-semibold mt-1 ${
                  scenesData?.plan_approved
                    ? "text-emerald-400"
                    : "text-amber-300"
                }`}
              >
                {scenesData?.plan_approved ? "Approved" : "Pending"}
              </dd>
            </div>
          </dl>

          {allowAiVisualGeneration ? (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 text-xs">
              <div className="space-y-1">
                <Label htmlFor="scene-mgr-img-model">
                  AI Image Model (Stills / Reference Keyframes)
                </Label>
                <Select
                  id="scene-mgr-img-model"
                  value={selectedImageModelId}
                  onChange={(e) => setSelectedImageModelId(e.target.value)}
                >
                  <option value="">Backend Default / Auto</option>
                  {visualModels
                    .filter((m) => m.category === "image_generation")
                    .map((m) => (
                      <option key={m.model_id} value={m.model_id}>
                        {m.display_name} ({m.cached ? "Cached" : "Remote"})
                      </option>
                    ))}
                </Select>
              </div>

              {allowAiVideoGeneration && (
                <div className="space-y-1">
                  <Label htmlFor="scene-mgr-vid-model">
                    AI Video Model (LTX-Video I2V)
                  </Label>
                  <Select
                    id="scene-mgr-vid-model"
                    value={selectedVideoModelId}
                    onChange={(e) => setSelectedVideoModelId(e.target.value)}
                  >
                    <option value="">Backend Default / Auto</option>
                    {visualModels
                      .filter(
                        (m) =>
                          m.category === "image_to_video" ||
                          m.category === "text_to_video"
                      )
                      .map((m) => (
                        <option key={m.model_id} value={m.model_id}>
                          {m.display_name} ({m.cached ? "Cached" : "Remote"})
                        </option>
                      ))}
                  </Select>
                </div>
              )}
            </div>
          ) : (
            <div className="rounded-md border border-emerald-500/30 bg-emerald-500/5 p-3 text-xs text-emerald-200 flex items-start gap-2">
              <Lock
                className="h-4 w-4 text-emerald-400 shrink-0 mt-0.5"
                aria-hidden="true"
              />
              <span>
                <strong>Stock Video Guardrail Active:</strong> AI Image and AI
                Video generation triggers are strictly disabled in this mode.
                Upload local clips/images per scene or use the planned Pexels /
                Pixabay integration once configured in backend.
              </span>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Scene Cards List */}
      {scenes.length === 0 ? (
        <Card glass>
          <CardContent className="py-12 text-center space-y-3">
            <Film
              className="h-8 w-8 text-slate-500 mx-auto"
              aria-hidden="true"
            />
            <p className="text-sm font-medium text-slate-200">
              No visual scenes planned yet
            </p>
            <p className="text-xs text-slate-400 max-w-md mx-auto">
              {primaryScript
                ? "Click 'Plan Scenes From Script' above to break the script into individual scene checkpoints."
                : "Generate a script first in Script Studio or via the Workflow Launcher before planning scenes."}
            </p>
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-4">
          {scenes.map((scene) => {
            const matchedAudio = audioBySectionId.get(scene.source_section_id);
            const isBusy = busyId === scene.scene_id;
            const statusTone =
              scene.generation_status === "completed"
                ? "nominal"
                : scene.generation_status === "failed"
                  ? "error"
                  : scene.generation_status === "running"
                    ? "loading"
                    : "neutral";

            return (
              <Card key={scene.scene_id} glass>
                <CardContent className="p-5 space-y-4">
                  {/* Scene Top Row */}
                  <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
                    <div className="space-y-1 min-w-0">
                      <div className="flex flex-wrap items-center gap-2.5 text-xs font-mono text-slate-400 tabular-nums">
                        <span className="text-cyan-300 font-semibold">
                          Scene {String(scene.scene_number).padStart(2, "0")}
                        </span>
                        <span aria-hidden="true">·</span>
                        <span>{deriveModeSceneLabel(spec.id, scene)}</span>
                        <span aria-hidden="true">·</span>
                        <span>
                          {scene.target_clip_duration_seconds}s clip /{" "}
                          {scene.estimated_duration_seconds}s narration
                        </span>
                        <span aria-hidden="true">·</span>
                        <span>v{scene.current_prompt_version}</span>
                        {scene.plan_approved && (
                          <>
                            <span aria-hidden="true">·</span>
                            <span className="text-emerald-400 font-medium inline-flex items-center gap-1">
                              <CheckCircle2
                                className="h-3 w-3"
                                aria-hidden="true"
                              />
                              <span>Approved</span>
                            </span>
                          </>
                        )}
                      </div>

                      <h4 className="text-sm font-semibold text-slate-100">
                        {scene.scene_title}
                      </h4>
                      <p className="text-xs text-slate-300 leading-relaxed line-clamp-2">
                        {scene.narration_text}
                      </p>
                    </div>

                    <div className="flex items-center gap-3 shrink-0">
                      <StatusIndicator
                        tone={statusTone}
                        label={scene.generation_status}
                      />
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        disabled={inspectLoading}
                        onClick={() => void openInspectModal(scene.scene_id)}
                        className="whitespace-nowrap shrink-0"
                      >
                        <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>Inspect & Compare</span>
                      </Button>
                    </div>
                  </div>

                  {/* Scene Visual Previews & Prompt Summary */}
                  <div className="grid grid-cols-1 gap-4 lg:grid-cols-12 border-t border-border pt-4">
                    {/* Reference Image Slot */}
                    <div className="lg:col-span-3 space-y-1.5">
                      <span className="text-[11px] font-medium text-slate-400 block">
                        Reference Still / Frame
                      </span>
                      {scene.active_reference_asset ? (
                        <div className="overflow-hidden rounded border border-border bg-[#070A11]">
                          {/* eslint-disable-next-line @next/next/no-img-element */}
                          <img
                            src={getSceneAssetFullUrl(
                              apiBaseUrl,
                              scene.active_reference_asset.download_url
                            )}
                            alt={`Scene ${scene.scene_number} reference`}
                            className="h-32 w-full object-cover"
                          />
                        </div>
                      ) : (
                        <div className="flex h-32 items-center justify-center rounded border border-dashed border-slate-700 bg-[#080B12] text-xs text-slate-500">
                          No reference image
                        </div>
                      )}
                    </div>

                    {/* Video Clip Slot */}
                    <div className="lg:col-span-4 space-y-1.5">
                      <span className="text-[11px] font-medium text-slate-400 block">
                        Generated / Selected Clip
                      </span>
                      {scene.active_video_asset ? (
                        <video
                          controls
                          muted
                          preload="metadata"
                          src={getSceneAssetFullUrl(
                            apiBaseUrl,
                            scene.active_video_asset.download_url
                          )}
                          className="h-32 w-full rounded border border-border bg-black object-cover"
                        />
                      ) : (
                        <div className="flex h-32 items-center justify-center rounded border border-dashed border-slate-700 bg-[#080B12] text-xs text-slate-500">
                          No video clip assigned
                        </div>
                      )}
                    </div>

                    {/* Metadata & Prompts */}
                    <div className="lg:col-span-5 space-y-2 text-xs">
                      <div>
                        <span className="text-slate-500">Visual Prompt</span>
                        <p className="text-slate-300 mt-0.5 line-clamp-2 font-mono text-[11px]">
                          {scene.image_prompt || scene.visual_description}
                        </p>
                      </div>

                      <div className="grid grid-cols-2 gap-2 text-[11px]">
                        <div>
                          <span className="text-slate-500">Camera / Motion</span>
                          <p className="text-slate-200 mt-0.5 truncate">
                            {scene.camera_movement || "Not set"}
                          </p>
                        </div>
                        <div>
                          <span className="text-slate-500">Selected Model</span>
                          <p className="font-mono text-cyan-300 mt-0.5 truncate">
                            {scene.selected_model_id ?? "Not assigned"}
                          </p>
                        </div>
                      </div>

                      {matchedAudio && (
                        <div className="pt-1">
                          <span className="text-[11px] text-slate-500 block mb-1">
                            Section Narration Audio (
                            {matchedAudio.duration_seconds.toFixed(1)}s)
                          </span>
                          <audio
                            controls
                            preload="none"
                            src={getSceneAssetFullUrl(
                              apiBaseUrl,
                              matchedAudio.download_url
                            )}
                            className="h-8 w-full"
                          />
                        </div>
                      )}
                    </div>
                  </div>

                  {scene.last_error && (
                    <div className="rounded border border-red-500/35 bg-red-500/10 p-2.5 text-xs text-red-200 flex items-start gap-2">
                      <AlertTriangle
                        className="h-4 w-4 text-red-400 shrink-0 mt-0.5"
                        aria-hidden="true"
                      />
                      <span>{scene.last_error}</span>
                    </div>
                  )}

                  {/* Per-Scene Actions */}
                  <div className="border-t border-border pt-3 flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        disabled={isBusy}
                        onClick={() => openEditModal(scene)}
                        className="whitespace-nowrap shrink-0"
                      >
                        <Edit3 className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>Edit Prompt & Motion</span>
                      </Button>

                      {allowAiVisualGeneration && (
                        <>
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            disabled={isBusy}
                            onClick={() =>
                              triggerProtectedSceneAction(scene, "prompt")
                            }
                            className="whitespace-nowrap shrink-0"
                          >
                            <RefreshCw
                              className="h-3.5 w-3.5"
                              aria-hidden="true"
                            />
                            <span>Regenerate Prompt</span>
                          </Button>

                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            disabled={isBusy}
                            onClick={() =>
                              triggerProtectedSceneAction(scene, "image")
                            }
                            className="whitespace-nowrap shrink-0"
                          >
                            <ImageIcon
                              className="h-3.5 w-3.5"
                              aria-hidden="true"
                            />
                            <span>Generate Scene Image</span>
                          </Button>
                        </>
                      )}

                      {allowAiVideoGeneration && (
                        <Button
                          type="button"
                          size="sm"
                          disabled={isBusy}
                          onClick={() =>
                            triggerProtectedSceneAction(scene, "i2v")
                          }
                          className="whitespace-nowrap shrink-0"
                        >
                          <Play className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>Animate LTX-Video</span>
                        </Button>
                      )}

                      {scene.generation_status === "failed" && (
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          disabled={isBusy}
                          onClick={() =>
                            triggerProtectedSceneAction(scene, "retry")
                          }
                          className="whitespace-nowrap shrink-0"
                        >
                          <RotateCcw
                            className="h-3.5 w-3.5"
                            aria-hidden="true"
                          />
                          <span>Retry Scene</span>
                        </Button>
                      )}
                    </div>

                    <label className="inline-flex items-center gap-1.5 rounded-md border border-border bg-[#0C101A] px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-slate-500 cursor-pointer whitespace-nowrap shrink-0">
                      <Upload className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>Upload Reference</span>
                      <input
                        type="file"
                        accept="image/*"
                        className="sr-only"
                        disabled={isBusy}
                        onChange={(e) => {
                          const file = e.target.files?.[0];
                          if (file) void handleUploadCustomAsset(scene, file);
                          e.target.value = "";
                        }}
                      />
                    </label>
                  </div>
                </CardContent>
              </Card>
            );
          })}
        </div>
      )}

      {/* Scene Edit Modal */}
      <Dialog
        open={editingScene !== null}
        onOpenChange={(open) => {
          if (!open) setEditingScene(null);
        }}
        title={
          editingScene
            ? `Edit Scene ${editingScene.scene_number}: ${editingScene.scene_title}`
            : "Edit Scene"
        }
        description="Update scene narration, image/video prompts, negative prompt, or camera movement."
        className="max-w-2xl"
        footer={
          <>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setEditingScene(null)}
            >
              Cancel
            </Button>
            <Button
              type="button"
              size="sm"
              disabled={busyId !== null}
              onClick={() => void handleSaveEdit()}
            >
              <Save className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Save Scene</span>
            </Button>
          </>
        }
      >
        <div className="space-y-3 text-xs max-h-[65vh] overflow-y-auto pr-1">
          <div className="space-y-1">
            <Label htmlFor="edit-sc-title">Scene Title</Label>
            <Input
              id="edit-sc-title"
              value={draftTitle}
              onChange={(e) => setDraftTitle(e.target.value)}
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="edit-sc-narration">Narration Text</Label>
            <Textarea
              id="edit-sc-narration"
              rows={2}
              value={draftNarration}
              onChange={(e) => setDraftNarration(e.target.value)}
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="edit-sc-img-prompt">Image Prompt</Label>
            <Textarea
              id="edit-sc-img-prompt"
              rows={3}
              value={draftImagePrompt}
              onChange={(e) => setDraftImagePrompt(e.target.value)}
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="edit-sc-vid-prompt">Video Motion Prompt</Label>
            <Textarea
              id="edit-sc-vid-prompt"
              rows={2}
              value={draftVideoPrompt}
              onChange={(e) => setDraftVideoPrompt(e.target.value)}
            />
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="space-y-1">
              <Label htmlFor="edit-sc-neg">Negative Prompt</Label>
              <Input
                id="edit-sc-neg"
                value={draftNegativePrompt}
                onChange={(e) => setDraftNegativePrompt(e.target.value)}
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="edit-sc-cam">Camera / Motion Preset</Label>
              <Select
                id="edit-sc-cam"
                value={draftCamera}
                onChange={(e) => setDraftCamera(e.target.value)}
              >
                <option value={draftCamera || "static"}>
                  {draftCamera || "static"}
                </option>
                {cameraPresets.map((preset) => (
                  <option key={preset} value={preset}>
                    {preset}
                  </option>
                ))}
              </Select>
            </div>
          </div>
        </div>
      </Dialog>

      {/* Scene Detail & Before/After Asset Comparison Modal */}
      <Dialog
        open={inspectSceneDetail !== null}
        onOpenChange={(open) => {
          if (!open) setInspectSceneDetail(null);
        }}
        title={
          inspectSceneDetail
            ? `Scene ${inspectSceneDetail.scene.scene_number} Inspection & Version History`
            : "Scene Inspection"
        }
        description="Compare generated reference stills, video clip revisions, and prompt history."
        className="max-w-3xl"
        footer={
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => setInspectSceneDetail(null)}
          >
            Close
          </Button>
        }
      >
        {inspectSceneDetail && (
          <div className="space-y-5 text-xs max-h-[70vh] overflow-y-auto pr-1">
            {/* Asset Version History (Reference Images + Video Clips) */}
            <div className="space-y-2">
              <h5 className="font-semibold text-slate-200">
                Reference Images ({inspectSceneDetail.reference_images.length})
              </h5>
              {inspectSceneDetail.reference_images.length === 0 ? (
                <p className="text-slate-400">No reference images saved.</p>
              ) : (
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  {inspectSceneDetail.reference_images.map((asset) => (
                    <div
                      key={asset.scene_asset_id}
                      className={`rounded border p-2.5 space-y-2 ${
                        asset.is_preferred
                          ? "border-cyan-400/60 bg-cyan-500/5"
                          : "border-border bg-[#0A0E17]"
                      }`}
                    >
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img
                        src={getSceneAssetFullUrl(
                          apiBaseUrl,
                          asset.download_url
                        )}
                        alt={asset.asset_role}
                        className="h-32 w-full rounded object-cover"
                      />
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-[11px] text-slate-300 truncate">
                          {asset.model_id ??
                            (asset.is_user_upload ? "User Upload" : "Reference")}
                        </span>
                        <Button
                          type="button"
                          variant={asset.is_preferred ? "default" : "outline"}
                          size="sm"
                          onClick={() =>
                            void handleSelectPreferredClip(
                              inspectSceneDetail.scene.scene_id,
                              asset.scene_asset_id
                            )
                          }
                        >
                          {asset.is_preferred ? "Active" : "Set Active"}
                        </Button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="space-y-2">
              <h5 className="font-semibold text-slate-200">
                Video Clips ({inspectSceneDetail.video_clips.length})
              </h5>
              {inspectSceneDetail.video_clips.length === 0 ? (
                <p className="text-slate-400">No video clips saved.</p>
              ) : (
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  {inspectSceneDetail.video_clips.map((clip) => (
                    <div
                      key={clip.scene_asset_id}
                      className={`rounded border p-2.5 space-y-2 ${
                        clip.is_preferred
                          ? "border-cyan-400/60 bg-cyan-500/5"
                          : "border-border bg-[#0A0E17]"
                      }`}
                    >
                      <video
                        controls
                        muted
                        src={getSceneAssetFullUrl(
                          apiBaseUrl,
                          clip.download_url
                        )}
                        className="h-32 w-full rounded bg-black object-cover"
                      />
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-[11px] text-slate-300 truncate">
                          {clip.model_id ?? clip.generation_mode ?? "Clip"} ·{" "}
                          {clip.width}x{clip.height}
                        </span>
                        <Button
                          type="button"
                          variant={clip.is_preferred ? "default" : "outline"}
                          size="sm"
                          onClick={() =>
                            void handleSelectPreferredClip(
                              inspectSceneDetail.scene.scene_id,
                              clip.scene_asset_id
                            )
                          }
                        >
                          {clip.is_preferred ? "Active" : "Set Active"}
                        </Button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* Prompt Version Comparison */}
            <div className="space-y-2 border-t border-border pt-3">
              <h5 className="font-semibold text-slate-200">
                Prompt Version History (
                {inspectSceneDetail.prompt_versions.length})
              </h5>
              {inspectSceneDetail.prompt_versions.map((ver) => (
                <div
                  key={ver.prompt_version_id}
                  className="rounded border border-border bg-[#0A0E17] p-3 space-y-1"
                >
                  <div className="flex items-center justify-between font-mono text-[11px] text-slate-400">
                    <span>
                      v{ver.version_number} · {ver.change_note}
                    </span>
                    <span>{formatTimestamp(ver.created_at)}</span>
                  </div>
                  <p className="text-slate-200 font-mono text-[11px]">
                    {ver.image_prompt}
                  </p>
                </div>
              ))}
            </div>
          </div>
        )}
      </Dialog>

      {/* Protected Approved Scene Regeneration Confirmation */}
      <Dialog
        open={confirmRegen !== null}
        onOpenChange={(open) => {
          if (!open) setConfirmRegen(null);
        }}
        title="Confirm Regeneration of Approved Scene"
        description="Already approved scenes are protected from automatic overwrite. Confirm that you explicitly want to regenerate this scene."
        footer={
          <>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setConfirmRegen(null)}
            >
              Keep Approved Asset
            </Button>
            <Button
              type="button"
              size="sm"
              onClick={() => {
                if (!confirmRegen) return;
                const { scene, action } = confirmRegen;
                setConfirmRegen(null);
                void executeSceneAction(scene, action);
              }}
            >
              Confirm Regenerate
            </Button>
          </>
        }
      >
        {confirmRegen && (
          <div className="rounded border border-amber-500/30 bg-amber-500/5 p-3 text-xs text-amber-200">
            Scene {confirmRegen.scene.scene_number}:{" "}
            <strong>{confirmRegen.scene.scene_title}</strong>
          </div>
        )}
      </Dialog>
    </div>
  );
}
