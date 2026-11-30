import type {
  AgentsListResponse,
  AgentTaskStatus,
  ApiResponse,
  AudioAssetsListResponse,
  AudioCombineRequest,
  AudioExportRequest,
  AudioMixSettings,
  AudioNormalizeRequest,
  AudioPreviewResponse,
  AudioProcessingResponse,
  AudioTrimSilenceRequest,
  CheckpointCreateRequest,
  CheckpointResponse,
  ClipAddRequest,
  ClipSplitRequest,
  ClipUpdateRequest,
  EditorCatalog,
  EditorTimeline,
  EditorWorkspace,
  ErrorResponse,
  FallbackConfigItem,
  FallbackListResponse,
  FallbackResolutionResponse,
  GPUDevicesResponse,
  GPUResourcesResponse,
  HealthResponse,
  ModelCacheDeleteResponse,
  ModelCacheSummaryResponse,
  ModelCategory,
  ModelCompatibility,
  ModelDefinition,
  ModelHealthResponse,
  ModelListResponse,
  ModelLoadRequest,
  ModelOperation,
  ModelOperationListResponse,
  ModelRegisterRequest,
  ProductionMode,
  Project,
  ProjectAssetsListResponse,
  ProjectCreateRequest,
  ProjectDeleteResponse,
  ProjectDetailResponse,
  ProjectHistoryResponse,
  ProjectLifecycleState,
  ProjectListResponse,
  ProjectProgressResponse,
  ProjectResumeRequest,
  ProjectResumeResponse,
  ProjectUpdateRequest,
  RenderJob,
  RenderStartRequest,
  RuntimePairRequest,
  RuntimePairResponse,
  RuntimeProvider,
  RuntimeRevokeRequest,
  RuntimeRevokeResponse,
  RuntimeStatus,
  RuntimeTestConnectionRequest,
  RuntimeTestConnectionResponse,
  SubtitleGenerateRequest,
  SubtitlesUpdateRequest,
  SubtitleUploadTextRequest,
  TextOverlayCreateRequest,
  TextOverlayUpdateRequest,
  TimelineBuildRequest,
  TimelineUpdateRequest,
  TrackUpdateRequest,
  TransitionSetRequest,
  ScriptApproveRequest,
  ScriptDetail,
  ScriptGenerateRequest,
  ScriptListResponse,
  ScriptRegenerateSectionRequest,
  ScriptRestoreVersionRequest,
  ScriptTaskDispatchResponse,
  ScriptUpdateRequest,
  ScriptVersionHistoryResponse,
  StorageSummaryResponse,
  SystemInfoResponse,
  TTSModelsDiscoveryResponse,
  VisualAssetsListResponse,
  VisualBatchGenerateRequest,
  VisualFallbackConfigUpdateRequest,
  VisualFallbackHistoryResponse,
  VisualGenerationJob,
  VisualManifestResponse,
  VisualModelCapabilities,
  VisualModelsDiscoveryResponse,
  VisualPlanApproveRequest,
  VisualRegeneratePromptRequest,
  VisualScene,
  VisualSceneAttemptsResponse,
  VisualSceneDetailResponse,
  VisualSceneMergeRequest,
  VisualScenePlanRequest,
  VisualSceneReorderRequest,
  VisualScenesListResponse,
  VisualSceneSplitRequest,
  VisualSceneUpdateRequest,
  SceneAsset,
  SceneImageGenerateRequest,
  SceneVideoGenerateRequest,
  VoiceGenerateRequest,
  VoiceGenerationJob,
  VoiceListResponse,
  VoicePreviewRequest,
  VoicePreviewResponse,
  VoiceRetrySectionRequest,
} from "@/types/api";

export const DEFAULT_API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";

export class BackendRequestError extends Error {
  public readonly statusCode: number | null;
  public readonly code: string;

  constructor(
    message: string,
    statusCode: number | null = null,
    code = "NETWORK_ERROR"
  ) {
    super(message);
    this.name = "BackendRequestError";
    this.statusCode = statusCode;
    this.code = code;
  }
}

export function validateHttpUrl(rawUrl: string): string {
  const trimmed = rawUrl.trim().replace(/\/+$/, "");
  if (!trimmed) {
    throw new BackendRequestError(
      "Backend API URL must not be empty.",
      null,
      "MISSING_URL"
    );
  }
  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    throw new BackendRequestError(
      "Enter a valid URL starting with http:// or https://.",
      null,
      "INVALID_URL"
    );
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new BackendRequestError(
      "Only http:// and https:// URLs are supported.",
      null,
      "INVALID_SCHEME"
    );
  }
  if (parsed.username || parsed.password) {
    throw new BackendRequestError(
      "Backend URL must not contain embedded credentials.",
      null,
      "INVALID_URL"
    );
  }
  return `${parsed.protocol}//${parsed.host}${parsed.pathname.replace(/\/+$/, "")}`;
}

async function requestJson<T>(
  baseUrl: string,
  path: string,
  init: {
    method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
    body?: unknown;
    timeoutMs?: number;
  } = {}
): Promise<T> {
  const cleanBase = validateHttpUrl(baseUrl);
  const timeoutMs = init.timeoutMs ?? 5000;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);

  try {
    const response = await fetch(`${cleanBase}${path}`, {
      method: init.method ?? "GET",
      headers: {
        Accept: "application/json",
        ...(init.body !== undefined ? { "Content-Type": "application/json" } : {}),
      },
      body: init.body !== undefined ? JSON.stringify(init.body) : undefined,
      cache: "no-store",
      signal: controller.signal,
    });

    if (!response.ok) {
      let errorMessage = `Backend responded with HTTP ${response.status}`;
      let errorCode = `HTTP_${response.status}`;
      try {
        const parsed = (await response.json()) as ErrorResponse;
        if (parsed?.error?.message) {
          errorMessage = parsed.error.message;
          errorCode = parsed.error.code || errorCode;
        }
      } catch {
        // Non-JSON HTTP failure
      }
      throw new BackendRequestError(errorMessage, response.status, errorCode);
    }

    return (await response.json()) as T;
  } catch (error) {
    if (error instanceof BackendRequestError) {
      throw error;
    }
    if (error instanceof DOMException && error.name === "AbortError") {
      throw new BackendRequestError(
        `Request to ${cleanBase}${path} timed out after ${timeoutMs}ms.`,
        null,
        "TIMEOUT"
      );
    }
    throw new BackendRequestError(
      error instanceof Error ? error.message : "Unable to reach backend service.",
      null,
      "UNREACHABLE"
    );
  } finally {
    clearTimeout(timer);
  }
}

export async function fetchHealth(baseUrl: string): Promise<HealthResponse> {
  return requestJson<HealthResponse>(baseUrl, "/health");
}

export async function fetchSystemInfo(
  baseUrl: string
): Promise<ApiResponse<SystemInfoResponse>> {
  return requestJson<ApiResponse<SystemInfoResponse>>(
    baseUrl,
    "/api/v1/system/info"
  );
}

export async function fetchRuntimeStatus(
  baseUrl: string,
  provider?: RuntimeProvider
): Promise<ApiResponse<RuntimeStatus>> {
  const query = provider ? `?provider=${encodeURIComponent(provider)}` : "";
  return requestJson<ApiResponse<RuntimeStatus>>(
    baseUrl,
    `/api/v1/runtime/status${query}`
  );
}

export async function pairRuntime(
  baseUrl: string,
  payload: RuntimePairRequest
): Promise<ApiResponse<RuntimePairResponse>> {
  return requestJson<ApiResponse<RuntimePairResponse>>(
    baseUrl,
    "/api/v1/runtime/pair",
    {
      method: "POST",
      body: payload,
      timeoutMs: 6000,
    }
  );
}

export async function revokeRuntimeSession(
  baseUrl: string,
  payload: RuntimeRevokeRequest
): Promise<ApiResponse<RuntimeRevokeResponse>> {
  return requestJson<ApiResponse<RuntimeRevokeResponse>>(
    baseUrl,
    "/api/v1/runtime/revoke",
    {
      method: "POST",
      body: payload,
      timeoutMs: 6000,
    }
  );
}

export async function testRuntimeConnection(
  baseUrl: string,
  payload: RuntimeTestConnectionRequest
): Promise<ApiResponse<RuntimeTestConnectionResponse>> {
  return requestJson<ApiResponse<RuntimeTestConnectionResponse>>(
    baseUrl,
    "/api/v1/runtime/test-connection",
    {
      method: "POST",
      body: payload,
      timeoutMs: 7000,
    }
  );
}

export async function fetchProjects(
  baseUrl: string,
  params: {
    search?: string;
    status?: ProjectLifecycleState;
    production_mode?: ProductionMode;
    limit?: number;
    offset?: number;
  } = {}
): Promise<ApiResponse<ProjectListResponse>> {
  const qs = new URLSearchParams();
  if (params.search && params.search.trim()) qs.set("search", params.search.trim());
  if (params.status) qs.set("status", params.status);
  if (params.production_mode) qs.set("production_mode", params.production_mode);
  if (params.limit !== undefined) qs.set("limit", String(params.limit));
  if (params.offset !== undefined) qs.set("offset", String(params.offset));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return requestJson<ApiResponse<ProjectListResponse>>(
    baseUrl,
    `/api/v1/projects${suffix}`,
    { timeoutMs: 8000 }
  );
}

