"""Contour B (local_runtime) adapter for Ollama and local OpenAI-compatible servers (strictly DIRECT)."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.core.models import ProviderHealth, ProviderStatus
from app.network.proxy_router import ProxyConfigError, ProxyRouter
from app.providers.base import ProviderAdapter, ProviderCallError, StreamChunk


class LocalRuntimeAdapter(ProviderAdapter):
    """Connects directly to localhost runtimes (Ollama / LM Studio) bypassing any system proxy."""

    def __init__(self, proxy_router: ProxyRouter) -> None:
        self._proxy_router = proxy_router

    async def stream_chat(
        self,
        *,
        provider: ProviderStatus,
        model_slug: str,
        messages: list[dict[str, str]],
        timeout_sec: float = 180.0,
    ) -> AsyncIterator[StreamChunk]:
        endpoint_base = (provider.runtime_endpoint or provider.base_url or "").rstrip("/")
        if not endpoint_base:
            raise ProviderCallError(
                f"Local runtime {provider.id!r} missing runtime_endpoint.",
                error_code="CONFIG_ERROR",
            )

        try:
            clients = await self._proxy_router.get_clients_for_provider(
                provider.id,
                timeout_sec=timeout_sec,
            )
        except ProxyConfigError as exc:
            raise ProviderCallError(str(exc), error_code="PROXY_CONFIG_ERROR") from exc

        client = clients[0].client
        ollama_url = f"{endpoint_base}/api/chat"
        payload: dict[str, Any] = {
            "model": model_slug,
            "messages": messages,
            "stream": True,
        }

        accumulated_chars = 0
        prompt_tokens_est = max(4, sum(len(m.get("content", "")) for m in messages) // 4)
        try:
            async with client.stream("POST", ollama_url, json=payload) as resp:
                if resp.status_code == 404:
                    # Fallback for OpenAI-compatible local servers (e.g. LM Studio)
                    async for chunk in self._stream_openai_compat(client, endpoint_base, model_slug, messages):
                        yield chunk
                    return
                if resp.status_code >= 400:
                    body = (await resp.aread()).decode("utf-8", errors="replace")[:300]
                    raise ProviderCallError(
                        f"Local runtime error {resp.status_code}: {body}",
                        error_code=f"HTTP_{resp.status_code}",
                        status_code=resp.status_code,
                    )

                async for line in resp.aiter_lines():
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    msg = obj.get("message") or {}
                    thinking = msg.get("thinking")
                    if isinstance(thinking, str) and thinking:
                        accumulated_chars += len(thinking)
                        yield StreamChunk(delta_text=thinking, is_reasoning=True)
                    content = msg.get("content")
                    if isinstance(content, str) and content:
                        accumulated_chars += len(content)
                        yield StreamChunk(delta_text=content, is_reasoning=False)

                    if obj.get("done"):
                        yield StreamChunk(
                            delta_text="",
                            prompt_tokens=int(obj.get("prompt_eval_count") or prompt_tokens_est),
                            completion_tokens=int(
                                obj.get("eval_count") or max(1, accumulated_chars // 4)
                            ),
                            finish_reason="stop",
                        )
                        return

            yield StreamChunk(
                delta_text="",
                prompt_tokens=prompt_tokens_est,
                completion_tokens=max(1, accumulated_chars // 4),
                finish_reason="stop",
            )
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout) as exc:
            raise ProviderCallError(
                f"Local runtime {provider.id!r} unreachable: {exc}",
                error_code="LOCAL_UNREACHABLE",
                is_network_error=True,
            ) from exc

    async def _stream_openai_compat(
        self,
        client: httpx.AsyncClient,
        endpoint_base: str,
        model_slug: str,
        messages: list[dict[str, str]],
    ) -> AsyncIterator[StreamChunk]:
        url = f"{endpoint_base}/v1/chat/completions"
        payload = {"model": model_slug, "messages": messages, "stream": True}
        accumulated_chars = 0
        prompt_tokens_est = max(4, sum(len(m.get("content", "")) for m in messages) // 4)
        async with client.stream("POST", url, json=payload) as resp:
            if resp.status_code >= 400:
                body = (await resp.aread()).decode("utf-8", errors="replace")[:300]
                raise ProviderCallError(
                    f"Local OpenAI-compat error {resp.status_code}: {body}",
                    error_code=f"HTTP_{resp.status_code}",
                    status_code=resp.status_code,
                )
            async for line in resp.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                data_part = line[5:].strip()
                if data_part == "[DONE]":
                    break
                try:
                    obj = json.loads(data_part)
                except json.JSONDecodeError:
                    continue
                choices = obj.get("choices") or []
                if choices:
                    delta = choices[0].get("delta") or {}
                    text = delta.get("content")
                    if isinstance(text, str) and text:
                        accumulated_chars += len(text)
                        yield StreamChunk(delta_text=text)
        yield StreamChunk(
            delta_text="",
            prompt_tokens=prompt_tokens_est,
            completion_tokens=max(1, accumulated_chars // 4),
            finish_reason="stop",
        )

    async def ping(
        self,
        *,
        provider: ProviderStatus,
    ) -> tuple[bool, ProviderHealth, int, str, str | None, str | None]:
        t0 = time.perf_counter()
        endpoint_base = (provider.runtime_endpoint or provider.base_url or "").rstrip("/")
        if not endpoint_base:
            return False, ProviderHealth.UNAVAILABLE, 0, "Missing runtime_endpoint", None, None

        clients = await self._proxy_router.get_clients_for_provider(provider.id, timeout_sec=5.0)
        client = clients[0].client
        try:
            resp = await client.get(f"{endpoint_base}/api/tags")
            if resp.status_code == 404:
                resp = await client.get(f"{endpoint_base}/v1/models")
            elapsed = int((time.perf_counter() - t0) * 1000)
            if resp.status_code == 200:
                data = resp.json()
                models_list = data.get("models") or data.get("data") or []
                return (
                    True,
                    ProviderHealth.HEALTHY,
                    elapsed,
                    f"Online ({len(models_list)} local models)",
                    None,
                    None,
                )
            return False, ProviderHealth.DEGRADED, elapsed, f"HTTP {resp.status_code}", None, None
        except Exception as exc:
            elapsed = int((time.perf_counter() - t0) * 1000)
            return False, ProviderHealth.UNAVAILABLE, elapsed, f"Offline: {type(exc).__name__}", None, None
