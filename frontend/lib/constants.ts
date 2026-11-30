import {
  AgentId,
  AgentLifecycleState,
  AgentStatus,
  ProductionMode,
} from "@/types/api";

export interface ProductionModeDescriptor {
  id: ProductionMode;
  label: string;
  summary: string;
  visualPipeline: string;
  gpuRequirement: string;
}

export const PRODUCTION_MODES: ProductionModeDescriptor[] = [
  {
    id: ProductionMode.AI_VIDEO,
    label: "AI Video",
    summary:
      "End-to-end generative video clips synthesized scene-by-scene from the structured documentary script.",
    visualPipeline: "Generative Motion Clips + AI Transitions",
    gpuRequirement: "High VRAM (Colab / Kaggle GPU)",
  },
  {
    id: ProductionMode.AI_CINEMATIC,
    label: "AI Cinematic",
    summary:
      "High-resolution stylized keyframes with camera motion, atmospheric lighting, and documentary pacing.",
    visualPipeline: "Cinematic Keyframes + Parallax Motion",
    gpuRequirement: "Moderate-High VRAM (Colab / Kaggle GPU)",
  },
  {
    id: ProductionMode.STOCK_VIDEO,
    label: "Stock Video",
    summary:
      "Curated licensed B-roll and archival media matched semantically to narration timestamps.",
    visualPipeline: "Semantic Stock Retrieval + Color Grading",
    gpuRequirement: "Minimal (Audio & FFmpeg Encoding)",
  },
  {
    id: ProductionMode.HYBRID,
    label: "Hybrid",
    summary:
      "Combines real-world documentary stock footage with custom AI-generated reconstructions where archival gaps exist.",
    visualPipeline: "Stock B-Roll + Targeted AI Reconstructions",
    gpuRequirement: "Adaptive GPU Allocation",
  },
];

export const REGISTERED_AGENTS: AgentStatus[] = [
  {
    agent_id: AgentId.SCRIPT_AGENT,
    name: "Script Agent",
    stage_order: 1,
    description:
      "Generates structured documentary narratives, chapter timings, and versioned script revisions.",
    state: AgentLifecycleState.IDLE,
    implemented: true,
    requires_gpu: false,
    planned_phase: "Phase 7",
    capabilities: ["Topic Research", "Script Structuring", "Section Versioning"],
    last_run_at: null,
    error_message: null,
  },
  {
    agent_id: AgentId.VOICE_AGENT,
    name: "Voice Agent",
    stage_order: 2,
    description:
      "Produces studio-grade narration audio tracks and validates per-section and combined audio.",
    state: AgentLifecycleState.IDLE,
    implemented: true,
    requires_gpu: true,
    planned_phase: "Phase 7",
    capabilities: ["TTS Synthesis", "Voice Preview", "Audio Processing"],
    last_run_at: null,
    error_message: null,
  },
  {
    agent_id: AgentId.VISUAL_GENERATION_AGENT,
    name: "Visual Generation Agent",
    stage_order: 3,
    description:
      "Plans scenes from approved scripts and generates validated reference images and I2V/T2V video clips.",
    state: AgentLifecycleState.IDLE,
    implemented: true,
    requires_gpu: true,
    planned_phase: "Phase 8",
    capabilities: [
      "Scene Planning",
      "Visual Prompting",
      "Image-to-Video",
      "Text-to-Video",
      "Clip Validation",
    ],
    last_run_at: null,
    error_message: null,
  },
  {
    agent_id: AgentId.VIDEO_EDITOR_AGENT,
    name: "Video Editor Agent",
    stage_order: 4,
    description:
      "Assembles multi-track timelines, transitions, audio ducking, subtitles, and renders validated MP4 exports.",
    state: AgentLifecycleState.IDLE,
    implemented: true,
    requires_gpu: false,
    planned_phase: "Phase 9",
    capabilities: [
      "Timeline Assembly",
      "Transitions & Effects",
      "Audio Mixing",
      "Subtitles & Text Overlays",
      "FFmpeg Rendering",
    ],
    last_run_at: null,
    error_message: null,
  },
  {
    agent_id: AgentId.THUMBNAIL_AGENT,
    name: "Thumbnail Designer Agent",
    stage_order: 5,
    description:
      "Analyzes rendered master videos, extracts keyframes, generates multi-concept thumbnails, and exports validated editable covers.",
    state: AgentLifecycleState.IDLE,
    implemented: true,
    requires_gpu: false,
    planned_phase: "Phase 10",
    capabilities: [
      "Video Keyframe Analysis",
      "Multi-Concept Variants",
      "Editable Layers & Logo",
      "YouTube Validation",
    ],
    last_run_at: null,
    error_message: null,
  },
  {
    agent_id: AgentId.YOUTUBE_UPLOADER_AGENT,
    name: "YouTube Content & Publishing Agent",
    stage_order: 6,
    description:
      "Generates grounded YouTube titles, descriptions, tags, categories, and chapters; connects via OAuth 2.0; and executes confirmed uploads.",
    state: AgentLifecycleState.IDLE,
    implemented: true,
    requires_gpu: false,
    planned_phase: "Phase 10",
    capabilities: [
      "Metadata & Chapters",
      "OAuth 2.0 Channel Link",
      "Resumable Video Upload",
      "Custom Thumbnail Upload",
    ],
    last_run_at: null,
    error_message: null,
  },
];

export const VIDEO_TYPES = [
  "Documentary",
  "Deep Dive Essay",
  "Technical Explainer",
  "Case Study",
  "Short Documentary",
] as const;

export const VIDEO_STYLES = [
  "Atmospheric Realism",
  "Archival Telemetry",
  "Clean Industrial",
  "Historical Reconstruction",
  "Precision Scientific",
  "Minimalist Editorial",
] as const;

export const MOTION_STYLES = [
  {
    id: "realistic",
    label: "Realistic",
    description: "Natural camera drift, documentary pans, and grounded pacing.",
  },
  {
    id: "cinematic",
    label: "Cinematic",
    description: "Dramatic parallax depth, slow push-ins, and filmic transitions.",
  },
  {
    id: "animated",
    label: "Animated",
    description: "Dynamic illustrated motion graphics and stylized scene transitions.",
  },
  {
    id: "mixed",
    label: "Mixed",
    description: "Adaptive blend of archival motion and stylized generative sequences.",
  },
] as const;

