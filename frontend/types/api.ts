/**
 * Canonical TypeScript API contracts for DocuStudio_AI (Phase 5).
 * Kept strictly synchronized with backend/app/schemas/*.py.
 */

export enum ProductionMode {
  AI_VIDEO = "ai_video",
  AI_CINEMATIC = "ai_cinematic",
  STOCK_VIDEO = "stock_video",
  HYBRID = "hybrid",
}

export enum AspectRatio {
  LANDSCAPE_16_9 = "16:9",
  VERTICAL_9_16 = "9:16",
}

export enum ProjectLifecycleState {
  DRAFT = "draft",
  CONFIGURED = "configured",
  IN_PROGRESS = "in_progress",
  RECOVERABLE = "recoverable",
  COMPLETED = "completed",
  FAILED = "failed",
}

export enum StageStatus {
  PENDING = "pending",
  RUNNING = "running",
  COMPLETED = "completed",
  INTERRUPTED = "interrupted",
  FAILED = "failed",
  SKIPPED = "skipped",
}

export enum JobStatus {
  QUEUED = "queued",
  RUNNING = "running",
  INTERRUPTED = "interrupted",
  COMPLETED = "completed",
  FAILED = "failed",
  CANCELLED = "cancelled",
}

export enum AssetType {
  SCRIPT = "script",
  AUDIO = "audio",
  IMAGE = "image",
  VIDEO = "video",
  THUMBNAIL = "thumbnail",
  SUBTITLE = "subtitle",
  EXPORT = "export",
  LOG = "log",
}

export interface ProjectConfig {
  production_mode: ProductionMode;
  mode_locked: boolean;
  aspect_ratio: AspectRatio;
  target_duration_minutes: number;
  language: string;
  voice_profile: string;
  auto_checkpoint_recovery: boolean;
}

export interface ProjectCreateRequest {
  project_name: string;
  description: string;
  youtube_channel: string;
  production_mode: ProductionMode;
  mode_locked: boolean;
  video_type: string;
  video_style: string;
  resolution: string;
  duration: number;
  aspect_ratio: AspectRatio;
  motion_style: string;
  voice_settings: Record<string, unknown>;
  subtitle_settings: Record<string, unknown>;
  music_settings: Record<string, unknown>;
  auto_checkpoint_recovery: boolean;
}

export interface ProjectUpdateRequest {
  project_name?: string;
  description?: string;
  youtube_channel?: string;
  video_type?: string;
  video_style?: string;
  resolution?: string;
  duration?: number;
  aspect_ratio?: AspectRatio;
  motion_style?: string;
  voice_settings?: Record<string, unknown>;
  subtitle_settings?: Record<string, unknown>;
  music_settings?: Record<string, unknown>;
  auto_checkpoint_recovery?: boolean;
}

export interface ProjectStageResponse {
  stage_id: string;
  project_id: string;
  stage_name: string;
  stage_status: StageStatus;
  stage_order: number;
  progress: number;
  started_at: string | null;
  completed_at: string | null;
}

export interface ProductionJobResponse {
  job_id: string;
  project_id: string;
  job_type: string;
  status: JobStatus;
  progress: number;
  current_stage: string | null;
  runtime_session_id: string | null;
  started_at: string;
  completed_at: string | null;
  error_message: string | null;
}

export interface ProjectAssetResponse {
  asset_id: string;
  project_id: string;
  stage_id: string | null;
  filename: string;
  asset_type: AssetType;
  storage_path: string;
  file_size: number;
  mime_type: string;
  checksum: string;
  exists_on_disk: boolean;
  checksum_valid: boolean;
  created_at: string;
}

export interface CheckpointResponse {
  checkpoint_id: string;
  project_id: string;
  job_id: string | null;
  checkpoint_name: string;
  stage_name: string;
  stage_order: number;
  progress: number;
  state_data: Record<string, unknown>;
  is_valid: boolean;
  created_at: string;
}

export interface RecoveryPlanResponse {
  project_id: string;
  recoverable: boolean;
  latest_checkpoint_id: string | null;
  latest_checkpoint_name: string | null;
  latest_checkpoint_at: string | null;
  completed_stages: string[];
  resume_from_stage: string | null;
  resume_from_stage_order: number | null;
  verified_asset_count: number;
  missing_assets: string[];
  corrupted_assets: string[];
  diagnostic_message: string;
}

export interface Project {
  id: string;
  project_id: string;
  project_name: string;
  title: string;
  description: string;
  youtube_channel: string;
  production_mode: ProductionMode;
  mode_locked: boolean;
  video_type: string;
  video_style: string;
  resolution: string;
  duration: number;
  aspect_ratio: AspectRatio;
  motion_style: string;
  voice_settings: Record<string, unknown>;
  subtitle_settings: Record<string, unknown>;
  music_settings: Record<string, unknown>;
  auto_checkpoint_recovery: boolean;
  status: ProjectLifecycleState;
  project_status: ProjectLifecycleState;
  progress: number;
  current_stage: string | null;
  completed_stages: string[];
  last_error: string | null;
  asset_count: number;
  checkpoint_count: number;
  storage_usage_bytes: number;
  latest_checkpoint_id: string | null;
  latest_checkpoint_at: string | null;
  created_at: string;
  updated_at: string;
  last_opened_at: string | null;
}

export interface ProjectDetailResponse {
  project: Project;
  stages: ProjectStageResponse[];
  assets: ProjectAssetResponse[];
  history: ProductionJobResponse[];
  checkpoints: CheckpointResponse[];
  recovery: RecoveryPlanResponse;
}

export interface ProjectListResponse {
  items: Project[];
  total: number;
  limit: number;
  offset: number;
}

export interface ProjectAssetsListResponse {
  project_id: string;
  assets: ProjectAssetResponse[];
  total_size_bytes: number;
  missing_count: number;
  corrupted_count: number;
}

export interface ProjectHistoryResponse {
  project_id: string;
  jobs: ProductionJobResponse[];
  stages: ProjectStageResponse[];
}

export interface ProjectProgressResponse {
  project_id: string;
  project_status: ProjectLifecycleState;
  progress: number;
  current_stage: string | null;
  completed_stages: string[];
  stages: ProjectStageResponse[];
  latest_checkpoint: CheckpointResponse | null;
  recovery: RecoveryPlanResponse;
}

export interface CheckpointCreateRequest {
  checkpoint_name?: string | null;
  stage_name?: string | null;
  progress?: number | null;
  runtime_session_id?: string | null;
}

export interface ProjectResumeRequest {
  checkpoint_id?: string | null;
  runtime_session_id?: string | null;
}

export interface ProjectResumeResponse {
  project: Project;
  job: ProductionJobResponse;
  restored_checkpoint: CheckpointResponse | null;
  recovery: RecoveryPlanResponse;
  resumed_from_stage: string | null;
}

export interface ProjectDeleteResponse {
  project_id: string;
  deleted: boolean;
  files_removed: boolean;
}

export interface StorageSummaryResponse {
  storage_backend: string;
  storage_available: boolean;
  project_count: number;
  total_assets: number;
  total_checkpoints: number;
  total_usage_bytes: number;
}

export enum RuntimeProvider {
  NONE = "none",
  COLAB = "colab",
  KAGGLE = "kaggle",
  LOCAL = "local",
}

export enum RuntimeConnectionState {
  NOT_CONNECTED = "not_connected",
  WAITING_FOR_PAIRING = "waiting_for_pairing",
  CONNECTING = "connecting",
  CONNECTED = "connected",
  RECONNECTING = "reconnecting",
  DISCONNECTED = "disconnected",
  REVOKED = "revoked",
  EXPIRED = "expired",
  ERROR = "error",
}

export interface GPUDeviceInfo {
  index: number;
  name: string;
  total_vram_mb: number | null;
  used_vram_mb: number | null;
  available_vram_mb: number | null;
  uuid?: string | null;
  compute_capability?: string | null;
  utilization_percent?: number | null;
}

export interface WorkerHardwareInfo {
  gpus: GPUDeviceInfo[];
  gpu_count: number;
  cuda_available: boolean;
  cuda_version: string | null;
  pytorch_version: string | null;
  system_ram_total_mb: number | null;
  system_ram_available_mb: number | null;
  cpu_count: number | null;
  os: string | null;
  python_version: string | null;
  disk_total_mb?: number | null;
  disk_available_mb?: number | null;
}