export async function fetchProjectDetail(
  baseUrl: string,
  projectId: string
): Promise<ApiResponse<ProjectDetailResponse>> {
  return requestJson<ApiResponse<ProjectDetailResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}`,
    { timeoutMs: 8000 }
  );
}

export async function createProjectApi(
  baseUrl: string,
  payload: ProjectCreateRequest
): Promise<ApiResponse<Project>> {
  return requestJson<ApiResponse<Project>>(baseUrl, "/api/v1/projects", {
    method: "POST",
    body: payload,
    timeoutMs: 8000,
  });
}

export async function updateProjectApi(
  baseUrl: string,
  projectId: string,
  payload: ProjectUpdateRequest
): Promise<ApiResponse<Project>> {
  return requestJson<ApiResponse<Project>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}`,
    {
      method: "PATCH",
      body: payload,
      timeoutMs: 8000,
    }
  );
}

export async function deleteProjectApi(
  baseUrl: string,
  projectId: string
): Promise<ApiResponse<ProjectDeleteResponse>> {
  return requestJson<ApiResponse<ProjectDeleteResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}`,
    {
      method: "DELETE",
      timeoutMs: 8000,
    }
  );
}

export async function fetchProjectAssets(
  baseUrl: string,
  projectId: string
): Promise<ApiResponse<ProjectAssetsListResponse>> {
  return requestJson<ApiResponse<ProjectAssetsListResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/assets`,
    { timeoutMs: 8000 }
  );
}

export async function fetchProjectHistory(
  baseUrl: string,
  projectId: string
): Promise<ApiResponse<ProjectHistoryResponse>> {
  return requestJson<ApiResponse<ProjectHistoryResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/history`,
    { timeoutMs: 8000 }
  );
}

export async function fetchProjectProgress(
  baseUrl: string,
  projectId: string
): Promise<ApiResponse<ProjectProgressResponse>> {
  return requestJson<ApiResponse<ProjectProgressResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/progress`,
    { timeoutMs: 8000 }
  );
}

export async function createProjectCheckpoint(
  baseUrl: string,
  projectId: string,
  payload: CheckpointCreateRequest = {}
): Promise<ApiResponse<CheckpointResponse>> {
  return requestJson<ApiResponse<CheckpointResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/checkpoints`,
    {
      method: "POST",
      body: payload,
      timeoutMs: 8000,
    }
  );
}

export async function restoreProjectCheckpoint(
  baseUrl: string,
  projectId: string,
  checkpointId: string
): Promise<ApiResponse<ProjectDetailResponse>> {
  return requestJson<ApiResponse<ProjectDetailResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/checkpoints/${encodeURIComponent(
      checkpointId
    )}/restore`,
    {
      method: "POST",
      timeoutMs: 8000,
    }
  );
}

export async function resumeProjectApi(
  baseUrl: string,
  projectId: string,
  payload: ProjectResumeRequest = {}
): Promise<ApiResponse<ProjectResumeResponse>> {
  return requestJson<ApiResponse<ProjectResumeResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/resume`,
    {
      method: "POST",
      body: payload,
      timeoutMs: 8000,
    }
  );
}

export async function fetchStorageSummary(
  baseUrl: string
): Promise<ApiResponse<StorageSummaryResponse>> {
  return requestJson<ApiResponse<StorageSummaryResponse>>(
    baseUrl,
    "/api/v1/projects/storage/summary",
    { timeoutMs: 8000 }
  );
}

// ---------------------------------------------------------------------------
// Phase 6: GPU & AI Model Manager API Helpers
// ---------------------------------------------------------------------------

export async function fetchModels(
  baseUrl: string,
  params: { category?: ModelCategory; search?: string } = {}
): Promise<ApiResponse<ModelListResponse>> {
  const qs = new URLSearchParams();
  if (params.category) qs.set("category", params.category);
  if (params.search && params.search.trim()) qs.set("search", params.search.trim());
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return requestJson<ApiResponse<ModelListResponse>>(baseUrl, `/api/v1/models${suffix}`, {
    timeoutMs: 8000,
  });
}

export async function registerCustomModelApi(
  baseUrl: string,
  payload: ModelRegisterRequest
): Promise<ApiResponse<ModelDefinition>> {
  return requestJson<ApiResponse<ModelDefinition>>(baseUrl, "/api/v1/models/register", {
    method: "POST",
    body: payload,
    timeoutMs: 8000,
  });
}

export async function deleteCustomModelApi(
  baseUrl: string,
  modelId: string
): Promise<ApiResponse<{ model_id: string; deleted: boolean }>> {
  return requestJson<ApiResponse<{ model_id: string; deleted: boolean }>>(
    baseUrl,
    `/api/v1/models/${encodeURIComponent(modelId)}`,
    { method: "DELETE", timeoutMs: 8000 }
  );
}

export async function checkModelCompatibilityApi(
  baseUrl: string,
  modelId: string
): Promise<ApiResponse<ModelCompatibility>> {
  return requestJson<ApiResponse<ModelCompatibility>>(
    baseUrl,
    `/api/v1/models/${encodeURIComponent(modelId)}/compatibility`,
    { timeoutMs: 8000 }
  );
}

export async function downloadModelApi(
  baseUrl: string,
  modelId: string,
  version?: string
): Promise<ApiResponse<ModelOperation>> {
  return requestJson<ApiResponse<ModelOperation>>(
    baseUrl,
    `/api/v1/models/${encodeURIComponent(modelId)}/download`,
    {
      method: "POST",
      body: version ? { version } : {},
      timeoutMs: 12000,
    }
  );
}

export async function loadModelApi(
  baseUrl: string,
  modelId: string,
  payload: ModelLoadRequest = {}
): Promise<ApiResponse<ModelOperation>> {
  return requestJson<ApiResponse<ModelOperation>>(
    baseUrl,
    `/api/v1/models/${encodeURIComponent(modelId)}/load`,
    {
      method: "POST",
      body: payload,
      timeoutMs: 12000,
    }
  );
}

export async function unloadModelApi(
  baseUrl: string,
  modelId: string
): Promise<ApiResponse<ModelOperation>> {
  return requestJson<ApiResponse<ModelOperation>>(
    baseUrl,
    `/api/v1/models/${encodeURIComponent(modelId)}/unload`,
    {
      method: "POST",
      timeoutMs: 10000,
    }
  );
}

export async function reloadModelApi(
  baseUrl: string,
  modelId: string,
  payload: ModelLoadRequest = {}
): Promise<ApiResponse<ModelOperation>> {
  return requestJson<ApiResponse<ModelOperation>>(
    baseUrl,
    `/api/v1/models/${encodeURIComponent(modelId)}/reload`,
    {
      method: "POST",
      body: payload,
      timeoutMs: 12000,
    }
  );
}

export async function checkModelHealthApi(
  baseUrl: string,
  modelId: string
): Promise<ApiResponse<ModelHealthResponse>> {
  return requestJson<ApiResponse<ModelHealthResponse>>(
    baseUrl,
    `/api/v1/models/${encodeURIComponent(modelId)}/health`,
    { timeoutMs: 8000 }
  );
}

export async function fetchModelOperationsApi(
  baseUrl: string
): Promise<ApiResponse<ModelOperationListResponse>> {
  return requestJson<ApiResponse<ModelOperationListResponse>>(
    baseUrl,
    "/api/v1/models/operations",
    { timeoutMs: 8000 }
  );
}

export async function cancelModelOperationApi(
  baseUrl: string,
  operationId: string
): Promise<ApiResponse<ModelOperation>> {
  return requestJson<ApiResponse<ModelOperation>>(
    baseUrl,
    `/api/v1/models/operations/${encodeURIComponent(operationId)}/cancel`,
    { method: "POST", timeoutMs: 8000 }
  );
}

export async function fetchGpuDevicesApi(
  baseUrl: string
): Promise<ApiResponse<GPUDevicesResponse>> {
  return requestJson<ApiResponse<GPUDevicesResponse>>(baseUrl, "/api/v1/gpu/devices", {
    timeoutMs: 8000,
  });
}

export async function fetchGpuResourcesApi(
  baseUrl: string
): Promise<ApiResponse<GPUResourcesResponse>> {
  return requestJson<ApiResponse<GPUResourcesResponse>>(baseUrl, "/api/v1/gpu/resources", {
    timeoutMs: 8000,
  });
}

export async function refreshGpuDevicesApi(
  baseUrl: string
): Promise<ApiResponse<GPUDevicesResponse>> {
  return requestJson<ApiResponse<GPUDevicesResponse>>(baseUrl, "/api/v1/gpu/refresh", {
    method: "POST",
    timeoutMs: 8000,
  });
}

export async function fetchModelCacheApi(
  baseUrl: string
): Promise<ApiResponse<ModelCacheSummaryResponse>> {
  return requestJson<ApiResponse<ModelCacheSummaryResponse>>(baseUrl, "/api/v1/model-cache", {
    timeoutMs: 8000,
  });
}

export async function deleteModelCacheApi(
  baseUrl: string,
  modelId: string
): Promise<ApiResponse<ModelCacheDeleteResponse>> {
  return requestJson<ApiResponse<ModelCacheDeleteResponse>>(
    baseUrl,
    `/api/v1/model-cache/${encodeURIComponent(modelId)}`,
    { method: "DELETE", timeoutMs: 8000 }
  );
}

export async function fetchFallbackConfigsApi(
  baseUrl: string
): Promise<ApiResponse<FallbackListResponse>> {
  return requestJson<ApiResponse<FallbackListResponse>>(baseUrl, "/api/v1/models/fallback", {
    timeoutMs: 8000,
  });
}

export async function saveFallbackConfigApi(
  baseUrl: string,
  payload: FallbackConfigItem
): Promise<ApiResponse<FallbackConfigItem>> {
  return requestJson<ApiResponse<FallbackConfigItem>>(baseUrl, "/api/v1/models/fallback", {
    method: "POST",
    body: payload,
    timeoutMs: 8000,
  });
}

export async function resolveFallbackChainApi(
  baseUrl: string,
  taskKey: string,
  requireCached = false
): Promise<ApiResponse<FallbackResolutionResponse>> {
  return requestJson<ApiResponse<FallbackResolutionResponse>>(
    baseUrl,
    `/api/v1/models/fallback/${encodeURIComponent(taskKey)}/resolve?require_cached=${requireCached ? "true" : "false"}`,
    { method: "POST", timeoutMs: 8000 }
  );
}

// ---------------------------------------------------------------------------
// Phase 7: Script & Voice Generation Agents API Helpers
// ---------------------------------------------------------------------------

export function getProjectAssetDownloadUrl(
  baseUrl: string,
  projectId: string,
  assetId: string
): string {
  const cleanBase = validateHttpUrl(baseUrl);
  return `${cleanBase}/api/v1/projects/${encodeURIComponent(projectId)}/assets/${encodeURIComponent(assetId)}/download`;
}

export async function fetchAgentsApi(
  baseUrl: string
): Promise<ApiResponse<AgentsListResponse>> {
  return requestJson<ApiResponse<AgentsListResponse>>(baseUrl, "/api/v1/agents", {
    timeoutMs: 8000,
  });
}

export async function fetchAgentTaskStatusApi(
  baseUrl: string,
  taskId: string
): Promise<ApiResponse<AgentTaskStatus>> {
  return requestJson<ApiResponse<AgentTaskStatus>>(
    baseUrl,
    `/api/v1/agents/tasks/${encodeURIComponent(taskId)}`,
    { timeoutMs: 8000 }
  );
}

export async function cancelAgentTaskApi(
  baseUrl: string,
  taskId: string
): Promise<ApiResponse<AgentTaskStatus>> {
  return requestJson<ApiResponse<AgentTaskStatus>>(
    baseUrl,
    `/api/v1/agents/tasks/${encodeURIComponent(taskId)}/cancel`,
    { method: "POST", timeoutMs: 8000 }
  );
}

export async function fetchProjectScriptsApi(
  baseUrl: string,
  projectId: string
): Promise<ApiResponse<ScriptListResponse>> {
  return requestJson<ApiResponse<ScriptListResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/scripts`,
    { timeoutMs: 8000 }
  );
}

