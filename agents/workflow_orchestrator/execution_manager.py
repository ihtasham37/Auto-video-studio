"""Resource-aware scheduling and honest workflow progress calculation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agents.workflow_orchestrator.schemas import (
    ProgressSource,
    ResourceAllocationDecision,
    StageSpec,
    StageState,
)


@dataclass(frozen=True)
class WorkflowProgressSummary:
    progress_percent: float
    progress_source: ProgressSource
    completed_stages: int
    total_stages: int
    running_stages: int
    waiting_approval_stages: int
    failed_stages: int
    skipped_stages: int


class ExecutionManager:
    """Computes resource-aware dispatch allocations and truthful progress metrics."""

    def compute_workflow_progress(
        self,
        stage_records: list[dict[str, Any]],
    ) -> WorkflowProgressSummary:
        if not stage_records:
            return WorkflowProgressSummary(
                progress_percent=0.0,
                progress_source=ProgressSource.INDETERMINATE,
                completed_stages=0,
                total_stages=0,
                running_stages=0,
                waiting_approval_stages=0,
                failed_stages=0,
                skipped_stages=0,
            )

        total = len(stage_records)
        completed = 0
        running = 0
        waiting = 0
        failed = 0
        skipped = 0
        accumulated = 0.0
        saw_indeterminate = False
        saw_stage_based = False
        all_real = True

        for rec in stage_records:
            state = StageState(str(rec.get("status") or StageState.PENDING.value))
            pct = float(rec.get("progress_percent") or 0.0)
            src = str(rec.get("progress_source") or ProgressSource.STAGE_BASED.value)

            if state == StageState.COMPLETED:
                completed += 1
                accumulated += 100.0
            elif state == StageState.SKIPPED:
                skipped += 1
                accumulated += 100.0
            elif state == StageState.FAILED:
                failed += 1
                accumulated += max(0.0, min(99.0, pct))
            elif state == StageState.WAITING_FOR_APPROVAL:
                waiting += 1
                accumulated += max(0.0, min(95.0, pct if pct > 0 else 90.0))
                saw_stage_based = True
                all_real = False
            elif state in {StageState.RUNNING, StageState.RETRYING}:
                running += 1
                if src == ProgressSource.INDETERMINATE.value:
                    saw_indeterminate = True
                    all_real = False
                elif src == ProgressSource.STAGE_BASED.value:
                    saw_stage_based = True
                    all_real = False
                    accumulated += max(0.0, min(99.0, pct))
                else:
                    accumulated += max(0.0, min(100.0, pct))
            elif state in {StageState.PENDING, StageState.READY, StageState.QUEUED, StageState.BLOCKED}:
                all_real = False

        overall = round(min(100.0, max(0.0, accumulated / total)), 1)
        if completed + skipped == total:
            source = ProgressSource.REAL
        elif saw_indeterminate:
            source = ProgressSource.INDETERMINATE
        elif all_real:
            source = ProgressSource.REAL
        elif saw_stage_based:
            source = ProgressSource.STAGE_BASED
        else:
            source = ProgressSource.STAGE_BASED

        return WorkflowProgressSummary(
            progress_percent=overall,
            progress_source=source,
            completed_stages=completed,
            total_stages=total,
            running_stages=running,
            waiting_approval_stages=waiting,
            failed_stages=failed,
            skipped_stages=skipped,
        )

    def evaluate_resource_allocation(
        self,
        stage: StageSpec,
        *,
        runtime_connected: bool,
        runtime_session_id: str | None,
        gpu_devices: list[dict[str, Any]],
        active_gpu_stage_count: int = 0,
        reserved_vram_mb: int = 0,
        cached_model_ids: set[str] | None = None,
    ) -> ResourceAllocationDecision:
        """Schedule strictly using real per-GPU VRAM (never pools VRAM across distinct GPUs)."""
        requested_model_id = str((stage.config or {}).get("model_id") or "")
        model_cached = bool(requested_model_id and cached_model_ids and requested_model_id in cached_model_ids)

        if not stage.requires_gpu:
            target = "worker" if runtime_connected and runtime_session_id else "local"
            return ResourceAllocationDecision(
                allowed=True,
                execution_target=target,
                reason="CPU/FFmpeg stage scheduled without GPU exclusivity.",
                runtime_session_id=runtime_session_id if target == "worker" else None,
                assigned_gpu_index=None,
                max_concurrent_gpu_stages=2,
                free_vram_mb=None,
                model_cached=model_cached,
            )

        # Find best single GPU satisfying stage.estimated_vram_mb without cross-GPU pooling
        required_vram = max(0, int(stage.estimated_vram_mb))
        sorted_gpus = sorted(
            gpu_devices,
            key=lambda g: int(g.get("free_vram_mb") or g.get("available_vram_mb") or g.get("total_vram_mb") or 0),
            reverse=True,
        )

        chosen_gpu: int | None = None
        chosen_free: int | None = None
        for dev in sorted_gpus:
            idx = int(dev.get("gpu_index", 0))
            free_mb = int(
                dev.get("free_vram_mb")
                if dev.get("free_vram_mb") is not None
                else max(0, int(dev.get("total_vram_mb") or 0) - int(dev.get("used_vram_mb") or 0))
            )
            effective_free = max(0, free_mb - int(reserved_vram_mb if idx == 0 else 0))
            if required_vram == 0 or effective_free >= required_vram:
                chosen_gpu = idx
                chosen_free = effective_free
                break

        if not sorted_gpus:
            # No live hardware GPU detected — check whether CPU fallback / remote worker applies
            if runtime_connected and runtime_session_id:
                return ResourceAllocationDecision(
                    allowed=True,
                    execution_target="worker",
                    reason="Remote GPU worker session connected; dispatching GPU stage sequentially.",
                    runtime_session_id=runtime_session_id,
                    assigned_gpu_index=None,
                    max_concurrent_gpu_stages=1,
                    free_vram_mb=None,
                    model_cached=model_cached,
                )
            # Allow local/CPU-safe execution for script/voice/visual adapters if configured cleanly
            return ResourceAllocationDecision(
                allowed=True,
                execution_target="local",
                reason="No dedicated GPU telemetry reported; serializing execution to avoid contention.",
                runtime_session_id=None,
                assigned_gpu_index=None,
                max_concurrent_gpu_stages=1,
                free_vram_mb=None,
                model_cached=model_cached,
            )

        if chosen_gpu is None:
            top_free = int(
                sorted_gpus[0].get("free_vram_mb")
                or sorted_gpus[0].get("total_vram_mb")
                or 0
            )
            # If there is already a GPU stage running, wait for it instead of overloading single GPU
            if active_gpu_stage_count > 0:
                return ResourceAllocationDecision(
                    allowed=False,
                    execution_target="worker" if runtime_connected else "local",
                    reason=(
                        f"Waiting for active GPU stage to finish: highest single-GPU free VRAM is {top_free} MB, "
                        f"stage requires ~{required_vram} MB."
                    ),
                    runtime_session_id=runtime_session_id if runtime_connected else None,
                    assigned_gpu_index=None,
                    max_concurrent_gpu_stages=1,
                    free_vram_mb=top_free,
                    model_cached=model_cached,
                )
            # Single GPU exists with lower free VRAM than preferred estimate -> allow sequential with fallback awareness
            return ResourceAllocationDecision(
                allowed=True,
                execution_target="worker" if runtime_connected else "local",
                reason=(
                    f"Single-GPU VRAM ({top_free} MB free) below preferred {required_vram} MB; "
                    "restricting concurrency to 1 and relying on Phase 6 fallback manager."
                ),
                runtime_session_id=runtime_session_id if runtime_connected else None,
                assigned_gpu_index=int(sorted_gpus[0].get("gpu_index", 0)),
                max_concurrent_gpu_stages=1,
                free_vram_mb=top_free,
                model_cached=model_cached,
            )

        # Count how many independent GPUs can fit concurrent stages safely
        multi_gpu_capacity = sum(
            1
            for dev in sorted_gpus
            if int(dev.get("free_vram_mb") or dev.get("total_vram_mb") or 0) >= max(required_vram, 2048)
        )
        return ResourceAllocationDecision(
            allowed=True,
            execution_target="worker" if runtime_connected and runtime_session_id else "local",
            reason=f"Assigned GPU #{chosen_gpu} ({chosen_free} MB free VRAM).",
            runtime_session_id=runtime_session_id if runtime_connected else None,
            assigned_gpu_index=chosen_gpu,
            max_concurrent_gpu_stages=max(1, multi_gpu_capacity),
            free_vram_mb=chosen_free,
            model_cached=model_cached,
        )
