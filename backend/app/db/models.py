"""SQLAlchemy 2.x relational models for DocuStudio_AI project persistence and recovery."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ProjectModel(Base):
    """Persistent studio documentary project metadata and configuration."""

    __tablename__ = "projects"

    project_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_name: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    youtube_channel: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    production_mode: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    mode_locked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    video_type: Mapped[str] = mapped_column(String(80), nullable=False, default="Documentary")
    video_style: Mapped[str] = mapped_column(String(80), nullable=False, default="Atmospheric Realism")
    resolution: Mapped[str] = mapped_column(String(24), nullable=False, default="1080p")
    duration: Mapped[int] = mapped_column(Integer, nullable=False, default=8)
    aspect_ratio: Mapped[str] = mapped_column(String(16), nullable=False, default="16:9")
    motion_style: Mapped[str] = mapped_column(String(32), nullable=False, default="cinematic")
    voice_settings: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    subtitle_settings: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    music_settings: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    auto_checkpoint_recovery: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    project_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="configured", index=True
    )
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    current_stage: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )
    last_opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    jobs: Mapped[list["ProductionJobModel"]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="ProductionJobModel.started_at.desc()",
    )
    stages: Mapped[list["ProjectStageModel"]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="ProjectStageModel.stage_order.asc()",
    )
    assets: Mapped[list["ProjectAssetModel"]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="ProjectAssetModel.created_at.desc()",
    )
    checkpoints: Mapped[list["CheckpointModel"]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="CheckpointModel.created_at.desc()",
    )


class ProductionJobModel(Base):
    """Execution history entries bound to a project and optional Phase 4 runtime session."""

    __tablename__ = "production_jobs"

    job_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    job_type: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    current_stage: Mapped[str | None] = mapped_column(String(64), nullable=True)
    runtime_session_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    project: Mapped["ProjectModel"] = relationship(back_populates="jobs")
    checkpoints: Mapped[list["CheckpointModel"]] = relationship(back_populates="job")

    __table_args__ = (
        Index("ix_production_jobs_project_started", "project_id", "started_at"),
    )


class ProjectStageModel(Base):
    """Ordered documentary pipeline stages tracked per project."""

    __tablename__ = "project_stages"

    stage_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    stage_name: Mapped[str] = mapped_column(String(64), nullable=False)
    stage_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    stage_order: Mapped[int] = mapped_column(Integer, nullable=False)
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    project: Mapped["ProjectModel"] = relationship(back_populates="stages")
    assets: Mapped[list["ProjectAssetModel"]] = relationship(back_populates="stage")

    __table_args__ = (
        UniqueConstraint("project_id", "stage_order", name="uq_project_stage_order"),
        Index("ix_project_stages_project_order", "project_id", "stage_order"),
    )


class ProjectAssetModel(Base):
    """Metadata and checksum records for filesystem-stored project assets."""

    __tablename__ = "project_assets"

    asset_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    stage_id: Mapped[str | None] = mapped_column(
        ForeignKey("project_stages.stage_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    asset_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    storage_path: Mapped[str] = mapped_column(String(512), nullable=False)
    file_size: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    project: Mapped["ProjectModel"] = relationship(back_populates="assets")
    stage: Mapped["ProjectStageModel | None"] = relationship(back_populates="assets")

    __table_args__ = (
        Index("ix_project_assets_project_type", "project_id", "asset_type"),
    )


class CheckpointModel(Base):
    """Atomic recovery checkpoints capturing stage, config, and verified asset references."""

    __tablename__ = "checkpoints"

    checkpoint_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    job_id: Mapped[str | None] = mapped_column(
        ForeignKey("production_jobs.job_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    checkpoint_name: Mapped[str] = mapped_column(String(160), nullable=False)
    stage_name: Mapped[str] = mapped_column(String(64), nullable=False)
    stage_order: Mapped[int] = mapped_column(Integer, nullable=False)
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    state_data: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )

    project: Mapped["ProjectModel"] = relationship(back_populates="checkpoints")
    job: Mapped["ProductionJobModel | None"] = relationship(back_populates="checkpoints")

    __table_args__ = (
        Index("ix_checkpoints_project_created", "project_id", "created_at"),
    )


# ---------------------------------------------------------------------------
# Phase 6: GPU Resource Management & AI Model Manager Tables
# ---------------------------------------------------------------------------


class CustomModelModel(Base):
    """User-registered Hugging Face AI model metadata persisted in SQLite."""

    __tablename__ = "custom_models"

    model_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    category: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    huggingface_repo: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    version: Mapped[str] = mapped_column(String(64), nullable=False, default="main")
    disk_size_gb: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    min_vram_gb: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    recommended_vram_gb: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    min_system_ram_gb: Mapped[float] = mapped_column(Float, nullable=False, default=8.0)
    supported_precisions: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    default_precision: Mapped[str] = mapped_column(String(16), nullable=False, default="fp16")
    optimized_vram_gb: Mapped[dict[str, float]] = mapped_column(JSON, nullable=False, default=dict)
    compute_capability_min: Mapped[str | None] = mapped_column(String(16), nullable=True)
    supports_cpu_offload: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    supports_multi_gpu: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    requires_cuda: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    requires_hf_token: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    license_name: Mapped[str] = mapped_column(String(160), nullable=False, default="See Model Card")
    license_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    required_dependencies: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    tags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    specs_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    estimated_specs: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    verification_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class ModelCacheEntryModel(Base):
    """Downloaded model weight cache index across local host or remote GPU workers."""

    __tablename__ = "model_cache_entries"

    entry_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    model_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    runtime_session_id: Mapped[str] = mapped_column(String(64), nullable=False, default="local", index=True)
    category: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    huggingface_repo: Mapped[str] = mapped_column(String(255), nullable=False)
    version: Mapped[str] = mapped_column(String(64), nullable=False, default="main")
    local_path: Mapped[str] = mapped_column(String(512), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    file_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    checksum_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    checksum_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_complete: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    storage_persistence_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="persistent"
    )
    partial_files: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    downloaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    last_used_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    __table_args__ = (
        UniqueConstraint("model_id", "runtime_session_id", name="uq_cache_model_session"),
    )


class ModelOperationModel(Base):
    """Queued, running, and completed allowlisted model operations."""

    __tablename__ = "model_operations"

    operation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    model_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    operation_type: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    runtime_session_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    execution_target: Mapped[str] = mapped_column(String(32), nullable=False, default="worker")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued", index=True)
    progress_percent: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    downloaded_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    total_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    speed_mbps: Mapped[float | None] = mapped_column(Float, nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    parameters: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    result_payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LoadedModelInstanceModel(Base):
    """Models currently loaded in GPU or host memory across active runtime sessions."""

    __tablename__ = "loaded_model_instances"

    instance_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    model_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    runtime_session_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    load_status: Mapped[str] = mapped_column(String(32), nullable=False, default="loaded", index=True)
    gpu_indices: Mapped[list[int]] = mapped_column(JSON, nullable=False, default=list)
    precision: Mapped[str] = mapped_column(String(16), nullable=False, default="fp16")
    strategy: Mapped[str] = mapped_column(String(32), nullable=False, default="single_gpu")
    vram_consumed_mb: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    load_time_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    health_status: Mapped[str] = mapped_column(String(32), nullable=False, default="healthy")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    loaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    last_health_check: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("model_id", "runtime_session_id", name="uq_loaded_model_session"),
    )


class GPUResourceReservationModel(Base):
    """Independent per-GPU VRAM reservations held by loaded or loading models."""

    __tablename__ = "gpu_resource_reservations"

    reservation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    model_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    runtime_session_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    gpu_index: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    gpu_uuid: Mapped[str | None] = mapped_column(String(128), nullable=True)
    reserved_vram_mb: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    strategy: Mapped[str] = mapped_column(String(32), nullable=False, default="single_gpu")
    precision: Mapped[str] = mapped_column(String(16), nullable=False, default="fp16")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class ModelFallbackConfigModel(Base):
    """Ordered model fallback chains persisted per category/task key."""

    __tablename__ = "model_fallback_configs"

    task_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    category: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    primary_model_id: Mapped[str] = mapped_column(String(128), nullable=False)
    fallback_model_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    auto_fallback_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


# ---------------------------------------------------------------------------
# Phase 7: Script & Voice Generation Tables
# ---------------------------------------------------------------------------


class ScriptModel(Base):
    """Persisted structured documentary script with versioning and approval tracking."""

    __tablename__ = "scripts"

    script_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    topic: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(String(32), nullable=False, default="en")
    target_audience: Mapped[str] = mapped_column(String(255), nullable=False, default="Curious general audience")
    category: Mapped[str] = mapped_column(String(120), nullable=False, default="Documentary")
    writing_style: Mapped[str] = mapped_column(String(120), nullable=False, default="Analytical Documentary")
    tone: Mapped[str] = mapped_column(String(120), nullable=False, default="Professional")
    script_format: Mapped[str] = mapped_column(String(120), nullable=False, default="Documentary")
    target_duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=8)
    estimated_duration_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    total_word_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    introduction: Mapped[str] = mapped_column(Text, nullable=False, default="")
    conclusion: Mapped[str] = mapped_column(Text, nullable=False, default="")
    full_narration_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    model_info: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    generation_settings: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="generated", index=True)
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    approved_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    asset_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    sections: Mapped[list["ScriptSectionModel"]] = relationship(
        back_populates="script",
        cascade="all, delete-orphan",
        order_by="ScriptSectionModel.section_order.asc()",
    )
    versions: Mapped[list["ScriptVersionModel"]] = relationship(
        back_populates="script",
        cascade="all, delete-orphan",
        order_by="ScriptVersionModel.version_number.desc()",
    )
    voice_jobs: Mapped[list["VoiceGenerationJobModel"]] = relationship(
        back_populates="script",
        cascade="all, delete-orphan",
        order_by="VoiceGenerationJobModel.created_at.desc()",
    )


class ScriptSectionModel(Base):
    """Ordered script section prepared for voice synthesis and Phase 8 scene generation."""

    __tablename__ = "script_sections"

    section_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    script_id: Mapped[str] = mapped_column(
        ForeignKey("scripts.script_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    section_order: Mapped[int] = mapped_column(Integer, nullable=False)
    section_type: Mapped[str] = mapped_column(String(32), nullable=False, default="body")
    section_title: Mapped[str] = mapped_column(String(255), nullable=False)
    narration_text: Mapped[str] = mapped_column(Text, nullable=False)
    word_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    estimated_duration_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    script: Mapped["ScriptModel"] = relationship(back_populates="sections")

    __table_args__ = (
        Index("ix_script_sections_script_order", "script_id", "section_order"),
    )


class ScriptVersionModel(Base):
    """Immutable historical snapshot of a script version so edits/approvals never lose history."""

    __tablename__ = "script_versions"

    version_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    script_id: Mapped[str] = mapped_column(
        ForeignKey("scripts.script_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    introduction: Mapped[str] = mapped_column(Text, nullable=False, default="")
    conclusion: Mapped[str] = mapped_column(Text, nullable=False, default="")
    full_narration_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sections_snapshot: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    total_word_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    estimated_duration_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    model_info: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    generation_settings: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    change_note: Mapped[str] = mapped_column(String(255), nullable=False, default="Generated script")
    is_approved_snapshot: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )

    script: Mapped["ScriptModel"] = relationship(back_populates="versions")

    __table_args__ = (
        UniqueConstraint("script_id", "version_number", name="uq_script_version_number"),
    )


class VoiceGenerationJobModel(Base):
    """Tracks narration synthesis jobs, progress, cancellation, and section-level retry state."""

    __tablename__ = "voice_generation_jobs"

    voice_job_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    script_id: Mapped[str] = mapped_column(
        ForeignKey("scripts.script_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    production_job_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    runtime_session_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    model_id: Mapped[str] = mapped_column(String(128), nullable=False)
    mode: Mapped[str] = mapped_column(String(32), nullable=False, default="batch_combined")
    voice_settings: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued", index=True)
    progress: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    total_sections: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completed_sections: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_sections: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    master_audio_asset_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    script: Mapped["ScriptModel"] = relationship(back_populates="voice_jobs")
    sections: Mapped[list["VoiceGenerationSectionModel"]] = relationship(
        back_populates="voice_job",
        cascade="all, delete-orphan",
        order_by="VoiceGenerationSectionModel.section_order.asc()",
    )


class VoiceGenerationSectionModel(Base):
    """Per-section audio synthesis state enabling isolated retry without regenerating completed sections."""

    __tablename__ = "voice_generation_sections"

    voice_section_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    voice_job_id: Mapped[str] = mapped_column(
        ForeignKey("voice_generation_jobs.voice_job_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    script_id: Mapped[str] = mapped_column(
        ForeignKey("scripts.script_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    section_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    section_order: Mapped[int] = mapped_column(Integer, nullable=False)
    section_title: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    audio_asset_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    voice_job: Mapped["VoiceGenerationJobModel"] = relationship(back_populates="sections")

    __table_args__ = (
        Index("ix_voice_gen_sections_job_order", "voice_job_id", "section_order"),
    )


class AudioAssetModel(Base):
    """Validated audio file metadata linked to ProjectAssetModel (binary audio stays on filesystem)."""

    __tablename__ = "audio_assets"

    audio_asset_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    asset_id: Mapped[str] = mapped_column(
        ForeignKey("project_assets.asset_id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    script_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    voice_job_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    section_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    section_order: Mapped[int | None] = mapped_column(Integer, nullable=True)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="section", index=True)
    model_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    voice_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    language: Mapped[str | None] = mapped_column(String(32), nullable=True)
    audio_format: Mapped[str] = mapped_column(String(16), nullable=False, default="wav")
    sample_rate: Mapped[int] = mapped_column(Integer, nullable=False, default=24000)
    channels: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    duration_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    validated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    processing_applied: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    source_audio_asset_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )


class AgentWorkerTaskModel(Base):
    """Allowlisted Phase 7 tasks dispatched to connected Colab/Kaggle/local GPU workers."""

    __tablename__ = "agent_worker_tasks"

    task_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    agent_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    task_type: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    runtime_session_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued", index=True)
    progress_percent: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    result_payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# ---------------------------------------------------------------------------
# Phase 8: Visual Agent & AI Video Generation Tables
# ---------------------------------------------------------------------------


class VisualSceneModel(Base):
    """Ordered documentary scene derived from an approved script, holding prompts & active assets."""

    __tablename__ = "visual_scenes"

    scene_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    script_id: Mapped[str] = mapped_column(
        ForeignKey("scripts.script_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_section_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_section_title: Mapped[str] = mapped_column(String(255), nullable=False)
    scene_number: Mapped[int] = mapped_column(Integer, nullable=False)
    scene_title: Mapped[str] = mapped_column(String(255), nullable=False)
    narration_text: Mapped[str] = mapped_column(Text, nullable=False)
    estimated_duration_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=10.0)
    target_clip_duration_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=3.0)
    visual_description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    image_prompt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    video_prompt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    negative_prompt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    camera_movement: Mapped[str] = mapped_column(String(64), nullable=False, default="slow_zoom_in")
    subject_movement: Mapped[str] = mapped_column(String(64), nullable=False, default="environmental_motion")
    environment_description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    lighting: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    atmosphere: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    time_of_day: Mapped[str] = mapped_column(String(64), nullable=False, default="golden_hour")
    composition: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    visual_style: Mapped[str] = mapped_column(String(80), nullable=False, default="Cinematic")
    aspect_ratio: Mapped[str] = mapped_column(String(16), nullable=False, default="16:9")
    target_resolution: Mapped[str] = mapped_column(String(24), nullable=False, default="480p")
    generation_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="image_to_video")
    selected_model_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    generation_status: Mapped[str] = mapped_column(String(32), nullable=False, default="prompt_ready", index=True)
    plan_approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    active_reference_asset_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    active_video_asset_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    current_prompt_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    prompt_versions: Mapped[list["ScenePromptVersionModel"]] = relationship(
        back_populates="scene",
        cascade="all, delete-orphan",
        order_by="ScenePromptVersionModel.version_number.desc()",
    )
    scene_assets: Mapped[list["SceneAssetModel"]] = relationship(
        back_populates="scene",
        cascade="all, delete-orphan",
        order_by="SceneAssetModel.created_at.desc()",
    )

    __table_args__ = (
        Index("ix_visual_scenes_project_number", "project_id", "scene_number"),
    )


class ScenePromptVersionModel(Base):
    """Immutable historical snapshot of a scene's prompts and visual direction."""

    __tablename__ = "scene_prompt_versions"

    prompt_version_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    scene_id: Mapped[str] = mapped_column(
        ForeignKey("visual_scenes.scene_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    visual_description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    image_prompt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    video_prompt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    negative_prompt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    camera_movement: Mapped[str] = mapped_column(String(64), nullable=False, default="slow_zoom_in")
    subject_movement: Mapped[str] = mapped_column(String(64), nullable=False, default="environmental_motion")
    visual_style: Mapped[str] = mapped_column(String(80), nullable=False, default="Cinematic")
    change_note: Mapped[str] = mapped_column(String(255), nullable=False, default="Initial scene plan")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )

    scene: Mapped["VisualSceneModel"] = relationship(back_populates="prompt_versions")

    __table_args__ = (
        UniqueConstraint("scene_id", "version_number", name="uq_scene_prompt_version"),
    )


class VisualGenerationJobModel(Base):
    """Tracks Phase 8 image/video generation batch or single-scene jobs."""

    __tablename__ = "visual_generation_jobs"

    visual_job_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    script_id: Mapped[str] = mapped_column(
        ForeignKey("scripts.script_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    production_job_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    runtime_session_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    job_scope: Mapped[str] = mapped_column(String(32), nullable=False, default="video")
    generation_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="image_to_video")
    execution_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="sequential")
    model_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    fallback_model_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    allow_fallback: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    allow_mode_fallback: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    generation_settings: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued", index=True)
    progress: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    total_scenes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completed_scenes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_scenes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    attempts: Mapped[list["VisualGenerationAttemptModel"]] = relationship(
        back_populates="visual_job",
        cascade="all, delete-orphan",
        order_by="VisualGenerationAttemptModel.created_at.asc()",
    )


class VisualGenerationAttemptModel(Base):
    """Per-scene generation attempt record preserving retry history and fallback provenance."""

    __tablename__ = "visual_generation_attempts"

    attempt_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    visual_job_id: Mapped[str] = mapped_column(
        ForeignKey("visual_generation_jobs.visual_job_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    scene_id: Mapped[str] = mapped_column(
        ForeignKey("visual_scenes.scene_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    worker_task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    stage: Mapped[str] = mapped_column(String(32), nullable=False, default="video")
    generation_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="image_to_video")
    requested_model_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    actual_model_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    used_fallback: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    fallback_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    fallback_history: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    parameters: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued", index=True)
    progress_percent: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    output_scene_asset_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    visual_job: Mapped["VisualGenerationJobModel"] = relationship(back_populates="attempts")
    executions: Mapped[list["VisualModelExecutionModel"]] = relationship(
        back_populates="attempt",
        cascade="all, delete-orphan",
        order_by="VisualModelExecutionModel.created_at.asc()",
    )


class VisualModelExecutionModel(Base):
    """Per-model execution & GPU resource telemetry log for each scene attempt."""

    __tablename__ = "visual_model_executions"

    execution_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    attempt_id: Mapped[str] = mapped_column(
        ForeignKey("visual_generation_attempts.attempt_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    scene_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    model_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    generation_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    runtime_session_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    precision: Mapped[str | None] = mapped_column(String(16), nullable=True)
    strategy: Mapped[str | None] = mapped_column(String(32), nullable=True)
    gpu_indices: Mapped[list[int]] = mapped_column(JSON, nullable=False, default=list)
    vram_reserved_mb: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    load_time_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    inference_time_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="running")
    used_as_fallback: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    attempt: Mapped["VisualGenerationAttemptModel"] = relationship(back_populates="executions")


class SceneAssetModel(Base):
    """Validated reference image and generated video clip metadata linked to ProjectAssetModel."""

    __tablename__ = "scene_assets"

    scene_asset_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    asset_id: Mapped[str] = mapped_column(
        ForeignKey("project_assets.asset_id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    scene_id: Mapped[str] = mapped_column(
        ForeignKey("visual_scenes.scene_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    attempt_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    asset_role: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    is_user_upload: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_preferred: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    model_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    generation_mode: Mapped[str | None] = mapped_column(String(32), nullable=True)
    prompt_used: Mapped[str] = mapped_column(Text, nullable=False, default="")
    seed_used: Mapped[int | None] = mapped_column(Integer, nullable=True)
    container_format: Mapped[str] = mapped_column(String(16), nullable=False, default="mp4")
    video_codec: Mapped[str | None] = mapped_column(String(32), nullable=True)
    width: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    height: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    fps: Mapped[float | None] = mapped_column(Float, nullable=True)
    frame_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    has_audio: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    validated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    validation_diagnostics: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )

    scene: Mapped["VisualSceneModel"] = relationship(back_populates="scene_assets")


# ---------------------------------------------------------------------------
# Phase 9: Video Editor Agent & Video Assembly Engine Tables
# ---------------------------------------------------------------------------


class EditorTimelineModel(Base):
    """Master non-destructive editor timeline for a project."""

    __tablename__ = "editor_timelines"

    timeline_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False, default="Master Timeline")
    width: Mapped[int] = mapped_column(Integer, nullable=False, default=1920)
    height: Mapped[int] = mapped_column(Integer, nullable=False, default=1080)
    fps: Mapped[float] = mapped_column(Float, nullable=False, default=24.0)
    aspect_ratio: Mapped[str] = mapped_column(String(16), nullable=False, default="16:9")
    sample_rate: Mapped[int] = mapped_column(Integer, nullable=False, default=48000)
    subtitle_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="none")
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    narration_sync_report: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    tracks: Mapped[list["EditorTrackModel"]] = relationship(
        back_populates="timeline",
        cascade="all, delete-orphan",
        order_by="EditorTrackModel.order_index.asc()",
    )
    transitions: Mapped[list["TimelineTransitionModel"]] = relationship(
        back_populates="timeline",
        cascade="all, delete-orphan",
    )
    text_overlays: Mapped[list["TimelineTextOverlayModel"]] = relationship(
        back_populates="timeline",
        cascade="all, delete-orphan",
        order_by="TimelineTextOverlayModel.start_ms.asc()",
    )
    subtitles: Mapped[list["TimelineSubtitleModel"]] = relationship(
        back_populates="timeline",
        cascade="all, delete-orphan",
        order_by="TimelineSubtitleModel.start_ms.asc()",
    )
    audio_mix: Mapped["AudioMixSettingsModel | None"] = relationship(
        back_populates="timeline",
        cascade="all, delete-orphan",
        uselist=False,
    )
    versions: Mapped[list["EditorVersionModel"]] = relationship(
        back_populates="timeline",
        cascade="all, delete-orphan",
        order_by="EditorVersionModel.version_number.desc()",
    )


class EditorTrackModel(Base):
    """Multi-track container on a timeline (video, narration, music, sfx, subtitle, text_overlay)."""

    __tablename__ = "editor_tracks"

    track_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    timeline_id: Mapped[str] = mapped_column(
        ForeignKey("editor_timelines.timeline_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    track_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    order_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    muted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    visible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    locked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    volume: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)

    timeline: Mapped["EditorTimelineModel"] = relationship(back_populates="tracks")
    clips: Mapped[list["TimelineClipModel"]] = relationship(
        back_populates="track",
        cascade="all, delete-orphan",
        order_by="TimelineClipModel.start_ms.asc()",
    )


class TimelineClipModel(Base):
    """Non-destructive video/audio/image clip reference placed at integer millisecond offsets."""

    __tablename__ = "timeline_clips"

    clip_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    track_id: Mapped[str] = mapped_column(
        ForeignKey("editor_tracks.track_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    timeline_id: Mapped[str] = mapped_column(
        ForeignKey("editor_timelines.timeline_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    asset_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    source_path: Mapped[str] = mapped_column(String(512), nullable=False)
    source_type: Mapped[str] = mapped_column(String(24), nullable=False, default="video")
    label: Mapped[str] = mapped_column(String(255), nullable=False, default="Clip")
    scene_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    section_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    start_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    end_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    in_point_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    out_point_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    source_duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    speed: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    volume: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    muted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    fade_in_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    fade_out_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    loop_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    fit_mode: Mapped[str] = mapped_column(String(24), nullable=False, default="fit_pad")
    effects: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    position_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    track: Mapped["EditorTrackModel"] = relationship(back_populates="clips")


class TimelineTransitionModel(Base):
    """Transition edge connecting two adjacent video clips."""

    __tablename__ = "timeline_transitions"

    transition_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    timeline_id: Mapped[str] = mapped_column(
        ForeignKey("editor_timelines.timeline_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    from_clip_id: Mapped[str] = mapped_column(String(64), nullable=False)
    to_clip_id: Mapped[str] = mapped_column(String(64), nullable=False)
    transition_type: Mapped[str] = mapped_column(String(32), nullable=False, default="crossfade")
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=500)
    parameters: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)

    timeline: Mapped["EditorTimelineModel"] = relationship(back_populates="transitions")


class TimelineTextOverlayModel(Base):
    """Timed text/title overlay placed on the timeline."""

    __tablename__ = "timeline_text_overlays"

    overlay_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    timeline_id: Mapped[str] = mapped_column(
        ForeignKey("editor_timelines.timeline_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    track_id: Mapped[str] = mapped_column(String(64), nullable=False)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    text: Mapped[str] = mapped_column(Text, nullable=False)
    start_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    end_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=3000)
    position_preset: Mapped[str] = mapped_column(String(32), nullable=False, default="bottom_center")
    x_expr: Mapped[str] = mapped_column(String(128), nullable=False, default="(w-text_w)/2")
    y_expr: Mapped[str] = mapped_column(String(128), nullable=False, default="h-text_h-88")
    font_family: Mapped[str] = mapped_column(String(128), nullable=False, default="Sans")
    font_size: Mapped[int] = mapped_column(Integer, nullable=False, default=42)
    font_color: Mapped[str] = mapped_column(String(32), nullable=False, default="#FFFFFF")
    bg_color: Mapped[str] = mapped_column(String(32), nullable=False, default="#000000")
    box_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    opacity: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    fade_in_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=200)
    fade_out_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=200)

    timeline: Mapped["EditorTimelineModel"] = relationship(back_populates="text_overlays")


class TimelineSubtitleModel(Base):
    """Subtitle cue persisted for soft muxing or hard burn-in."""

    __tablename__ = "timeline_subtitles"

    cue_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    timeline_id: Mapped[str] = mapped_column(
        ForeignKey("editor_timelines.timeline_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    cue_index: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    start_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    end_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=2000)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    style: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    timing_source: Mapped[str] = mapped_column(String(32), nullable=False, default="uploaded")

    timeline: Mapped["EditorTimelineModel"] = relationship(back_populates="subtitles")


class AudioMixSettingsModel(Base):
    """Per-timeline audio mix, music ducking, and loudness protection settings."""

    __tablename__ = "audio_mix_settings"

    mix_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    timeline_id: Mapped[str] = mapped_column(
        ForeignKey("editor_timelines.timeline_id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    master_volume: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    narration_volume: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    music_volume: Mapped[float] = mapped_column(Float, nullable=False, default=0.28)
    sfx_volume: Mapped[float] = mapped_column(Float, nullable=False, default=0.85)
    ducking_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    ducking_amount_db: Mapped[float] = mapped_column(Float, nullable=False, default=-10.0)
    ducking_threshold: Mapped[float] = mapped_column(Float, nullable=False, default=0.02)
    ducking_attack_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=80)
    ducking_release_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=450)
    loudness_normalize: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    target_lufs: Mapped[float] = mapped_column(Float, nullable=False, default=-14.0)
    peak_limit_db: Mapped[float] = mapped_column(Float, nullable=False, default=-1.5)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    timeline: Mapped["EditorTimelineModel"] = relationship(back_populates="audio_mix")


class EditorVersionModel(Base):
    """Immutable timeline snapshot for undo/version restore."""

    __tablename__ = "editor_versions"

    version_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    timeline_id: Mapped[str] = mapped_column(
        ForeignKey("editor_timelines.timeline_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    change_note: Mapped[str] = mapped_column(String(255), nullable=False, default="Saved timeline state")
    snapshot_data: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )

    timeline: Mapped["EditorTimelineModel"] = relationship(back_populates="versions")

    __table_args__ = (
        UniqueConstraint("timeline_id", "version_number", name="uq_editor_timeline_version"),
    )


class RenderJobModel(Base):
    """Tracks Phase 9 video export/render jobs, progress, cancellation, and logs."""

    __tablename__ = "render_jobs"

    render_job_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    timeline_id: Mapped[str] = mapped_column(
        ForeignKey("editor_timelines.timeline_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    production_job_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    runtime_session_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    worker_task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    execution_target: Mapped[str] = mapped_column(String(24), nullable=False, default="local")
    profile_id: Mapped[str] = mapped_column(String(64), nullable=False, default="youtube_landscape_1080p")
    quality_preset: Mapped[str] = mapped_column(String(32), nullable=False, default="standard")
    subtitle_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="none")
    export_settings: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    timeline_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued", index=True)
    progress_percent: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    current_step: Mapped[str] = mapped_column(String(255), nullable=False, default="Queued")
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    output_render_asset_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    warnings: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    logs: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    attempts: Mapped[list["RenderAttemptModel"]] = relationship(
        back_populates="render_job",
        cascade="all, delete-orphan",
        order_by="RenderAttemptModel.created_at.asc()",
    )


class RenderAttemptModel(Base):
    """Per-attempt execution log for render retries without overwriting prior attempts."""

    __tablename__ = "render_attempts"

    attempt_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    render_job_id: Mapped[str] = mapped_column(
        ForeignKey("render_jobs.render_job_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued", index=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    output_render_asset_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    render_job: Mapped["RenderJobModel"] = relationship(back_populates="attempts")


class RenderAssetModel(Base):
    """Validated final exported MP4 master metadata linked to ProjectAssetModel."""

    __tablename__ = "render_assets"

    render_asset_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    asset_id: Mapped[str] = mapped_column(
        ForeignKey("project_assets.asset_id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    render_job_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    timeline_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    profile_id: Mapped[str] = mapped_column(String(64), nullable=False, default="youtube_landscape_1080p")
    quality_preset: Mapped[str] = mapped_column(String(32), nullable=False, default="standard")
    subtitle_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="none")
    aspect_ratio: Mapped[str] = mapped_column(String(16), nullable=False, default="16:9")
    width: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    height: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    fps: Mapped[float] = mapped_column(Float, nullable=False, default=24.0)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    container_format: Mapped[str] = mapped_column(String(16), nullable=False, default="mp4")
    video_codec: Mapped[str | None] = mapped_column(String(32), nullable=True)
    audio_codec: Mapped[str | None] = mapped_column(String(32), nullable=True)
    has_audio: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    upscaled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    font_fallback_used: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_latest: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    validated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    validation_diagnostics: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    phase10_handoff: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )


# ---------------------------------------------------------------------------
# Phase 10: Thumbnail Designer & YouTube Content & Publishing Tables
# ---------------------------------------------------------------------------


class ThumbnailDesignModel(Base):
    """Editable multi-layer thumbnail design record supporting variants, layers, and approval."""

    __tablename__ = "thumbnail_designs"

    thumbnail_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    render_asset_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="Concept")
    concept_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    style_id: Mapped[str] = mapped_column(String(64), nullable=False, default="documentary_dramatic")
    aspect_ratio: Mapped[str] = mapped_column(String(16), nullable=False, default="16:9")
    generation_prompt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    negative_prompt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    composition_spec: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    background_asset_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    logo_asset_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    exported_thumbnail_asset_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft", index=True)
    is_approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    variant_group_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    variant_index: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    versions: Mapped[list["ThumbnailVersionModel"]] = relationship(
        back_populates="design",
        cascade="all, delete-orphan",
        order_by="ThumbnailVersionModel.version_number.desc()",
    )


class ThumbnailVersionModel(Base):
    """Immutable version snapshot for editable thumbnail designs."""

    __tablename__ = "thumbnail_versions"

    version_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    thumbnail_id: Mapped[str] = mapped_column(
        ForeignKey("thumbnail_designs.thumbnail_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    change_note: Mapped[str] = mapped_column(String(255), nullable=False, default="Saved design")
    snapshot_data: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )

    design: Mapped["ThumbnailDesignModel"] = relationship(back_populates="versions")

    __table_args__ = (
        UniqueConstraint("thumbnail_id", "version_number", name="uq_thumbnail_design_version"),
    )


class ThumbnailAssetModel(Base):
    """Validated PNG/JPEG thumbnail assets (backgrounds, keyframes, logos, and exported masters)."""

    __tablename__ = "thumbnail_assets"

    thumbnail_asset_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    asset_id: Mapped[str] = mapped_column(
        ForeignKey("project_assets.asset_id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    thumbnail_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="export", index=True)
    image_format: Mapped[str] = mapped_column(String(16), nullable=False, default="png")
    width: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    height: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    aspect_ratio: Mapped[str] = mapped_column(String(16), nullable=False, default="16:9")
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    validated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    exceeds_recommended_2mb: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    validation_diagnostics: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )


class YouTubeMetadataModel(Base):
    """Current editable YouTube publishing metadata for a project."""

    __tablename__ = "youtube_metadata"

    metadata_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    title_suggestions: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    tags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    hashtags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    category_id: Mapped[str] = mapped_column(String(16), nullable=False, default="27")
    category_name: Mapped[str] = mapped_column(String(64), nullable=False, default="Education")
    chapters: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    pinned_comment: Mapped[str] = mapped_column(Text, nullable=False, default="")
    call_to_action: Mapped[str] = mapped_column(Text, nullable=False, default="")
    default_language: Mapped[str] = mapped_column(String(16), nullable=False, default="en")
    privacy_status: Mapped[str] = mapped_column(String(16), nullable=False, default="private")
    made_for_kids: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    selected_thumbnail_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    selected_playlist_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    timing_estimated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    disclosure: Mapped[str] = mapped_column(Text, nullable=False, default="")
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    versions: Mapped[list["YouTubeMetadataVersionModel"]] = relationship(
        back_populates="metadata_record",
        cascade="all, delete-orphan",
        order_by="YouTubeMetadataVersionModel.version_number.desc()",
    )


class YouTubeMetadataVersionModel(Base):
    """Immutable metadata version snapshot for undo/version restore."""

    __tablename__ = "youtube_metadata_versions"

    version_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    metadata_id: Mapped[str] = mapped_column(
        ForeignKey("youtube_metadata.metadata_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    change_note: Mapped[str] = mapped_column(String(255), nullable=False, default="Saved metadata")
    snapshot_data: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )

    metadata_record: Mapped["YouTubeMetadataModel"] = relationship(back_populates="versions")

    __table_args__ = (
        UniqueConstraint("metadata_id", "version_number", name="uq_youtube_metadata_version"),
    )


class YouTubeOAuthStateModel(Base):
    """CSRF state parameter tracking for Google OAuth 2.0 browser callbacks."""

    __tablename__ = "youtube_oauth_states"

    state: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    redirect_after: Mapped[str | None] = mapped_column(String(512), nullable=True)
    consumed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class YouTubeAccountConnectionModel(Base):
    """Encrypted Google YouTube OAuth 2.0 connection record (never stores plaintext tokens)."""

    __tablename__ = "youtube_account_connections"

    connection_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    channel_id: Mapped[str] = mapped_column(String(128), nullable=False, unique=True, index=True)
    channel_title: Mapped[str] = mapped_column(String(255), nullable=False)
    custom_url: Mapped[str | None] = mapped_column(String(128), nullable=True)
    thumbnail_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    subscriber_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    scopes: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="connected", index=True)
    encrypted_access_token: Mapped[str] = mapped_column(Text, nullable=False)
    encrypted_refresh_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    connected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class YouTubeUploadJobModel(Base):
    """Tracks explicit confirmation, resumable chunked upload, and thumbnail recovery per publish."""

    __tablename__ = "youtube_upload_jobs"

    upload_job_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    render_asset_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    thumbnail_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    connection_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    channel_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    playlist_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    privacy_status: Mapped[str] = mapped_column(String(16), nullable=False, default="private")
    publish_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    title_snapshot: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    metadata_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    confirmation_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    confirmed_by_user: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending_confirmation", index=True)
    progress_percent: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    uploaded_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    total_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    resumable_upload_uri: Mapped[str | None] = mapped_column(Text, nullable=True)
    youtube_video_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    youtube_video_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    thumbnail_uploaded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    playlist_added: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    warnings: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    attempt_history: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class YouTubePublishingRecordModel(Base):
    """Immutable audit log of YouTube publishing outcomes per project."""

    __tablename__ = "youtube_publishing_records"

    record_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    upload_job_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    render_asset_id: Mapped[str] = mapped_column(String(64), nullable=False)
    thumbnail_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    channel_id: Mapped[str] = mapped_column(String(128), nullable=False)
    channel_title: Mapped[str] = mapped_column(String(255), nullable=False)
    youtube_video_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    youtube_video_url: Mapped[str] = mapped_column(String(255), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    privacy_status: Mapped[str] = mapped_column(String(16), nullable=False, default="private")
    category_id: Mapped[str] = mapped_column(String(16), nullable=False, default="27")
    thumbnail_uploaded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    playlist_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="published")
    published_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )


# ---------------------------------------------------------------------------
# Phase 11 — Workflow Orchestration & Monitoring Models
# ---------------------------------------------------------------------------


class WorkflowDefinitionModel(Base):
    """Saved/reusable workflow configuration definitions and templates."""

    __tablename__ = "workflow_definitions"

    definition_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    template_key: Mapped[str] = mapped_column(String(64), nullable=False, default="custom", index=True)
    is_builtin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    max_parallel_tasks: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    stop_on_failure: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    auto_checkpoint_between_stages: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    definition_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    versions: Mapped[list["WorkflowDefinitionVersionModel"]] = relationship(
        back_populates="definition",
        cascade="all, delete-orphan",
        order_by="WorkflowDefinitionVersionModel.version_number.desc()",
    )


class WorkflowDefinitionVersionModel(Base):
    """Immutable version snapshot of a custom workflow definition."""

    __tablename__ = "workflow_definition_versions"

    version_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    definition_id: Mapped[str] = mapped_column(
        ForeignKey("workflow_definitions.definition_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    change_note: Mapped[str] = mapped_column(String(255), nullable=False, default="Saved workflow definition")
    definition_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )

    definition: Mapped["WorkflowDefinitionModel"] = relationship(back_populates="versions")

    __table_args__ = (
        UniqueConstraint("definition_id", "version_number", name="uq_workflow_definition_version"),
    )


class WorkflowExecutionModel(Base):
    """Persistent orchestrated workflow execution run."""

    __tablename__ = "workflow_executions"

    workflow_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    definition_id: Mapped[str | None] = mapped_column(
        ForeignKey("workflow_definitions.definition_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    template_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="DRAFT", index=True)
    progress_percent: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    progress_source: Mapped[str] = mapped_column(String(24), nullable=False, default="stage_based")
    current_stage_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    max_parallel_tasks: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    stop_on_failure: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    auto_checkpoint_between_stages: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    pause_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    runtime_session_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    definition_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    execution_plan_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    resource_snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    error_category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    stages: Mapped[list["WorkflowStageExecutionModel"]] = relationship(
        back_populates="workflow",
        cascade="all, delete-orphan",
        order_by="WorkflowStageExecutionModel.stage_order.asc()",
    )
    dependencies: Mapped[list["WorkflowDependencyModel"]] = relationship(
        back_populates="workflow",
        cascade="all, delete-orphan",
    )
    approvals: Mapped[list["WorkflowApprovalModel"]] = relationship(
        back_populates="workflow",
        cascade="all, delete-orphan",
        order_by="WorkflowApprovalModel.requested_at.desc()",
    )
    events: Mapped[list["WorkflowEventModel"]] = relationship(
        back_populates="workflow",
        cascade="all, delete-orphan",
        order_by="WorkflowEventModel.created_at.desc()",
    )
    attempts: Mapped[list["WorkflowAttemptModel"]] = relationship(
        back_populates="workflow",
        cascade="all, delete-orphan",
        order_by="WorkflowAttemptModel.started_at.desc()",
    )
    checkpoint_refs: Mapped[list["WorkflowCheckpointReferenceModel"]] = relationship(
        back_populates="workflow",
        cascade="all, delete-orphan",
        order_by="WorkflowCheckpointReferenceModel.created_at.desc()",
    )

    __table_args__ = (
        Index("ix_workflow_executions_project_created", "project_id", "created_at"),
    )


class WorkflowStageExecutionModel(Base):
    """Per-stage execution state, retry budget, config, and output within a workflow run."""

    __tablename__ = "workflow_stage_executions"

    stage_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workflow_id: Mapped[str] = mapped_column(
        ForeignKey("workflow_executions.workflow_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    stage_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    agent_id: Mapped[str] = mapped_column(String(64), nullable=False)
    stage_order: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    batch_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING", index=True)
    optional: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    requires_gpu: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    estimated_vram_mb: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    approval_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    progress_percent: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    progress_source: Mapped[str] = mapped_column(String(24), nullable=False, default="stage_based")
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_retries: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    retry_policy_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    stage_config_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    output_summary_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    artifact_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    linked_job_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    runtime_session_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    workflow: Mapped["WorkflowExecutionModel"] = relationship(back_populates="stages")

    __table_args__ = (
        UniqueConstraint("workflow_id", "stage_type", name="uq_workflow_stage_type"),
    )


class WorkflowDependencyModel(Base):
    """Normalized DAG edge connecting downstream stage to upstream dependency."""

    __tablename__ = "workflow_dependencies"

    edge_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workflow_id: Mapped[str] = mapped_column(
        ForeignKey("workflow_executions.workflow_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    stage_type: Mapped[str] = mapped_column(String(40), nullable=False)
    depends_on_stage_type: Mapped[str] = mapped_column(String(40), nullable=False)

    workflow: Mapped["WorkflowExecutionModel"] = relationship(back_populates="dependencies")

    __table_args__ = (
        UniqueConstraint(
            "workflow_id",
            "stage_type",
            "depends_on_stage_type",
            name="uq_workflow_dependency_edge",
        ),
    )


class WorkflowApprovalModel(Base):
    """Explicit human approval gate record for a workflow stage."""

    __tablename__ = "workflow_approvals"

    approval_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workflow_id: Mapped[str] = mapped_column(
        ForeignKey("workflow_executions.workflow_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    stage_id: Mapped[str] = mapped_column(
        ForeignKey("workflow_stage_executions.stage_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    stage_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending", index=True)
    prompt_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    artifact_snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    decision_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    workflow: Mapped["WorkflowExecutionModel"] = relationship(back_populates="approvals")


class WorkflowEventModel(Base):
    """Structured audit/monitoring timeline event for workflow execution."""

    __tablename__ = "workflow_events"

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workflow_id: Mapped[str] = mapped_column(
        ForeignKey("workflow_executions.workflow_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    stage_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    stage_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="info")
    message: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )

    workflow: Mapped["WorkflowExecutionModel"] = relationship(back_populates="events")

    __table_args__ = (
        Index("ix_workflow_events_workflow_created", "workflow_id", "created_at"),
    )


class WorkflowAttemptModel(Base):
    """Per-attempt execution log preserving retry provenance and failure classification."""

    __tablename__ = "workflow_attempts"

    attempt_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workflow_id: Mapped[str] = mapped_column(
        ForeignKey("workflow_executions.workflow_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    stage_id: Mapped[str] = mapped_column(
        ForeignKey("workflow_stage_executions.stage_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    stage_type: Mapped[str] = mapped_column(String(40), nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="running")
    execution_target: Mapped[str] = mapped_column(String(24), nullable=False, default="local")
    runtime_session_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    gpu_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    failure_category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    workflow: Mapped["WorkflowExecutionModel"] = relationship(back_populates="attempts")


class WorkflowCheckpointReferenceModel(Base):
    """Links workflow execution stages cleanly to Phase 5 CheckpointModel snapshots."""

    __tablename__ = "workflow_checkpoint_references"

    ref_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workflow_id: Mapped[str] = mapped_column(
        ForeignKey("workflow_executions.workflow_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    checkpoint_id: Mapped[str] = mapped_column(
        ForeignKey("checkpoints.checkpoint_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    stage_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    stage_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    workflow_state: Mapped[str] = mapped_column(String(32), nullable=False)
    snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )

    workflow: Mapped["WorkflowExecutionModel"] = relationship(back_populates="checkpoint_refs")




