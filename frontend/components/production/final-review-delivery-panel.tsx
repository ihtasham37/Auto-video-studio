"use client";

import { useState } from "react";
import Link from "next/link";
import {
  CheckCircle2,
  Clapperboard,
  Download,
  ExternalLink,
  FileCheck2,
  HardDrive,
  RotateCcw,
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
import { Textarea } from "@/components/ui/textarea";
import {
  BackendRequestError,
  createProjectCheckpoint,
  decideWorkflowApprovalApi,
} from "@/lib/api-client";
import { formatBytes, formatTimestamp } from "@/lib/formatters";
import type {
  EditorWorkspace,
  ThumbnailWorkspace,
  WorkflowExecution,
  YouTubeMetadata,
  YouTubeOAuthStatus,
} from "@/types/api";

interface FinalReviewDeliveryPanelProps {
  apiBaseUrl: string;
  projectId: string;
  editorWorkspace: EditorWorkspace | null;
  thumbnailWorkspace: ThumbnailWorkspace | null;
  youtubeMetadata: YouTubeMetadata | null;
  youtubeOAuth: YouTubeOAuthStatus | null;
  activeWorkflow: WorkflowExecution | null;
  onRefresh: () => Promise<void>;
  pushToast: (title: string, message: string, tone?: "info" | "success" | "error") => void;
}

function resolveDownloadUrl(apiBaseUrl: string, path: string): string {
  if (path.startsWith("http://") || path.startsWith("https://")) return path;
  const cleanBase = apiBaseUrl.replace(/\/+$/, "");
  return `${cleanBase}${path.startsWith("/") ? "" : "/"}${path}`;
}

export function FinalReviewDeliveryPanel({
  apiBaseUrl,
  projectId,
  editorWorkspace,
  thumbnailWorkspace,
  youtubeMetadata,
  youtubeOAuth,
  activeWorkflow,
  onRefresh,
  pushToast,
}: FinalReviewDeliveryPanelProps) {
  const [busy, setBusy] = useState(false);
  const [revisionDialogOpen, setRevisionDialogOpen] = useState(false);
  const [revisionNotes, setRevisionNotes] = useState("");

  const latestRender = editorWorkspace?.render_assets[0] ?? null;
  const approvedThumbnail =
    thumbnailWorkspace?.designs.find(
      (d) => d.thumbnail_id === thumbnailWorkspace.approved_thumbnail_id
    ) ??
    thumbnailWorkspace?.designs[0] ??
    null;

  const finalApprovalGate = (activeWorkflow?.approvals ?? []).find(
    (a) =>
      a.status.toLowerCase() === "pending" &&
      (a.stage_type === "editor" || a.stage_type === "youtube_publish")
  );

  const handleApproveFinalVideo = async () => {
    setBusy(true);
    try {
      await createProjectCheckpoint(apiBaseUrl, projectId, {
        checkpoint_name: "final-video-approved",
        stage_name: "editor",
        progress: 95,
      });
      if (finalApprovalGate) {
        await decideWorkflowApprovalApi(
          apiBaseUrl,
          finalApprovalGate.approval_id,
          "approve",
          "Final master video approved in Review & Delivery console."
        );
      }
      pushToast(
        "Final video approved",
        "Created 'final-video-approved' checkpoint preserving all render exports.",
        "success"
      );
      await onRefresh();
    } catch (error) {
      pushToast(
        "Approval failed",
        error instanceof BackendRequestError ? error.message : "Request failed.",
        "error"
      );
    } finally {
      setBusy(false);
    }
  };

  const handleRequestChanges = async () => {
    setBusy(true);
    try {
      if (finalApprovalGate) {
        await decideWorkflowApprovalApi(
          apiBaseUrl,
          finalApprovalGate.approval_id,
          "revision",
          revisionNotes || "Revision requested from Final Review console."
        );
      } else {
        await createProjectCheckpoint(apiBaseUrl, projectId, {
          checkpoint_name: "final-review-revision-requested",
          stage_name: "editor",
        });
      }
      setRevisionDialogOpen(false);
      setRevisionNotes("");
      pushToast(
        "Revision requested",
        "Recorded revision request while preserving existing project files.",
        "info"
      );
      await onRefresh();
    } catch (error) {
      pushToast(
        "Revision request failed",
        error instanceof BackendRequestError ? error.message : "Request failed.",
        "error"
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Rendered Video Player & Diagnostic Verification */}
      <Card glass>
        <CardHeader className="pb-3">
          <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
            <div>
              <CardTitle className="text-base flex items-center gap-2">
                <FileCheck2 className="h-4 w-4 text-cyan-400" aria-hidden="true" />
                <span>Final Video Review & Delivery Console</span>
              </CardTitle>
              <CardDescription className="text-xs mt-1">
                Inspect rendered MP4 quality, subtitle/audio tracks, approved
                thumbnail, and choose local vault export or explicit YouTube
                upload.
              </CardDescription>
            </div>

            <div className="flex flex-wrap items-center gap-2 shrink-0">
              <Button
                type="button"
                size="sm"
                disabled={busy || !latestRender}
                onClick={() => void handleApproveFinalVideo()}
                className="whitespace-nowrap shrink-0"
              >
                <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Approve Final Video</span>
              </Button>

              {latestRender && (
                <a
                  href={resolveDownloadUrl(apiBaseUrl, latestRender.download_url)}
                  download
                >
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="whitespace-nowrap shrink-0"
                  >
                    <Download className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Download Video</span>
                  </Button>
                </a>
              )}

              <Link href={`/projects/${encodeURIComponent(projectId)}/youtube`}>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="whitespace-nowrap shrink-0"
                >
                  <Youtube className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Upload to YouTube</span>
                </Button>
              </Link>

              <Link href={`/projects/${encodeURIComponent(projectId)}/editor`}>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="whitespace-nowrap shrink-0"
                >
                  <Clapperboard className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Return to Editor</span>
                </Button>
              </Link>

              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={busy}
                onClick={() => setRevisionDialogOpen(true)}
                className="whitespace-nowrap shrink-0"
              >
                <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Request Changes</span>
              </Button>
            </div>
          </div>
        </CardHeader>

        <CardContent>
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
            {/* Master MP4 Video Player */}
            <div className="lg:col-span-7 space-y-3">
              {latestRender ? (
                <div className="space-y-3">
                  <video
                    controls
                    preload="metadata"
                    src={resolveDownloadUrl(
                      apiBaseUrl,
                      latestRender.download_url
                    )}
                    className="w-full aspect-video rounded-lg border border-border bg-black"
                  />
                  <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4 text-xs font-mono tabular-nums">
                    <div className="rounded border border-border bg-[#0A0E17] p-2.5">
                      <dt className="text-slate-500">Resolution / FPS</dt>
                      <dd className="text-slate-100 mt-0.5">
                        {latestRender.width}x{latestRender.height} @{" "}
                        {latestRender.fps}fps
                      </dd>
                    </div>
                    <div className="rounded border border-border bg-[#0A0E17] p-2.5">
                      <dt className="text-slate-500">Codecs</dt>
                      <dd className="text-slate-200 mt-0.5">
                        {latestRender.video_codec ?? "H.264"} /{" "}
                        {latestRender.audio_codec ?? "AAC"}
                      </dd>
                    </div>
                    <div className="rounded border border-border bg-[#0A0E17] p-2.5">
                      <dt className="text-slate-500">File Size</dt>
                      <dd className="text-slate-200 mt-0.5">
                        {formatBytes(latestRender.file_size_bytes)}
                      </dd>
                    </div>
                    <div className="rounded border border-border bg-[#0A0E17] p-2.5">
                      <dt className="text-slate-500">ffprobe Validation</dt>
                      <dd
                        className={
                          latestRender.validated
                            ? "text-emerald-400 mt-0.5"
                            : "text-amber-300 mt-0.5"
                        }
                      >
                        {latestRender.validated ? "Verified" : "Unverified"}
                      </dd>
                    </div>
                  </dl>
                </div>
              ) : (
                <div className="flex aspect-video flex-col items-center justify-center rounded-lg border border-dashed border-slate-700 bg-[#080B12] p-6 text-center space-y-3">
                  <Clapperboard
                    className="h-8 w-8 text-slate-500"
                    aria-hidden="true"
                  />
                  <p className="text-sm font-medium text-slate-200">
                    No final MP4 render produced yet
                  </p>
                  <p className="text-xs text-slate-400 max-w-sm">
                    Build the timeline and run FFmpeg Final Render in Video
                    Editor to inspect your exported video here.
                  </p>
                  <Link
                    href={`/projects/${encodeURIComponent(projectId)}/editor`}
                  >
                    <Button size="sm" variant="outline">
                      Open Video Editor
                    </Button>
                  </Link>
                </div>
              )}
            </div>

            {/* Thumbnail Preview, Subtitles & Delivery Readiness */}
            <div className="lg:col-span-5 space-y-4 text-xs">
              <div className="rounded-lg border border-border bg-[#0A0E17] p-4 space-y-2.5">
                <div className="flex items-center justify-between">
                  <h4 className="font-semibold text-slate-200">
                    Approved Thumbnail Cover
                  </h4>
                  <Link
                    href={`/projects/${encodeURIComponent(projectId)}/thumbnail`}
                    className="text-cyan-300 hover:underline inline-flex items-center gap-1"
                  >
                    <span>Thumbnail Studio</span>
                    <ExternalLink className="h-3 w-3" aria-hidden="true" />
                  </Link>
                </div>

                {approvedThumbnail?.exported_download_url ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={resolveDownloadUrl(
                      apiBaseUrl,
                      approvedThumbnail.exported_download_url
                    )}
                    alt={approvedThumbnail.title}
                    className="w-full aspect-video rounded border border-border object-cover"
                  />
                ) : (
                  <div className="flex h-32 items-center justify-center rounded border border-dashed border-slate-700 text-slate-500">
                    No exported thumbnail selected
                  </div>
                )}
              </div>

              <div className="rounded-lg border border-border bg-[#0A0E17] p-4 space-y-2">
                <h4 className="font-semibold text-slate-200">
                  Audio, Subtitle & Publishing Checklist
                </h4>
                <dl className="space-y-1.5 text-slate-300">
                  <div className="flex justify-between gap-2">
                    <dt className="text-slate-500">Subtitle Mode</dt>
                    <dd className="font-mono">
                      {latestRender?.subtitle_mode ??
                        editorWorkspace?.timeline?.subtitle_mode ??
                        "Not configured"}
                    </dd>
                  </div>
                  <div className="flex justify-between gap-2">
                    <dt className="text-slate-500">Audio Included</dt>
                    <dd>
                      {latestRender
                        ? latestRender.has_audio
                          ? "Yes"
                          : "No audio stream"
                        : "Not reported"}
                    </dd>
                  </div>
                  <div className="flex justify-between gap-2">
                    <dt className="text-slate-500">YouTube OAuth</dt>
                    <dd>
                      {youtubeOAuth?.connected
                        ? `Connected (${youtubeOAuth.accounts[0]?.channel_title ?? "Channel"})`
                        : youtubeOAuth?.status ?? "Disconnected"}
                    </dd>
                  </div>
                  <div className="flex justify-between gap-2">
                    <dt className="text-slate-500">YouTube Metadata</dt>
                    <dd>
                      {youtubeMetadata?.validation.valid
                        ? "Validated"
                        : youtubeMetadata
                          ? "Needs review"
                          : "Not generated"}
                    </dd>
                  </div>
                  {latestRender && (
                    <div className="flex justify-between gap-2">
                      <dt className="text-slate-500">Rendered At</dt>
                      <dd className="font-mono tabular-nums">
                        {formatTimestamp(latestRender.created_at)}
                      </dd>
                    </div>
                  )}
                </dl>
              </div>

              <div className="rounded-lg border border-border bg-[#0A0E17] p-3 flex items-start gap-2.5 text-slate-300">
                <HardDrive
                  className="h-4 w-4 text-indigo-300 shrink-0 mt-0.5"
                  aria-hidden="true"
                />
                <span>
                  Project renders, subtitles, and thumbnails remain saved in
                  persistent project storage. Requesting changes never deletes
                  existing files.
                </span>
              </div>
            </div>
          </div>
        </CardContent>
      </Card>

      {/* Request Changes Dialog */}
      <Dialog
        open={revisionDialogOpen}
        onOpenChange={setRevisionDialogOpen}
        title="Request Changes on Final Render"
        description="Log revision feedback for the editor or downstream stage without deleting existing exports."
        footer={
          <>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setRevisionDialogOpen(false)}
            >
              Cancel
            </Button>
            <Button
              type="button"
              size="sm"
              disabled={busy}
              onClick={() => void handleRequestChanges()}
            >
              Submit Revision Request
            </Button>
          </>
        }
      >
        <Textarea
          rows={3}
          value={revisionNotes}
          onChange={(e) => setRevisionNotes(e.target.value)}
          placeholder="Describe audio sync tweaks, subtitle adjustments, or scene replacements needed..."
          className="text-xs"
        />
      </Dialog>
    </div>
  );
}
