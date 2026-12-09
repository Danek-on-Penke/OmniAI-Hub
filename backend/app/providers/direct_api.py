"""Contour A (direct_api) adapter using per-provider ProxyRouter and Geo-Drift protection."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import httpx

from app.core.database import DatabaseManager
from app.core.models import CircuitState, ProviderHealth, ProviderStatus, ProxyPolicy
from app.core.security import SecretRedactor, SecretVault
from app.network.geo_drift import GeoDriftChecker
from app.network.proxy_router import (
    ProxyConfigError,
    ProxyRouter,
    classify_proxy_network_error,
)
from app.providers.base import ProviderAdapter, ProviderCallError, StreamChunk

if TYPE_CHECKING:
    from app.providers.circuit_breaker import CircuitBreakerService
    from app.providers.quota_ledger import QuotaLedgerService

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
        *,
        circuit_breaker: CircuitBreakerService | None = None,
        quota_ledger: QuotaLedgerService | None = None,
    ) -> None:
        self._db = db
        self._proxy_router = proxy_router
        self._geo_checker = geo_checker
        self._vault = vault
        self._redactor = redactor
        self._circuit_breaker = circuit_breaker
        self._quota_ledger = quota_ledger
        self._gigachat_token_cache: tuple[str, float] | None = None

    async def _get_secret_ref_and_custom(self, provider_id: str) -> tuple[str | None, bool]:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT secret_ref, is_custom FROM providers WHERE id = ?;",
                (provider_id,),
            )
            row = await cur.fetchone()
            await cur.close()
            if row is None:
                return None, False
            sref = str(row["secret_ref"]) if row["secret_ref"] else None
            is_custom = bool(dict(row).get("is_custom", 0))
            return sref, is_custom
        finally:
            await conn.close()

    async def _exchange_gigachat_if_needed(
        self,
        provider_id: str,
        secret: str,
        client: httpx.AsyncClient,
    ) -> str:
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

    async def _resolve_ordered_keys(
        self,
        provider_id: str,
        client: httpx.AsyncClient,
    ) -> list[tuple[str, str]]:
        """Resolve active (non-cooldown, non-exhausted) API keys for Multi-Key rotation."""
        now_dt = datetime.now(tz=UTC)
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT * FROM provider_key_pool WHERE provider_id = ? ORDER BY slot_index ASC;",
                (provider_id,),
            )
            pool_rows = list(await cur.fetchall())
            await cur.close()
        finally:
            await conn.close()

        if pool_rows:
            configured_count = 0
            usable: list[tuple[str, str]] = []
            last_block_reason = "All API keys in Multi-Key Pool are in cooldown"
            for kr in pool_rows:
                slot_name = str(kr["key_slot"])
                sref = str(kr["secret_ref"])
                secret = self._vault.get_secret(sref)
                if not secret:
                    continue
                configured_count += 1
                state = str(kr["state"])
                err_code = kr["last_error_code"]
                cd_until = kr["cooldown_until"]
                if state == CircuitState.OPEN.value:
                    if err_code in {"AUTH_401", "AUTH_403"}:
                        last_block_reason = f"{slot_name} auth error ({err_code})"
                        continue
                    if cd_until:
                        try:
                            norm_cd = str(cd_until)[:-1] + "+00:00" if str(cd_until).endswith("Z") else str(cd_until)
                            if now_dt < datetime.fromisoformat(norm_cd):
                                last_block_reason = f"{slot_name} in cooldown until {cd_until}"
                                continue
                        except ValueError:
                            pass
                    else:
                        continue

                if self._quota_ledger is not None:
                    q_ok, q_reason = await self._quota_ledger.has_available_quota_for_key(
                        provider_id,
                        slot_name,
                    )
                    if not q_ok:
                        last_block_reason = q_reason or f"{slot_name} sliding quota exhausted"
                        continue

                bearer = await self._exchange_gigachat_if_needed(provider_id, secret, client)
                usable.append((slot_name, bearer))

            if usable:
                return usable
            if configured_count > 0:
                raise ProviderCallError(
                    f"All {configured_count} API keys for {provider_id!r} unavailable ({last_block_reason}).",
                    error_code="RATE_LIMIT",
                    status_code=429,
                )

        # Fallback to single legacy secret_ref (or keyless custom local OpenAI endpoint)
        secret_ref, is_custom = await self._get_secret_ref_and_custom(provider_id)
        if not secret_ref:
            if is_custom:
                return [("key_1", "")]
            raise ProviderCallError(
                f"Provider {provider_id!r} has no secret_ref configured.",
                error_code="AUTH_MISSING",
                status_code=401,
                is_auth_error=True,
            )
        secret = self._vault.get_secret(secret_ref)
        if not secret:
            if is_custom:
                return [("key_1", "")]
            raise ProviderCallError(
                f"API key for {provider_id!r} is missing in Windows Credential Manager.",
                error_code="AUTH_MISSING",
                status_code=401,
                is_auth_error=True,
            )
        bearer = await self._exchange_gigachat_if_needed(provider_id, secret, client)
        return [("key_1", bearer)]

    async def stream_chat(
        self,
        *,
        provider: ProviderStatus,
        model_slug: str,
        messages: list[dict[str, str]],
        timeout_sec: float = 60.0,
        raw_openai_messages: list[dict[str, Any]] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: Any | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> AsyncIterator[StreamChunk]:
        if not provider.base_url:
            raise ProviderCallError(
                f"Provider {provider.id!r} missing base_url.",
                error_code="CONFIG_ERROR",
            )

        is_strict_pinned = bool(
            provider.proxy_policy == ProxyPolicy.STATIC_PINNED_PROXY or provider.geo_pin_country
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

        tried_direct_fallback = False
        if not clients and not is_strict_pinned:
            tried_direct_fallback = True
            clients = [
                await self._proxy_router.get_direct_fallback_client(
                    provider.id,
                    timeout_sec=timeout_sec,
                )
            ]

        endpoint = f"{provider.base_url.rstrip('/')}/chat/completions"
        payload: dict[str, Any] = {
            "model": model_slug,
            "messages": raw_openai_messages if raw_openai_messages is not None else messages,
            "stream": True,
        }
        if temperature is not None:
            payload["temperature"] = temperature
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if tools is not None:
            payload["tools"] = tools
        if tool_choice is not None:
            payload["tool_choice"] = tool_choice
        if response_format is not None:
            payload["response_format"] = response_format
        if provider.id not in {"gigachat", "perplexity"}:
            payload["stream_options"] = {"include_usage": True}

        last_diag_code = "NETWORK_ERROR"
        last_diag_msg = f"No healthy network channel available for {provider.id!r}"

        client_idx = 0
        while client_idx < len(clients):
            built = clients[client_idx]
            using_proxy = built.proxy_policy != ProxyPolicy.DIRECT
            yielded_any = False

            try:
                ordered_keys = await self._resolve_ordered_keys(provider.id, built.client)
                for key_idx, (key_slot, bearer) in enumerate(ordered_keys):
                    headers: dict[str, str] = {
                        "Content-Type": "application/json",
                        "Accept": "text/event-stream",
                    }
                    if bearer:
                        headers["Authorization"] = f"Bearer {bearer}"
                    if provider.id == "openrouter":
                        headers["X-Title"] = "OmniAI Hub"

                    yielded_any = False
                    req_t0 = time.perf_counter()
                    ttft_ms: float | None = None
                    accumulated_chars = 0
                    prompt_tokens_est = max(
                        4,
                        sum(len(str(m.get("content") or "")) for m in messages) // 4,
                    )
                    prompt_tokens_final: int | None = None
                    completion_tokens_final: int | None = None
                    reasoning_tokens_final: int | None = None
                    finish_reason_final = "stop"
                    rl_headers: dict[str, str] = {}

                    async with built.client.stream("POST", endpoint, headers=headers, json=payload) as resp:
                        rl_headers = _extract_ratelimit_headers(resp.headers)
                        if resp.status_code >= 400:
                            raw_err = (await resp.aread()).decode("utf-8", errors="replace")
                            safe_err = self._redactor.redact(raw_err[:400])
                            err_code = "RATE_LIMIT" if resp.status_code == 429 else f"HTTP_{resp.status_code}"
                            retry_after = _parse_retry_after(resp.headers)
                            if self._circuit_breaker is not None and resp.status_code in (401, 403, 429, 503):
                                await self._circuit_breaker.record_key_failure(
                                    provider.id,
                                    key_slot,
                                    status_code=resp.status_code,
                                    error_code=err_code,
                                    message=safe_err,
                                    retry_after_sec=retry_after,
                                )
                            # Instant Multi-Key rotation within the same provider on 429 / auth / 503
                            if resp.status_code in (401, 403, 429, 503) and key_idx + 1 < len(ordered_keys):
                                continue
                            raise ProviderCallError(
                                f"HTTP {resp.status_code} from {provider.id} ({key_slot}): {safe_err}",
                                error_code=err_code,
                                status_code=resp.status_code,
                                retry_after_sec=retry_after,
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
                            choice0 = choices[0]
                            if isinstance(choice0.get("finish_reason"), str) and choice0["finish_reason"]:
                                finish_reason_final = str(choice0["finish_reason"])
                            delta = choice0.get("delta") or {}
                            reasoning_delta = delta.get("reasoning_content")
                            if isinstance(reasoning_delta, str) and reasoning_delta:
                                if ttft_ms is None:
                                    ttft_ms = round((time.perf_counter() - req_t0) * 1000.0, 2)
                                yielded_any = True
                                accumulated_chars += len(reasoning_delta)
                                yield StreamChunk(
                                    delta_text=reasoning_delta,
                                    is_reasoning=True,
                                    key_slot_used=key_slot,
                                )
                            content_delta = delta.get("content")
                            if isinstance(content_delta, str) and content_delta:
                                if ttft_ms is None:
                                    ttft_ms = round((time.perf_counter() - req_t0) * 1000.0, 2)
                                yielded_any = True
                                accumulated_chars += len(content_delta)
                                yield StreamChunk(
                                    delta_text=content_delta,
                                    is_reasoning=False,
                                    key_slot_used=key_slot,
                                )
                            tc_delta = delta.get("tool_calls")
                            if isinstance(tc_delta, list) and tc_delta:
                                if ttft_ms is None:
                                    ttft_ms = round((time.perf_counter() - req_t0) * 1000.0, 2)
                                yielded_any = True
                                yield StreamChunk(
                                    delta_text="",
                                    tool_calls_delta=tc_delta,
                                    key_slot_used=key_slot,
                                )

                    if self._circuit_breaker is not None:
                        await self._circuit_breaker.record_key_success(provider.id, key_slot)

                    yield StreamChunk(
                        delta_text="",
                        prompt_tokens=prompt_tokens_final if prompt_tokens_final is not None else prompt_tokens_est,
                        completion_tokens=(
                            completion_tokens_final
                            if completion_tokens_final is not None
                            else max(1, accumulated_chars // 4)
                        ),
                        reasoning_tokens=reasoning_tokens_final,
                        finish_reason=finish_reason_final,
                        rate_limit_headers=rl_headers,
                        key_slot_used=key_slot,
                        ttft_ms=ttft_ms if ttft_ms is not None else round((time.perf_counter() - req_t0) * 1000.0, 2),
                    )
                    return
            except ProviderCallError:
                raise
            except Exception as exc:
                is_recoverable, diag_code, diag_msg = classify_proxy_network_error(
                    exc,
                    using_proxy=using_proxy,
                )
                if not is_recoverable:
                    raise
                safe_diag_msg = self._redactor.redact(diag_msg)
                last_diag_code = diag_code
                last_diag_msg = safe_diag_msg

                has_next_pool = client_idx + 1 < len(clients)
                can_direct_fallback = (
                    not has_next_pool
                    and using_proxy
                    and not is_strict_pinned
                    and not tried_direct_fallback
                )

                if using_proxy:
                    if has_next_pool:
                        fallback_label = clients[client_idx + 1].endpoint_label
                    elif can_direct_fallback:
                        fallback_label = "DIRECT"
                    else:
                        fallback_label = "WATERFALL_NEXT_PROVIDER"
                    await self._proxy_router.report_proxy_failure(
                        built,
                        error_code=diag_code,
                        reason=safe_diag_msg,
                        fallback_target=fallback_label,
                    )

                if not yielded_any and (has_next_pool or can_direct_fallback):
                    if can_direct_fallback:
                        tried_direct_fallback = True
                        clients.append(
                            await self._proxy_router.get_direct_fallback_client(
                                provider.id,
                                timeout_sec=timeout_sec,
                            )
                        )
                    client_idx += 1
                    continue

                raise ProviderCallError(
                    safe_diag_msg,
                    error_code=diag_code,
                    is_network_error=True,
                ) from exc

            client_idx += 1

        raise ProviderCallError(
            self._redactor.redact(last_diag_msg),
            error_code=last_diag_code,
            is_network_error=True,
        )

    async def ping(
        self,
        *,
        provider: ProviderStatus,
    ) -> tuple[bool, ProviderHealth, int, str, str | None, str | None]:
        t0 = time.perf_counter()
        egress_country: str | None = None
        egress_ip: str | None = None
        is_strict_pinned = bool(
            provider.proxy_policy == ProxyPolicy.STATIC_PINNED_PROXY or provider.geo_pin_country
        )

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

        tried_direct_fallback = False
        if not clients and not is_strict_pinned:
            tried_direct_fallback = True
            clients = [await self._proxy_router.get_direct_fallback_client(provider.id, timeout_sec=10.0)]

        if not clients:
            elapsed = int((time.perf_counter() - t0) * 1000)
            return False, ProviderHealth.UNAVAILABLE, elapsed, "No proxy nodes available", egress_country, egress_ip

        if not provider.base_url:
            elapsed = int((time.perf_counter() - t0) * 1000)
            return False, ProviderHealth.UNAVAILABLE, elapsed, "Missing base_url", egress_country, egress_ip

        probe_url = f"{provider.base_url.rstrip('/')}/models"
        client_idx = 0
        while client_idx < len(clients):
            built = clients[client_idx]
            using_proxy = built.proxy_policy != ProxyPolicy.DIRECT
            try:
                headers: dict[str, str] = {}
                ordered_keys = await self._resolve_ordered_keys(provider.id, built.client)
                token = ordered_keys[0][1]
                if token:
                    headers["Authorization"] = f"Bearer {token}"

                resp = await built.client.get(probe_url, headers=headers)
                elapsed = int((time.perf_counter() - t0) * 1000)
                if resp.status_code in (401, 403):
                    return False, ProviderHealth.UNAVAILABLE, elapsed, f"Auth rejected ({resp.status_code})", egress_country, egress_ip
                if resp.status_code < 500:
                    return True, ProviderHealth.HEALTHY, elapsed, f"Reachable (HTTP {resp.status_code})", egress_country, egress_ip
                return False, ProviderHealth.DEGRADED, elapsed, f"Upstream HTTP {resp.status_code}", egress_country, egress_ip
            except ProviderCallError as exc:
                elapsed = int((time.perf_counter() - t0) * 1000)
                if exc.error_code == "AUTH_MISSING":
                    return False, ProviderHealth.UNAVAILABLE, elapsed, "API key not configured", egress_country, egress_ip
                return False, ProviderHealth.UNAVAILABLE, elapsed, self._redactor.redact(exc.message), egress_country, egress_ip
            except Exception as exc:
                is_rec, diag_code, diag_msg = classify_proxy_network_error(exc, using_proxy=using_proxy)
                if not is_rec:
                    raise
                safe_diag = self._redactor.redact(diag_msg)
                has_next_pool = client_idx + 1 < len(clients)
                can_direct = not has_next_pool and using_proxy and not is_strict_pinned and not tried_direct_fallback
                if using_proxy:
                    await self._proxy_router.report_proxy_failure(
                        built,
                        error_code=diag_code,
                        reason=safe_diag,
                        fallback_target=(
                            clients[client_idx + 1].endpoint_label
                            if has_next_pool
                            else ("DIRECT" if can_direct else "NONE")
                        ),
                    )
                if has_next_pool or can_direct:
                    if can_direct:
                        tried_direct_fallback = True
                        clients.append(
                            await self._proxy_router.get_direct_fallback_client(provider.id, timeout_sec=10.0)
                        )
                    client_idx += 1
                    continue
                elapsed = int((time.perf_counter() - t0) * 1000)
                return False, ProviderHealth.UNAVAILABLE, elapsed, safe_diag, egress_country, egress_ip

        elapsed = int((time.perf_counter() - t0) * 1000)
        return False, ProviderHealth.UNAVAILABLE, elapsed, "No proxy nodes available", egress_country, egress_ip
