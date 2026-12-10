"""Pure ASGI Host header, Origin policy, and per-boot Bearer authentication middleware."""

from __future__ import annotations

import json
import re
import secrets
from typing import Any
from urllib.parse import parse_qs, urlsplit

from app.api.deps import AppContainer
from app.core.device_auth import is_loopback_client, is_tunnel_allowed_ip
from app.core.models import AuditSeverity, ErrorResponse

ALLOWED_HOSTNAMES = frozenset({"127.0.0.1", "localhost", "::1"})
_CHROME_EXT_ORIGIN_RE = re.compile(
    r"^chrome-extension://([a-p]{32}|[a-z0-9][a-z0-9_-]{7,63})$"
)
_SAFE_TUNNEL_HOST_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9-]{1,63})+$")

BEARER_EXEMPT_HTTP_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/v1/health"),
        ("POST", "/api/v1/auth/pairing/exchange"),
        ("POST", "/api/v1/auth/handoff-token"),
        ("POST", "/api/v1/auth/devices/claim"),
    }
)


def _is_host_header_allowed(hostname: str, container: AppContainer) -> bool:
    if not hostname or any(ch.isspace() for ch in hostname):
        return False
    if hostname in ALLOWED_HOSTNAMES:
        return True
    if not container.settings.allow_tunnel:
        return False
    if is_tunnel_allowed_ip(hostname):
        return True
    return bool(_SAFE_TUNNEL_HOST_RE.match(hostname) and hostname.endswith((".ts.net", ".local")))


def extract_chrome_extension_id(origin: str | None) -> str | None:
    """Return extension ID if Origin is a syntactically valid chrome-extension://<id>."""
    if not origin:
        return None
    match = _CHROME_EXT_ORIGIN_RE.match(origin.strip())
    return match.group(1) if match else None


def _is_handoff_scoped_path(path: str) -> bool:
    return path == "/api/v1/handoff/ws" or path.startswith("/api/v1/handoff/")


def _is_openai_compat_path(path: str) -> bool:
    return path == "/v1" or path.startswith("/v1/")


def _is_mcp_gateway_path(path: str) -> bool:
    return path == "/mcp" or path.startswith("/mcp/")


_ALLOWED_IDE_ORIGIN_SCHEMES = ("vscode-webview://", "vscode-file://", "app://", "file://")


def _is_origin_allowed(
    *,
    origin: str,
    scope_type: str,
    method: str,
    path: str,
    container: AppContainer,
) -> bool:
    if origin in container.settings.allowed_origins:
        return True
    if container.settings.allow_tunnel:
        try:
            parsed = urlsplit(origin)
        except ValueError:
            parsed = None
        if parsed and parsed.scheme in {"http", "https"} and parsed.hostname:
            host_low = parsed.hostname.strip().lower()
            allowed_ports = {container.settings.port}
            if container.settings.mode == "dev":
                allowed_ports.add(5173)
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            if (
                port in allowed_ports
                and (
                    is_loopback_client(host_low)
                    or is_tunnel_allowed_ip(host_low)
                    or (_SAFE_TUNNEL_HOST_RE.match(host_low) and host_low.endswith((".ts.net", ".local")))
                )
            ):
                return True
    if scope_type == "http" and (_is_openai_compat_path(path) or _is_mcp_gateway_path(path)):
        orig_low = origin.strip().lower()
        if orig_low.startswith(_ALLOWED_IDE_ORIGIN_SCHEMES):
            return True
    ext_id = extract_chrome_extension_id(origin)
    if ext_id is None:
        return False
    # Pre-pairing health probe & pairing exchange (protected by 60s 1-time pairing_code)
    if scope_type == "http" and method in {"GET", "POST", "OPTIONS"} and path in {
        "/api/v1/health",
        "/api/v1/auth/pairing/exchange",
    }:
        return True
    # Paired extension routes: /auth/handoff-token, /handoff/*, /handoff/ws
    if path == "/api/v1/auth/handoff-token" or _is_handoff_scoped_path(path):
        return container.handoff_service.is_extension_allowed(ext_id)
    return False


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


