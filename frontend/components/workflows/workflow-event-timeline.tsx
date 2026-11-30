"use client";

import { AlertTriangle, CheckCircle2, Info, XCircle } from "lucide-react";
import type { WorkflowEvent } from "@/types/api";

interface WorkflowEventTimelineProps {
  events: WorkflowEvent[];
}

export function WorkflowEventTimeline({ events }: WorkflowEventTimelineProps) {
  if (events.length === 0) {
    return (
      <p className="text-xs text-slate-400 py-4">
        No workflow events recorded yet.
      </p>
    );
  }

  return (
    <div className="space-y-2.5 max-h-[380px] overflow-y-auto pr-1">
      {events.map((ev) => {
        const Icon =
          ev.severity === "error"
            ? XCircle
            : ev.severity === "warning"
              ? AlertTriangle
              : ev.severity === "success"
                ? CheckCircle2
                : Info;
        const iconColor =
          ev.severity === "error"
            ? "text-rose-400"
            : ev.severity === "warning"
              ? "text-amber-400"
              : ev.severity === "success"
                ? "text-emerald-400"
                : "text-cyan-400";

        return (
          <div
            key={ev.event_id}
            className="flex items-start gap-3 rounded-md border border-border bg-[#090D16] p-3 text-xs"
          >
            <Icon className={`h-4 w-4 shrink-0 mt-0.5 ${iconColor}`} aria-hidden="true" />
            <div className="min-w-0 flex-1 space-y-1">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-mono text-[11px] font-medium text-slate-300">
                  {ev.event_type}
                  {ev.stage_type ? ` · ${ev.stage_type}` : ""}
                </span>
                <span className="font-mono text-[11px] text-slate-500 tabular-nums">
                  {new Date(ev.created_at).toLocaleTimeString()}
                </span>
              </div>
              <p className="text-slate-200 break-words">{ev.message}</p>
            </div>
          </div>
        );
      })}
    </div>
  );
}
