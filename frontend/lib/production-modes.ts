import { ProductionMode } from "@/types/api";

export type ModeRouteSlug =
  | "ai-video"
  | "ai-cinematic"
  | "stock-video"
  | "hybrid";

export type BackendStageKey =
  | "project_config"
  | "script"
  | "voice"
  | "visual"
  | "editor"
  | "thumbnail"
  | "youtube_metadata"
  | "youtube_publish";

export interface ModePipelineStageSpec {
  stageNumber: number;
  key: string;
  title: string;
  description: string;
  /** Maps to an existing backend StageType / project stage when supported. */
  backendStageType: BackendStageKey | null;
  /** True when live execution & checkpointing exist in current FastAPI backend. */
  backendSupported: boolean;
  /** True when human review/approval gate is expected before proceeding. */
  requiresApproval: boolean;
  requiresGpu: boolean;
  modelCategoryHint: string;
  dependsOn: string[];
  /** Documented REST contract when backendSupported is false. */
  plannedContract?: {
    endpoint: string;
    method: "GET" | "POST" | "PUT";
    requestSummary: string;
    responseSummary: string;
  };
}

export interface ProductionModeSpec {
  id: ProductionMode;
  routeSlug: ModeRouteSlug;
  code: string;
  label: string;
  tagline: string;
  description: string;
  workflowOverview: string;
  visualGenerationMethod: string;
  aiModelsRequired: string;
  usesAiVideoModels: boolean;
  stockFootageUsage: string;
  usesStockFootage: boolean;
  gpuUsageCategory: string;
  processingComplexity: string;
  accentHex: string;
  accentTextClass: string;
  accentBorderClass: string;
  mainAdvantages: string[];
  guardrailRules: string[];
  stages: ModePipelineStageSpec[];
}

export const MODE_ROUTE_MAP: Record<ProductionMode, ModeRouteSlug> = {
  [ProductionMode.AI_VIDEO]: "ai-video",
  [ProductionMode.AI_CINEMATIC]: "ai-cinematic",
  [ProductionMode.STOCK_VIDEO]: "stock-video",
  [ProductionMode.HYBRID]: "hybrid",
};

export const SLUG_TO_MODE_MAP: Record<ModeRouteSlug, ProductionMode> = {
  "ai-video": ProductionMode.AI_VIDEO,
  "ai-cinematic": ProductionMode.AI_CINEMATIC,
  "stock-video": ProductionMode.STOCK_VIDEO,
  hybrid: ProductionMode.HYBRID,
};

export function getModeWorkspaceHref(
  projectId: string,
  mode: ProductionMode
): string {
  const slug = MODE_ROUTE_MAP[mode] ?? "ai-cinematic";
  return `/projects/${encodeURIComponent(projectId)}/production/${slug}`;
}

export function getModeByRouteSlug(
  slug: string
): ProductionModeSpec | undefined {
  const mode = SLUG_TO_MODE_MAP[slug as ModeRouteSlug];
  if (!mode) return undefined;
  return PRODUCTION_MODE_SPECS.find((item) => item.id === mode);
}

export function getProductionModeSpec(
  mode: ProductionMode
): ProductionModeSpec {
  return (
    PRODUCTION_MODE_SPECS.find((item) => item.id === mode) ??
    PRODUCTION_MODE_SPECS[1]
  );
}

