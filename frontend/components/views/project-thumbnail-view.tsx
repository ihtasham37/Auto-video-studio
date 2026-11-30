"use client";

import { ChangeEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Clapperboard,
  Copy,
  Download,
  Film,
  Image as ImageIcon,
  Layers,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
  Sparkles,
  Trash2,
  Type,
  Upload,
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
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { StatusIndicator } from "@/components/common/status-indicator";
import { useStudio } from "@/components/layout/studio-shell";
import {
  analyzeVideoThumbnailsApi,
  approveThumbnailApi,
  BackendRequestError,
  deleteThumbnailApi,
  duplicateThumbnailApi,
  exportThumbnailApi,
  fetchThumbnailWorkspaceApi,
  generateThumbnailsApi,
  restoreThumbnailVersionApi,
  updateThumbnailApi,
  uploadThumbnailImageApi,
  validateHttpUrl,
} from "@/lib/api-client";
import { formatBytes, formatTimestamp } from "@/lib/formatters";
import type {
  ThumbnailCompositionSpec,
  ThumbnailDesign,
  ThumbnailTextLayer,
  ThumbnailWorkspace,
  VideoAnalysisReport,
} from "@/types/api";

interface ProjectThumbnailViewProps {
  projectId: string;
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

export function ProjectThumbnailView({ projectId }: ProjectThumbnailViewProps) {
  const { apiBaseUrl, backend, refreshProjects, pushToast } = useStudio();

  const [workspace, setWorkspace] = useState<ThumbnailWorkspace | null>(null);
  const [analysis, setAnalysis] = useState<VideoAnalysisReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  const [selectedId, setSelectedId] = useState<string>("");
  const [draftSpec, setDraftSpec] = useState<ThumbnailCompositionSpec | null>(null);
  const [draftTitle, setDraftTitle] = useState<string>("");
  const [changeNote, setChangeNote] = useState<string>("Adjust thumbnail layers");
  const [activeLayerTab, setActiveLayerTab] = useState<"text" | "background" | "logo" | "versions">(
    "text"
  );

  // Generation controls
  const [genStyle, setGenStyle] = useState<string>("professional_documentary");
  const [genAspect, setGenAspect] = useState<"16:9" | "9:16">("16:9");
  const [genCount, setGenCount] = useState<number>(3);
  const [genFormat, setGenFormat] = useState<"png" | "jpg">("png");
  const [genPrompt, setGenPrompt] = useState<string>("");
  const [genHeadline, setGenHeadline] = useState<string>("");
  const [genSubtitle, setGenSubtitle] = useState<string>("");
  const [genBgAssetId, setGenBgAssetId] = useState<string>("");

  // Action busy flags
  const [analyzing, setAnalyzing] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [savingLayers, setSavingLayers] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [approvingId, setApprovingId] = useState<string | null>(null);
  const [duplicatingId, setDuplicatingId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [restoringVersion, setRestoringVersion] = useState<number | null>(null);
  const [uploadingImage, setUploadingImage] = useState(false);

  const bgUploadInputRef = useRef<HTMLInputElement | null>(null);
  const logoUploadInputRef = useRef<HTMLInputElement | null>(null);

  const loadWorkspace = useCallback(
    async (preferThumbnailId?: string) => {
      if (!backend.reachable) {
        setLoading(false);
        return;
      }
      setLoading(true);
      setErrorBanner(null);
      try {
        const resp = await fetchThumbnailWorkspaceApi(apiBaseUrl, projectId);
        const ws = resp.data;
        setWorkspace(ws);
        if (ws.latest_analysis) {
          setAnalysis(ws.latest_analysis);
        }
        if (ws.latest_render_aspect_ratio === "9:16") {
          setGenAspect("9:16");
        }
        if (ws.designs.length > 0) {
          const targetId =
            preferThumbnailId && ws.designs.some((d) => d.thumbnail_id === preferThumbnailId)
              ? preferThumbnailId
              : ws.approved_thumbnail_id &&
                  ws.designs.some((d) => d.thumbnail_id === ws.approved_thumbnail_id)
                ? ws.approved_thumbnail_id
                : ws.designs[0].thumbnail_id;
          setSelectedId((prev) =>
            prev && ws.designs.some((d) => d.thumbnail_id === prev) && !preferThumbnailId
              ? prev
              : targetId
          );
        } else {
          setSelectedId("");
        }
      } catch (error) {
        setErrorBanner(
          error instanceof BackendRequestError
            ? error.message
            : "Unable to load thumbnail workspace."
        );
      } finally {
        setLoading(false);
      }
    },
    [apiBaseUrl, backend.reachable, projectId]
  );

  useEffect(() => {
    void loadWorkspace();
  }, [loadWorkspace]);

  const selectedDesign: ThumbnailDesign | null = useMemo(() => {
    if (!workspace || workspace.designs.length === 0) return null;
    return (
      workspace.designs.find((d) => d.thumbnail_id === selectedId) ?? workspace.designs[0]
    );
  }, [selectedId, workspace]);

  useEffect(() => {
    if (!selectedDesign) {
      setDraftSpec(null);
      setDraftTitle("");
      return;
    }
    setDraftSpec(JSON.parse(JSON.stringify(selectedDesign.composition_spec)) as ThumbnailCompositionSpec);
    setDraftTitle(selectedDesign.title);
  }, [selectedDesign]);

  const handleAnalyzeVideo = async () => {
    setAnalyzing(true);
    try {
      const resp = await analyzeVideoThumbnailsApi(apiBaseUrl, projectId, {
        render_asset_id: workspace?.latest_render_asset_id ?? undefined,
        max_keyframes: 6,
      });
      setAnalysis(resp.data);
      pushToast(
        "Video analyzed",
        `Extracted ${resp.data.candidate_keyframes.length} candidate keyframes (${resp.data.analysis_mode}).`,
        "success"
      );
      await loadWorkspace();
    } catch (error) {
      pushToast(
        "Analysis failed",
        error instanceof BackendRequestError ? error.message : "Could not analyze rendered video.",
        "error"
      );
    } finally {
      setAnalyzing(false);
    }
  };

  const handleGenerateConcepts = async () => {
    setGenerating(true);
    try {
      const resp = await generateThumbnailsApi(apiBaseUrl, projectId, {
        render_asset_id: workspace?.latest_render_asset_id ?? undefined,
        style: genStyle,
        aspect_ratio: genAspect,
        concept_count: genCount,
        custom_prompt: genPrompt.trim() || undefined,
        headline_override: genHeadline.trim() || undefined,
        subtitle_override: genSubtitle.trim() || undefined,
        background_source_asset_id: genBgAssetId || undefined,
        output_format: genFormat,
      });
      const firstId = resp.data[0]?.thumbnail_id;
      pushToast(
        "Thumbnails generated",
        `Created ${resp.data.length} layered thumbnail concept(s).`,
        "success"
      );
      await loadWorkspace(firstId);
    } catch (error) {
      pushToast(
        "Generation failed",
        error instanceof BackendRequestError ? error.message : "Failed to generate thumbnails.",
        "error"
      );
    } finally {
      setGenerating(false);
    }
  };

  const handleUploadImage = async (
    event: ChangeEvent<HTMLInputElement>,
    role: "user_upload" | "logo"
  ) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setUploadingImage(true);
    try {
      const resp = await uploadThumbnailImageApi(apiBaseUrl, projectId, file, {
        role,
        targetThumbnailId: selectedDesign?.thumbnail_id ?? undefined,
      });
      pushToast(
        role === "logo" ? "Logo applied" : "Background uploaded",
        `Saved "${file.name}" (${formatBytes(file.size)}) and re-composed thumbnail.`,
        "success"
      );
      await loadWorkspace(resp.data.thumbnail_id);
    } catch (error) {
      pushToast(
        "Upload failed",
        error instanceof BackendRequestError ? error.message : "Could not upload image.",
        "error"
      );
    } finally {
      setUploadingImage(false);
    }
  };

  const handleSaveLayers = async () => {
    if (!selectedDesign || !draftSpec) return;
    setSavingLayers(true);
    try {
      const resp = await updateThumbnailApi(
        apiBaseUrl,
        projectId,
        selectedDesign.thumbnail_id,
        {
          title: draftTitle.trim() || selectedDesign.title,
          composition_spec: draftSpec as unknown as Record<string, unknown>,
          change_note: changeNote.trim() || "Manual layer edit",
          render_format: "png",
        }
      );
      pushToast(
        "Layers saved & rendered",
        `Saved v${resp.data.current_version} without altering background source.`,
        "success"
      );
      await loadWorkspace(resp.data.thumbnail_id);
    } catch (error) {
      pushToast(
        "Save failed",
        error instanceof BackendRequestError ? error.message : "Unable to update thumbnail layers.",
        "error"
      );
    } finally {
      setSavingLayers(false);
    }
  };

  const handleExport = async (outputFormat: "png" | "jpg") => {
    if (!selectedDesign) return;
    setExporting(true);
    try {
      const resp = await exportThumbnailApi(
        apiBaseUrl,
        projectId,
        selectedDesign.thumbnail_id,
        {
          output_format: outputFormat,
          jpeg_quality: 92,
          enforce_recommended_2mb: false,
        }
      );
      const sizeStr = resp.data.validation
        ? formatBytes(resp.data.validation.file_size_bytes)
        : "";
      pushToast(
        `Exported ${outputFormat.toUpperCase()}`,
        `Rendered ${resp.data.validation?.width ?? ""}x${resp.data.validation?.height ?? ""} ${sizeStr}.`,
        "success"
      );
      await loadWorkspace(resp.data.thumbnail_id);
    } catch (error) {
      pushToast(
        "Export failed",
        error instanceof BackendRequestError ? error.message : "Export failed.",
        "error"
      );
    } finally {
      setExporting(false);
    }
  };

  const handleApprove = async (thumbnailId: string) => {
    setApprovingId(thumbnailId);
    try {
      const resp = await approveThumbnailApi(apiBaseUrl, projectId, thumbnailId);
      pushToast(
        "Thumbnail approved",
        `"${resp.data.title}" set as active project thumbnail.`,
        "success"
      );
      await Promise.all([loadWorkspace(thumbnailId), refreshProjects()]);
    } catch (error) {
      pushToast(
        "Approval failed",
        error instanceof BackendRequestError ? error.message : "Could not approve thumbnail.",
        "error"
      );
    } finally {
      setApprovingId(null);
    }
  };

  const handleDuplicate = async (thumbnailId: string) => {
    setDuplicatingId(thumbnailId);
    try {
      const resp = await duplicateThumbnailApi(apiBaseUrl, projectId, thumbnailId);
      pushToast("Variant duplicated", `Created "${resp.data.title}".`, "success");
      await loadWorkspace(resp.data.thumbnail_id);
    } catch (error) {
      pushToast(
        "Duplicate failed",
        error instanceof BackendRequestError ? error.message : "Could not duplicate thumbnail.",
        "error"
      );
    } finally {
      setDuplicatingId(null);
    }
  };

  const handleDelete = async (thumbnailId: string) => {
    setDeletingId(thumbnailId);
    try {
      await deleteThumbnailApi(apiBaseUrl, projectId, thumbnailId);
      pushToast("Thumbnail deleted", "Removed thumbnail variant.", "success");
      await loadWorkspace();
    } catch (error) {
      pushToast(
        "Delete failed",
        error instanceof BackendRequestError ? error.message : "Could not delete thumbnail.",
        "error"
      );
    } finally {
      setDeletingId(null);
    }
  };

  const handleRestoreVersion = async (versionNumber: number) => {
    if (!selectedDesign) return;
    setRestoringVersion(versionNumber);
    try {
      const resp = await restoreThumbnailVersionApi(
        apiBaseUrl,
        projectId,
        selectedDesign.thumbnail_id,
        versionNumber
      );
      pushToast("Version restored", `Restored v${versionNumber} composition.`, "success");
      await loadWorkspace(resp.data.thumbnail_id);
    } catch (error) {
      pushToast(
        "Restore failed",
        error instanceof BackendRequestError ? error.message : "Could not restore version.",
        "error"
      );
    } finally {
      setRestoringVersion(null);
    }
  };

  const updateTextLayerField = <K extends keyof ThumbnailTextLayer>(
    index: number,
    field: K,
    value: ThumbnailTextLayer[K]
  ) => {
    if (!draftSpec) return;
    const nextLayers = [...draftSpec.text_layers];
    nextLayers[index] = { ...nextLayers[index], [field]: value };
    setDraftSpec({ ...draftSpec, text_layers: nextLayers });
  };

  const addBadgeLayer = () => {
    if (!draftSpec) return;
    const newLayer: ThumbnailTextLayer = {
      layer_id: `badge_${Date.now()}`,
      role: "badge",
      text: "NEW",
      font_family: workspace?.available_fonts[0] ?? "DejaVu Sans",
      font_size: 40,
      font_color: "#0A0E17",
      bg_color: draftSpec.accent_color || "#F59E0B",
      box_enabled: true,
      opacity: 1,
      x_norm: 0.08,
      y_norm: 0.08,
      align: "left",
      stroke_width: 0,
      stroke_color: "#000000",
      shadow_enabled: false,
    };
    setDraftSpec({ ...draftSpec, text_layers: [...draftSpec.text_layers, newLayer] });
  };

  const removeTextLayer = (index: number) => {
    if (!draftSpec) return;
    setDraftSpec({
      ...draftSpec,
      text_layers: draftSpec.text_layers.filter((_, i) => i !== index),
    });
  };

  if (!backend.reachable) {
    return (
      <Card glass>
        <CardContent className="py-16 text-center space-y-3">
          <AlertTriangle className="h-8 w-8 text-amber-400 mx-auto" aria-hidden="true" />
          <h2 className="text-base font-semibold text-slate-100">Backend offline</h2>
          <p className="text-sm text-slate-400 max-w-md mx-auto">
            Start the FastAPI backend to analyze rendered videos, compose layered thumbnails, and
            export YouTube-ready PNG/JPEG assets.
          </p>
        </CardContent>
      </Card>
    );
  }

  return (
    <div className="space-y-6">
      {/* Top Studio Header */}
      <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        <div className="space-y-1.5">
          <div className="flex flex-wrap items-center gap-3 text-xs text-slate-400">
            <Link
              href={`/projects/${encodeURIComponent(projectId)}`}
              className="inline-flex items-center gap-1 hover:text-cyan-300 transition-colors"
            >
              <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Project Overview</span>
            </Link>
            <span aria-hidden="true">·</span>
            <Link
              href={`/projects/${encodeURIComponent(projectId)}/editor`}
              className="inline-flex items-center gap-1 hover:text-cyan-300 transition-colors"
            >
              <Clapperboard className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Video Editor</span>
            </Link>
            <span aria-hidden="true">·</span>
            <Link
              href={`/projects/${encodeURIComponent(projectId)}/youtube`}
              className="inline-flex items-center gap-1 text-cyan-300 hover:underline font-medium"
            >
              <Youtube className="h-3.5 w-3.5" aria-hidden="true" />
              <span>YouTube Publishing Studio</span>
            </Link>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <h2 className="text-xl font-semibold tracking-tight text-slate-100">
              Thumbnail Designer Studio
            </h2>
            {workspace?.approved_thumbnail_id ? (
              <StatusIndicator tone="nominal" label="Approved Thumbnail Set" />
            ) : (
              <StatusIndicator tone="neutral" label="Awaiting Approval" />
            )}
          </div>
          <p className="text-xs text-slate-400">
            Extract keyframes from rendered videos, generate multi-concept layered designs, adjust
            text/scrim/logo layers without overwriting AI artwork, and validate YouTube limits.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <Button
            variant="outline"
            size="sm"
            onClick={() => void loadWorkspace()}
            disabled={loading}
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} aria-hidden="true" />
            <span>Refresh</span>
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => void handleAnalyzeVideo()}
            disabled={analyzing}
          >
            <Film className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{analyzing ? "Analyzing..." : "Analyze Video"}</span>
          </Button>
          <Link href={`/projects/${encodeURIComponent(projectId)}/youtube`}>
            <Button size="sm">
              <Youtube className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Continue to YouTube</span>
            </Button>
          </Link>
        </div>
      </div>

      {errorBanner && (
        <Card className="border-red-500/40 bg-red-950/20">
          <CardContent className="py-3 flex items-center gap-2 text-xs text-red-200">
            <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{errorBanner}</span>
          </CardContent>
        </Card>
      )}

      {/* Video Analysis & Keyframe Picker + Concept Generator */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Generator Controls */}
        <Card glass className="lg:col-span-5">
          <CardHeader className="pb-3">
            <CardTitle className="text-base flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-cyan-400" aria-hidden="true" />
              <span>Generate Thumbnail Concepts</span>
            </CardTitle>
            <CardDescription className="text-xs">
              Generate 1–5 distinct layered variants or upload custom hero artwork.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1.5">
                <Label htmlFor="thumb-style" className="text-xs">
                  Visual Style
                </Label>
                <Select
                  id="thumb-style"
                  value={genStyle}
                  onChange={(e) => setGenStyle(e.target.value)}
                >
                  {(workspace?.styles ?? []).map((preset) => (
                    <option key={preset.style_id} value={preset.style_id}>
                      {preset.label}
                    </option>
                  ))}
                  {(!workspace?.styles || workspace.styles.length === 0) && (
                    <option value="dramatic_documentary">Dramatic Documentary</option>
                  )}
                </Select>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="thumb-aspect" className="text-xs">
                  Aspect Ratio
                </Label>
                <Select
                  id="thumb-aspect"
                  value={genAspect}
                  onChange={(e) => setGenAspect(e.target.value as "16:9" | "9:16")}
                >
                  <option value="16:9">16:9 (1280x720 YouTube)</option>
                  <option value="9:16">9:16 (1080x1920 Shorts)</option>
                </Select>
              </div>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1.5">
                <Label htmlFor="thumb-count" className="text-xs">
                  Concepts (1–5)
                </Label>
                <Select
                  id="thumb-count"
                  value={String(genCount)}
                  onChange={(e) => setGenCount(Number(e.target.value))}
                >
                  <option value="1">1 Concept</option>
                  <option value="2">2 Concepts</option>
                  <option value="3">3 Concepts</option>
                  <option value="4">4 Concepts</option>
                  <option value="5">5 Concepts</option>
                </Select>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="thumb-format" className="text-xs">
                  Initial Export Format
                </Label>
                <Select
                  id="thumb-format"
                  value={genFormat}
                  onChange={(e) => setGenFormat(e.target.value as "png" | "jpg")}
                >
                  <option value="png">PNG (Lossless)</option>
                  <option value="jpg">JPEG (Compact)</option>
                </Select>
              </div>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="thumb-bg-asset" className="text-xs">
                Background Source (Optional)
              </Label>
              <Select
                id="thumb-bg-asset"
                value={genBgAssetId}
                onChange={(e) => setGenBgAssetId(e.target.value)}
              >
                <option value="">Auto-select from keyframes / project scenes</option>
                {(workspace?.candidate_assets ?? []).map((item) => (
                  <option key={item.asset_id} value={item.asset_id}>
                    {item.label} ({item.source_type})
                  </option>
                ))}
              </Select>
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="thumb-headline" className="text-xs">
                  Headline Override
                </Label>
                <Input
                  id="thumb-headline"
                  placeholder="3–5 punchy words"
                  value={genHeadline}
                  onChange={(e) => setGenHeadline(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="thumb-subtitle" className="text-xs">
                  Subtitle / Badge Override
                </Label>
                <Input
                  id="thumb-subtitle"
                  placeholder="Optional subtext"
                  value={genSubtitle}
                  onChange={(e) => setGenSubtitle(e.target.value)}
                />
              </div>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="thumb-prompt" className="text-xs">
                Custom Art Direction Prompt
              </Label>
              <Textarea
                id="thumb-prompt"
                rows={2}
                placeholder="Describe focal subject, lighting contrast, or visual mood..."
                value={genPrompt}
                onChange={(e) => setGenPrompt(e.target.value)}
              />
            </div>

            <div className="flex flex-wrap items-center gap-2 pt-1">
              <Button
                className="flex-1"
                onClick={() => void handleGenerateConcepts()}
                disabled={generating}
              >
                <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{generating ? "Generating..." : "Generate Concepts"}</span>
              </Button>
              <input
                ref={bgUploadInputRef}
                type="file"
                accept="image/png,image/jpeg,image/webp"
                className="hidden"
                onChange={(e) => void handleUploadImage(e, "user_upload")}
              />
              <Button
                variant="outline"
                onClick={() => bgUploadInputRef.current?.click()}
                disabled={uploadingImage}
              >
                <Upload className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{uploadingImage ? "Uploading..." : "Upload Image"}</span>
              </Button>
            </div>
          </CardContent>
        </Card>

        {/* Extracted Keyframes & Honest Analysis Report */}
        <Card glass className="lg:col-span-7">
          <CardHeader className="pb-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <CardTitle className="text-base">Video Analysis & Candidate Keyframes</CardTitle>
                <CardDescription className="text-xs">
                  FFmpeg frame sampling & scene change detection from project renders.
                </CardDescription>
              </div>
              {analysis && (
                <span className="rounded border border-border bg-slate-900/70 px-2 py-0.5 font-mono text-[11px] text-slate-300">
                  Mode: {analysis.analysis_mode}
                </span>
              )}
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            {analysis ? (
              <>
                <div className="rounded-md border border-slate-700/70 bg-slate-900/60 p-3 text-xs text-slate-300 space-y-1">
                  <div className="font-medium text-cyan-300">
                    {analysis.vision_analysis_performed
                      ? `Vision Model Analysis (${analysis.vision_model_id ?? "Vision"})`
                      : "Metadata & Keyframe Inspection (No Vision Model)"}
                  </div>
                  <p className="text-slate-400 leading-relaxed">{analysis.analysis_disclosure}</p>
                  <div className="flex flex-wrap gap-x-4 gap-y-1 pt-1 font-mono tabular-nums text-[11px] text-slate-400">
                    <span>Duration: {analysis.duration_seconds.toFixed(1)}s</span>
                    <span>
                      Resolution: {analysis.width}x{analysis.height} ({analysis.aspect_ratio})
                    </span>
                    <span>Scene cuts detected: {analysis.scene_change_timestamps.length}</span>
                  </div>
                </div>

                {analysis.candidate_keyframes.length > 0 ? (
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                    {analysis.candidate_keyframes.map((kf, idx) => (
                      <div
                        key={kf.asset_id ?? `${idx}`}
                        className="rounded-md border border-border bg-slate-950/50 p-2 space-y-2"
                      >
                        <div className="aspect-video w-full overflow-hidden rounded bg-slate-900 flex items-center justify-center">
                          {kf.asset_id ? (
                            <img
                              src={resolveMediaUrl(
                                apiBaseUrl,
                                `/api/v1/projects/${encodeURIComponent(projectId)}/assets/${encodeURIComponent(kf.asset_id)}/download`
                              )}
                              alt={kf.label}
                              className="h-full w-full object-cover"
                            />
                          ) : (
                            <ImageIcon className="h-5 w-5 text-slate-600" aria-hidden="true" />
                          )}
                        </div>
                        <div className="space-y-1">
                          <div className="flex items-center justify-between text-[11px] font-mono tabular-nums text-slate-300">
                            <span>{kf.timestamp_seconds.toFixed(1)}s</span>
                            <span className="truncate text-slate-500">{kf.label}</span>
                          </div>
                          {kf.asset_id && (
                            <Button
                              variant="outline"
                              size="sm"
                              className="w-full h-7 text-[11px]"
                              onClick={() => {
                                setGenBgAssetId(kf.asset_id ?? "");
                                if (draftSpec) {
                                  setDraftSpec({
                                    ...draftSpec,
                                    background_asset_id: kf.asset_id,
                                    source_type: "video_keyframe",
                                  });
                                }
                                pushToast(
                                  "Keyframe selected",
                                  `Assigned keyframe at ${kf.timestamp_seconds.toFixed(1)}s as background.`,
                                  "success"
                                );
                              }}
                            >
                              Use as Background
                            </Button>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="text-xs text-slate-400">
                    No video keyframes extracted yet. Render a master video first or upload an
                    image directly.
                  </p>
                )}
              </>
            ) : (
              <div className="py-10 text-center space-y-3">
                <Film className="h-8 w-8 text-slate-600 mx-auto" aria-hidden="true" />
                <p className="text-xs text-slate-400 max-w-md mx-auto">
                  {workspace?.latest_render_asset_id
                    ? "Rendered video detected. Run Video Analysis to extract candidate keyframes and scene cut timestamps."
                    : "No master render found yet. You can still generate layered typography thumbnails or upload custom images."}
                </p>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => void handleAnalyzeVideo()}
                  disabled={analyzing}
                >
                  <Film className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{analyzing ? "Analyzing..." : "Analyze Project Video"}</span>
                </Button>
              </div>
            )}
          </CardContent>
        </Card>
      </div>

      {/* Concept Gallery */}
      <Card glass>
        <CardHeader className="pb-3">
          <div className="flex items-center justify-between">
            <div>
              <CardTitle className="text-base">Thumbnail Concepts & Variants</CardTitle>
              <CardDescription className="text-xs">
                Select a concept to customize layers, export PNG/JPEG, or approve for YouTube
                publishing.
              </CardDescription>
            </div>
            <span className="font-mono text-xs tabular-nums text-slate-400">
              {workspace?.designs.length ?? 0} design(s)
            </span>
          </div>
        </CardHeader>
        <CardContent>
          {!workspace || workspace.designs.length === 0 ? (
            <div className="py-10 text-center text-xs text-slate-400">
              No thumbnail concepts generated yet. Choose a visual style above and click Generate
              Concepts.
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {workspace.designs.map((design) => {
                const isSelected = selectedDesign?.thumbnail_id === design.thumbnail_id;
                return (
                  <div
                    key={design.thumbnail_id}
                    className={`rounded-lg border p-3 space-y-3 transition-colors ${
                      isSelected
                        ? "border-cyan-500/70 bg-cyan-950/15"
                        : "border-border bg-slate-950/40 hover:border-slate-600"
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => setSelectedId(design.thumbnail_id)}
                      className="block w-full text-left cursor-pointer space-y-2"
                    >
                      <div className="aspect-video w-full overflow-hidden rounded bg-slate-900 border border-border/60">
                        {design.exported_download_url ? (
                          <img
                            src={resolveMediaUrl(apiBaseUrl, design.exported_download_url)}
                            alt={design.title}
                            className="h-full w-full object-contain bg-black"
                          />
                        ) : (
                          <div className="h-full w-full flex items-center justify-center text-xs text-slate-500">
                            Not exported yet
                          </div>
                        )}
                      </div>

                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="text-sm font-medium text-slate-100 truncate">
                            {design.title}
                          </div>
                          <div className="text-[11px] font-mono tabular-nums text-slate-400">
                            {design.aspect_ratio} · v{design.current_version} · {design.style_id}
                          </div>
                        </div>
                        {design.is_approved && (
                          <span className="inline-flex items-center gap-1 rounded border border-emerald-500/40 bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-medium text-emerald-300 shrink-0">
                            <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                            <span>Approved</span>
                          </span>
                        )}
                      </div>
                    </button>

                    <div className="flex flex-wrap items-center gap-1.5">
                      <Button
                        variant={design.is_approved ? "outline" : "default"}
                        size="sm"
                        className="h-7 text-xs flex-1"
                        onClick={() => void handleApprove(design.thumbnail_id)}
                        disabled={approvingId === design.thumbnail_id}
                      >
                        <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                        <span>
                          {approvingId === design.thumbnail_id
                            ? "Approving..."
                            : design.is_approved
                              ? "Approved"
                              : "Approve"}
                        </span>
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        className="h-7 px-2"
                        title="Duplicate variant"
                        onClick={() => void handleDuplicate(design.thumbnail_id)}
                        disabled={duplicatingId === design.thumbnail_id}
                      >
                        <Copy className="h-3 w-3" aria-hidden="true" />
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        className="h-7 px-2 text-red-300 hover:text-red-200"
                        title="Delete thumbnail"
                        onClick={() => void handleDelete(design.thumbnail_id)}
                        disabled={deletingId === design.thumbnail_id}
                      >
                        <Trash2 className="h-3 w-3" aria-hidden="true" />
                      </Button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Active Editor: Live Preview + Separated Editable Layers */}
      {selectedDesign && draftSpec && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          {/* Preview + Validation + Export */}
          <Card glass className="lg:col-span-6">
            <CardHeader className="pb-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <CardTitle className="text-base">{selectedDesign.title}</CardTitle>
                  <CardDescription className="text-xs">
                    Layer model: {draftSpec.layered_editing_model} · v
                    {selectedDesign.current_version}
                  </CardDescription>
                </div>
                {selectedDesign.exported_download_url && (
                  <a
                    href={resolveMediaUrl(apiBaseUrl, selectedDesign.exported_download_url)}
                    download
                    className="inline-flex items-center gap-1.5 rounded-md border border-border bg-slate-900 px-2.5 py-1.5 text-xs text-slate-200 hover:bg-slate-800"
                  >
                    <Download className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Download</span>
                  </a>
                )}
              </div>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="overflow-hidden rounded-lg border border-border bg-black aspect-video flex items-center justify-center">
                {selectedDesign.exported_download_url ? (
                  <img
                    src={resolveMediaUrl(apiBaseUrl, selectedDesign.exported_download_url)}
                    alt={selectedDesign.title}
                    className="h-full w-full object-contain"
                  />
                ) : (
                  <span className="text-xs text-slate-500">Render preview unavailable</span>
                )}
              </div>

              {selectedDesign.validation && (
                <div className="rounded-md border border-border bg-slate-950/50 p-3 space-y-2 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-medium text-slate-200">YouTube Compliance Check</span>
                    <StatusIndicator
                      tone={selectedDesign.validation.valid ? "nominal" : "error"}
                      label={selectedDesign.validation.valid ? "Valid" : "Invalid"}
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-2 font-mono tabular-nums text-[11px] text-slate-400">
                    <div>
                      Dimensions: {selectedDesign.validation.width}x
                      {selectedDesign.validation.height} (min {selectedDesign.validation.min_width_required}px)
                    </div>
                    <div>
                      Format: {selectedDesign.validation.image_format.toUpperCase()} (
                      {selectedDesign.validation.mime_type})
                    </div>
                    <div>
                      Size: {formatBytes(selectedDesign.validation.file_size_bytes)}
                    </div>
                    <div>
                      Studio 2MB:{" "}
                      <span
                        className={
                          selectedDesign.validation.within_recommended_limit
                            ? "text-emerald-300"
                            : "text-amber-300"
                        }
                      >
                        {selectedDesign.validation.within_recommended_limit
                          ? "Within 2 MB"
                          : "Over 2 MB (try JPEG)"}
                      </span>
                    </div>
                  </div>
                  {selectedDesign.validation.warnings.map((w, i) => (
                    <div key={i} className="text-[11px] text-amber-300 flex items-start gap-1.5">
                      <AlertTriangle className="h-3.5 w-3.5 shrink-0 mt-0.5" aria-hidden="true" />
                      <span>{w}</span>
                    </div>
                  ))}
                  {selectedDesign.validation.errors.map((err, i) => (
                    <div key={i} className="text-[11px] text-red-300 flex items-start gap-1.5">
                      <AlertTriangle className="h-3.5 w-3.5 shrink-0 mt-0.5" aria-hidden="true" />
                      <span>{err}</span>
                    </div>
                  ))}
                </div>
              )}

              <div className="flex flex-wrap items-center gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => void handleExport("png")}
                  disabled={exporting}
                >
                  <Download className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{exporting ? "Exporting..." : "Export PNG"}</span>
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => void handleExport("jpg")}
                  disabled={exporting}
                >
                  <Download className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Export JPEG (&lt;2MB)</span>
                </Button>
                <Button
                  size="sm"
                  onClick={() => void handleApprove(selectedDesign.thumbnail_id)}
                  disabled={approvingId === selectedDesign.thumbnail_id}
                >
                  <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>
                    {selectedDesign.is_approved ? "Approved Thumbnail" : "Approve for Project"}
                  </span>
                </Button>
              </div>
            </CardContent>
          </Card>

          {/* Separated Layers Editor */}
          <Card glass className="lg:col-span-6">
            <CardHeader className="pb-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <CardTitle className="text-base flex items-center gap-2">
                    <Layers className="h-4 w-4 text-cyan-400" aria-hidden="true" />
                    <span>Editable Composition Layers</span>
                  </CardTitle>
                  <CardDescription className="text-xs">
                    Text, scrim, logo, and crop edits re-render via FFmpeg without regenerating
                    the base background.
                  </CardDescription>
                </div>
              </div>

              <div className="flex flex-wrap gap-1 pt-2" role="tablist">
                {(
                  [
                    { id: "text", label: "Text Layers", icon: Type },
                    { id: "background", label: "Scrim & Color", icon: ImageIcon },
                    { id: "logo", label: "Channel Logo", icon: Upload },
                    { id: "versions", label: `Versions (${selectedDesign.versions.length})`, icon: RotateCcw },
                  ] as const
                ).map((tab) => {
                  const Icon = tab.icon;
                  return (
                    <button
                      key={tab.id}
                      type="button"
                      role="tab"
                      aria-selected={activeLayerTab === tab.id}
                      onClick={() => setActiveLayerTab(tab.id)}
                      className={`inline-flex items-center gap-1.5 rounded px-2.5 py-1.5 text-xs font-medium transition-colors cursor-pointer ${
                        activeLayerTab === tab.id
                          ? "bg-primary text-primary-foreground"
                          : "border border-border bg-slate-900/50 text-slate-300 hover:text-white"
                      }`}
                    >
                      <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>{tab.label}</span>
                    </button>
                  );
                })}
              </div>
            </CardHeader>

            <CardContent className="space-y-4">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div className="space-y-1">
                  <Label htmlFor="edit-thumb-title" className="text-xs">
                    Concept Title
                  </Label>
                  <Input
                    id="edit-thumb-title"
                    value={draftTitle}
                    onChange={(e) => setDraftTitle(e.target.value)}
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="edit-change-note" className="text-xs">
                    Version Note
                  </Label>
                  <Input
                    id="edit-change-note"
                    value={changeNote}
                    onChange={(e) => setChangeNote(e.target.value)}
                  />
                </div>
              </div>

              <Separator />

              {activeLayerTab === "text" && (
                <div className="space-y-4">
                  {draftSpec.text_layers.map((layer, index) => (
                    <div
                      key={layer.layer_id}
                      className="rounded-md border border-border bg-slate-950/50 p-3 space-y-3"
                    >
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-semibold uppercase tracking-wide text-cyan-300">
                          {layer.role} layer
                        </span>
                        {draftSpec.text_layers.length > 1 && (
                          <Button
                            variant="ghost"
                            size="sm"
                            className="h-6 px-2 text-xs text-red-300"
                            onClick={() => removeTextLayer(index)}
                          >
                            Remove
                          </Button>
                        )}
                      </div>

                      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                        <div className="space-y-1">
                          <Label className="text-[11px]">Text</Label>
                          <Input
                            value={layer.text}
                            onChange={(e) => updateTextLayerField(index, "text", e.target.value)}
                          />
                        </div>
                        <div className="space-y-1">
                          <Label className="text-[11px]">Font Family</Label>
                          <Select
                            value={layer.font_family}
                            onChange={(e) =>
                              updateTextLayerField(index, "font_family", e.target.value)
                            }
                          >
                            {(workspace?.available_fonts ?? ["DejaVu Sans"]).map((f) => (
                              <option key={f} value={f}>
                                {f}
                              </option>
                            ))}
                          </Select>
                        </div>
                      </div>

                      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                        <div className="space-y-1">
                          <Label className="text-[11px]">Size (px)</Label>
                          <Input
                            type="number"
                            min={16}
                            max={180}
                            value={layer.font_size}
                            onChange={(e) =>
                              updateTextLayerField(index, "font_size", Number(e.target.value) || 48)
                            }
                          />
                        </div>
                        <div className="space-y-1">
                          <Label className="text-[11px]">Text Color</Label>
                          <Input
                            type="color"
                            value={layer.font_color}
                            onChange={(e) =>
                              updateTextLayerField(index, "font_color", e.target.value)
                            }
                          />
                        </div>
                        <div className="space-y-1">
                          <Label className="text-[11px]">Stroke (px)</Label>
                          <Input
                            type="number"
                            min={0}
                            max={16}
                            value={layer.stroke_width}
                            onChange={(e) =>
                              updateTextLayerField(index, "stroke_width", Number(e.target.value) || 0)
                            }
                          />
                        </div>
                        <div className="space-y-1">
                          <Label className="text-[11px]">Align</Label>
                          <Select
                            value={layer.align}
                            onChange={(e) =>
                              updateTextLayerField(
                                index,
                                "align",
                                e.target.value as "left" | "center" | "right"
                              )
                            }
                          >
                            <option value="left">Left</option>
                            <option value="center">Center</option>
                            <option value="right">Right</option>
                          </Select>
                        </div>
                      </div>

                      <div className="grid grid-cols-2 gap-3 text-[11px] text-slate-400">
                        <label className="space-y-1">
                          <span>X Offset ({Math.round(layer.x_norm * 100)}%)</span>
                          <input
                            type="range"
                            min={0}
                            max={0.95}
                            step={0.01}
                            value={layer.x_norm}
                            onChange={(e) =>
                              updateTextLayerField(index, "x_norm", Number(e.target.value))
                            }
                            className="w-full"
                          />
                        </label>
                        <label className="space-y-1">
                          <span>Y Offset ({Math.round(layer.y_norm * 100)}%)</span>
                          <input
                            type="range"
                            min={0}
                            max={0.95}
                            step={0.01}
                            value={layer.y_norm}
                            onChange={(e) =>
                              updateTextLayerField(index, "y_norm", Number(e.target.value))
                            }
                            className="w-full"
                          />
                        </label>
                      </div>

                      <div className="flex items-center justify-between text-xs">
                        <span className="text-slate-300">Background pill box behind text</span>
                        <Switch
                          checked={layer.box_enabled}
                          onCheckedChange={(checked) =>
                            updateTextLayerField(index, "box_enabled", checked)
                          }
                        />
                      </div>
                    </div>
                  ))}

                  <Button variant="outline" size="sm" onClick={addBadgeLayer}>
                    <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Add Badge Text Layer</span>
                  </Button>
                </div>
              )}

              {activeLayerTab === "background" && (
                <div className="space-y-4">
                  <div className="space-y-1.5">
                    <Label className="text-xs">Swap Background Asset (Preserves Text/Logo)</Label>
                    <Select
                      value={draftSpec.background_asset_id ?? ""}
                      onChange={(e) =>
                        setDraftSpec({
                          ...draftSpec,
                          background_asset_id: e.target.value || null,
                        })
                      }
                    >
                      <option value="">Solid / Gradient Canvas ({draftSpec.background_color})</option>
                      {(workspace?.candidate_assets ?? []).map((item) => (
                        <option key={item.asset_id} value={item.asset_id}>
                          {item.label} ({item.source_type})
                        </option>
                      ))}
                    </Select>
                  </div>

                  <div className="flex items-center justify-between text-xs">
                    <span className="text-slate-300">Enable Scrim Gradient Overlay</span>
                    <Switch
                      checked={draftSpec.overlay.gradient_enabled}
                      onCheckedChange={(checked) =>
                        setDraftSpec({
                          ...draftSpec,
                          overlay: { ...draftSpec.overlay, gradient_enabled: checked },
                        })
                      }
                    />
                  </div>

                  <div className="grid grid-cols-2 gap-3">
                    <div className="space-y-1">
                      <Label className="text-xs">Scrim Direction</Label>
                      <Select
                        value={draftSpec.overlay.gradient_direction}
                        onChange={(e) =>
                          setDraftSpec({
                            ...draftSpec,
                            overlay: {
                              ...draftSpec.overlay,
                              gradient_direction: e.target.value as "bottom" | "left" | "full",
                            },
                          })
                        }
                      >
                        <option value="bottom">Bottom Up</option>
                        <option value="left">Left Side</option>
                        <option value="full">Full Frame</option>
                      </Select>
                    </div>
                    <div className="space-y-1">
                      <Label className="text-xs">Scrim Color</Label>
                      <Input
                        type="color"
                        value={draftSpec.overlay.gradient_color}
                        onChange={(e) =>
                          setDraftSpec({
                            ...draftSpec,
                            overlay: { ...draftSpec.overlay, gradient_color: e.target.value },
                          })
                        }
                      />
                    </div>
                  </div>

                  <div className="grid grid-cols-2 gap-3 text-xs text-slate-300">
                    <label className="space-y-1">
                      <span>Scrim Opacity ({Math.round(draftSpec.overlay.gradient_opacity * 100)}%)</span>
                      <input
                        type="range"
                        min={0}
                        max={0.95}
                        step={0.05}
                        value={draftSpec.overlay.gradient_opacity}
                        onChange={(e) =>
                          setDraftSpec({
                            ...draftSpec,
                            overlay: {
                              ...draftSpec.overlay,
                              gradient_opacity: Number(e.target.value),
                            },
                          })
                        }
                        className="w-full"
                      />
                    </label>
                    <label className="space-y-1">
                      <span>Contrast ({draftSpec.overlay.contrast.toFixed(2)})</span>
                      <input
                        type="range"
                        min={0.6}
                        max={1.8}
                        step={0.05}
                        value={draftSpec.overlay.contrast}
                        onChange={(e) =>
                          setDraftSpec({
                            ...draftSpec,
                            overlay: { ...draftSpec.overlay, contrast: Number(e.target.value) },
                          })
                        }
                        className="w-full"
                      />
                    </label>
                    <label className="space-y-1">
                      <span>Brightness ({draftSpec.overlay.brightness.toFixed(2)})</span>
                      <input
                        type="range"
                        min={-0.4}
                        max={0.4}
                        step={0.05}
                        value={draftSpec.overlay.brightness}
                        onChange={(e) =>
                          setDraftSpec({
                            ...draftSpec,
                            overlay: { ...draftSpec.overlay, brightness: Number(e.target.value) },
                          })
                        }
                        className="w-full"
                      />
                    </label>
                    <label className="space-y-1">
                      <span>Saturation ({draftSpec.overlay.saturation.toFixed(2)})</span>
                      <input
                        type="range"
                        min={0.2}
                        max={2.0}
                        step={0.05}
                        value={draftSpec.overlay.saturation}
                        onChange={(e) =>
                          setDraftSpec({
                            ...draftSpec,
                            overlay: { ...draftSpec.overlay, saturation: Number(e.target.value) },
                          })
                        }
                        className="w-full"
                      />
                    </label>
                  </div>

                  <div className="flex items-center justify-between text-xs">
                    <span className="text-slate-300">Edge Vignette</span>
                    <Switch
                      checked={draftSpec.overlay.vignette}
                      onCheckedChange={(checked) =>
                        setDraftSpec({
                          ...draftSpec,
                          overlay: { ...draftSpec.overlay, vignette: checked },
                        })
                      }
                    />
                  </div>
                </div>
              )}

              {activeLayerTab === "logo" && (
                <div className="space-y-4">
                  <input
                    ref={logoUploadInputRef}
                    type="file"
                    accept="image/png,image/jpeg,image/webp"
                    className="hidden"
                    onChange={(e) => void handleUploadImage(e, "logo")}
                  />
                  <div className="flex flex-wrap items-center gap-2">
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => logoUploadInputRef.current?.click()}
                      disabled={uploadingImage}
                    >
                      <Upload className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>{uploadingImage ? "Uploading..." : "Upload Channel Logo"}</span>
                    </Button>
                    {draftSpec.logo?.asset_id && (
                      <Button
                        variant="ghost"
                        size="sm"
                        className="text-red-300"
                        onClick={() => setDraftSpec({ ...draftSpec, logo: null })}
                      >
                        Remove Logo
                      </Button>
                    )}
                  </div>

                  {draftSpec.logo ? (
                    <div className="grid grid-cols-2 gap-3 text-xs text-slate-300">
                      <label className="space-y-1">
                        <span>Logo X ({Math.round(draftSpec.logo.x_norm * 100)}%)</span>
                        <input
                          type="range"
                          min={0.02}
                          max={0.92}
                          step={0.01}
                          value={draftSpec.logo.x_norm}
                          onChange={(e) =>
                            setDraftSpec({
                              ...draftSpec,
                              logo: { ...draftSpec.logo!, x_norm: Number(e.target.value) },
                            })
                          }
                          className="w-full"
                        />
                      </label>
                      <label className="space-y-1">
                        <span>Logo Y ({Math.round(draftSpec.logo.y_norm * 100)}%)</span>
                        <input
                          type="range"
                          min={0.02}
                          max={0.92}
                          step={0.01}
                          value={draftSpec.logo.y_norm}
                          onChange={(e) =>
                            setDraftSpec({
                              ...draftSpec,
                              logo: { ...draftSpec.logo!, y_norm: Number(e.target.value) },
                            })
                          }
                          className="w-full"
                        />
                      </label>
                      <label className="space-y-1">
                        <span>Logo Scale ({Math.round(draftSpec.logo.scale * 100)}%)</span>
                        <input
                          type="range"
                          min={0.05}
                          max={0.35}
                          step={0.01}
                          value={draftSpec.logo.scale}
                          onChange={(e) =>
                            setDraftSpec({
                              ...draftSpec,
                              logo: { ...draftSpec.logo!, scale: Number(e.target.value) },
                            })
                          }
                          className="w-full"
                        />
                      </label>
                      <label className="space-y-1">
                        <span>Opacity ({Math.round(draftSpec.logo.opacity * 100)}%)</span>
                        <input
                          type="range"
                          min={0.1}
                          max={1}
                          step={0.05}
                          value={draftSpec.logo.opacity}
                          onChange={(e) =>
                            setDraftSpec({
                              ...draftSpec,
                              logo: { ...draftSpec.logo!, opacity: Number(e.target.value) },
                            })
                          }
                          className="w-full"
                        />
                      </label>
                    </div>
                  ) : (
                    <p className="text-xs text-slate-400">
                      Upload a transparent PNG or badge logo to overlay onto the thumbnail canvas.
                    </p>
                  )}
                </div>
              )}

              {activeLayerTab === "versions" && (
                <div className="space-y-2 max-h-64 overflow-y-auto">
                  {selectedDesign.versions.map((ver) => (
                    <div
                      key={ver.version_id}
                      className="flex items-center justify-between gap-3 rounded border border-border bg-slate-950/50 px-3 py-2 text-xs"
                    >
                      <div className="min-w-0">
                        <div className="font-medium text-slate-200">
                          v{ver.version_number} · {ver.change_note}
                        </div>
                        <div className="text-[11px] font-mono text-slate-500">
                          {formatTimestamp(ver.created_at)}
                        </div>
                      </div>
                      <Button
                        variant="outline"
                        size="sm"
                        className="h-7 text-xs shrink-0"
                        onClick={() => void handleRestoreVersion(ver.version_number)}
                        disabled={restoringVersion === ver.version_number}
                      >
                        <RotateCcw className="h-3 w-3" aria-hidden="true" />
                        <span>Restore</span>
                      </Button>
                    </div>
                  ))}
                </div>
              )}

              <Separator />

              <Button
                className="w-full"
                onClick={() => void handleSaveLayers()}
                disabled={savingLayers}
              >
                <Save className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{savingLayers ? "Rendering Layers..." : "Save Layer Changes & Re-render"}</span>
              </Button>
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}
