"""Visual model capability registry, compatibility inspection, and honest hardware filtering."""

from __future__ import annotations

from agents.visual_agent.schemas import (
    ResolutionOption,
    VisualGenerationMode,
    VisualModelCapabilities,
)
from model_manager import (
    HardwareProfile,
    ModelCacheManager,
    ModelCategory,
    ModelCompatibilityAnalyzer,
    ModelDefinition,
    ModelLifecycleManager,
    ModelRegistry,
)

# Verified/explicit capability specifications per known model_id.
# Unverified custom models receive conservative unknown defaults instead of invented specs.
_MODEL_VISUAL_SPECS: dict[str, dict[str, object]] = {
    "sdxl-base-1.0": {
        "supported_modes": [VisualGenerationMode.REFERENCE_IMAGE_ONLY.value],
        "supported_resolutions": [
            ResolutionOption("720p (16:9)", 1280, 720, "16:9", "720p"),
            ResolutionOption("576p (16:9)", 1024, 576, "16:9", "480p"),
            ResolutionOption("720p (9:16)", 720, 1280, "9:16", "720p"),
            ResolutionOption("1024x1024 (1:1)", 1024, 1024, "1:1", "720p"),
        ],
        "supported_aspect_ratios": ["16:9", "9:16", "1:1"],
        "supported_fps": [],
        "min_duration_seconds": 0.0,
        "max_duration_seconds": 0.0,
        "supported_input_formats": ["text"],
        "supported_output_formats": ["png", "jpg", "webp"],
        "supports_seed": True,
        "supports_negative_prompt": True,
        "supports_steps": True,
        "default_steps": 25,
        "min_steps": 10,
        "max_steps": 50,
        "supports_guidance_scale": True,
        "default_guidance_scale": 7.0,
        "supports_motion_intensity": False,
        "supported_camera_controls": [],
        "camera_control_via_prompt_only": True,
    },
    "flux-1-schnell": {
        "supported_modes": [VisualGenerationMode.REFERENCE_IMAGE_ONLY.value],
        "supported_resolutions": [
            ResolutionOption("720p (16:9)", 1280, 720, "16:9", "720p"),
            ResolutionOption("576p (16:9)", 1024, 576, "16:9", "480p"),
            ResolutionOption("720p (9:16)", 720, 1280, "9:16", "720p"),
            ResolutionOption("1024x1024 (1:1)", 1024, 1024, "1:1", "720p"),
        ],
        "supported_aspect_ratios": ["16:9", "9:16", "1:1"],
        "supported_fps": [],
        "min_duration_seconds": 0.0,
        "max_duration_seconds": 0.0,
        "supported_input_formats": ["text"],
        "supported_output_formats": ["png", "jpg", "webp"],
        "supports_seed": True,
        "supports_negative_prompt": False,
        "supports_steps": True,
        "default_steps": 4,
        "min_steps": 1,
        "max_steps": 8,
        "supports_guidance_scale": False,
        "default_guidance_scale": 0.0,
        "supports_motion_intensity": False,
        "supported_camera_controls": [],
        "camera_control_via_prompt_only": True,
    },
    "ltx-video": {
        "supported_modes": [
            VisualGenerationMode.IMAGE_TO_VIDEO.value,
            VisualGenerationMode.TEXT_TO_VIDEO.value,
        ],
        "supported_resolutions": [
            ResolutionOption("480p (16:9)", 832, 480, "16:9", "480p"),
            ResolutionOption("720p (16:9)", 1216, 704, "16:9", "720p"),
            ResolutionOption("480p (9:16)", 480, 832, "9:16", "480p"),
            ResolutionOption("512x512 (1:1)", 512, 512, "1:1", "480p"),
        ],
        "supported_aspect_ratios": ["16:9", "9:16", "1:1"],
        "supported_fps": [24, 25],
        "min_duration_seconds": 2.0,
        "max_duration_seconds": 5.0,
        "supported_input_formats": ["text", "png", "jpg", "webp"],
        "supported_output_formats": ["mp4"],
        "supports_seed": True,
        "supports_negative_prompt": True,
        "supports_steps": True,
        "default_steps": 30,
        "min_steps": 10,
        "max_steps": 50,
        "supports_guidance_scale": True,
        "default_guidance_scale": 3.0,
        "supports_motion_intensity": False,
        "supported_camera_controls": [
            "static",
            "slow_zoom_in",
            "slow_zoom_out",
            "pan_left",
            "pan_right",
            "tilt_up",
            "tilt_down",
            "tracking",
            "dolly",
            "orbit",
            "aerial",
        ],
        "camera_control_via_prompt_only": True,
    },
    "wan2.1-t2v-1.3b": {
        "supported_modes": [VisualGenerationMode.TEXT_TO_VIDEO.value],
        "supported_resolutions": [
            ResolutionOption("480p (16:9)", 832, 480, "16:9", "480p"),
            ResolutionOption("480p (9:16)", 480, 832, "9:16", "480p"),
            ResolutionOption("640x640 (1:1)", 640, 640, "1:1", "480p"),
        ],
        "supported_aspect_ratios": ["16:9", "9:16", "1:1"],
        "supported_fps": [16],
        "min_duration_seconds": 2.0,
        "max_duration_seconds": 5.0,
        "supported_input_formats": ["text"],
        "supported_output_formats": ["mp4"],
        "supports_seed": True,
        "supports_negative_prompt": True,
        "supports_steps": True,
        "default_steps": 30,
        "min_steps": 10,
        "max_steps": 50,
        "supports_guidance_scale": True,
        "default_guidance_scale": 5.0,
        "supports_motion_intensity": False,
        "supported_camera_controls": [
            "static",
            "slow_zoom_in",
            "slow_zoom_out",
            "pan_left",
            "pan_right",
            "tracking",
            "aerial",
        ],
        "camera_control_via_prompt_only": True,
    },
    "svd-xt-img2vid": {
        "supported_modes": [VisualGenerationMode.IMAGE_TO_VIDEO.value],
        "supported_resolutions": [
            ResolutionOption("576p (16:9)", 1024, 576, "16:9", "480p"),
            ResolutionOption("480p (16:9)", 832, 480, "16:9", "480p"),
            ResolutionOption("576p (9:16)", 576, 1024, "9:16", "480p"),
            ResolutionOption("576x576 (1:1)", 576, 576, "1:1", "480p"),
        ],
        "supported_aspect_ratios": ["16:9", "9:16", "1:1"],
        "supported_fps": [6, 7, 12, 14],
        "min_duration_seconds": 2.0,
        "max_duration_seconds": 4.0,
        "supported_input_formats": ["png", "jpg", "webp"],
        "supported_output_formats": ["mp4"],
        "supports_seed": True,
        "supports_negative_prompt": False,
        "supports_steps": True,
        "default_steps": 25,
        "min_steps": 10,
        "max_steps": 35,
        "supports_guidance_scale": False,
        "default_guidance_scale": 1.0,
        "supports_motion_intensity": True,
        "supported_camera_controls": [],
        "camera_control_via_prompt_only": True,
    },
}


