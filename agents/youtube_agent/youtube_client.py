"""Official YouTube Data API v3 HTTP client with chunked resumable upload and explicit error handling."""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol

from agents.youtube_agent.schemas import YouTubeApiError, YouTubeChannelInfo

YOUTUBE_API_BASE = "https://www.googleapis.com/youtube/v3"
YOUTUBE_UPLOAD_BASE = "https://www.googleapis.com/upload/youtube/v3"


@dataclass(slots=True)
class HttpResponse:
    status_code: int
    headers: dict[str, str]
    body: bytes

    def json(self) -> dict[str, Any]:
        text = self.body.decode("utf-8", errors="replace").strip()
        if not text:
            return {}
        return json.loads(text)


class YouTubeHttpTransport(Protocol):
    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        body: bytes | None = None,
        timeout: float = 120.0,
    ) -> HttpResponse: ...


class UrllibYouTubeTransport:
    """Standard-library HTTPS client avoiding extra runtime dependencies."""

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        body: bytes | None = None,
        timeout: float = 120.0,
    ) -> HttpResponse:
        req = urllib.request.Request(
            url,
            data=body,
            method=method.upper(),
            headers=dict(headers or {}),
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                return HttpResponse(
                    status_code=int(resp.status),
                    headers=resp_headers,
                    body=resp.read(),
                )
        except urllib.error.HTTPError as exc:
            resp_headers = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
            return HttpResponse(
                status_code=int(exc.code),
                headers=resp_headers,
                body=exc.read(),
            )
        except urllib.error.URLError as exc:
            raise YouTubeApiError(
                f"YouTube Data API network failure: {exc.reason}",
                code="YOUTUBE_NETWORK_ERROR",
                status_code=503,
                retryable=True,
            ) from exc


def _parse_api_error(resp: HttpResponse, *, context: str) -> YouTubeApiError:
    payload: dict[str, Any] = {}
    try:
        payload = resp.json()
    except Exception:
        payload = {}

    err_obj = payload.get("error") if isinstance(payload.get("error"), dict) else {}
    message = str(err_obj.get("message") or f"{context} failed with HTTP {resp.status_code}.")
    reasons = [
        str(item.get("reason") or "")
        for item in (err_obj.get("errors") or [])
        if isinstance(item, dict)
    ]
    quota_exceeded = any("quota" in r.lower() or "rateLimit" in r for r in reasons) or resp.status_code == 429
    retryable = resp.status_code in {429, 500, 502, 503, 504}
    code = "YOUTUBE_QUOTA_EXCEEDED" if quota_exceeded else (
        "YOUTUBE_UNAUTHORIZED" if resp.status_code == 401 else "YOUTUBE_API_ERROR"
    )
    return YouTubeApiError(
        message,
        code=code,
        status_code=resp.status_code,
        retryable=retryable,
        quota_exceeded=quota_exceeded,
    )


class YouTubeDataApiClient:
    """Official YouTube Data API v3 wrapper for channels, playlists, videos.insert, and thumbnails.set."""

    def __init__(self, transport: YouTubeHttpTransport | None = None) -> None:
        self._transport = transport or UrllibYouTubeTransport()

    def list_my_channels(self, access_token: str) -> list[YouTubeChannelInfo]:
        url = f"{YOUTUBE_API_BASE}/channels?part=snippet,statistics&mine=true"
        resp = self._transport.request(
            "GET",
            url,
            headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
        )
        if resp.status_code >= 400:
            raise _parse_api_error(resp, context="Fetching YouTube channels")
        data = resp.json()
        items: list[YouTubeChannelInfo] = []
        for row in data.get("items") or []:
            snippet = row.get("snippet") or {}
            stats = row.get("statistics") or {}
            thumbs = snippet.get("thumbnails") or {}
            thumb_url = (
                (thumbs.get("default") or {}).get("url")
                or (thumbs.get("medium") or {}).get("url")
            )
            sub_raw = stats.get("subscriberCount")
            items.append(
                YouTubeChannelInfo(
                    channel_id=str(row["id"]),
                    channel_title=str(snippet.get("title") or "YouTube Channel"),
                    custom_url=snippet.get("customUrl"),
                    thumbnail_url=thumb_url,
                    subscriber_count=int(sub_raw) if sub_raw is not None and str(sub_raw).isdigit() else None,
                )
            )
        return items

    def list_my_playlists(self, access_token: str, *, max_results: int = 25) -> list[dict[str, Any]]:
        url = f"{YOUTUBE_API_BASE}/playlists?part=snippet,status&mine=true&maxResults={min(50, max(1, max_results))}"
        resp = self._transport.request(
            "GET",
            url,
            headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
        )
        if resp.status_code >= 400:
            raise _parse_api_error(resp, context="Fetching YouTube playlists")
        data = resp.json()
        out: list[dict[str, Any]] = []
        for row in data.get("items") or []:
            snippet = row.get("snippet") or {}
            status_obj = row.get("status") or {}
            out.append(
                {
                    "playlist_id": str(row["id"]),
                    "title": str(snippet.get("title") or "Untitled Playlist"),
                    "privacy_status": str(status_obj.get("privacyStatus") or "private"),
                }
            )
        return out

    def initiate_resumable_upload(
        self,
        access_token: str,
        *,
        video_size_bytes: int,
        mime_type: str = "video/mp4",
        title: str,
        description: str,
        tags: list[str],
        category_id: str = "27",
        privacy_status: str = "private",
        default_language: str = "en",
        made_for_kids: bool = False,
        publish_at: str | None = None,
    ) -> str:
        body_obj: dict[str, Any] = {
            "snippet": {
                "title": title,
                "description": description,
                "tags": tags,
                "categoryId": category_id,
                "defaultLanguage": default_language,
            },
            "status": {
                "privacyStatus": privacy_status,
                "selfDeclaredMadeForKids": bool(made_for_kids),
            },
        }
        if publish_at and privacy_status == "private":
            body_obj["status"]["publishAt"] = publish_at

        payload = json.dumps(body_obj).encode("utf-8")
        url = f"{YOUTUBE_UPLOAD_BASE}/videos?uploadType=resumable&part=snippet,status"
        resp = self._transport.request(
            "POST",
            url,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json; charset=UTF-8",
                "X-Upload-Content-Length": str(video_size_bytes),
                "X-Upload-Content-Type": mime_type,
            },
            body=payload,
        )
        if resp.status_code not in {200, 201}:
            raise _parse_api_error(resp, context="Initiating YouTube resumable upload")
        location = resp.headers.get("location")
        if not location:
            raise YouTubeApiError(
                "YouTube resumable upload initiation did not return an upload Location URI.",
                code="YOUTUBE_RESUMABLE_URI_MISSING",
                status_code=502,
            )
        return location

    def upload_video_chunks(
        self,
        *,
        upload_uri: str,
        video_path: Path,
        mime_type: str = "video/mp4",
        chunk_size_bytes: int = 8 * 1024 * 1024,
        progress_callback: Callable[[int, int, float], None] | None = None,
        cancel_event: threading.Event | None = None,
        max_retries_per_chunk: int = 3,
    ) -> dict[str, Any]:
        total_bytes = video_path.stat().st_size
        if total_bytes <= 0:
            raise YouTubeApiError("Video file is empty.", code="YOUTUBE_EMPTY_VIDEO", status_code=400)

        # Ensure chunk size is a multiple of 256 KB as required by Google resumable uploads
        aligned_chunk = max(256 * 1024, (int(chunk_size_bytes) // (256 * 1024)) * (256 * 1024))
        uploaded = 0

        with video_path.open("rb") as fh:
            while uploaded < total_bytes:
                if cancel_event is not None and cancel_event.is_set():
                    raise YouTubeApiError(
                        "YouTube video upload cancelled by user.",
                        code="YOUTUBE_UPLOAD_CANCELLED",
                        status_code=499,
                    )
                fh.seek(uploaded)
                chunk = fh.read(aligned_chunk)
                if not chunk:
                    break
                end_byte = uploaded + len(chunk) - 1
                headers = {
                    "Content-Length": str(len(chunk)),
                    "Content-Type": mime_type,
                    "Content-Range": f"bytes {uploaded}-{end_byte}/{total_bytes}",
                }

                resp: HttpResponse | None = None
                for attempt in range(max_retries_per_chunk):
                    resp = self._transport.request(
                        "PUT",
                        upload_uri,
                        headers=headers,
                        body=chunk,
                        timeout=300.0,
                    )
                    if resp.status_code in {200, 201, 308}:
                        break
                    if resp.status_code in {429, 500, 502, 503, 504} and attempt + 1 < max_retries_per_chunk:
                        time.sleep(min(4.0, 0.25 * (2**attempt)))
                        continue
                    raise _parse_api_error(resp, context="Uploading YouTube video chunk")

                assert resp is not None
                uploaded = end_byte + 1
                pct = round(min(100.0, (uploaded / total_bytes) * 100.0), 2)
                if progress_callback is not None:
                    progress_callback(uploaded, total_bytes, pct)

                if resp.status_code in {200, 201}:
                    return resp.json()

        raise YouTubeApiError(
            "YouTube video upload completed bytes without receiving video ID confirmation.",
            code="YOUTUBE_UPLOAD_INCOMPLETE",
            status_code=502,
        )

    def set_video_thumbnail(
        self,
        access_token: str,
        *,
        video_id: str,
        thumbnail_path: Path,
        mime_type: str,
    ) -> dict[str, Any]:
        content = thumbnail_path.read_bytes()
        url = f"{YOUTUBE_UPLOAD_BASE}/thumbnails/set?videoId={urllib.parse.quote(video_id)}"
        resp = self._transport.request(
            "POST",
            url,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": mime_type,
                "Content-Length": str(len(content)),
            },
            body=content,
        )
        if resp.status_code >= 400:
            raise _parse_api_error(resp, context=f"Setting custom thumbnail for video {video_id}")
        return resp.json()

    def add_video_to_playlist(
        self,
        access_token: str,
        *,
        playlist_id: str,
        video_id: str,
    ) -> dict[str, Any]:
        payload = json.dumps(
            {
                "snippet": {
                    "playlistId": playlist_id,
                    "resourceId": {
                        "kind": "youtube#video",
                        "videoId": video_id,
                    },
                }
            }
        ).encode("utf-8")
        url = f"{YOUTUBE_API_BASE}/playlistItems?part=snippet"
        resp = self._transport.request(
            "POST",
            url,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json; charset=UTF-8",
            },
            body=payload,
        )
        if resp.status_code >= 400:
            raise _parse_api_error(resp, context=f"Adding video {video_id} to playlist {playlist_id}")
        return resp.json()