export interface RuntimeSessionSummary {
  session_id: string;
  provider: RuntimeProvider;
  status: RuntimeConnectionState;
  worker_label: string;
  connected_at: string;
  last_heartbeat: string;
  expires_at: string;
  revoked_at: string | null;
  disconnected_at: string | null;
  duration_seconds: number;
  hardware: WorkerHardwareInfo;
}

export interface RuntimeStatus {
  connected: boolean;
  provider: RuntimeProvider;
  runtime_status: RuntimeConnectionState;
  runtime_url_configured: boolean;
  gpu_available: boolean;
  gpu_name: string | null;
  gpu_memory_total_mb: number | null;
  gpu_memory_used_mb: number | null;
  system_ram_total_mb: number | null;
  system_ram_available_mb: number | null;
  disk_total_mb?: number | null;
  disk_available_mb?: number | null;
  last_successful_connection: string | null;
  diagnostic_message: string;
  supports_lifecycle_control: boolean;
  checked_at: string;
  active_session_id: string | null;
  active_worker_label: string | null;
  last_heartbeat: string | null;
  session_expires_at: string | null;
  session_duration_seconds: number | null;
  gpu_count: number;
  gpus: GPUDeviceInfo[];
  cuda_available: boolean;
  cuda_version: string | null;
  pytorch_version: string | null;
  active_sessions: RuntimeSessionSummary[];
  waiting_pairing_count: number;
  heartbeat_interval_seconds: number;
}

export interface RuntimePairRequest {
  provider: RuntimeProvider;
  worker_label?: string | null;
}

export interface RuntimePairResponse {
  token_id: string;
  token_prefix: string;
  pairing_token: string;
  provider: RuntimeProvider;
  worker_label: string | null;
  created_at: string;
  expires_at: string;
  ttl_seconds: number;
  heartbeat_interval_seconds: number;
}

export interface RuntimeRevokeRequest {
  session_id?: string | null;
  provider?: RuntimeProvider | null;
  revoke_all?: boolean;
}

export interface RuntimeRevokeResponse {
  revoked_session_ids: string[];
  revoked_count: number;
  status: RuntimeConnectionState;
  revoked_at: string;
}

export interface RuntimeTestConnectionRequest {
  connection_url: string;
  provider?: RuntimeProvider;
}

export interface RuntimeTestConnectionResponse {
  reachable: boolean;
  provider: RuntimeProvider;
  normalized_url: string;
  http_status: number | null;
  latency_ms: number | null;
  diagnostic_message: string;
  checked_at: string;
}

export enum AgentId {
  SCRIPT_AGENT = "script_agent",
  VOICE_AGENT = "voice_agent",
  VISUAL_GENERATION_AGENT = "visual_generation_agent",
  VIDEO_EDITOR_AGENT = "video_editor_agent",
  THUMBNAIL_AGENT = "thumbnail_agent",
  YOUTUBE_UPLOADER_AGENT = "youtube_uploader_agent",
}

export enum AgentLifecycleState {
  REGISTERED = "registered",
  IDLE = "idle",
  QUEUED = "queued",
  RUNNING = "running",
  COMPLETED = "completed",
  FAILED = "failed",
  DISABLED = "disabled",
}

export interface AgentStatus {
  agent_id: AgentId;
  name: string;
  stage_order: number;
  description: string;
  state: AgentLifecycleState;
  implemented: boolean;
  requires_gpu: boolean;
  planned_phase: string;
  capabilities: string[];
  last_run_at: string | null;
  error_message: string | null;
}

export interface ApiResponse<T> {
  success: boolean;
  message: string;
  data: T;
  timestamp: string;
}

export interface ErrorDetail {
  code: string;
  message: string;
  field: string | null;
}

export interface ErrorResponse {
  success: false;
  error: ErrorDetail;
  details: ErrorDetail[];
  path: string;
  timestamp: string;
}

export interface HealthResponse {
  status: string;
  application_name: string;
  application_version: string;
  phase: string;
  environment: string;
  timestamp: string;
}

export interface SystemInfoResponse {
  app_name: string;
  backend_version: string;
  api_version: string;
  phase: string;
  environment: string;
  python_version: string;
  operating_system: string;
  architecture: string;
  cpu_cores: number | null;
  cpu_model: string | null;
  system_memory_total_mb: number | null;
  system_memory_available_mb: number | null;
  uptime_seconds: number;
  runtime_provider: string;
  api_prefix: string;
  storage_backend: string;
  registered_agents_count: number;
  supported_production_modes: string[];
  registered_agents: string[];
  timestamp: string;
}

// ---------------------------------------------------------------------------
// Phase 6: GPU Resource Management & AI Model Manager Contracts
// ---------------------------------------------------------------------------

export enum ModelCategory {
  TEXT_LLM = "text_llm",
  IMAGE_GENERATION = "image_generation",
  IMAGE_TO_VIDEO = "image_to_video",
  TEXT_TO_VIDEO = "text_to_video",
  AUDIO_GENERATION = "audio_generation",
  TEXT_TO_SPEECH = "text_to_speech",
  VIDEO_UPSCALING = "video_upscaling",
  VIDEO_ENHANCEMENT = "video_enhancement",
}

export enum PrecisionMode {
  FP32 = "fp32",
  FP16 = "fp16",
  BF16 = "bf16",
  FP8 = "fp8",
  INT8 = "int8",
  INT4 = "int4",
}

export enum ModelCompatibilityStatus {
  COMPATIBLE = "compatible",
  COMPATIBLE_WITH_OPTIMIZATION = "compatible_with_optimization",
  INSUFFICIENT_VRAM = "insufficient_vram",
  INSUFFICIENT_RAM = "insufficient_ram",
  INSUFFICIENT_DISK = "insufficient_disk",
  UNSUPPORTED_GPU = "unsupported_gpu",
  MISSING_DEPENDENCIES = "missing_dependencies",
  UNKNOWN_COMPATIBILITY = "unknown_compatibility",
}

export enum ModelOperationType {
  DOWNLOAD_MODEL = "download_model",
  INSTALL_DEPENDENCIES = "install_dependencies",
  VALIDATE_MODEL = "validate_model",
  LOAD_MODEL = "load_model",
  UNLOAD_MODEL = "unload_model",
  RELOAD_MODEL = "reload_model",
  DELETE_CACHE = "delete_cache",
  HEALTH_CHECK = "health_check",
  HARDWARE_REFRESH = "hardware_refresh",
}

export enum ModelOperationStatus {
  QUEUED = "queued",
  RUNNING = "running",
  COMPLETED = "completed",
  FAILED = "failed",
  CANCELLED = "cancelled",
  INTERRUPTED = "interrupted",
}

export enum ModelLoadStatus {
  NOT_LOADED = "not_loaded",
  LOADING = "loading",
  LOADED = "loaded",
  UNLOADING = "unloading",
  ERROR = "error",
  DISCONNECTED = "disconnected",
}

export enum GPUAllocationStrategy {
  SINGLE_GPU = "single_gpu",
  MULTI_GPU_BALANCED = "multi_gpu_balanced",
  CPU_OFFLOAD = "cpu_offload",
}

export enum StoragePersistenceType {
  PERSISTENT = "persistent",
  TEMPORARY_SESSION = "temporary_session",
}

export interface ModelDefinition {
  model_id: string;
  display_name: string;
  category: ModelCategory;
  huggingface_repo: string;
  description: string;
  version: string;
  disk_size_gb: number;
  min_vram_gb: number;
  recommended_vram_gb: number;
  min_system_ram_gb: number;
  supported_precisions: PrecisionMode[];
  default_precision: PrecisionMode;
  optimized_vram_gb: Record<string, number>;
  compute_capability_min: string | null;
  supports_cpu_offload: boolean;
  supports_multi_gpu: boolean;
  requires_cuda: boolean;
  requires_hf_token: boolean;
  license_name: string;
  license_url: string | null;
  required_dependencies: string[];
  tags: string[];
  specs_verified: boolean;
  estimated_specs: boolean;
  verification_note: string;
  is_builtin: boolean;
  created_at: string;
}

export interface ModelCompatibility {
  model_id: string;
  status: ModelCompatibilityStatus;
  compatible: boolean;
  recommended_gpu_indices: number[];
  recommended_precision: PrecisionMode | null;
  recommended_strategy: GPUAllocationStrategy;
  estimated_vram_required_gb: number;
  max_single_gpu_available_gb: number | null;
  available_ram_gb: number | null;
  available_disk_gb: number | null;
  reasons: string[];
  warnings: string[];
  optimization_options: string[];
  missing_dependencies: string[];
  specs_verified: boolean;
  verification_note: string;
}