export async function fetchScriptDetailApi(
  baseUrl: string,
  projectId: string,
  scriptId: string
): Promise<ApiResponse<ScriptDetail>> {
  return requestJson<ApiResponse<ScriptDetail>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/scripts/${encodeURIComponent(scriptId)}`,
    { timeoutMs: 8000 }
  );
}

export async function generateScriptApi(
  baseUrl: string,
  projectId: string,
  payload: ScriptGenerateRequest
): Promise<ApiResponse<ScriptTaskDispatchResponse>> {
  return requestJson<ApiResponse<ScriptTaskDispatchResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/scripts/generate`,
    { method: "POST", body: payload, timeoutMs: 60000 }
  );
}

export async function updateScriptApi(
  baseUrl: string,
  projectId: string,
  scriptId: string,
  payload: ScriptUpdateRequest
): Promise<ApiResponse<ScriptDetail>> {
  return requestJson<ApiResponse<ScriptDetail>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/scripts/${encodeURIComponent(scriptId)}`,
    { method: "PATCH", body: payload, timeoutMs: 10000 }
  );
}

export async function regenerateScriptApi(
  baseUrl: string,
  projectId: string,
  scriptId: string,
  payload?: ScriptGenerateRequest
): Promise<ApiResponse<ScriptTaskDispatchResponse>> {
  return requestJson<ApiResponse<ScriptTaskDispatchResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/scripts/${encodeURIComponent(scriptId)}/regenerate`,
    { method: "POST", body: payload ?? {}, timeoutMs: 60000 }
  );
}

export async function regenerateScriptSectionApi(
  baseUrl: string,
  projectId: string,
  scriptId: string,
  sectionId: string,
  payload: ScriptRegenerateSectionRequest = {}
): Promise<ApiResponse<ScriptTaskDispatchResponse>> {
  return requestJson<ApiResponse<ScriptTaskDispatchResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/scripts/${encodeURIComponent(scriptId)}/sections/${encodeURIComponent(sectionId)}/regenerate`,
    { method: "POST", body: payload, timeoutMs: 60000 }
  );
}

export async function approveScriptApi(
  baseUrl: string,
  projectId: string,
  scriptId: string,
  payload: ScriptApproveRequest = {}
): Promise<ApiResponse<ScriptDetail>> {
  return requestJson<ApiResponse<ScriptDetail>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/scripts/${encodeURIComponent(scriptId)}/approve`,
    { method: "POST", body: payload, timeoutMs: 10000 }
  );
}

export async function fetchScriptVersionsApi(
  baseUrl: string,
  projectId: string,
  scriptId: string
): Promise<ApiResponse<ScriptVersionHistoryResponse>> {
  return requestJson<ApiResponse<ScriptVersionHistoryResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/scripts/${encodeURIComponent(scriptId)}/versions`,
    { timeoutMs: 8000 }
  );
}

export async function restoreScriptVersionApi(
  baseUrl: string,
  projectId: string,
  scriptId: string,
  versionNumber: number,
  payload: ScriptRestoreVersionRequest = {}
): Promise<ApiResponse<ScriptDetail>> {
  return requestJson<ApiResponse<ScriptDetail>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/scripts/${encodeURIComponent(scriptId)}/versions/${versionNumber}/restore`,
    { method: "POST", body: payload, timeoutMs: 10000 }
  );
}

export async function fetchTtsModelsApi(
  baseUrl: string
): Promise<ApiResponse<TTSModelsDiscoveryResponse>> {
  return requestJson<ApiResponse<TTSModelsDiscoveryResponse>>(baseUrl, "/api/v1/voice/models", {
    timeoutMs: 10000,
  });
}

export async function fetchModelVoicesApi(
  baseUrl: string,
  modelId: string,
  params: { language?: string; gender?: string } = {}
): Promise<ApiResponse<VoiceListResponse>> {
  const qs = new URLSearchParams();
  if (params.language) qs.set("language", params.language);
  if (params.gender) qs.set("gender", params.gender);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return requestJson<ApiResponse<VoiceListResponse>>(
    baseUrl,
    `/api/v1/voice/models/${encodeURIComponent(modelId)}/voices${suffix}`,
    { timeoutMs: 8000 }
  );
}

export async function previewVoiceApi(
  baseUrl: string,
  projectId: string,
  payload: VoicePreviewRequest
): Promise<ApiResponse<VoicePreviewResponse>> {
  return requestJson<ApiResponse<VoicePreviewResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/voice/preview`,
    { method: "POST", body: payload, timeoutMs: 60000 }
  );
}

export async function generateVoiceApi(
  baseUrl: string,
  projectId: string,
  payload: VoiceGenerateRequest
): Promise<ApiResponse<VoiceGenerationJob>> {
  return requestJson<ApiResponse<VoiceGenerationJob>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/voice/generate`,
    { method: "POST", body: payload, timeoutMs: 60000 }
  );
}

export async function fetchVoiceJobStatusApi(
  baseUrl: string,
  projectId: string,
  voiceJobId: string
): Promise<ApiResponse<VoiceGenerationJob>> {
  return requestJson<ApiResponse<VoiceGenerationJob>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/voice/jobs/${encodeURIComponent(voiceJobId)}`,
    { timeoutMs: 8000 }
  );
}

export async function retryVoiceSectionApi(
  baseUrl: string,
  projectId: string,
  voiceJobId: string,
  sectionId: string,
  payload: VoiceRetrySectionRequest = {}
): Promise<ApiResponse<VoiceGenerationJob>> {
  return requestJson<ApiResponse<VoiceGenerationJob>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/voice/jobs/${encodeURIComponent(voiceJobId)}/sections/${encodeURIComponent(sectionId)}/retry`,
    { method: "POST", body: payload, timeoutMs: 60000 }
  );
}

export async function cancelVoiceJobApi(
  baseUrl: string,
  projectId: string,
  voiceJobId: string
): Promise<ApiResponse<VoiceGenerationJob>> {
  return requestJson<ApiResponse<VoiceGenerationJob>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/voice/jobs/${encodeURIComponent(voiceJobId)}/cancel`,
    { method: "POST", timeoutMs: 8000 }
  );
}

export async function fetchProjectAudioAssetsApi(
  baseUrl: string,
  projectId: string,
  scriptId?: string
): Promise<ApiResponse<AudioAssetsListResponse>> {
  const suffix = scriptId ? `?script_id=${encodeURIComponent(scriptId)}` : "";
  return requestJson<ApiResponse<AudioAssetsListResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/voice/audio${suffix}`,
    { timeoutMs: 8000 }
  );
}

