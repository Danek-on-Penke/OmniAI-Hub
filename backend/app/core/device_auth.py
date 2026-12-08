# ruff: noqa: RUF001
"""Personal profile, device pairing (6-digit code -> SHA-256 hashed device_token), and tunnel IP guards."""

from __future__ import annotations

import hashlib
import ipaddress
import secrets
import socket
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.core.database import AuditLogger, DatabaseManager
from app.core.models import (
    AuditSeverity,
    DeviceClaimResponse,
    DevicePairCodeResponse,
    PairedDeviceInfo,
    UserProfileResponse,
    UserProfileUpdateRequest,
    utc_now_iso,
)

PAIR_CODE_TTL_SECONDS = 300
MAX_FAILED_CLAIM_ATTEMPTS = 6
LOCKOUT_WINDOW_SECONDS = 300

_TAILSCALE_CGNAT_V4 = ipaddress.ip_network("100.64.0.0/10")
_RFC1918_10 = ipaddress.ip_network("10.0.0.0/8")
_RFC1918_172 = ipaddress.ip_network("172.16.0.0/12")
_RFC1918_192 = ipaddress.ip_network("192.168.0.0/16")
_TAILSCALE_IPV6_ULA = ipaddress.ip_network("fd7a:115c:a1e0::/48")


