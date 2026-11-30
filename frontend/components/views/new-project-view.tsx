"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  ArrowLeft,
  ArrowRight,
  Check,
  Edit3,
  Lock,
  Sparkles,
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
import { useStudio } from "@/components/layout/studio-shell";
import { BackendRequestError } from "@/lib/api-client";
import {
  MOTION_STYLES,
  PRODUCTION_MODES,
  VIDEO_STYLES,
  VIDEO_TYPES,
} from "@/lib/constants";
import { getProductionModeLabel } from "@/lib/formatters";
import { AspectRatio, ProductionMode } from "@/types/api";
import type {
  MotionStyle,
  MusicPreference,
  SubtitlePreference,
  VideoResolution,
} from "@/types/studio";

const WIZARD_STEPS = [
  { step: 1, title: "Basic Information" },
  { step: 2, title: "Video Configuration" },
  { step: 3, title: "Production Preferences" },
  { step: 4, title: "Review & Create" },
] as const;

const DRAFT_STORAGE_KEY = "docustudio_new_project_draft_v1";

interface WizardDraft {
  projectName: string;
  projectDescription: string;
  channelName: string;
  productionMode: ProductionMode;
  videoType: string;
  videoStyle: string;
  targetResolution: VideoResolution;
  durationMinutes: string;
  aspectRatio: AspectRatio;
  motionStyle: MotionStyle;
  voiceProfile: string;
  subtitlePreference: SubtitlePreference;
  musicPreference: MusicPreference;
  autoRecovery: boolean;
}

