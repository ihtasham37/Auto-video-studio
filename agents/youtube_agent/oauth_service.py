"""Google YouTube OAuth 2.0 authorization URL, token exchange, refresh, and revocation."""

from __future__ import annotations

import json
import secrets
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

from agents.youtube_agent.schemas import (
    YOUTUBE_REQUIRED_SCOPES,
    OAuthNotConfiguredError,
    YouTubeApiError,
)

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"


class OAuthHttpTransport(Protocol):
    def post_form(
        self,
        url: str,
        form_data: dict[str, str],
        *,
        timeout: float = 30.0,
    ) -> tuple[int, dict[str, Any]]: ...


class UrllibOAuthTransport:
    """Standard-library HTTPS form client for Google OAuth endpoints."""

    def post_form(
        self,
        url: str,
        form_data: dict[str, str],
        *,
        timeout: float = 30.0,
    ) -> tuple[int, dict[str, Any]]:
        encoded = urllib.parse.urlencode(form_data).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=encoded,
            method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return int(resp.status), (json.loads(raw) if raw.strip() else {})
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(raw) if raw.strip() else {}
            except ValueError:
                parsed = {"error": "http_error", "error_description": raw[:400]}
            return int(exc.code), parsed
        except urllib.error.URLError as exc:
            raise YouTubeApiError(
                f"Failed to reach Google OAuth endpoint: {exc.reason}",
                code="OAUTH_NETWORK_ERROR",
                status_code=503,
                retryable=True,
            ) from exc


@dataclass(slots=True)
class OAuthTokenBundle:
    access_token: str
    refresh_token: str | None
    expires_at: datetime | None
    scopes: list[str]
    token_type: str = "Bearer"


class YouTubeOAuthService:
    """Backend-only Google OAuth 2.0 handler with explicit setup-required checks."""

    def __init__(
        self,
        *,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        scopes: tuple[str, ...] = YOUTUBE_REQUIRED_SCOPES,
        transport: OAuthHttpTransport | None = None,
    ) -> None:
        self.client_id = (client_id or "").strip()
        self.client_secret = (client_secret or "").strip()
        self.redirect_uri = (redirect_uri or "").strip()
        self.scopes = tuple(scopes) if scopes else YOUTUBE_REQUIRED_SCOPES
        self._transport = transport or UrllibOAuthTransport()

    @property
    def is_configured(self) -> bool:
        return bool(self.client_id and self.client_secret and self.redirect_uri)

    def require_configured(self) -> None:
        if not self.is_configured:
            raise OAuthNotConfiguredError(
                "YouTube OAuth 2.0 is not configured on this server. Set YOUTUBE_CLIENT_ID, "
                "YOUTUBE_CLIENT_SECRET, and YOUTUBE_REDIRECT_URI in the backend environment."
            )

    @staticmethod
    def generate_state_token() -> str:
        return secrets.token_urlsafe(32)

    def build_authorization_url(
        self,
        *,
        state: str,
        login_hint: str | None = None,
    ) -> str:
        self.require_configured()
        params: dict[str, str] = {
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "response_type": "code",
            "scope": " ".join(self.scopes),
            "access_type": "offline",
            "include_granted_scopes": "true",
            "prompt": "consent",
            "state": state,
        }
        if login_hint:
            params["login_hint"] = login_hint
        return f"{GOOGLE_AUTH_URL}?{urllib.parse.urlencode(params)}"

    def exchange_code(self, code: str) -> OAuthTokenBundle:
        self.require_configured()
        status, body = self._transport.post_form(
            GOOGLE_TOKEN_URL,
            {
                "code": code,
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "redirect_uri": self.redirect_uri,
                "grant_type": "authorization_code",
            },
        )
        return self._parse_token_response(status, body, action="code exchange")

    def refresh_access_token(self, refresh_token: str) -> OAuthTokenBundle:
        self.require_configured()
        if not refresh_token.strip():
            raise YouTubeApiError(
                "No YouTube refresh token is available; please reconnect your channel.",
                code="YOUTUBE_REFRESH_TOKEN_MISSING",
                status_code=401,
            )
        status, body = self._transport.post_form(
            GOOGLE_TOKEN_URL,
            {
                "refresh_token": refresh_token,
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "grant_type": "refresh_token",
            },
        )
        return self._parse_token_response(status, body, action="token refresh", fallback_refresh=refresh_token)

    def revoke_token(self, token: str) -> bool:
        if not token or not token.strip():
            return False
        try:
            status, _ = self._transport.post_form(GOOGLE_REVOKE_URL, {"token": token})
            return status in {200, 204}
        except YouTubeApiError:
            return False

    def _parse_token_response(
        self,
        status: int,
        body: dict[str, Any],
        *,
        action: str,
        fallback_refresh: str | None = None,
    ) -> OAuthTokenBundle:
        if status >= 400 or "access_token" not in body:
            err = str(body.get("error") or "oauth_error")
            desc = str(body.get("error_description") or f"Google OAuth {action} failed with HTTP {status}.")
            raise YouTubeApiError(
                desc,
                code=f"OAUTH_{err.upper()}",
                status_code=401 if status in {400, 401} else 502,
                retryable=status >= 500,
            )
        expires_in = int(body.get("expires_in") or 3600)
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=max(60, expires_in))
        raw_scope = str(body.get("scope") or "")
        granted_scopes = [s for s in raw_scope.split() if s] or list(self.scopes)
        refresh_tok = body.get("refresh_token") or fallback_refresh
        return OAuthTokenBundle(
            access_token=str(body["access_token"]),
            refresh_token=str(refresh_tok) if refresh_tok else None,
            expires_at=expires_at,
            scopes=granted_scopes,
            token_type=str(body.get("token_type") or "Bearer"),
        )
