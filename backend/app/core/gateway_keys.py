"""External OpenAI-compatible Gateway API Key management (SHA-256 hashed sk-omni-* keys)."""

from __future__ import annotations

import hashlib
import secrets
import time
from typing import Any, cast
from uuid import uuid4

from app.core.database import AuditLogger, DatabaseManager
from app.core.models import (
    AuditSeverity,
    GatewayDefaultProfile,
    GatewayKeyCreatedResponse,
    GatewayKeyCreateRequest,
    GatewayKeyInfo,
    utc_now_iso,
)
from app.core.security import SecretRedactor

GATEWAY_KEY_PREFIX = "sk-omni-"


def hash_gateway_api_key(raw_key: str) -> str:
    """Return hex SHA-256 digest of a raw sk-omni-* key."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


class GatewayKeyService:
    """Manages creation, SHA-256 authentication, revocation, RPM limits, and usage counters."""

    def __init__(
        self,
        db: DatabaseManager,
        audit: AuditLogger,
        redactor: SecretRedactor,
    ) -> None:
        self._db = db
        self._audit = audit
        self._redactor = redactor
        self._rpm_windows: dict[str, list[float]] = {}

    @staticmethod
    def _row_to_info(row: Any) -> GatewayKeyInfo:
        d = dict(row)
        revoked_at = str(d["revoked_at"]) if d.get("revoked_at") else None
        profile_raw = str(d.get("default_profile") or "balanced")
        allowed_profiles = {
            "auto",
            "eco",
            "max",
            "code",
            "balanced",
            "eco_first",
            "quality_first",
            "local_only",
        }
        eff_profile = cast(
            "GatewayDefaultProfile",
            profile_raw if profile_raw in allowed_profiles else "balanced",
        )
        return GatewayKeyInfo(
            id=str(d["id"]),
            name=str(d["name"]),
            key_prefix=str(d["key_prefix"]),
            default_profile=eff_profile,
            rpm_limit=int(d.get("rpm_limit") or 0),
            allow_web_bridge=bool(d.get("allow_web_bridge", 0)),
            total_requests=int(d.get("total_requests") or 0),
            total_tokens=int(d.get("total_tokens") or 0),
            last_used_at=str(d["last_used_at"]) if d.get("last_used_at") else None,
            created_at=str(d.get("created_at") or ""),
            revoked_at=revoked_at,
            is_revoked=revoked_at is not None,
        )

    async def create_key(self, req: GatewayKeyCreateRequest) -> GatewayKeyCreatedResponse:
        """Generate a one-time sk-omni-<random> key and persist only its SHA-256 hash."""
        key_id = uuid4().hex
        raw_key = f"{GATEWAY_KEY_PREFIX}{secrets.token_urlsafe(24)}"
        key_prefix = f"{raw_key[:13]}...{raw_key[-4:]}"
        key_hash = hash_gateway_api_key(raw_key)
        now_iso = utc_now_iso()
        clean_name = req.name.strip()

        self._redactor.register_secret(raw_key, hint=f"gateway_key:{key_id}")

        conn = await self._db.open_connection()
        try:
            await conn.execute(
                """
                INSERT INTO gateway_api_keys (
                    id, name, key_prefix, key_hash, default_profile,
                    rpm_limit, allow_web_bridge, total_requests, total_tokens,
                    last_used_at, created_at, revoked_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0, NULL, ?, NULL);
                """,
                (
                    key_id,
                    clean_name,
                    key_prefix,
                    key_hash,
                    req.default_profile,
                    int(req.rpm_limit),
                    1 if req.allow_web_bridge else 0,
                    now_iso,
                ),
            )
            await conn.commit()
        finally:
            await conn.close()

        await self._audit.log_event(
            event_type="GATEWAY_KEY_CREATED",
            actor="user",
            severity=AuditSeverity.INFO,
            target_type="gateway_api_key",
            target_id=key_id,
            payload={
                "name": clean_name,
                "key_prefix": key_prefix,
                "default_profile": req.default_profile,
                "rpm_limit": int(req.rpm_limit),
                "allow_web_bridge": bool(req.allow_web_bridge),
            },
        )

        return GatewayKeyCreatedResponse(
            id=key_id,
            name=clean_name,
            key_prefix=key_prefix,
            default_profile=req.default_profile,
            rpm_limit=int(req.rpm_limit),
            allow_web_bridge=bool(req.allow_web_bridge),
            total_requests=0,
            total_tokens=0,
            last_used_at=None,
            created_at=now_iso,
            revoked_at=None,
            is_revoked=False,
            api_key=raw_key,
        )

    async def list_keys(self) -> list[GatewayKeyInfo]:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                """
                SELECT * FROM gateway_api_keys
                ORDER BY (revoked_at IS NOT NULL) ASC, created_at DESC;
                """
            )
            rows = list(await cur.fetchall())
            await cur.close()
        finally:
            await conn.close()
        return [self._row_to_info(r) for r in rows]

    async def revoke_key(self, key_id: str) -> GatewayKeyInfo:
        now_iso = utc_now_iso()
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT * FROM gateway_api_keys WHERE id = ?;",
                (key_id,),
            )
            row = await cur.fetchone()
            await cur.close()
            if row is None:
                raise KeyError(f"Gateway key {key_id!r} not found")

            if row["revoked_at"] is None:
                await conn.execute(
                    "UPDATE gateway_api_keys SET revoked_at = ? WHERE id = ?;",
                    (now_iso, key_id),
                )
                await conn.commit()

            cur2 = await conn.execute(
                "SELECT * FROM gateway_api_keys WHERE id = ?;",
                (key_id,),
            )
            updated = await cur2.fetchone()
            await cur2.close()
        finally:
            await conn.close()

        self._rpm_windows.pop(key_id, None)
        info = self._row_to_info(updated)
        await self._audit.log_event(
            event_type="GATEWAY_KEY_REVOKED",
            actor="user",
            severity=AuditSeverity.WARN,
            target_type="gateway_api_key",
            target_id=key_id,
            payload={"name": info.name, "key_prefix": info.key_prefix},
        )
        return info

    async def authenticate_key(self, raw_token: str | None) -> GatewayKeyInfo | None:
        """Validate a Bearer sk-omni-* token against non-revoked SHA-256 hashes."""
        if not raw_token or not raw_token.startswith(GATEWAY_KEY_PREFIX) or len(raw_token) < 20:
            return None
        digest = hash_gateway_api_key(raw_token)
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT * FROM gateway_api_keys WHERE key_hash = ? AND revoked_at IS NULL;",
                (digest,),
            )
            row = await cur.fetchone()
            await cur.close()
        finally:
            await conn.close()

        if row is None:
            return None
        if not secrets.compare_digest(str(row["key_hash"]), digest):
            return None
        self._redactor.register_secret(raw_token, hint=f"gateway_key:{row['id']}")
        return self._row_to_info(row)

    def check_and_consume_rpm(self, key_info: GatewayKeyInfo) -> tuple[bool, int]:
        """Enforce sliding 60-second RPM quota per external client key."""
        if key_info.rpm_limit <= 0:
            return True, 0
        now = time.monotonic()
        cutoff = now - 60.0
        bucket = [ts for ts in self._rpm_windows.get(key_info.id, []) if ts > cutoff]
        if len(bucket) >= key_info.rpm_limit:
            oldest = bucket[0]
            retry_after = max(1, round(60.0 - (now - oldest)))
            self._rpm_windows[key_info.id] = bucket
            return False, retry_after
        bucket.append(now)
        self._rpm_windows[key_info.id] = bucket
        return True, 0

    async def record_key_usage(self, key_id: str, total_tokens: int) -> None:
        now_iso = utc_now_iso()
        safe_tokens = max(0, int(total_tokens))
        conn = await self._db.open_connection()
        try:
            await conn.execute(
                """
                UPDATE gateway_api_keys
                SET total_requests = total_requests + 1,
                    total_tokens = total_tokens + ?,
                    last_used_at = ?
                WHERE id = ?;
                """,
                (safe_tokens, now_iso, key_id),
            )
            await conn.commit()
        finally:
            await conn.close()
