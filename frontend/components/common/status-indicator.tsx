import { CheckCircle2, CircleSlash, AlertTriangle, Loader2 } from "lucide-react";
import { cn } from "@/lib/utils";

export type StatusTone = "nominal" | "warning" | "error" | "neutral" | "loading";

interface StatusIndicatorProps {
  tone: StatusTone;
  label: string;
  className?: string;
}

export function StatusIndicator({ tone, label, className }: StatusIndicatorProps) {
  const toneStyles: Record<StatusTone, string> = {
    nominal: "text-emerald-400",
    warning: "text-amber-400",
    error: "text-red-400",
    neutral: "text-slate-400",
    loading: "text-blue-400",
  };

  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 text-xs font-medium whitespace-nowrap shrink-0",
        toneStyles[tone],
        className
      )}
    >
      {tone === "nominal" && <CheckCircle2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />}
      {tone === "warning" && <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />}
      {tone === "error" && <CircleSlash className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />}
      {tone === "neutral" && <CircleSlash className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />}
      {tone === "loading" && (
        <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin" aria-hidden="true" />
      )}
      <span>{label}</span>
    </span>
  );
}
