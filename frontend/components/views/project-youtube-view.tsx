"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Clapperboard,
  Clock,
  ExternalLink,
  Image as ImageIcon,
  ListVideo,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
  ShieldCheck,
  Sparkles,
  Trash2,
  Unplug,
  UploadCloud,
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
  BackendRequestError,
  confirmYouTubePublishApi,
  disconnectYouTubeAccountApi,
  fetchEditorWorkspaceApi,
  fetchThumbnailWorkspaceApi,
  fetchYouTubeMetadataApi,
  fetchYouTubeOAuthStatusApi,
  fetchYouTubePlaylistsApi,
  fetchYouTubePublishHistoryApi,
  fetchYouTubeUploadJobApi,
  generateYouTubeMetadataApi,
  prepareYouTubePublishApi,
  restoreYouTubeMetadataVersionApi,
  retryYouTubeThumbnailUploadApi,
  retryYouTubeUploadJobApi,
  startYouTubeOAuthApi,
  updateYouTubeMetadataApi,
  validateHttpUrl,
} from "@/lib/api-client";
import { formatBytes, formatTimestamp, getJobStatusDisplay } from "@/lib/formatters";
import type {
  RenderAsset,
  ThumbnailDesign,
  YouTubeChapterMarker,
  YouTubeMetadata,
  YouTubeOAuthStatus,
  YouTubePlaylistItem,
  YouTubePublishingRecord,
  YouTubePublishPrepare,
  YouTubeUploadJob,
} from "@/types/api";

interface ProjectYouTubeViewProps {
  projectId: string;
}

const YOUTUBE_CATEGORIES: Array<{ id: string; label: string }> = [
  { id: "27", label: "27 · Education" },
  { id: "28", label: "28 · Science & Technology" },
  { id: "22", label: "22 · People & Blogs" },
  { id: "24", label: "24 · Entertainment" },
  { id: "25", label: "25 · News & Politics" },
  { id: "20", label: "20 · Gaming" },
  { id: "1", label: "1 · Film & Animation" },
  { id: "26", label: "26 · Howto & Style" },
  { id: "19", label: "19 · Travel & Events" },
  { id: "29", label: "29 · Nonprofits & Activism" },
];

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

