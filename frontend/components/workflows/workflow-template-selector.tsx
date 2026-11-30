"use client";

import { useEffect, useState } from "react";
import { AlertTriangle, BookmarkPlus, CheckCircle2, Play, ShieldCheck } from "lucide-react";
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
import type {
  WorkflowDefinition,
  WorkflowStartPayload,
  WorkflowTemplate,
  WorkflowValidationResult,
} from "@/types/api";

interface WorkflowTemplateSelectorProps {
  templates: WorkflowTemplate[];
  definitions: WorkflowDefinition[];
  selectedProjectId: string;
  busy: boolean;
  validation: WorkflowValidationResult | null;
  onValidate: (payload: WorkflowStartPayload) => void;
  onStart: (payload: WorkflowStartPayload) => void;
  onSaveDefinition: (
    payload: WorkflowStartPayload & { project_id?: string | null; name: string; description?: string }
  ) => void;
}

export function WorkflowTemplateSelector({
  templates,
  definitions,
  selectedProjectId,
  busy,
  validation,
  onValidate,
  onStart,
  onSaveDefinition,
}: WorkflowTemplateSelectorProps) {
  const [selectedTemplateKey, setSelectedTemplateKey] = useState("complete_production");
  const [selectedDefinitionId, setSelectedDefinitionId] = useState("");
  const [customName, setCustomName] = useState("Complete Documentary Production");
  const [enabledStages, setEnabledStages] = useState<string[]>([
    "script",
    "voice",
    "visual",
    "editor",
    "thumbnail",
    "youtube_metadata",
  ]);
  const [approvalStages, setApprovalStages] = useState<string[]>(["youtube_publish"]);
  const [includeYouTubePublish, setIncludeYouTubePublish] = useState(false);
  const [maxParallelTasks, setMaxParallelTasks] = useState(2);

  const activeTemplate =
    templates.find((t) => t.template_key === selectedTemplateKey) ?? templates[0];

  useEffect(() => {
    if (!activeTemplate || selectedDefinitionId) return;
    setCustomName(activeTemplate.name);
    setEnabledStages(
      activeTemplate.stages.filter((s) => s.enabled).map((s) => s.stage_type)
    );
    setApprovalStages(
      activeTemplate.stages.filter((s) => s.approval_required).map((s) => s.stage_type)
    );
    setMaxParallelTasks(activeTemplate.max_parallel_tasks);
    setIncludeYouTubePublish(
      activeTemplate.stages.some((s) => s.stage_type === "youtube_publish" && s.enabled)
    );
  }, [activeTemplate, selectedDefinitionId]);

  const toggleStage = (stageType: string) => {
    setSelectedDefinitionId("");
    setEnabledStages((prev) =>
      prev.includes(stageType)
        ? prev.filter((s) => s !== stageType)
        : [...prev, stageType]
    );
  };

  const toggleApproval = (stageType: string) => {
    if (stageType === "youtube_publish") return; // Always requires explicit human confirmation
    setSelectedDefinitionId("");
    setApprovalStages((prev) =>
      prev.includes(stageType)
        ? prev.filter((s) => s !== stageType)
        : [...prev, stageType]
    );
  };

  const buildPayload = (): WorkflowStartPayload => {
    if (selectedDefinitionId) {
      return {
        definition_id: selectedDefinitionId,
        template_key: selectedTemplateKey,
        max_parallel_tasks: maxParallelTasks,
      };
    }
    const finalEnabled = includeYouTubePublish
      ? Array.from(new Set([...enabledStages, "youtube_publish"]))
      : enabledStages.filter((s) => s !== "youtube_publish");

    return {
      template_key: selectedTemplateKey,
      name: customName.trim() || undefined,
      enabled_stages: finalEnabled,
      approval_stages: approvalStages,
      max_parallel_tasks: maxParallelTasks,
      include_youtube_publish: includeYouTubePublish,
    };
  };

  return (
    <Card glass>
      <CardHeader>
        <CardTitle className="text-base">
          Workflow Builder & Template Launcher
        </CardTitle>
        <CardDescription className="text-xs">
          Select a production preset or customize enabled pipeline stages, approval gates, and GPU concurrency.
        </CardDescription>
      </CardHeader>

      <CardContent className="space-y-4">
        <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
          <div className="space-y-1.5">
            <Label htmlFor="wf-template-select" className="text-xs text-slate-300">
              Built-in Workflow Template
            </Label>
            <Select
              id="wf-template-select"
              value={selectedTemplateKey}
              onChange={(e) => {
                setSelectedDefinitionId("");
                setSelectedTemplateKey(e.target.value);
              }}
            >
              {templates.map((tpl) => (
                <option key={tpl.template_key} value={tpl.template_key}>
                  {tpl.name}
                </option>
              ))}
            </Select>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="wf-saved-select" className="text-xs text-slate-300">
              Saved Reusable Definition (Optional)
            </Label>
            <Select
              id="wf-saved-select"
              value={selectedDefinitionId}
              onChange={(e) => setSelectedDefinitionId(e.target.value)}
            >
              <option value="">Use template / custom toggles below</option>
              {definitions.map((def) => (
                <option key={def.definition_id} value={def.definition_id}>
                  {def.name} (v{def.current_version})
                </option>
              ))}
            </Select>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="wf-parallel-select" className="text-xs text-slate-300">
              Max Parallel Branches
            </Label>
            <Select
              id="wf-parallel-select"
              value={String(maxParallelTasks)}
              onChange={(e) => setMaxParallelTasks(Number(e.target.value))}
            >
              <option value="1">1 (Strict sequential)</option>
              <option value="2">2 (Voice + Visual / Thumb + Meta)</option>
              <option value="3">3 (Multi-GPU / CPU worker)</option>
            </Select>
          </div>
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="wf-custom-name" className="text-xs text-slate-300">
            Execution / Preset Name
          </Label>
          <Input
            id="wf-custom-name"
            value={customName}
            onChange={(e) => setCustomName(e.target.value)}
            placeholder="e.g. Documentary Full Run v2"
          />
        </div>

        {activeTemplate && !selectedDefinitionId && (
          <div className="space-y-2">
            <p className="text-xs font-medium text-slate-300">
              Stage Selection & Explicit Approval Gates
            </p>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {activeTemplate.stages.map((st) => {
                const isPublish = st.stage_type === "youtube_publish";
                const isChecked = isPublish
                  ? includeYouTubePublish
                  : enabledStages.includes(st.stage_type);
                const needsApproval =
                  isPublish || approvalStages.includes(st.stage_type);

                return (
                  <div
                    key={st.stage_type}
                    className={`rounded-md border p-3 text-xs space-y-2 transition-colors ${
                      isChecked
                        ? "border-cyan-500/40 bg-cyan-500/[0.06]"
                        : "border-border bg-[#090D16] opacity-75"
                    }`}
                  >
                    <label className="flex items-center justify-between gap-2 cursor-pointer">
                      <span className="font-medium text-slate-100">
                        {st.display_name}
                      </span>
                      <input
                        type="checkbox"
                        checked={isChecked}
                        onChange={() =>
                          isPublish
                            ? setIncludeYouTubePublish((prev) => !prev)
                            : toggleStage(st.stage_type)
                        }
                        className="h-4 w-4 accent-cyan-400"
                      />
                    </label>

                    <div className="flex items-center justify-between text-[11px] text-slate-400">
                      <span className="font-mono">
                        {st.requires_gpu ? `GPU ~${st.estimated_vram_mb} MB` : "CPU/IO"}
                      </span>
                      {st.optional && <span>Optional</span>}
                    </div>

                    <label className="flex items-center gap-1.5 text-[11px] text-slate-300 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={needsApproval}
                        disabled={isPublish}
                        onChange={() => toggleApproval(st.stage_type)}
                        className="h-3.5 w-3.5 accent-amber-400"
                      />
                      <ShieldCheck className="h-3 w-3 text-cyan-400" aria-hidden="true" />
                      <span>
                        {isPublish
                          ? "Confirmation gate locked ON"
                          : "Require approval gate"}
                      </span>
                    </label>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {validation && (
          <div
            className={`rounded-md border p-3 text-xs space-y-2 ${
              validation.valid
                ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-200"
                : "border-rose-500/30 bg-rose-500/10 text-rose-200"
            }`}
          >
            <div className="flex items-center gap-2 font-medium">
              {validation.valid ? (
                <CheckCircle2 className="h-4 w-4 text-emerald-400 shrink-0" aria-hidden="true" />
              ) : (
                <AlertTriangle className="h-4 w-4 text-rose-400 shrink-0" aria-hidden="true" />
              )}
              <span>
                {validation.valid
                  ? `Valid DAG execution plan (${validation.plan?.ordered_stages.length ?? 0} stage(s), peak est. ${validation.plan?.estimated_peak_vram_mb ?? 0} MB VRAM)`
                  : "Workflow validation failed"}
              </span>
            </div>
            {validation.issues.length > 0 && (
              <ul className="space-y-1 pl-6 list-disc">
                {validation.issues.map((issue, idx) => (
                  <li key={`${issue.code}-${idx}`}>
                    <span className="font-mono uppercase text-[10px]">[{issue.severity}]</span>{" "}
                    {issue.message}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}

        <div className="flex flex-wrap items-center gap-2 pt-1">
          <Button
            variant="outline"
            size="sm"
            disabled={busy || !selectedProjectId}
            onClick={() => onValidate(buildPayload())}
          >
            <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Dry-Run Validate</span>
          </Button>

          <Button
            variant="outline"
            size="sm"
            disabled={busy || !customName.trim()}
            onClick={() =>
              onSaveDefinition({
                ...buildPayload(),
                project_id: selectedProjectId || null,
                name: customName.trim(),
                description: activeTemplate?.description ?? "",
              })
            }
          >
            <BookmarkPlus className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Save Preset</span>
          </Button>

          <Button
            size="sm"
            disabled={busy || !selectedProjectId}
            onClick={() => onStart(buildPayload())}
          >
            <Play className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Start Orchestrated Workflow</span>
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