export async function combineProjectAudioApi(
  baseUrl: string,
  projectId: string,
  payload: AudioCombineRequest
): Promise<ApiResponse<AudioProcessingResponse>> {
  return requestJson<ApiResponse<AudioProcessingResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/audio/combine`,
    { method: "POST", body: payload, timeoutMs: 30000 }
  );
}

export async function normalizeProjectAudioApi(
  baseUrl: string,
  projectId: string,
  payload: AudioNormalizeRequest
): Promise<ApiResponse<AudioProcessingResponse>> {
  return requestJson<ApiResponse<AudioProcessingResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/audio/normalize`,
    { method: "POST", body: payload, timeoutMs: 30000 }
  );
}

export async function trimSilenceProjectAudioApi(
  baseUrl: string,
  projectId: string,
  payload: AudioTrimSilenceRequest
): Promise<ApiResponse<AudioProcessingResponse>> {
  return requestJson<ApiResponse<AudioProcessingResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/audio/trim-silence`,
    { method: "POST", body: payload, timeoutMs: 30000 }
  );
}

export async function exportProjectAudioApi(
  baseUrl: string,
  projectId: string,
  payload: AudioExportRequest
): Promise<ApiResponse<AudioProcessingResponse>> {
  return requestJson<ApiResponse<AudioProcessingResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/audio/export`,
    { method: "POST", body: payload, timeoutMs: 30000 }
  );
}

// ---------------------------------------------------------------------------
// Phase 8: Visual Agent & AI Video Generation API Helpers
// ---------------------------------------------------------------------------

export async function fetchVisualModelsApi(
  baseUrl: string,
  mode?: "image" | "i2v" | "t2v"
): Promise<ApiResponse<VisualModelsDiscoveryResponse>> {
  const qs = mode ? `?mode=${encodeURIComponent(mode)}` : "";
  return requestJson<ApiResponse<VisualModelsDiscoveryResponse>>(
    baseUrl,
    `/api/v1/visual/models${qs}`,
    { timeoutMs: 10000 }
  );
}

export async function fetchVisualModelCapabilitiesApi(
  baseUrl: string,
  modelId: string
): Promise<ApiResponse<VisualModelCapabilities>> {
  return requestJson<ApiResponse<VisualModelCapabilities>>(
    baseUrl,
    `/api/v1/visual/models/${encodeURIComponent(modelId)}/capabilities`,
    { timeoutMs: 8000 }
  );
}

export async function planVisualScenesApi(
  baseUrl: string,
  projectId: string,
  payload: VisualScenePlanRequest
): Promise<ApiResponse<VisualScenesListResponse>> {
  return requestJson<ApiResponse<VisualScenesListResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/visual/scenes/plan`,
    { method: "POST", body: payload, timeoutMs: 20000 }
  );
}

export async function fetchVisualScenesApi(
  baseUrl: string,
  projectId: string
): Promise<ApiResponse<VisualScenesListResponse>> {
  return requestJson<ApiResponse<VisualScenesListResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/visual/scenes`,
    { timeoutMs: 10000 }
  );
}

export async function fetchVisualSceneDetailApi(
  baseUrl: string,
  projectId: string,
  sceneId: string
): Promise<ApiResponse<VisualSceneDetailResponse>> {
  return requestJson<ApiResponse<VisualSceneDetailResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/visual/scenes/${encodeURIComponent(sceneId)}`,
    { timeoutMs: 10000 }
  );
}

export async function updateVisualSceneApi(
  baseUrl: string,
  projectId: string,
  sceneId: string,
  payload: VisualSceneUpdateRequest
): Promise<ApiResponse<VisualScene>> {
  return requestJson<ApiResponse<VisualScene>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/visual/scenes/${encodeURIComponent(sceneId)}`,
    { method: "PUT", body: payload, timeoutMs: 10000 }
  );
}

export async function splitVisualSceneApi(
  baseUrl: string,
  projectId: string,
  sceneId: string,
  payload: VisualSceneSplitRequest = {}
): Promise<ApiResponse<VisualScenesListResponse>> {
  return requestJson<ApiResponse<VisualScenesListResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/visual/scenes/${encodeURIComponent(sceneId)}/split`,
    { method: "POST", body: payload, timeoutMs: 10000 }
  );
}

export async function mergeVisualScenesApi(
  baseUrl: string,
  projectId: string,
  sceneId: string,
  payload: VisualSceneMergeRequest
): Promise<ApiResponse<VisualScenesListResponse>> {
  return requestJson<ApiResponse<VisualScenesListResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/visual/scenes/${encodeURIComponent(sceneId)}/merge`,
    { method: "POST", body: payload, timeoutMs: 10000 }
  );
}

export async function reorderVisualScenesApi(
  baseUrl: string,
  projectId: string,
  payload: VisualSceneReorderRequest
): Promise<ApiResponse<VisualScenesListResponse>> {
  return requestJson<ApiResponse<VisualScenesListResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/visual/scenes/reorder`,
    { method: "POST", body: payload, timeoutMs: 10000 }
  );
}

export async function regenerateVisualPromptApi(
  baseUrl: string,
  projectId: string,
  sceneId: string,
  payload: VisualRegeneratePromptRequest = {}
): Promise<ApiResponse<VisualScene>> {
  return requestJson<ApiResponse<VisualScene>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/visual/scenes/${encodeURIComponent(sceneId)}/regenerate-prompt`,
    { method: "POST", body: payload, timeoutMs: 15000 }
  );
}

export async function approveVisualScenePlanApi(
  baseUrl: string,
  projectId: string,
  payload: VisualPlanApproveRequest = {}
): Promise<ApiResponse<VisualScenesListResponse>> {
  return requestJson<ApiResponse<VisualScenesListResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/visual/scenes/approve`,
    { method: "POST", body: payload, timeoutMs: 10000 }
  );
}

export async function generateSceneReferenceImageApi(
  baseUrl: string,
  projectId: string,
  sceneId: string,
  payload: SceneImageGenerateRequest = {}
): Promise<ApiResponse<VisualGenerationJob>> {
  return requestJson<ApiResponse<VisualGenerationJob>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/visual/scenes/${encodeURIComponent(sceneId)}/image/generate`,
    { method: "POST", body: payload, timeoutMs: 60000 }
  );
}

export async function uploadSceneReferenceImageApi(
  baseUrl: string,
  projectId: string,
  sceneId: string,
  file: File
): Promise<ApiResponse<SceneAsset>> {
  const cleanBase = validateHttpUrl(baseUrl);
  const form = new FormData();
  form.append("file", file);
  const response = await fetch(
    `${cleanBase}/api/v1/projects/${encodeURIComponent(projectId)}/visual/scenes/${encodeURIComponent(sceneId)}/image/upload`,
    {
      method: "POST",
      body: form,
    }
  );
  if (!response.ok) {
    let errorMessage = `Upload failed with HTTP ${response.status}`;
    let errorCode = `HTTP_${response.status}`;
    try {
      const parsed = (await response.json()) as ErrorResponse;
      if (parsed?.error?.message) {
        errorMessage = parsed.error.message;
        errorCode = parsed.error.code || errorCode;
      }
    } catch {
      // Non-JSON error response
    }
    throw new BackendRequestError(errorMessage, response.status, errorCode);
  }
  return (await response.json()) as ApiResponse<SceneAsset>;
}

export async function generateSceneI2VApi(
  baseUrl: string,
  projectId: string,
  sceneId: string,
  payload: SceneVideoGenerateRequest = {}
): Promise<ApiResponse<VisualGenerationJob>> {
  return requestJson<ApiResponse<VisualGenerationJob>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/visual/scenes/${encodeURIComponent(sceneId)}/video/image-to-video`,
    { method: "POST", body: payload, timeoutMs: 60000 }
  );
}

export async function generateSceneT2VApi(
  baseUrl: string,
  projectId: string,
  sceneId: string,
  payload: SceneVideoGenerateRequest = {}
): Promise<ApiResponse<VisualGenerationJob>> {
  return requestJson<ApiResponse<VisualGenerationJob>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/visual/scenes/${encodeURIComponent(sceneId)}/video/text-to-video`,
    { method: "POST", body: payload, timeoutMs: 60000 }
  );
}

export async function generateAllVisualClipsApi(
  baseUrl: string,
  projectId: string,
  payload: VisualBatchGenerateRequest
): Promise<ApiResponse<VisualGenerationJob>> {
  return requestJson<ApiResponse<VisualGenerationJob>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/visual/generate-all`,
    { method: "POST", body: payload, timeoutMs: 60000 }
  );
}

export async function fetchVisualJobApi(
  baseUrl: string,
  projectId: string,
  jobId: string
): Promise<ApiResponse<VisualGenerationJob>> {
  return requestJson<ApiResponse<VisualGenerationJob>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/visual/jobs/${encodeURIComponent(jobId)}`,
    { timeoutMs: 8000 }
  );
}

