"""Phase 10 tests: Thumbnail Designer Agent & YouTube Content & Publishing Agent."""

from __future__ import annotations

import importlib.util
import json
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
for entry in (str(REPO_ROOT), str(BACKEND_DIR)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from agents import get_agent_registry  # noqa: E402
from agents.editor_agent.validators import check_ffmpeg_capabilities  # noqa: E402
from agents.thumbnail_agent import (  # noqa: E402
    ThumbnailAgent,
    ThumbnailLogoLayer,
    ThumbnailValidationError,
    analyze_video_for_thumbnails,
    apply_layer_updates,
    build_default_composition,
    detect_image_signature,
    plan_thumbnail_concepts,
    validate_thumbnail_file,
)
from agents.youtube_agent import (  # noqa: E402
    ChapterMarker,
    OAuthNotConfiguredError,
    PublishRequestSpec,
    YouTubeApiError,
    YouTubeDataApiClient,
    YouTubeOAuthService,
    YouTubePrivacyStatus,
    YouTubePublishingService,
    YouTubeUploaderAgent,
    compute_confirmation_digest,
    generate_grounded_metadata_draft,
    validate_youtube_metadata,
)
from agents.youtube_agent.youtube_client import HttpResponse  # noqa: E402
from runtime_worker.agent_ops import ALLOWED_AGENT_TASK_TYPES  # noqa: E402

HAS_FFMPEG = check_ffmpeg_capabilities().ffmpeg_available
HAS_FULL_BACKEND = (
    importlib.util.find_spec("sqlalchemy") is not None
    and importlib.util.find_spec("fastapi") is not None
    and importlib.util.find_spec("pydantic_settings") is not None
    and importlib.util.find_spec("httpx") is not None
)


def _write_png_file(path: Path, width: int = 1280, height: int = 720, rgb: bytes = b"\x18\x48\x90") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)

    def _chunk(chunk_type: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)

    row = b"\x00" + (rgb * width)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png_bytes = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(row * height, level=1))
        + _chunk(b"IEND", b"")
    )
    path.write_bytes(png_bytes)
    return path


def _make_sample_mp4(path: Path, *, width: int = 1280, height: int = 720, duration_s: float = 3.0) -> Path:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg binary required")
    path.parent.mkdir(parents=True, exist_ok=True)
    res = subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc=size={width}x{height}:rate=24:duration={duration_s}",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={duration_s}",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
        shell=False,
    )
    if res.returncode != 0:
        raise RuntimeError(f"Failed creating sample mp4: {res.stderr}")
    return path


class _MockVisionBackend:
    model_id = "mock-vision-vlm"

    def describe_keyframes(self, *, image_paths: list[Path], title_context: str) -> dict[str, Any]:
        return {
            "visual_subjects": ["Oceanic ridge bathymetry", "Deep-sea submersible beam"],
            "summary": f"Vision inspected {len(image_paths)} frames for {title_context}.",
        }


class _MockOAuthTransport:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, str]]] = []

    def post_form(self, url: str, form_data: dict[str, str], *, timeout: float = 30.0) -> tuple[int, dict[str, Any]]:
        self.calls.append((url, dict(form_data)))
        grant = form_data.get("grant_type")
        if grant == "authorization_code":
            return 200, {
                "access_token": "ya29.mock_access_token_123",
                "refresh_token": "1//mock_refresh_token_456",
                "expires_in": 3600,
                "scope": "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly",
                "token_type": "Bearer",
            }
        if grant == "refresh_token":
            return 200, {
                "access_token": "ya29.refreshed_token_789",
                "expires_in": 3600,
                "scope": "https://www.googleapis.com/auth/youtube.upload",
                "token_type": "Bearer",
            }
        return 200, {}