export interface ModelCacheEntry {
  model_id: string;
  runtime_session_id: string;
  category: ModelCategory;
  huggingface_repo: string;
  version: string;
  local_path: string;
  size_bytes: number;
  file_count: number;
  checksum_sha256: string | null;
  checksum_verified: boolean;
  is_complete: boolean;
  storage_persistence_type: StoragePersistenceType;
  partial_files: string[];
  error_message: string | null;
  downloaded_at: string;
  last_used_at: string;
}

export interface LoadedModelInstance {
  instance_id: string;
  model_id: string;
  runtime_session_id: string;
  load_status: ModelLoadStatus;
  gpu_indices: number[];
  precision: PrecisionMode;
  strategy: GPUAllocationStrategy;
  vram_consumed_mb: number;
  load_time_seconds: number | null;
  health_status: string;
  error_message: string | null;
  loaded_at: string;
  last_health_check: string | null;
}

export interface ModelCatalogItem {
  model: ModelDefinition;
  compatibility: ModelCompatibility;
  cache_entry: ModelCacheEntry | null;
  loaded_instance: LoadedModelInstance | null;
}

export interface ModelListResponse {
  items: ModelCatalogItem[];
  total: number;
  downloaded_count: number;
  loaded_count: number;
  active_runtime_session_id: string | null;
  runtime_connected: boolean;
  provider: string;
}

export interface ModelRegisterRequest {
  model_id: string;
  display_name: string;
  category: ModelCategory;
  huggingface_repo: string;
  description?: string;
  version?: string;
  disk_size_gb?: number;
  min_vram_gb?: number;
  recommended_vram_gb?: number;
  min_system_ram_gb?: number;
  supported_precisions?: PrecisionMode[];
  default_precision?: PrecisionMode;
  supports_cpu_offload?: boolean;
  supports_multi_gpu?: boolean;
  requires_cuda?: boolean;
  requires_hf_token?: boolean;
  license_name?: string;
  verification_note?: string;
}

export interface ModelLoadRequest {
  gpu_index?: number | null;
  precision?: PrecisionMode | null;
  strategy?: GPUAllocationStrategy | null;
  allow_cpu_offload?: boolean;
}

export interface ModelOperation {
  operation_id: string;
  model_id: string;
  operation_type: ModelOperationType;
  runtime_session_id: string | null;
  execution_target: string;
  status: ModelOperationStatus;
  progress_percent: number;
  downloaded_bytes: number;
  total_bytes: number | null;
  speed_mbps: number | null;
  cancel_requested: boolean;
  parameters: Record<string, unknown>;
  result_payload: Record<string, unknown>;
  message: string;
  error_message: string | null;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
}

export interface ModelOperationListResponse {
  operations: ModelOperation[];
  active_count: number;
}

export interface ModelHealthResponse {
  model_id: string;
  instance_id: string | null;
  healthy: boolean;
  status: string;
  checked_at: string;
  gpu_indices: number[];
  vram_consumed_mb: number;
  cache_present: boolean;
  runtime_connected: boolean;
  issues: string[];
}

export interface GPUReservation {
  reservation_id: string;
  model_id: string;
  runtime_session_id: string;
  gpu_index: number;
  gpu_uuid: string | null;
  reserved_vram_mb: number;
  strategy: GPUAllocationStrategy;
  precision: PrecisionMode;
  created_at: string;
}

export interface GPUDeviceMonitorItem {
  index: number;
  name: string;
  uuid: string | null;
  compute_capability: string | null;
  utilization_percent: number | null;
  total_vram_mb: number | null;
  used_vram_mb: number | null;
  available_vram_mb: number | null;
  reserved_vram_mb: number;
  unreserved_available_vram_mb: number | null;
  loaded_models: LoadedModelInstance[];
}

export interface GPUDevicesResponse {
  runtime_connected: boolean;
  provider: string;
  active_session_id: string | null;
  cuda_available: boolean;
  cuda_version: string | null;
  pytorch_version: string | null;
  system_ram_total_mb: number | null;
  system_ram_available_mb: number | null;
  disk_total_mb: number | null;
  disk_available_mb: number | null;
  devices: GPUDeviceMonitorItem[];
}

export interface GPUResourcesResponse {
  active_session_id: string | null;
  runtime_connected: boolean;
  provider: string;
  devices: GPUDeviceMonitorItem[];
  reservations: GPUReservation[];
  loaded_models: LoadedModelInstance[];
}

export interface ModelCacheSummaryResponse {
  cache_dir: string;
  persistence_type: StoragePersistenceType;
  runtime_session_id: string;
  runtime_connected: boolean;
  cached_models_count: number;
  complete_models_count: number;
  incomplete_models_count: number;
  total_cached_bytes: number;
  disk_total_mb: number | null;
  disk_available_mb: number | null;
  entries: ModelCacheEntry[];
}

export interface ModelCacheDeleteResponse {
  model_id: string;
  deleted: boolean;
  operation: ModelOperation | null;
  message: string;
}

export interface FallbackConfigItem {
  task_key: string;
  category: ModelCategory;
  primary_model_id: string;
  fallback_model_ids: string[];
  auto_fallback_enabled: boolean;
  updated_at?: string | null;
}

export interface FallbackCandidateEvaluation {
  model_id: string;
  role: string;
  compatible: boolean;
  compatibility_status: ModelCompatibilityStatus;
  cached: boolean;
  reason: string;
}

export interface FallbackResolutionResponse {
  task_key: string;
  category: ModelCategory;
  selected_model_id: string | null;
  used_fallback: boolean;
  fallback_reason: string | null;
  evaluations: FallbackCandidateEvaluation[];
}

export interface FallbackListResponse {
  configs: FallbackConfigItem[];
  resolutions: FallbackResolutionResponse[];
}

// ---------------------------------------------------------------------------
// Phase 7: Script & Voice Generation Agents Contracts
// ---------------------------------------------------------------------------

export enum AudioGenerationMode {
  FULL_SCRIPT = "full_script",
  SECTION_BY_SECTION = "section_by_section",
  BATCH_COMBINED = "batch_combined",
}

export enum AudioOutputFormat {
  WAV = "wav",
  MP3 = "mp3",
}

export interface ScriptSection {
  section_id: string;
  script_id: string;
  project_id: string;
  section_order: number;
  section_type: string;
  section_title: string;
  narration_text: string;
  word_count: number;
  estimated_duration_seconds: number;
  created_at: string;
  updated_at: string;
}

export interface ScriptVersion {
  version_id: string;
  script_id: string;
  project_id: string;
  version_number: number;
  title: string;
  introduction: string;
  conclusion: string;
  full_narration_text: string;
  sections_snapshot: Array<Record<string, unknown>>;
  total_word_count: number;
  estimated_duration_seconds: number;
  model_info: Record<string, unknown>;
  generation_settings: Record<string, unknown>;
  change_note: string;
  is_approved_snapshot: boolean;
  created_at: string;
}

