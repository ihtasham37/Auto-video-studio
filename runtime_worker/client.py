"""Outbound HTTP client with retries and backoff for remote GPU workers."""

from __future__ import annotations

import json
import ssl
import time
import urllib.error
import urllib.request
from typing import Any

from runtime_worker.config import WorkerConfig


class WorkerClientError(RuntimeError):
    """Structured error raised when backend API communication fails."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        error_code: str = "REQUEST_FAILED",
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.error_code = error_code
        self.retryable = retryable


class WorkerHttpClient:
    """Minimal dependency-resilient JSON HTTP client for Colab/Kaggle workers."""

    def __init__(self, config: WorkerConfig) -> None:
        self._config = config
        try:
            import requests  # type: ignore

            self._requests = requests
            self._session = requests.Session()
        except ImportError:
            self._requests = None
            self._session = None

    def get_json(
        self,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        retry: bool = True,
    ) -> dict[str, Any]:
        return self._request_json("GET", path, payload=None, headers=headers, retry=retry)

    def post_json(
        self,
        path: str,
        payload: dict[str, Any],
        *,
        headers: dict[str, str] | None = None,
        retry: bool = True,
    ) -> dict[str, Any]:
        return self._request_json("POST", path, payload=payload, headers=headers, retry=retry)

    def post_multipart_file(
        self,
        path: str,
        *,
        file_path: str,
        field_name: str = "file",
        form_fields: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
        filename: str | None = None,
        content_type: str = "application/octet-stream",
    ) -> dict[str, Any]:
        """Upload a local file via multipart/form-data using requests or stdlib urllib."""
        import mimetypes
        import os
        import uuid
        from pathlib import Path

        target = Path(file_path)
        if not target.exists() or not target.is_file():
            raise WorkerClientError(
                f"Upload file '{file_path}' does not exist.",
                error_code="FILE_NOT_FOUND",
                retryable=False,
            )
        resolved_name = filename or target.name
        guessed, _ = mimetypes.guess_type(resolved_name)
        mime = guessed or content_type
        url = f"{self._config.backend_url}{path}"
        upload_timeout = max(self._config.request_timeout_seconds, 60.0)

        if self._session is not None and self._requests is not None:
            try:
                with target.open("rb") as handle:
                    response = self._session.post(
                        url,
                        data=form_fields or {},
                        files={field_name: (resolved_name, handle, mime)},
                        headers={"Accept": "application/json", **(headers or {})},
                        timeout=upload_timeout,
                        verify=self._config.verify_ssl,
                        allow_redirects=False,
                    )
                return self._decode_response(response.status_code, response.text)
            except self._requests.RequestException as exc:
                raise WorkerClientError(
                    f"Multipart upload error: {exc}",
                    error_code="UPLOAD_FAILED",
                    retryable=False,
                ) from exc

        boundary = f"----DocuStudioBoundary{uuid.uuid4().hex}"
        chunks: list[bytes] = []
        for k, v in (form_fields or {}).items():
            chunks.append(
                (
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="{k}"\r\n\r\n'
                    f"{v}\r\n"
                ).encode("utf-8")
            )
        chunks.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{field_name}"; filename="{resolved_name}"\r\n'
                f"Content-Type: {mime}\r\n\r\n"
            ).encode("utf-8")
        )
        chunks.append(target.read_bytes())
        chunks.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
        body = b"".join(chunks)

        req_headers = {
            "Accept": "application/json",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Content-Length": str(len(body)),
            **(headers or {}),
        }
        req = urllib.request.Request(url, data=body, headers=req_headers, method="POST")
        context = None
        if url.startswith("https://") and not self._config.verify_ssl:
            context = ssl._create_unverified_context()
        try:
            with urllib.request.urlopen(req, timeout=upload_timeout, context=context) as resp:
                raw_text = resp.read().decode("utf-8", errors="replace")
                return self._decode_response(resp.status, raw_text)
        except urllib.error.HTTPError as exc:
            raw_text = exc.read().decode("utf-8", errors="replace")
            return self._decode_response(exc.code, raw_text)
        except urllib.error.URLError as exc:
            raise WorkerClientError(
                f"Multipart upload network error: {exc.reason}",
                error_code="UPLOAD_FAILED",
                retryable=False,
            ) from exc

    def download_to_file(
        self,
        path: str,
        dest_path: str,
        *,
        headers: dict[str, str] | None = None,
    ) -> int:
        """Download a binary asset stream from the backend to a local file."""
        from pathlib import Path

        url = f"{self._config.backend_url}{path}"
        out = Path(dest_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        dl_timeout = max(self._config.request_timeout_seconds, 60.0)

        if self._session is not None and self._requests is not None:
            try:
                with self._session.get(
                    url,
                    headers=headers or {},
                    stream=True,
                    timeout=dl_timeout,
                    verify=self._config.verify_ssl,
                    allow_redirects=False,
                ) as resp:
                    if resp.status_code >= 400:
                        self._decode_response(resp.status_code, resp.text)
                    total = 0
                    with out.open("wb") as handle:
                        for chunk in resp.iter_content(chunk_size=65536):
                            if chunk:
                                handle.write(chunk)
                                total += len(chunk)
                    return total
            except self._requests.RequestException as exc:
                raise WorkerClientError(
                    f"Download failed: {exc}",
                    error_code="DOWNLOAD_FAILED",
                    retryable=False,
                ) from exc

        req = urllib.request.Request(url, headers=headers or {}, method="GET")
        context = None
        if url.startswith("https://") and not self._config.verify_ssl:
            context = ssl._create_unverified_context()
        try:
            with urllib.request.urlopen(req, timeout=dl_timeout, context=context) as resp:
                data = resp.read()
                out.write_bytes(data)
                return len(data)
        except urllib.error.HTTPError as exc:
            raw_text = exc.read().decode("utf-8", errors="replace")
            self._decode_response(exc.code, raw_text)
            return 0
        except urllib.error.URLError as exc:
            raise WorkerClientError(
                f"Download failed: {exc.reason}",
                error_code="DOWNLOAD_FAILED",
                retryable=False,
            ) from exc

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        payload: dict[str, Any] | None,
        headers: dict[str, str] | None,
        retry: bool,
    ) -> dict[str, Any]:
        url = f"{self._config.backend_url}{path}"
        merged_headers = {
            "Accept": "application/json",
            **({"Content-Type": "application/json"} if payload is not None else {}),
            **(headers or {}),
        }
        attempts = self._config.max_retries + 1 if retry else 1
        last_error: WorkerClientError | None = None

        for attempt in range(attempts):
            try:
                if self._session is not None:
                    return self._request_with_requests(method, url, payload, merged_headers)
                return self._request_with_urllib(method, url, payload, merged_headers)
            except WorkerClientError as exc:
                last_error = exc
                if not exc.retryable or attempt >= attempts - 1:
                    raise
                delay = self._config.backoff_base_seconds * (2**attempt)
                time.sleep(min(delay, 15.0))

        assert last_error is not None
        raise last_error

    def _request_with_requests(
        self,
        method: str,
        url: str,
        payload: dict[str, Any] | None,
        headers: dict[str, str],
    ) -> dict[str, Any]:
        assert self._requests is not None and self._session is not None
        try:
            response = self._session.request(
                method,
                url,
                json=payload,
                headers=headers,
                timeout=self._config.request_timeout_seconds,
                verify=self._config.verify_ssl,
                allow_redirects=False,
            )
        except self._requests.Timeout as exc:
            raise WorkerClientError(
                f"Request to {url} timed out after {self._config.request_timeout_seconds}s.",
                error_code="TIMEOUT",
                retryable=True,
            ) from exc
        except self._requests.RequestException as exc:
            raise WorkerClientError(
                f"Network error contacting backend: {exc}",
                error_code="NETWORK_ERROR",
                retryable=True,
            ) from exc

        return self._decode_response(response.status_code, response.text)

    def _request_with_urllib(
        self,
        method: str,
        url: str,
        payload: dict[str, Any] | None,
        headers: dict[str, str],
    ) -> dict[str, Any]:
        encoded = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(url, data=encoded, headers=headers, method=method)
        context = None
        if url.startswith("https://") and not self._config.verify_ssl:
            context = ssl._create_unverified_context()

        try:
            with urllib.request.urlopen(
                req,
                timeout=self._config.request_timeout_seconds,
                context=context,
            ) as resp:
                body = resp.read().decode("utf-8", errors="replace")
                return self._decode_response(resp.status, body)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            return self._decode_response(exc.code, body)
        except urllib.error.URLError as exc:
            raise WorkerClientError(
                f"Network error contacting backend: {exc.reason}",
                error_code="NETWORK_ERROR",
                retryable=True,
            ) from exc

    @staticmethod
    def _decode_response(status_code: int, raw_body: str) -> dict[str, Any]:
        parsed: dict[str, Any] = {}
        if raw_body.strip():
            try:
                loaded = json.loads(raw_body)
                if isinstance(loaded, dict):
                    parsed = loaded
            except json.JSONDecodeError:
                parsed = {}

        if 200 <= status_code < 300:
            return parsed

        error_obj = parsed.get("error") if isinstance(parsed.get("error"), dict) else {}
        error_code = str(error_obj.get("code") or f"HTTP_{status_code}")
        message = str(error_obj.get("message") or f"Backend returned HTTP {status_code}.")
        retryable = status_code >= 500
        raise WorkerClientError(
            message,
            status_code=status_code,
            error_code=error_code,
            retryable=retryable,
        )
