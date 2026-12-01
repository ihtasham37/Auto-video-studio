"use client";

import { useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  CheckCircle2,
  Clapperboard,
  Film,
  Image as ImageIcon,
  Layers,
  Lock,
  Mic,
  Play,
  Search,
  Sparkles,
  Upload,
  UserCheck,
  Video,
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
import { Select } from "@/components/ui/select";
import {
  BackendRequestError,
  generateAllVisualClipsApi,
  generateSceneI2VApi,
  updateVisualSceneApi,
  uploadSceneReferenceImageApi,
} from "@/lib/api-client";
import type { ProductionModeSpec } from "@/lib/production-modes";
import type {
  AudioAssetsListResponse,
  EditorWorkspace,
  ProjectDetailResponse,
  TTSModelsDiscoveryResponse,
  VisualModelCapabilities,
  VisualScenesListResponse,
} from "@/types/api";
import { ProductionMode, VisualGenerationMode } from "@/types/api";

interface ModeWorkspaceModulesProps {
  apiBaseUrl: string;
  projectId: string;
  spec: ProductionModeSpec;
  projectDetail: ProjectDetailResponse;
  scenesData: VisualScenesListResponse | null;
  visualModels: VisualModelCapabilities[];
  ttsModels: TTSModelsDiscoveryResponse | null;
  audioAssets: AudioAssetsListResponse | null;
  editorWorkspace: EditorWorkspace | null;
  onRefresh: () => Promise<void>;
  onNavigateTab: (tab: string) => void;
  pushToast: (title: string, message: string, tone?: "info" | "success" | "error") => void;
}

const CINEMATIC_MOTION_OPTIONS = [
  {
    value: "hero_ai_ltx_video",
    label: "Hero Scene (LTX-Video AI Motion)",
    isAi: true,
  },
  {
    value: "ken_burns_zoom",
    label: "Normal Narration · Ken Burns Zoom (FFmpeg)",
    isAi: false,
  },
  {
    value: "slow_zoom_in",
    label: "Character Close-up · Slow Zoom-In (FFmpeg)",
    isAi: false,
  },
  {
    value: "slow_zoom_out",
    label: "Establishing Shot · Slow Zoom-Out (FFmpeg)",
    isAi: false,
  },
  {
    value: "pan_left_right",
    label: "Landscape Scene · Smooth Horizontal Pan (FFmpeg)",
    isAi: false,
  },
  {
    value: "pan_up_down",
    label: "Landscape Scene · Vertical Tilt/Pan (FFmpeg)",
    isAi: false,
  },
];

function fullAssetUrl(apiBaseUrl: string, path: string): string {
  if (path.startsWith("http://") || path.startsWith("https://")) return path;
  const clean = apiBaseUrl.replace(/\/+$/, "");
  return `${clean}${path.startsWith("/") ? "" : "/"}${path}`;
}

function PlannedContractBox({
  title,
  method,
  endpoint,
  detail,
}: {
  title: string;
  method: string;
  endpoint: string;
  detail: string;
}) {
  return (
    <div className="rounded-lg border border-dashed border-amber-400/40 bg-amber-500/5 p-3.5 space-y-1.5 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-semibold text-amber-300">{title}</span>
        <span className="font-mono text-[11px] text-slate-400">
          Not Yet Supported · Execution Disabled
        </span>
      </div>
      <p className="text-slate-300 leading-relaxed">{detail}</p>
      <p className="font-mono text-[11px] text-cyan-300 break-all">
        {method} {endpoint}
      </p>
    </div>
  );
}

export function ModeWorkspaceModules({
  apiBaseUrl,
  projectId,
  spec,
  projectDetail,
  scenesData,
  visualModels,
  ttsModels,
  audioAssets,
  editorWorkspace,
  onRefresh,
  onNavigateTab,
  pushToast,
}: ModeWorkspaceModulesProps) {
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [stockSearchQuery, setStockSearchQuery] = useState("");
  const [stockProviderFilter, setStockProviderFilter] = useState("both");

  const scenes = scenesData?.scenes ?? [];

  const handleBatchI2V = async () => {
    setBusyKey("batch-i2v");
    try {
      await generateAllVisualClipsApi(apiBaseUrl, projectId, {
        generation_mode: VisualGenerationMode.IMAGE_TO_VIDEO,
        execution_mode: "sequential",
        allow_fallback: true,
        allow_mode_fallback: false,
      });
      pushToast(
        "LTX-Video batch started",
        "Queued sequential Image-to-Video generation across project scenes.",
        "success"
      );
      await onRefresh();
    } catch (error) {
      pushToast(
        "Batch I2V failed",
        error instanceof BackendRequestError ? error.message : "Request failed.",
        "error"
      );
    } finally {
      setBusyKey(null);
    }
  };

  const handleUpdateSceneMotion = async (
    sceneId: string,
    cameraPreset: string,
    generationMode?: VisualGenerationMode
  ) => {
    setBusyKey(sceneId);
    try {
      await updateVisualSceneApi(apiBaseUrl, projectId, sceneId, {
        camera_movement: cameraPreset,
        generation_mode: generationMode,
        change_note: `Updated motion/source preset in ${spec.label} Mode Studio`,
      });
      pushToast(
        "Scene role updated",
        `Saved preset "${cameraPreset}" to backend scene configuration.`,
        "success"
      );
      await onRefresh();
    } catch (error) {
      pushToast(
        "Update failed",
        error instanceof BackendRequestError ? error.message : "Request failed.",
        "error"
      );
    } finally {
      setBusyKey(null);
    }
  };

  const handleHeroOnlyI2V = async () => {
    const heroScenes = scenes.filter(
      (s) =>
        s.camera_movement.toLowerCase().includes("hero") ||
        s.generation_mode === "image_to_video"
    );
    if (heroScenes.length === 0) {
      pushToast(
        "No Hero scenes selected",
        "Classify at least one scene as 'Hero Scene (LTX-Video AI Motion)' first.",
        "info"
      );
      return;
    }
    setBusyKey("hero-i2v");
    try {
      for (const scene of heroScenes) {
        await generateSceneI2VApi(apiBaseUrl, projectId, scene.scene_id, {
          video_prompt: scene.video_prompt,
          negative_prompt: scene.negative_prompt,
          reference_asset_id: scene.active_reference_asset_id ?? undefined,
          camera_movement: scene.camera_movement,
        });
      }
      pushToast(
        "Hero LTX-Video queued",
        `Queued LTX-Video animation strictly for ${heroScenes.length} Hero scene(s).`,
        "success"
      );
      await onRefresh();
    } catch (error) {
      pushToast(
        "Hero animation failed",
        error instanceof BackendRequestError ? error.message : "Request failed.",
        "error"
      );
    } finally {
      setBusyKey(null);
    }
  };

  // =========================================================================
  // MODE 1: AI VIDEO WORKSPACE
  // =========================================================================
  if (spec.id === ProductionMode.AI_VIDEO) {
    const i2vReadyScenes = scenes.filter((s) =>
      Boolean(s.active_reference_asset_id)
    ).length;
    const videoClipsCount = scenes.filter((s) =>
      Boolean(s.active_video_asset_id)
    ).length;

    return (
      <div className="space-y-6">
        {/* Guardrail + Character Bible / IP-Adapter Conditioning */}
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          <Card glass>
            <CardHeader>
              <CardTitle className="text-base flex items-center gap-2">
                <UserCheck
                  className="h-4 w-4 text-indigo-300"
                  aria-hidden="true"
                />
                <span>Character Bible & Reference Gallery</span>
              </CardTitle>
              <CardDescription className="text-xs">
                Maintains recurring cast identity across all scene images via
                character reference portraits and IP-Adapter conditioning.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <PlannedContractBox
                title="Character Bible & Portrait Generator"
                method="POST"
                endpoint={`/api/v1/projects/${projectId}/characters/bible`}
                detail="Character extraction, portrait synthesis, and IP-Adapter face conditioning are not yet implemented in the FastAPI backend. Use Scene Manager -> Upload Reference to supply custom character portrait keyframes per scene."
              />

              <div className="rounded-md border border-indigo-500/25 bg-indigo-500/5 p-3 text-xs text-slate-300 space-y-1">
                <p className="font-semibold text-indigo-200">
                  IP-Adapter Conditioning Specification
                </p>
                <p>
                  Target Conditioning: Reference Portrait Weight 0.65 · Scene
                  Keyframes ({i2vReadyScenes}/{scenes.length} ready) · Stock
                  Footage Strictly Disabled.
                </p>
              </div>
            </CardContent>
          </Card>

          <Card glass>
            <CardHeader>
              <CardTitle className="text-base flex items-center gap-2">
                <Video className="h-4 w-4 text-cyan-300" aria-hidden="true" />
                <span>LTX-Video I2V & Optional MuseTalk Lip-Sync</span>
              </CardTitle>
              <CardDescription className="text-xs">
                Converts approved scene stills into moving video clips and tracks
                optional spoken-character lip-sync.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-[#0A0E17] p-3.5 text-xs">
                <div>
                  <p className="font-semibold text-slate-100">
                    LTX-Video Batch Image-to-Video
                  </p>
                  <p className="text-slate-400 font-mono tabular-nums mt-0.5">
                    {i2vReadyScenes} scene images ready · {videoClipsCount}{" "}
                    animated clips produced
                  </p>
                </div>
                <Button
                  type="button"
                  size="sm"
                  disabled={busyKey === "batch-i2v" || scenes.length === 0}
                  onClick={() => void handleBatchI2V()}
                  className="whitespace-nowrap shrink-0"
                >
                  <Play className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>
                    {busyKey === "batch-i2v"
                      ? "Starting..."
                      : "Run LTX-Video I2V"}
                  </span>
                </Button>
              </div>

              <PlannedContractBox
                title="Optional MuseTalk Lip-Sync Module"
                method="POST"
                endpoint={`/api/v1/projects/${projectId}/visual/scenes/{scene_id}/lipsync`}
                detail="MuseTalk audio-driven facial lip synchronization is not yet exposed by the backend worker. Scenes render cleanly without lip-sync until installed."
              />
            </CardContent>
          </Card>
        </div>

        {/* AI Scene Image Gallery & Voice / Sync Status */}
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          <Card glass>
            <CardHeader>
              <div className="flex items-center justify-between gap-2">
                <CardTitle className="text-base flex items-center gap-2">
                  <ImageIcon
                    className="h-4 w-4 text-indigo-300"
                    aria-hidden="true"
                  />
                  <span>AI Scene Image & Clip Gallery</span>
                </CardTitle>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => onNavigateTab("scenes")}
                  className="whitespace-nowrap shrink-0"
                >
                  Open Scene Manager
                </Button>
              </div>
            </CardHeader>
            <CardContent>
              {scenes.length === 0 ? (
                <p className="text-xs text-slate-400 py-6 text-center">
                  Plan scenes in Scene Manager to view AI scene keyframes here.
                </p>
              ) : (
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                  {scenes.map((scene) => (
                    <div
                      key={scene.scene_id}
                      className="rounded border border-border bg-[#0A0E17] p-2 space-y-1.5 text-xs"
                    >
                      {scene.active_reference_asset ? (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img
                          src={fullAssetUrl(
                            apiBaseUrl,
                            scene.active_reference_asset.download_url
                          )}
                          alt={scene.scene_title}
                          className="h-24 w-full rounded object-cover"
                        />
                      ) : (
                        <div className="flex h-24 items-center justify-center rounded bg-[#070A11] text-[11px] text-slate-500">
                          No image
                        </div>
                      )}
                      <div className="font-mono text-[11px] text-slate-200 truncate">
                        S{scene.scene_number}: {scene.scene_title}
                      </div>
                      <div className="text-[10px] text-slate-400">
                        {scene.active_video_asset ? "I2V Ready" : "Still Only"}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>

          <Card glass>
            <CardHeader>
              <div className="flex items-center justify-between gap-2">
                <CardTitle className="text-base flex items-center gap-2">
                  <Mic className="h-4 w-4 text-cyan-300" aria-hidden="true" />
                  <span>Voice Narration & Timeline Sync</span>
                </CardTitle>
                <Link href={`/projects/${encodeURIComponent(projectId)}/voice`}>
                  <Button variant="outline" size="sm">
                    Open Voice Studio
                  </Button>
                </Link>
              </div>
            </CardHeader>
            <CardContent className="space-y-3 text-xs">
              <div className="rounded border border-border bg-[#0A0E17] p-3 space-y-1">
                <div className="font-semibold text-slate-200">
                  Registered Backend TTS Engines
                </div>
                <p className="text-slate-400">
                  Active:{" "}
                  {ttsModels?.models.map((m) => m.display_name).join(", ") ||
                    "Check Voice Studio"}
                </p>
                <p className="text-amber-300/90 mt-1">
                  Note: Kokoro (EN) and Edge-TTS (UR) are planned in the master
                  spec; current backend executes XTTS-v2 / Bark models.
                </p>
              </div>

              <div className="rounded border border-border bg-[#0A0E17] p-3 flex items-center justify-between">
                <span className="text-slate-300">
                  Generated Audio Assets:{" "}
                  <strong className="font-mono text-slate-100">
                    {audioAssets?.assets.length ?? 0}
                  </strong>
                </span>
                <span className="text-slate-400 font-mono">
                  Sync Items:{" "}
                  {editorWorkspace?.timeline?.narration_sync_report.length ?? 0}
                </span>
              </div>
            </CardContent>
          </Card>
        </div>
      </div>
    );
  }

  // =========================================================================
  // MODE 2: AI CINEMATIC WORKSPACE
  // =========================================================================
  if (spec.id === ProductionMode.AI_CINEMATIC) {
    const heroCount = scenes.filter((s) =>
      s.camera_movement.toLowerCase().includes("hero")
    ).length;

    return (
      <div className="space-y-6">
        {/* Visual Style Guide & Honest Motion Disclosure */}
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          <Card glass>
            <CardHeader>
              <CardTitle className="text-base flex items-center gap-2">
                <Sparkles
                  className="h-4 w-4 text-cyan-300"
                  aria-hidden="true"
                />
                <span>Visual Style Guide & Character Consistency</span>
              </CardTitle>
              <CardDescription className="text-xs">
                Locks project visual style ({projectDetail.project.video_style}
                ), aspect ratio ({projectDetail.project.aspect_ratio}), and
                zero-stock AI image discipline.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3 text-xs">
              <dl className="grid grid-cols-2 gap-3 rounded border border-border bg-[#0A0E17] p-3">
                <div>
                  <dt className="text-slate-500">Visual Style</dt>
                  <dd className="text-slate-100 font-medium mt-0.5">
                    {projectDetail.project.video_style}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">Motion Style</dt>
                  <dd className="text-slate-100 font-medium capitalize mt-0.5">
                    {projectDetail.project.motion_style}
                  </dd>
                </div>
              </dl>

              <PlannedContractBox
                title="Automated Style Guide & Character Consistency Extractor"
                method="POST"
                endpoint={`/api/v1/projects/${projectId}/style-guide`}
                detail="Automated style-bible JSON extraction is planned. Scene prompts currently inherit project video_style cleanly during Scene Planning."
              />
            </CardContent>
          </Card>

          <Card glass>
            <CardHeader>
              <CardTitle className="text-base flex items-center gap-2">
                <Clapperboard
                  className="h-4 w-4 text-cyan-300"
                  aria-hidden="true"
                />
                <span>Hero AI Animation vs FFmpeg Camera Movement</span>
              </CardTitle>
              <CardDescription className="text-xs">
                Strictly separates GPU LTX-Video Hero clips from deterministic
                FFmpeg Ken Burns / pan / zoom motion.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3 text-xs">
              <div className="rounded-md border border-cyan-400/35 bg-cyan-500/5 p-3 text-cyan-100">
                <strong>Honesty Guardrail:</strong> FFmpeg Ken Burns zoom, slow
                zoom-in/out, and pan movements are deterministic FFmpeg camera
                filters — they are never labeled as AI-generated video.
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3 rounded border border-border bg-[#0A0E17] p-3">
                <div>
                  <p className="font-semibold text-slate-100">
                    Hero Scene Selective LTX-Video
                  </p>
                  <p className="text-slate-400 font-mono tabular-nums mt-0.5">
                    {heroCount} Hero scene(s) selected ·{" "}
                    {Math.max(0, scenes.length - heroCount)} FFmpeg motion
                    scene(s)
                  </p>
                </div>
                <Button
                  type="button"
                  size="sm"
                  disabled={busyKey === "hero-i2v" || heroCount === 0}
                  onClick={() => void handleHeroOnlyI2V()}
                  className="whitespace-nowrap shrink-0"
                >
                  <Play className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>
                    {busyKey === "hero-i2v"
                      ? "Queueing..."
                      : "Animate Hero Scenes Only"}
                  </span>
                </Button>
              </div>
            </CardContent>
          </Card>
        </div>

        {/* Scene Motion Classification Matrix */}
        <Card glass>
          <CardHeader>
            <CardTitle className="text-base">
              Scene Motion Classification & Camera Assignment
            </CardTitle>
            <CardDescription className="text-xs">
              Assign each scene either Hero AI Motion (LTX-Video) or an FFmpeg
              cinematic camera preset. Changes persist immediately to each
              scene record.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <PlannedContractBox
              title="Dedicated FFmpeg zoompan Preset Batch Endpoint"
              method="POST"
              endpoint={`/api/v1/projects/${projectId}/editor/apply-camera-motion`}
              detail="Per-scene camera_movement selections save to VisualScene now; dedicated automated FFmpeg zoompan batch preset endpoint is planned for Phase 13."
            />

            {scenes.length === 0 ? (
              <p className="text-xs text-slate-400 py-6 text-center">
                No scenes planned yet. Open Scene Manager to generate scenes from
                your script.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-border text-slate-400">
                      <th className="py-2 pr-3 font-medium">Scene</th>
                      <th className="py-2 pr-3 font-medium">Motion Engine</th>
                      <th className="py-2 pr-3 font-medium">
                        Assigned Classification / Preset
                      </th>
                      <th className="py-2 font-medium text-right">Asset</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {scenes.map((scene) => {
                      const isHero = scene.camera_movement
                        .toLowerCase()
                        .includes("hero");
                      return (
                        <tr key={scene.scene_id}>
                          <td className="py-2.5 pr-3">
                            <div className="font-medium text-slate-100">
                              S{scene.scene_number}: {scene.scene_title}
                            </div>
                            <div className="text-[11px] text-slate-500 truncate max-w-xs">
                              {scene.narration_text}
                            </div>
                          </td>
                          <td className="py-2.5 pr-3 font-mono text-[11px] whitespace-nowrap">
                            {isHero ? (
                              <span className="text-indigo-300">
                                LTX-Video AI
                              </span>
                            ) : (
                              <span className="text-cyan-300">
                                FFmpeg Camera Motion
                              </span>
                            )}
                          </td>
                          <td className="py-2.5 pr-3 min-w-[260px]">
                            <Select
                              value={scene.camera_movement || "ken_burns_zoom"}
                              disabled={busyKey === scene.scene_id}
                              onChange={(e) => {
                                const val = e.target.value;
                                const opt = CINEMATIC_MOTION_OPTIONS.find(
                                  (o) => o.value === val
                                );
                                void handleUpdateSceneMotion(
                                  scene.scene_id,
                                  val,
                                  opt?.isAi
                                    ? VisualGenerationMode.IMAGE_TO_VIDEO
                                    : VisualGenerationMode.REFERENCE_IMAGE_ONLY
                                );
                              }}
                            >
                              {!CINEMATIC_MOTION_OPTIONS.some(
                                (o) => o.value === scene.camera_movement
                              ) &&
                                scene.camera_movement && (
                                  <option value={scene.camera_movement}>
                                    {scene.camera_movement}
                                  </option>
                                )}
                              {CINEMATIC_MOTION_OPTIONS.map((opt) => (
                                <option key={opt.value} value={opt.value}>
                                  {opt.label}
                                </option>
                              ))}
                            </Select>
                          </td>
                          <td className="py-2.5 text-right font-mono text-[11px] text-slate-300 whitespace-nowrap">
                            {scene.active_video_asset
                              ? "Clip Ready"
                              : scene.active_reference_asset
                                ? "AI Keyframe"
                                : "Pending"}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </CardContent>
        </Card>
      </div>
    );
  }

  // =========================================================================
  // MODE 3: STOCK VIDEO WORKSPACE
  // =========================================================================
  if (spec.id === ProductionMode.STOCK_VIDEO) {
    return (
      <div className="space-y-6">
        <div className="rounded-lg border border-emerald-500/35 bg-emerald-500/10 p-4 text-xs text-emerald-100 flex items-start gap-2.5">
          <Lock
            className="h-4 w-4 text-emerald-400 shrink-0 mt-0.5"
            aria-hidden="true"
          />
          <div>
            <p className="font-semibold">
              Stock Video Mode Active — AI Visual Models Strictly Disabled
            </p>
            <p className="text-emerald-200/80 mt-0.5">
              SDXL, FLUX, IP-Adapter, and LTX-Video are locked out of this
              workspace. Documentary visuals rely strictly on real-world stock
              footage and user-uploaded media.
            </p>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          {/* Pexels & Pixabay Stock Search Contract */}
          <Card glass>
            <CardHeader>
              <CardTitle className="text-base flex items-center gap-2">
                <Search
                  className="h-4 w-4 text-emerald-300"
                  aria-hidden="true"
                />
                <span>Pexels & Pixabay Footage Search</span>
              </CardTitle>
              <CardDescription className="text-xs">
                Search real-world stock videos filtered by orientation (
                {projectDetail.project.aspect_ratio}) and scene keywords.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="flex flex-col gap-2 sm:flex-row">
                <Input
                  value={stockSearchQuery}
                  onChange={(e) => setStockSearchQuery(e.target.value)}
                  placeholder="Enter stock search keywords..."
                />
                <Select
                  value={stockProviderFilter}
                  onChange={(e) => setStockProviderFilter(e.target.value)}
                  className="sm:w-36"
                >
                  <option value="both">Pexels + Pixabay</option>
                  <option value="pexels">Pexels Only</option>
                  <option value="pixabay">Pixabay Only</option>
                </Select>
                <Button
                  type="button"
                  disabled
                  title="Stock API proxy not yet implemented in backend"
                  className="whitespace-nowrap shrink-0"
                >
                  Search Stock
                </Button>
              </div>

              <PlannedContractBox
                title="Pexels & Pixabay Stock Proxy + Downloader"
                method="GET"
                endpoint={`/api/v1/projects/${projectId}/stock/search?query=...&provider=${stockProviderFilter}`}
                detail="Pexels and Pixabay API credentials and proxy endpoints are not yet implemented in the FastAPI backend. No mock stock results are fabricated. Use manual clip/frame upload below or Video Editor Media Library."
              />
            </CardContent>
          </Card>

          {/* Working Manual Footage Upload & Scene Keywords */}
          <Card glass>
            <CardHeader>
              <CardTitle className="text-base flex items-center gap-2">
                <Film
                  className="h-4 w-4 text-emerald-300"
                  aria-hidden="true"
                />
                <span>Per-Scene Keywords & Manual Clip / Frame Assignment</span>
              </CardTitle>
              <CardDescription className="text-xs">
                Upload licensed footage or reference frames directly to each
                planned scene right now.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              {scenes.length === 0 ? (
                <p className="text-xs text-slate-400 py-4 text-center">
                  Plan scenes in Scene Manager to attach footage per scene.
                </p>
              ) : (
                <div className="space-y-2.5 max-h-80 overflow-y-auto pr-1">
                  {scenes.map((scene) => (
                    <div
                      key={scene.scene_id}
                      className="rounded border border-border bg-[#0A0E17] p-3 flex items-center justify-between gap-3 text-xs"
                    >
                      <div className="min-w-0">
                        <p className="font-semibold text-slate-100 truncate">
                          S{scene.scene_number}: {scene.scene_title}
                        </p>
                        <p className="text-[11px] text-slate-400 truncate mt-0.5">
                          Keywords:{" "}
                          {scene.visual_description ||
                            scene.narration_text.slice(0, 70)}
                        </p>
                      </div>

                      <label className="inline-flex items-center gap-1.5 rounded border border-border bg-[#0E131F] px-2.5 py-1.5 text-xs font-medium text-emerald-300 hover:border-emerald-400/50 cursor-pointer whitespace-nowrap shrink-0">
                        <Upload className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>Upload</span>
                        <input
                          type="file"
                          accept="image/*,video/*"
                          className="sr-only"
                          onChange={async (e) => {
                            const file = e.target.files?.[0];
                            if (!file) return;
                            try {
                              await uploadSceneReferenceImageApi(
                                apiBaseUrl,
                                projectId,
                                scene.scene_id,
                                file
                              );
                              pushToast(
                                "Media uploaded",
                                `Attached ${file.name} to Scene ${scene.scene_number}.`,
                                "success"
                              );
                              await onRefresh();
                            } catch (err) {
                              pushToast(
                                "Upload failed",
                                err instanceof BackendRequestError
                                  ? err.message
                                  : "Upload failed.",
                                "error"
                              );
                            }
                            e.target.value = "";
                          }}
                        />
                      </label>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    );
  }

  // =========================================================================
  // MODE 4: HYBRID AI + STOCK WORKSPACE
  // =========================================================================
  const aiScenes = scenes.filter(
    (s) => !s.camera_movement.toLowerCase().includes("stock")
  );
  const stockScenes = scenes.filter((s) =>
    s.camera_movement.toLowerCase().includes("stock")
  );

  return (
    <div className="space-y-6">
      <div className="rounded-lg border border-amber-400/35 bg-amber-500/10 p-4 text-xs text-amber-100 flex items-start gap-2.5">
        <AlertTriangle
          className="h-4 w-4 text-amber-300 shrink-0 mt-0.5"
          aria-hidden="true"
        />
        <div>
          <p className="font-semibold">
            Hybrid Mode Isolation Rules Active
          </p>
          <p className="text-amber-200/80 mt-0.5">
            AI Character scenes and Stock B-roll scenes use separate pipelines.
            A failed AI character scene is never silently replaced with stock
            footage.
          </p>
        </div>
      </div>

      {/* Scene Source Router Matrix */}
      <Card glass>
        <CardHeader>
          <CardTitle className="text-base flex items-center gap-2">
            <Layers className="h-4 w-4 text-amber-300" aria-hidden="true" />
            <span>
              Hybrid Scene Classifier (AI Character vs Stock B-Roll)
            </span>
          </CardTitle>
          <CardDescription className="text-xs">
            Classify each scene into AI Character Still, AI Animated Character
            (LTX-Video), or Stock B-Roll Cutaway.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <PlannedContractBox
            title="Automated Hybrid Source Classifier + Character Bible"
            method="POST"
            endpoint={`/api/v1/projects/${projectId}/visual/scenes/classify-source`}
            detail="Automated AI-vs-Stock routing and Character Bible portrait conditioning are planned. You can manually tag each scene below and generate AI character visuals or upload B-roll right now."
          />

          {scenes.length === 0 ? (
            <p className="text-xs text-slate-400 py-6 text-center">
              Plan scenes in Scene Manager to classify AI Character vs Stock
              B-roll tracks.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-border text-slate-400">
                    <th className="py-2 pr-3 font-medium">Scene</th>
                    <th className="py-2 pr-3 font-medium">Track</th>
                    <th className="py-2 font-medium">Source Classification</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {scenes.map((scene) => {
                    const isStock = scene.camera_movement
                      .toLowerCase()
                      .includes("stock");
                    const isAiAnimated =
                      !isStock && scene.generation_mode === "image_to_video";
                    const currentChoice = isStock
                      ? "stock_broll"
                      : isAiAnimated
                        ? "ai_animated_character"
                        : "ai_character";

                    return (
                      <tr key={scene.scene_id}>
                        <td className="py-2.5 pr-3">
                          <span className="font-medium text-slate-100">
                            S{scene.scene_number}: {scene.scene_title}
                          </span>
                        </td>
                        <td className="py-2.5 pr-3 font-mono text-[11px] whitespace-nowrap">
                          {isStock ? (
                            <span className="text-emerald-300">
                              Stock B-Roll
                            </span>
                          ) : (
                            <span className="text-indigo-300">
                              AI Character
                            </span>
                          )}
                        </td>
                        <td className="py-2.5 min-w-[240px]">
                          <Select
                            value={currentChoice}
                            disabled={busyKey === scene.scene_id}
                            onChange={(e) => {
                              const next = e.target.value;
                              if (next === "stock_broll") {
                                void handleUpdateSceneMotion(
                                  scene.scene_id,
                                  "stock_broll",
                                  VisualGenerationMode.REFERENCE_IMAGE_ONLY
                                );
                              } else if (next === "ai_animated_character") {
                                void handleUpdateSceneMotion(
                                  scene.scene_id,
                                  "ai_character_hero",
                                  VisualGenerationMode.IMAGE_TO_VIDEO
                                );
                              } else {
                                void handleUpdateSceneMotion(
                                  scene.scene_id,
                                  "ai_character_still",
                                  VisualGenerationMode.REFERENCE_IMAGE_ONLY
                                );
                              }
                            }}
                          >
                            <option value="ai_character">
                              AI Character Scene (Still)
                            </option>
                            <option value="ai_animated_character">
                              AI Animated Character (LTX-Video)
                            </option>
                            <option value="stock_broll">
                              Stock B-Roll Scene (Pexels / Pixabay / Upload)
                            </option>
                          </Select>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Dual Galleries */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card glass>
          <CardHeader>
            <CardTitle className="text-base">
              AI Character Scenes ({aiScenes.length})
            </CardTitle>
            <CardDescription className="text-xs">
              Scenes assigned to AI generation & character continuity.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 text-xs">
            {aiScenes.length === 0 ? (
              <p className="text-slate-400">No scenes assigned to AI track.</p>
            ) : (
              aiScenes.map((s) => (
                <div
                  key={s.scene_id}
                  className="rounded border border-border bg-[#0A0E17] p-2.5 flex items-center justify-between gap-2"
                >
                  <span className="text-slate-200 truncate">
                    S{s.scene_number}: {s.scene_title}
                  </span>
                  <span className="font-mono text-[11px] text-indigo-300 shrink-0">
                    {s.active_video_asset
                      ? "AI Video"
                      : s.active_reference_asset
                        ? "AI Image"
                        : "Pending"}
                  </span>
                </div>
              ))
            )}
          </CardContent>
        </Card>

        <Card glass>
          <CardHeader>
            <CardTitle className="text-base">
              Stock B-Roll Scenes ({stockScenes.length})
            </CardTitle>
            <CardDescription className="text-xs">
              Real-world cutaway scenes (Pexels/Pixabay search planned; manual
              upload active).
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 text-xs">
            {stockScenes.length === 0 ? (
              <p className="text-slate-400">
                No scenes routed to Stock B-Roll yet. Use the classifier above
                to route environment cutaways to stock footage.
              </p>
            ) : (
              stockScenes.map((s) => (
                <div
                  key={s.scene_id}
                  className="rounded border border-border bg-[#0A0E17] p-2.5 flex items-center justify-between gap-2"
                >
                  <span className="text-slate-200 truncate">
                    S{s.scene_number}: {s.scene_title}
                  </span>
                  <span className="inline-flex items-center gap-1 font-mono text-[11px] text-emerald-300 shrink-0">
                    <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                    <span>B-Roll Track</span>
                  </span>
                </div>
              ))
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