async def _send_openai_http_error(
    send: Any,
    status_code: int,
    *,
    message: str,
    error_type: str = "invalid_request_error",
    code: str = "invalid_api_key",
) -> None:
    payload = json.dumps(
        {
            "error": {
                "message": message,
                "type": error_type,
                "param": None,
                "code": code,
            }
        },
        ensure_ascii=False,
    ).encode("utf-8")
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

        # 0. Anti-Recursion Guard for spawned CLI agents (X-OmniAI-Recursion-Depth max = 1)
        raw_recursion_depth = _get_header(headers, "x-omniai-recursion-depth")
        if raw_recursion_depth is not None:
            try:
                depth_val = int(raw_recursion_depth.strip())
            except ValueError:
                depth_val = 999
            if depth_val > 1:
                await container.audit.log_event(
                    event_type="RECURSION_DEPTH_EXCEEDED",
                    actor="gateway_middleware",
                    severity=AuditSeverity.SECURITY_BLOCK,
                    payload={
                        "path": path,
                        "method": method,
                        "recursion_depth": raw_recursion_depth.strip(),
                        "max_depth": 1,
                    },
                )
                if scope_type == "http":
                    payload = (
                        ErrorResponse(
                            error_code="RECURSION_LIMIT_EXCEEDED",
                            message=(
                                f"X-OmniAI-Recursion-Depth={depth_val} exceeds maximum allowed depth of 1."
                            ),
                        )
                        .model_dump_json()
                        .encode("utf-8")
                    )
                    await send(
                        {
                            "type": "http.response.start",
                            "status": 429,
                            "headers": [
                                (b"content-type", b"application/json; charset=utf-8"),
                                (b"retry-after", b"60"),
                                (b"content-length", str(len(payload)).encode("ascii")),
                            ],
                        }
                    )
                    await send({"type": "http.response.body", "body": payload})
                else:
                    await _reject_ws(send, scope, 429, 4429, "Recursion limit exceeded")
                return

        # 0.5. Client IP Guard: strict loopback by default; Tailscale/RFC1918 only in tunnel mode
        client = scope.get("client")
        client_ip = str(client[0]) if isinstance(client, (list, tuple)) and client else "127.0.0.1"
        if not is_loopback_client(client_ip):
            if not is_tunnel_allowed_ip(client_ip):
                await container.audit.log_event(
                    event_type="TUNNEL_IP_BLOCKED",
                    actor="gateway_middleware",
                    severity=AuditSeverity.SECURITY_BLOCK,
                    payload={"reason": "public_ip_forbidden", "client_ip": client_ip, "path": path},
                )
                if scope_type == "http":
                    await _send_http_error(
                        send,
                        403,
                        "TUNNEL_PUBLIC_IP_BLOCKED",
                        f"Public IP {client_ip!r} is strictly forbidden; only localhost, Tailscale, or private LAN allowed.",
                    )
                else:
                    await _reject_ws(send, scope, 403, 4403, "Public IP forbidden")
                return
            remote_ok = await container.device_auth.is_remote_access_allowed()
            if not remote_ok:
                await container.audit.log_event(
                    event_type="TUNNEL_IP_BLOCKED",
                    actor="gateway_middleware",
                    severity=AuditSeverity.SECURITY_BLOCK,
                    payload={"reason": "tunnel_disabled", "client_ip": client_ip, "path": path},
                )
                if scope_type == "http":
                    await _send_http_error(
                        send,
                        403,
                        "TUNNEL_DISABLED",
                        "Remote tunnel access is disabled on this gateway.",
                    )
                else:
                    await _reject_ws(send, scope, 403, 4403, "Tunnel disabled")
                return

        # 1. Host Header Check (anti-DNS-rebinding)
        host_header = _get_header(headers, "host")
        if host_header is not None:
            hostname = _extract_hostname(host_header)
            if not _is_host_header_allowed(hostname, container):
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

        # 2. Strict Origin Policy (when Origin header is present, e.g. browser / WebView2 / MV3 ext)
        origin = _get_header(headers, "origin")
        if origin is not None and not _is_origin_allowed(
            origin=origin,
            scope_type=scope_type,
            method=method,
            path=path,
            container=container,
        ):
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
                (
                    b"access-control-allow-headers",
                    b"Authorization, Content-Type, X-OmniAI-Recursion-Depth",
                ),
                (b"access-control-max-age", b"600"),
                (b"content-length", b"0"),
            ]
            if origin is not None:
                cors_headers.append((b"access-control-allow-origin", origin.encode("latin-1")))
                cors_headers.append((b"vary", b"Origin"))
            await send({"type": "http.response.start", "status": 204, "headers": cors_headers})
            await send({"type": "http.response.body", "body": b""})
            return

        # 3. Per-Boot Bearer Auth Check + Scoped Handoff Token Enforcement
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
            is_admin = bool(
                presented_token and secrets.compare_digest(presented_token, expected_token)
            )
            device_rec = None
            if not is_admin and presented_token:
                device_rec = await container.device_auth.authenticate_device_token(
                    presented_token,
                    client_ip=client_ip,
                )
                if device_rec is not None:
                    scope["omniai_device"] = device_rec

            if not is_admin and device_rec is None:
                gateway_key_rec = (
                    await container.gateway_keys.authenticate_key(presented_token)
                    if presented_token and presented_token.startswith("sk-omni-")
                    else None
                )
                if gateway_key_rec is not None:
                    if scope_type != "http" or not (
                        _is_openai_compat_path(path) or _is_mcp_gateway_path(path)
                    ):
                        await container.audit.log_event(
                            event_type="AUTH_FAILURE",
                            actor="gateway_middleware",
                            severity=AuditSeverity.SECURITY_BLOCK,
                            target_type="gateway_api_key",
                            target_id=gateway_key_rec.id,
                            payload={"reason": "gateway_key_scope_forbidden", "path": path, "method": method},
                        )
                        if scope_type == "http":
                            await _send_http_error(
                                send,
                                403,
                                "GATEWAY_KEY_SCOPE_FORBIDDEN",
                                "External sk-omni-* API key is restricted to /v1/* and /mcp endpoints.",
                            )
                        else:
                            await _reject_ws(send, scope, 403, 4403, "Gateway key scope forbidden")
                        return
                    scope["omniai_gateway_key"] = gateway_key_rec
                else:
                    handoff_rec = (
                        container.handoff_service.validate_handoff_token(presented_token)
                        if presented_token
                        else None
                    )
                    if handoff_rec is not None:
                        if not _is_handoff_scoped_path(path):
                            await container.audit.log_event(
                                event_type="AUTH_FAILURE",
                                actor="gateway_middleware",
                                severity=AuditSeverity.SECURITY_BLOCK,
                                target_type="handoff_client",
                                target_id=handoff_rec.client_id,
                                payload={"reason": "handoff_scope_forbidden", "path": path, "method": method},
                            )
                            if scope_type == "http":
                                await _send_http_error(
                                    send,
                                    403,
                                    "HANDOFF_SCOPE_FORBIDDEN",
                                    "Scoped handoff token is restricted to /api/v1/handoff/* endpoints.",
                                )
                            else:
                                await _reject_ws(send, scope, 403, 4403, "Handoff scope forbidden")
                            return

                        ext_id = extract_chrome_extension_id(origin)
                        if ext_id is not None and ext_id != handoff_rec.pinned_extension_id:
                            await container.audit.log_event(
                                event_type="ORIGIN_BLOCKED",
                                actor="gateway_middleware",
                                severity=AuditSeverity.SECURITY_BLOCK,
                                target_type="handoff_client",
                                target_id=handoff_rec.client_id,
                                payload={"reason": "pinned_extension_mismatch", "origin_ext_id": ext_id},
                            )
                            if scope_type == "http":
                                await _send_http_error(
                                    send,
                                    403,
                                    "ORIGIN_BLOCKED",
                                    "Extension Origin does not match token pinned_extension_id.",
                                )
                            else:
                                await _reject_ws(send, scope, 403, 4403, "Origin mismatch")
                            return

                        scope["omniai_handoff_client"] = handoff_rec
                    else:
                        await container.audit.log_event(
                            event_type="AUTH_FAILURE",
                            actor="gateway_middleware",
                            severity=AuditSeverity.SECURITY_BLOCK,
                            payload={"path": path, "method": method, "has_token": bool(presented_token)},
                        )
                        if scope_type == "http" and _is_openai_compat_path(path):
                            await _send_openai_http_error(
                                send,
                                401,
                                message="Incorrect or revoked API key provided. Generate a valid sk-omni-* key in OmniAI Hub Settings.",
                                error_type="invalid_request_error",
                                code="invalid_api_key",
                            )
                        elif scope_type == "http":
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
