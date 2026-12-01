"use client";

import { Check, Film, Layers, Lock, Sparkles, Video } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  PRODUCTION_MODE_SPECS,
  type ProductionModeSpec,
} from "@/lib/production-modes";
import { ProductionMode } from "@/types/api";

interface ModeSelectionCardsProps {
  selectedMode: ProductionMode;
  onSelectMode: (mode: ProductionMode) => void;
  lockedMode?: ProductionMode | null;
  compact?: boolean;
}

function ModeVisualPreview({ spec }: { spec: ProductionModeSpec }) {
  if (spec.id === ProductionMode.AI_VIDEO) {
    return (
      <div className="relative h-32 w-full overflow-hidden rounded-md border border-white/10 bg-[#090D18] p-3">
        <div
          aria-hidden="true"
          className="absolute inset-0 bg-[radial-gradient(circle_at_25%_20%,rgba(91,108,255,0.28),transparent_60%)]"
        />
        <div className="relative flex h-full flex-col justify-between">
          <div className="flex items-center justify-between text-[11px] font-mono text-indigo-200/90">
            <span>{spec.code} · 19 Stages</span>
            <span>I2V Motion</span>
          </div>
          <svg
            viewBox="0 0 280 56"
            className="w-full h-14 text-indigo-300"
            aria-hidden="true"
          >
            <rect
              x="4"
              y="10"
              width="52"
              height="36"
              rx="4"
              fill="#11182D"
              stroke="currentColor"
              strokeOpacity="0.45"
            />
            <circle cx="30" cy="24" r="7" fill="currentColor" fillOpacity="0.28" />
            <path
              d="M16 40c4-6 24-6 28 0"
              stroke="currentColor"
              strokeWidth="1.5"
              fill="none"
            />
            <path
              d="M62 28h32"
              stroke="currentColor"
              strokeDasharray="3 3"
              strokeOpacity="0.7"
            />
            <rect
              x="100"
              y="10"
              width="66"
              height="36"
              rx="4"
              fill="#131B33"
              stroke="currentColor"
              strokeOpacity="0.65"
            />
            <path
              d="M112 34c10-14 20 8 30-10 6-9 10-4 14 6"
              stroke="#22D3EE"
              strokeWidth="2"
              fill="none"
            />
            <path
              d="M172 28h28"
              stroke="currentColor"
              strokeDasharray="3 3"
              strokeOpacity="0.7"
            />
            <rect
              x="206"
              y="10"
              width="70"
              height="36"
              rx="4"
              fill="#151E38"
              stroke="#22D3EE"
              strokeOpacity="0.7"
            />
            <polygon points="236,20 250,28 236,36" fill="#22D3EE" fillOpacity="0.8" />
          </svg>
          <div className="flex items-center justify-between text-[11px] text-slate-400">
            <span>Portrait + Scene Stills</span>
            <span>LTX-Video Clips</span>
          </div>
        </div>
      </div>
    );
  }

  if (spec.id === ProductionMode.AI_CINEMATIC) {
    return (
      <div className="relative h-32 w-full overflow-hidden rounded-md border border-white/10 bg-[#081018] p-3">
        <div
          aria-hidden="true"
          className="absolute inset-0 bg-[radial-gradient(circle_at_75%_25%,rgba(34,211,238,0.22),transparent_60%)]"
        />
        <div className="relative flex h-full flex-col justify-between">
          <div className="flex items-center justify-between text-[11px] font-mono text-cyan-200/90">
            <span>{spec.code} · 18 Stages</span>
            <span>Hero + Ken Burns</span>
          </div>
          <svg
            viewBox="0 0 280 56"
            className="w-full h-14 text-cyan-300"
            aria-hidden="true"
          >
            <rect
              x="6"
              y="8"
              width="82"
              height="40"
              rx="4"
              fill="#0E1A26"
              stroke="currentColor"
              strokeOpacity="0.65"
            />
            <rect
              x="18"
              y="15"
              width="58"
              height="26"
              rx="2"
              fill="none"
              stroke="currentColor"
              strokeDasharray="3 2"
              strokeOpacity="0.65"
            />
            <path d="M98 28h24" stroke="currentColor" strokeOpacity="0.55" />
            <rect
              x="126"
              y="8"
              width="66"
              height="40"
              rx="4"
              fill="#102130"
              stroke="#5B6CFF"
              strokeOpacity="0.7"
            />
            <text
              x="159"
              y="31"
              textAnchor="middle"
              fill="#E2E8F0"
              fontSize="9"
              fontFamily="monospace"
            >
              HERO AI
            </text>
            <path d="M198 28h20" stroke="currentColor" strokeOpacity="0.55" />
            <rect
              x="222"
              y="8"
              width="52"
              height="40"
              rx="4"
              fill="#0D1924"
              stroke="currentColor"
              strokeOpacity="0.5"
            />
            <path
              d="M232 36l10-16 8 10 6-6 8 12"
              stroke="currentColor"
              strokeWidth="1.5"
              fill="none"
            />
          </svg>
          <div className="flex items-center justify-between text-[11px] text-slate-400">
            <span>FFmpeg Pan & Zoom</span>
            <span>Selective LTX-Video</span>
          </div>
        </div>
      </div>
    );
  }

  if (spec.id === ProductionMode.STOCK_VIDEO) {
    return (
      <div className="relative h-32 w-full overflow-hidden rounded-md border border-white/10 bg-[#081310] p-3">
        <div
          aria-hidden="true"
          className="absolute inset-0 bg-[radial-gradient(circle_at_30%_30%,rgba(16,185,129,0.2),transparent_60%)]"
        />
        <div className="relative flex h-full flex-col justify-between">
          <div className="flex items-center justify-between text-[11px] font-mono text-emerald-200/90">
            <span>{spec.code} · 17 Stages</span>
            <span>Zero Visual GPU</span>
          </div>
          <svg
            viewBox="0 0 280 56"
            className="w-full h-14 text-emerald-300"
            aria-hidden="true"
          >
            <rect
              x="6"
              y="10"
              width="78"
              height="36"
              rx="4"
              fill="#0D1E18"
              stroke="currentColor"
              strokeOpacity="0.6"
            />
            <rect
              x="92"
              y="10"
              width="78"
              height="36"
              rx="4"
              fill="#0D1E18"
              stroke="currentColor"
              strokeOpacity="0.6"
            />
            <rect
              x="178"
              y="10"
              width="96"
              height="36"
              rx="4"
              fill="#10271F"
              stroke="currentColor"
              strokeOpacity="0.8"
            />
            <text
              x="45"
              y="31"
              textAnchor="middle"
              fill="#A7F3D0"
              fontSize="9"
              fontFamily="monospace"
            >
              PEXELS
            </text>
            <text
              x="131"
              y="31"
              textAnchor="middle"
              fill="#A7F3D0"
              fontSize="9"
              fontFamily="monospace"
            >
              PIXABAY
            </text>
            <text
              x="226"
              y="31"
              textAnchor="middle"
              fill="#ECFDF5"
              fontSize="9"
              fontFamily="monospace"
            >
              FFMPEG EDIT
            </text>
          </svg>
          <div className="flex items-center justify-between text-[11px] text-slate-400">
            <span>Real-World Stock Clips</span>
            <span>Licensed & Attributed</span>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="relative h-32 w-full overflow-hidden rounded-md border border-white/10 bg-[#13100A] p-3">
      <div
        aria-hidden="true"
        className="absolute inset-0 bg-[radial-gradient(circle_at_70%_25%,rgba(245,158,11,0.22),transparent_60%)]"
      />
      <div className="relative flex h-full flex-col justify-between">
        <div className="flex items-center justify-between text-[11px] font-mono text-amber-200/90">
          <span>{spec.code} · 20 Stages</span>
          <span>Dual Pipeline</span>
        </div>
        <svg
          viewBox="0 0 280 56"
          className="w-full h-14 text-amber-300"
          aria-hidden="true"
        >
          <rect
            x="6"
            y="8"
            width="84"
            height="17"
            rx="3"
            fill="#1D170E"
            stroke="#5B6CFF"
            strokeOpacity="0.7"
          />
          <rect
            x="6"
            y="31"
            width="84"
            height="17"
            rx="3"
            fill="#0F1C17"
            stroke="#10B981"
            strokeOpacity="0.7"
          />
          <text
            x="48"
            y="19"
            textAnchor="middle"
            fill="#C7D2FE"
            fontSize="8"
            fontFamily="monospace"
          >
            AI CHARACTER
          </text>
          <text
            x="48"
            y="42"
            textAnchor="middle"
            fill="#A7F3D0"
            fontSize="8"
            fontFamily="monospace"
          >
            STOCK B-ROLL
          </text>
          <path d="M94 17h32v11h18" stroke="currentColor" strokeOpacity="0.7" fill="none" />
          <path d="M94 39h32V28h18" stroke="currentColor" strokeOpacity="0.7" fill="none" />
          <rect
            x="148"
            y="12"
            width="126"
            height="32"
            rx="4"
            fill="#1F190F"
            stroke="currentColor"
            strokeOpacity="0.75"
          />
          <text
            x="211"
            y="31"
            textAnchor="middle"
            fill="#FEF3C7"
            fontSize="9"
            fontFamily="monospace"
          >
            UNIFIED MASTER SYNC
          </text>
        </svg>
        <div className="flex items-center justify-between text-[11px] text-slate-400">
          <span>AI Cast Continuity</span>
          <span>Real-World B-Roll</span>
        </div>
      </div>
    </div>
  );
}

function ModeIcon({ mode }: { mode: ProductionMode }) {
  switch (mode) {
    case ProductionMode.AI_VIDEO:
      return <Video className="h-4 w-4 text-indigo-300" aria-hidden="true" />;
    case ProductionMode.AI_CINEMATIC:
      return <Sparkles className="h-4 w-4 text-cyan-300" aria-hidden="true" />;
    case ProductionMode.STOCK_VIDEO:
      return <Film className="h-4 w-4 text-emerald-300" aria-hidden="true" />;
    case ProductionMode.HYBRID:
      return <Layers className="h-4 w-4 text-amber-300" aria-hidden="true" />;
  }
}

export function ModeSelectionCards({
  selectedMode,
  onSelectMode,
  lockedMode = null,
  compact = false,
}: ModeSelectionCardsProps) {
  return (
    <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
      {PRODUCTION_MODE_SPECS.map((spec) => {
        const isSelected = selectedMode === spec.id;
        const isLockedOther = Boolean(lockedMode && lockedMode !== spec.id);
        const isLockedThis = Boolean(lockedMode && lockedMode === spec.id);

        return (
          <div
            key={spec.id}
            className={`flex flex-col justify-between rounded-lg border p-5 transition-colors ${
              isSelected
                ? `${spec.accentBorderClass} bg-[#111726]`
                : "border-border bg-[#0C101A] hover:border-slate-700"
            } ${isLockedOther ? "opacity-65" : ""}`}
          >
            <div className="space-y-4">
              <ModeVisualPreview spec={spec} />

              <div className="space-y-1.5">
                <div className="flex items-center justify-between gap-3">
                  <div className="flex items-center gap-2 min-w-0">
                    <ModeIcon mode={spec.id} />
                    <h3 className="text-base font-semibold text-slate-100 truncate">
                      {spec.label}
                    </h3>
                  </div>
                  <span className="font-mono text-xs text-slate-400 tabular-nums whitespace-nowrap shrink-0">
                    {spec.code} · {spec.stages.length} stages
                  </span>
                </div>

                <p className="text-sm font-medium text-slate-200">{spec.tagline}</p>
                {!compact && (
                  <p className="text-xs text-slate-400 leading-relaxed">
                    {spec.description}
                  </p>
                )}
              </div>

              <div className="border-t border-border pt-3 space-y-2 text-xs">
                <div>
                  <span className="text-slate-500 block">Workflow Overview</span>
                  <span className="text-slate-200 font-mono text-[11px] leading-relaxed">
                    {spec.workflowOverview}
                  </span>
                </div>

                <dl className="grid grid-cols-1 gap-2 sm:grid-cols-2 pt-1">
                  <div>
                    <dt className="text-slate-500">Visual Generation Method</dt>
                    <dd className="text-slate-200 mt-0.5 leading-snug">
                      {spec.visualGenerationMethod}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">AI Video Models</dt>
                    <dd className="text-slate-200 mt-0.5 leading-snug">
                      {spec.usesAiVideoModels ? "Yes (LTX-Video)" : "No (Disabled)"}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">AI Models Required</dt>
                    <dd className="text-slate-300 mt-0.5 leading-snug">
                      {spec.aiModelsRequired}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Stock Footage Usage</dt>
                    <dd className="text-slate-200 mt-0.5 leading-snug">
                      {spec.stockFootageUsage}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">GPU Usage Category</dt>
                    <dd className="text-slate-200 mt-0.5 leading-snug">
                      {spec.gpuUsageCategory}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Processing Complexity</dt>
                    <dd className="font-mono text-slate-200 mt-0.5">
                      {spec.processingComplexity}
                    </dd>
                  </div>
                </dl>
              </div>

              <div className="border-t border-border pt-3 space-y-1.5">
                <p className="text-xs font-medium text-slate-300">Main Advantages</p>
                <ul className="space-y-1 text-xs text-slate-400">
                  {spec.mainAdvantages.map((adv) => (
                    <li key={adv} className="flex items-start gap-2">
                      <Check
                        className={`h-3.5 w-3.5 shrink-0 mt-0.5 ${spec.accentTextClass}`}
                        aria-hidden="true"
                      />
                      <span>{adv}</span>
                    </li>
                  ))}
                </ul>
              </div>
            </div>

            <div className="pt-4 mt-4 border-t border-border flex items-center justify-between gap-3">
              <span className="text-[11px] text-slate-500">
                {isLockedThis
                  ? "Locked for this project"
                  : isLockedOther
                    ? "Mode locked on project"
                    : "Locks permanently on project creation"}
              </span>
              <Button
                type="button"
                size="sm"
                variant={isSelected ? "default" : "outline"}
                disabled={isLockedOther}
                onClick={() => onSelectMode(spec.id)}
                className="whitespace-nowrap shrink-0"
              >
                {isLockedThis ? (
                  <>
                    <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Locked Mode</span>
                  </>
                ) : isSelected ? (
                  <>
                    <Check className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Selected Mode</span>
                  </>
                ) : (
                  <span>Select Mode</span>
                )}
              </Button>
            </div>
          </div>
        );
      })}
    </div>
  );
}