export async function cancelVisualJobApi(
  baseUrl: string,
  projectId: string,
  jobId: string
): Promise<ApiResponse<VisualGenerationJob>> {
  return requestJson<ApiResponse<VisualGenerationJob>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/visual/jobs/${encodeURIComponent(jobId)}/cancel`,
    { method: "POST", timeoutMs: 8000 }
  );
}

export async function retryVisualSceneApi(
  baseUrl: string,
  projectId: string,
  sceneId: string,
  payload: SceneVideoGenerateRequest = {}
): Promise<ApiResponse<VisualGenerationJob>> {
  return requestJson<ApiResponse<VisualGenerationJob>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/visual/scenes/${encodeURIComponent(sceneId)}/retry`,
    { method: "POST", body: payload, timeoutMs: 60000 }
  );
}

export async function fetchSceneAttemptsApi(
  baseUrl: string,
  projectId: string,
  sceneId: string
): Promise<ApiResponse<VisualSceneAttemptsResponse>> {
  return requestJson<ApiResponse<VisualSceneAttemptsResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/visual/scenes/${encodeURIComponent(sceneId)}/attempts`,
    { timeoutMs: 8000 }
  );
}

export async function fetchVisualAssetsApi(
  baseUrl: string,
  projectId: string
): Promise<ApiResponse<VisualAssetsListResponse>> {
  return requestJson<ApiResponse<VisualAssetsListResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/visual/assets`,
    { timeoutMs: 8000 }
  );
}

export async function selectPreferredClipApi(
  baseUrl: string,
  projectId: string,
  sceneId: string,
  sceneAssetId: string
): Promise<ApiResponse<VisualScene>> {
  return requestJson<ApiResponse<VisualScene>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/visual/scenes/${encodeURIComponent(sceneId)}/select-clip`,
    { method: "POST", body: { scene_asset_id: sceneAssetId }, timeoutMs: 8000 }
  );
}

export async function validateSceneAssetApi(
  baseUrl: string,
  projectId: string,
  sceneAssetId: string
): Promise<ApiResponse<SceneAsset>> {
  return requestJson<ApiResponse<SceneAsset>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/visual/assets/${encodeURIComponent(sceneAssetId)}/validate`,
    { method: "POST", timeoutMs: 20000 }
  );
}

export async function fetchVisualFallbackHistoryApi(
  baseUrl: string,
  projectId: string
): Promise<ApiResponse<VisualFallbackHistoryResponse>> {
  return requestJson<ApiResponse<VisualFallbackHistoryResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/visual/fallback-history`,
    { timeoutMs: 8000 }
  );
}

export async function updateVisualFallbackConfigApi(
  baseUrl: string,
  projectId: string,
  payload: VisualFallbackConfigUpdateRequest
): Promise<ApiResponse<VisualFallbackHistoryResponse>> {
  return requestJson<ApiResponse<VisualFallbackHistoryResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/visual/fallback-config`,
    { method: "PUT", body: payload, timeoutMs: 8000 }
  );
}

export async function fetchVisualManifestApi(
  baseUrl: string,
  projectId: string
): Promise<ApiResponse<VisualManifestResponse>> {
  return requestJson<ApiResponse<VisualManifestResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/visual/manifest`,
    { timeoutMs: 8000 }
  );
}

// ---------------------------------------------------------------------------
// Phase 9: Video Editor Agent & Video Assembly Engine API Helpers
// ---------------------------------------------------------------------------

export async function fetchEditorCatalogApi(
  baseUrl: string
): Promise<ApiResponse<EditorCatalog>> {
  return requestJson<ApiResponse<EditorCatalog>>(baseUrl, "/api/v1/editor/catalog", {
    timeoutMs: 8000,
  });
}

export async function fetchEditorWorkspaceApi(
  baseUrl: string,
  projectId: string
): Promise<ApiResponse<EditorWorkspace>> {
  return requestJson<ApiResponse<EditorWorkspace>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/editor/workspace`,
    { timeoutMs: 10000 }
  );
}

export async function buildEditorTimelineApi(
  baseUrl: string,
  projectId: string,
  payload: TimelineBuildRequest = {}
): Promise<ApiResponse<EditorTimeline>> {
  return requestJson<ApiResponse<EditorTimeline>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/editor/timeline/build`,
    { method: "POST", body: payload, timeoutMs: 30000 }
  );
}

export async function updateEditorTimelineApi(
  baseUrl: string,
  projectId: string,
  payload: TimelineUpdateRequest
): Promise<ApiResponse<EditorTimeline>> {
  return requestJson<ApiResponse<EditorTimeline>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/editor/timeline`,
    { method: "PATCH", body: payload, timeoutMs: 10000 }
  );
}

export async function saveEditorTimelineVersionApi(
  baseUrl: string,
  projectId: string,
  changeNote: string
): Promise<ApiResponse<EditorTimeline>> {
  return requestJson<ApiResponse<EditorTimeline>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/editor/timeline/versions`,
    { method: "POST", body: { change_note: changeNote }, timeoutMs: 10000 }
  );
}

export async function undoEditorTimelineApi(
  baseUrl: string,
  projectId: string
): Promise<ApiResponse<EditorTimeline>> {
  return requestJson<ApiResponse<EditorTimeline>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/editor/timeline/undo`,
    { method: "POST", timeoutMs: 10000 }
  );
}

export async function restoreEditorTimelineVersionApi(
  baseUrl: string,
  projectId: string,
  versionNumber: number
): Promise<ApiResponse<EditorTimeline>> {
  return requestJson<ApiResponse<EditorTimeline>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/editor/timeline/versions/${versionNumber}/restore`,
    { method: "POST", timeoutMs: 10000 }
  );
}

export async function updateEditorTrackApi(
  baseUrl: string,
  projectId: string,
  trackId: string,
  payload: TrackUpdateRequest
): Promise<ApiResponse<EditorTimeline>> {
  return requestJson<ApiResponse<EditorTimeline>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/editor/tracks/${encodeURIComponent(trackId)}`,
    { method: "PATCH", body: payload, timeoutMs: 10000 }
  );
}

export async function addTimelineClipApi(
  baseUrl: string,
  projectId: string,
  payload: ClipAddRequest
): Promise<ApiResponse<EditorTimeline>> {
  return requestJson<ApiResponse<EditorTimeline>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/editor/clips`,
    { method: "POST", body: payload, timeoutMs: 15000 }
  );
}

export async function updateTimelineClipApi(
  baseUrl: string,
  projectId: string,
  clipId: string,
  payload: ClipUpdateRequest
): Promise<ApiResponse<EditorTimeline>> {
  return requestJson<ApiResponse<EditorTimeline>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/editor/clips/${encodeURIComponent(clipId)}`,
    { method: "PATCH", body: payload, timeoutMs: 10000 }
  );
}

export async function splitTimelineClipApi(
  baseUrl: string,
  projectId: string,
  clipId: string,
  payload: ClipSplitRequest
): Promise<ApiResponse<EditorTimeline>> {
  return requestJson<ApiResponse<EditorTimeline>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/editor/clips/${encodeURIComponent(clipId)}/split`,
    { method: "POST", body: payload, timeoutMs: 10000 }
  );
}

export async function duplicateTimelineClipApi(
  baseUrl: string,
  projectId: string,
  clipId: string
): Promise<ApiResponse<EditorTimeline>> {
  return requestJson<ApiResponse<EditorTimeline>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/editor/clips/${encodeURIComponent(clipId)}/duplicate`,
    { method: "POST", timeoutMs: 10000 }
  );
}

export async function removeTimelineClipApi(
  baseUrl: string,
  projectId: string,
  clipId: string
): Promise<ApiResponse<EditorTimeline>> {
  return requestJson<ApiResponse<EditorTimeline>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/editor/clips/${encodeURIComponent(clipId)}`,
    { method: "DELETE", timeoutMs: 10000 }
  );
}

export async function setTimelineTransitionApi(
  baseUrl: string,
  projectId: string,
  payload: TransitionSetRequest
): Promise<ApiResponse<EditorTimeline>> {
  return requestJson<ApiResponse<EditorTimeline>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/editor/transitions`,
    { method: "PUT", body: payload, timeoutMs: 10000 }
  );
}

export async function updateEditorAudioMixApi(
  baseUrl: string,
  projectId: string,
  payload: AudioMixSettings
): Promise<ApiResponse<EditorTimeline>> {
  return requestJson<ApiResponse<EditorTimeline>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/editor/audio-mix`,
    { method: "PUT", body: payload, timeoutMs: 10000 }
  );
}

export async function uploadEditorAudioApi(
  baseUrl: string,
  projectId: string,
  file: File,
  options: {
    role?: string;
    addToTimeline?: boolean;
    loopEnabled?: boolean;
    volume?: number;
  } = {}
): Promise<ApiResponse<EditorWorkspace>> {
  const cleanBase = validateHttpUrl(baseUrl);
  const form = new FormData();
  form.append("file", file);
  form.append("role", options.role ?? "music");
  form.append("add_to_timeline", options.addToTimeline === false ? "false" : "true");
  form.append("loop_enabled", options.loopEnabled ? "true" : "false");
  form.append("volume", String(options.volume ?? 0.35));
  const response = await fetch(
    `${cleanBase}/api/v1/projects/${encodeURIComponent(projectId)}/editor/audio/upload`,
    {
      method: "POST",
      body: form,
    }
  );
  if (!response.ok) {
    let errorMessage = `Upload failed with HTTP ${response.status}`;
    let errorCode = `HTTP_${response.status}`;
    try {
      const parsed = (await response.json()) as ErrorResponse;
      if (parsed?.error?.message) {
        errorMessage = parsed.error.message;
        errorCode = parsed.error.code || errorCode;
      }
    } catch {
      // Non-JSON error
    }
    throw new BackendRequestError(errorMessage, response.status, errorCode);
  }
  return (await response.json()) as ApiResponse<EditorWorkspace>;
}

export async function previewEditorAudioMixApi(
  baseUrl: string,
  projectId: string
): Promise<ApiResponse<AudioPreviewResponse>> {
  return requestJson<ApiResponse<AudioPreviewResponse>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/editor/audio/preview-mix`,
    { method: "POST", timeoutMs: 60000 }
  );
}