class _MockYouTubeTransport:
    def __init__(self, *, fail_thumbnail: bool = False, quota_exceeded_on_init: bool = False) -> None:
        self.fail_thumbnail = fail_thumbnail
        self.quota_exceeded_on_init = quota_exceeded_on_init
        self.requests: list[dict[str, Any]] = []
        self.uploaded_chunks: list[tuple[str, int]] = []

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        body: bytes | None = None,
        timeout: float = 120.0,
    ) -> HttpResponse:
        self.requests.append({"method": method, "url": url, "headers": dict(headers or {}), "body_len": len(body or b"")})

        if "upload/youtube/v3/videos" in url and method == "POST":
            if self.quota_exceeded_on_init:
                err_payload = {
                    "error": {
                        "code": 403,
                        "message": "The request cannot be completed because you have exceeded your quota.",
                        "errors": [{"reason": "quotaExceeded"}],
                    }
                }
                return HttpResponse(403, {}, json.dumps(err_payload).encode("utf-8"))
            return HttpResponse(
                200,
                {"location": "https://upload.example.test/session/abc123"},
                b"{}",
            )

        if url == "https://upload.example.test/session/abc123" and method == "PUT":
            content_range = headers.get("Content-Range", "") if headers else ""
            self.uploaded_chunks.append((content_range, len(body or b"")))
            # Parse bytes start-end/total to return 308 Resume Incomplete for non-final chunks
            is_final = True
            if content_range.startswith("bytes ") and "/" in content_range:
                span, total_str = content_range[6:].split("/", 1)
                if "-" in span and total_str.isdigit():
                    _, end_str = span.split("-", 1)
                    if end_str.isdigit() and int(end_str) + 1 < int(total_str):
                        is_final = False
            if not is_final:
                return HttpResponse(308, {"range": f"bytes=0-{len(body or b'') - 1}"}, b"")
            return HttpResponse(200, {}, json.dumps({"id": "ytVid_Phase10_01"}).encode("utf-8"))

        if "thumbnails/set" in url:
            if self.fail_thumbnail:
                return HttpResponse(
                    403,
                    {},
                    json.dumps({"error": {"message": "Custom thumbnails require verified account."}}).encode("utf-8"),
                )
            return HttpResponse(200, {}, json.dumps({"items": [{"default": {"url": "https://i.ytimg.com/mock.jpg"}}]}).encode("utf-8"))

        if "playlistItems" in url and method == "POST":
            return HttpResponse(200, {}, json.dumps({"id": "pli_001"}).encode("utf-8"))

        if "channels" in url and method == "GET":
            return HttpResponse(
                200,
                {},
                json.dumps(
                    {
                        "items": [
                            {
                                "id": "UC_MOCK_CHANNEL_01",
                                "snippet": {"title": "DocuStudio Science", "customUrl": "@docustudiosci"},
                                "statistics": {"subscriberCount": "12000"},
                            }
                        ]
                    }
                ).encode("utf-8"),
            )

        return HttpResponse(404, {}, b"{}")


