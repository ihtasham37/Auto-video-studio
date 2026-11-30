"""Scene asset formatting and Phase 9 editorial handoff manifest builder."""

from __future__ import annotations

from typing import Any

from agents.visual_agent.schemas import utcnow_iso


def build_phase9_scene_manifest(
    *,
    project_id: str,
    script: dict[str, Any] | None,
    scenes: list[dict[str, Any]],
    scene_assets_by_id: dict[str, dict[str, Any]],
    audio_assets_by_section_id: dict[str, dict[str, Any]],
    master_audio_asset: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble a Phase 9-ready ordered manifest of validated scenes, video clips, and audio links."""
    ordered_scenes = sorted(scenes, key=lambda item: int(item.get("scene_order") or 0))
    manifest_items: list[dict[str, Any]] = []
    ready_count = 0
    total_duration = 0.0

    for sc in ordered_scenes:
        clip_id = sc.get("selected_video_asset_id")
        clip_asset = scene_assets_by_id.get(str(clip_id)) if clip_id else None
        ref_id = sc.get("reference_image_asset_id")
        ref_asset = scene_assets_by_id.get(str(ref_id)) if ref_id else None
        sec_id = str(sc.get("source_section_id") or "")
        sec_audio = audio_assets_by_section_id.get(sec_id)

        est_dur = float(sc.get("estimated_duration_seconds") or 0.0)
        clip_dur = float(clip_asset.get("duration_seconds") or 0.0) if clip_asset else 0.0
        total_duration += clip_dur if clip_dur > 0 else est_dur

        clip_ready = bool(
            clip_asset
            and clip_asset.get("validated")
            and sc.get("generation_status") == "completed"
        )
        if clip_ready:
            ready_count += 1

        manifest_items.append(
            {
                "scene_id": sc["scene_id"],
                "scene_order": int(sc["scene_order"]),
                "scene_title": sc["scene_title"],
                "source_section_id": sec_id,
                "source_section_title": sc.get("source_section_title") or "",
                "narration_text": sc.get("narration_text") or "",
                "estimated_scene_duration_seconds": est_dur,
                "aspect_ratio": sc.get("aspect_ratio") or "16:9",
                "target_resolution": sc.get("target_resolution") or "480p",
                "generation_mode": sc.get("generation_mode") or "image_to_video",
                "generation_status": sc.get("generation_status") or "pending",
                "scene_approved": bool(sc.get("scene_approved", False)),
                "clip_ready": clip_ready,
                "video_clip": (
                    {
                        "scene_asset_id": clip_asset["scene_asset_id"],
                        "asset_id": clip_asset["asset_id"],
                        "filename": clip_asset.get("filename"),
                        "storage_path": clip_asset.get("storage_path"),
                        "checksum": clip_asset.get("checksum"),
                        "duration_seconds": clip_asset.get("duration_seconds"),
                        "width": clip_asset.get("width"),
                        "height": clip_asset.get("height"),
                        "fps": clip_asset.get("fps"),
                        "frame_count": clip_asset.get("frame_count"),
                        "video_codec": clip_asset.get("video_codec"),
                        "container_format": clip_asset.get("container_format"),
                        "model_id": clip_asset.get("model_id"),
                        "download_url": clip_asset.get("download_url"),
                    }
                    if clip_asset
                    else None
                ),
                "reference_image": (
                    {
                        "scene_asset_id": ref_asset["scene_asset_id"],
                        "asset_id": ref_asset["asset_id"],
                        "checksum": ref_asset.get("checksum"),
                        "width": ref_asset.get("width"),
                        "height": ref_asset.get("height"),
                        "is_user_upload": bool(ref_asset.get("is_user_upload", False)),
                        "download_url": ref_asset.get("download_url"),
                    }
                    if ref_asset
                    else None
                ),
                "section_audio": (
                    {
                        "audio_asset_id": sec_audio["audio_asset_id"],
                        "asset_id": sec_audio["asset_id"],
                        "checksum": sec_audio.get("checksum"),
                        "duration_seconds": sec_audio.get("duration_seconds"),
                        "download_url": sec_audio.get("download_url"),
                    }
                    if sec_audio
                    else None
                ),
            }
        )

    return {
        "manifest_version": "1.0",
        "project_id": project_id,
        "generated_at": utcnow_iso(),
        "ready_for_phase9_editing": len(ordered_scenes) > 0 and ready_count == len(ordered_scenes),
        "total_scenes": len(ordered_scenes),
        "completed_video_scenes": ready_count,
        "estimated_total_duration_seconds": round(total_duration, 2),
        "script": (
            {
                "script_id": script.get("script_id"),
                "title": script.get("title"),
                "current_version": script.get("current_version"),
                "approved_version": script.get("approved_version"),
                "is_approved": bool(script.get("is_approved", False)),
            }
            if script
            else None
        ),
        "master_narration_audio": (
            {
                "audio_asset_id": master_audio_asset["audio_asset_id"],
                "asset_id": master_audio_asset["asset_id"],
                "checksum": master_audio_asset.get("checksum"),
                "duration_seconds": master_audio_asset.get("duration_seconds"),
                "download_url": master_audio_asset.get("download_url"),
            }
            if master_audio_asset
            else None
        ),
        "scenes": manifest_items,
    }