export async function uploadEditorSubtitlesApi(
  baseUrl: string,
  projectId: string,
  payload: SubtitleUploadTextRequest
): Promise<ApiResponse<EditorTimeline>> {
  return requestJson<ApiResponse<EditorTimeline>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/editor/subtitles/upload`,
    { method: "POST", body: payload, timeoutMs: 10000 }
  );
}

export async function generateEditorSubtitlesApi(
  baseUrl: string,
  projectId: string,
  payload: SubtitleGenerateRequest = {}
): Promise<ApiResponse<EditorTimeline>> {
  return requestJson<ApiResponse<EditorTimeline>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/editor/subtitles/generate`,
    { method: "POST", body: payload, timeoutMs: 10000 }
  );
}

export async function updateEditorSubtitlesApi(
  baseUrl: string,
  projectId: string,
  payload: SubtitlesUpdateRequest
): Promise<ApiResponse<EditorTimeline>> {
  return requestJson<ApiResponse<EditorTimeline>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/editor/subtitles`,
    { method: "PUT", body: payload, timeoutMs: 10000 }
  );
}

export async function addEditorOverlayApi(
  baseUrl: string,
  projectId: string,
  payload: TextOverlayCreateRequest
): Promise<ApiResponse<EditorTimeline>> {
  return requestJson<ApiResponse<EditorTimeline>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/editor/overlays`,
    { method: "POST", body: payload, timeoutMs: 10000 }
  );
}

export async function updateEditorOverlayApi(
  baseUrl: string,
  projectId: string,
  overlayId: string,
  payload: TextOverlayUpdateRequest
): Promise<ApiResponse<EditorTimeline>> {
  return requestJson<ApiResponse<EditorTimeline>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/editor/overlays/${encodeURIComponent(overlayId)}`,
    { method: "PATCH", body: payload, timeoutMs: 10000 }
  );
}

export async function deleteEditorOverlayApi(
  baseUrl: string,
  projectId: string,
  overlayId: string
): Promise<ApiResponse<EditorTimeline>> {
  return requestJson<ApiResponse<EditorTimeline>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/editor/overlays/${encodeURIComponent(overlayId)}`,
    { method: "DELETE", timeoutMs: 10000 }
  );
}

export async function startEditorRenderApi(
  baseUrl: string,
  projectId: string,
  payload: RenderStartRequest,
  sync = false
): Promise<ApiResponse<RenderJob>> {
  const qs = sync ? "?sync=true" : "";
  return requestJson<ApiResponse<RenderJob>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/editor/render${qs}`,
    { method: "POST", body: payload, timeoutMs: sync ? 180000 : 15000 }
  );
}

export async function fetchEditorRenderJobApi(
  baseUrl: string,
  projectId: string,
  renderJobId: string
): Promise<ApiResponse<RenderJob>> {
  return requestJson<ApiResponse<RenderJob>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/editor/render/${encodeURIComponent(renderJobId)}`,
    { timeoutMs: 8000 }
  );
}

export async function cancelEditorRenderApi(
  baseUrl: string,
  projectId: string,
  renderJobId: string
): Promise<ApiResponse<RenderJob>> {
  return requestJson<ApiResponse<RenderJob>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/editor/render/${encodeURIComponent(renderJobId)}/cancel`,
    { method: "POST", timeoutMs: 8000 }
  );
}

export async function retryEditorRenderApi(
  baseUrl: string,
  projectId: string,
  renderJobId: string
): Promise<ApiResponse<RenderJob>> {
  return requestJson<ApiResponse<RenderJob>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/editor/render/${encodeURIComponent(renderJobId)}/retry`,
    { method: "POST", timeoutMs: 15000 }
  );
}

export async function extractRenderKeyframeApi(
  baseUrl: string,
  projectId: string,
  renderAssetId: string,
  timestampSeconds = 1.0
): Promise<ApiResponse<Record<string, unknown>>> {
  return requestJson<ApiResponse<Record<string, unknown>>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/editor/renders/${encodeURIComponent(renderAssetId)}/extract-frame?timestamp_seconds=${encodeURIComponent(String(timestampSeconds))}`,
    { method: "POST", timeoutMs: 20000 }
  );
}

// ---------------------------------------------------------------------------
// Phase 10: Thumbnail Designer & YouTube Content & Publishing API Helpers
// ---------------------------------------------------------------------------

import type {
  ThumbnailDesign,
  ThumbnailWorkspace,
  VideoAnalysisReport,
  YouTubeAccountConnection,
  YouTubeMetadata,
  YouTubeOAuthStatus,
  YouTubePlaylistItem,
  YouTubePublishPrepare,
  YouTubePublishingRecord,
  YouTubeUploadJob,
} from "@/types/api";

export async function fetchThumbnailWorkspaceApi(
  baseUrl: string,
  projectId: string
): Promise<ApiResponse<ThumbnailWorkspace>> {
  return requestJson<ApiResponse<ThumbnailWorkspace>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/thumbnails/workspace`,
    { timeoutMs: 10000 }
  );
}

export async function analyzeVideoThumbnailsApi(
  baseUrl: string,
  projectId: string,
  payload: { render_asset_id?: string | null; max_keyframes?: number } = {}
): Promise<ApiResponse<VideoAnalysisReport>> {
  return requestJson<ApiResponse<VideoAnalysisReport>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/thumbnails/analyze-video`,
    { method: "POST", body: payload, timeoutMs: 30000 }
  );
}

export async function generateThumbnailsApi(
  baseUrl: string,
  projectId: string,
  payload: {
    render_asset_id?: string | null;
    style?: string;
    aspect_ratio?: "16:9" | "9:16";
    concept_count?: number;
    custom_prompt?: string;
    headline_override?: string | null;
    subtitle_override?: string | null;
    background_source_asset_id?: string | null;
    output_format?: "png" | "jpg";
  }
): Promise<ApiResponse<ThumbnailDesign[]>> {
  return requestJson<ApiResponse<ThumbnailDesign[]>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/thumbnails/generate`,
    { method: "POST", body: payload, timeoutMs: 60000 }
  );
}

export async function updateThumbnailApi(
  baseUrl: string,
  projectId: string,
  thumbnailId: string,
  payload: {
    title?: string;
    style_id?: string;
    generation_prompt?: string;
    composition_spec?: Record<string, unknown>;
    change_note?: string;
    render_format?: "png" | "jpg";
  }
): Promise<ApiResponse<ThumbnailDesign>> {
  return requestJson<ApiResponse<ThumbnailDesign>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/thumbnails/${encodeURIComponent(thumbnailId)}`,
    { method: "PUT", body: payload, timeoutMs: 25000 }
  );
}

export async function uploadThumbnailImageApi(
  baseUrl: string,
  projectId: string,
  file: File,
  options: { role?: "user_upload" | "logo"; targetThumbnailId?: string | null } = {}
): Promise<ApiResponse<ThumbnailDesign>> {
  const cleanBase = validateHttpUrl(baseUrl);
  const form = new FormData();
  form.append("file", file);
  form.append("role", options.role ?? "user_upload");
  if (options.targetThumbnailId) {
    form.append("target_thumbnail_id", options.targetThumbnailId);
  }
  const response = await fetch(
    `${cleanBase}/api/v1/projects/${encodeURIComponent(projectId)}/thumbnails/upload`,
    { method: "POST", body: form }
  );
  if (!response.ok) {
    let errorMessage = `Upload failed with HTTP ${response.status}`;
    let errorCode = `HTTP_${response.status}`;
    try {
      const parsed = (await response.json()) as ErrorResponse;
      if (parsed?.error?.message) {
        errorMessage = parsed.error.message;
        errorCode = parsed.error.code || errorCode;
      }
    } catch {
      // ignore
    }
    throw new BackendRequestError(errorMessage, response.status, errorCode);
  }
  return (await response.json()) as ApiResponse<ThumbnailDesign>;
}

export async function duplicateThumbnailApi(
  baseUrl: string,
  projectId: string,
  thumbnailId: string
): Promise<ApiResponse<ThumbnailDesign>> {
  return requestJson<ApiResponse<ThumbnailDesign>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/thumbnails/${encodeURIComponent(thumbnailId)}/duplicate`,
    { method: "POST", timeoutMs: 20000 }
  );
}

