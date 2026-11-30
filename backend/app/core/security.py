"""Security utilities: SSRF URL checks, cryptographic token hashing, Bearer auth, and rate limiting."""

import hashlib
import hmac
import ipaddress
import secrets
import socket
import threading
import time
from collections import defaultdict, deque
from urllib.parse import urlparse

from fastapi import status

from app.core.exceptions import AppException

_ALLOWED_SCHEMES = {"http", "https"}
_BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "metadata.google.internal",
    "metadata",
}
_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")


def _is_disallowed_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True if IP address targets loopback, private, link-local, or reserved space."""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped

    if (
        ip.is_loopback
        or ip.is_private
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        return True

    if isinstance(ip, ipaddress.IPv4Address) and ip in _CGNAT_NETWORK:
        return True

    return False


def validate_external_runtime_url(raw_url: str) -> str:
    """Validate and normalize an external runtime URL, blocking SSRF targets.

    Rejects non-HTTP(S) schemes, embedded credentials, local/internal hostnames,
    and any host resolving to loopback, private, link-local, or reserved IPs.
    """
    candidate = raw_url.strip()
    if not candidate:
        raise AppException(
            message="Connection URL must not be empty.",
            code="INVALID_RUNTIME_URL",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    parsed = urlparse(candidate)
    if parsed.scheme.lower() not in _ALLOWED_SCHEMES:
        raise AppException(
            message="Connection URL must use http or https.",
            code="INVALID_URL_SCHEME",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    if parsed.username or parsed.password:
        raise AppException(
            message="Connection URL must not include embedded credentials.",
            code="INVALID_RUNTIME_URL",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise AppException(
            message="Connection URL must include a valid hostname.",
            code="INVALID_RUNTIME_URL",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    if (
        hostname in _BLOCKED_HOSTNAMES
        or hostname.endswith(".local")
        or hostname.endswith(".internal")
        or hostname.endswith(".localhost")
    ):
        raise AppException(
            message="Target host is restricted by SSRF protection policy.",
            code="SSRF_BLOCKED_HOST",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    try:
        literal_ip = ipaddress.ip_address(hostname)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        if _is_disallowed_ip(literal_ip):
            raise AppException(
                message="Target IP address is restricted by SSRF protection policy.",
                code="SSRF_BLOCKED_IP",
                status_code=status.HTTP_400_BAD_REQUEST,
            )
    else:
        port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
        try:
            addr_info = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            raise AppException(
                message=f"Could not resolve runtime hostname '{hostname}'.",
                code="DNS_RESOLUTION_FAILED",
                status_code=status.HTTP_400_BAD_REQUEST,
            ) from exc

        if not addr_info:
            raise AppException(
                message=f"No network addresses resolved for '{hostname}'.",
                code="DNS_RESOLUTION_FAILED",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        for entry in addr_info:
            ip_str = str(entry[4][0]).split("%")[0]
            resolved_ip = ipaddress.ip_address(ip_str)
            if _is_disallowed_ip(resolved_ip):
                raise AppException(
                    message="Resolved target address is restricted by SSRF protection policy.",
                    code="SSRF_BLOCKED_IP",
                    status_code=status.HTTP_400_BAD_REQUEST,
                )

    normalized_path = parsed.path.rstrip("/")
    netloc = parsed.netloc
    return f"{parsed.scheme.lower()}://{netloc}{normalized_path}"


def generate_pairing_token() -> tuple[str, str]:
    """Generate a high-entropy one-time pairing token and a non-secret prefix."""
    raw_token = f"ds_pair_{secrets.token_urlsafe(32)}"
    return raw_token, raw_token[:14]


def generate_session_token() -> str:
    """Generate a high-entropy short-lived worker session credential."""
    return f"ds_sess_{secrets.token_urlsafe(36)}"


def hash_secret_token(raw_token: str, pepper: str = "") -> str:
    """Return a deterministic SHA-256 or HMAC-SHA-256 digest for token storage/comparison."""
    encoded = raw_token.encode("utf-8")
    if pepper:
        return hmac.new(pepper.encode("utf-8"), encoded, hashlib.sha256).hexdigest()
    return hashlib.sha256(encoded).hexdigest()


def extract_bearer_token(authorization_header: str | None) -> str:
    """Parse and validate an HTTP Authorization: Bearer <token> header."""
    if not authorization_header:
        raise AppException(
            message="Missing Authorization Bearer session token.",
            code="MISSING_BEARER_TOKEN",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )
    parts = authorization_header.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise AppException(
            message="Authorization header must use Bearer token authentication.",
            code="INVALID_AUTH_HEADER",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )
    return parts[1].strip()


class SlidingWindowRateLimiter:
    """Thread-safe sliding-window rate limiter for pairing and connection endpoints."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._events: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, *, max_requests: int, window_seconds: int) -> None:
        now = time.monotonic()
        cutoff = now - float(window_seconds)
        with self._lock:
            bucket = self._events[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= max_requests:
                raise AppException(
                    message="Too many runtime authentication requests. Please wait before retrying.",
                    code="RATE_LIMIT_EXCEEDED",
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                )
            bucket.append(now)

    def reset(self) -> None:
        with self._lock:
            self._events.clear()


import base64
import os
from pathlib import Path
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def validate_frontend_redirect_url(
    redirect_after: str | None,
    *,
    allowed_frontend_origins: list[str],
    fallback_base_url: str,
) -> str | None:
    """Validate an optional post-OAuth redirect URL against relative paths and allowlisted origins."""
    if redirect_after is None:
        return None
    candidate = redirect_after.strip()
    if not candidate:
        return None
    if candidate.startswith("/") and not candidate.startswith("//") and not candidate.startswith("/\\"):
        base_url = fallback_base_url.rstrip("/")
        return f"{base_url}{candidate}"

    parsed = urlparse(candidate)
    if parsed.scheme.lower() not in _ALLOWED_SCHEMES or not parsed.netloc:
        raise AppException(
            message="Invalid redirect_after URL; must be a relative path or allowed frontend origin.",
            code="INVALID_REDIRECT_URL",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    allowed: set[str] = set()
    for origin_raw in [fallback_base_url, *allowed_frontend_origins]:
        op = urlparse(str(origin_raw).strip())
        if op.scheme.lower() in _ALLOWED_SCHEMES and op.netloc:
            allowed.add(f"{op.scheme.lower()}://{op.netloc.lower()}")

    if f"{parsed.scheme.lower()}://{parsed.netloc.lower()}" not in allowed:
        raise AppException(
            message="redirect_after origin is not in the configured frontend allowlist.",
            code="INVALID_REDIRECT_URL",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    return candidate


def resolve_token_encryption_key(
    configured_key: str,
    *,
    token_pepper: str = "",
    state_dir: str | Path = "./data/runtime",
) -> bytes:
    """Resolve a 32-byte key from env configuration or an instance-local 0600 keyfile."""
    raw = (configured_key or "").strip()
    if raw:
        return hashlib.sha256(raw.encode("utf-8")).digest()
    pepper = (token_pepper or "").strip()
    if pepper:
        return hashlib.sha256(f"yt_token_key:{pepper}".encode("utf-8")).digest()

    key_dir = Path(state_dir).resolve()
    key_dir.mkdir(parents=True, exist_ok=True)
    key_file = key_dir / ".youtube_token_key"
    if key_file.is_file():
        existing = key_file.read_bytes()
        if len(existing) >= 32:
            return hashlib.sha256(existing).digest()

    generated = secrets.token_bytes(32)
    fd = os.open(str(key_file), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(generated)
            handle.flush()
            os.fsync(handle.fileno())
    except OSError:
        return generated
    return hashlib.sha256(generated).digest()


def _ctr_keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    blocks: list[bytes] = []
    counter = 0
    remaining = length
    while remaining > 0:
        ctr_bytes = counter.to_bytes(8, "big")
        block = hmac.new(enc_key, nonce + ctr_bytes, hashlib.sha256).digest()
        blocks.append(block)
        remaining -= len(block)
        counter += 1
    return b"".join(blocks)[:length]


def encrypt_secret_token(plaintext: str, key: bytes) -> str:
    """Encrypt a sensitive OAuth token at rest using authenticated AES-256-GCM (v2 envelope)."""
    if not plaintext:
        return ""
    aes_key = hmac.new(key, b"docustudio-aesgcm-v2", hashlib.sha256).digest()
    nonce = secrets.token_bytes(12)
    pt_bytes = plaintext.encode("utf-8")
    ct_and_tag = AESGCM(aes_key).encrypt(nonce, pt_bytes, b"docustudio-oauth-v2")
    return "v2:{}:{}".format(
        base64.urlsafe_b64encode(nonce).decode("ascii"),
        base64.urlsafe_b64encode(ct_and_tag).decode("ascii"),
    )


def decrypt_secret_token(encoded_token: str, key: bytes) -> str:
    """Verify AEAD/MAC integrity and decrypt a secret token (supports v2 AES-GCM and v1 EtM)."""
    if not encoded_token:
        return ""
    parts = encoded_token.split(":")
    version = parts[0]

    if version == "v2" and len(parts) == 3:
        try:
            nonce = base64.urlsafe_b64decode(parts[1].encode("ascii"))
            ct_and_tag = base64.urlsafe_b64decode(parts[2].encode("ascii"))
        except Exception as exc:
            raise ValueError("Malformed encrypted token payload.") from exc
        aes_key = hmac.new(key, b"docustudio-aesgcm-v2", hashlib.sha256).digest()
        try:
            pt_bytes = AESGCM(aes_key).decrypt(nonce, ct_and_tag, b"docustudio-oauth-v2")
        except InvalidTag as exc:
            raise ValueError("Encrypted token authentication failed.") from exc
        return pt_bytes.decode("utf-8")

    if version == "v1" and len(parts) == 4:
        try:
            nonce = base64.urlsafe_b64decode(parts[1].encode("ascii"))
            tag = base64.urlsafe_b64decode(parts[2].encode("ascii"))
            ct_bytes = base64.urlsafe_b64decode(parts[3].encode("ascii"))
        except Exception as exc:
            raise ValueError("Malformed encrypted token payload.") from exc

        enc_key = hmac.new(key, b"docustudio-enc-v1", hashlib.sha256).digest()
        mac_key = hmac.new(key, b"docustudio-mac-v1", hashlib.sha256).digest()
        expected_tag = hmac.new(mac_key, b"v1:" + nonce + ct_bytes, hashlib.sha256).digest()
        if not hmac.compare_digest(tag, expected_tag):
            raise ValueError("Encrypted token authentication failed.")
        stream = _ctr_keystream(enc_key, nonce, len(ct_bytes))
        pt_bytes = bytes(a ^ b for a, b in zip(ct_bytes, stream))
        return pt_bytes.decode("utf-8")

    raise ValueError("Unsupported encrypted token envelope format.")

