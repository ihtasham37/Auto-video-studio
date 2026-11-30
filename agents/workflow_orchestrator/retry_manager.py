"""Failure classification, backoff scheduling, and duplicate-upload-safe retry logic."""

from __future__ import annotations

from dataclasses import dataclass

from agents.workflow_orchestrator.schemas import FailureCategory, RetryPolicy, StageType


@dataclass(frozen=True)
class RetryDecision:
    should_retry: bool
    category: FailureCategory
    backoff_seconds: float
    reason: str


class RetryManager:
    """Classifies runtime/agent failures and governs bounded retries with backoff."""

    NON_RETRYABLE_CATEGORIES: frozenset[FailureCategory] = frozenset(
        {
            FailureCategory.MISSING_DEPENDENCY,
            FailureCategory.VALIDATION_ERROR,
            FailureCategory.YOUTUBE_AUTH_ERROR,
            FailureCategory.USER_REJECTED_APPROVAL,
        }
    )

    def classify_failure(
        self,
        *,
        error_code: str | None = None,
        error_message: str | None = None,
        exception: Exception | None = None,
    ) -> FailureCategory:
        code = (error_code or "").upper()
        msg = ((error_message or "") + " " + (str(exception) if exception else "")).lower()

        if "USER_REJECTED" in code or "rejected approval" in msg:
            return FailureCategory.USER_REJECTED_APPROVAL
        if "YOUTUBE_OAUTH" in code or "oauth" in msg or "token revoked" in msg or "401" in msg:
            return FailureCategory.YOUTUBE_AUTH_ERROR
        if "QUOTA" in code or "quotaexceeded" in msg or "rate limit" in msg or "403 quota" in msg:
            return FailureCategory.YOUTUBE_QUOTA_ERROR
        if "OOM" in code or "out of memory" in msg or "cuda error: out of memory" in msg or "vram" in msg:
            return FailureCategory.GPU_OOM
        if "RUNTIME_DISCONNECT" in code or "disconnected" in msg or "session lost" in msg:
            return FailureCategory.RUNTIME_DISCONNECT
        if "MODEL_" in code or "model load" in msg or "weights" in msg or "not downloaded" in msg:
            return FailureCategory.MODEL_LOAD_FAILURE
        if "FFMPEG" in code or "render" in code or "codec" in msg or "ffprobe" in msg:
            return FailureCategory.FFMPEG_RENDER_ERROR
        if "STORAGE" in code or "checksum" in msg or "disk" in msg or "no space" in msg or "file not found" in msg:
            return FailureCategory.STORAGE_ERROR
        if "DEPENDENCY" in code or "missing prerequisite" in msg or "no approved script" in msg:
            return FailureCategory.MISSING_DEPENDENCY
        if "VALIDATION" in code or "EMPTY_" in code or "INVALID_" in code or "invalid" in msg:
            return FailureCategory.VALIDATION_ERROR
        if "NETWORK" in code or "TIMEOUT" in code or "timed out" in msg or "connection reset" in msg or "503" in msg:
            return FailureCategory.TRANSIENT_NETWORK_ERROR
        return FailureCategory.UNKNOWN_ERROR

    def is_retryable(self, policy: RetryPolicy, category: FailureCategory) -> bool:
        if category in self.NON_RETRYABLE_CATEGORIES:
            return False
        return category.value in policy.retryable_categories

    def calculate_backoff_seconds(self, policy: RetryPolicy, retry_index: int) -> float:
        # retry_index starts at 1 for the first retry
        exponent = max(0, retry_index - 1)
        delay = policy.initial_backoff_seconds * (policy.backoff_multiplier ** exponent)
        return min(policy.max_backoff_seconds, max(0.0, round(delay, 2)))

    def evaluate_retry(
        self,
        *,
        stage_type: StageType,
        policy: RetryPolicy,
        current_retry_count: int,
        error_code: str | None = None,
        error_message: str | None = None,
        exception: Exception | None = None,
        existing_youtube_video_id: str | None = None,
    ) -> RetryDecision:
        category = self.classify_failure(
            error_code=error_code,
            error_message=error_message,
            exception=exception,
        )

        # Idempotency guard against duplicate YouTube uploads
        if stage_type == StageType.YOUTUBE_PUBLISH and existing_youtube_video_id:
            return RetryDecision(
                should_retry=False,
                category=category,
                backoff_seconds=0.0,
                reason=(
                    f"YouTube upload already created video ID '{existing_youtube_video_id}'; "
                    "automatic video re-upload blocked to prevent duplicate uploads."
                ),
            )

        if not self.is_retryable(policy, category):
            return RetryDecision(
                should_retry=False,
                category=category,
                backoff_seconds=0.0,
                reason=f"Failure category '{category.value}' is non-retryable without user intervention.",
            )

        if current_retry_count >= policy.max_retries:
            return RetryDecision(
                should_retry=False,
                category=category,
                backoff_seconds=0.0,
                reason=f"Retry budget exhausted ({current_retry_count}/{policy.max_retries}).",
            )

        next_retry_number = current_retry_count + 1
        delay = self.calculate_backoff_seconds(policy, next_retry_number)
        return RetryDecision(
            should_retry=True,
            category=category,
            backoff_seconds=delay,
            reason=f"Scheduled retry {next_retry_number}/{policy.max_retries} in {delay}s ({category.value}).",
        )