def build_visual_model_capabilities(
    model: ModelDefinition,
    *,
    compatibility_report: Any = None,
    cached: bool = False,
    loaded: bool = False,
) -> VisualModelCapabilities:
    """Build honest model capability descriptor combining static metadata and live hardware check."""
    known = _MODEL_VISUAL_SPECS.get(model.model_id)

    if known is not None:
        supported_modes = list(known["supported_modes"])  # type: ignore[arg-type]
        resolutions = list(known["supported_resolutions"])  # type: ignore[arg-type]
        aspect_ratios = list(known["supported_aspect_ratios"])  # type: ignore[arg-type]
        fps_list = list(known["supported_fps"])  # type: ignore[arg-type]
        min_dur = float(known["min_duration_seconds"])  # type: ignore[arg-type]
        max_dur = float(known["max_duration_seconds"])  # type: ignore[arg-type]
        in_formats = list(known["supported_input_formats"])  # type: ignore[arg-type]
        out_formats = list(known["supported_output_formats"])  # type: ignore[arg-type]
        supports_seed = bool(known["supports_seed"])
        supports_neg = bool(known["supports_negative_prompt"])
        supports_steps = bool(known["supports_steps"])
        def_steps = int(known["default_steps"])  # type: ignore[arg-type]
        min_steps = int(known["min_steps"])  # type: ignore[arg-type]
        max_steps = int(known["max_steps"])  # type: ignore[arg-type]
        supports_cfg = bool(known["supports_guidance_scale"])
        def_cfg = float(known["default_guidance_scale"])  # type: ignore[arg-type]
        supports_motion = bool(known["supports_motion_intensity"])
        cam_controls = list(known["supported_camera_controls"])  # type: ignore[arg-type]
        cam_prompt_only = bool(known["camera_control_via_prompt_only"])
    else:
        # Custom or uncatalogued models: conservative non-invented defaults from category
        if model.category == ModelCategory.IMAGE_GENERATION:
            supported_modes = [VisualGenerationMode.REFERENCE_IMAGE_ONLY.value]
            resolutions = [
                ResolutionOption("576p (16:9)", 1024, 576, "16:9", "480p"),
                ResolutionOption("512x512 (1:1)", 512, 512, "1:1", "480p"),
            ]
            fps_list = []
            min_dur = 0.0
            max_dur = 0.0
            in_formats = ["text"]
            out_formats = ["png"]
        elif model.category == ModelCategory.IMAGE_TO_VIDEO:
            supported_modes = [VisualGenerationMode.IMAGE_TO_VIDEO.value]
            resolutions = [
                ResolutionOption("480p (16:9)", 832, 480, "16:9", "480p"),
                ResolutionOption("480p (9:16)", 480, 832, "9:16", "480p"),
                ResolutionOption("512x512 (1:1)", 512, 512, "1:1", "480p"),
            ]
            fps_list = [16, 24]
            min_dur = 2.0
            max_dur = 4.0
            in_formats = ["png", "jpg"]
            out_formats = ["mp4"]
        else:
            supported_modes = [VisualGenerationMode.TEXT_TO_VIDEO.value]
            resolutions = [
                ResolutionOption("480p (16:9)", 832, 480, "16:9", "480p"),
                ResolutionOption("480p (9:16)", 480, 832, "9:16", "480p"),
                ResolutionOption("512x512 (1:1)", 512, 512, "1:1", "480p"),
            ]
            fps_list = [16, 24]
            min_dur = 2.0
            max_dur = 4.0
            in_formats = ["text"]
            out_formats = ["mp4"]

        aspect_ratios = ["16:9", "9:16", "1:1"]
        supports_seed = True
        supports_neg = True
        supports_steps = True
        def_steps = 20
        min_steps = 5
        max_steps = 50
        supports_cfg = True
        def_cfg = 4.0
        supports_motion = False
        cam_controls = []
        cam_prompt_only = True

    compat_ok = bool(getattr(compatibility_report, "compatible", False)) if compatibility_report else False
    compat_status = (
        compatibility_report.status.value
        if compatibility_report is not None
        else "unknown_compatibility"
    )
    compat_reason = ""
    if compatibility_report is not None:
        reasons = list(getattr(compatibility_report, "reasons", []) or [])
        warnings = list(getattr(compatibility_report, "warnings", []) or [])
        compat_reason = "; ".join(reasons or warnings)

    precisions = [p.value for p in model.supported_precisions]
    supports_quant = any(p in {"int8", "int4", "fp8"} for p in precisions)

    return VisualModelCapabilities(
        model_id=model.model_id,
        display_name=model.display_name,
        huggingface_repo=model.huggingface_repo,
        category=model.category.value,
        supported_modes=supported_modes,
        required_dependencies=list(model.required_dependencies),
        min_vram_gb=float(model.min_vram_gb),
        recommended_vram_gb=float(model.recommended_vram_gb),
        min_system_ram_gb=float(model.min_system_ram_gb),
        disk_size_gb=float(model.disk_size_gb),
        supported_resolutions=resolutions,
        supported_aspect_ratios=aspect_ratios,
        supported_fps=fps_list,
        min_duration_seconds=min_dur,
        max_duration_seconds=max_dur,
        supported_precisions=precisions,
        supports_quantization=supports_quant,
        supports_cpu_offload=bool(model.supports_cpu_offload),
        supports_multi_gpu=bool(model.supports_multi_gpu),
        supported_input_formats=in_formats,
        supported_output_formats=out_formats,
        supports_seed=supports_seed,
        supports_negative_prompt=supports_neg,
        supports_steps=supports_steps,
        default_steps=def_steps,
        min_steps=min_steps,
        max_steps=max_steps,
        supports_guidance_scale=supports_cfg,
        default_guidance_scale=def_cfg,
        supports_motion_intensity=supports_motion,
        supports_camera_controls=cam_controls,
        camera_control_via_prompt_only=cam_prompt_only,
        requires_gpu=bool(model.requires_cuda),
        requires_hf_token=bool(model.requires_hf_token),
        specs_verified=bool(model.specs_verified),
        verification_note=model.verification_note,
        cached=bool(cached),
        loaded=bool(loaded),
        compatible=compat_ok,
        compatibility_status=compat_status,
        compatibility_reason=compat_reason,
        optimization_options=list(getattr(compatibility_report, "optimization_options", []) or []),
        missing_dependencies=list(getattr(compatibility_report, "missing_dependencies", []) or []),
    )