def _parse_ip(raw_ip: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    cleaned = raw_ip.strip().strip("[]")
    if "%" in cleaned:
        cleaned = cleaned.split("%", 1)[0]
    try:
        addr = ipaddress.ip_address(cleaned)
    except ValueError:
        return None
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return addr.ipv4_mapped
    return addr


def is_loopback_client(raw_ip: str | None) -> bool:
    """Return True strictly for local loopback callers (127.0.0.1, ::1, TestClient)."""
    if not raw_ip:
        return False
    low = raw_ip.strip().lower()
    if low in {"127.0.0.1", "::1", "localhost", "testclient"}:
        return True
    addr = _parse_ip(low)
    return bool(addr is not None and addr.is_loopback)


def is_tunnel_allowed_ip(raw_ip: str | None) -> bool:
    """Return True strictly for loopback, Tailscale CGNAT (100.64.0.0/10), or RFC1918 private LAN IPs."""
    if is_loopback_client(raw_ip):
        return True
    if not raw_ip:
        return False
    addr = _parse_ip(raw_ip)
    if addr is None:
        return False
    if isinstance(addr, ipaddress.IPv4Address):
        return bool(
            addr.is_loopback
            or addr in _TAILSCALE_CGNAT_V4
            or addr in _RFC1918_10
            or addr in _RFC1918_172
            or addr in _RFC1918_192
        )
    return bool(addr.is_loopback or addr in _TAILSCALE_IPV6_ULA)


def hash_device_token(raw_token: str) -> str:
    """Hash permanent device token via SHA-256 hex digest (raw token never saved in SQLite)."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _derive_initials(display_name: str) -> str:
    parts = [p for p in display_name.strip().split() if p]
    if not parts:
        return "OH"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[1][0]).upper()


def detect_tunnel_host_hints() -> list[str]:
    """Enumerate local Tailscale and private LAN IPv4 addresses bound to this PC."""
    tailscale_ips: list[str] = []
    lan_ips: list[str] = []
    seen: set[str] = set()
    try:
        hostname = socket.gethostname()
        infos = socket.getaddrinfo(hostname, None, family=socket.AF_INET)
    except OSError:
        infos = []
    for info in infos:
        ip_str = str(info[4][0])
        if ip_str in seen:
            continue
        addr = _parse_ip(ip_str)
        if not isinstance(addr, ipaddress.IPv4Address) or addr.is_loopback or addr.is_link_local:
            continue
        seen.add(ip_str)
        if addr in _TAILSCALE_CGNAT_V4:
            tailscale_ips.append(ip_str)
        elif addr in _RFC1918_10 or addr in _RFC1918_172 or addr in _RFC1918_192:
            lan_ips.append(ip_str)
    return [*tailscale_ips, *lan_ips]


@dataclass(slots=True)
class AuthenticatedDevice:
    device_id: str
    device_name: str


class DeviceAuthError(RuntimeError):
    """Base error for pairing/tunnel authorization issues."""

    def __init__(self, status_code: int, error_code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.message = message


class DeviceAuthService:
    """Manages owner profile, 6-digit pairing codes (localhost-only issue), and paired device tokens."""

    def __init__(
        self,
        *,
        db: DatabaseManager,
        audit: AuditLogger,
        allow_tunnel: bool,
        port: int,
    ) -> None:
        self._db = db
        self._audit = audit
        self._allow_tunnel = allow_tunnel
        self._port = port
        self._lock = threading.RLock()
        self._pending_codes: dict[str, tuple[float, str]] = {}  # code -> (expires_monotonic, expires_iso)
        self._failed_attempts: list[float] = []

    def _prune_expired_locked(self, now_mono: float) -> None:
        expired = [code for code, (exp_m, _) in self._pending_codes.items() if exp_m <= now_mono]
        for code in expired:
            self._pending_codes.pop(code, None)
        cutoff = now_mono - LOCKOUT_WINDOW_SECONDS
        self._failed_attempts = [ts for ts in self._failed_attempts if ts >= cutoff]

    async def get_profile(self) -> UserProfileResponse:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute("SELECT * FROM user_profile WHERE id = 'owner';")
            row = await cur.fetchone()
            await cur.close()
        finally:
            await conn.close()

        default_node = socket.gethostname().strip() or "Домашний ПК"
        if row is None:
            return UserProfileResponse(
                display_name="Пользователь",
                avatar_initials="OH",
                node_name=default_node,
                remote_access_enabled=self._allow_tunnel,
                allow_tunnel=self._allow_tunnel,
                tailscale_hints=detect_tunnel_host_hints(),
                updated_at=utc_now_iso(),
            )
        remote_flag = bool(row["remote_access_enabled"])
        return UserProfileResponse(
            display_name=str(row["display_name"]),
            avatar_initials=str(row["avatar_initials"]),
            node_name=str(row["node_name"]),
            remote_access_enabled=remote_flag,
            allow_tunnel=self._allow_tunnel,
            tailscale_hints=detect_tunnel_host_hints(),
            updated_at=str(row["updated_at"]),
        )

    async def ensure_tunnel_boot_state(self) -> None:
        """If gateway booted with --allow-tunnel, mark remote_access_enabled=1 unless explicitly configured."""
        if not self._allow_tunnel:
            return
        conn = await self._db.open_connection()
        try:
            await conn.execute(
                "UPDATE user_profile SET remote_access_enabled = 1, updated_at = ? WHERE id = 'owner';",
                (utc_now_iso(),),
            )
            await conn.commit()
        finally:
            await conn.close()

    async def is_remote_access_allowed(self) -> bool:
        """Return True only if tunnel mode was enabled at launch AND owner has not toggled it off."""
        if not self._allow_tunnel:
            return False
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT remote_access_enabled FROM user_profile WHERE id = 'owner';"
            )
            row = await cur.fetchone()
            await cur.close()
        finally:
            await conn.close()
        if row is None:
            return True
        return bool(row["remote_access_enabled"])

    async def update_profile(self, body: UserProfileUpdateRequest) -> UserProfileResponse:
        current = await self.get_profile()
        next_name = body.display_name.strip() if body.display_name is not None else current.display_name
        if body.avatar_initials is not None:
            next_initials = body.avatar_initials.strip().upper()[:4] or "OH"
        elif body.display_name is not None:
            next_initials = _derive_initials(next_name)
        else:
            next_initials = current.avatar_initials
        next_node = body.node_name.strip() if body.node_name is not None else current.node_name
        next_remote = (
            body.remote_access_enabled
            if body.remote_access_enabled is not None
            else current.remote_access_enabled
        )
        now = utc_now_iso()

        conn = await self._db.open_connection()
        try:
            await conn.execute(
                """
                UPDATE user_profile
                SET display_name = ?,
                    avatar_initials = ?,
                    node_name = ?,
                    remote_access_enabled = ?,
                    updated_at = ?
                WHERE id = 'owner';
                """,
                (next_name, next_initials, next_node, 1 if next_remote else 0, now),
            )
            await conn.commit()
        finally:
            await conn.close()

        return await self.get_profile()

    async def issue_pair_code(self, client_ip: str | None) -> DevicePairCodeResponse:
        if not is_loopback_client(client_ip):
            await self._audit.log_event(
                event_type="DEVICE_PAIR_FORBIDDEN",
                actor="device_auth",
                severity=AuditSeverity.SECURITY_BLOCK,
                payload={"client_ip": client_ip or "unknown"},
            )
            raise DeviceAuthError(
                403,
                "LOCALHOST_ONLY",
                "Генерация кода сопряжения разрешена только с физического localhost этого ПК.",
            )

        code = f"{secrets.randbelow(1_000_000):06d}"
        expires_mono = time.monotonic() + PAIR_CODE_TTL_SECONDS
        expires_iso = (datetime.now(tz=UTC) + timedelta(seconds=PAIR_CODE_TTL_SECONDS)).isoformat()

        with self._lock:
            self._prune_expired_locked(time.monotonic())
            self._pending_codes[code] = (expires_mono, expires_iso)

        profile = await self.get_profile()
        await self._audit.log_event(
            event_type="DEVICE_PAIR_CODE_ISSUED",
            actor="owner",
            severity=AuditSeverity.INFO,
            payload={"ttl_seconds": PAIR_CODE_TTL_SECONDS},
        )
        return DevicePairCodeResponse(
            pairing_code=code,
            expires_at=expires_iso,
            ttl_seconds=PAIR_CODE_TTL_SECONDS,
            node_name=profile.node_name,
            host_hints=detect_tunnel_host_hints(),
            port=self._port,
        )

    async def claim_pair_code(
        self,
        *,
        pairing_code: str,
        device_name: str,
        client_ip: str | None,
    ) -> DeviceClaimResponse:
        clean_code = pairing_code.strip()
        clean_name = device_name.strip()[:80]
        now_mono = time.monotonic()

        with self._lock:
            self._prune_expired_locked(now_mono)
            if len(self._failed_attempts) >= MAX_FAILED_CLAIM_ATTEMPTS:
                raise DeviceAuthError(
                    429,
                    "PAIR_CODE_LOCKED",
                    "Слишком много неверных попыток сопряжения. Повторите позже.",
                )
            matched = self._pending_codes.pop(clean_code, None)
            if matched is None:
                self._failed_attempts.append(now_mono)

        if matched is None:
            await self._audit.log_event(
                event_type="DEVICE_PAIR_FAILED",
                actor="device_auth",
                severity=AuditSeverity.SECURITY_BLOCK,
                payload={"reason": "invalid_or_expired_code", "client_ip": client_ip or "unknown"},
            )
            raise DeviceAuthError(
                401,
                "INVALID_PAIRING_CODE",
                "Код сопряжения неверный или истёк.",
            )

        raw_token = f"omni_dev_{secrets.token_urlsafe(32)}"
        token_hash = hash_device_token(raw_token)
        device_id = f"dev_{uuid4().hex[:12]}"
        now = utc_now_iso()

        conn = await self._db.open_connection()
        try:
            await conn.execute(
                """
                INSERT INTO paired_devices (id, device_name, token_hash, created_at, last_seen_at, last_ip, revoked_at)
                VALUES (?, ?, ?, ?, ?, ?, NULL);
                """,
                (device_id, clean_name, token_hash, now, now, client_ip),
            )
            await conn.commit()
        finally:
            await conn.close()

        profile = await self.get_profile()
        await self._audit.log_event(
            event_type="DEVICE_PAIRED",
            actor="device_auth",
            severity=AuditSeverity.INFO,
            target_type="paired_device",
            target_id=device_id,
            payload={"device_name": clean_name, "client_ip": client_ip or "unknown"},
        )
        return DeviceClaimResponse(
            device_id=device_id,
            device_name=clean_name,
            device_token=raw_token,
            node_name=profile.node_name,
            created_at=now,
        )

    async def authenticate_device_token(
        self,
        presented_token: str,
        *,
        client_ip: str | None,
    ) -> AuthenticatedDevice | None:
        if not presented_token:
            return None
        token_hash = hash_device_token(presented_token)
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                """
                SELECT id, device_name
                FROM paired_devices
                WHERE token_hash = ? AND revoked_at IS NULL
                LIMIT 1;
                """,
                (token_hash,),
            )
            row = await cur.fetchone()
            await cur.close()
            if row is None:
                return None
            await conn.execute(
                "UPDATE paired_devices SET last_seen_at = ?, last_ip = ? WHERE id = ?;",
                (utc_now_iso(), client_ip, str(row["id"])),
            )
            await conn.commit()
            return AuthenticatedDevice(
                device_id=str(row["id"]),
                device_name=str(row["device_name"]),
            )
        finally:
            await conn.close()

    async def list_devices(self) -> list[PairedDeviceInfo]:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                """
                SELECT id, device_name, created_at, last_seen_at, last_ip, revoked_at
                FROM paired_devices
                ORDER BY created_at DESC;
                """
            )
            rows = list(await cur.fetchall())
            await cur.close()
        finally:
            await conn.close()
        return [
            PairedDeviceInfo(
                id=str(r["id"]),
                device_name=str(r["device_name"]),
                created_at=str(r["created_at"]),
                last_seen_at=r["last_seen_at"],
                last_ip=r["last_ip"],
                revoked_at=r["revoked_at"],
                is_revoked=r["revoked_at"] is not None,
            )
            for r in rows
        ]

    async def revoke_device(self, device_id: str) -> bool:
        now = utc_now_iso()
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                """
                UPDATE paired_devices
                SET revoked_at = ?
                WHERE id = ? AND revoked_at IS NULL;
                """,
                (now, device_id),
            )
            await conn.commit()
            changed = cur.rowcount
            await cur.close()
        finally:
            await conn.close()
        if changed > 0:
            await self._audit.log_event(
                event_type="DEVICE_REVOKED",
                actor="owner",
                severity=AuditSeverity.WARN,
                target_type="paired_device",
                target_id=device_id,
                payload={"revoked_at": now},
            )
            return True
        return False
