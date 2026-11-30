"""Explicit human approval gate management (never auto-approves or infers approval)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agents.workflow_orchestrator.schemas import ApprovalDecisionType, StageSpec, StageType


@dataclass(frozen=True)
class ApprovalResolution:
    decision: ApprovalDecisionType
    next_stage_action: str  # "complete_stage" | "fail_stage" | "rerun_stage" | "trigger_confirmed_publish"
    message: str


class ApprovalManager:
    """Evaluates approval requirements and translates explicit human decisions into state actions."""

    def requires_approval(self, stage: StageSpec, *, is_auto_publish_stage: bool = False) -> bool:
        if stage.stage_type == StageType.YOUTUBE_PUBLISH or is_auto_publish_stage:
            return True
        return bool(stage.approval_required)

    def build_approval_prompt(
        self,
        stage: StageSpec,
        output_summary: dict[str, Any] | None = None,
    ) -> str:
        summary = output_summary or {}
        if stage.stage_type == StageType.YOUTUBE_PUBLISH:
            title = summary.get("title") or "Rendered documentary video"
            return (
                f"Explicit confirmation required before uploading '{title}' to YouTube. "
                "Automatic publishing is disabled."
            )
        if stage.stage_type == StageType.SCRIPT:
            words = summary.get("total_word_count")
            suffix = f" ({words} words)" if words else ""
            return f"Review and approve the generated documentary script{suffix} before continuing."
        if stage.stage_type == StageType.EDITOR:
            return "Review the rendered documentary video asset and approve to continue."
        if stage.stage_type == StageType.THUMBNAIL:
            return "Review the exported YouTube thumbnail candidate and approve to continue."
        return f"Review and approve output from '{stage.display_name}' before downstream stages start."

    def apply_decision(
        self,
        *,
        stage_type: StageType,
        decision: ApprovalDecisionType,
        notes: str = "",
    ) -> ApprovalResolution:
        note_suffix = f" Note: {notes.strip()}" if notes and notes.strip() else ""
        if decision == ApprovalDecisionType.APPROVE:
            if stage_type == StageType.YOUTUBE_PUBLISH:
                return ApprovalResolution(
                    decision=decision,
                    next_stage_action="trigger_confirmed_publish",
                    message=f"YouTube publish explicitly confirmed by user.{note_suffix}",
                )
            return ApprovalResolution(
                decision=decision,
                next_stage_action="complete_stage",
                message=f"Stage '{stage_type.value}' explicitly approved.{note_suffix}",
            )
        if decision == ApprovalDecisionType.REVISION:
            return ApprovalResolution(
                decision=decision,
                next_stage_action="rerun_stage",
                message=f"Revision requested for '{stage_type.value}'; stage queued for regeneration.{note_suffix}",
            )
        return ApprovalResolution(
            decision=ApprovalDecisionType.REJECT,
            next_stage_action="fail_stage",
            message=f"Approval rejected by user for '{stage_type.value}'.{note_suffix}",
        )
