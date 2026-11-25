"""Deterministic built-in mock provider adapter for offline dev and E2E verification."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

from app.core.models import ProviderHealth, ProviderStatus
from app.providers.base import ProviderAdapter, ProviderCallError, StreamChunk


class MockProviderAdapter(ProviderAdapter):
    """Streams deterministic Markdown/code responses and simulates 429/500/slow triggers."""

    async def stream_chat(
        self,
        *,
        provider: ProviderStatus,
        model_slug: str,
        messages: list[dict[str, str]],
        timeout_sec: float = 60.0,
    ) -> AsyncIterator[StreamChunk]:
        del provider, timeout_sec
        user_prompt = ""
        for msg in reversed(messages):
            if msg.get("role") == "user":
                user_prompt = msg.get("content", "")
                break

        if "[mock:429]" in user_prompt:
            raise ProviderCallError(
                "Mock simulated HTTP 429 rate limit exceeded",
                error_code="RATE_LIMIT",
                status_code=429,
                retry_after_sec=60,
            )
        if "[mock:500]" in user_prompt:
            raise ProviderCallError(
                "Mock simulated HTTP 500 internal server error",
                error_code="UPSTREAM_ERROR",
                status_code=500,
            )
        if "[mock:401]" in user_prompt:
            raise ProviderCallError(
                "Mock simulated HTTP 401 unauthorized",
                error_code="AUTH_401",
                status_code=401,
                is_auth_error=True,
            )

        slow_mode = "[mock:slow]" in user_prompt
        prompt_tokens = max(8, len(user_prompt.split()) * 2 + 12)

        if slow_mode:
            chunks = [f"Шаг {idx}: потоковая генерация от `{model_slug}`.\n" for idx in range(1, 26)]
            delay = 0.08
        else:
            snippet = user_prompt.strip()[:120].replace("`", "'")
            chunks = [
                f"### Ответ `{model_slug}`\n\n",
                f"Запрос обработан локальным детерминированным провайдером: **«{snippet}»**.\n\n",
                "- Контур: `direct_api` (`DIRECT`)\n",
                "- Стриминг: WebSocket `chat.delta` -> `chat.completed`\n\n",
                "```python\ndef omniai_ping() -> dict[str, str]:\n",
                f'    return {{"model": "{model_slug}", "status": "ok"}}\n```\n\n',
                "| Параметр | Значение |\n| :--- | :--- |\n",
                f"| Модель | `{model_slug}` |\n| Режим | `mock_deterministic` |\n",
            ]
            delay = 0.01

        total_chars = 0
        for part in chunks:
            await asyncio.sleep(delay)
            total_chars += len(part)
            yield StreamChunk(delta_text=part)

        completion_tokens = max(12, total_chars // 4)
        yield StreamChunk(
            delta_text="",
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            finish_reason="stop",
        )

    async def ping(
        self,
        *,
        provider: ProviderStatus,
    ) -> tuple[bool, ProviderHealth, int, str, str | None, str | None]:
        del provider
        return True, ProviderHealth.HEALTHY, 1, "Built-in mock provider ready", None, None
