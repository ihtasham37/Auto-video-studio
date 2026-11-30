"""Persistent runtime pairing and worker session store backed by atomic JSON files."""

from __future__ import annotations

import hmac
import json
import os
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


class RuntimeSessionStore:
    """Thread-safe, restart-persistent store for hashed pairing tokens and runtime sessions.

    Raw pairing tokens and session credentials are NEVER persisted; only SHA-256 hashes
    are stored and verified via constant-time comparison.
    """

    def __init__(self, state_dir: Path | str) -> None:
        self._state_dir = Path(state_dir).resolve()
        self._state_file = self._state_dir / "runtime_sessions.json"
        self._lock = threading.RLock()
        self._state_dir.mkdir(parents=True, exist_ok=True)
        if not self._state_file.exists():
            self._write_state({"pairing_tokens": {}, "sessions": {}})

    @property
    def state_file(self) -> Path:
        return self._state_file

    def _read_state(self) -> dict[str, Any]:
        if not self._state_file.exists():
            return {"pairing_tokens": {}, "sessions": {}}
        try:
            raw = self._state_file.read_text(encoding="utf-8")
            data = json.loads(raw) if raw.strip() else {}
        except (OSError, json.JSONDecodeError):
            return {"pairing_tokens": {}, "sessions": {}}
        if not isinstance(data, dict):
            return {"pairing_tokens": {}, "sessions": {}}
        data.setdefault("pairing_tokens", {})
        data.setdefault("sessions", {})
        return data

    def _write_state(self, state: dict[str, Any]) -> None:
        self._state_dir.mkdir(parents=True, exist_ok=True)
        serialized = json.dumps(state, indent=2, sort_keys=True)
        fd, tmp_path = tempfile.mkstemp(
            dir=str(self._state_dir),
            prefix=".runtime_sessions_",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(serialized)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_path, self._state_file)
        finally:
            if os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

    def create_pairing_record(
        self,
        *,
        token_id: str,
        token_prefix: str,
        token_hash: str,
        provider: str,
        worker_label: str | None,
        created_at: datetime,
        expires_at: datetime,
    ) -> dict[str, Any]:
        record = {
            "token_id": token_id,
            "token_prefix": token_prefix,
            "token_hash": token_hash,
            "provider": provider,
            "worker_label": worker_label,
            "created_at": created_at.isoformat(),
            "expires_at": expires_at.isoformat(),
            "used": False,
            "used_at": None,
            "session_id": None,
        }
        with self._lock:
            state = self._read_state()
            state["pairing_tokens"][token_id] = record
            self._write_state(state)
        return self._sanitize_pairing(record)

    def consume_pairing_token(
        self,
        *,
        raw_token: str,
        hash_fn: Callable[[str], str],
        now: datetime,
    ) -> tuple[str, dict[str, Any] | None]:
        """Atomically verify and mark a pairing token as used.

        Returns ("OK", sanitized_record) or (error_code, None).
        """
        candidate_hash = hash_fn(raw_token)
        with self._lock:
            state = self._read_state()
            tokens: dict[str, dict[str, Any]] = state["pairing_tokens"]

            matched_record: dict[str, Any] | None = None
            for record in tokens.values():
                stored_hash = str(record.get("token_hash", ""))
                if stored_hash and hmac.compare_digest(stored_hash, candidate_hash):
                    matched_record = record
                    break

            if matched_record is None:
                return "INVALID_PAIRING_TOKEN", None

            if matched_record.get("used"):
                return "PAIRING_TOKEN_USED", None

            expires_at = _parse_iso(matched_record.get("expires_at"))
            if expires_at is not None and now >= expires_at:
                return "PAIRING_TOKEN_EXPIRED", None

            matched_record["used"] = True
            matched_record["used_at"] = now.isoformat()
            self._write_state(state)
            return "OK", self._sanitize_pairing(matched_record)

    def attach_session_to_pairing(self, token_id: str, session_id: str) -> None:
        with self._lock:
            state = self._read_state()
            record = state["pairing_tokens"].get(token_id)
            if record is not None:
                record["session_id"] = session_id
                self._write_state(state)

    def create_session(
        self,
        *,
        session_id: str,
        session_token_hash: str,
        provider: str,
        worker_label: str,
        worker_instance_id: str | None,
        connected_at: datetime,
        expires_at: datetime,
        hardware: dict[str, Any],
    ) -> dict[str, Any]:
        record = {
            "session_id": session_id,
            "session_token_hash": session_token_hash,
            "provider": provider,
            "worker_label": worker_label,
            "worker_instance_id": worker_instance_id,
            "status": "connected",
            "connected_at": connected_at.isoformat(),
            "last_heartbeat": connected_at.isoformat(),
            "expires_at": expires_at.isoformat(),
            "revoked_at": None,
            "disconnected_at": None,
            "hardware": hardware,
        }
        with self._lock:
            state = self._read_state()
            sessions: dict[str, dict[str, Any]] = state["sessions"]

            # Prevent duplicate active registrations from the exact same worker instance
            if worker_instance_id:
                for existing in sessions.values():
                    if (
                        existing.get("worker_instance_id") == worker_instance_id
                        and existing.get("status") in {"connecting", "connected", "reconnecting"}
                    ):
                        existing["status"] = "disconnected"
                        existing["disconnected_at"] = connected_at.isoformat()

            sessions[session_id] = record
            self._write_state(state)
        return self._sanitize_session(record)

    def authenticate_session(
        self,
        *,
        raw_session_token: str,
        hash_fn: Callable[[str], str],
        session_id: str | None,
        now: datetime,
    ) -> tuple[str, dict[str, Any] | None]:
        """Verify a worker's Bearer session credential without returning its hash."""
        candidate_hash = hash_fn(raw_session_token)
        with self._lock:
            state = self._read_state()
            sessions: dict[str, dict[str, Any]] = state["sessions"]

            matched: dict[str, Any] | None = None
            for record in sessions.values():
                stored_hash = str(record.get("session_token_hash", ""))
                if stored_hash and hmac.compare_digest(stored_hash, candidate_hash):
                    matched = record
                    break

            if matched is None:
                return "INVALID_SESSION_TOKEN", None

            if session_id and matched.get("session_id") != session_id:
                return "SESSION_ID_MISMATCH", None

            current_status = matched.get("status")
            if current_status == "revoked" or matched.get("revoked_at"):
                return "SESSION_REVOKED", None

            if current_status == "disconnected":
                return "SESSION_DISCONNECTED", None

            expires_at = _parse_iso(matched.get("expires_at"))
            if current_status == "expired" or (expires_at is not None and now >= expires_at):
                if matched.get("status") != "expired":
                    matched["status"] = "expired"
                    self._write_state(state)
                return "SESSION_EXPIRED", None

            return "OK", self._sanitize_session(matched)

    def record_heartbeat(
        self,
        *,
        session_id: str,
        hardware: dict[str, Any],
        now: datetime,
    ) -> dict[str, Any] | None:
        with self._lock:
            state = self._read_state()
            record = state["sessions"].get(session_id)
            if record is None:
                return None
            record["last_heartbeat"] = now.isoformat()
            record["status"] = "connected"
            record["hardware"] = hardware
            self._write_state(state)
            return self._sanitize_session(record)

    def disconnect_session(self, session_id: str, now: datetime) -> dict[str, Any] | None:
        with self._lock:
            state = self._read_state()
            record = state["sessions"].get(session_id)
            if record is None:
                return None
            if record.get("status") not in {"revoked", "expired"}:
                record["status"] = "disconnected"
                record["disconnected_at"] = now.isoformat()
                self._write_state(state)
            return self._sanitize_session(record)

    def revoke_session(self, session_id: str, now: datetime) -> dict[str, Any] | None:
        with self._lock:
            state = self._read_state()
            record = state["sessions"].get(session_id)
            if record is None:
                return None
            record["status"] = "revoked"
            record["revoked_at"] = now.isoformat()
            self._write_state(state)
            return self._sanitize_session(record)

    def revoke_active_sessions(
        self,
        *,
        provider: str | None = None,
        now: datetime,
    ) -> list[dict[str, Any]]:
        revoked: list[dict[str, Any]] = []
        with self._lock:
            state = self._read_state()
            changed = False
            for record in state["sessions"].values():
                if provider and record.get("provider") != provider:
                    continue
                if record.get("status") in {"connecting", "connected", "reconnecting"}:
                    record["status"] = "revoked"
                    record["revoked_at"] = now.isoformat()
                    revoked.append(self._sanitize_session(record))
                    changed = True
            if changed:
                self._write_state(state)
        return revoked

    def refresh_and_list_sessions(
        self,
        *,
        now: datetime,
        stale_after_seconds: int,
        disconnect_after_seconds: int,
    ) -> list[dict[str, Any]]:
        """Evaluate expiration & heartbeat staleness and return sanitized sessions newest-first."""
        with self._lock:
            state = self._read_state()
            changed = False
            results: list[dict[str, Any]] = []

            for record in state["sessions"].values():
                status_val = record.get("status")
                expires_at = _parse_iso(record.get("expires_at"))
                last_hb = _parse_iso(record.get("last_heartbeat"))

                if status_val in {"connecting", "connected", "reconnecting"}:
                    if expires_at is not None and now >= expires_at:
                        record["status"] = "expired"
                        changed = True
                    elif last_hb is not None:
                        age = (now - last_hb).total_seconds()
                        if age >= disconnect_after_seconds:
                            record["status"] = "disconnected"
                            record["disconnected_at"] = now.isoformat()
                            changed = True
                        elif age >= stale_after_seconds and status_val != "reconnecting":
                            record["status"] = "reconnecting"
                            changed = True

                results.append(self._sanitize_session(record))

            if changed:
                self._write_state(state)

        results.sort(key=lambda item: item.get("connected_at") or "", reverse=True)
        return results

    def count_waiting_pairings(
        self,
        *,
        now: datetime,
        provider: str | None = None,
    ) -> int:
        with self._lock:
            state = self._read_state()
            count = 0
            for record in state["pairing_tokens"].values():
                if record.get("used"):
                    continue
                if provider and record.get("provider") != provider:
                    continue
                expires_at = _parse_iso(record.get("expires_at"))
                if expires_at is not None and now < expires_at:
                    count += 1
            return count

    def has_recent_expired_pairing(
        self,
        *,
        now: datetime,
        provider: str | None = None,
    ) -> bool:
        with self._lock:
            state = self._read_state()
            for record in state["pairing_tokens"].values():
                if record.get("used"):
                    continue
                if provider and record.get("provider") != provider:
                    continue
                expires_at = _parse_iso(record.get("expires_at"))
                if expires_at is not None and now >= expires_at:
                    return True
            return False

    @staticmethod
    def _sanitize_pairing(record: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in record.items() if k != "token_hash"}

    @staticmethod
    def _sanitize_session(record: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in record.items() if k != "session_token_hash"}