def discover_visual_models(
    *,
    registry: ModelRegistry,
    cache_manager: ModelCacheManager,
    lifecycle_manager: ModelLifecycleManager,
    hardware: HardwareProfile,
    compatibility: ModelCompatibilityAnalyzer | None = None,
    mode_filter: str | None = None,
    cached_model_ids: set[str] | None = None,
    loaded_model_ids: set[str] | None = None,
) -> list[VisualModelCapabilities]:
    """Discover image, I2V, and T2V models from Phase 6 ModelRegistry with real compatibility."""
    compat = compatibility or ModelCompatibilityAnalyzer()
    categories = (
        ModelCategory.IMAGE_GENERATION,
        ModelCategory.IMAGE_TO_VIDEO,
        ModelCategory.TEXT_TO_VIDEO,
    )
    models: list[ModelDefinition] = []
    for cat in categories:
        models.extend(registry.list_models(category=cat))

    results: list[VisualModelCapabilities] = []
    for model in models:
        is_cached = (
            model.model_id in cached_model_ids
            if cached_model_ids is not None
            else bool(
                (entry := cache_manager.get_entry(model.model_id, verify_integrity=False))
                is not None
                and entry.is_complete
            )
        )
        is_loaded = (
            model.model_id in loaded_model_ids
            if loaded_model_ids is not None
            else lifecycle_manager.get_loaded(model.model_id) is not None
        )
        report = compat.analyze(
            model,
            hardware,
            require_disk_for_download=not is_cached,
            already_cached=is_cached,
        )
        caps = build_visual_model_capabilities(
            model,
            compatibility_report=report,
            cached=is_cached,
            loaded=is_loaded,
        )
        if mode_filter and not caps.supports_mode(mode_filter):
            continue
        results.append(caps)

    return results
