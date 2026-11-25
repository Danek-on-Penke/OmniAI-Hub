"""Pure ASGI Host header, Origin policy, and per-boot Bearer authentication middleware."""

from __future__ import annotations

import json
import secrets
from typing import Any
from urllib.parse import parse_qs

from app.api.deps import AppContainer
from app.core.models import AuditSeverity, ErrorResponse

ALLOWED_HOSTNAMES = frozenset({"127.0.0.1", "localhost", "::1"})

BEARER_EXEMPT_HTTP_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/v1/health"),
        ("POST", "/api/v1/auth/pairing/exchange"),
        ("POST", "/api/v1/auth/handoff-token"),
    }
)


def _get_header(headers: list[tuple[bytes, bytes]], name: str) -> str | None:
    target = name.lower().encode("ascii")
    for k, v in headers:
        if k.lower() == target:
            return v.decode("latin-1")
    return None


def _extract_hostname(host_header: str) -> str:
    val = host_header.strip().lower()
    if val.startswith("["):
        end = val.find("]")
        return val[1:end] if end != -1 else val
    if ":" in val:
        return val.split(":", 1)[0]
    return val


async def _send_http_error(
    send: Any,
    status_code: int,
    error_code: str,
    message: str,
) -> None:
    payload = ErrorResponse(error_code=error_code, message=message).model_dump_json().encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": status_code,
            "headers": [
                (b"content-type", b"application/json; charset=utf-8"),
                (b"content-length", str(len(payload)).encode("ascii")),
            ],
        }
    )
    await send({"type": "http.response.body", "body": payload})


async def _reject_ws(send: Any, scope: dict[str, Any], status_code: int, code: int, reason: str) -> None:
    extensions = scope.get("extensions") or {}
    if "websocket.http.response" in extensions:
        body = ErrorResponse(error_code=f"HTTP_{status_code}", message=reason).model_dump_json().encode("utf-8")
        await send(
            {
                "type": "websocket.http.response.start",
                "status": status_code,
                "headers": [
                    (b"content-type", b"application/json; charset=utf-8"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ],
            }
        )
        await send({"type": "websocket.http.response.body", "body": body})
        return
    await send({"type": "websocket.close", "code": code, "reason": reason[:120]})


class GatewaySecurityMiddleware:
    """Enforces loopback Host header, strict Origin policy, and per-boot Bearer token."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        scope_type = scope.get("type")
        if scope_type not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return

        app = scope.get("app")
        container: AppContainer | None = getattr(getattr(app, "state", None), "container", None)
        if container is None:
            await self.app(scope, receive, send)
            return

        headers: list[tuple[bytes, bytes]] = scope.get("headers") or []
        method = str(scope.get("method") or "GET").upper()
        path = str(scope.get("path") or "/")

        # 1. Host Header Check (anti-DNS-rebinding)
        host_header = _get_header(headers, "host")
        if host_header:
            hostname = _extract_hostname(host_header)
            if hostname not in ALLOWED_HOSTNAMES:
                await container.audit.log_event(
                    event_type="ORIGIN_BLOCKED",
                    actor="gateway_middleware",
                    severity=AuditSeverity.SECURITY_BLOCK,
                    payload={"reason": "invalid_host", "host": hostname, "path": path},
                )
                if scope_type == "http":
                    await _send_http_error(send, 403, "FORBIDDEN_HOST", f"Host {hostname!r} is forbidden.")
                else:
                    await _reject_ws(send, scope, 403, 4403, "Forbidden Host")
                return

        # 2. Strict Origin Policy (when Origin header is present, e.g. browser / WebView2)
        origin = _get_header(headers, "origin")
        if origin is not None and origin not in container.settings.allowed_origins:
            await container.audit.log_event(
                event_type="ORIGIN_BLOCKED",
                actor="gateway_middleware",
                severity=AuditSeverity.SECURITY_BLOCK,
                payload={"origin": origin, "path": path, "mode": container.settings.mode},
            )
            if scope_type == "http":
                await _send_http_error(send, 403, "ORIGIN_BLOCKED", f"Origin {origin!r} is not allowed.")
            else:
                await _reject_ws(send, scope, 403, 4403, "Origin blocked")
            return

        # Allow CORS preflight ONLY after Origin check passed!
        if scope_type == "http" and method == "OPTIONS":
            cors_headers = [
                (b"access-control-allow-methods", b"GET, POST, PUT, PATCH, DELETE, OPTIONS"),
                (b"access-control-allow-headers", b"Authorization, Content-Type"),
                (b"access-control-max-age", b"600"),
                (b"content-length", b"0"),
            ]
            if origin is not None:
                cors_headers.append((b"access-control-allow-origin", origin.encode("latin-1")))
                cors_headers.append((b"vary", b"Origin"))
            await send({"type": "http.response.start", "status": 204, "headers": cors_headers})
            await send({"type": "http.response.body", "body": b""})
            return

        # 3. Per-Boot Bearer Auth Check (except documented exempt routes)
        is_exempt = scope_type == "http" and (method, path) in BEARER_EXEMPT_HTTP_ROUTES
        if not is_exempt:
            auth_header = _get_header(headers, "authorization")
            presented_token: str | None = None
            if auth_header and auth_header.lower().startswith("bearer "):
                presented_token = auth_header[7:].strip()
            elif scope_type == "websocket":
                raw_qs = bytes(scope.get("query_string") or b"").decode("utf-8", errors="replace")
                qs = parse_qs(raw_qs)
                token_vals = qs.get("token")
                if token_vals:
                    presented_token = token_vals[0]

            expected_token = container.settings.boot_session_token
            if not presented_token or not secrets.compare_digest(presented_token, expected_token):
                await container.audit.log_event(
                    event_type="AUTH_FAILURE",
                    actor="gateway_middleware",
                    severity=AuditSeverity.SECURITY_BLOCK,
                    payload={"path": path, "method": method, "has_token": bool(presented_token)},
                )
                if scope_type == "http":
                    await _send_http_error(
                        send,
                        401,
                        "UNAUTHORIZED",
                        "Missing or invalid per-boot Bearer token.",
                    )
                else:
                    await _reject_ws(send, scope, 401, 4401, "Unauthorized")
                return

        # Inject CORS allow-origin header onto valid HTTP responses when Origin is allowed.
        if scope_type == "http" and origin is not None:
            async def send_with_cors(message: dict[str, Any]) -> None:
                if message.get("type") == "http.response.start":
                    existing = list(message.get("headers") or [])
                    existing.append((b"access-control-allow-origin", origin.encode("latin-1")))
                    existing.append((b"vary", b"Origin"))
                    message = {**message, "headers": existing}
                await send(message)

            await self.app(scope, receive, send_with_cors)
            return

        await self.app(scope, receive, send)


def parse_ws_message(raw_text: str) -> dict[str, Any] | None:
    try:
        obj = json.loads(raw_text)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        return None