export const PRODUCTION_MODE_SPECS: ProductionModeSpec[] = [
  {
    id: ProductionMode.AI_VIDEO,
    routeSlug: "ai-video",
    code: "Mode 01",
    label: "AI Video",
    tagline: "AI-generated images converted into moving AI video clips.",
    description:
      "End-to-end generative visual pipeline creating character-consistent scene stills and animating every scene with LTX-Video I2V.",
    workflowOverview:
      "Script -> Character Bible & Portraits -> Scene Images -> LTX-Video I2V -> Lip-Sync -> Voice Sync -> FFmpeg Master Render",
    visualGenerationMethod:
      "Text-to-Image scene stills + IP-Adapter character conditioning + LTX-Video Image-to-Video",
    aiModelsRequired:
      "Script LLM (Qwen 2.5), Image (SDXL / FLUX), Video (LTX-Video I2V), Voice (XTTS/Bark; Kokoro & Edge-TTS planned), MuseTalk (optional)",
    usesAiVideoModels: true,
    stockFootageUsage: "Prohibited (No Pexels or Pixabay footage)",
    usesStockFootage: false,
    gpuUsageCategory: "High VRAM (Kaggle T4 / P100 GPU Required)",
    processingComplexity: "High",
    accentHex: "#5B6CFF",
    accentTextClass: "text-indigo-300",
    accentBorderClass: "border-indigo-400/40",
    mainAdvantages: [
      "Full creative visual control with original AI motion per scene",
      "Consistent recurring characters via Character Bible & portraits",
      "Zero external stock dependency or third-party footage licensing",
    ],
    guardrailRules: [
      "Do not use Pexels or Pixabay stock footage in AI Video mode.",
      "Do not silently replace a failed AI generation task with stock footage.",
      "Protect approved character portraits and approved scenes from automatic overwrite.",
    ],
    stages: [
      {
        stageNumber: 1,
        key: "project_config",
        title: "Project Configuration",
        description:
          "Lock production_mode=ai_video, target resolution, aspect ratio, and persistence paths.",
        backendStageType: "project_config",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "SQLite Project Metadata",
        dependsOn: [],
      },
      {
        stageNumber: 2,
        key: "script_generation",
        title: "Script Generation",
        description:
          "Script Agent generates structured documentary narration and scene breakdown.",
        backendStageType: "script",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: true,
        modelCategoryHint: "text_llm (Qwen 2.5)",
        dependsOn: ["project_config"],
      },
      {
        stageNumber: 3,
        key: "script_approval",
        title: "Script Approval",
        description:
          "Human review gate before character extraction and visual generation begin.",
        backendStageType: "script",
        backendSupported: true,
        requiresApproval: true,
        requiresGpu: false,
        modelCategoryHint: "Human Gate · Script Approval",
        dependsOn: ["script_generation"],
      },
      {
        stageNumber: 4,
        key: "character_bible",
        title: "Character Bible",
        description:
          "Extract recurring characters, visual traits, wardrobe, and prompt anchors from the approved script.",
        backendStageType: null,
        backendSupported: false,
        requiresApproval: false,
        requiresGpu: true,
        modelCategoryHint: "Character Bible Extractor (Planned)",
        dependsOn: ["script_approval"],
        plannedContract: {
          endpoint: "/api/v1/projects/{project_id}/characters/bible",
          method: "POST",
          requestSummary: "{ script_id: string, visual_style: string }",
          responseSummary:
            "{ characters: Array<{ character_id, name, visual_traits, prompt_anchor }> }",
        },
      },
      {
        stageNumber: 5,
        key: "character_reference_generation",
        title: "Character Reference Generation",
        description:
          "Generate front/three-quarter character reference portraits for IP-Adapter conditioning.",
        backendStageType: null,
        backendSupported: false,
        requiresApproval: false,
        requiresGpu: true,
        modelCategoryHint: "SDXL / FLUX Portrait + IP-Adapter (Planned)",
        dependsOn: ["character_bible"],
        plannedContract: {
          endpoint:
            "/api/v1/projects/{project_id}/characters/{character_id}/portraits",
          method: "POST",
          requestSummary: "{ model_id: string, seed?: number }",
          responseSummary: "{ asset_id: string, download_url: string }",
        },
      },
      {
        stageNumber: 6,
        key: "character_approval",
        title: "Character Approval",
        description:
          "Lock approved character reference portraits prior to generating scene images.",
        backendStageType: null,
        backendSupported: false,
        requiresApproval: true,
        requiresGpu: false,
        modelCategoryHint: "Human Gate · Character Lock (Planned)",
        dependsOn: ["character_reference_generation"],
        plannedContract: {
          endpoint:
            "/api/v1/projects/{project_id}/characters/{character_id}/approve",
          method: "POST",
          requestSummary: "{ approved_asset_id: string }",
          responseSummary: "{ approved: true, locked_at: string }",
        },
      },
      {
        stageNumber: 7,
        key: "scene_image_generation",
        title: "Scene Image Generation",
        description:
          "Visual Agent generates per-scene reference keyframes with prompt & negative prompt control.",
        backendStageType: "visual",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: true,
        modelCategoryHint: "image_generation (SDXL / FLUX)",
        dependsOn: ["character_approval"],
      },
      {
        stageNumber: 8,
        key: "scene_image_approval",
        title: "Scene Image Approval",
        description:
          "Review, approve, or regenerate individual scene reference images before I2V.",
        backendStageType: "visual",
        backendSupported: true,
        requiresApproval: true,
        requiresGpu: false,
        modelCategoryHint: "Human Gate · Scene Reference Approval",
        dependsOn: ["scene_image_generation"],
      },
      {
        stageNumber: 9,
        key: "ltx_i2v_generation",
        title: "LTX Image-to-Video Generation",
        description:
          "Convert approved scene reference images into moving video clips via LTX-Video I2V.",
        backendStageType: "visual",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: true,
        modelCategoryHint: "image_to_video (LTX-Video / SVD-XT)",
        dependsOn: ["scene_image_approval"],
      },
      {
        stageNumber: 10,
        key: "musetalk_lipsync",
        title: "Optional MuseTalk Lip-sync",
        description:
          "Synchronize speaking character mouth movement with narration audio when requested.",
        backendStageType: null,
        backendSupported: false,
        requiresApproval: false,
        requiresGpu: true,
        modelCategoryHint: "MuseTalk Lip-Sync (Planned Optional)",
        dependsOn: ["ltx_i2v_generation", "voice_generation"],
        plannedContract: {
          endpoint:
            "/api/v1/projects/{project_id}/visual/scenes/{scene_id}/lipsync",
          method: "POST",
          requestSummary: "{ video_asset_id: string, audio_asset_id: string }",
          responseSummary: "{ synced_asset_id: string, status: string }",
        },
      },
      {
        stageNumber: 11,
        key: "voice_generation",
        title: "Voice Generation",
        description:
          "Synthesize narration audio via Voice Agent (Kokoro EN / Edge-TTS UR planned; XTTS/Bark active).",
        backendStageType: "voice",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: true,
        modelCategoryHint: "text_to_speech (XTTS-v2 / Bark)",
        dependsOn: ["script_approval"],
      },
      {
        stageNumber: 12,
        key: "voice_approval",
        title: "Voice Approval",
        description:
          "Audition combined and section narration tracks before timeline synchronization.",
        backendStageType: "voice",
        backendSupported: true,
        requiresApproval: true,
        requiresGpu: false,
        modelCategoryHint: "Human Gate · Voice Audit",
        dependsOn: ["voice_generation"],
      },
      {
        stageNumber: 13,
        key: "scene_narration_sync",
        title: "Scene & Narration Synchronization",
        description:
          "Align scene durations and clip timings to generated narration audio sections.",
        backendStageType: "editor",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "Editor Timeline Sync Report",
        dependsOn: ["ltx_i2v_generation", "voice_approval"],
      },
      {
        stageNumber: 14,
        key: "ffmpeg_assembly",
        title: "FFmpeg Assembly",
        description:
          "Normalize resolutions, frame rates, transitions, and assemble multi-track timeline.",
        backendStageType: "editor",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "FFmpeg Multi-Track Compositor",
        dependsOn: ["scene_narration_sync"],
      },
      {
        stageNumber: 15,
        key: "subtitle_sound_design",
        title: "Subtitle & Sound Design",
        description:
          "Apply burned-in/SRT subtitles, background music ducking, SFX tracks, and loudness targets.",
        backendStageType: "editor",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "FFmpeg Audio Mixer & SRT Engine",
        dependsOn: ["ffmpeg_assembly"],
      },
      {
        stageNumber: 16,
        key: "thumbnail_generation",
        title: "Thumbnail Generation",
        description:
          "Analyze keyframes and design layered YouTube cover thumbnails.",
        backendStageType: "thumbnail",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "Thumbnail Designer Agent",
        dependsOn: ["subtitle_sound_design"],
      },
      {
        stageNumber: 17,
        key: "final_render",
        title: "Final Render",
        description:
          "Encode validated master MP4 export with ffprobe verification.",
        backendStageType: "editor",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "FFmpeg H.264/AAC Master Render",
        dependsOn: ["subtitle_sound_design"],
      },
      {
        stageNumber: 18,
        key: "final_review",
        title: "Final Review",
        description:
          "Inspect rendered MP4, audio/subtitle validation, and thumbnail prior to delivery.",
        backendStageType: "editor",
        backendSupported: true,
        requiresApproval: true,
        requiresGpu: false,
        modelCategoryHint: "Human Gate · Final Master Sign-Off",
        dependsOn: ["final_render", "thumbnail_generation"],
      },
      {
        stageNumber: 19,
        key: "delivery",
        title: "Delivery",
        description:
          "Download verified MP4, sync to Local Vault, or execute confirmed YouTube publish.",
        backendStageType: "youtube_publish",
        backendSupported: true,
        requiresApproval: true,
        requiresGpu: false,
        modelCategoryHint: "YouTube Agent & Local Vault Sync",
        dependsOn: ["final_review"],
      },
    ],
  },
  {
    id: ProductionMode.AI_CINEMATIC,
    routeSlug: "ai-cinematic",
    code: "Mode 02",
    label: "AI Cinematic",
    tagline:
      "AI-generated images with cinematic camera movement and selective AI video animation.",
    description:
      "Generates ultra-detailed scene images, classifies motion priority, animates Hero scenes with LTX-Video, and applies FFmpeg Ken Burns/pan motion to normal scenes.",
    workflowOverview:
      "Script -> Style Guide & AI Scene Images -> Motion Classification -> Hero LTX-Video + FFmpeg Ken Burns -> Voice Sync -> Master MP4",
    visualGenerationMethod:
      "AI Keyframes (SDXL / FLUX) + Selective Hero LTX-Video + FFmpeg Camera Motion (Zoom/Pan)",
    aiModelsRequired:
      "Script LLM (Qwen 2.5), Image (SDXL / FLUX), Selective Video (LTX-Video for Hero scenes only), Voice (XTTS/Bark)",
    usesAiVideoModels: true,
    stockFootageUsage: "Prohibited (100% AI-generated visuals, zero stock)",
    usesStockFootage: false,
    gpuUsageCategory: "Moderate-High VRAM (Saves 60–75% GPU Time vs Full I2V)",
    processingComplexity: "Medium-High",
    accentHex: "#22D3EE",
    accentTextClass: "text-cyan-300",
    accentBorderClass: "border-cyan-400/40",
    mainAdvantages: [
      "Much faster & lighter on Kaggle T4 than full AI video on every clip",
      "Crisp high-res image sharpness with smooth FFmpeg camera movement",
      "Reserves heavy LTX-Video compute strictly for Hero showcase scenes",
    ],
    guardrailRules: [
      "All visual scene assets must be AI-generated; never pull stock footage.",
      "Do not require LTX-Video on every scene — only selected Hero scenes.",
      "Never label FFmpeg Ken Burns / pan / zoom movement as AI-generated video.",
    ],
    stages: [
      {
        stageNumber: 1,
        key: "project_config",
        title: "Project Configuration",
        description:
          "Lock production_mode=ai_cinematic, visual style preset, and aspect ratio.",
        backendStageType: "project_config",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "SQLite Project Metadata",
        dependsOn: [],
      },
      {
        stageNumber: 2,
        key: "script_generation",
        title: "Script Generation",
        description:
          "Generate structured documentary narrative and chapter pacing.",
        backendStageType: "script",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: true,
        modelCategoryHint: "text_llm (Qwen 2.5)",
        dependsOn: ["project_config"],
      },
      {
        stageNumber: 3,
        key: "script_approval",
        title: "Script Approval",
        description: "Review and approve spoken narration before scene art.",
        backendStageType: "script",
        backendSupported: true,
        requiresApproval: true,
        requiresGpu: false,
        modelCategoryHint: "Human Gate · Script Approval",
        dependsOn: ["script_generation"],
      },
      {
        stageNumber: 4,
        key: "character_bible_style_guide",
        title: "Character Bible & Style Guide",
        description:
          "Define consistent palette, lens language, lighting, and character descriptions.",
        backendStageType: null,
        backendSupported: false,
        requiresApproval: false,
        requiresGpu: true,
        modelCategoryHint: "Style & Character Spec (Planned)",
        dependsOn: ["script_approval"],
        plannedContract: {
          endpoint: "/api/v1/projects/{project_id}/style-guide",
          method: "POST",
          requestSummary: "{ script_id: string, visual_style: string }",
          responseSummary:
            "{ palette: string[], lighting_rules: string, characters: [] }",
        },
      },
      {
        stageNumber: 5,
        key: "character_references",
        title: "Character References",
        description:
          "Generate character reference portraits for recurring cinematic subjects.",
        backendStageType: null,
        backendSupported: false,
        requiresApproval: false,
        requiresGpu: true,
        modelCategoryHint: "Character Reference Portraits (Planned)",
        dependsOn: ["character_bible_style_guide"],
        plannedContract: {
          endpoint:
            "/api/v1/projects/{project_id}/characters/{character_id}/portraits",
          method: "POST",
          requestSummary: "{ model_id: string }",
          responseSummary: "{ asset_id: string, download_url: string }",
        },
      },
      {
        stageNumber: 6,
        key: "ai_scene_image_generation",
        title: "AI Scene Image Generation",
        description:
          "Render high-resolution cinematic scene stills using SDXL or FLUX.",
        backendStageType: "visual",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: true,
        modelCategoryHint: "image_generation (SDXL / FLUX)",
        dependsOn: ["character_references"],
      },
      {
        stageNumber: 7,
        key: "scene_image_approval",
        title: "Scene Image Approval",
        description:
          "Approve individual scene keyframes or regenerate weak frames before motion.",
        backendStageType: "visual",
        backendSupported: true,
        requiresApproval: true,
        requiresGpu: false,
        modelCategoryHint: "Human Gate · Keyframe Approval",
        dependsOn: ["ai_scene_image_generation"],
      },
      {
        stageNumber: 8,
        key: "scene_motion_classification",
        title: "Scene Motion Classification",
        description:
          "Assign Hero, Landscape, Character Close-up, Establishing Shot, or Normal narration motion roles.",
        backendStageType: null,
        backendSupported: false,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "Motion Classifier (Planned Backend; Editable Camera Field Active)",
        dependsOn: ["scene_image_approval"],
        plannedContract: {
          endpoint:
            "/api/v1/projects/{project_id}/visual/scenes/classify-motion",
          method: "POST",
          requestSummary:
            "{ scene_ids: string[], rules?: { hero_budget: number } }",
          responseSummary:
            "{ classifications: Array<{ scene_id, motion_category, use_ai_video, ffmpeg_preset }> }",
        },
      },
      {
        stageNumber: 9,
        key: "hero_scene_ai_animation",
        title: "Hero Scene AI Animation",
        description:
          "Run LTX-Video Image-to-Video strictly on designated Hero scenes.",
        backendStageType: "visual",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: true,
        modelCategoryHint: "image_to_video (LTX-Video · Hero Scenes Only)",
        dependsOn: ["scene_motion_classification"],
      },
      {
        stageNumber: 10,
        key: "cinematic_camera_movement",
        title: "Cinematic Camera Movement",
        description:
          "Apply deterministic FFmpeg Ken Burns zoom, slow push-in/out, and pans on non-hero scenes (honestly labeled as FFmpeg motion).",
        backendStageType: null,
        backendSupported: false,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "FFmpeg zoompan Camera Engine (Planned Preset Extension)",
        dependsOn: ["scene_motion_classification"],
        plannedContract: {
          endpoint:
            "/api/v1/projects/{project_id}/editor/apply-camera-motion",
          method: "POST",
          requestSummary:
            "{ scene_motions: Array<{ scene_id, preset: 'ken_burns'|'slow_zoom_in'|'pan_left'|'pan_right' }> }",
          responseSummary: "{ applied_count: number, engine: 'ffmpeg_zoompan' }",
        },
      },
      {
        stageNumber: 11,
        key: "voice_generation",
        title: "Voice Generation",
        description:
          "Synthesize cinematic documentary narration audio.",
        backendStageType: "voice",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: true,
        modelCategoryHint: "text_to_speech (XTTS-v2 / Bark)",
        dependsOn: ["script_approval"],
      },
      {
        stageNumber: 12,
        key: "narration_synchronization",
        title: "Narration Synchronization",
        description:
          "Synchronize scene durations to narration timing via Editor timeline builder.",
        backendStageType: "editor",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "Editor Timeline Sync",
        dependsOn: [
          "hero_scene_ai_animation",
          "cinematic_camera_movement",
          "voice_generation",
        ],
      },
      {
        stageNumber: 13,
        key: "music_sound_design",
        title: "Music & Sound Design",
        description:
          "Balance cinematic score, SFX layers, and narration ducking.",
        backendStageType: "editor",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "FFmpeg Multi-Track Audio Mixer",
        dependsOn: ["narration_synchronization"],
      },
      {
        stageNumber: 14,
        key: "subtitles_transitions",
        title: "Subtitles & Transitions",
        description:
          "Insert filmic crossfade/dip transitions and timed subtitles.",
        backendStageType: "editor",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "FFmpeg xfade & SRT Renderer",
        dependsOn: ["music_sound_design"],
      },
      {
        stageNumber: 15,
        key: "thumbnail",
        title: "Thumbnail",
        description:
          "Generate and approve high-contrast documentary thumbnail cover.",
        backendStageType: "thumbnail",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "Thumbnail Designer Agent",
        dependsOn: ["subtitles_transitions"],
      },
      {
        stageNumber: 16,
        key: "final_render",
        title: "Final Render",
        description:
          "Encode final MP4 export using FFmpeg and verify codecs.",
        backendStageType: "editor",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "FFmpeg Master Encoder",
        dependsOn: ["subtitles_transitions"],
      },
      {
        stageNumber: 17,
        key: "final_review",
        title: "Final Review",
        description:
          "Watch final cinematic master render and verify audio/subtitle sync.",
        backendStageType: "editor",
        backendSupported: true,
        requiresApproval: true,
        requiresGpu: false,
        modelCategoryHint: "Human Gate · Final Review",
        dependsOn: ["final_render", "thumbnail"],
      },
      {
        stageNumber: 18,
        key: "delivery",
        title: "Delivery",
        description:
          "Export to Local Vault or execute confirmed YouTube upload.",
        backendStageType: "youtube_publish",
        backendSupported: true,
        requiresApproval: true,
        requiresGpu: false,
        modelCategoryHint: "YouTube Agent & Local Vault",
        dependsOn: ["final_review"],
      },
    ],
  },
  {
    id: ProductionMode.STOCK_VIDEO,
    routeSlug: "stock-video",
    code: "Mode 03",
    label: "Stock Video",
    tagline:
      "Pexels and Pixabay footage with professional editing and narration.",
    description:
      "Zero-AI-visuals documentary assembly using curated real-world Pexels & Pixabay clips, manual user footage, narration TTS, and FFmpeg editing.",
    workflowOverview:
      "Script -> Keywords -> Pexels/Pixabay Search & Selection -> Footage Approval -> Voice Sync -> FFmpeg Edit & Render",
    visualGenerationMethod:
      "Licensed Stock Video Retrieval (Pexels / Pixabay) + User Uploaded Footage (Zero AI Visual Models)",
    aiModelsRequired:
      "Script LLM & Voice TTS only (SDXL, IP-Adapter, and LTX-Video strictly disabled)",
    usesAiVideoModels: false,
    stockFootageUsage: "Primary Visual Source (Pexels, Pixabay & User Uploads)",
    usesStockFootage: true,
    gpuUsageCategory: "Minimal (Voice TTS + CPU FFmpeg Editing Only)",
    processingComplexity: "Low",
    accentHex: "#10B981",
    accentTextClass: "text-emerald-300",
    accentBorderClass: "border-emerald-400/40",
    mainAdvantages: [
      "Fastest turnaround with minimal or zero visual GPU VRAM usage",
      "Authentic real-world photography and archival documentary clips",
      "Strict licensing & attribution tracking without AI visual artifacts",
    ],
    guardrailRules: [
      "Do not generate AI characters or AI scene images in Stock Video mode.",
      "Do not run SDXL, IP-Adapter, or LTX-Video models.",
      "Do not silently switch to AI generation if stock search fails or is unconfigured.",
    ],
    stages: [
      {
        stageNumber: 1,
        key: "project_config",
        title: "Project Configuration",
        description:
          "Lock production_mode=stock_video and target landscape/vertical orientation.",
        backendStageType: "project_config",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "SQLite Project Metadata",
        dependsOn: [],
      },
      {
        stageNumber: 2,
        key: "script_generation",
        title: "Script Generation",
        description:
          "Script Agent produces structured narration chapters for documentary pacing.",
        backendStageType: "script",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: true,
        modelCategoryHint: "text_llm (Qwen 2.5)",
        dependsOn: ["project_config"],
      },
      {
        stageNumber: 3,
        key: "script_approval",
        title: "Script Approval",
        description: "Approve spoken narration before extracting stock queries.",
        backendStageType: "script",
        backendSupported: true,
        requiresApproval: true,
        requiresGpu: false,
        modelCategoryHint: "Human Gate · Script Approval",
        dependsOn: ["script_generation"],
      },
      {
        stageNumber: 4,
        key: "scene_breakdown",
        title: "Scene Breakdown",
        description:
          "Segment approved script into timed visual beats ready for stock clip matching.",
        backendStageType: "visual",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "Scene Planner (No AI Image/Video Gen)",
        dependsOn: ["script_approval"],
      },
      {
        stageNumber: 5,
        key: "search_keyword_generation",
        title: "Search Keyword Generation",
        description:
          "Extract visual search keywords and orientation/duration constraints per scene.",
        backendStageType: null,
        backendSupported: false,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "Keyword Extractor (Planned; Local Suggestion Active)",
        dependsOn: ["scene_breakdown"],
        plannedContract: {
          endpoint: "/api/v1/projects/{project_id}/stock/keywords",
          method: "POST",
          requestSummary: "{ script_id: string, scene_ids?: string[] }",
          responseSummary:
            "{ scene_keywords: Record<string, string[]> }",
        },
      },
      {
        stageNumber: 6,
        key: "pexels_pixabay_search",
        title: "Pexels / Pixabay Search",
        description:
          "Query Pexels and Pixabay Video APIs filtered by orientation, resolution, and clip length.",
        backendStageType: null,
        backendSupported: false,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "Pexels & Pixabay API Proxy (Planned)",
        dependsOn: ["search_keyword_generation"],
        plannedContract: {
          endpoint: "/api/v1/projects/{project_id}/stock/search",
          method: "GET",
          requestSummary:
            "?query=string&provider=pexels|pixabay|both&orientation=landscape|portrait&min_duration=3",
          responseSummary:
            "{ items: Array<{ provider, external_id, preview_url, download_url, width, height, duration, license, attribution }> }",
        },
      },
      {
        stageNumber: 7,
        key: "footage_preview_selection",
        title: "Footage Preview & Selection",
        description:
          "Preview returned stock candidates or upload user-owned footage per scene.",
        backendStageType: null,
        backendSupported: false,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "Stock Candidate Picker + Manual Upload",
        dependsOn: ["pexels_pixabay_search"],
        plannedContract: {
          endpoint:
            "/api/v1/projects/{project_id}/stock/scenes/{scene_id}/select",
          method: "POST",
          requestSummary: "{ provider: string, external_id: string, download_url: string }",
          responseSummary: "{ scene_asset_id: string, attribution: string }",
        },
      },
      {
        stageNumber: 8,
        key: "footage_approval",
        title: "Footage Approval",
        description:
          "Lock selected clips and verify licensing attribution before downloading/rendering.",
        backendStageType: null,
        backendSupported: true,
        requiresApproval: true,
        requiresGpu: false,
        modelCategoryHint: "Human Gate · Footage Sign-Off",
        dependsOn: ["footage_preview_selection"],
      },
      {
        stageNumber: 9,
        key: "footage_download",
        title: "Footage Download",
        description:
          "Download approved stock clips into persistent project storage with SHA-256 checks.",
        backendStageType: null,
        backendSupported: false,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "Stock Media Downloader (Planned)",
        dependsOn: ["footage_approval"],
        plannedContract: {
          endpoint: "/api/v1/projects/{project_id}/stock/download-approved",
          method: "POST",
          requestSummary: "{ scene_ids?: string[] }",
          responseSummary: "{ downloaded_assets: number, failed: [] }",
        },
      },
      {
        stageNumber: 10,
        key: "voice_generation",
        title: "Voice Generation",
        description:
          "Synthesize narration audio via Voice Agent.",
        backendStageType: "voice",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: true,
        modelCategoryHint: "text_to_speech (XTTS-v2 / Bark)",
        dependsOn: ["script_approval"],
      },
      {
        stageNumber: 11,
        key: "narration_synchronization",
        title: "Narration Synchronization",
        description:
          "Trim and match downloaded/uploaded stock clips to narration section timestamps.",
        backendStageType: "editor",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "Editor Timeline Sync",
        dependsOn: ["footage_download", "voice_generation"],
      },
      {
        stageNumber: 12,
        key: "video_editing",
        title: "Video Editing",
        description:
          "Use FFmpeg to trim, scale, crop, color-match, and sequence footage.",
        backendStageType: "editor",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "FFmpeg Timeline Editor",
        dependsOn: ["narration_synchronization"],
      },
      {
        stageNumber: 13,
        key: "subtitles_sound_design",
        title: "Subtitles & Sound Design",
        description:
          "Add SRT/burned captions, transitions, music bed, and SFX ducking.",
        backendStageType: "editor",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "FFmpeg Audio Mixer & Subtitles",
        dependsOn: ["video_editing"],
      },
      {
        stageNumber: 14,
        key: "thumbnail",
        title: "Thumbnail",
        description:
          "Create thumbnail using an extracted stock video frame and editorial typography.",
        backendStageType: "thumbnail",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "Thumbnail Designer Agent",
        dependsOn: ["subtitles_sound_design"],
      },
      {
        stageNumber: 15,
        key: "final_render",
        title: "Final Render",
        description: "Encode and validate final documentary MP4.",
        backendStageType: "editor",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "FFmpeg Master Encoder",
        dependsOn: ["subtitles_sound_design"],
      },
      {
        stageNumber: 16,
        key: "final_review",
        title: "Final Review",
        description:
          "Inspect rendered MP4, attribution credits, audio levels, and thumbnail.",
        backendStageType: "editor",
        backendSupported: true,
        requiresApproval: true,
        requiresGpu: false,
        modelCategoryHint: "Human Gate · Final Review",
        dependsOn: ["final_render", "thumbnail"],
      },
      {
        stageNumber: 17,
        key: "delivery",
        title: "Delivery",
        description:
          "Download video, save Local Vault bundle, or publish to YouTube with explicit confirmation.",
        backendStageType: "youtube_publish",
        backendSupported: true,
        requiresApproval: true,
        requiresGpu: false,
        modelCategoryHint: "YouTube Agent & Local Vault",
        dependsOn: ["final_review"],
      },
    ],
  },
  {
    id: ProductionMode.HYBRID,
    routeSlug: "hybrid",
    code: "Mode 04",
    label: "Hybrid AI + Stock",
    tagline:
      "AI-generated characters and scenes combined with real-world stock B-roll.",
    description:
      "Unites consistent AI character scenes (plus optional LTX-Video animation) with authentic Pexels/Pixabay real-world B-roll footage under strict scene-type isolation.",
    workflowOverview:
      "Script -> Character Bible & Portraits -> Classify Scenes (AI vs Stock) -> Dual Asset Approval -> Unified FFmpeg Master",
    visualGenerationMethod:
      "AI Character Scenes (Image / Optional LTX-Video) + Stock B-Roll Clips (Pexels / Pixabay)",
    aiModelsRequired:
      "Script LLM, Image (SDXL / FLUX), Optional Video (LTX-Video), Voice (XTTS/Bark), Character Bible (planned)",
    usesAiVideoModels: true,
    stockFootageUsage: "B-Roll Scenes Only (Never replaces failed AI characters)",
    usesStockFootage: true,
    gpuUsageCategory: "Adaptive VRAM (GPU Reserved Strictly for AI Character Scenes)",
    processingComplexity: "High",
    accentHex: "#F59E0B",
    accentTextClass: "text-amber-300",
    accentBorderClass: "border-amber-400/40",
    mainAdvantages: [
      "Best balance of narrative character identity and real-world realism",
      "Saves GPU budget by offloading environment cutaways to stock B-roll",
      "Strict separation prevents silent AI/stock cross-substitution",
    ],
    guardrailRules: [
      "AI-generated characters must remain visually consistent via Character Bible.",
      "Never replace a failed AI character scene with random stock footage.",
      "Never replace unavailable stock footage with AI generation without user approval.",
    ],
    stages: [
      {
        stageNumber: 1,
        key: "project_config",
        title: "Project Configuration",
        description:
          "Lock production_mode=hybrid and configure hybrid scene proportions.",
        backendStageType: "project_config",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "SQLite Project Metadata",
        dependsOn: [],
      },
      {
        stageNumber: 2,
        key: "script_generation",
        title: "Script Generation",
        description:
          "Generate documentary script balancing host/character beats and B-roll exposition.",
        backendStageType: "script",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: true,
        modelCategoryHint: "text_llm (Qwen 2.5)",
        dependsOn: ["project_config"],
      },
      {
        stageNumber: 3,
        key: "script_approval",
        title: "Script Approval",
        description: "Approve narration script prior to character & scene routing.",
        backendStageType: "script",
        backendSupported: true,
        requiresApproval: true,
        requiresGpu: false,
        modelCategoryHint: "Human Gate · Script Approval",
        dependsOn: ["script_generation"],
      },
      {
        stageNumber: 4,
        key: "character_bible",
        title: "Character Bible",
        description:
          "Create canonical character sheets for AI-rendered subjects.",
        backendStageType: null,
        backendSupported: false,
        requiresApproval: false,
        requiresGpu: true,
        modelCategoryHint: "Character Bible Builder (Planned)",
        dependsOn: ["script_approval"],
        plannedContract: {
          endpoint: "/api/v1/projects/{project_id}/characters/bible",
          method: "POST",
          requestSummary: "{ script_id: string }",
          responseSummary: "{ characters: [] }",
        },
      },
      {
        stageNumber: 5,
        key: "character_references",
        title: "Character References",
        description:
          "Generate AI character reference portraits for visual consistency.",
        backendStageType: null,
        backendSupported: false,
        requiresApproval: false,
        requiresGpu: true,
        modelCategoryHint: "Portrait Generator (Planned)",
        dependsOn: ["character_bible"],
        plannedContract: {
          endpoint:
            "/api/v1/projects/{project_id}/characters/{character_id}/portraits",
          method: "POST",
          requestSummary: "{ model_id: string }",
          responseSummary: "{ asset_id: string }",
        },
      },
      {
        stageNumber: 6,
        key: "character_approval",
        title: "Character Approval",
        description:
          "Approve character appearance before generating character scenes.",
        backendStageType: null,
        backendSupported: false,
        requiresApproval: true,
        requiresGpu: false,
        modelCategoryHint: "Human Gate · Character Lock (Planned)",
        dependsOn: ["character_references"],
        plannedContract: {
          endpoint:
            "/api/v1/projects/{project_id}/characters/{character_id}/approve",
          method: "POST",
          requestSummary: "{ approved_asset_id: string }",
          responseSummary: "{ approved: true }",
        },
      },
      {
        stageNumber: 7,
        key: "scene_classification",
        title: "Scene Classification",
        description:
          "Route each scene into AI Character Scene, AI Animated Character Scene, or Stock B-roll Scene.",
        backendStageType: null,
        backendSupported: false,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "Hybrid Source Router (Planned)",
        dependsOn: ["character_approval"],
        plannedContract: {
          endpoint:
            "/api/v1/projects/{project_id}/visual/scenes/classify-source",
          method: "POST",
          requestSummary: "{ scene_ids: string[] }",
          responseSummary:
            "{ routes: Record<string, 'ai_character'|'ai_animated_character'|'stock_broll'> }",
        },
      },
      {
        stageNumber: 8,
        key: "ai_character_scene_generation",
        title: "AI Character Scene Generation",
        description:
          "Generate AI images strictly for scenes classified as AI character sequences.",
        backendStageType: "visual",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: true,
        modelCategoryHint: "image_generation (SDXL / FLUX)",
        dependsOn: ["scene_classification"],
      },
      {
        stageNumber: 9,
        key: "ai_scene_approval",
        title: "AI Scene Approval",
        description:
          "Approve AI character scene visuals; never auto-fallback to stock on failure.",
        backendStageType: "visual",
        backendSupported: true,
        requiresApproval: true,
        requiresGpu: false,
        modelCategoryHint: "Human Gate · AI Scene Approval",
        dependsOn: ["ai_character_scene_generation"],
      },
      {
        stageNumber: 10,
        key: "optional_ai_video_animation",
        title: "Optional AI Video Animation",
        description:
          "Animate selected AI character scenes with LTX-Video I2V when motion is enabled.",
        backendStageType: "visual",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: true,
        modelCategoryHint: "image_to_video (LTX-Video · Optional)",
        dependsOn: ["ai_scene_approval"],
      },
      {
        stageNumber: 11,
        key: "stock_broll_search",
        title: "Stock B-roll Search",
        description:
          "Search Pexels/Pixabay for non-character real-world B-roll scenes.",
        backendStageType: null,
        backendSupported: false,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "Pexels & Pixabay API Proxy (Planned)",
        dependsOn: ["scene_classification"],
        plannedContract: {
          endpoint: "/api/v1/projects/{project_id}/stock/search",
          method: "GET",
          requestSummary: "?query=string&provider=both",
          responseSummary: "{ items: [] }",
        },
      },
      {
        stageNumber: 12,
        key: "stock_footage_approval",
        title: "Stock Footage Approval",
        description:
          "Preview and approve selected B-roll clips (or upload local B-roll).",
        backendStageType: null,
        backendSupported: false,
        requiresApproval: true,
        requiresGpu: false,
        modelCategoryHint: "Human Gate · Stock B-Roll Approval (Planned)",
        dependsOn: ["stock_broll_search"],
        plannedContract: {
          endpoint: "/api/v1/projects/{project_id}/stock/approve",
          method: "POST",
          requestSummary: "{ scene_selections: Record<string, string> }",
          responseSummary: "{ approved_count: number }",
        },
      },
      {
        stageNumber: 13,
        key: "voice_generation",
        title: "Voice Generation",
        description:
          "Synthesize unified voice narration across AI and stock scenes.",
        backendStageType: "voice",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: true,
        modelCategoryHint: "text_to_speech (XTTS-v2 / Bark)",
        dependsOn: ["script_approval"],
      },
      {
        stageNumber: 14,
        key: "scene_synchronization",
        title: "Scene Synchronization",
        description:
          "Synchronize AI clips, stock B-roll, and voiceover timings.",
        backendStageType: "editor",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "Editor Timeline Sync",
        dependsOn: [
          "optional_ai_video_animation",
          "stock_footage_approval",
          "voice_generation",
        ],
      },
      {
        stageNumber: 15,
        key: "hybrid_video_assembly",
        title: "Hybrid Video Assembly",
        description:
          "Combine AI character shots and real-world B-roll clips using FFmpeg.",
        backendStageType: "editor",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "FFmpeg Multi-Source Assembly",
        dependsOn: ["scene_synchronization"],
      },
      {
        stageNumber: 16,
        key: "subtitles_sound_design",
        title: "Subtitles & Sound Design",
        description:
          "Apply subtitles, music beds, sound effects, and transitions.",
        backendStageType: "editor",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "FFmpeg Audio Mixer & Subtitles",
        dependsOn: ["hybrid_video_assembly"],
      },
      {
        stageNumber: 17,
        key: "thumbnail",
        title: "Thumbnail",
        description:
          "Design thumbnail combining character focal imagery with editorial typography.",
        backendStageType: "thumbnail",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "Thumbnail Designer Agent",
        dependsOn: ["subtitles_sound_design"],
      },
      {
        stageNumber: 18,
        key: "final_render",
        title: "Final Render",
        description: "Encode and validate final hybrid master MP4.",
        backendStageType: "editor",
        backendSupported: true,
        requiresApproval: false,
        requiresGpu: false,
        modelCategoryHint: "FFmpeg Master Encoder",
        dependsOn: ["subtitles_sound_design"],
      },
      {
        stageNumber: 19,
        key: "final_review",
        title: "Final Review",
        description:
          "Review final video, visual consistency, and audio balance before export.",
        backendStageType: "editor",
        backendSupported: true,
        requiresApproval: true,
        requiresGpu: false,
        modelCategoryHint: "Human Gate · Final Review",
        dependsOn: ["final_render", "thumbnail"],
      },
      {
        stageNumber: 20,
        key: "delivery",
        title: "Delivery",
        description:
          "Download MP4, save Local Vault copy, or confirm YouTube upload.",
        backendStageType: "youtube_publish",
        backendSupported: true,
        requiresApproval: true,
        requiresGpu: false,
        modelCategoryHint: "YouTube Agent & Local Vault",
        dependsOn: ["final_review"],
      },
    ],
  },
];