export async function restoreThumbnailVersionApi(
  baseUrl: string,
  projectId: string,
  thumbnailId: string,
  versionNumber: number
): Promise<ApiResponse<ThumbnailDesign>> {
  return requestJson<ApiResponse<ThumbnailDesign>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/thumbnails/${encodeURIComponent(thumbnailId)}/versions/${versionNumber}/restore`,
    { method: "POST", timeoutMs: 20000 }
  );
}

export async function exportThumbnailApi(
  baseUrl: string,
  projectId: string,
  thumbnailId: string,
  payload: { output_format: "png" | "jpg"; jpeg_quality?: number; enforce_recommended_2mb?: boolean }
): Promise<ApiResponse<ThumbnailDesign>> {
  return requestJson<ApiResponse<ThumbnailDesign>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/thumbnails/${encodeURIComponent(thumbnailId)}/export`,
    { method: "POST", body: payload, timeoutMs: 25000 }
  );
}

export async function approveThumbnailApi(
  baseUrl: string,
  projectId: string,
  thumbnailId: string
): Promise<ApiResponse<ThumbnailDesign>> {
  return requestJson<ApiResponse<ThumbnailDesign>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/thumbnails/${encodeURIComponent(thumbnailId)}/approve`,
    { method: "POST", timeoutMs: 15000 }
  );
}

export async function deleteThumbnailApi(
  baseUrl: string,
  projectId: string,
  thumbnailId: string
): Promise<ApiResponse<{ deleted: string }>> {
  return requestJson<ApiResponse<{ deleted: string }>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/thumbnails/${encodeURIComponent(thumbnailId)}`,
    { method: "DELETE", timeoutMs: 10000 }
  );
}

export async function fetchYouTubeOAuthStatusApi(
  baseUrl: string
): Promise<ApiResponse<YouTubeOAuthStatus>> {
  return requestJson<ApiResponse<YouTubeOAuthStatus>>(baseUrl, "/api/v1/youtube/oauth/status", {
    timeoutMs: 8000,
  });
}

export async function startYouTubeOAuthApi(
  baseUrl: string,
  payload: { project_id?: string; redirect_after?: string } = {}
): Promise<ApiResponse<{ authorization_url: string; state: string; expires_at: string }>> {
  return requestJson<ApiResponse<{ authorization_url: string; state: string; expires_at: string }>>(
    baseUrl,
    "/api/v1/youtube/oauth/start",
    { method: "POST", body: payload, timeoutMs: 10000 }
  );
}

export async function disconnectYouTubeAccountApi(
  baseUrl: string,
  connectionId: string
): Promise<ApiResponse<YouTubeOAuthStatus>> {
  return requestJson<ApiResponse<YouTubeOAuthStatus>>(
    baseUrl,
    `/api/v1/youtube/accounts/${encodeURIComponent(connectionId)}`,
    { method: "DELETE", timeoutMs: 10000 }
  );
}

export async function fetchYouTubeAccountsApi(
  baseUrl: string
): Promise<ApiResponse<YouTubeAccountConnection[]>> {
  return requestJson<ApiResponse<YouTubeAccountConnection[]>>(baseUrl, "/api/v1/youtube/accounts", {
    timeoutMs: 8000,
  });
}

export async function fetchYouTubePlaylistsApi(
  baseUrl: string,
  connectionId?: string
): Promise<ApiResponse<YouTubePlaylistItem[]>> {
  const qs = connectionId ? `?connection_id=${encodeURIComponent(connectionId)}` : "";
  return requestJson<ApiResponse<YouTubePlaylistItem[]>>(
    baseUrl,
    `/api/v1/youtube/playlists${qs}`,
    { timeoutMs: 10000 }
  );
}

export async function fetchYouTubeMetadataApi(
  baseUrl: string,
  projectId: string
): Promise<ApiResponse<YouTubeMetadata>> {
  return requestJson<ApiResponse<YouTubeMetadata>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/youtube/metadata`,
    { timeoutMs: 10000 }
  );
}

export async function generateYouTubeMetadataApi(
  baseUrl: string,
  projectId: string,
  payload: { render_asset_id?: string | null; custom_instructions?: string; privacy_status?: "private" | "unlisted" | "public" } = {}
): Promise<ApiResponse<YouTubeMetadata>> {
  return requestJson<ApiResponse<YouTubeMetadata>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/youtube/metadata/generate`,
    { method: "POST", body: payload, timeoutMs: 15000 }
  );
}

export async function updateYouTubeMetadataApi(
  baseUrl: string,
  projectId: string,
  payload: Record<string, unknown>
): Promise<ApiResponse<YouTubeMetadata>> {
  return requestJson<ApiResponse<YouTubeMetadata>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/youtube/metadata`,
    { method: "PUT", body: payload, timeoutMs: 12000 }
  );
}

export async function restoreYouTubeMetadataVersionApi(
  baseUrl: string,
  projectId: string,
  versionNumber: number
): Promise<ApiResponse<YouTubeMetadata>> {
  return requestJson<ApiResponse<YouTubeMetadata>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/youtube/metadata/versions/${versionNumber}/restore`,
    { method: "POST", timeoutMs: 12000 }
  );
}

export async function prepareYouTubePublishApi(
  baseUrl: string,
  projectId: string,
  payload: {
    render_asset_id?: string | null;
    thumbnail_id?: string | null;
    connection_id?: string | null;
    playlist_id?: string | null;
    privacy_status?: "private" | "unlisted" | "public";
    publish_at?: string | null;
    made_for_kids?: boolean;
  }
): Promise<ApiResponse<YouTubePublishPrepare>> {
  return requestJson<ApiResponse<YouTubePublishPrepare>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/youtube/publish/prepare`,
    { method: "POST", body: payload, timeoutMs: 15000 }
  );
}

export async function confirmYouTubePublishApi(
  baseUrl: string,
  projectId: string,
  payload: {
    upload_job_id: string;
    confirmation_digest: string;
    confirmed_by_user: boolean;
    execute_sync?: boolean;
  }
): Promise<ApiResponse<YouTubeUploadJob>> {
  return requestJson<ApiResponse<YouTubeUploadJob>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/youtube/publish/confirm`,
    { method: "POST", body: payload, timeoutMs: 30000 }
  );
}

export async function fetchYouTubeUploadJobApi(
  baseUrl: string,
  uploadJobId: string
): Promise<ApiResponse<YouTubeUploadJob>> {
  return requestJson<ApiResponse<YouTubeUploadJob>>(
    baseUrl,
    `/api/v1/youtube/publish/jobs/${encodeURIComponent(uploadJobId)}`,
    { timeoutMs: 8000 }
  );
}

export async function retryYouTubeUploadJobApi(
  baseUrl: string,
  uploadJobId: string
): Promise<ApiResponse<YouTubeUploadJob>> {
  return requestJson<ApiResponse<YouTubeUploadJob>>(
    baseUrl,
    `/api/v1/youtube/publish/jobs/${encodeURIComponent(uploadJobId)}/retry`,
    { method: "POST", timeoutMs: 15000 }
  );
}

export async function retryYouTubeThumbnailUploadApi(
  baseUrl: string,
  uploadJobId: string
): Promise<ApiResponse<YouTubeUploadJob>> {
  return requestJson<ApiResponse<YouTubeUploadJob>>(
    baseUrl,
    `/api/v1/youtube/publish/jobs/${encodeURIComponent(uploadJobId)}/thumbnail/retry`,
    { method: "POST", timeoutMs: 25000 }
  );
}

export async function fetchYouTubePublishHistoryApi(
  baseUrl: string,
  projectId: string
): Promise<ApiResponse<{ records: YouTubePublishingRecord[]; jobs: YouTubeUploadJob[] }>> {
  return requestJson<ApiResponse<{ records: YouTubePublishingRecord[]; jobs: YouTubeUploadJob[] }>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/youtube/publish/history`,
    { timeoutMs: 10000 }
  );
}

// ---------------------------------------------------------------------------
// Phase 11: Intelligent Workflow Orchestration & Monitoring API Helpers
// ---------------------------------------------------------------------------

import type {
  MonitoringOverview,
  MonitoringResources,
  WorkflowApproval,
  WorkflowAttempt,
  WorkflowDefinition,
  WorkflowEvent,
  WorkflowExecution,
  WorkflowRecoveryTriage,
  WorkflowStageExecution,
  WorkflowStartPayload,
  WorkflowStatusSummary,
  WorkflowTemplate,
  WorkflowValidationResult,
} from "@/types/api";

export async function fetchWorkflowTemplatesApi(
  baseUrl: string
): Promise<ApiResponse<WorkflowTemplate[]>> {
  return requestJson<ApiResponse<WorkflowTemplate[]>>(
    baseUrl,
    "/api/v1/workflows/templates",
    { timeoutMs: 8000 }
  );
}

export async function fetchWorkflowDefinitionsApi(
  baseUrl: string,
  projectId?: string
): Promise<ApiResponse<WorkflowDefinition[]>> {
  const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
  return requestJson<ApiResponse<WorkflowDefinition[]>>(
    baseUrl,
    `/api/v1/workflows/definitions${qs}`,
    { timeoutMs: 8000 }
  );
}

export async function createWorkflowDefinitionApi(
  baseUrl: string,
  payload: WorkflowStartPayload & { project_id?: string | null; name: string; description?: string }
): Promise<ApiResponse<WorkflowDefinition>> {
  return requestJson<ApiResponse<WorkflowDefinition>>(
    baseUrl,
    "/api/v1/workflows/definitions",
    { method: "POST", body: payload, timeoutMs: 10000 }
  );
}

export async function validateProjectWorkflowApi(
  baseUrl: string,
  projectId: string,
  payload: WorkflowStartPayload
): Promise<ApiResponse<WorkflowValidationResult>> {
  return requestJson<ApiResponse<WorkflowValidationResult>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/workflows/validate`,
    { method: "POST", body: payload, timeoutMs: 10000 }
  );
}