export function NewProjectView() {
  const router = useRouter();
  const { settings, createProject, pushToast } = useStudio();

  const [currentStep, setCurrentStep] = useState<1 | 2 | 3 | 4>(1);
  const [stepError, setStepError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  // Step 1: Basic Information
  const [projectName, setProjectName] = useState("");
  const [projectDescription, setProjectDescription] = useState("");
  const [channelName, setChannelName] = useState("");

  // Step 2: Video Configuration (pre-seeded from user defaults, never auto-switched)
  const [productionMode, setProductionMode] = useState<ProductionMode>(
    settings.default_production_mode
  );
  const [videoType, setVideoType] = useState<string>(VIDEO_TYPES[0]);
  const [videoStyle, setVideoStyle] = useState<string>(VIDEO_STYLES[0]);
  const [targetResolution, setTargetResolution] = useState<VideoResolution>(
    settings.default_resolution
  );
  const [durationMinutes, setDurationMinutes] = useState<string>(
    String(settings.default_duration_minutes)
  );
  const [aspectRatio, setAspectRatio] = useState<AspectRatio>(
    settings.default_aspect_ratio
  );

  // Step 3: Production Preferences
  const [motionStyle, setMotionStyle] = useState<MotionStyle>(
    settings.default_motion_style
  );
  const [voiceProfile, setVoiceProfile] = useState("documentary_neutral");
  const [subtitlePreference, setSubtitlePreference] =
    useState<SubtitlePreference>("srt_sidecar");
  const [musicPreference, setMusicPreference] =
    useState<MusicPreference>("ambient_underscore");
  const [autoRecovery, setAutoRecovery] = useState(
    settings.auto_checkpoint_recovery
  );

  const [draftHydrated, setDraftHydrated] = useState(false);

  // Restore temporary wizard draft (authoritative projects always live in SQLite)
  useEffect(() => {
    try {
      const raw = window.localStorage.getItem(DRAFT_STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw) as Partial<WizardDraft>;
        if (typeof parsed.projectName === "string") setProjectName(parsed.projectName);
        if (typeof parsed.projectDescription === "string")
          setProjectDescription(parsed.projectDescription);
        if (typeof parsed.channelName === "string") setChannelName(parsed.channelName);
        if (parsed.productionMode) setProductionMode(parsed.productionMode);
        if (parsed.videoType) setVideoType(parsed.videoType);
        if (parsed.videoStyle) setVideoStyle(parsed.videoStyle);
        if (parsed.targetResolution) setTargetResolution(parsed.targetResolution);
        if (typeof parsed.durationMinutes === "string")
          setDurationMinutes(parsed.durationMinutes);
        if (parsed.aspectRatio) setAspectRatio(parsed.aspectRatio);
        if (parsed.motionStyle) setMotionStyle(parsed.motionStyle);
        if (parsed.voiceProfile) setVoiceProfile(parsed.voiceProfile);
        if (parsed.subtitlePreference) setSubtitlePreference(parsed.subtitlePreference);
        if (parsed.musicPreference) setMusicPreference(parsed.musicPreference);
        if (typeof parsed.autoRecovery === "boolean")
          setAutoRecovery(parsed.autoRecovery);
      }
    } catch {
      // Ignore malformed draft
    } finally {
      setDraftHydrated(true);
    }
  }, []);

  useEffect(() => {
    if (!draftHydrated) return;
    try {
      const draft: WizardDraft = {
        projectName,
        projectDescription,
        channelName,
        productionMode,
        videoType,
        videoStyle,
        targetResolution,
        durationMinutes,
        aspectRatio,
        motionStyle,
        voiceProfile,
        subtitlePreference,
        musicPreference,
        autoRecovery,
      };
      window.localStorage.setItem(DRAFT_STORAGE_KEY, JSON.stringify(draft));
    } catch {
      // Ignore storage quota errors
    }
  }, [
    aspectRatio,
    autoRecovery,
    channelName,
    draftHydrated,
    durationMinutes,
    motionStyle,
    musicPreference,
    productionMode,
    projectDescription,
    projectName,
    subtitlePreference,
    targetResolution,
    videoStyle,
    videoType,
    voiceProfile,
  ]);

  const validateStep = (step: 1 | 2 | 3): boolean => {
    setStepError(null);
    if (step === 1) {
      if (projectName.trim().length < 3) {
        setStepError("Project name must be at least 3 characters.");
        return false;
      }
      if (projectDescription.trim().length < 10) {
        setStepError("Project description must be at least 10 characters.");
        return false;
      }
      if (channelName.trim().length < 2) {
        setStepError("YouTube channel name is required.");
        return false;
      }
    }
    if (step === 2) {
      const parsed = Number(durationMinutes);
      if (Number.isNaN(parsed) || parsed < 1 || parsed > 120) {
        setStepError("Video duration must be between 1 and 120 minutes.");
        return false;
      }
    }
    return true;
  };

  const handleNext = () => {
    if (currentStep !== 4 && validateStep(currentStep)) {
      setCurrentStep((prev) => (prev + 1) as 1 | 2 | 3 | 4);
    }
  };

  const handleBack = () => {
    setStepError(null);
    if (currentStep > 1) {
      setCurrentStep((prev) => (prev - 1) as 1 | 2 | 3 | 4);
    }
  };

  const handleJumpToStep = (step: 1 | 2 | 3 | 4) => {
    if (step < currentStep) {
      setStepError(null);
      setCurrentStep(step);
      return;
    }
    for (let s = 1; s < step; s++) {
      if (!validateStep(s as 1 | 2 | 3)) {
        setCurrentStep(s as 1 | 2 | 3);
        return;
      }
    }
    setStepError(null);
    setCurrentStep(step);
  };

  const handleCreateProject = async () => {
    if (!validateStep(1) || !validateStep(2)) return;

    setIsSubmitting(true);
    setStepError(null);
    try {
      const created = await createProject({
        title: projectName.trim(),
        description: projectDescription.trim(),
        channel_name: channelName.trim(),
        production_mode: productionMode,
        video_type: videoType,
        video_style: videoStyle,
        target_resolution: targetResolution,
        target_duration_minutes: Number(durationMinutes),
        aspect_ratio: aspectRatio,
        motion_style: motionStyle,
        voice_profile: voiceProfile,
        subtitle_preference: subtitlePreference,
        music_preference: musicPreference,
        auto_checkpoint_recovery: autoRecovery,
      });

      try {
        window.localStorage.removeItem(DRAFT_STORAGE_KEY);
      } catch {
        // Ignore
      }

      pushToast(
        "Project created",
        `"${created.title}" persisted to SQLite with locked ${getProductionModeLabel(
          created.production_mode
        )} mode.`,
        "success"
      );
      router.push(`/projects/${created.id}`);
    } catch (error) {
      const message =
        error instanceof BackendRequestError
          ? error.message
          : "Unable to create project while backend is unreachable.";
      setStepError(message);
      pushToast("Project creation failed", message, "error");
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="space-y-1">
        <h2 className="text-xl font-semibold tracking-tight text-slate-100">
          New Production Project
        </h2>
        <p className="text-sm text-slate-400">
          Configure episode metadata, lock production mode, and persist to the FastAPI
          SQLite workspace.
        </p>
      </div>

      {/* Multi-Step Progress Header */}
      <nav aria-label="Wizard steps" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {WIZARD_STEPS.map((item) => {
          const active = currentStep === item.step;
          const completed = currentStep > item.step;
          return (
            <button
              key={item.step}
              type="button"
              onClick={() => handleJumpToStep(item.step)}
              className={`flex items-center gap-3 rounded-lg border px-4 py-3 text-left transition-colors cursor-pointer ${
                active
                  ? "border-primary bg-primary/10 text-slate-100"
                  : completed
                    ? "border-emerald-500/30 bg-emerald-500/5 text-slate-200"
                    : "border-border bg-card text-slate-400 hover:border-slate-700"
              }`}
            >
              <span
                className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full font-mono text-xs font-semibold tabular-nums ${
                  active
                    ? "bg-primary text-primary-foreground"
                    : completed
                      ? "bg-emerald-500/20 text-emerald-400"
                      : "bg-slate-800 text-slate-400"
                }`}
              >
                {completed ? <Check className="h-3.5 w-3.5" aria-hidden="true" /> : item.step}
              </span>
              <span className="text-xs font-medium truncate">{item.title}</span>
            </button>
          );
        })}
      </nav>

      {/* Step Content */}
      <Card glass>
        {currentStep === 1 && (
          <>
            <CardHeader>
              <CardTitle>Step 1: Basic Information</CardTitle>
              <CardDescription>
                Define the project title, documentary brief, and target YouTube channel.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="space-y-2">
                <Label htmlFor="wizard-name">Project Name</Label>
                <Input
                  id="wizard-name"
                  value={projectName}
                  onChange={(e) => setProjectName(e.target.value)}
                  placeholder="e.g., Voyager 1: Beyond the Heliopause"
                  maxLength={120}
                />
              </div>

              <div className="space-y-2">
                <Label htmlFor="wizard-channel">YouTube Channel Name</Label>
                <Input
                  id="wizard-channel"
                  value={channelName}
                  onChange={(e) => setChannelName(e.target.value)}
                  placeholder="e.g., Orbital Archive"
                  maxLength={80}
                />
              </div>

              <div className="space-y-2">
                <Label htmlFor="wizard-description">Project Description</Label>
                <Textarea
                  id="wizard-description"
                  value={projectDescription}
                  onChange={(e) => setProjectDescription(e.target.value)}
                  placeholder="Describe the core documentary narrative, key chapters, and audience angle..."
                  maxLength={1000}
                />
              </div>
            </CardContent>
          </>
        )}

        {currentStep === 2 && (
          <>
            <CardHeader>
              <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                <div className="space-y-1">
                  <CardTitle>Step 2: Video Configuration</CardTitle>
                  <CardDescription>
                    Choose your locked production mode and technical output parameters.
                  </CardDescription>
                </div>
                <span className="inline-flex items-center gap-1.5 text-xs font-medium text-amber-400 whitespace-nowrap shrink-0">
                  <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Production mode locks on creation</span>
                </span>
              </div>
            </CardHeader>
            <CardContent className="space-y-6">
              <div className="space-y-2">
                <Label>Production Mode (Preserved & Locked)</Label>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  {PRODUCTION_MODES.map((mode) => {
                    const selected = productionMode === mode.id;
                    return (
                      <button
                        key={mode.id}
                        type="button"
                        onClick={() => setProductionMode(mode.id)}
                        aria-pressed={selected}
                        className={`flex flex-col items-start justify-between rounded-lg border p-4 text-left transition-colors cursor-pointer ${
                          selected
                            ? "border-primary bg-primary/10"
                            : "border-border bg-background/60 hover:border-slate-700"
                        }`}
                      >
                        <div className="flex w-full items-center justify-between gap-2">
                          <span className="text-sm font-semibold text-slate-100">
                            {mode.label}
                          </span>
                          {selected && (
                            <Check className="h-4 w-4 text-cyan-400 shrink-0" aria-hidden="true" />
                          )}
                        </div>
                        <p className="mt-1.5 text-xs text-slate-400 leading-relaxed">
                          {mode.summary}
                        </p>
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
                <div className="space-y-2">
                  <Label htmlFor="video-type">Video Type</Label>
                  <Select
                    id="video-type"
                    value={videoType}
                    onChange={(e) => setVideoType(e.target.value)}
                  >
                    {VIDEO_TYPES.map((type) => (
                      <option key={type} value={type}>
                        {type}
                      </option>
                    ))}
                  </Select>
                </div>

                <div className="space-y-2">
                  <Label htmlFor="video-style">Video Style</Label>
                  <Select
                    id="video-style"
                    value={videoStyle}
                    onChange={(e) => setVideoStyle(e.target.value)}
                  >
                    {VIDEO_STYLES.map((style) => (
                      <option key={style} value={style}>
                        {style}
                      </option>
                    ))}
                  </Select>
                </div>

                <div className="space-y-2">
                  <Label htmlFor="target-resolution">Target Resolution</Label>
                  <Select
                    id="target-resolution"
                    value={targetResolution}
                    onChange={(e) =>
                      setTargetResolution(e.target.value as VideoResolution)
                    }
                  >
                    <option value="1080p">1080p Full HD</option>
                    <option value="1440p">1440p QHD</option>
                    <option value="4K">4K Ultra HD (2160p)</option>
                  </Select>
                </div>

                <div className="space-y-2">
                  <Label htmlFor="video-duration">Video Duration (Minutes)</Label>
                  <Input
                    id="video-duration"
                    type="number"
                    min={1}
                    max={120}
                    value={durationMinutes}
                    onChange={(e) => setDurationMinutes(e.target.value)}
                    className="font-mono tabular-nums"
                  />
                </div>

                <div className="space-y-2">
                  <Label htmlFor="aspect-ratio">Aspect Ratio</Label>
                  <Select
                    id="aspect-ratio"
                    value={aspectRatio}
                    onChange={(e) => setAspectRatio(e.target.value as AspectRatio)}
                  >
                    <option value={AspectRatio.LANDSCAPE_16_9}>16:9 Landscape</option>
                    <option value={AspectRatio.VERTICAL_9_16}>9:16 Vertical</option>
                  </Select>
                </div>
              </div>
            </CardContent>
          </>
        )}

        {currentStep === 3 && (
          <>
            <CardHeader>
              <CardTitle>Step 3: Production Preferences</CardTitle>
              <CardDescription>
                Configure motion behavior, narration voice, subtitles, and underscore audio.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-6">
              <div className="space-y-2">
                <Label>Motion Style</Label>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  {MOTION_STYLES.map((item) => {
                    const selected = motionStyle === item.id;
                    return (
                      <button
                        key={item.id}
                        type="button"
                        onClick={() => setMotionStyle(item.id)}
                        aria-pressed={selected}
                        className={`flex flex-col items-start rounded-lg border p-4 text-left transition-colors cursor-pointer ${
                          selected
                            ? "border-primary bg-primary/10"
                            : "border-border bg-background/60 hover:border-slate-700"
                        }`}
                      >
                        <div className="flex w-full items-center justify-between">
                          <span className="text-sm font-semibold text-slate-100">
                            {item.label}
                          </span>
                          {selected && (
                            <Check className="h-4 w-4 text-cyan-400" aria-hidden="true" />
                          )}
                        </div>
                        <p className="mt-1.5 text-xs text-slate-400 leading-relaxed">
                          {item.description}
                        </p>
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                <div className="space-y-2">
                  <Label htmlFor="voice-pref">Voice Preference</Label>
                  <Select
                    id="voice-pref"
                    value={voiceProfile}
                    onChange={(e) => setVoiceProfile(e.target.value)}
                  >
                    <option value="documentary_neutral">Documentary Neutral</option>
                    <option value="investigative_deep">Investigative Deep</option>
                    <option value="science_editorial">Science Editorial</option>
                  </Select>
                </div>

                <div className="space-y-2">
                  <Label htmlFor="subtitle-pref">Subtitle Preference</Label>
                  <Select
                    id="subtitle-pref"
                    value={subtitlePreference}
                    onChange={(e) =>
                      setSubtitlePreference(e.target.value as SubtitlePreference)
                    }
                  >
                    <option value="srt_sidecar">SRT Sidecar Captions</option>
                    <option value="burn_in">Burned-in Styled Subtitles</option>
                    <option value="none">No Subtitles</option>
                  </Select>
                </div>

                <div className="space-y-2">
                  <Label htmlFor="music-pref">Background Music</Label>
                  <Select
                    id="music-pref"
                    value={musicPreference}
                    onChange={(e) =>
                      setMusicPreference(e.target.value as MusicPreference)
                    }
                  >
                    <option value="ambient_underscore">Ambient Underscore</option>
                    <option value="cinematic_score">Cinematic Score</option>
                    <option value="minimal_pulse">Minimal Electronic Pulse</option>
                    <option value="none">Narration Only</option>
                  </Select>
                </div>
              </div>

              <Separator />

              <div className="flex items-center justify-between gap-4">
                <div className="space-y-0.5">
                  <Label htmlFor="wizard-recovery">Automatic Checkpoint Recovery</Label>
                  <p className="text-xs text-slate-400">
                    Persist stage outputs after every agent completes for Colab/Kaggle resume.
                  </p>
                </div>
                <Switch
                  id="wizard-recovery"
                  checked={autoRecovery}
                  onCheckedChange={setAutoRecovery}
                />
              </div>
            </CardContent>
          </>
        )}

        {currentStep === 4 && (
          <>
            <CardHeader>
              <CardTitle>Step 4: Review Configuration</CardTitle>
              <CardDescription>
                Verify all selections before persisting the project to SQLite and initializing
                its 8-stage storage workspace.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-6">
              <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
                <div className="rounded-lg border border-border bg-background/60 p-4 space-y-3">
                  <div className="flex items-center justify-between">
                    <h4 className="text-xs font-semibold text-slate-300">
                      1. Basic Information
                    </h4>
                    <button
                      type="button"
                      onClick={() => setCurrentStep(1)}
                      className="inline-flex items-center gap-1 text-xs text-cyan-400 hover:underline cursor-pointer"
                    >
                      <Edit3 className="h-3 w-3" aria-hidden="true" />
                      <span>Edit</span>
                    </button>
                  </div>
                  <dl className="space-y-2 text-xs">
                    <div>
                      <dt className="text-slate-500">Project Name</dt>
                      <dd className="text-slate-100 font-medium">{projectName}</dd>
                    </div>
                    <div>
                      <dt className="text-slate-500">Channel</dt>
                      <dd className="text-slate-200">{channelName}</dd>
                    </div>
                    <div>
                      <dt className="text-slate-500">Description</dt>
                      <dd className="text-slate-300 leading-relaxed">
                        {projectDescription}
                      </dd>
                    </div>
                  </dl>
                </div>

                <div className="rounded-lg border border-border bg-background/60 p-4 space-y-3">
                  <div className="flex items-center justify-between">
                    <h4 className="text-xs font-semibold text-slate-300">
                      2. Video Configuration
                    </h4>
                    <button
                      type="button"
                      onClick={() => setCurrentStep(2)}
                      className="inline-flex items-center gap-1 text-xs text-cyan-400 hover:underline cursor-pointer"
                    >
                      <Edit3 className="h-3 w-3" aria-hidden="true" />
                      <span>Edit</span>
                    </button>
                  </div>
                  <dl className="space-y-2 text-xs">
                    <div>
                      <dt className="text-slate-500">Locked Production Mode</dt>
                      <dd className="inline-flex items-center gap-1.5 text-cyan-300 font-medium mt-0.5">
                        <Lock className="h-3 w-3" aria-hidden="true" />
                        <span>{getProductionModeLabel(productionMode)}</span>
                      </dd>
                    </div>
                    <div>
                      <dt className="text-slate-500">Format</dt>
                      <dd className="text-slate-200">
                        {videoType} · {videoStyle}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-slate-500">Output</dt>
                      <dd className="font-mono text-slate-200 tabular-nums">
                        {targetResolution} · {aspectRatio} · {durationMinutes}m
                      </dd>
                    </div>
                  </dl>
                </div>

                <div className="rounded-lg border border-border bg-background/60 p-4 space-y-3">
                  <div className="flex items-center justify-between">
                    <h4 className="text-xs font-semibold text-slate-300">
                      3. Production Preferences
                    </h4>
                    <button
                      type="button"
                      onClick={() => setCurrentStep(3)}
                      className="inline-flex items-center gap-1 text-xs text-cyan-400 hover:underline cursor-pointer"
                    >
                      <Edit3 className="h-3 w-3" aria-hidden="true" />
                      <span>Edit</span>
                    </button>
                  </div>
                  <dl className="space-y-2 text-xs">
                    <div>
                      <dt className="text-slate-500">Motion Style</dt>
                      <dd className="text-slate-200 capitalize">{motionStyle}</dd>
                    </div>
                    <div>
                      <dt className="text-slate-500">Audio & Captions</dt>
                      <dd className="text-slate-200">
                        {voiceProfile} · {subtitlePreference} · {musicPreference}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-slate-500">Checkpoint Recovery</dt>
                      <dd className="text-slate-200">
                        {autoRecovery ? "Enabled" : "Disabled"}
                      </dd>
                    </div>
                  </dl>
                </div>
              </div>

              <div className="rounded-md border border-indigo-500/20 bg-indigo-500/5 p-3 text-xs text-slate-300">
                Creating this project persists it to the FastAPI SQLite database with
                production mode permanently locked to{" "}
                <span className="font-semibold text-cyan-300">
                  {getProductionModeLabel(productionMode)}
                </span>{" "}
                and initializes structured asset directories and an initial recovery checkpoint.
              </div>
            </CardContent>
          </>
        )}

        {/* Wizard Footer Navigation */}
        <div className="border-t border-border px-6 py-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            {stepError && (
              <p role="alert" className="text-xs font-medium text-red-400">
                {stepError}
              </p>
            )}
          </div>

          <div className="flex items-center justify-end gap-3">
            {currentStep > 1 && (
              <Button
                type="button"
                variant="outline"
                onClick={handleBack}
                disabled={isSubmitting}
              >
                <ArrowLeft className="h-4 w-4" aria-hidden="true" />
                <span>Previous</span>
              </Button>
            )}

            {currentStep < 4 ? (
              <Button type="button" onClick={handleNext}>
                <span>Continue</span>
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Button>
            ) : (
              <Button
                type="button"
                onClick={() => void handleCreateProject()}
                disabled={isSubmitting}
              >
                <Sparkles className="h-4 w-4" aria-hidden="true" />
                <span>{isSubmitting ? "Creating Project..." : "Create Project"}</span>
              </Button>
            )}
          </div>
        </div>
      </Card>
    </div>
  );
}
