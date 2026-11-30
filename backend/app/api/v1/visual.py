"""Phase 8 Visual Agent, Scene Planning, Image/Video Generation, Validation & Manifest API routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Query, UploadFile, status
from sqlalchemy.orm import Session

from agents.visual_agent import VisualGenerationMode
from app.core.config import Settings, get_settings
from app.core.exceptions import AppException
from app.db.base import get_db
from app.schemas.common import ApiResponse
from app.schemas.visual import (
    SceneAssetResponse,
    SceneImageGenerateRequest,
    SceneVideoGenerateRequest,
    SelectClipRequest,
    VisualAssetsListResponse,
    VisualBatchGenerateRequest,
    VisualFallbackConfigUpdateRequest,
    VisualFallbackHistoryResponse,
    VisualGenerationJobResponse,
    VisualManifestResponse,
    VisualModelCapabilitiesResponse,
    VisualModelsDiscoveryResponse,
    VisualPlanApproveRequest,
    VisualRegeneratePromptRequest,
    VisualSceneAttemptsResponse,
    VisualSceneDetailResponse,
    VisualSceneMergeRequest,
    VisualScenePlanRequest,
    VisualSceneReorderRequest,
    VisualSceneResponse,
    VisualScenesListResponse,
    VisualSceneSplitRequest,
    VisualSceneUpdateRequest,
)
from app.services.visual_service import VisualService

router = APIRouter(tags=["Visual Agent & AI Video Generation"])

MAX_REFERENCE_IMAGE_UPLOAD_BYTES = 25 * 1024 * 1024


def _svc(db: Session, settings: Settings) -> VisualService:
    return VisualService(db, settings)


# ---------------------------------------------------------------------------
# Visual Model Discovery & Capabilities
# ---------------------------------------------------------------------------


@router.get(
    "/visual/models",
    response_model=ApiResponse[VisualModelsDiscoveryResponse],
    summary="Discover registered image, I2V, and T2V models with GPU compatibility & capabilities",
)
def discover_visual_models(
    mode: str | None = Query(default=None, description="Optional filter: image | i2v | t2v"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VisualModelsDiscoveryResponse]:
    data = _svc(db, settings).discover_models(mode_filter=mode)
    return ApiResponse(message="Visual generation models discovered.", data=data)


@router.get(
    "/visual/models/{model_id}/capabilities",
    response_model=ApiResponse[VisualModelCapabilitiesResponse],
    summary="Inspect supported modes, resolutions, fps, duration, and controls for a visual model",
)
def get_visual_model_capabilities(
    model_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VisualModelCapabilitiesResponse]:
    data = _svc(db, settings).get_model_capabilities(model_id)
    return ApiResponse(message="Visual model capabilities retrieved.", data=data)


# ---------------------------------------------------------------------------
# Scene Management
# ---------------------------------------------------------------------------


@router.post(
    "/projects/{project_id}/visual/scenes/plan",
    response_model=ApiResponse[VisualScenesListResponse],
    summary="Generate an ordered visual scene breakdown and prompts from an approved script",
)
def plan_visual_scenes(
    project_id: str,
    payload: VisualScenePlanRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VisualScenesListResponse]:
    data = _svc(db, settings).plan_scenes(project_id, payload)
    return ApiResponse(message=f"Planned {data.total_scenes} visual scene(s).", data=data)


@router.get(
    "/projects/{project_id}/visual/scenes",
    response_model=ApiResponse[VisualScenesListResponse],
    summary="List ordered visual scenes and generation status for a project",
)
def list_visual_scenes(
    project_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VisualScenesListResponse]:
    data = _svc(db, settings).list_scenes(project_id)
    return ApiResponse(message="Project visual scenes retrieved.", data=data)


@router.get(
    "/projects/{project_id}/visual/scenes/{scene_id}",
    response_model=ApiResponse[VisualSceneDetailResponse],
    summary="Inspect scene detail, prompt versions, reference images, and generated video clips",
)
def get_visual_scene_detail(
    project_id: str,
    scene_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VisualSceneDetailResponse]:
    data = _svc(db, settings).get_scene_detail(project_id, scene_id)
    return ApiResponse(message="Visual scene detail retrieved.", data=data)


@router.put(
    "/projects/{project_id}/visual/scenes/{scene_id}",
    response_model=ApiResponse[VisualSceneResponse],
    summary="Edit a scene's prompts, duration, visual direction, or generation mode",
)
def update_visual_scene(
    project_id: str,
    scene_id: str,
    payload: VisualSceneUpdateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VisualSceneResponse]:
    data = _svc(db, settings).update_scene(project_id, scene_id, payload)
    return ApiResponse(message="Visual scene updated.", data=data)


@router.post(
    "/projects/{project_id}/visual/scenes/{scene_id}/split",
    response_model=ApiResponse[VisualScenesListResponse],
    summary="Split one scene into two sequential scenes",
)
def split_visual_scene(
    project_id: str,
    scene_id: str,
    payload: VisualSceneSplitRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VisualScenesListResponse]:
    data = _svc(db, settings).split_scene(project_id, scene_id, payload)
    return ApiResponse(message="Visual scene split.", data=data)


@router.post(
    "/projects/{project_id}/visual/scenes/{scene_id}/merge",
    response_model=ApiResponse[VisualScenesListResponse],
    summary="Merge two scenes together and renumber the scene plan",
)
def merge_visual_scenes(
    project_id: str,
    scene_id: str,
    payload: VisualSceneMergeRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VisualScenesListResponse]:
    data = _svc(db, settings).merge_scenes(project_id, scene_id, payload)
    return ApiResponse(message="Visual scenes merged.", data=data)


@router.post(
    "/projects/{project_id}/visual/scenes/reorder",
    response_model=ApiResponse[VisualScenesListResponse],
    summary="Reorder scenes according to ordered_scene_ids",
)
def reorder_visual_scenes(
    project_id: str,
    payload: VisualSceneReorderRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VisualScenesListResponse]:
    data = _svc(db, settings).reorder_scenes(project_id, payload)
    return ApiResponse(message="Visual scenes reordered.", data=data)


@router.post(
    "/projects/{project_id}/visual/scenes/{scene_id}/regenerate-prompt",
    response_model=ApiResponse[VisualSceneResponse],
    summary="Regenerate image/video prompts for a scene from narration + guidance",
)
def regenerate_visual_scene_prompt(
    project_id: str,
    scene_id: str,
    payload: VisualRegeneratePromptRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VisualSceneResponse]:
    data = _svc(db, settings).regenerate_scene_prompt(project_id, scene_id, payload)
    return ApiResponse(message="Scene prompts regenerated.", data=data)


@router.post(
    "/projects/{project_id}/visual/scenes/approve",
    response_model=ApiResponse[VisualScenesListResponse],
    summary="Approve visual scene plan, completing Stage 4 and creating a checkpoint",
)
def approve_visual_scene_plan(
    project_id: str,
    payload: VisualPlanApproveRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VisualScenesListResponse]:
    data = _svc(db, settings).approve_scene_plan(project_id, payload)
    return ApiResponse(message="Visual scene plan approved.", data=data)


# ---------------------------------------------------------------------------
# Reference Image Generation & User Upload
# ---------------------------------------------------------------------------


@router.post(
    "/projects/{project_id}/visual/scenes/{scene_id}/image/generate",
    response_model=ApiResponse[VisualGenerationJobResponse],
    summary="Generate an AI reference image for a scene using SDXL or FLUX",
)
def generate_scene_reference_image(
    project_id: str,
    scene_id: str,
    payload: SceneImageGenerateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VisualGenerationJobResponse]:
    data = _svc(db, settings).generate_scene_image(project_id, scene_id, payload)
    return ApiResponse(message="Reference image generation processed.", data=data)


@router.post(
    "/projects/{project_id}/visual/scenes/{scene_id}/image/upload",
    response_model=ApiResponse[SceneAssetResponse],
    summary="Upload and validate a user reference image for a scene without overwriting AI history",
)
async def upload_scene_reference_image(
    project_id: str,
    scene_id: str,
    file: Annotated[UploadFile, File(...)],
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[SceneAssetResponse]:
    raw_bytes = await file.read(MAX_REFERENCE_IMAGE_UPLOAD_BYTES + 1)
    if len(raw_bytes) > MAX_REFERENCE_IMAGE_UPLOAD_BYTES:
        raise AppException(
            message="Uploaded image exceeds the 25 MB per-file limit.",
            code="ASSET_TOO_LARGE",
            status_code=status.HTTP_413_REQUEST_ENTITY_LARGE
            if hasattr(status, "HTTP_413_REQUEST_ENTITY_LARGE")
            else 413,
        )
    data = _svc(db, settings).upload_scene_reference_image(
        project_id,
        scene_id,
        filename=file.filename or "reference.png",
        content=raw_bytes,
    )
    return ApiResponse(message="Reference image uploaded and validated.", data=data)


@router.get(
    "/projects/{project_id}/visual/scenes/{scene_id}/images",
    response_model=ApiResponse[list[SceneAssetResponse]],
    summary="List all generated and uploaded reference images for a scene",
)
def list_scene_reference_images(
    project_id: str,
    scene_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[list[SceneAssetResponse]]:
    data = _svc(db, settings).list_scene_images(project_id, scene_id)
    return ApiResponse(message="Scene reference images retrieved.", data=data)


@router.post(
    "/projects/{project_id}/visual/scenes/{scene_id}/image/retry",
    response_model=ApiResponse[VisualGenerationJobResponse],
    summary="Retry reference image generation for a single scene",
)
def retry_scene_reference_image(
    project_id: str,
    scene_id: str,
    payload: SceneImageGenerateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VisualGenerationJobResponse]:
    data = _svc(db, settings).generate_scene_image(project_id, scene_id, payload)
    return ApiResponse(message="Reference image retry processed.", data=data)


# ---------------------------------------------------------------------------
# Video Generation (I2V / T2V / Batch / Cancel / Retry)
# ---------------------------------------------------------------------------


@router.post(
    "/projects/{project_id}/visual/scenes/{scene_id}/video/image-to-video",
    response_model=ApiResponse[VisualGenerationJobResponse],
    summary="Generate an Image-to-Video clip for a scene from its reference image",
)
def generate_scene_i2v(
    project_id: str,
    scene_id: str,
    payload: SceneVideoGenerateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VisualGenerationJobResponse]:
    data = _svc(db, settings).generate_scene_video(
        project_id, scene_id, VisualGenerationMode.IMAGE_TO_VIDEO, payload
    )
    return ApiResponse(message="Image-to-Video job created.", data=data)


@router.post(
    "/projects/{project_id}/visual/scenes/{scene_id}/video/text-to-video",
    response_model=ApiResponse[VisualGenerationJobResponse],
    summary="Generate a Text-to-Video clip directly from a scene video prompt",
)
def generate_scene_t2v(
    project_id: str,
    scene_id: str,
    payload: SceneVideoGenerateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VisualGenerationJobResponse]:
    data = _svc(db, settings).generate_scene_video(
        project_id, scene_id, VisualGenerationMode.TEXT_TO_VIDEO, payload
    )
    return ApiResponse(message="Text-to-Video job created.", data=data)


@router.post(
    "/projects/{project_id}/visual/scenes/{scene_id}/generate",
    response_model=ApiResponse[VisualGenerationJobResponse],
    summary="Generate video clip for a scene using its configured generation_mode",
)
def generate_scene_default(
    project_id: str,
    scene_id: str,
    payload: SceneVideoGenerateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VisualGenerationJobResponse]:
    data = _svc(db, settings).retry_scene(project_id, scene_id, payload)
    return ApiResponse(message="Scene video job created.", data=data)


@router.post(
    "/projects/{project_id}/visual/generate-all",
    response_model=ApiResponse[VisualGenerationJobResponse],
    summary="Generate video clips sequentially or in batch across project scenes",
)
def generate_all_project_videos(
    project_id: str,
    payload: VisualBatchGenerateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VisualGenerationJobResponse]:
    data = _svc(db, settings).generate_batch_videos(project_id, payload)
    return ApiResponse(message="Batch visual generation started.", data=data)


@router.get(
    "/projects/{project_id}/visual/jobs/{job_id}",
    response_model=ApiResponse[VisualGenerationJobResponse],
    summary="Poll visual generation job status, progress, and attempt history",
)
def get_visual_job(
    project_id: str,
    job_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VisualGenerationJobResponse]:
    data = _svc(db, settings).get_visual_job(project_id, job_id)
    return ApiResponse(message="Visual generation job retrieved.", data=data)


@router.post(
    "/projects/{project_id}/visual/jobs/{job_id}/cancel",
    response_model=ApiResponse[VisualGenerationJobResponse],
    summary="Cancel an active or queued visual generation job",
)
def cancel_visual_job(
    project_id: str,
    job_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VisualGenerationJobResponse]:
    data = _svc(db, settings).cancel_visual_job(project_id, job_id)
    return ApiResponse(message="Visual generation cancellation requested.", data=data)


@router.post(
    "/projects/{project_id}/visual/scenes/{scene_id}/retry",
    response_model=ApiResponse[VisualGenerationJobResponse],
    summary="Retry a single failed or interrupted scene without re-running completed scenes",
)
def retry_visual_scene(
    project_id: str,
    scene_id: str,
    payload: SceneVideoGenerateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VisualGenerationJobResponse]:
    data = _svc(db, settings).retry_scene(project_id, scene_id, payload)
    return ApiResponse(message="Scene retry job created.", data=data)


# ---------------------------------------------------------------------------
# Fallback, Attempts, Validation, Asset History & Phase 9 Handoff Manifest
# ---------------------------------------------------------------------------


@router.get(
    "/projects/{project_id}/visual/scenes/{scene_id}/attempts",
    response_model=ApiResponse[VisualSceneAttemptsResponse],
    summary="List generation attempts, model executions, and fallback decisions for a scene",
)
def list_visual_scene_attempts(
    project_id: str,
    scene_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VisualSceneAttemptsResponse]:
    data = _svc(db, settings).list_scene_attempts(project_id, scene_id)
    return ApiResponse(message="Scene generation attempts retrieved.", data=data)


@router.get(
    "/projects/{project_id}/visual/assets",
    response_model=ApiResponse[VisualAssetsListResponse],
    summary="List all reference images and video clips generated or uploaded for a project",
)
def list_visual_assets(
    project_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VisualAssetsListResponse]:
    data = _svc(db, settings).list_visual_assets(project_id)
    return ApiResponse(message="Visual assets retrieved.", data=data)


@router.post(
    "/projects/{project_id}/visual/scenes/{scene_id}/select-clip",
    response_model=ApiResponse[VisualSceneResponse],
    summary="Select the preferred video clip or reference image for a scene",
)
def select_preferred_scene_clip(
    project_id: str,
    scene_id: str,
    payload: SelectClipRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VisualSceneResponse]:
    data = _svc(db, settings).select_preferred_clip(project_id, scene_id, payload.scene_asset_id)
    return ApiResponse(message="Preferred scene asset updated.", data=data)


@router.post(
    "/projects/{project_id}/visual/assets/{asset_id}/validate",
    response_model=ApiResponse[SceneAssetResponse],
    summary="Validate a stored scene video clip or image asset with ffprobe/ffmpeg",
)
def validate_scene_asset(
    project_id: str,
    asset_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[SceneAssetResponse]:
    data = _svc(db, settings).validate_clip_asset(project_id, asset_id)
    return ApiResponse(message="Scene asset validated.", data=data)


@router.get(
    "/projects/{project_id}/visual/fallback-history",
    response_model=ApiResponse[VisualFallbackHistoryResponse],
    summary="Inspect fallback configuration and per-scene fallback decision history",
)
def get_visual_fallback_history(
    project_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VisualFallbackHistoryResponse]:
    data = _svc(db, settings).get_fallback_history(project_id)
    return ApiResponse(message="Visual fallback history retrieved.", data=data)


@router.put(
    "/projects/{project_id}/visual/fallback-config",
    response_model=ApiResponse[VisualFallbackHistoryResponse],
    summary="Update ordered fallback model chain for image_generation, image_to_video, or text_to_video",
)
def update_visual_fallback_config(
    project_id: str,
    payload: VisualFallbackConfigUpdateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VisualFallbackHistoryResponse]:
    data = _svc(db, settings).update_fallback_config(project_id, payload)
    return ApiResponse(message="Visual fallback configuration updated.", data=data)


@router.get(
    "/projects/{project_id}/visual/manifest",
    response_model=ApiResponse[VisualManifestResponse],
    summary="Build structured Phase 9 scene manifest with ordered validated clips and narration metadata",
)
def get_phase9_scene_manifest(
    project_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VisualManifestResponse]:
    data = _svc(db, settings).get_phase9_manifest(project_id)
    return ApiResponse(message="Phase 9 scene manifest built.", data=data)