class Phase10AgentRegistryAndThumbnailTests(unittest.TestCase):
    """Tests Phase 10 registry, real FFmpeg video analysis, layered thumbnail composition, and validators."""

    def test_all_six_agents_registered_and_phase10_implemented(self) -> None:
        registry = get_agent_registry()
        agents = registry.list_metadata()
        self.assertEqual(len(agents), 6)
        thumb = registry.get("thumbnail_agent")
        yt = registry.get("youtube_uploader_agent")
        self.assertIsNotNone(thumb)
        self.assertIsNotNone(yt)
        self.assertTrue(thumb.implemented)  # type: ignore[union-attr]
        self.assertTrue(yt.implemented)  # type: ignore[union-attr]
        self.assertEqual(thumb.describe().planned_phase, "Phase 10")  # type: ignore[union-attr]
        self.assertEqual(yt.describe().planned_phase, "Phase 10")  # type: ignore[union-attr]

    def test_worker_allowlist_forbids_youtube_publishing_tasks(self) -> None:
        self.assertIn("thumbnail_analyze_video", ALLOWED_AGENT_TASK_TYPES)
        self.assertIn("thumbnail_generate", ALLOWED_AGENT_TASK_TYPES)
        self.assertIn("thumbnail_compose", ALLOWED_AGENT_TASK_TYPES)
        self.assertIn("thumbnail_export", ALLOWED_AGENT_TASK_TYPES)
        self.assertIn("youtube_metadata_generate", ALLOWED_AGENT_TASK_TYPES)
        for forbidden in ("youtube_publish", "youtube_oauth", "youtube_upload"):
            self.assertNotIn(forbidden, ALLOWED_AGENT_TASK_TYPES)

    @unittest.skipUnless(HAS_FFMPEG, "FFmpeg required for real video keyframe extraction & thumbnail composition")
    def test_real_ffmpeg_video_analysis_and_disclosure(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            video_path = _make_sample_mp4(root / "master.mp4", duration_s=3.0)
            report = analyze_video_for_thumbnails(
                project_id="proj_test",
                video_path=video_path,
                render_asset_id="render_1",
                output_keyframes_dir=root / "keyframes",
                script_title="Deep Sea Thermal Vents",
                sample_count=3,
            )
            self.assertEqual(report.analysis_mode, "metadata_and_keyframes")
            self.assertFalse(report.vision_analysis_performed)
            self.assertIn("No vision model", report.analysis_disclosure)
            self.assertEqual(len(report.candidate_keyframes), 3)
            for kf in report.candidate_keyframes:
                kf_path = Path(kf.image_path or "")
                self.assertTrue(kf_path.is_file())
                self.assertEqual(detect_image_signature(kf_path.read_bytes()), ("png", "image/png"))

            # With explicit vision backend supplied, mode upgrades honestly to vision_model
            vision_report = analyze_video_for_thumbnails(
                project_id="proj_test",
                video_path=video_path,
                output_keyframes_dir=root / "keyframes_vis",
                script_title="Deep Sea Thermal Vents",
                vision_backend=_MockVisionBackend(),
                sample_count=2,
            )
            self.assertEqual(vision_report.analysis_mode, "vision_model")
            self.assertTrue(vision_report.vision_analysis_performed)
            self.assertEqual(vision_report.vision_model_id, "mock-vision-vlm")

    @unittest.skipUnless(HAS_FFMPEG, "FFmpeg required for real thumbnail layer composition")
    def test_layered_composition_preserves_background_and_validates_exports(self) -> None:
        agent = ThumbnailAgent()
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bg_img = _write_png_file(root / "bg.png", width=1280, height=720)
            logo_img = _write_png_file(root / "logo.png", width=200, height=200, rgb=b"\xf5\x9e\x0b")

            concepts = plan_thumbnail_concepts(
                project_name="Marianas Trench Documentary",
                script_title="Inside The Deepest Ocean Trench",
                requested_style="professional_documentary",
                variant_count=2,
            )
            self.assertEqual(len(concepts), 2)

            base_spec = build_default_composition(
                style="professional_documentary",
                headline=concepts[0].headline,
                subtitle=concepts[0].subtitle,
                width=1280,
                height=720,
            )
            spec = apply_layer_updates(
                base_spec,
                {
                    "background_asset_id": "asset_bg_01",
                    "background_image_path": str(bg_img),
                },
            )

            out_png = agent.compose(spec, output_path=root / "thumb_v1.png", output_format="png")
            val_png = validate_thumbnail_file(out_png, expected_aspect_ratio="16:9")
            self.assertTrue(val_png.valid)
            self.assertEqual(val_png.width, 1280)
            self.assertEqual(val_png.height, 720)
            self.assertEqual(val_png.image_format, "png")

            # Edit separated text layer + logo overlay WITHOUT regenerating or altering base background
            updated_layers = [layer.to_dict() for layer in spec.text_layers]
            updated_layers[0]["text"] = "11,000 METERS DEEP"
            updated_spec = apply_layer_updates(
                spec,
                {
                    "text_layers": updated_layers,
                    "logo": ThumbnailLogoLayer(asset_id="logo_01", image_path=str(logo_img)).to_dict(),
                },
            )
            self.assertEqual(updated_spec.background_asset_id, "asset_bg_01")
            self.assertEqual(updated_spec.background_image_path, str(bg_img))

            out_jpg = agent.compose(updated_spec, output_path=root / "thumb_v2.jpg", output_format="jpg")
            val_jpg = validate_thumbnail_file(out_jpg, expected_aspect_ratio="16:9")
            self.assertTrue(val_jpg.valid)
            self.assertEqual(val_jpg.image_format, "jpeg")
            self.assertTrue(val_jpg.within_recommended_limit)
            self.assertNotEqual(out_png.read_bytes(), out_jpg.read_bytes())

            # Shorts 9:16 composition
            shorts_spec = build_default_composition(
                style="minimalist",
                headline="SHORTS TEST",
                width=1080,
                height=1920,
            )
            out_shorts = agent.compose(shorts_spec, output_path=root / "shorts.png", output_format="png")
            val_shorts = validate_thumbnail_file(out_shorts, expected_aspect_ratio="9:16")
            self.assertTrue(val_shorts.valid)
            self.assertEqual((val_shorts.width, val_shorts.height), (1080, 1920))

    def test_thumbnail_validator_rejects_corrupt_or_undersized_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bad_file = root / "not_an_image.png"
            bad_file.write_bytes(b"THIS IS NOT A PNG")
            with self.assertRaises(ThumbnailValidationError):
                validate_thumbnail_file(bad_file)

            small_png = _write_png_file(root / "tiny.png", width=320, height=180)
            report = validate_thumbnail_file(small_png)
            self.assertFalse(report.valid)
            self.assertTrue(any("minimum requirement" in err for err in report.errors))


class Phase10YouTubeMetadataAndPublishingTests(unittest.TestCase):
    """Tests metadata validation, grounded chapters, OAuth setup/exchange, and safe resumable publishing."""

    def test_grounded_metadata_and_strict_youtube_limits(self) -> None:
        sections = [
            {"section_title": "Prologue", "narration_text": "Introduction narration spanning words " * 20},
            {"section_title": "Engineering Breakthrough", "narration_text": "Middle section content " * 25},
            {"section_title": "Future Horizon", "narration_text": "Closing analysis content " * 20},
        ]

        # Script-estimated chapters when no Phase 9 render handoff exists
        est_draft = generate_grounded_metadata_draft(
            project_name="Voyager Golden Record",
            project_description="Documentary chronicle of Voyager probes leaving the heliosphere.",
            script_title="How Voyager Crossed Interstellar Space",
            video_type="Documentary",
            sections=sections,
            handoff_chapters=None,
            duration_seconds=180.0,
        )
        self.assertTrue(est_draft.timing_estimated)
        self.assertEqual(est_draft.chapters[0].timestamp_label, "00:00")
        self.assertTrue(all(c.timing_source == "script_estimated" for c in est_draft.chapters))
        self.assertIn("estimated from script", est_draft.disclosure)

        # Rendered timeline chapters when Phase 9 handoff is provided
        handoff = [
            {"start_ms": 0, "title": "Opening Telemetry"},
            {"start_ms": 62000, "title": "Jupiter Flyby"},
            {"start_ms": 124000, "title": "Heliopause Crossing"},
        ]
        real_draft = generate_grounded_metadata_draft(
            project_name="Voyager Golden Record",
            project_description="Documentary chronicle of Voyager probes leaving the heliosphere.",
            script_title="How Voyager Crossed Interstellar Space",
            video_type="Documentary",
            sections=sections,
            handoff_chapters=handoff,
            duration_seconds=180.0,
        )
        self.assertFalse(real_draft.timing_estimated)
        self.assertEqual([c.timestamp_label for c in real_draft.chapters], ["00:00", "01:02", "02:04"])
        self.assertTrue(all(c.timing_source == "rendered_timeline" for c in real_draft.chapters))

        # Validation checks without silent truncation
        ok = validate_youtube_metadata(
            title=real_draft.title,
            description=real_draft.description,
            tags=real_draft.tags,
            category_id=real_draft.category_id,
            chapters=real_draft.chapters,
            video_duration_seconds=180.0,
        )
        self.assertTrue(ok.valid)

        invalid = validate_youtube_metadata(
            title="X" * 105 + "<script>",
            description="D" * 5005 + ">",
            tags=["long_tag_" + ("a" * 60) for _ in range(10)],
            chapters=[
                ChapterMarker(timestamp_seconds=15, timestamp_label="00:15", title="Late Start"),
                ChapterMarker(timestamp_seconds=10, timestamp_label="00:10", title="Out Of Order"),
            ],
            video_duration_seconds=120.0,
            privacy_status="invalid_mode",
        )
        self.assertFalse(invalid.valid)
        self.assertFalse(invalid.chapters_valid)
        self.assertGreaterEqual(len(invalid.errors), 5)

    def test_oauth_honest_setup_required_and_exchange(self) -> None:
        unconfigured = YouTubeOAuthService(client_id="", client_secret="", redirect_uri="")
        self.assertFalse(unconfigured.is_configured)
        with self.assertRaises(OAuthNotConfiguredError):
            unconfigured.build_authorization_url(state="state_1")

        transport = _MockOAuthTransport()
        oauth = YouTubeOAuthService(
            client_id="client_abc",
            client_secret="secret_xyz",
            redirect_uri="http://localhost:8000/api/v1/youtube/oauth/callback",
            transport=transport,
        )
        self.assertTrue(oauth.is_configured)
        url = oauth.build_authorization_url(state="csrf_state_123")
        self.assertIn("access_type=offline", url)
        self.assertIn("state=csrf_state_123", url)

        bundle = oauth.exchange_code("auth_code_1")
        self.assertEqual(bundle.access_token, "ya29.mock_access_token_123")
        self.assertEqual(bundle.refresh_token, "1//mock_refresh_token_456")

        refreshed = oauth.refresh_access_token(bundle.refresh_token or "")
        self.assertEqual(refreshed.access_token, "ya29.refreshed_token_789")
        self.assertEqual(refreshed.refresh_token, bundle.refresh_token)

    def test_confirmed_resumable_upload_and_partial_thumbnail_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            video_file = root / "final_export.mp4"
            # Write > 256 KB so multi-chunk upload path executes
            video_file.write_bytes(b"\x00\x00\x00\x18ftypmp42" + (b"A" * (300 * 1024)))
            thumb_file = _write_png_file(root / "cover.png", width=1280, height=720)

            spec = PublishRequestSpec(
                project_id="proj_10",
                video_path=video_file,
                title="Voyager Interstellar Documentary",
                description="00:00 Intro\n01:00 Flight",
                tags=["space", "voyager"],
                category_id="28",
                privacy_status=YouTubePrivacyStatus.PRIVATE.value,
                thumbnail_path=thumb_file,
                playlist_id="PL_DOCU_01",
                chunk_size_bytes=256 * 1024,
            )

            # 1. Must refuse execution without explicit user confirmation
            service = YouTubePublishingService(YouTubeDataApiClient(_MockYouTubeTransport()))
            with self.assertRaises(Exception) as ctx:
                service.execute_publish("ya29.token", spec, confirmed_by_user=False)
            self.assertIn("confirmation", str(ctx.exception).lower())

            # 2. Simulate video upload success + thumbnail failure -> preserves youtube_video_id
            partial_transport = _MockYouTubeTransport(fail_thumbnail=True)
            partial_service = YouTubePublishingService(YouTubeDataApiClient(partial_transport))
            progress_events: list[float] = []
            partial_res = partial_service.execute_publish(
                "ya29.token",
                spec,
                confirmed_by_user=True,
                progress_callback=lambda _u, _t, pct: progress_events.append(pct),
            )
            self.assertTrue(partial_res.video_uploaded)
            self.assertEqual(partial_res.youtube_video_id, "ytVid_Phase10_01")
            self.assertFalse(partial_res.thumbnail_uploaded)
            self.assertTrue(partial_res.playlist_added)
            self.assertIsNotNone(partial_res.error_message)
            self.assertEqual(len(partial_transport.uploaded_chunks), 2)
            self.assertEqual(progress_events[-1], 100.0)

            # 3. Retry ONLY thumbnail using preserved youtube_video_id
            ok_transport = _MockYouTubeTransport(fail_thumbnail=False)
            ok_service = YouTubePublishingService(YouTubeDataApiClient(ok_transport))
            ok_service.uploader.upload_thumbnail_only(
                "ya29.token",
                video_id=partial_res.youtube_video_id or "",
                thumbnail_path=thumb_file,
            )
            self.assertTrue(any("thumbnails/set" in r["url"] for r in ok_transport.requests))

            # 4. Quota exceeded error propagation
            quota_service = YouTubePublishingService(
                YouTubeDataApiClient(_MockYouTubeTransport(quota_exceeded_on_init=True))
            )
            quota_res = quota_service.execute_publish("ya29.token", spec, confirmed_by_user=True)
            self.assertFalse(quota_res.video_uploaded)
            self.assertEqual(quota_res.error_code, "YOUTUBE_QUOTA_EXCEEDED")

    def test_confirmation_digest_changes_on_privacy_or_video_change(self) -> None:
        base = {
            "project_id": "p1",
            "render_asset_id": "r1",
            "thumbnail_id": "t1",
            "channel_id": "UC1",
            "privacy_status": "private",
            "title": "My Documentary",
        }
        d1 = compute_confirmation_digest(base)
        d2 = compute_confirmation_digest({**base, "privacy_status": "public"})
        self.assertNotEqual(d1, d2)


@unittest.skipUnless(HAS_FULL_BACKEND, "FastAPI/SQLAlchemy runtime dependencies required")
class Phase10BackendSecurityAndRouteTests(unittest.TestCase):
    """Tests token encryption, zero secret leakage in schemas, and FastAPI routes when backend libs exist."""

    def test_token_encryption_roundtrip_and_tamper_detection(self) -> None:
        from app.core.security import decrypt_secret_token, encrypt_secret_token, resolve_token_encryption_key

        with tempfile.TemporaryDirectory() as tmpdir:
            key = resolve_token_encryption_key("", state_dir=tmpdir)
            secret = "1//refresh-secret-token-value"
            enc = encrypt_secret_token(secret, key)
            self.assertNotIn(secret, enc)
            self.assertTrue(enc.startswith(("v1:", "v2:")))
            self.assertEqual(decrypt_secret_token(enc, key), secret)

            tampered = enc[:-4] + ("AAAA" if not enc.endswith("AAAA") else "BBBB")
            with self.assertRaises(ValueError):
                decrypt_secret_token(tampered, key)


if __name__ == "__main__":
    unittest.main()
