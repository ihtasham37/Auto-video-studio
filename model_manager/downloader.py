"""Resumable Hugging Face model download manager with duplicate locks and cancellation."""

from __future__ import annotations

import os
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Callable

from model_manager.cache import ModelCacheManager
from model_manager.schemas import (
    CacheEntryInfo,
    DownloadProgress,
    ModelDefinition,
    ModelOperationStatus,
    validate_huggingface_repo_id,
)

FetcherFn = Callable[
    [str, Path, str, str | None, threading.Event, Callable[[int, int | None, str | None], None]],
    None,
]


class DownloadCancelledError(RuntimeError):
    """Raised when an active model download is cancelled by the user or worker shutdown."""


class DuplicateDownloadError(RuntimeError):
    """Raised when a download for the same model_id is already running."""


class InsufficientDiskSpaceError(RuntimeError):
    """Raised when free disk space is below the model's disk footprint plus safety margin."""


def _default_hf_fetcher(
    repo_id: str,
    target_dir: Path,
    revision: str,
    hf_token: str | None,
    cancel_event: threading.Event,
    on_progress: Callable[[int, int | None, str | None], None],
) -> None:
    """Download a Hugging Face repository via huggingface_hub without shell execution."""
    validate_huggingface_repo_id(repo_id)
    if cancel_event.is_set():
        raise DownloadCancelledError("Download cancelled before starting.")

    try:
        from huggingface_hub import HfApi, hf_hub_download  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "huggingface_hub is required on the active worker to download Hugging Face weights. "
            "Install it via `pip install huggingface_hub`."
        ) from exc

    api = HfApi(token=hf_token or None)
    info = api.model_info(repo_id=repo_id, revision=revision, files_metadata=True)
    siblings = list(getattr(info, "siblings", None) or [])
    if not siblings:
        raise RuntimeError(f"No downloadable files found in Hugging Face repository '{repo_id}'.")

    total_bytes = sum(int(getattr(item, "size", 0) or 0) for item in siblings) or None
    downloaded_bytes = 0

    for item in siblings:
        if cancel_event.is_set():
            raise DownloadCancelledError("Download cancelled by operator.")
        filename = str(getattr(item, "rfilename", "") or "").strip()
        if not filename or ".." in filename.split("/") or filename.startswith("/"):
            continue
        file_size = int(getattr(item, "size", 0) or 0)
        local_cached = Path(
            hf_hub_download(
                repo_id=repo_id,
                filename=filename,
                revision=revision,
                token=hf_token or None,
                local_dir=str(target_dir),
                resume_download=True,
            )
        )
        if not local_cached.exists():
            raise RuntimeError(f"Downloaded file '{filename}' is missing on disk.")
        downloaded_bytes += file_size or local_cached.stat().st_size
        on_progress(downloaded_bytes, total_bytes, filename)


class ModelDownloadManager:
    """Coordinates safe, resumable, duplicate-free model weight downloads."""

    def __init__(
        self,
        cache_manager: ModelCacheManager,
        *,
        fetcher: FetcherFn | None = None,
        disk_safety_margin_mb: int = 512,
    ) -> None:
        self._cache = cache_manager
        self._fetcher = fetcher or _default_hf_fetcher
        self._safety_margin_bytes = max(0, disk_safety_margin_mb) * 1024 * 1024
        self._guard = threading.RLock()
        self._active_models: dict[str, str] = {}
        self._cancel_events: dict[str, threading.Event] = {}

    def is_downloading(self, model_id: str) -> bool:
        with self._guard:
            return model_id in self._active_models

    def cancel_download(self, operation_id: str) -> bool:
        with self._guard:
            event = self._cancel_events.get(operation_id)
            if event is None:
                return False
            event.set()
            return True

    def download_model(
        self,
        model: ModelDefinition,
        *,
        operation_id: str,
        version: str | None = None,
        hf_token: str | None = None,
        progress_callback: Callable[[DownloadProgress], None] | None = None,
    ) -> CacheEntryInfo:
        validate_huggingface_repo_id(model.huggingface_repo)
        target_revision = (version or model.version or "main").strip()

        with self._guard:
            if model.model_id in self._active_models:
                raise DuplicateDownloadError(
                    f"Download for '{model.model_id}' is already active (operation {self._active_models[model.model_id]})."
                )
            cancel_event = threading.Event()
            self._active_models[model.model_id] = operation_id
            self._cancel_events[operation_id] = cancel_event

        target_dir = self._cache.model_directory(model.model_id, model.category)
        target_dir.mkdir(parents=True, exist_ok=True)
        resolved_token = hf_token if hf_token is not None else os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")

        try:
            # Verify sufficient free disk space prior to downloading
            usage = shutil.disk_usage(self._cache.cache_dir)
            required_bytes = int(model.disk_size_gb * (1024**3)) + self._safety_margin_bytes
            if model.disk_size_gb > 0 and usage.free < required_bytes:
                avail_gb = usage.free / (1024**3)
                raise InsufficientDiskSpaceError(
                    f"Insufficient disk space for {model.display_name}: {avail_gb:.2f} GB free, "
                    f"requires ~{model.disk_size_gb:.2f} GB plus safety margin."
                )

            started = time.monotonic()
            last_report = 0.0

            def _handle_progress(done: int, total: int | None, current_file: str | None) -> None:
                nonlocal last_report
                now = time.monotonic()
                if progress_callback is None:
                    return
                if total and done < total and (now - last_report) < 0.05:
                    return
                last_report = now
                elapsed = max(0.001, now - started)
                speed_mbps = round((done / (1024 * 1024)) / elapsed, 2)
                pct = round(min(99.0, (done / total) * 100.0), 2) if total and total > 0 else 0.0
                progress_callback(
                    DownloadProgress(
                        model_id=model.model_id,
                        operation_id=operation_id,
                        status=ModelOperationStatus.RUNNING,
                        progress_percent=pct,
                        downloaded_bytes=done,
                        total_bytes=total,
                        speed_mbps=speed_mbps,
                        current_file=current_file,
                        message=f"Downloading {current_file or model.huggingface_repo}",
                    )
                )

            self._fetcher(
                model.huggingface_repo,
                target_dir,
                target_revision,
                resolved_token,
                cancel_event,
                _handle_progress,
            )

            if cancel_event.is_set():
                raise DownloadCancelledError("Download cancelled.")

            entry = self._cache.register_cached_model(model, version=target_revision)
            if not entry.is_complete:
                raise RuntimeError(entry.error_message or "Downloaded cache verification failed.")

            if progress_callback is not None:
                progress_callback(
                    DownloadProgress(
                        model_id=model.model_id,
                        operation_id=operation_id,
                        status=ModelOperationStatus.COMPLETED,
                        progress_percent=100.0,
                        downloaded_bytes=entry.size_bytes,
                        total_bytes=entry.size_bytes,
                        speed_mbps=None,
                        current_file=None,
                        message=f"Verified cache ({entry.file_count} files).",
                    )
                )
            return entry
        finally:
            # Never retain token reference in local scope; clean lock registration
            resolved_token = None
            with self._guard:
                self._active_models.pop(model.model_id, None)
                self._cancel_events.pop(operation_id, None)