export function ProjectYouTubeView({ projectId }: ProjectYouTubeViewProps) {
  const { apiBaseUrl, backend, refreshProjects, pushToast } = useStudio();

  const [loading, setLoading] = useState(true);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  const [oauthStatus, setOauthStatus] = useState<YouTubeOAuthStatus | null>(null);
  const [playlists, setPlaylists] = useState<YouTubePlaylistItem[]>([]);
  const [renderAssets, setRenderAssets] = useState<RenderAsset[]>([]);
  const [thumbnails, setThumbnails] = useState<ThumbnailDesign[]>([]);
  const [metadata, setMetadata] = useState<YouTubeMetadata | null>(null);
  const [historyRecords, setHistoryRecords] = useState<YouTubePublishingRecord[]>([]);
  const [uploadJobs, setUploadJobs] = useState<YouTubeUploadJob[]>([]);

  // Draft metadata fields
  const [draftTitle, setDraftTitle] = useState("");
  const [draftDescription, setDraftDescription] = useState("");
  const [draftCategoryId, setDraftCategoryId] = useState("27");
  const [draftTagsText, setDraftTagsText] = useState("");
  const [draftHashtagsText, setDraftHashtagsText] = useState("");
  const [draftChapters, setDraftChapters] = useState<YouTubeChapterMarker[]>([]);
  const [draftPinnedComment, setDraftPinnedComment] = useState("");
  const [draftCta, setDraftCta] = useState("");
  const [draftLanguage, setDraftLanguage] = useState("en");
  const [draftChangeNote, setDraftChangeNote] = useState("Manual metadata update");

  // Publish configuration (default privacy strictly "private")
  const [selectedRenderAssetId, setSelectedRenderAssetId] = useState("");
  const [selectedThumbnailId, setSelectedThumbnailId] = useState("");
  const [selectedConnectionId, setSelectedConnectionId] = useState("");
  const [selectedPlaylistId, setSelectedPlaylistId] = useState("");
  const [privacyStatus, setPrivacyStatus] = useState<"private" | "unlisted" | "public">("private");
  const [publishAt, setPublishAt] = useState("");
  const [madeForKids, setMadeForKids] = useState(false);

  // Generation instructions
  const [customInstructions, setCustomInstructions] = useState("");

  // Action busy flags & confirmation modal
  const [connectingOAuth, setConnectingOAuth] = useState(false);
  const [disconnectingId, setDisconnectingId] = useState<string | null>(null);
  const [generatingMeta, setGeneratingMeta] = useState(false);
  const [savingMeta, setSavingMeta] = useState(false);
  const [restoringVersion, setRestoringVersion] = useState<number | null>(null);
  const [preparingPublish, setPreparingPublish] = useState(false);
  const [preparePreview, setPreparePreview] = useState<YouTubePublishPrepare | null>(null);
  const [confirmChecked, setConfirmChecked] = useState(false);
  const [confirmingPublish, setConfirmingPublish] = useState(false);
  const [activeJob, setActiveJob] = useState<YouTubeUploadJob | null>(null);
  const [retryingJobId, setRetryingJobId] = useState<string | null>(null);

  const pollRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const syncDraftFromMetadata = useCallback((meta: YouTubeMetadata) => {
    setMetadata(meta);
    setDraftTitle(meta.title);
    setDraftDescription(meta.description);
    setDraftCategoryId(meta.category_id || "27");
    setDraftTagsText(meta.tags.join(", "));
    setDraftHashtagsText(meta.hashtags.join(" "));
    setDraftChapters(meta.chapters ?? []);
    setDraftPinnedComment(meta.pinned_comment ?? "");
    setDraftCta(meta.call_to_action ?? "");
    setDraftLanguage(meta.default_language || "en");
    if (meta.privacy_status === "private" || meta.privacy_status === "unlisted" || meta.privacy_status === "public") {
      setPrivacyStatus(meta.privacy_status);
    }
    setMadeForKids(Boolean(meta.made_for_kids));
    if (meta.selected_thumbnail_id) {
      setSelectedThumbnailId(meta.selected_thumbnail_id);
    }
    if (meta.selected_playlist_id) {
      setSelectedPlaylistId(meta.selected_playlist_id);
    }
  }, []);

  const loadWorkspace = useCallback(async () => {
    if (!backend.reachable) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setErrorBanner(null);
    try {
      const [oauthResp, editorResp, thumbResp, metaResp, historyResp] = await Promise.all([
        fetchYouTubeOAuthStatusApi(apiBaseUrl),
        fetchEditorWorkspaceApi(apiBaseUrl, projectId).catch(() => null),
        fetchThumbnailWorkspaceApi(apiBaseUrl, projectId).catch(() => null),
        fetchYouTubeMetadataApi(apiBaseUrl, projectId).catch(() => null),
        fetchYouTubePublishHistoryApi(apiBaseUrl, projectId).catch(() => null),
      ]);

      const oauth = oauthResp.data;
      setOauthStatus(oauth);

      const firstActiveConn =
        oauth.accounts.find((a) => a.status === "connected") ?? oauth.accounts[0] ?? null;
      if (firstActiveConn) {
        setSelectedConnectionId((prev) => prev || firstActiveConn.connection_id);
        fetchYouTubePlaylistsApi(apiBaseUrl, firstActiveConn.connection_id)
          .then((pResp) => setPlaylists(pResp.data))
          .catch(() => setPlaylists([]));
      } else {
        setPlaylists([]);
      }

      if (editorResp?.data) {
        const renders = editorResp.data.render_assets ?? [];
        setRenderAssets(renders);
        if (renders.length > 0) {
          setSelectedRenderAssetId((prev) => prev || renders[0].render_asset_id);
        }
      }

      if (thumbResp?.data) {
        const designs = thumbResp.data.designs ?? [];
        setThumbnails(designs);
        const approved =
          designs.find((d) => d.thumbnail_id === thumbResp.data.approved_thumbnail_id) ??
          designs[0];
        if (approved) {
          setSelectedThumbnailId((prev) => prev || approved.thumbnail_id);
        }
      }

      if (metaResp?.data) {
        syncDraftFromMetadata(metaResp.data);
      }

      if (historyResp?.data) {
        setHistoryRecords(historyResp.data.records ?? []);
        const jobs = historyResp.data.jobs ?? [];
        setUploadJobs(jobs);
        if (jobs.length > 0) {
          setActiveJob((prev) => prev ?? jobs[0]);
        }
      }
    } catch (error) {
      setErrorBanner(
        error instanceof BackendRequestError
          ? error.message
          : "Unable to load YouTube publishing workspace."
      );
    } finally {
      setLoading(false);
    }
  }, [apiBaseUrl, backend.reachable, projectId, syncDraftFromMetadata]);

  useEffect(() => {
    void loadWorkspace();
  }, [loadWorkspace]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const params = new URLSearchParams(window.location.search);
    const oauthResult = params.get("youtube_oauth");
    const oauthErr = params.get("youtube_oauth_error");
    if (oauthResult === "connected") {
      pushToast("YouTube connected", "Authorized YouTube channel via OAuth 2.0.", "success");
    } else if (oauthErr) {
      pushToast("YouTube OAuth failed", oauthErr, "error");
    }
  }, [pushToast]);

  useEffect(() => {
    if (
      !activeJob ||
      !["uploading", "queued", "processing"].includes(activeJob.status.toLowerCase())
    ) {
      return;
    }
    pollRef.current = setTimeout(async () => {
      try {
        const resp = await fetchYouTubeUploadJobApi(apiBaseUrl, activeJob.upload_job_id);
        setActiveJob(resp.data);
        if (
          ["completed", "partial_success", "failed", "interrupted"].includes(
            resp.data.status.toLowerCase()
          )
        ) {
          await Promise.all([loadWorkspace(), refreshProjects()]);
        }
      } catch {
        // retry on next tick
      }
    }, 1500);

    return () => {
      if (pollRef.current) clearTimeout(pollRef.current);
    };
  }, [activeJob, apiBaseUrl, loadWorkspace, refreshProjects]);

  const parsedTags = useMemo(
    () =>
      draftTagsText
        .split(",")
        .map((t) => t.trim())
        .filter(Boolean),
    [draftTagsText]
  );

  const parsedHashtags = useMemo(
    () =>
      draftHashtagsText
        .split(/[\s,]+/)
        .map((h) => h.trim())
        .filter(Boolean),
    [draftHashtagsText]
  );

  const handleConnectOAuth = async () => {
    setConnectingOAuth(true);
    try {
      const redirectAfter =
        typeof window !== "undefined" ? window.location.href.split("?")[0] : undefined;
      const resp = await startYouTubeOAuthApi(apiBaseUrl, {
        project_id: projectId,
        redirect_after: redirectAfter,
      });
      if (typeof window !== "undefined" && resp.data.authorization_url) {
        window.location.assign(resp.data.authorization_url);
      }
    } catch (error) {
      pushToast(
        "OAuth unavailable",
        error instanceof BackendRequestError
          ? error.message
          : "Configure Google OAuth credentials first.",
        "error"
      );
    } finally {
      setConnectingOAuth(false);
    }
  };

  const handleDisconnect = async (connectionId: string) => {
    setDisconnectingId(connectionId);
    try {
      const resp = await disconnectYouTubeAccountApi(apiBaseUrl, connectionId);
      setOauthStatus(resp.data);
      setPlaylists([]);
      pushToast("Channel disconnected", "Revoked stored YouTube credentials.", "success");
    } catch (error) {
      pushToast(
        "Disconnect failed",
        error instanceof BackendRequestError ? error.message : "Could not disconnect channel.",
        "error"
      );
    } finally {
      setDisconnectingId(null);
    }
  };

  const handleGenerateMetadata = async () => {
    setGeneratingMeta(true);
    try {
      const resp = await generateYouTubeMetadataApi(apiBaseUrl, projectId, {
        render_asset_id: selectedRenderAssetId || undefined,
        custom_instructions: customInstructions.trim() || undefined,
        privacy_status: privacyStatus,
      });
      syncDraftFromMetadata(resp.data);
      pushToast(
        "Metadata generated",
        `Generated grounded title, description, tags, and ${resp.data.chapters.length} chapters.`,
        "success"
      );
    } catch (error) {
      pushToast(
        "Generation failed",
        error instanceof BackendRequestError ? error.message : "Failed to generate YouTube metadata.",
        "error"
      );
    } finally {
      setGeneratingMeta(false);
    }
  };

  const handleSaveMetadata = async () => {
    setSavingMeta(true);
    try {
      const resp = await updateYouTubeMetadataApi(apiBaseUrl, projectId, {
        title: draftTitle,
        description: draftDescription,
        tags: parsedTags,
        hashtags: parsedHashtags,
        category_id: draftCategoryId,
        chapters: draftChapters,
        pinned_comment: draftPinnedComment,
        call_to_action: draftCta,
        default_language: draftLanguage,
        privacy_status: privacyStatus,
        made_for_kids: madeForKids,
        selected_thumbnail_id: selectedThumbnailId || null,
        selected_playlist_id: selectedPlaylistId || null,
        change_note: draftChangeNote.trim() || "Manual metadata edit",
      });
      syncDraftFromMetadata(resp.data);
      pushToast(
        "Metadata saved",
        `Saved YouTube metadata v${resp.data.current_version}.`,
        "success"
      );
    } catch (error) {
      pushToast(
        "Save failed",
        error instanceof BackendRequestError ? error.message : "Unable to save YouTube metadata.",
        "error"
      );
    } finally {
      setSavingMeta(false);
    }
  };

  const handleRestoreMetaVersion = async (versionNumber: number) => {
    setRestoringVersion(versionNumber);
    try {
      const resp = await restoreYouTubeMetadataVersionApi(apiBaseUrl, projectId, versionNumber);
      syncDraftFromMetadata(resp.data);
      pushToast("Version restored", `Restored metadata v${versionNumber}.`, "success");
    } catch (error) {
      pushToast(
        "Restore failed",
        error instanceof BackendRequestError ? error.message : "Could not restore metadata version.",
        "error"
      );
    } finally {
      setRestoringVersion(null);
    }
  };

  const handlePreparePublish = async () => {
    setPreparingPublish(true);
    setConfirmChecked(false);
    try {
      const resp = await prepareYouTubePublishApi(apiBaseUrl, projectId, {
        render_asset_id: selectedRenderAssetId || undefined,
        thumbnail_id: selectedThumbnailId || undefined,
        connection_id: selectedConnectionId || undefined,
        playlist_id: selectedPlaylistId || undefined,
        privacy_status: privacyStatus,
        publish_at: publishAt.trim() || undefined,
        made_for_kids: madeForKids,
      });
      setPreparePreview(resp.data);
    } catch (error) {
      pushToast(
        "Cannot prepare upload",
        error instanceof BackendRequestError
          ? error.message
          : "Verify YouTube OAuth connection, rendered video, and valid metadata.",
        "error"
      );
    } finally {
      setPreparingPublish(false);
    }
  };

  const handleConfirmPublish = async () => {
    if (!preparePreview || !confirmChecked) return;
    setConfirmingPublish(true);
    try {
      const resp = await confirmYouTubePublishApi(apiBaseUrl, projectId, {
        upload_job_id: preparePreview.upload_job_id,
        confirmation_digest: preparePreview.confirmation_digest,
        confirmed_by_user: true,
        execute_sync: false,
      });
      setPreparePreview(null);
      setActiveJob(resp.data);
      pushToast(
        "YouTube upload started",
        `Uploading "${resp.data.title_snapshot}" (${resp.data.privacy_status}).`,
        "success"
      );
      await loadWorkspace();
    } catch (error) {
      pushToast(
        "Publish failed",
        error instanceof BackendRequestError ? error.message : "Unable to start YouTube upload.",
        "error"
      );
    } finally {
      setConfirmingPublish(false);
    }
  };

  const handleRetryUpload = async (uploadJobId: string) => {
    setRetryingJobId(uploadJobId);
    try {
      const resp = await retryYouTubeUploadJobApi(apiBaseUrl, uploadJobId);
      setActiveJob(resp.data);
      pushToast("Upload retry queued", "Resuming YouTube upload job.", "success");
      await loadWorkspace();
    } catch (error) {
      pushToast(
        "Retry failed",
        error instanceof BackendRequestError ? error.message : "Could not retry upload.",
        "error"
      );
    } finally {
      setRetryingJobId(null);
    }
  };

  const handleRetryThumbnail = async (uploadJobId: string) => {
    setRetryingJobId(uploadJobId);
    try {
      const resp = await retryYouTubeThumbnailUploadApi(apiBaseUrl, uploadJobId);
      setActiveJob(resp.data);
      pushToast(
        resp.data.thumbnail_uploaded ? "Thumbnail uploaded" : "Thumbnail retry finished",
        resp.data.thumbnail_uploaded
          ? "Custom thumbnail attached to YouTube video."
          : resp.data.error_message || "Thumbnail upload did not complete.",
        resp.data.thumbnail_uploaded ? "success" : "warning"
      );
      await loadWorkspace();
    } catch (error) {
      pushToast(
        "Thumbnail retry failed",
        error instanceof BackendRequestError ? error.message : "Could not upload thumbnail.",
        "error"
      );
    } finally {
      setRetryingJobId(null);
    }
  };

  const addChapterRow = () => {
    setDraftChapters((prev) => [
      ...prev,
      {
        timestamp_seconds: prev.length === 0 ? 0 : prev[prev.length - 1].timestamp_seconds + 30,
        timestamp_label:
          prev.length === 0
            ? "00:00"
            : `${String(Math.floor((prev[prev.length - 1].timestamp_seconds + 30) / 60)).padStart(2, "0")}:${String((prev[prev.length - 1].timestamp_seconds + 30) % 60).padStart(2, "0")}`,
        title: `Chapter ${prev.length + 1}`,
        timing_source: "manual",
      },
    ]);
  };

  if (!backend.reachable) {
    return (
      <Card glass>
        <CardContent className="py-16 text-center space-y-3">
          <AlertTriangle className="h-8 w-8 text-amber-400 mx-auto" aria-hidden="true" />
          <h2 className="text-base font-semibold text-slate-100">Backend offline</h2>
          <p className="text-sm text-slate-400 max-w-md mx-auto">
            Start the FastAPI backend to manage YouTube OAuth credentials, generate video
            metadata, and publish with resumable uploads.
          </p>
        </CardContent>
      </Card>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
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
              href={`/projects/${encodeURIComponent(projectId)}/thumbnail`}
              className="inline-flex items-center gap-1 hover:text-cyan-300 transition-colors"
            >
              <ImageIcon className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Thumbnail Studio</span>
            </Link>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <h2 className="text-xl font-semibold tracking-tight text-slate-100">
              YouTube Content & Publishing Studio
            </h2>
            <StatusIndicator
              tone={
                oauthStatus?.status === "connected"
                  ? "nominal"
                  : oauthStatus?.status === "expired"
                    ? "warning"
                    : "neutral"
              }
              label={
                oauthStatus?.status === "connected"
                  ? "YouTube Connected"
                  : oauthStatus?.status === "setup_required"
                    ? "OAuth Setup Required"
                    : oauthStatus?.status === "expired"
                      ? "Token Expired"
                      : "Channel Not Connected"
              }
            />
          </div>
          <p className="text-xs text-slate-400">
            Generate metadata grounded in your documentary script and rendered timeline, manage
            encrypted backend OAuth credentials, and publish only after explicit confirmation.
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
            onClick={() => void handleGenerateMetadata()}
            disabled={generatingMeta}
          >
            <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{generatingMeta ? "Generating..." : "Generate Metadata"}</span>
          </Button>
          <Button
            size="sm"
            onClick={() => void handlePreparePublish()}
            disabled={preparingPublish || oauthStatus?.status !== "connected"}
          >
            <UploadCloud className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{preparingPublish ? "Preparing..." : "Prepare Publish Review"}</span>
          </Button>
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

      {/* Channel OAuth Connection Card */}
      <Card glass>
        <CardHeader className="pb-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle className="text-base flex items-center gap-2">
                <Youtube className="h-4 w-4 text-red-400" aria-hidden="true" />
                <span>YouTube Channel OAuth 2.0 Connection</span>
              </CardTitle>
              <CardDescription className="text-xs">
                Access & refresh tokens stay encrypted on the backend and are never exposed to GPU
                workers or browser storage.
              </CardDescription>
            </div>
            {oauthStatus?.configured && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => void handleConnectOAuth()}
                disabled={connectingOAuth}
              >
                <Youtube className="h-3.5 w-3.5 text-red-400" aria-hidden="true" />
                <span>
                  {connectingOAuth
                    ? "Redirecting..."
                    : oauthStatus.connected
                      ? "Reconnect / Switch Channel"
                      : "Connect YouTube Channel"}
                </span>
              </Button>
            )}
          </div>
        </CardHeader>
        <CardContent>
          {oauthStatus?.status === "setup_required" ? (
            <div className="rounded-md border border-amber-500/40 bg-amber-950/20 p-4 space-y-2 text-xs">
              <div className="font-semibold text-amber-300 flex items-center gap-1.5">
                <AlertTriangle className="h-4 w-4" aria-hidden="true" />
                <span>Google OAuth Setup Required for Real Publishing</span>
              </div>
              <p className="text-slate-300 leading-relaxed">
                {oauthStatus.setup_instructions ||
                  "Configure YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, and YOUTUBE_REDIRECT_URI in the backend environment, then restart the backend."}
              </p>
              <p className="text-slate-400 font-mono text-[11px]">
                Required scopes: {oauthStatus.required_scopes.join(", ")}
              </p>
            </div>
          ) : oauthStatus && oauthStatus.accounts.length > 0 ? (
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              {oauthStatus.accounts.map((acct) => (
                <div
                  key={acct.connection_id}
                  className="flex items-center justify-between gap-3 rounded-md border border-border bg-slate-950/50 p-3 text-xs"
                >
                  <div className="min-w-0 space-y-1">
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-slate-100 truncate">
                        {acct.channel_title}
                      </span>
                      <StatusIndicator
                        tone={acct.status === "connected" ? "nominal" : "warning"}
                        label={acct.status}
                      />
                    </div>
                    <div className="font-mono text-[11px] text-slate-400">
                      {acct.channel_id} · Refresh token:{" "}
                      {acct.has_refresh_token ? "Encrypted & stored" : "Not present"}
                    </div>
                  </div>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => void handleDisconnect(acct.connection_id)}
                    disabled={disconnectingId === acct.connection_id}
                  >
                    <Unplug className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Disconnect</span>
                  </Button>
                </div>
              ))}
            </div>
          ) : (
            <p className="text-xs text-slate-400">
              No YouTube channel connected yet. Click &quot;Connect YouTube Channel&quot; to
              authorize via Google OAuth 2.0.
            </p>
          )}
        </CardContent>
      </Card>

      {/* Main Grid: Metadata Studio (Left 7) + Publishing Controls & History (Right 5) */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Left: Metadata Generator & Editor */}
        <Card glass className="lg:col-span-7">
          <CardHeader className="pb-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <CardTitle className="text-base">Video Metadata & Chapters</CardTitle>
                <CardDescription className="text-xs">
                  Enforces official YouTube length & character rules (100 char title, 5000 char
                  description, 500 char tags).
                </CardDescription>
              </div>
              {metadata && (
                <span className="font-mono text-[11px] text-slate-400">
                  v{metadata.current_version} ·{" "}
                  {metadata.timing_estimated ? "Script Estimated Chapters" : "Rendered Timeline Chapters"}
                </span>
              )}
            </div>
          </CardHeader>

          <CardContent className="space-y-4">
            {metadata?.disclosure && (
              <div className="rounded border border-slate-700/80 bg-slate-900/60 px-3 py-2 text-[11px] text-slate-300">
                {metadata.disclosure}
              </div>
            )}

            {/* Quick Generate Bar */}
            <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
              <div className="flex-1 space-y-1">
                <Label htmlFor="yt-gen-instructions" className="text-xs">
                  Optional Metadata Generation Angle
                </Label>
                <Input
                  id="yt-gen-instructions"
                  placeholder="e.g. Highlight NASA telemetry findings, keep documentary tone"
                  value={customInstructions}
                  onChange={(e) => setCustomInstructions(e.target.value)}
                />
              </div>
              <Button
                variant="outline"
                size="sm"
                onClick={() => void handleGenerateMetadata()}
                disabled={generatingMeta}
              >
                <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{generatingMeta ? "Generating..." : "Generate Metadata"}</span>
              </Button>
            </div>

            {metadata && metadata.title_suggestions.length > 0 && (
              <div className="space-y-1.5">
                <Label className="text-xs text-slate-400">Title Suggestions (Click to Apply)</Label>
                <div className="flex flex-wrap gap-1.5">
                  {metadata.title_suggestions.map((suggestion, idx) => (
                    <button
                      key={idx}
                      type="button"
                      onClick={() => setDraftTitle(suggestion)}
                      className="rounded border border-border bg-slate-900/70 px-2.5 py-1 text-left text-xs text-slate-200 hover:border-cyan-500/60 hover:text-cyan-200 cursor-pointer"
                    >
                      {suggestion}
                    </button>
                  ))}
                </div>
              </div>
            )}

            <div className="space-y-1.5">
              <div className="flex items-center justify-between text-xs">
                <Label htmlFor="yt-title">Video Title</Label>
                <span
                  className={`font-mono tabular-nums ${
                    draftTitle.length > 100 ? "text-red-400" : "text-slate-400"
                  }`}
                >
                  {draftTitle.length} / 100
                </span>
              </div>
              <Input
                id="yt-title"
                value={draftTitle}
                onChange={(e) => setDraftTitle(e.target.value)}
                placeholder="Compelling documentary title..."
              />
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="yt-category" className="text-xs">
                  YouTube Category
                </Label>
                <Select
                  id="yt-category"
                  value={draftCategoryId}
                  onChange={(e) => setDraftCategoryId(e.target.value)}
                >
                  {YOUTUBE_CATEGORIES.map((cat) => (
                    <option key={cat.id} value={cat.id}>
                      {cat.label}
                    </option>
                  ))}
                </Select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="yt-lang" className="text-xs">
                  Default Language (BCP-47)
                </Label>
                <Input
                  id="yt-lang"
                  value={draftLanguage}
                  onChange={(e) => setDraftLanguage(e.target.value)}
                  placeholder="en"
                />
              </div>
            </div>

            <div className="space-y-1.5">
              <div className="flex items-center justify-between text-xs">
                <Label htmlFor="yt-desc">Description</Label>
                <span
                  className={`font-mono tabular-nums ${
                    draftDescription.length > 5000 ? "text-red-400" : "text-slate-400"
                  }`}
                >
                  {draftDescription.length} / 5000
                </span>
              </div>
              <Textarea
                id="yt-desc"
                rows={6}
                value={draftDescription}
                onChange={(e) => setDraftDescription(e.target.value)}
                placeholder="Video overview, chapter timestamps, and links..."
              />
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <Label htmlFor="yt-tags">Tags (Comma-separated)</Label>
                  <span className="font-mono tabular-nums text-slate-400">
                    {parsedTags.join(",").length} / 500 chars
                  </span>
                </div>
                <Input
                  id="yt-tags"
                  value={draftTagsText}
                  onChange={(e) => setDraftTagsText(e.target.value)}
                  placeholder="documentary, history, space"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="yt-hashtags" className="text-xs">
                  Hashtags
                </Label>
                <Input
                  id="yt-hashtags"
                  value={draftHashtagsText}
                  onChange={(e) => setDraftHashtagsText(e.target.value)}
                  placeholder="#Documentary #Science"
                />
              </div>
            </div>

            {/* Chapters Editor */}
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <Label className="text-xs">
                  Chapters ({draftChapters.length}){" "}
                  <span className="text-slate-500 font-normal">
                    — First chapter must start at 00:00 for YouTube recognition
                  </span>
                </Label>
                <Button variant="outline" size="sm" className="h-7 text-xs" onClick={addChapterRow}>
                  <Plus className="h-3 w-3" aria-hidden="true" />
                  <span>Add Chapter</span>
                </Button>
              </div>
              {draftChapters.length > 0 && (
                <div className="space-y-2 max-h-48 overflow-y-auto rounded border border-border bg-slate-950/40 p-2">
                  {draftChapters.map((ch, idx) => (
                    <div key={idx} className="grid grid-cols-12 gap-2 items-center">
                      <Input
                        className="col-span-3 h-8 font-mono text-xs"
                        value={ch.timestamp_label}
                        onChange={(e) => {
                          const label = e.target.value;
                          const parts = label.split(":").map((n) => Number(n) || 0);
                          const secs =
                            parts.length === 2
                              ? parts[0] * 60 + parts[1]
                              : parts.length === 3
                                ? parts[0] * 3600 + parts[1] * 60 + parts[2]
                                : ch.timestamp_seconds;
                          const next = [...draftChapters];
                          next[idx] = { ...ch, timestamp_label: label, timestamp_seconds: secs };
                          setDraftChapters(next);
                        }}
                      />
                      <Input
                        className="col-span-6 h-8 text-xs"
                        value={ch.title}
                        onChange={(e) => {
                          const next = [...draftChapters];
                          next[idx] = { ...ch, title: e.target.value };
                          setDraftChapters(next);
                        }}
                      />
                      <span className="col-span-2 text-[10px] font-mono text-slate-500 truncate">
                        {ch.timing_source}
                      </span>
                      <Button
                        variant="ghost"
                        size="sm"
                        className="col-span-1 h-8 px-1 text-red-300"
                        onClick={() =>
                          setDraftChapters(draftChapters.filter((_, i) => i !== idx))
                        }
                      >
                        <Trash2 className="h-3 w-3" aria-hidden="true" />
                      </Button>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="yt-pinned" className="text-xs">
                  Pinned Comment Draft
                </Label>
                <Input
                  id="yt-pinned"
                  value={draftPinnedComment}
                  onChange={(e) => setDraftPinnedComment(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="yt-cta" className="text-xs">
                  Version Note
                </Label>
                <Input
                  id="yt-cta"
                  value={draftChangeNote}
                  onChange={(e) => setDraftChangeNote(e.target.value)}
                />
              </div>
            </div>

            {/* Metadata Validation & Checklist */}
            {metadata && (
              <div className="rounded-md border border-border bg-slate-950/50 p-3 space-y-2 text-xs">
                <div className="flex items-center justify-between">
                  <span className="font-medium text-slate-200">YouTube Validation & Readiness</span>
                  <StatusIndicator
                    tone={metadata.validation.valid ? "nominal" : "error"}
                    label={metadata.validation.valid ? "Valid" : "Needs Fix"}
                  />
                </div>
                {metadata.validation.errors.map((err, i) => (
                  <div key={i} className="text-[11px] text-red-300 flex items-center gap-1.5">
                    <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    <span>{err}</span>
                  </div>
                ))}
                {metadata.validation.warnings.map((w, i) => (
                  <div key={i} className="text-[11px] text-amber-300 flex items-center gap-1.5">
                    <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    <span>{w}</span>
                  </div>
                ))}
                <div className="grid grid-cols-1 gap-1 sm:grid-cols-2 pt-1">
                  {metadata.checklist.map((item) => (
                    <div key={item.id} className="flex items-center gap-1.5 text-[11px]">
                      <CheckCircle2
                        className={`h-3.5 w-3.5 shrink-0 ${
                          item.passed ? "text-emerald-400" : "text-slate-600"
                        }`}
                        aria-hidden="true"
                      />
                      <span className={item.passed ? "text-slate-300" : "text-slate-500"}>
                        {item.label}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div className="flex flex-wrap items-center gap-2">
              <Button className="flex-1" onClick={() => void handleSaveMetadata()} disabled={savingMeta}>
                <Save className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{savingMeta ? "Saving..." : "Save Metadata"}</span>
              </Button>
            </div>

            {metadata && metadata.versions.length > 0 && (
              <div className="space-y-1.5 pt-2">
                <Label className="text-xs text-slate-400">Metadata Version History</Label>
                <div className="space-y-1 max-h-36 overflow-y-auto">
                  {metadata.versions.map((ver) => (
                    <div
                      key={ver.version_id}
                      className="flex items-center justify-between gap-2 rounded border border-border bg-slate-950/40 px-2.5 py-1.5 text-xs"
                    >
                      <span className="truncate text-slate-300">
                        v{ver.version_number} · {ver.change_note}
                      </span>
                      <Button
                        variant="outline"
                        size="sm"
                        className="h-6 text-[11px]"
                        onClick={() => void handleRestoreMetaVersion(ver.version_number)}
                        disabled={restoringVersion === ver.version_number}
                      >
                        <RotateCcw className="h-3 w-3" aria-hidden="true" />
                        <span>Restore</span>
                      </Button>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </CardContent>
        </Card>

        {/* Right: Publish Configuration, Live Upload Job & History */}
        <div className="space-y-6 lg:col-span-5">
          <Card glass>
            <CardHeader className="pb-3">
              <CardTitle className="text-base flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 text-emerald-400" aria-hidden="true" />
                <span>Publish Review & Confirmation</span>
              </CardTitle>
              <CardDescription className="text-xs">
                Uploads require explicit review & confirmation. Default visibility is Private.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="space-y-1.5">
                <Label htmlFor="pub-video" className="text-xs">
                  Rendered Video File
                </Label>
                <Select
                  id="pub-video"
                  value={selectedRenderAssetId}
                  onChange={(e) => setSelectedRenderAssetId(e.target.value)}
                >
                  <option value="">Select rendered video...</option>
                  {renderAssets.map((r) => (
                    <option key={r.render_asset_id} value={r.render_asset_id}>
                      {r.profile_id} · {r.width}x{r.height} ({formatBytes(r.file_size_bytes)})
                    </option>
                  ))}
                </Select>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="pub-thumb" className="text-xs">
                  Custom Thumbnail
                </Label>
                <Select
                  id="pub-thumb"
                  value={selectedThumbnailId}
                  onChange={(e) => setSelectedThumbnailId(e.target.value)}
                >
                  <option value="">No custom thumbnail</option>
                  {thumbnails.map((t) => (
                    <option key={t.thumbnail_id} value={t.thumbnail_id}>
                      {t.title} {t.is_approved ? "(Approved)" : ""}
                    </option>
                  ))}
                </Select>
              </div>

              {selectedThumbnailId && (
                <div className="overflow-hidden rounded border border-border bg-black aspect-video max-h-36 flex items-center justify-center">
                  {(() => {
                    const t = thumbnails.find((item) => item.thumbnail_id === selectedThumbnailId);
                    return t?.exported_download_url ? (
                      <img
                        src={resolveMediaUrl(apiBaseUrl, t.exported_download_url)}
                        alt={t.title}
                        className="h-full w-full object-contain"
                      />
                    ) : (
                      <span className="text-xs text-slate-500">Thumbnail preview unavailable</span>
                    );
                  })()}
                </div>
              )}

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div className="space-y-1.5">
                  <Label htmlFor="pub-privacy" className="text-xs">
                    Visibility
                  </Label>
                  <Select
                    id="pub-privacy"
                    value={privacyStatus}
                    onChange={(e) =>
                      setPrivacyStatus(e.target.value as "private" | "unlisted" | "public")
                    }
                  >
                    <option value="private">Private (Recommended Safe Default)</option>
                    <option value="unlisted">Unlisted</option>
                    <option value="public">Public (Immediately Visible)</option>
                  </Select>
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor="pub-playlist" className="text-xs">
                    Playlist (Optional)
                  </Label>
                  <Select
                    id="pub-playlist"
                    value={selectedPlaylistId}
                    onChange={(e) => setSelectedPlaylistId(e.target.value)}
                  >
                    <option value="">None</option>
                    {playlists.map((pl) => (
                      <option key={pl.playlist_id} value={pl.playlist_id}>
                        {pl.title}
                      </option>
                    ))}
                  </Select>
                </div>
              </div>

              {privacyStatus === "public" && (
                <div className="rounded border border-amber-500/50 bg-amber-950/30 p-2.5 text-xs text-amber-200 flex items-start gap-2">
                  <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
                  <span>
                    Warning: Visibility is set to <strong>Public</strong>. Viewers on YouTube will
                    see this video immediately upon upload completion.
                  </span>
                </div>
              )}

              {privacyStatus === "private" && (
                <div className="space-y-1.5">
                  <Label htmlFor="pub-schedule" className="text-xs">
                    Scheduled Publish At (UTC ISO, Optional)
                  </Label>
                  <Input
                    id="pub-schedule"
                    placeholder="2026-12-01T18:00:00Z"
                    value={publishAt}
                    onChange={(e) => setPublishAt(e.target.value)}
                  />
                </div>
              )}

              <div className="flex items-center justify-between text-xs">
                <span className="text-slate-300">Made for Kids (COPPA declaration)</span>
                <Switch checked={madeForKids} onCheckedChange={setMadeForKids} />
              </div>

              <Button
                className="w-full"
                onClick={() => void handlePreparePublish()}
                disabled={preparingPublish || oauthStatus?.status !== "connected"}
              >
                <UploadCloud className="h-3.5 w-3.5" aria-hidden="true" />
                <span>
                  {oauthStatus?.status !== "connected"
                    ? "Connect YouTube Channel First"
                    : preparingPublish
                      ? "Preparing Summary..."
                      : "Review & Publish to YouTube"}
                </span>
              </Button>
            </CardContent>
          </Card>

          {/* Active Upload Job Progress */}
          {activeJob && (
            <Card glass>
              <CardHeader className="pb-2">
                <div className="flex items-center justify-between gap-2">
                  <CardTitle className="text-sm">Latest Upload Job</CardTitle>
                  <StatusIndicator
                    tone={getJobStatusDisplay(activeJob.status).tone}
                    label={activeJob.status}
                  />
                </div>
              </CardHeader>
              <CardContent className="space-y-3 text-xs">
                <div className="font-medium text-slate-200 truncate">{activeJob.title_snapshot}</div>
                <Progress value={activeJob.progress_percent} />
                <div className="flex items-center justify-between font-mono text-[11px] tabular-nums text-slate-400">
                  <span>
                    {formatBytes(activeJob.uploaded_bytes)} / {formatBytes(activeJob.total_bytes)}
                  </span>
                  <span>{activeJob.progress_percent}%</span>
                </div>

                {activeJob.youtube_video_url && (
                  <a
                    href={activeJob.youtube_video_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1.5 text-cyan-300 hover:underline font-mono text-[11px]"
                  >
                    <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>{activeJob.youtube_video_url}</span>
                  </a>
                )}

                {activeJob.error_message && (
                  <p className="text-[11px] text-amber-300">{activeJob.error_message}</p>
                )}

                <div className="flex flex-wrap gap-2">
                  {["failed", "interrupted"].includes(activeJob.status.toLowerCase()) && (
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => void handleRetryUpload(activeJob.upload_job_id)}
                      disabled={retryingJobId === activeJob.upload_job_id}
                    >
                      <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>Retry Video Upload</span>
                    </Button>
                  )}
                  {activeJob.youtube_video_id && !activeJob.thumbnail_uploaded && (
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => void handleRetryThumbnail(activeJob.upload_job_id)}
                      disabled={retryingJobId === activeJob.upload_job_id}
                    >
                      <ImageIcon className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>Retry Thumbnail Upload</span>
                    </Button>
                  )}
                </div>
              </CardContent>
            </Card>
          )}

          {/* Publishing History */}
          <Card glass>
            <CardHeader className="pb-2">
              <CardTitle className="text-sm flex items-center gap-2">
                <ListVideo className="h-4 w-4 text-cyan-400" aria-hidden="true" />
                <span>Publishing Audit History</span>
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2">
              {historyRecords.length === 0 && uploadJobs.length === 0 ? (
                <p className="text-xs text-slate-400">No uploads executed yet for this project.</p>
              ) : (
                <div className="space-y-2 max-h-56 overflow-y-auto">
                  {historyRecords.map((rec) => (
                    <div
                      key={rec.record_id}
                      className="rounded border border-border bg-slate-950/50 p-2.5 text-xs space-y-1"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-medium text-slate-200 truncate">{rec.title}</span>
                        <span className="font-mono text-[10px] uppercase text-emerald-300">
                          {rec.privacy_status}
                        </span>
                      </div>
                      <div className="flex items-center justify-between text-[11px] text-slate-400">
                        <span>{rec.channel_title}</span>
                        <span className="inline-flex items-center gap-1 font-mono">
                          <Clock className="h-3 w-3" aria-hidden="true" />
                          {formatTimestamp(rec.published_at)}
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      </div>

      {/* Explicit Confirmation Modal Before Uploading */}
      <Dialog
        open={Boolean(preparePreview)}
        onOpenChange={(open) => {
          if (!open) {
            setPreparePreview(null);
            setConfirmChecked(false);
          }
        }}
        title="Confirm YouTube Publish"
        description="Verify exact video file, thumbnail, channel destination, and privacy status before starting resumable upload."
        footer={
          <>
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                setPreparePreview(null);
                setConfirmChecked(false);
              }}
            >
              Cancel
            </Button>
            <Button
              size="sm"
              disabled={!confirmChecked || confirmingPublish}
              onClick={() => void handleConfirmPublish()}
            >
              <UploadCloud className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{confirmingPublish ? "Starting Upload..." : "Confirm & Upload to YouTube"}</span>
            </Button>
          </>
        }
      >
        {preparePreview && (
          <div className="space-y-3 text-xs">
            <div className="rounded border border-border bg-slate-950/60 p-3 space-y-1.5">
              <div className="flex justify-between gap-2">
                <span className="text-slate-400">Channel</span>
                <span className="font-medium text-slate-100">{preparePreview.channel_title}</span>
              </div>
              <div className="flex justify-between gap-2">
                <span className="text-slate-400">Title</span>
                <span className="font-medium text-slate-100 truncate max-w-[240px]">
                  {preparePreview.title}
                </span>
              </div>
              <div className="flex justify-between gap-2">
                <span className="text-slate-400">Visibility</span>
                <span className="font-mono uppercase text-cyan-300">
                  {preparePreview.privacy_status}
                </span>
              </div>
              <div className="flex justify-between gap-2">
                <span className="text-slate-400">Video File</span>
                <span className="font-mono text-slate-200">
                  {preparePreview.video_filename} ({formatBytes(preparePreview.video_file_size_bytes)})
                </span>
              </div>
              <div className="flex justify-between gap-2">
                <span className="text-slate-400">Thumbnail</span>
                <span className="text-slate-200">
                  {preparePreview.thumbnail_title ?? "None selected"}
                </span>
              </div>
            </div>

            {preparePreview.warnings.length > 0 && (
              <div className="rounded border border-amber-500/40 bg-amber-950/20 p-2.5 space-y-1 text-amber-200">
                {preparePreview.warnings.map((w, i) => (
                  <div key={i} className="flex items-start gap-1.5">
                    <AlertTriangle className="h-3.5 w-3.5 shrink-0 mt-0.5" aria-hidden="true" />
                    <span>{w}</span>
                  </div>
                ))}
              </div>
            )}

            <label className="flex items-start gap-2 rounded border border-border bg-slate-900/60 p-2.5 cursor-pointer">
              <input
                type="checkbox"
                checked={confirmChecked}
                onChange={(e) => setConfirmChecked(e.target.checked)}
                className="mt-0.5"
              />
              <span className="text-slate-200 leading-relaxed">
                I have reviewed the video metadata, thumbnail, and privacy setting (
                <strong>{preparePreview.privacy_status}</strong>), and authorize uploading to{" "}
                <strong>{preparePreview.channel_title}</strong>.
              </span>
            </label>
          </div>
        )}
      </Dialog>
    </div>
  );
}
