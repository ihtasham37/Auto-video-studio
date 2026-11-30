import * as React from "react";
import { cn } from "@/lib/utils";

export interface ProgressProps extends React.HTMLAttributes<HTMLDivElement> {
  value: number;
  tone?: "default" | "success" | "warning" | "error";
}

export function Progress({
  value,
  tone = "default",
  className,
  ...props
}: ProgressProps) {
  const clamped = Math.max(0, Math.min(100, value));
  const barTone: Record<NonNullable<ProgressProps["tone"]>, string> = {
    default: "bg-gradient-to-r from-indigo-500 via-blue-500 to-cyan-400",
    success: "bg-emerald-500",
    warning: "bg-amber-500",
    error: "bg-red-500",
  };

  return (
    <div
      role="progressbar"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={clamped}
      className={cn(
        "h-1.5 w-full overflow-hidden rounded-full bg-slate-800/90",
        className
      )}
      {...props}
    >
      <div
        className={cn("h-full transition-all duration-300 ease-out", barTone[tone])}
        style={{ width: `${clamped}%` }}
      />
    </div>
  );
}
