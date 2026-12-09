"""Browser Smart-Handoff service: pairing ceremony, HMAC scoped tokens, WS broker, sessions, and Obsidian clipping."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from fastapi import WebSocket

from app.core.database import AuditLogger, DatabaseManager
from app.core.models import (
    AuditSeverity,
    HandoffClientInfo,
    HandoffReturnFormat,
    HandoffSessionCreateRequest,
    HandoffSessionItem,
    HandoffSessionStatus,
    HandoffTargetSite,
    HandoffTokenRequest,
    HandoffTokenResponse,
    PairingExchangeRequest,
    PairingExchangeResponse,
    PairingStartResponse,
    WsDirection,
    WsEventEnvelope,
    WsEventType,
    utc_now_iso,
)
from app.core.security import SafePathResolver, SecretRedactor, SecretVault
from app.memory.obsidian_indexer import ObsidianIndexerService

logger = logging.getLogger("omniai.handoff")

WsEmitCallback = Callable[[WsDirection, WsEventType, dict[str, Any]], Awaitable[Any]]

_PAIRING_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_PAIRING_TTL_SEC = 60
_MAX_PAIRING_FAILURES = 3
_SESSION_TTL_MIN = 30
_TOKEN_TTL_SEC = 24 * 3600

_TARGET_SITE_DEFAULTS: dict[HandoffTargetSite, tuple[str, HandoffReturnFormat]] = {
    HandoffTargetSite.CLAUDE_FREE: ("https://claude.ai/new", HandoffReturnFormat.MARKDOWN),
    HandoffTargetSite.GAMMA: ("https://gamma.app/create/paste", HandoffReturnFormat.PRESENTATION_URL),
    HandoffTargetSite.ALICE_AI: ("https://alice.yandex.ru/", HandoffReturnFormat.MARKDOWN),
    HandoffTargetSite.SUNO: ("https://suno.com/create", HandoffReturnFormat.AUDIO_URL),
}


class HandoffPairingError(PermissionError):
    """Raised when pairing code is invalid, expired, burned, or missing Origin."""


class HandoffAuthError(PermissionError):
    """Raised when HMAC signature, timestamp, nonce, or client state fails."""


class HandoffNotFoundError(KeyError):
    """Raised when a handoff client or session does not exist."""


class HandoffConflictError(ValueError):
    """Raised when a handoff session state transition is invalid."""


@dataclass(slots=True)
class _PendingPairing:
    code: str
    expires_monotonic: float
    expires_iso: str
    failures: int = 0


@dataclass(slots=True)
class HandoffTokenRecord:
    token: str
    client_id: str
    pinned_extension_id: str
    expires_monotonic: float
    expires_iso: str


def _slugify(raw: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z\u0410-\u042f\u0430-\u044f\u0401\u0451_\-]+", "-", raw.strip())
    cleaned = re.sub(r"-{2,}", "-", cleaned).strip("-_")
    return (cleaned or "web-clipping")[:75]


class HandoffService:
    """Manages Contour D browser extension pairing, scoped per-boot tokens, WS relay, and clipping."""

    def __init__(
        self,
        *,
        db: DatabaseManager,
        vault: SecretVault,
        redactor: SecretRedactor,
        audit: AuditLogger,
        ws_emit: WsEmitCallback | None = None,
        obsidian_indexer: ObsidianIndexerService | None = None,
        configured_pinned_extension_id: str = "omniai-hub-local-extension",
        protected_paths: list[str] | None = None,
    ) -> None:
        self._db = db
        self._vault = vault
        self._redactor = redactor
        self._audit = audit
        self._ws_emit = ws_emit
        self._obsidian = obsidian_indexer
        self._configured_pinned_ext_id = configured_pinned_extension_id
        self._protected_paths = protected_paths or []

        self._boot_id = uuid4().hex
        self._pending_pairings: dict[str, _PendingPairing] = {}
        self._active_tokens: dict[str, HandoffTokenRecord] = {}
        self._used_nonces: dict[str, float] = {}
        self._allowed_ext_ids: set[str] = set()
        if configured_pinned_extension_id:
            self._allowed_ext_ids.add(configured_pinned_extension_id)

        self._ext_sockets: dict[WebSocket, HandoffTokenRecord] = {}
        self._on_session_completed: Callable[[str, str, dict[str, Any]], Awaitable[Any]] | None = None
        self._on_web_bridge_event: (
            Callable[[str, str, dict[str, Any]], Awaitable[Any]] | None
        ) = None

    def set_pipeline_completion_callback(
        self,
        cb: Callable[[str, str, dict[str, Any]], Awaitable[Any]],
    ) -> None:
        self._on_session_completed = cb

    def set_web_bridge_event_callback(
        self,
        cb: Callable[[str, str, dict[str, Any]], Awaitable[Any]],
    ) -> None:
        self._on_web_bridge_event = cb

    def connected_client_count(self) -> int:
        return len(self._ext_sockets)

    async def broadcast_to_extensions(self, envelope: WsEventEnvelope) -> bool:
        """Push a WsEventEnvelope to all live MV3 extension WebSocket connections."""
        if not self._ext_sockets:
            return False
        encoded = envelope.model_dump_json()
        delivered = False
        for ws in list(self._ext_sockets):
            try:
                await ws.send_text(encoded)
                delivered = True
            except Exception:
                self._ext_sockets.pop(ws, None)
        return delivered

    @property
    def boot_id(self) -> str:
        return self._boot_id

    async def load_allowed_extensions(self) -> None:
        """Load non-revoked pinned_extension_id values from SQLite on boot."""
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT pinned_extension_id FROM handoff_clients WHERE is_revoked = 0;"
            )
            rows = list(await cur.fetchall())
            await cur.close()
        finally:
            await conn.close()

        allowed = {str(r["pinned_extension_id"]) for r in rows if r["pinned_extension_id"]}
        if self._configured_pinned_ext_id:
            allowed.add(self._configured_pinned_ext_id)
        self._allowed_ext_ids = allowed

    def is_extension_allowed(self, extension_id: str) -> bool:
        return extension_id in self._allowed_ext_ids

    def has_connected_client(self) -> bool:
        return len(self._ext_sockets) > 0

    def validate_handoff_token(self, token: str) -> HandoffTokenRecord | None:
        if not token:
            return None
        now_m = time.monotonic()
        for stored, rec in list(self._active_tokens.items()):
            if rec.expires_monotonic <= now_m:
                self._active_tokens.pop(stored, None)
                continue
            if secrets.compare_digest(token, stored):
                if rec.pinned_extension_id not in self._allowed_ext_ids:
                    return None
                return rec
        return None

    def _issue_scoped_token(self, client_id: str, pinned_extension_id: str) -> HandoffTokenRecord:
        token = f"hnd_{secrets.token_urlsafe(32)}"
        self._redactor.register_secret(token, hint=f"handoff_token:{client_id[:8]}")
        expires_m = time.monotonic() + _TOKEN_TTL_SEC
        expires_iso = (
            (datetime.now(tz=UTC) + timedelta(seconds=_TOKEN_TTL_SEC))
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )
        rec = HandoffTokenRecord(
            token=token,
            client_id=client_id,
            pinned_extension_id=pinned_extension_id,
            expires_monotonic=expires_m,
            expires_iso=expires_iso,
        )
        self._active_tokens[token] = rec
        return rec

    def _purge_expired_pairings(self) -> None:
        now_m = time.monotonic()
        for code, p in list(self._pending_pairings.items()):
            if p.expires_monotonic <= now_m:
                self._pending_pairings.pop(code, None)

    async def start_pairing(self, *, ttl_seconds: int = _PAIRING_TTL_SEC) -> PairingStartResponse:
        self._purge_expired_pairings()
        code = "".join(secrets.choice(_PAIRING_ALPHABET) for _ in range(8))
        expires_iso = (
            (datetime.now(tz=UTC) + timedelta(seconds=ttl_seconds))
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )
        self._pending_pairings[code] = _PendingPairing(
            code=code,
            expires_monotonic=time.monotonic() + ttl_seconds,
            expires_iso=expires_iso,
        )
        await self._audit.log_event(
            event_type="PAIRING_CREATED",
            actor="user",
            severity=AuditSeverity.INFO,
            payload={"ttl_seconds": ttl_seconds, "expires_at": expires_iso},
        )
        return PairingStartResponse(
            pairing_code=code,
            expires_at=expires_iso,
            ttl_seconds=ttl_seconds,
        )

    async def exchange_pairing(
        self,
        req: PairingExchangeRequest,
        *,
        origin_extension_id: str | None,
    ) -> PairingExchangeResponse:
        self._purge_expired_pairings()
        if not origin_extension_id:
            await self._audit.log_event(
                event_type="AUTH_FAILURE",
                actor="handoff",
                severity=AuditSeverity.SECURITY_BLOCK,
                payload={"reason": "missing_extension_origin_for_pairing"},
            )
            raise HandoffPairingError(
                "Pairing exchange requires Origin: chrome-extension://<extension_id>."
            )

        submitted_code = req.pairing_code.strip().upper()
        matched: _PendingPairing | None = None
        for code, pending in list(self._pending_pairings.items()):
            if secrets.compare_digest(submitted_code, code):
                matched = pending
                break

        if matched is None:
            # Increment failure count on active pairings and burn after 3 invalid tries
            for code, pending in list(self._pending_pairings.items()):
                pending.failures += 1
                if pending.failures >= _MAX_PAIRING_FAILURES:
                    self._pending_pairings.pop(code, None)
            await self._audit.log_event(
                event_type="AUTH_FAILURE",
                actor="handoff",
                severity=AuditSeverity.SECURITY_BLOCK,
                payload={"reason": "invalid_or_expired_pairing_code", "ext_id": origin_extension_id},
            )
            raise HandoffPairingError("Invalid or expired pairing code.")

        # One-time use: burn code immediately on valid match
        self._pending_pairings.pop(matched.code, None)

        secret_hash = hashlib.sha256(req.client_secret.encode("utf-8")).hexdigest()
        self._redactor.register_secret(req.client_secret, hint="handoff_client_secret")
        now = utc_now_iso()

        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT id FROM handoff_clients WHERE pinned_extension_id = ?;",
                (origin_extension_id,),
            )
            existing = await cur.fetchone()
            await cur.close()
            if existing is not None:
                client_id = str(existing["id"])
                await conn.execute(
                    """
                    UPDATE handoff_clients
                    SET name = ?, secret_hash = ?, is_revoked = 0, last_seen_at = ?
                    WHERE id = ?;
                    """,
                    (req.client_name.strip(), secret_hash, now, client_id),
                )
            else:
                client_id = uuid4().hex
                await conn.execute(
                    """
                    INSERT INTO handoff_clients (
                        id, name, pinned_extension_id, secret_hash, is_revoked, last_seen_at, created_at
                    ) VALUES (?, ?, ?, ?, 0, ?, ?);
                    """,
                    (client_id, req.client_name.strip(), origin_extension_id, secret_hash, now, now),
                )
            await conn.commit()
        finally:
            await conn.close()

        # Store raw client_secret strictly in keyring (never SQLite) for Phase 2 HMAC verification
        with suppress(Exception):
            self._vault.set_secret(f"handoff:{client_id}", req.client_secret)

        self._allowed_ext_ids.add(origin_extension_id)
        token_rec = self._issue_scoped_token(client_id, origin_extension_id)

        await self._audit.log_event(
            event_type="PAIRING_COMPLETED",
            actor="extension",
            severity=AuditSeverity.INFO,
            target_type="handoff_client",
            target_id=client_id,
            payload={"pinned_extension_id": origin_extension_id, "name": req.client_name.strip()},
        )
        return PairingExchangeResponse(
            client_id=client_id,
            pinned_extension_id=origin_extension_id,
            handoff_bearer_token=token_rec.token,
            boot_id=self._boot_id,
            expires_at=token_rec.expires_iso,
        )

    async def issue_handoff_token(
        self,
        req: HandoffTokenRequest,
        *,
        origin_extension_id: str | None,
    ) -> HandoffTokenResponse:
        now_unix = int(time.time())
        if abs(now_unix - req.timestamp) > 60:
            await self._audit.log_event(
                event_type="AUTH_FAILURE",
                actor="extension",
                severity=AuditSeverity.SECURITY_BLOCK,
                target_type="handoff_client",
                target_id=req.client_id,
                payload={"reason": "hmac_timestamp_out_of_window"},
            )
            raise HandoffAuthError("Timestamp outside +-60s window.")

        # Purge stale nonces older than 120s
        now_m = time.monotonic()
        for nk, exp_m in list(self._used_nonces.items()):
            if exp_m <= now_m:
                self._used_nonces.pop(nk, None)

        nonce_key = f"{req.client_id}:{req.nonce}"
        if nonce_key in self._used_nonces:
            await self._audit.log_event(
                event_type="AUTH_FAILURE",
                actor="extension",
                severity=AuditSeverity.SECURITY_BLOCK,
                target_type="handoff_client",
                target_id=req.client_id,
                payload={"reason": "nonce_replay_detected"},
            )
            raise HandoffAuthError("Nonce already used.")

        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT * FROM handoff_clients WHERE id = ?;",
                (req.client_id,),
            )
            row = await cur.fetchone()
            await cur.close()
        finally:
            await conn.close()

        if row is None or bool(row["is_revoked"]):
            raise HandoffAuthError("Unknown or revoked handoff client.")

        pinned_id = str(row["pinned_extension_id"])
        if origin_extension_id and origin_extension_id != pinned_id:
            await self._audit.log_event(
                event_type="ORIGIN_BLOCKED",
                actor="extension",
                severity=AuditSeverity.SECURITY_BLOCK,
                target_type="handoff_client",
                target_id=req.client_id,
                payload={"expected_ext_id": pinned_id, "actual_ext_id": origin_extension_id},
            )
            raise HandoffAuthError("Extension Origin does not match pinned_extension_id.")

        secret_val = self._vault.get_secret(f"handoff:{req.client_id}")
        if not secret_val:
            raise HandoffAuthError("Client secret unavailable in keyring; please re-pair extension.")

        message = f"{req.client_id}:{req.timestamp}:{req.nonce}".encode()
        expected_sig = hmac.new(
            secret_val.encode("utf-8"),
            message,
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(expected_sig, req.signature_hmac.strip().lower()):
            await self._audit.log_event(
                event_type="AUTH_FAILURE",
                actor="extension",
                severity=AuditSeverity.SECURITY_BLOCK,
                target_type="handoff_client",
                target_id=req.client_id,
                payload={"reason": "invalid_hmac_signature"},
            )
            raise HandoffAuthError("Invalid HMAC signature.")

        self._used_nonces[nonce_key] = now_m + 120.0
        now_iso = utc_now_iso()
        conn2 = await self._db.open_connection()
        try:
            await conn2.execute(
                "UPDATE handoff_clients SET last_seen_at = ? WHERE id = ?;",
                (now_iso, req.client_id),
            )
            await conn2.commit()
        finally:
            await conn2.close()

        rec = self._issue_scoped_token(req.client_id, pinned_id)
        return HandoffTokenResponse(
            handoff_bearer_token=rec.token,
            boot_id=self._boot_id,
            expires_at=rec.expires_iso,
        )

    async def list_clients(self) -> list[HandoffClientInfo]:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT * FROM handoff_clients ORDER BY created_at DESC;"
            )
            rows = list(await cur.fetchall())
            await cur.close()
        finally:
            await conn.close()
        return [
            HandoffClientInfo(
                id=str(r["id"]),
                name=str(r["name"]),
                pinned_extension_id=str(r["pinned_extension_id"]),
                is_revoked=bool(r["is_revoked"]),
                last_seen_at=r["last_seen_at"],
                created_at=str(r["created_at"]),
            )
            for r in rows
        ]

    async def revoke_client(self, client_id: str) -> bool:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT pinned_extension_id FROM handoff_clients WHERE id = ?;",
                (client_id,),
            )
            row = await cur.fetchone()
            await cur.close()
            if row is None:
                return False
            pinned_id = str(row["pinned_extension_id"])
            await conn.execute(
                "UPDATE handoff_clients SET is_revoked = 1 WHERE id = ?;",
                (client_id,),
            )
            await conn.commit()
        finally:
            await conn.close()

        with suppress(Exception):
            self._vault.delete_secret(f"handoff:{client_id}")

        for tok, rec in list(self._active_tokens.items()):
            if rec.client_id == client_id:
                self._active_tokens.pop(tok, None)

        for ws, rec in list(self._ext_sockets.items()):
            if rec.client_id == client_id:
                self._ext_sockets.pop(ws, None)
                with suppress(Exception):
                    await ws.close(code=4403, reason="Client revoked")

        if pinned_id != self._configured_pinned_ext_id:
            self._allowed_ext_ids.discard(pinned_id)
        await self.load_allowed_extensions()

        await self._audit.log_event(
            event_type="HANDOFF_CLIENT_REVOKED",
            actor="user",
            severity=AuditSeverity.WARN,
            target_type="handoff_client",
            target_id=client_id,
            payload={"pinned_extension_id": pinned_id},
        )
        return True

    @staticmethod
    def _row_to_session(row: Any) -> HandoffSessionItem:
        return HandoffSessionItem(
            id=str(row["id"]),
            client_id=row["client_id"],
            conversation_id=row["conversation_id"],
            pipeline_run_id=row["pipeline_run_id"],
            target_site=HandoffTargetSite(str(row["target_site"])),
            target_url=str(row["target_url"]),
            status=HandoffSessionStatus(str(row["status"])),
            payload=json.loads(str(row["payload_json"] or "{}")),
            result=json.loads(str(row["result_json"] or "{}")),
            fallback_clipboard=bool(row["fallback_clipboard"]),
            expires_at=str(row["expires_at"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            completed_at=row["completed_at"],
        )

    async def _emit_ui_handoff_status(
        self,
        session_id: str,
        status: HandoffSessionStatus,
        detail: str = "",
    ) -> None:
        if self._ws_emit is not None:
            await self._ws_emit(
                WsDirection.SERVER_TO_CLIENT,
                WsEventType.HANDOFF_STATUS,
                {
                    "session_id": session_id,
                    "status": status.value,
                    "detail": detail,
                },
            )

    async def _push_dispatch_to_extensions(self, session: HandoffSessionItem) -> bool:
        if not self._ext_sockets:
            return False
        _, ret_fmt = _TARGET_SITE_DEFAULTS[session.target_site]
        envelope = WsEventEnvelope(
            seq=0,
            direction=WsDirection.SERVER_TO_CLIENT,
            event_type=WsEventType.HANDOFF_DISPATCH,
            payload={
                "session_id": session.id,
                "target_site": session.target_site.value,
                "target_url": session.target_url,
                "payload": self._redactor.redact_obj(session.payload),
                "return_format": ret_fmt.value,
            },
        )
        encoded = envelope.model_dump_json()
        delivered = False
        for ws in list(self._ext_sockets):
            try:
                await ws.send_text(encoded)
                delivered = True
            except Exception:
                self._ext_sockets.pop(ws, None)
        return delivered

    async def create_session(
        self,
        *,
        target_site: HandoffTargetSite,
        conversation_id: str | None = None,
        pipeline_run_id: str | None = None,
        target_url: str | None = None,
        payload: dict[str, Any] | None = None,
        client_id: str | None = None,
    ) -> HandoffSessionItem:
        default_url, _ = _TARGET_SITE_DEFAULTS[target_site]
        resolved_url = (target_url or default_url).strip()
        session_id = uuid4().hex
        now_dt = datetime.now(tz=UTC)
        now_iso = now_dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")
        expires_iso = (
            (now_dt + timedelta(minutes=_SESSION_TTL_MIN))
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )
        safe_payload = self._redactor.redact_obj(payload or {})

        conn = await self._db.open_connection()
        try:
            await conn.execute(
                """
                INSERT INTO handoff_sessions (
                    id, client_id, conversation_id, pipeline_run_id, target_site, target_url,
                    status, payload_json, result_json, fallback_clipboard, expires_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '{}', 0, ?, ?, ?);
                """,
                (
                    session_id,
                    client_id,
                    conversation_id,
                    pipeline_run_id,
                    target_site.value,
                    resolved_url,
                    HandoffSessionStatus.CREATED.value,
                    json.dumps(safe_payload, ensure_ascii=False),
                    expires_iso,
                    now_iso,
                    now_iso,
                ),
            )
            await conn.commit()
        finally:
            await conn.close()

        session = await self.get_session(session_id)
        assert session is not None
        dispatched = await self._push_dispatch_to_extensions(session)
        if dispatched:
            session = await self.update_session_status(
                session_id,
                HandoffSessionStatus.DISPATCHED,
                detail="Dispatched to connected MV3 extension",
            )
        else:
            await self._emit_ui_handoff_status(
                session_id,
                HandoffSessionStatus.CREATED,
                detail="Session queued; waiting for MV3 extension connection",
            )

        await self._audit.log_event(
            event_type="HANDOFF_DISPATCHED",
            actor="handoff_broker",
            severity=AuditSeverity.INFO,
            target_type="handoff_session",
            target_id=session_id,
            payload={"target_site": target_site.value, "dispatched": dispatched},
        )
        return session

    async def create_session_from_request(self, req: HandoffSessionCreateRequest) -> HandoffSessionItem:
        return await self.create_session(
            target_site=req.target_site,
            conversation_id=req.conversation_id,
            pipeline_run_id=req.pipeline_run_id,
            target_url=req.target_url,
            payload=req.payload,
        )

    async def list_sessions(
        self,
        *,
        status: HandoffSessionStatus | None = None,
        limit: int = 50,
    ) -> list[HandoffSessionItem]:
        conn = await self._db.open_connection()
        try:
            if status is not None:
                cur = await conn.execute(
                    "SELECT * FROM handoff_sessions WHERE status = ? ORDER BY created_at DESC LIMIT ?;",
                    (status.value, limit),
                )
            else:
                cur = await conn.execute(
                    "SELECT * FROM handoff_sessions ORDER BY created_at DESC LIMIT ?;",
                    (limit,),
                )
            rows = list(await cur.fetchall())
            await cur.close()
            return [self._row_to_session(r) for r in rows]
        finally:
            await conn.close()

    async def get_session(self, session_id: str) -> HandoffSessionItem | None:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT * FROM handoff_sessions WHERE id = ?;",
                (session_id,),
            )
            row = await cur.fetchone()
            await cur.close()
            return self._row_to_session(row) if row is not None else None
        finally:
            await conn.close()

    async def update_session_status(
        self,
        session_id: str,
        new_status: HandoffSessionStatus,
        *,
        detail: str = "",
        client_id: str | None = None,
        fallback_clipboard: bool | None = None,
    ) -> HandoffSessionItem:
        existing = await self.get_session(session_id)
        if existing is None:
            raise HandoffNotFoundError(f"Handoff session {session_id!r} not found")

        now = utc_now_iso()
        conn = await self._db.open_connection()
        try:
            await conn.execute(
                """
                UPDATE handoff_sessions
                SET status = ?,
                    client_id = COALESCE(?, client_id),
                    fallback_clipboard = COALESCE(?, fallback_clipboard),
                    updated_at = ?
                WHERE id = ?;
                """,
                (
                    new_status.value,
                    client_id,
                    (1 if fallback_clipboard else 0) if fallback_clipboard is not None else None,
                    now,
                    session_id,
                ),
            )
            await conn.commit()
        finally:
            await conn.close()

        await self._emit_ui_handoff_status(session_id, new_status, detail=detail)
        updated = await self.get_session(session_id)
        assert updated is not None
        return updated

    async def submit_session_result(
        self,
        session_id: str,
        *,
        result: dict[str, Any],
        fallback_clipboard: bool = False,
        client_id: str | None = None,
    ) -> HandoffSessionItem:
        existing = await self.get_session(session_id)
        if existing is None:
            raise HandoffNotFoundError(f"Handoff session {session_id!r} not found")
        if existing.status in {HandoffSessionStatus.CANCELLED, HandoffSessionStatus.EXPIRED}:
            raise HandoffConflictError(
                f"Cannot submit result for {existing.status.value} session {session_id!r}."
            )

        safe_result = self._redactor.redact_obj(result)
        now = utc_now_iso()
        conn = await self._db.open_connection()
        try:
            await conn.execute(
                """
                UPDATE handoff_sessions
                SET status = ?,
                    client_id = COALESCE(?, client_id),
                    result_json = ?,
                    fallback_clipboard = ?,
                    updated_at = ?,
                    completed_at = ?
                WHERE id = ?;
                """,
                (
                    HandoffSessionStatus.COMPLETED.value,
                    client_id,
                    json.dumps(safe_result, ensure_ascii=False),
                    1 if fallback_clipboard else 0,
                    now,
                    now,
                    session_id,
                ),
            )
            await conn.commit()
        finally:
            await conn.close()

        if self._ws_emit is not None:
            await self._ws_emit(
                WsDirection.SERVER_TO_CLIENT,
                WsEventType.HANDOFF_CAPTURE,
                {
                    "session_id": session_id,
                    "captured_at": now,
                    "fallback_clipboard": fallback_clipboard,
                    "result": safe_result,
                },
            )
            await self._emit_ui_handoff_status(
                session_id,
                HandoffSessionStatus.COMPLETED,
                detail="Result captured and persisted",
            )

        if existing.pipeline_run_id and self._on_session_completed is not None:
            await self._on_session_completed(existing.pipeline_run_id, session_id, safe_result)

        await self._audit.log_event(
            event_type="HANDOFF_CAPTURED",
            actor="extension",
            severity=AuditSeverity.INFO,
            target_type="handoff_session",
            target_id=session_id,
            payload={"fallback_clipboard": fallback_clipboard},
        )
        updated = await self.get_session(session_id)
        assert updated is not None
        return updated

    async def cancel_session(self, session_id: str) -> HandoffSessionItem:
        existing = await self.get_session(session_id)
        if existing is None:
            raise HandoffNotFoundError(f"Handoff session {session_id!r} not found")
        now = utc_now_iso()
        conn = await self._db.open_connection()
        try:
            await conn.execute(
                "UPDATE handoff_sessions SET status = ?, updated_at = ?, completed_at = ? WHERE id = ?;",
                (HandoffSessionStatus.CANCELLED.value, now, now, session_id),
            )
            await conn.commit()
        finally:
            await conn.close()
        await self._emit_ui_handoff_status(
            session_id,
            HandoffSessionStatus.CANCELLED,
            detail="Cancelled by user",
        )
        updated = await self.get_session(session_id)
        assert updated is not None
        return updated

    async def save_clip_to_obsidian(
        self,
        *,
        title: str | None,
        url: str | None,
        selected_text: str | None,
        page_excerpt: str | None,
        tags: list[str],
        folder: str,
    ) -> str:
        if self._obsidian is None or self._obsidian.vault_path is None:
            raise ValueError("Obsidian Vault is not configured in OmniAI Hub.")

        vault_resolver = SafePathResolver(
            base_dir=self._obsidian.vault_path,
            protected_paths=self._protected_paths or (),
        )
        clean_title = (title or url or "Browser Clipping").strip()[:120]
        clean_folder = folder.replace("\\", "/").strip("/") or "Clippings"
        slug = _slugify(clean_title)
        rel_target = f"{clean_folder}/{slug}.md"
        dest_path = vault_resolver.resolve(rel_target)
        if dest_path.exists():
            rel_target = f"{clean_folder}/{slug}-{uuid4().hex[:6]}.md"
            dest_path = vault_resolver.resolve(rel_target)

        dest_path.parent.mkdir(parents=True, exist_ok=True)
        body_text = (selected_text or page_excerpt or "").strip()
        if not body_text:
            raise ValueError("Nothing to save: selected_text and page_excerpt are both empty.")

        all_tags = list(dict.fromkeys(["web-clipping", *(t.strip() for t in tags if t.strip())]))
        content = (
            "---\n"
            f"title: {json.dumps(clean_title, ensure_ascii=False)}\n"
            "type: web_clipping\n"
            f"source_url: {json.dumps(url or '', ensure_ascii=False)}\n"
            f"tags: {json.dumps(all_tags, ensure_ascii=False)}\n"
            f"created: {utc_now_iso()}\n"
            "---\n\n"
            f"# {clean_title}\n\n"
            + (f"> Источник: {url}\n\n" if url else "")
            + f"{self._redactor.redact(body_text)}\n"
        )
        dest_path.write_text(content, encoding="utf-8")
        rel_posix = dest_path.relative_to(self._obsidian.vault_path).as_posix()
        await self._obsidian.reindex_all(full=False)

        await self._audit.log_event(
            event_type="OBSIDIAN_NOTE_WRITTEN",
            actor="extension",
            severity=AuditSeverity.INFO,
            target_type="obsidian_note",
            target_id=rel_posix,
            payload={"url": url or "", "title": clean_title},
        )
        return rel_posix

    async def register_extension_ws(self, ws: WebSocket, token_rec: HandoffTokenRecord) -> None:
        await ws.accept()
        self._ext_sockets[ws] = token_rec
        now = utc_now_iso()
        conn = await self._db.open_connection()
        try:
            await conn.execute(
                "UPDATE handoff_clients SET last_seen_at = ? WHERE id = ?;",
                (now, token_rec.client_id),
            )
            await conn.commit()
        finally:
            await conn.close()

        # Re-dispatch any pending CREATED / DISPATCHED sessions on reconnect
        active = await self.list_sessions(limit=20)
        for sess in active:
            if sess.status in {HandoffSessionStatus.CREATED, HandoffSessionStatus.DISPATCHED}:
                await self._push_dispatch_to_extensions(sess)
                if sess.status == HandoffSessionStatus.CREATED:
                    await self.update_session_status(
                        sess.id,
                        HandoffSessionStatus.DISPATCHED,
                        detail="Dispatched upon extension reconnect",
                        client_id=token_rec.client_id,
                    )

    async def unregister_extension_ws(self, ws: WebSocket) -> None:
        self._ext_sockets.pop(ws, None)

    async def handle_extension_ws_message(
        self,
        ws: WebSocket,
        raw_text: str,
    ) -> None:
        rec = self._ext_sockets.get(ws)
        if rec is None:
            return
        try:
            msg = json.loads(raw_text)
        except json.JSONDecodeError:
            return
        if not isinstance(msg, dict):
            return
        evt_type = msg.get("event_type")
        payload = msg.get("payload")
        if not isinstance(payload, dict):
            return

        if evt_type == WsEventType.HANDOFF_STATUS.value:
            sid = payload.get("session_id")
            raw_st = payload.get("status")
            detail = str(payload.get("detail") or "")
            if isinstance(sid, str) and isinstance(raw_st, str):
                with suppress(ValueError, HandoffNotFoundError):
                    st = HandoffSessionStatus(raw_st)
                    await self.update_session_status(
                        sid,
                        st,
                        detail=detail,
                        client_id=rec.client_id,
                    )
        elif evt_type == WsEventType.HANDOFF_CAPTURE.value:
            sid = payload.get("session_id")
            result = payload.get("result")
            fb_clip = bool(payload.get("fallback_clipboard", False))
            if isinstance(sid, str) and isinstance(result, dict):
                with suppress(HandoffNotFoundError, HandoffConflictError):
                    await self.submit_session_result(
                        sid,
                        result=result,
                        fallback_clipboard=fb_clip,
                        client_id=rec.client_id,
                    )
        elif (
            isinstance(evt_type, str)
            and evt_type.startswith("web_bridge.")
            and self._on_web_bridge_event is not None
        ):
            await self._on_web_bridge_event(rec.client_id, evt_type, payload)

    async def shutdown(self) -> None:
        for ws in list(self._ext_sockets):
            with suppress(Exception):
                await ws.close(code=1001)
        self._ext_sockets.clear()