export async function startProjectWorkflowApi(
  baseUrl: string,
  projectId: string,
  payload: WorkflowStartPayload
): Promise<ApiResponse<WorkflowExecution>> {
  return requestJson<ApiResponse<WorkflowExecution>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/workflows/start`,
    { method: "POST", body: payload, timeoutMs: 15000 }
  );
}

export async function fetchProjectWorkflowsApi(
  baseUrl: string,
  projectId: string
): Promise<ApiResponse<WorkflowExecution[]>> {
  return requestJson<ApiResponse<WorkflowExecution[]>>(
    baseUrl,
    `/api/v1/projects/${encodeURIComponent(projectId)}/workflows`,
    { timeoutMs: 10000 }
  );
}

export async function fetchWorkflowExecutionApi(
  baseUrl: string,
  executionId: string
): Promise<ApiResponse<WorkflowExecution>> {
  return requestJson<ApiResponse<WorkflowExecution>>(
    baseUrl,
    `/api/v1/workflows/executions/${encodeURIComponent(executionId)}`,
    { timeoutMs: 10000 }
  );
}

export async function pauseWorkflowApi(
  baseUrl: string,
  executionId: string
): Promise<ApiResponse<WorkflowExecution>> {
  return requestJson<ApiResponse<WorkflowExecution>>(
    baseUrl,
    `/api/v1/workflows/executions/${encodeURIComponent(executionId)}/pause`,
    { method: "POST", timeoutMs: 10000 }
  );
}

export async function resumeWorkflowApi(
  baseUrl: string,
  executionId: string
): Promise<ApiResponse<WorkflowExecution>> {
  return requestJson<ApiResponse<WorkflowExecution>>(
    baseUrl,
    `/api/v1/workflows/executions/${encodeURIComponent(executionId)}/resume`,
    { method: "POST", timeoutMs: 12000 }
  );
}

export async function cancelWorkflowApi(
  baseUrl: string,
  executionId: string
): Promise<ApiResponse<WorkflowExecution>> {
  return requestJson<ApiResponse<WorkflowExecution>>(
    baseUrl,
    `/api/v1/workflows/executions/${encodeURIComponent(executionId)}/cancel`,
    { method: "POST", timeoutMs: 10000 }
  );
}

export async function retryWorkflowApi(
  baseUrl: string,
  executionId: string
): Promise<ApiResponse<WorkflowExecution>> {
  return requestJson<ApiResponse<WorkflowExecution>>(
    baseUrl,
    `/api/v1/workflows/executions/${encodeURIComponent(executionId)}/retry`,
    { method: "POST", timeoutMs: 12000 }
  );
}

export async function retryWorkflowStageApi(
  baseUrl: string,
  executionId: string,
  stageId: string
): Promise<ApiResponse<WorkflowExecution>> {
  return requestJson<ApiResponse<WorkflowExecution>>(
    baseUrl,
    `/api/v1/workflows/executions/${encodeURIComponent(executionId)}/stages/${encodeURIComponent(stageId)}/retry`,
    { method: "POST", timeoutMs: 12000 }
  );
}

export async function skipWorkflowStageApi(
  baseUrl: string,
  executionId: string,
  stageId: string,
  reason?: string
): Promise<ApiResponse<WorkflowExecution>> {
  return requestJson<ApiResponse<WorkflowExecution>>(
    baseUrl,
    `/api/v1/workflows/executions/${encodeURIComponent(executionId)}/stages/${encodeURIComponent(stageId)}/skip`,
    { method: "POST", body: { reason: reason || "Skipped by operator" }, timeoutMs: 10000 }
  );
}

export async function fetchWorkflowStatusSummaryApi(
  baseUrl: string,
  executionId: string
): Promise<ApiResponse<WorkflowStatusSummary>> {
  return requestJson<ApiResponse<WorkflowStatusSummary>>(
    baseUrl,
    `/api/v1/workflows/executions/${encodeURIComponent(executionId)}/status`,
    { timeoutMs: 8000 }
  );
}

export async function fetchWorkflowEventsApi(
  baseUrl: string,
  executionId: string,
  limit = 100
): Promise<ApiResponse<WorkflowEvent[]>> {
  return requestJson<ApiResponse<WorkflowEvent[]>>(
    baseUrl,
    `/api/v1/workflows/executions/${encodeURIComponent(executionId)}/events?limit=${limit}`,
    { timeoutMs: 8000 }
  );
}

export async function fetchWorkflowStagesApi(
  baseUrl: string,
  executionId: string
): Promise<ApiResponse<WorkflowStageExecution[]>> {
  return requestJson<ApiResponse<WorkflowStageExecution[]>>(
    baseUrl,
    `/api/v1/workflows/executions/${encodeURIComponent(executionId)}/stages`,
    { timeoutMs: 8000 }
  );
}

export async function fetchWorkflowAttemptsApi(
  baseUrl: string,
  executionId: string
): Promise<ApiResponse<WorkflowAttempt[]>> {
  return requestJson<ApiResponse<WorkflowAttempt[]>>(
    baseUrl,
    `/api/v1/workflows/executions/${encodeURIComponent(executionId)}/attempts`,
    { timeoutMs: 8000 }
  );
}

export async function fetchWorkflowRecoveryTriageApi(
  baseUrl: string,
  executionId: string
): Promise<ApiResponse<WorkflowRecoveryTriage>> {
  return requestJson<ApiResponse<WorkflowRecoveryTriage>>(
    baseUrl,
    `/api/v1/workflows/executions/${encodeURIComponent(executionId)}/recovery-triage`,
    { timeoutMs: 8000 }
  );
}

export async function fetchWorkflowApprovalsApi(
  baseUrl: string,
  projectId?: string
): Promise<ApiResponse<WorkflowApproval[]>> {
  const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
  return requestJson<ApiResponse<WorkflowApproval[]>>(
    baseUrl,
    `/api/v1/workflows/approvals${qs}`,
    { timeoutMs: 8000 }
  );
}

export async function decideWorkflowApprovalApi(
  baseUrl: string,
  approvalId: string,
  action: "approve" | "reject" | "revision",
  notes = ""
): Promise<ApiResponse<WorkflowExecution>> {
  return requestJson<ApiResponse<WorkflowExecution>>(
    baseUrl,
    `/api/v1/workflows/approvals/${encodeURIComponent(approvalId)}/${action}`,
    { method: "POST", body: { notes, decided_by: "studio_operator" }, timeoutMs: 20000 }
  );
}

export async function fetchMonitoringOverviewApi(
  baseUrl: string,
  projectId?: string
): Promise<ApiResponse<MonitoringOverview>> {
  const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
  return requestJson<ApiResponse<MonitoringOverview>>(
    baseUrl,
    `/api/v1/workflows/monitoring/overview${qs}`,
    { timeoutMs: 10000 }
  );
}

export async function fetchMonitoringResourcesApi(
  baseUrl: string
): Promise<ApiResponse<MonitoringResources>> {
  return requestJson<ApiResponse<MonitoringResources>>(
    baseUrl,
    "/api/v1/workflows/monitoring/resources",
    { timeoutMs: 10000 }
  );
}

export interface BackupArchiveInfo {
  filename: string;
  size_bytes: number;
  created_at: string;
  sha256?: string;
  file_count?: number;
  schema_version?: string;
}

export async function listSystemBackupsApi(
  baseUrl: string
): Promise<ApiResponse<BackupArchiveInfo[]>> {
  return requestJson<ApiResponse<BackupArchiveInfo[]>>(
    baseUrl,
    "/api/v1/system/backups",
    { timeoutMs: 10000 }
  );
}

export async function createSystemBackupApi(
  baseUrl: string
): Promise<ApiResponse<BackupArchiveInfo>> {
  return requestJson<ApiResponse<BackupArchiveInfo>>(
    baseUrl,
    "/api/v1/system/backups",
    { method: "POST", timeoutMs: 120000 }
  );
}

export function getSystemBackupDownloadUrl(baseUrl: string, filename: string): string {
  const cleanBase = validateHttpUrl(baseUrl);
  return `${cleanBase}/api/v1/system/backups/${encodeURIComponent(filename)}/download`;
}

export async function uploadAndRestoreBackupApi(
  baseUrl: string,
  file: File
): Promise<ApiResponse<Record<string, unknown>>> {
  const cleanBase = validateHttpUrl(baseUrl);
  const formData = new FormData();
  formData.append("file", file);

  const response = await fetch(`${cleanBase}/api/v1/system/backups/upload-restore`, {
    method: "POST",
    body: formData,
  });
  if (!response.ok) {
    let errorMessage = `Upload restore failed with HTTP ${response.status}`;
    let errorCode = `HTTP_${response.status}`;
    try {
      const parsed = (await response.json()) as ErrorResponse;
      if (parsed?.error?.message) {
        errorMessage = parsed.error.message;
        errorCode = parsed.error.code || errorCode;
      }
    } catch {
      // Ignore parse error
    }
    throw new BackendRequestError(errorMessage, response.status, errorCode);
  }
  return (await response.json()) as ApiResponse<Record<string, unknown>>;
}



