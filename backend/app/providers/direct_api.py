"""Contour A (direct_api) adapter using per-provider ProxyRouter and Geo-Drift protection."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

import httpx

from app.core.database import DatabaseManager
from app.core.models import ProviderHealth, ProviderStatus, ProxyPolicy
from app.core.security import SecretRedactor, SecretVault
from app.network.geo_drift import GeoDriftChecker
from app.network.proxy_router import ProxyConfigError, ProxyRouter
from app.providers.base import ProviderAdapter, ProviderCallError, StreamChunk

GIGACHAT_OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"


def _parse_retry_after(headers: httpx.Headers) -> int | None:
    raw = headers.get("retry-after")
    if not raw:
        return None
    try:
        return max(1, int(float(raw.strip())))
    except ValueError:
        return None


def _extract_ratelimit_headers(headers: httpx.Headers) -> dict[str, str]:
    return {
        k.lower(): v
        for k, v in headers.items()
        if k.lower().startswith("x-ratelimit-") or k.lower() == "retry-after"
    }


class DirectApiAdapter(ProviderAdapter):
    """Calls OpenAI-compatible and GigaChat Contour A APIs through isolated httpx clients."""

    def __init__(
        self,
        db: DatabaseManager,
        proxy_router: ProxyRouter,
        geo_checker: GeoDriftChecker,
        vault: SecretVault,
        redactor: SecretRedactor,
    ) -> None:
        self._db = db
        self._proxy_router = proxy_router
        self._geo_checker = geo_checker
        self._vault = vault
        self._redactor = redactor
        self._gigachat_token_cache: tuple[str, float] | None = None

    async def _get_secret_ref(self, provider_id: str) -> str | None:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute("SELECT secret_ref FROM providers WHERE id = ?;", (provider_id,))
            row = await cur.fetchone()
            await cur.close()
            return str(row["secret_ref"]) if (row is not None and row["secret_ref"]) else None
        finally:
            await conn.close()

    async def _resolve_bearer_token(
        self,
        provider_id: str,
        client: httpx.AsyncClient,
    ) -> str:
        secret_ref = await self._get_secret_ref(provider_id)
        if not secret_ref:
            raise ProviderCallError(
                f"Provider {provider_id!r} has no secret_ref configured.",
                error_code="AUTH_MISSING",
                status_code=401,
                is_auth_error=True,
            )
        secret = self._vault.get_secret(secret_ref)
        if not secret:
            raise ProviderCallError(
                f"API key for {provider_id!r} is missing in Windows Credential Manager.",
                error_code="AUTH_MISSING",
                status_code=401,
                is_auth_error=True,
            )
        self._redactor.register_secret(secret, hint=f"provider:{provider_id}")

        if provider_id == "gigachat" and secret.count(".") != 2:
            now = time.time()
            if self._gigachat_token_cache is not None and self._gigachat_token_cache[1] > now + 60:
                return self._gigachat_token_cache[0]
            resp = await client.post(
                GIGACHAT_OAUTH_URL,
                headers={
                    "Authorization": f"Basic {secret}",
                    "RqUID": str(uuid4()),
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Accept": "application/json",
                },
                data={"scope": "GIGACHAT_API_PERS"},
            )
            if resp.status_code >= 400:
                safe_body = self._redactor.redact(resp.text[:300])
                raise ProviderCallError(
                    f"GigaChat OAuth failed ({resp.status_code}): {safe_body}",
                    error_code=f"AUTH_{resp.status_code}",
                    status_code=resp.status_code,
                    is_auth_error=resp.status_code in (401, 403),
                )
            data = resp.json()
            access_token = str(data.get("access_token") or "")
            expires_at = float(data.get("expires_at") or (now + 1500) * 1000) / 1000.0
            if not access_token:
                raise ProviderCallError(
                    "GigaChat OAuth response missing access_token",
                    error_code="AUTH_INVALID",
                    status_code=401,
                    is_auth_error=True,
                )
            self._redactor.register_secret(access_token, hint="provider:gigachat_oauth")
            self._gigachat_token_cache = (access_token, expires_at)
            return access_token

        return secret

    async def stream_chat(
        self,
        *,
        provider: ProviderStatus,
        model_slug: str,
        messages: list[dict[str, str]],
        timeout_sec: float = 60.0,
    ) -> AsyncIterator[StreamChunk]:
        if not provider.base_url:
            raise ProviderCallError(
                f"Provider {provider.id!r} missing base_url.",
                error_code="CONFIG_ERROR",
            )

        # Pre-flight Geo-Drift check before sending anything for STATIC_PINNED_PROXY
        if provider.proxy_policy == ProxyPolicy.STATIC_PINNED_PROXY:
            geo = await self._geo_checker.ensure_provider_geo_ok(provider.id)
            if geo is not None and not geo.is_healthy:
                raise ProviderCallError(
                    f"Blocked by Geo-Drift Protection: {geo.detail}",
                    error_code="GEO_BLOCKED",
                    is_geo_blocked=True,
                )

        try:
            clients = await self._proxy_router.get_clients_for_provider(
                provider.id,
                timeout_sec=timeout_sec,
            )
        except ProxyConfigError as exc:
            raise ProviderCallError(
                str(exc),
                error_code="PROXY_CONFIG_ERROR",
                is_network_error=True,
            ) from exc

        endpoint = f"{provider.base_url.rstrip('/')}/chat/completions"
        payload: dict[str, Any] = {
            "model": model_slug,
            "messages": messages,
            "stream": True,
        }
        if provider.id not in {"gigachat", "perplexity"}:
            payload["stream_options"] = {"include_usage": True}

        last_network_exc: Exception | None = None
        for idx, built in enumerate(clients):
            bearer = await self._resolve_bearer_token(provider.id, built.client)
            headers = {
                "Authorization": f"Bearer {bearer}",
                "Content-Type": "application/json",
                "Accept": "text/event-stream",
            }
            if provider.id == "openrouter":
                headers["X-Title"] = "OmniAI Hub"

            yielded_any = False
            accumulated_chars = 0
            prompt_tokens_est = max(4, sum(len(m.get("content", "")) for m in messages) // 4)
            prompt_tokens_final: int | None = None
            completion_tokens_final: int | None = None
            reasoning_tokens_final: int | None = None
            rl_headers: dict[str, str] = {}

            try:
                async with built.client.stream("POST", endpoint, headers=headers, json=payload) as resp:
                    rl_headers = _extract_ratelimit_headers(resp.headers)
                    if resp.status_code >= 400:
                        raw_err = (await resp.aread()).decode("utf-8", errors="replace")
                        safe_err = self._redactor.redact(raw_err[:400])
                        raise ProviderCallError(
                            f"HTTP {resp.status_code} from {provider.id}: {safe_err}",
                            error_code="RATE_LIMIT" if resp.status_code == 429 else f"HTTP_{resp.status_code}",
                            status_code=resp.status_code,
                            retry_after_sec=_parse_retry_after(resp.headers),
                            is_auth_error=resp.status_code in (401, 403),
                        )

                    async for line in resp.aiter_lines():
                        if not line:
                            continue
                        if not line.startswith("data:"):
                            continue
                        data_part = line[5:].strip()
                        if data_part == "[DONE]":
                            break
                        try:
                            event_obj = json.loads(data_part)
                        except json.JSONDecodeError:
                            continue

                        usage = event_obj.get("usage")
                        if isinstance(usage, dict):
                            if usage.get("prompt_tokens") is not None:
                                prompt_tokens_final = int(usage["prompt_tokens"])
                            if usage.get("completion_tokens") is not None:
                                completion_tokens_final = int(usage["completion_tokens"])
                            details = usage.get("completion_tokens_details") or {}
                            if isinstance(details, dict) and details.get("reasoning_tokens") is not None:
                                reasoning_tokens_final = int(details["reasoning_tokens"])

                        choices = event_obj.get("choices") or []
                        if not choices:
                            continue
                        delta = choices[0].get("delta") or {}
                        reasoning_delta = delta.get("reasoning_content")
                        if isinstance(reasoning_delta, str) and reasoning_delta:
                            yielded_any = True
                            accumulated_chars += len(reasoning_delta)
                            yield StreamChunk(delta_text=reasoning_delta, is_reasoning=True)
                        content_delta = delta.get("content")
                        if isinstance(content_delta, str) and content_delta:
                            yielded_any = True
                            accumulated_chars += len(content_delta)
                            yield StreamChunk(delta_text=content_delta, is_reasoning=False)

                yield StreamChunk(
                    delta_text="",
                    prompt_tokens=prompt_tokens_final if prompt_tokens_final is not None else prompt_tokens_est,
                    completion_tokens=(
                        completion_tokens_final
                        if completion_tokens_final is not None
                        else max(1, accumulated_chars // 4)
                    ),
                    reasoning_tokens=reasoning_tokens_final,
                    finish_reason="stop",
                    rate_limit_headers=rl_headers,
                )
                return
            except (httpx.ProxyError, httpx.ConnectTimeout, httpx.ConnectError, httpx.ReadTimeout) as exc:
                last_network_exc = exc
                if (
                    not yielded_any
                    and provider.proxy_policy == ProxyPolicy.PROXY_POOL
                    and idx + 1 < len(clients)
                ):
                    continue
                safe_msg = self._redactor.redact(f"{type(exc).__name__}: {exc}")
                raise ProviderCallError(
                    safe_msg,
                    error_code="NETWORK_ERROR",
                    is_network_error=True,
                ) from exc

        if last_network_exc is not None:
            safe_msg = self._redactor.redact(f"{type(last_network_exc).__name__}: {last_network_exc}")
            raise ProviderCallError(safe_msg, error_code="NETWORK_ERROR", is_network_error=True)

    async def ping(
        self,
        *,
        provider: ProviderStatus,
    ) -> tuple[bool, ProviderHealth, int, str, str | None, str | None]:
        t0 = time.perf_counter()
        egress_country: str | None = None
        egress_ip: str | None = None

        if provider.proxy_policy == ProxyPolicy.STATIC_PINNED_PROXY and provider.proxy_profile_id:
            geo = await self._geo_checker.check_profile(provider.proxy_profile_id, force=True)
            egress_country = geo.actual_country
            egress_ip = geo.actual_ip
            if not geo.is_healthy:
                elapsed = int((time.perf_counter() - t0) * 1000)
                return False, ProviderHealth.GEO_BLOCKED, elapsed, geo.detail, egress_country, egress_ip

        try:
            clients = await self._proxy_router.get_clients_for_provider(provider.id, timeout_sec=10.0)
        except ProxyConfigError as exc:
            elapsed = int((time.perf_counter() - t0) * 1000)
            return False, ProviderHealth.UNAVAILABLE, elapsed, str(exc), egress_country, egress_ip

        if not provider.base_url:
            elapsed = int((time.perf_counter() - t0) * 1000)
            return False, ProviderHealth.UNAVAILABLE, elapsed, "Missing base_url", egress_country, egress_ip

        probe_url = f"{provider.base_url.rstrip('/')}/models"
        headers: dict[str, str] = {}
        try:
            token = await self._resolve_bearer_token(provider.id, clients[0].client)
            headers["Authorization"] = f"Bearer {token}"
        except ProviderCallError as exc:
            if exc.error_code == "AUTH_MISSING":
                elapsed = int((time.perf_counter() - t0) * 1000)
                return False, ProviderHealth.UNAVAILABLE, elapsed, "API key not configured", egress_country, egress_ip
            elapsed = int((time.perf_counter() - t0) * 1000)
            return False, ProviderHealth.UNAVAILABLE, elapsed, self._redactor.redact(exc.message), egress_country, egress_ip

        for idx, built in enumerate(clients):
            try:
                resp = await built.client.get(probe_url, headers=headers)
                elapsed = int((time.perf_counter() - t0) * 1000)
                if resp.status_code in (401, 403):
                    return False, ProviderHealth.UNAVAILABLE, elapsed, f"Auth rejected ({resp.status_code})", egress_country, egress_ip
                if resp.status_code < 500:
                    return True, ProviderHealth.HEALTHY, elapsed, f"Reachable (HTTP {resp.status_code})", egress_country, egress_ip
                return False, ProviderHealth.DEGRADED, elapsed, f"Upstream HTTP {resp.status_code}", egress_country, egress_ip
            except (httpx.ProxyError, httpx.ConnectTimeout, httpx.ConnectError) as exc:
                if provider.proxy_policy == ProxyPolicy.PROXY_POOL and idx + 1 < len(clients):
                    continue
                elapsed = int((time.perf_counter() - t0) * 1000)
                return (
                    False,
                    ProviderHealth.UNAVAILABLE,
                    elapsed,
                    self._redactor.redact(f"{type(exc).__name__}: {exc}"),
                    egress_country,
                    egress_ip,
                )

        elapsed = int((time.perf_counter() - t0) * 1000)
        return False, ProviderHealth.UNAVAILABLE, elapsed, "No proxy nodes available", egress_country, egress_ip
