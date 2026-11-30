"use client";

import { useState } from "react";
import { AlertTriangle, CheckCircle2, Play, ShieldAlert, XCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import type { WorkflowApproval } from "@/types/api";

interface WorkflowApprovalDialogProps {
  approvals: WorkflowApproval[];
  busy: boolean;
  onDecide: (
    approvalId: string,
    action: "approve" | "reject" | "revision",
    notes: string
  ) => void;
}

export function WorkflowApprovalDialog({
  approvals,
  busy,
  onDecide,
}: WorkflowApprovalDialogProps) {
  const [notesById, setNotesById] = useState<Record<string, string>>({});

  if (approvals.length === 0) {
    return null;
  }

  return (
    <Card glass className="border-amber-500/40 bg-amber-500/[0.04]">
      <CardHeader className="pb-3">
        <div className="flex items-center gap-2">
          <ShieldAlert className="h-4 w-4 text-amber-400" aria-hidden="true" />
          <CardTitle className="text-sm text-amber-200">
            Human Approval Gates Pending ({approvals.length})
          </CardTitle>
        </div>
        <CardDescription className="text-xs text-amber-200/80">
          Approvals are never inferred automatically. Review artifacts below before advancing.
        </CardDescription>
      </CardHeader>

      <CardContent className="space-y-4">
        {approvals.map((app) => {
          const isPublish = app.stage_type === "youtube_publish";
          const noteVal = notesById[app.approval_id] ?? "";
          const snapEntries = Object.entries(app.artifact_snapshot || {});

          return (
            <div
              key={app.approval_id}
              className="rounded-lg border border-amber-500/30 bg-[#0B101B] p-4 space-y-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <p className="text-sm font-semibold text-slate-100">
                    {isPublish
                      ? "Confirm YouTube Video Upload"
                      : `Approval Required: ${app.stage_type.replaceAll("_", " ")}`}
                  </p>
                  <p className="text-xs text-slate-300 mt-0.5">{app.prompt_message}</p>
                </div>
                <span className="font-mono text-xs text-slate-400 tabular-nums">
                  Requested {new Date(app.requested_at).toLocaleTimeString()}
                </span>
              </div>

              {isPublish && (
                <div className="rounded border border-rose-500/30 bg-rose-500/10 p-2.5 text-xs text-rose-200 flex items-start gap-2">
                  <AlertTriangle className="h-4 w-4 text-rose-400 shrink-0 mt-0.5" aria-hidden="true" />
                  <span>
                    Confirming will authorize Phase 10&apos;s resumable YouTube Data API upload using your connected OAuth channel.
                  </span>
                </div>
              )}

              {snapEntries.length > 0 && (
                <dl className="grid grid-cols-1 gap-2 rounded border border-border bg-[#070B13] p-3 text-xs sm:grid-cols-2 lg:grid-cols-3">
                  {snapEntries.map(([k, v]) => (
                    <div key={k} className="min-w-0">
                      <dt className="text-slate-500 font-mono text-[11px]">{k}</dt>
                      <dd className="text-slate-200 truncate font-mono text-xs">
                        {typeof v === "object" ? JSON.stringify(v) : String(v ?? "—")}
                      </dd>
                    </div>
                  ))}
                </dl>
              )}

              <div className="space-y-1.5">
                <Label htmlFor={`note-${app.approval_id}`} className="text-xs text-slate-400">
                  Operator Decision Notes (Optional)
                </Label>
                <Textarea
                  id={`note-${app.approval_id}`}
                  rows={2}
                  value={noteVal}
                  onChange={(e) =>
                    setNotesById((prev) => ({
                      ...prev,
                      [app.approval_id]: e.target.value,
                    }))
                  }
                  placeholder="Optional review note or revision instructions..."
                />
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <Button
                  size="sm"
                  disabled={busy}
                  onClick={() => onDecide(app.approval_id, "approve", noteVal)}
                >
                  <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{isPublish ? "Confirm & Publish to YouTube" : "Approve & Continue"}</span>
                </Button>

                {!isPublish && (
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={busy}
                    onClick={() => onDecide(app.approval_id, "revision", noteVal)}
                  >
                    <Play className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Request Revision</span>
                  </Button>
                )}

                <Button
                  variant="destructive"
                  size="sm"
                  disabled={busy}
                  onClick={() => onDecide(app.approval_id, "reject", noteVal)}
                >
                  <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Reject</span>
                </Button>
              </div>
            </div>
          );
        })}
      </CardContent>
    </Card>
  );
}