export interface ScriptDetail {
  script_id: string;
  project_id: string;
  title: string;
  topic: string;
  language: string;
  target_audience: string;
  category: string;
  writing_style: string;
  tone: string;
  script_format: string;
  target_duration_minutes: number;
  estimated_duration_seconds: number;
  total_word_count: number;
  introduction: string;
  sections: ScriptSection[];
  conclusion: string;
  full_narration_text: string;
  model_info: Record<string, unknown>;
  generation_settings: Record<string, unknown>;
  status: string;
  current_version: number;
  approved_version: number | null;
  is_approved: boolean;
  approved_at: string | null;
  asset_id: string | null;
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

export interface ScriptGenerateRequest {
  topic: string;
  title?: string | null;
  language?: string;
  target_audience?: string;
  category?: string;
  target_duration_minutes?: number;
  writing_style?: string;
  tone?: string;
  script_format?: string;
  additional_instructions?: string;
  include_cta?: boolean;
  model_id?: string | null;
  allow_fallback?: boolean;
  unload_after?: boolean;
}

export interface ScriptSectionEditItem {
  section_id?: string | null;
  section_title: string;
  narration_text: string;
  section_order: number;
  section_type?: string;
}

export interface ScriptUpdateRequest {
  title?: string | null;
  introduction?: string | null;
  conclusion?: string | null;
  sections?: ScriptSectionEditItem[] | null;
  change_note?: string;
}

export interface ScriptRegenerateSectionRequest {
  instructions?: string;
  model_id?: string | null;
  allow_fallback?: boolean;
}

export interface ScriptApproveRequest {
  change_note?: string;
}

export interface ScriptRestoreVersionRequest {
  change_note?: string | null;
}

export interface ScriptListResponse {
  project_id: string;
  scripts: ScriptDetail[];
  formats: string[];
  tones: string[];
  writing_styles: string[];
}

export interface ScriptVersionHistoryResponse {
  script_id: string;
  project_id: string;
  current_version: number;
  approved_version: number | null;
  versions: ScriptVersion[];
}

export interface ScriptTaskDispatchResponse {
  script_id: string | null;
  task_id: string | null;
  status: string;
  execution_target: string;
  message: string;
  script: ScriptDetail | null;
}

export interface VoiceDescriptor {
  voice_id: string;
  name: string;
  gender: string | null;
  language: string;
  style: string;
  preview_supported: boolean;
  description: string;
}

export interface TTSModelCapabilities {
  model_id: string;
  display_name: string;
  huggingface_repo: string;
  supported_languages: string[];
  supports_gender_selection: boolean;
  supports_speed: boolean;
  supports_pitch: boolean;
  supports_volume: boolean;
  supports_preview: boolean;
  supported_formats: string[];
  supported_sample_rates: number[];
  voices: VoiceDescriptor[];
  requires_gpu: boolean;
  cached: boolean;
  loaded: boolean;
  compatible: boolean;
  compatibility_status: string;
  compatibility_reason: string;
}

export interface TTSModelsDiscoveryResponse {
  models: TTSModelCapabilities[];
  runtime_connected: boolean;
  provider: string;
  ffmpeg_available: boolean;
  mp3_export_available: boolean;
}

export interface VoiceListResponse {
  model_id: string;
  voices: VoiceDescriptor[];
  supports_gender_selection: boolean;
  supports_preview: boolean;
}

export interface VoicePreviewRequest {
  model_id: string;
  voice_id?: string;
  language?: string;
  sample_text?: string;
  speed?: number;
  pitch?: number | null;
  volume?: number;
  sample_rate?: number;
  output_format?: AudioOutputFormat;
}

export interface AudioAsset {
  audio_asset_id: string;
  asset_id: string;
  project_id: string;
  script_id: string | null;
  voice_job_id: string | null;
  section_id: string | null;
  section_order: number | null;
  role: string;
  model_id: string | null;
  voice_id: string | null;
  language: string | null;
  audio_format: string;
  sample_rate: number;
  channels: number;
  duration_seconds: number;
  file_size_bytes: number;
  checksum: string;
  validated: boolean;
  processing_applied: string[];
  source_audio_asset_id: string | null;
  download_url: string;
  created_at: string;
}

export interface VoicePreviewResponse {
  status: string;
  task_id: string | null;
  message: string;
  audio_asset: AudioAsset | null;
}

export interface VoiceGenerateRequest {
  script_id: string;
  model_id: string;
  language?: string;
  voice_id?: string;
  gender?: string | null;
  speed?: number;
  pitch?: number | null;
  volume?: number;
  output_format?: AudioOutputFormat;
  sample_rate?: number;
  pause_between_sections_ms?: number;
  mode?: AudioGenerationMode;
  trim_silence?: boolean;
  normalize_volume?: boolean;
  unload_after?: boolean;
  section_ids?: string[] | null;
}

export interface VoiceGenerationSection {
  voice_section_id: string;
  section_id: string;
  section_order: number;
  section_title: string;
  status: string;
  audio_asset_id: string | null;
  audio_asset: AudioAsset | null;
  attempt_count: number;
  error_message: string | null;
  updated_at: string;
}

export interface VoiceGenerationJob {
  voice_job_id: string;
  project_id: string;
  script_id: string;
  production_job_id: string | null;
  runtime_session_id: string | null;
  model_id: string;
  mode: string;
  voice_settings: Record<string, unknown>;
  status: string;
  progress: number;
  total_sections: number;
  completed_sections: number;
  failed_sections: number;
  master_audio_asset_id: string | null;
  master_audio_asset: AudioAsset | null;
  cancel_requested: boolean;
  error_message: string | null;
  sections: VoiceGenerationSection[];
  task_id: string | null;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
}

export interface VoiceRetrySectionRequest {
  model_id?: string | null;
  voice_id?: string | null;
}

export interface AudioAssetsListResponse {
  project_id: string;
  assets: AudioAsset[];
  jobs: VoiceGenerationJob[];
}

export interface AudioCombineRequest {
  audio_asset_ids: string[];
  pause_between_sections_ms?: number;
  sample_rate?: number;
  output_format?: AudioOutputFormat;
  normalize_volume?: boolean;
  trim_silence?: boolean;
  script_id?: string | null;
  voice_job_id?: string | null;
}

export interface AudioNormalizeRequest {
  audio_asset_id: string;
  volume?: number;
}

export interface AudioTrimSilenceRequest {
  audio_asset_id: string;
}

export interface AudioExportRequest {
  audio_asset_id: string;
  output_format?: AudioOutputFormat;
  sample_rate?: number | null;
}

export interface AudioProcessingResponse {
  status: string;
  task_id: string | null;
  message: string;
  audio_asset: AudioAsset | null;
}

export interface AgentsListResponse {
  agents: AgentStatus[];
  runtime_connected: boolean;
  provider: string;
}

export interface AgentTaskStatus {
  task_id: string;
  project_id: string;
  agent_id: string;
  task_type: string;
  runtime_session_id: string | null;
  status: string;
  progress_percent: number;
  cancel_requested: boolean;
  message: string;
  error_code: string | null;
  error_message: string | null;
  result_payload: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
}

// ---------------------------------------------------------------------------
// Phase 8: Visual Agent & AI Video Generation Contracts
// ---------------------------------------------------------------------------

export enum VisualGenerationMode {
  IMAGE_TO_VIDEO = "image_to_video",
  TEXT_TO_VIDEO = "text_to_video",
  REFERENCE_IMAGE_ONLY = "reference_image_only",
}

export interface ResolutionOption {
  label: string;
  width: number;
  height: number;
  aspect_ratio: string;
  min_quality_tier: string;
}

export interface VisualModelCapabilities {
  model_id: string;
  display_name: string;
  huggingface_repo: string;
  category: string;
  supported_modes: string[];
  required_dependencies: string[];
  min_vram_gb: number;
  recommended_vram_gb: number;
  min_system_ram_gb: number;
  disk_size_gb: number;
  supported_resolutions: ResolutionOption[];
  supported_aspect_ratios: string[];
  supported_fps: number[];
  min_duration_seconds: number;
  max_duration_seconds: number;
  supported_precisions: string[];
  supports_quantization: boolean;
  supports_cpu_offload: boolean;
  supports_multi_gpu: boolean;
  supported_input_formats: string[];
  supported_output_formats: string[];
  supports_seed: boolean;
  supports_negative_prompt: boolean;
  supports_steps: boolean;
  default_steps: number;
  min_steps: number;
  max_steps: number;
  supports_guidance_scale: boolean;
  default_guidance_scale: number;
  supports_motion_intensity: boolean;
  supports_camera_controls: string[];
  camera_control_via_prompt_only: boolean;
  requires_gpu: boolean;
  requires_hf_token: boolean;
  specs_verified: boolean;
  verification_note: string;
  cached: boolean;
  loaded: boolean;
  compatible: boolean;
  compatibility_status: string;
  compatibility_reason: string;
  optimization_options: string[];
  missing_dependencies: string[];
}

export interface VisualModelsDiscoveryResponse {
  models: VisualModelCapabilities[];
  runtime_connected: boolean;
  provider: string;
  ffmpeg_available: boolean;
  ffprobe_available: boolean;
  style_presets: string[];
  camera_movement_presets: string[];
  motion_direction_presets: string[];
  aspect_ratios: string[];
}

export interface ScenePromptVersion {
  prompt_version_id: string;
  scene_id: string;
  version_number: number;
  visual_description: string;
  image_prompt: string;
  video_prompt: string;
  negative_prompt: string;
  camera_movement: string;
  subject_movement: string;
  visual_style: string;
  change_note: string;
  created_at: string;
}

export interface SceneAsset {
  scene_asset_id: string;
  asset_id: string;
  project_id: string;
  scene_id: string;
  attempt_id: string | null;
  asset_role: string;
  is_user_upload: boolean;
  is_preferred: boolean;
  model_id: string | null;
  generation_mode: string | null;
  prompt_used: string;
  seed_used: number | null;
  container_format: string;
  video_codec: string | null;
  width: number;
  height: number;
  fps: number | null;
  frame_count: number | null;
  duration_seconds: number | null;
  has_audio: boolean;
  file_size_bytes: number;
  checksum: string;
  validated: boolean;
  validation_diagnostics: Record<string, unknown>;
  download_url: string;
  created_at: string;
}

export interface VisualScene {
  scene_id: string;
  project_id: string;
  script_id: string;
  source_section_id: string;
  source_section_title: string;
  scene_number: number;
  scene_title: string;
  narration_text: string;
  estimated_duration_seconds: number;
  target_clip_duration_seconds: number;
  visual_description: string;
  image_prompt: string;
  video_prompt: string;
  negative_prompt: string;
  camera_movement: string;
  subject_movement: string;
  environment_description: string;
  lighting: string;
  atmosphere: string;
  time_of_day: string;
  composition: string;
  visual_style: string;
  aspect_ratio: string;
  target_resolution: string;
  generation_mode: string;
  selected_model_id: string | null;
  generation_status: string;
  plan_approved: boolean;
  active_reference_asset_id: string | null;
  active_reference_asset: SceneAsset | null;
  active_video_asset_id: string | null;
  active_video_asset: SceneAsset | null;
  current_prompt_version: number;
  last_error: string | null;
  created_at: string;
  updated_at: string;
}

export interface VisualScenesListResponse {
  project_id: string;
  script_id: string | null;
  script_approved: boolean;
  plan_approved: boolean;
  total_scenes: number;
  completed_scenes: number;
  pending_scenes: number;
  failed_scenes: number;
  scenes: VisualScene[];
}

export interface VisualSceneDetailResponse {
  scene: VisualScene;
  prompt_versions: ScenePromptVersion[];
  reference_images: SceneAsset[];
  video_clips: SceneAsset[];
}

export interface VisualScenePlanRequest {
  script_id?: string | null;
  aspect_ratio?: string;
  target_resolution?: string;
  visual_style?: string;
  motion_style?: string;
  generation_mode?: VisualGenerationMode;
  model_id?: string | null;
  target_scene_duration_seconds?: number;
  allow_unapproved?: boolean;
  replace_existing?: boolean;
}

export interface VisualSceneUpdateRequest {
  scene_title?: string | null;
  narration_text?: string | null;
  estimated_duration_seconds?: number | null;
  target_clip_duration_seconds?: number | null;
  visual_description?: string | null;
  image_prompt?: string | null;
  video_prompt?: string | null;
  negative_prompt?: string | null;
  camera_movement?: string | null;
  subject_movement?: string | null;
  environment_description?: string | null;
  lighting?: string | null;
  atmosphere?: string | null;
  time_of_day?: string | null;
  composition?: string | null;
  visual_style?: string | null;
  aspect_ratio?: string | null;
  target_resolution?: string | null;
  generation_mode?: VisualGenerationMode | null;
  selected_model_id?: string | null;
  change_note?: string;
}

export interface VisualSceneSplitRequest {
  split_index?: number | null;
  change_note?: string;
}

export interface VisualSceneMergeRequest {
  target_scene_id: string;
  change_note?: string;
}

export interface VisualSceneReorderRequest {
  ordered_scene_ids: string[];
}

export interface VisualRegeneratePromptRequest {
  instructions?: string;
  model_id?: string | null;
  change_note?: string;
}

export interface VisualPlanApproveRequest {
  script_id?: string | null;
  change_note?: string;
}

export interface SceneImageGenerateRequest {
  model_id?: string | null;
  fallback_model_ids?: string[];
  prompt?: string | null;
  negative_prompt?: string | null;
  aspect_ratio?: string | null;
  target_resolution?: string | null;
  width?: number | null;
  height?: number | null;
  seed?: number | null;
  steps?: number | null;
  guidance_scale?: number | null;
  image_format?: "png" | "jpg" | "webp";
  unload_after?: boolean;
}

export interface SceneVideoGenerateRequest {
  model_id?: string | null;
  fallback_model_ids?: string[];
  allow_fallback?: boolean;
  allow_mode_fallback?: boolean;
  video_prompt?: string | null;
  negative_prompt?: string | null;
  reference_asset_id?: string | null;
  aspect_ratio?: string | null;
  target_resolution?: string | null;
  duration_seconds?: number | null;
  fps?: number | null;
  motion_intensity?: number | null;
  camera_movement?: string | null;
  seed?: number | null;
  steps?: number | null;
  guidance_scale?: number | null;
  unload_after?: boolean;
}

export interface VisualBatchGenerateRequest {
  generation_mode?: VisualGenerationMode;
  execution_mode?: "sequential" | "batch";
  model_id?: string | null;
  fallback_model_ids?: string[];
  allow_fallback?: boolean;
  allow_mode_fallback?: boolean;
  scene_ids?: string[] | null;
  aspect_ratio?: string | null;
  target_resolution?: string | null;
  duration_seconds?: number | null;
  fps?: number | null;
  motion_intensity?: number | null;
  seed?: number | null;
  steps?: number | null;
  guidance_scale?: number | null;
  unload_after?: boolean;
}

export interface VisualModelExecution {
  execution_id: string;
  attempt_id: string;
  scene_id: string;
  model_id: string;
  generation_mode: string;
  runtime_session_id: string | null;
  precision: string | null;
  strategy: string | null;
  gpu_indices: number[];
  vram_reserved_mb: number;
  load_time_seconds: number | null;
  inference_time_seconds: number | null;
  status: string;
  used_as_fallback: boolean;
  error_message: string | null;
  created_at: string;
  completed_at: string | null;
}

export interface VisualGenerationAttempt {
  attempt_id: string;
  visual_job_id: string;
  scene_id: string;
  project_id: string;
  worker_task_id: string | null;
  stage: string;
  generation_mode: string;
  requested_model_id: string | null;
  actual_model_id: string | null;
  used_fallback: boolean;
  fallback_reason: string | null;
  fallback_history: Array<Record<string, unknown>>;
  parameters: Record<string, unknown>;
  status: string;
  progress_percent: number;
  output_scene_asset_id: string | null;
  output_asset: SceneAsset | null;
  error_code: string | null;
  error_message: string | null;
  executions: VisualModelExecution[];
  created_at: string;
  updated_at: string;
  completed_at: string | null;
}

export interface VisualGenerationJob {
  visual_job_id: string;
  project_id: string;
  script_id: string;
  production_job_id: string | null;
  runtime_session_id: string | null;
  job_scope: string;
  generation_mode: string;
  execution_mode: string;
  model_id: string | null;
  fallback_model_ids: string[];
  allow_fallback: boolean;
  allow_mode_fallback: boolean;
  generation_settings: Record<string, unknown>;
  status: string;
  progress: number;
  total_scenes: number;
  completed_scenes: number;
  failed_scenes: number;
  cancel_requested: boolean;
  error_message: string | null;
  attempts: VisualGenerationAttempt[];
  created_at: string;
  updated_at: string;
  completed_at: string | null;
}

export interface VisualSceneAttemptsResponse {
  project_id: string;
  scene_id: string;
  attempts: VisualGenerationAttempt[];
}

export interface VisualAssetsListResponse {
  project_id: string;
  reference_images: SceneAsset[];
  video_clips: SceneAsset[];
}

export interface VisualFallbackConfigUpdateRequest {
  task_key: "image_generation" | "image_to_video" | "text_to_video";
  primary_model_id: string;
  fallback_model_ids: string[];
  auto_fallback_enabled: boolean;
}

export interface VisualFallbackHistoryResponse {
  project_id: string;
  configs: Array<Record<string, unknown>>;
  fallback_events: VisualGenerationAttempt[];
}

export interface VisualManifestResponse {
  project_id: string;
  script_id: string | null;
  manifest_version: string;
  generated_at: string;
  total_scenes: number;
  completed_video_scenes: number;
  scenes: Array<Record<string, unknown>>;
}

// ---------------------------------------------------------------------------
// Phase 9: Video Editor Agent & Complete Video Assembly Engine Contracts
// ---------------------------------------------------------------------------

export interface ClipEffects {
  brightness: number;
  contrast: number;
  saturation: number;
  blur: number;
  sharpen: number;
  vignette: boolean;
  fade_in_ms: number;
  fade_out_ms: number;
  crop?: Record<string, number> | null;
  fit_mode: string;
}

export interface TimelineClip {
  clip_id: string;
  track_id: string;
  asset_id: string | null;
  source_path: string;
  source_type: string;
  label: string;
  scene_id: string | null;
  section_id: string | null;
  start_ms: number;
  end_ms: number;
  duration_ms: number;
  in_point_ms: number;
  out_point_ms: number;
  source_duration_ms: number;
  speed: number;
  volume: number;
  muted: boolean;
  fade_in_ms: number;
  fade_out_ms: number;
  loop_enabled: boolean;
  fit_mode: string;
  effects: ClipEffects;
  position_index: number;
  download_url: string | null;
}

export interface EditorTrack {
  track_id: string;
  track_type: string;
  name: string;
  order_index: number;
  muted: boolean;
  visible: boolean;
  locked: boolean;
  volume: number;
  clips: TimelineClip[];
}

export interface TimelineTransition {
  transition_id: string;
  from_clip_id: string;
  to_clip_id: string;
  transition_type: string;
  duration_ms: number;
  parameters: Record<string, unknown>;
}

export interface TextOverlay {
  overlay_id: string;
  track_id: string;
  text: string;
  start_ms: number;
  end_ms: number;
  position_preset: string;
  x_expr: string;
  y_expr: string;
  font_family: string;
  font_size: number;
  font_color: string;
  bg_color: string;
  box_enabled: boolean;
  opacity: number;
  fade_in_ms: number;
  fade_out_ms: number;
}

export interface SubtitleCue {
  cue_id: string;
  index: number;
  start_ms: number;
  end_ms: number;
  text: string;
  style: Record<string, unknown>;
  timing_source: string;
}

export interface AudioMixSettings {
  master_volume: number;
  narration_volume: number;
  music_volume: number;
  sfx_volume: number;
  ducking_enabled: boolean;
  ducking_amount_db: number;
  ducking_threshold: number;
  ducking_attack_ms: number;
  ducking_release_ms: number;
  loudness_normalize: boolean;
  target_lufs: number;
  peak_limit_db: number;
}

export interface NarrationSyncItem {
  scene_id: string | null;
  scene_number: number | null;
  section_id: string | null;
  audio_asset_id: string | null;
  clip_id: string | null;
  scene_duration_ms: number;
  audio_duration_ms: number;
  difference_ms: number;
  status: string;
  recommendation: string;
}

export interface EditorVersion {
  version_id: string;
  timeline_id: string;
  version_number: number;
  change_note: string;
  created_at: string;
}

export interface EditorTimeline {
  timeline_id: string;
  project_id: string;
  name: string;
  width: number;
  height: number;
  fps: number;
  aspect_ratio: string;
  sample_rate: number;
  subtitle_mode: string;
  duration_ms: number;
  current_version: number;
  tracks: EditorTrack[];
  transitions: TimelineTransition[];
  text_overlays: TextOverlay[];
  subtitles: SubtitleCue[];
  audio_mix: AudioMixSettings;
  narration_sync_report: NarrationSyncItem[];
  versions: EditorVersion[];
  created_at: string;
  updated_at: string;
}

export interface TimelineBuildRequest {
  replace_existing?: boolean;
  width?: number | null;
  height?: number | null;
  fps?: number | null;
  aspect_ratio?: string | null;
  fit_mode?: string;
  generate_estimated_subtitles?: boolean;
}

export interface TimelineUpdateRequest {
  name?: string | null;
  width?: number | null;
  height?: number | null;
  fps?: number | null;
  aspect_ratio?: string | null;
  subtitle_mode?: string | null;
  change_note?: string;
}

export interface TrackUpdateRequest {
  name?: string | null;
  muted?: boolean | null;
  visible?: boolean | null;
  locked?: boolean | null;
  volume?: number | null;
}

export interface ClipAddRequest {
  track_id?: string | null;
  track_type?: string;
  asset_id: string;
  label?: string | null;
  start_ms?: number | null;
  duration_ms?: number | null;
  in_point_ms?: number;
  out_point_ms?: number | null;
  loop_enabled?: boolean;
  fit_mode?: string;
}

export interface ClipUpdateRequest {
  label?: string | null;
  start_ms?: number | null;
  duration_ms?: number | null;
  in_point_ms?: number | null;
  out_point_ms?: number | null;
  position_index?: number | null;
  speed?: number | null;
  volume?: number | null;
  muted?: boolean | null;
  fade_in_ms?: number | null;
  fade_out_ms?: number | null;
  loop_enabled?: boolean | null;
  fit_mode?: string | null;
  effects?: Partial<ClipEffects> | null;
  replace_asset_id?: string | null;
}

export interface ClipSplitRequest {
  split_offset_ms: number;
}

export interface TransitionSetRequest {
  from_clip_id: string;
  to_clip_id: string;
  transition_type: string;
  duration_ms: number;
}

export interface TextOverlayCreateRequest {
  text: string;
  start_ms: number;
  end_ms: number;
  position_preset?: string;
  font_family?: string;
  font_size?: number;
  font_color?: string;
  bg_color?: string;
  box_enabled?: boolean;
  opacity?: number;
  fade_in_ms?: number;
  fade_out_ms?: number;
}

export interface TextOverlayUpdateRequest {
  text?: string | null;
  start_ms?: number | null;
  end_ms?: number | null;
  position_preset?: string | null;
  font_family?: string | null;
  font_size?: number | null;
  font_color?: string | null;
  bg_color?: string | null;
  box_enabled?: boolean | null;
  opacity?: number | null;
}

export interface SubtitleCueItemRequest {
  cue_id?: string | null;
  start_ms: number;
  end_ms: number;
  text: string;
  timing_source?: string;
}

export interface SubtitlesUpdateRequest {
  subtitle_mode?: string | null;
  cues: SubtitleCueItemRequest[];
}

export interface SubtitleUploadTextRequest {
  raw_text: string;
  subtitle_mode?: string;
}

export interface SubtitleGenerateRequest {
  subtitle_mode?: string;
  max_chars_per_cue?: number;
}

export interface RenderStartRequest {
  profile_id?: string;
  quality_preset?: string;
  subtitle_mode?: string | null;
  custom_width?: number | null;
  custom_height?: number | null;
  custom_fps?: number | null;
  custom_aspect_ratio?: string | null;
  execution_target?: "local" | "worker";
}

export interface RenderAsset {
  render_asset_id: string;
  asset_id: string;
  project_id: string;
  render_job_id: string | null;
  timeline_id: string | null;
  profile_id: string;
  quality_preset: string;
  subtitle_mode: string;
  aspect_ratio: string;
  width: number;
  height: number;
  fps: number;
  duration_ms: number;
  container_format: string;
  video_codec: string | null;
  audio_codec: string | null;
  has_audio: boolean;
  upscaled: boolean;
  font_fallback_used: boolean;
  is_latest: boolean;
  file_size_bytes: number;
  checksum: string;
  validated: boolean;
  validation_diagnostics: Record<string, unknown>;
  phase10_handoff: Record<string, unknown>;
  download_url: string;
  created_at: string;
}

export interface RenderAttempt {
  attempt_id: string;
  render_job_id: string;
  attempt_number: number;
  status: string;
  error_code: string | null;
  error_message: string | null;
  output_render_asset_id: string | null;
  created_at: string;
  completed_at: string | null;
}

export interface RenderJob {
  render_job_id: string;
  project_id: string;
  timeline_id: string;
  production_job_id: string | null;
  runtime_session_id: string | null;
  worker_task_id: string | null;
  execution_target: string;
  profile_id: string;
  quality_preset: string;
  subtitle_mode: string;
  export_settings: Record<string, unknown>;
  status: string;
  progress_percent: number;
  current_step: string;
  cancel_requested: boolean;
  output_render_asset_id: string | null;
  output_asset: RenderAsset | null;
  warnings: string[];
  logs: string[];
  error_code: string | null;
  error_message: string | null;
  attempts: RenderAttempt[];
  created_at: string;
  updated_at: string;
  completed_at: string | null;
}

export interface EditorTransitionDescriptor {
  id: string;
  label: string;
  ffmpeg_xfade: string | null;
  description: string;
}

export interface EditorExportProfileDescriptor {
  profile_id: string;
  label: string;
  width: number;
  height: number;
  fps: number;
  aspect_ratio: string;
  video_bitrate: string;
  audio_bitrate: string;
  description: string;
}

export interface EditorCatalog {
  ffmpeg_available: boolean;
  ffprobe_available: boolean;
  ffmpeg_version: string | null;
  default_font_path: string | null;
  transitions: EditorTransitionDescriptor[];
  export_profiles: EditorExportProfileDescriptor[];
  quality_presets: string[];
  subtitle_modes: string[];
  fit_modes: string[];
}

export interface EditorMediaLibraryItem {
  asset_id: string;
  filename: string;
  asset_type: string;
  role: string;
  duration_ms: number;
  width: number;
  height: number;
  file_size_bytes: number;
  scene_id: string | null;
  section_id: string | null;
  download_url: string;
}

export interface EditorWorkspace {
  project_id: string;
  project_name: string;
  timeline: EditorTimeline | null;
  catalog: EditorCatalog;
  media_library: EditorMediaLibraryItem[];
  render_jobs: RenderJob[];
  render_assets: RenderAsset[];
  audio_preview_asset: Record<string, unknown> | null;
  phase10_handoff: Record<string, unknown> | null;
}

export interface AudioPreviewResponse {
  asset_id: string;
  audio_asset_id: string;
  filename: string;
  duration_ms: number;
  file_size_bytes: number;
  checksum: string;
  download_url: string;
}

// ---------------------------------------------------------------------------
// Phase 10: Thumbnail Designer & YouTube Content & Publishing Contracts
// ---------------------------------------------------------------------------

export interface ThumbnailTextLayer {
  layer_id: string;
  role: "headline" | "subtitle" | "badge";
  text: string;
  font_family: string;
  font_size: number;
  font_color: string;
  bg_color: string;
  box_enabled: boolean;
  opacity: number;
  x_norm: number;
  y_norm: number;
  align: "left" | "center" | "right";
  stroke_width: number;
  stroke_color: string;
  shadow_enabled: boolean;
}

export interface ThumbnailLogoLayer {
  asset_id: string | null;
  x_norm: number;
  y_norm: number;
  scale: number;
  opacity: number;
}

export interface ThumbnailCropConfig {
  enabled: boolean;
  x: number;
  y: number;
  width: number;
  height: number;
  zoom: number;
}

export interface ThumbnailOverlayConfig {
  gradient_enabled: boolean;
  gradient_color: string;
  gradient_opacity: number;
  gradient_direction: "bottom" | "left" | "full";
  vignette: boolean;
  brightness: number;
  contrast: number;
  saturation: number;
}

export interface ThumbnailCompositionSpec {
  style: string;
  source_type: string;
  background_asset_id: string | null;
  background_color: string;
  accent_color: string;
  prompt_used: string;
  model_id: string | null;
  width: number;
  height: number;
  crop: ThumbnailCropConfig;
  overlay: ThumbnailOverlayConfig;
  text_layers: ThumbnailTextLayer[];
  logo: ThumbnailLogoLayer | null;
  layered_editing_model: string;
}

export interface ThumbnailStylePreset {
  style_id: string;
  label: string;
  description: string;
  background_color: string;
  accent_color: string;
  headline_color: string;
  subtitle_color: string;
  gradient_color: string;
  gradient_opacity: number;
  prompt_suffix: string;
}

export interface VideoAnalysisMoment {
  timestamp_seconds: number;
  reason: string;
  asset_id: string | null;
  image_path: string | null;
  scene_id: string | null;
  label: string;
}

export interface VideoAnalysisReport {
  project_id: string;
  render_asset_id: string | null;
  duration_seconds: number;
  width: number;
  height: number;
  aspect_ratio: string;
  fps: number;
  analysis_mode: string;
  vision_model_id: string | null;
  vision_analysis_performed: boolean;
  analysis_disclosure: string;
  title_context: string;
  visual_subjects: string[];
  scene_change_timestamps: number[];
  candidate_keyframes: VideoAnalysisMoment[];
  suggested_moments: VideoAnalysisMoment[];
}

export interface ThumbnailValidation {
  valid: boolean;
  image_format: string;
  mime_type: string;
  width: number;
  height: number;
  aspect_ratio: string;
  file_size_bytes: number;
  within_recommended_limit: boolean;
  within_api_limit: boolean;
  recommended_max_bytes: number;
  api_max_bytes: number;
  min_width_required: number;
  warnings: string[];
  errors: string[];
}

export interface ThumbnailVersion {
  version_id: string;
  thumbnail_id: string;
  version_number: number;
  change_note: string;
  created_at: string;
}

export interface ThumbnailDesign {
  thumbnail_id: string;
  project_id: string;
  render_asset_id: string | null;
  title: string;
  concept_summary: string;
  style_id: string;
  aspect_ratio: string;
  generation_prompt: string;
  negative_prompt: string;
  composition_spec: ThumbnailCompositionSpec;
  background_asset_id: string | null;
  logo_asset_id: string | null;
  exported_thumbnail_asset_id: string | null;
  exported_project_asset_id: string | null;
  exported_download_url: string | null;
  validation: ThumbnailValidation | null;
  status: string;
  is_approved: boolean;
  current_version: number;
  variant_group_id: string | null;
  variant_index: number;
  versions: ThumbnailVersion[];
  created_at: string;
  updated_at: string;
}

export interface ThumbnailWorkspace {
  project_id: string;
  styles: ThumbnailStylePreset[];
  available_fonts: string[];
  designs: ThumbnailDesign[];
  approved_thumbnail_id: string | null;
  latest_render_asset_id: string | null;
  latest_render_duration_seconds: number | null;
  latest_render_aspect_ratio: string | null;
  candidate_assets: Array<{
    asset_id: string;
    source_type: string;
    label: string;
    download_url: string;
  }>;
  latest_analysis: VideoAnalysisReport | null;
}

export interface YouTubeChapterMarker {
  timestamp_seconds: number;
  timestamp_label: string;
  title: string;
  timing_source: string;
}

export interface YouTubeMetadataValidation {
  valid: boolean;
  errors: string[];
  warnings: string[];
  title_length: number;
  description_length: number;
  tags_total_length: number;
  chapters_valid: boolean;
}

export interface YouTubeMetadataVersion {
  version_id: string;
  version_number: number;
  change_note: string;
  created_at: string;
}

export interface YouTubeMetadata {
  metadata_id: string;
  project_id: string;
  title: string;
  title_suggestions: string[];
  description: string;
  tags: string[];
  hashtags: string[];
  category_id: string;
  category_name: string;
  chapters: YouTubeChapterMarker[];
  pinned_comment: string;
  call_to_action: string;
  default_language: string;
  privacy_status: "private" | "unlisted" | "public";
  made_for_kids: boolean;
  selected_thumbnail_id: string | null;
  selected_playlist_id: string | null;
  timing_estimated: boolean;
  disclosure: string;
  current_version: number;
  validation: YouTubeMetadataValidation;
  checklist: Array<{ id: string; label: string; passed: boolean }>;
  versions: YouTubeMetadataVersion[];
  created_at: string;
  updated_at: string;
}

export interface YouTubeAccountConnection {
  connection_id: string;
  channel_id: string;
  channel_title: string;
  custom_url: string | null;
  thumbnail_url: string | null;
  subscriber_count: number | null;
  scopes: string[];
  status: string;
  has_refresh_token: boolean;
  token_expires_at: string | null;
  last_error: string | null;
  connected_at: string;
  updated_at: string;
}

export interface YouTubeOAuthStatus {
  configured: boolean;
  connected: boolean;
  status: "setup_required" | "disconnected" | "connected" | "expired";
  setup_instructions: string | null;
  redirect_uri: string | null;
  required_scopes: string[];
  accounts: YouTubeAccountConnection[];
}

export interface YouTubePlaylistItem {
  playlist_id: string;
  title: string;
  privacy_status: string;
}

export interface YouTubePublishPrepare {
  upload_job_id: string;
  confirmation_digest: string;
  project_id: string;
  render_asset_id: string;
  video_filename: string;
  video_file_size_bytes: number;
  thumbnail_id: string | null;
  thumbnail_title: string | null;
  thumbnail_download_url: string | null;
  channel_id: string;
  channel_title: string;
  playlist_id: string | null;
  privacy_status: "private" | "unlisted" | "public";
  publish_at: string | null;
  title: string;
  description_preview: string;
  tags_count: number;
  category_id: string;
  category_name: string;
  chapters_count: number;
  validation: YouTubeMetadataValidation;
  warnings: string[];
  confirmation_prompt: string;
}

export interface YouTubeUploadJob {
  upload_job_id: string;
  project_id: string;
  render_asset_id: string;
  thumbnail_id: string | null;
  connection_id: string | null;
  channel_id: string | null;
  playlist_id: string | null;
  privacy_status: string;
  publish_at: string | null;
  title_snapshot: string;
  confirmed_by_user: boolean;
  status: string;
  progress_percent: number;
  uploaded_bytes: number;
  total_bytes: number;
  youtube_video_id: string | null;
  youtube_video_url: string | null;
  thumbnail_uploaded: boolean;
  playlist_added: boolean;
  retry_count: number;
  warnings: string[];
  attempt_history: Array<Record<string, unknown>>;
  error_code: string | null;
  error_message: string | null;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
}

export interface YouTubePublishingRecord {
  record_id: string;
  project_id: string;
  upload_job_id: string;
  render_asset_id: string;
  thumbnail_id: string | null;
  channel_id: string;
  channel_title: string;
  youtube_video_id: string;
  youtube_video_url: string;
  title: string;
  privacy_status: string;
  category_id: string;
  thumbnail_uploaded: boolean;
  playlist_id: string | null;
  status: string;
  published_at: string;
}

// ---------------------------------------------------------------------------
// Phase 11: Intelligent Workflow Orchestration & Monitoring Engine
// ---------------------------------------------------------------------------

export type WorkflowState =
  | "DRAFT"
  | "VALIDATING"
  | "QUEUED"
  | "RUNNING"
  | "PAUSE_REQUESTED"
  | "PAUSED"
  | "WAITING_FOR_APPROVAL"
  | "RECOVERING"
  | "COMPLETED"
  | "FAILED"
  | "CANCEL_REQUESTED"
  | "CANCELLED";

export type WorkflowStageState =
  | "PENDING"
  | "BLOCKED"
  | "READY"
  | "QUEUED"
  | "RUNNING"
  | "WAITING_FOR_APPROVAL"
  | "COMPLETED"
  | "FAILED"
  | "SKIPPED"
  | "RETRYING"
  | "CANCELLED";

export type WorkflowProgressSource = "real" | "stage_based" | "indeterminate";

export interface RetryPolicyConfig {
  max_retries: number;
  initial_backoff_seconds: number;
  backoff_multiplier: number;
  max_backoff_seconds: number;
  retryable_categories: string[];
}

export interface WorkflowStageConfig {
  stage_type: string;
  display_name: string;
  agent_id: string;
  dependencies: string[];
  enabled: boolean;
  optional: boolean;
  requires_gpu: boolean;
  estimated_vram_mb: number;
  approval_required: boolean;
  retry_policy: RetryPolicyConfig;
  config: Record<string, unknown>;
}

export interface WorkflowTemplate {
  template_key: string;
  name: string;
  description: string;
  max_parallel_tasks: number;
  stop_on_failure: boolean;
  auto_checkpoint_between_stages: boolean;
  allow_stage_skip: boolean;
  stages: WorkflowStageConfig[];
}

export interface WorkflowDefinition {
  definition_id: string;
  project_id: string | null;
  name: string;
  description: string;
  template_key: string;
  is_builtin: boolean;
  current_version: number;
  max_parallel_tasks: number;
  stop_on_failure: boolean;
  auto_checkpoint_between_stages: boolean;
  definition_json: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface ExecutionBatch {
  batch_index: number;
  stages: string[];
  parallelizable: boolean;
}

export interface ExecutionPlan {
  template_key: string;
  ordered_stages: string[];
  batches: ExecutionBatch[];
  dependencies: Record<string, string[]>;
  estimated_peak_vram_mb: number;
}

export interface WorkflowValidationIssue {
  severity: "error" | "warning" | string;
  code: string;
  message: string;
  stage_type: string | null;
}

export interface WorkflowValidationResult {
  valid: boolean;
  issues: WorkflowValidationIssue[];
  plan: ExecutionPlan | null;
  project_readiness?: Record<string, boolean> | null;
}

export interface WorkflowStageExecution {
  stage_id: string;
  workflow_id: string;
  project_id: string;
  stage_type: string;
  display_name: string;
  agent_id: string;
  stage_order: number;
  batch_index: number;
  status: WorkflowStageState;
  optional: boolean;
  requires_gpu: boolean;
  estimated_vram_mb: number;
  approval_required: boolean;
  progress_percent: number;
  progress_source: WorkflowProgressSource;
  retry_count: number;
  max_retries: number;
  stage_config: Record<string, unknown>;
  output_summary: Record<string, unknown>;
  artifact_ids: string[];
  linked_job_id: string | null;
  runtime_session_id: string | null;
  error_category: string | null;
  error_code: string | null;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
  updated_at: string;
}

export interface WorkflowApproval {
  approval_id: string;
  workflow_id: string;
  stage_id: string;
  project_id: string;
  stage_type: string;
  status: string;
  prompt_message: string;
  artifact_snapshot: Record<string, unknown>;
  decision_notes: string | null;
  decided_by: string | null;
  requested_at: string;
  decided_at: string | null;
}

export interface WorkflowEvent {
  event_id: string;
  workflow_id: string;
  project_id: string;
  stage_id: string | null;
  stage_type: string | null;
  event_type: string;
  severity: string;
  message: string;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface WorkflowAttempt {
  attempt_id: string;
  workflow_id: string;
  stage_id: string;
  stage_type: string;
  attempt_number: number;
  status: string;
  execution_target: string;
  runtime_session_id: string | null;
  gpu_index: number | null;
  failure_category: string | null;
  error_code: string | null;
  error_message: string | null;
  started_at: string;
  completed_at: string | null;
}

export interface WorkflowDependencyEdge {
  stage_type: string;
  depends_on_stage_type: string;
}

export interface WorkflowCheckpointRef {
  ref_id: string;
  checkpoint_id: string;
  stage_type: string | null;
  workflow_state: string;
  created_at: string;
}

export interface WorkflowExecution {
  workflow_id: string;
  project_id: string;
  definition_id: string | null;
  template_key: string;
  name: string;
  status: WorkflowState;
  progress_percent: number;
  progress_source: WorkflowProgressSource;
  current_stage_type: string | null;
  max_parallel_tasks: number;
  stop_on_failure: boolean;
  auto_checkpoint_between_stages: boolean;
  pause_requested: boolean;
  cancel_requested: boolean;
  runtime_session_id: string | null;
  execution_plan: ExecutionPlan | Record<string, unknown>;
  resource_snapshot: Record<string, unknown>;
  error_category: string | null;
  error_message: string | null;
  started_at: string | null;
  paused_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
  stages: WorkflowStageExecution[];
  dependencies: WorkflowDependencyEdge[];
  approvals: WorkflowApproval[];
  checkpoint_refs: WorkflowCheckpointRef[];
}

export interface WorkflowStatusSummary {
  workflow_id: string;
  project_id: string;
  status: WorkflowState;
  progress_percent: number;
  progress_source: WorkflowProgressSource;
  current_stage_type: string | null;
  completed_stages: number;
  total_stages: number;
  running_stages: number;
  waiting_approval_count: number;
  failed_stages: number;
  pause_requested: boolean;
  cancel_requested: boolean;
  updated_at: string;
}

export interface WorkflowStartPayload {
  definition_id?: string | null;
  template_key: string;
  name?: string | null;
  enabled_stages?: string[] | null;
  approval_stages?: string[] | null;
  stage_configs?: Record<string, Record<string, unknown>> | null;
  stage_retries?: Record<string, number> | null;
  max_parallel_tasks?: number | null;
  stop_on_failure?: boolean | null;
  auto_checkpoint_between_stages?: boolean | null;
  include_youtube_publish?: boolean | null;
  idempotency_key?: string | null;
  dry_run_only?: boolean;
}

export interface WorkflowRecoveryTriage {
  workflow_id: string;
  recoverable: boolean;
  preserved_completed_stages: string[];
  interrupted_stages: string[];
  pending_stages: string[];
  blocked_stages: string[];
  requires_explicit_reconfirmation: boolean;
  recommended_next_state: WorkflowState;
  diagnostic_message: string;
}

export interface MonitoringOverview {
  total_workflows: number;
  active_workflows: number;
  waiting_approval_workflows: number;
  failed_workflows: number;
  completed_workflows: number;
  paused_workflows: number;
  runtime_connected: boolean;
  runtime_session_id: string | null;
  recent_executions: WorkflowExecution[];
  pending_approvals: WorkflowApproval[];
}

export interface MonitoringResources {
  runtime_connected: boolean;
  runtime_type: string | null;
  runtime_session_id: string | null;
  gpu_count: number;
  devices: Array<Record<string, unknown>>;
  active_reservations: Array<Record<string, unknown>>;
  cached_models_count: number;
  loaded_models_count: number;
  agents: Array<Record<string, unknown>>;
}



