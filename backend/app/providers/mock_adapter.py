"""Deterministic built-in mock provider adapter for offline dev and E2E verification."""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator

from app.core.models import ProviderHealth, ProviderStatus
from app.providers.base import ProviderAdapter, ProviderCallError, StreamChunk

_SECTION_SKILL_RE = re.compile(r"^## \[Активированный скилл:\s*(.+?)\]", re.MULTILINE)
_SECTION_OBSIDIAN_RE = re.compile(r"^### Источник (\[\[.+?\]\].*)$", re.MULTILINE)
_SECTION_FILE_RE = re.compile(r"^### Файл `([^`]+)`", re.MULTILINE)
_SECTION_PROJECT_RE = re.compile(r"^## \[Проект:\s*(.+?)\]", re.MULTILINE)


class MockProviderAdapter(ProviderAdapter):
    """Streams deterministic Markdown/code responses and reflects injected Stage 2 context."""

    @staticmethod
    def _extract_context_summary(messages: list[dict[str, str]]) -> list[str]:
        sys_parts = [
            msg.get("content", "")
            for msg in messages
            if msg.get("role") == "system" and "[OmniAI Hub Context]" in msg.get("content", "")
        ]
        if not sys_parts:
            return []
        ctx_text = "\n\n".join(sys_parts)
        lines: list[str] = ["\n#### Использованный локальный контекст (Stage 2)\n\n"]

        projects = _SECTION_PROJECT_RE.findall(ctx_text)
        skills = _SECTION_SKILL_RE.findall(ctx_text)
        obsidian_hits = _SECTION_OBSIDIAN_RE.findall(ctx_text)
        files = _SECTION_FILE_RE.findall(ctx_text)

        if projects:
            lines.append(f"- **Проект:** `{projects[0]}`\n")
        if skills:
            lines.append(f"- **Скиллы:** {', '.join(f'`{s}`' for s in skills)}\n")
        if obsidian_hits:
            lines.append(f"- **Obsidian:** {'; '.join(obsidian_hits)}\n")
        if files:
            lines.append(f"- **Файлы:** {', '.join(f'`{f}`' for f in files)}\n")

        # Include compact verbatim excerpts from each injected context section (Project, Skill, Obsidian, Files)
        section_excerpts: list[str] = []
        current_section = ""
        per_section_count: dict[str, int] = {}
        for raw_line in ctx_text.splitlines():
            stripped = raw_line.strip()
            if (
                not stripped
                or stripped.startswith(("### [OmniAI", "Используй приведённый", "```", "---"))
            ):
                continue
            if stripped.startswith("## ["):
                current_section = stripped
                per_section_count[current_section] = 0
                continue
            if stripped.startswith(("### Источник ", "### Файл ", "Описание:", "References available", "# ")):
                continue
            if current_section and per_section_count.get(current_section, 0) < 2:
                per_section_count[current_section] = per_section_count.get(current_section, 0) + 1
                section_excerpts.append(stripped[:160])

        if section_excerpts:
            lines.append("\n> " + " | ".join(section_excerpts[:10]) + "\n\n")

        return lines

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
        sys_len = sum(len(m.get("content", "")) for m in messages if m.get("role") == "system")
        prompt_tokens = max(8, (len(user_prompt.split()) + sys_len // 6) * 2 + 12)

        if slow_mode:
            chunks = [f"Шаг {idx}: потоковая генерация от `{model_slug}`.\n" for idx in range(1, 26)]
            delay = 0.08
        else:
            snippet = user_prompt.strip()[:120].replace("`", "'")
            context_chunks = self._extract_context_summary(messages)
            chunks = [
                f"### Ответ `{model_slug}`\n\n",
                f"Запрос обработан локальным детерминированным провайдером: **«{snippet}»**.\n\n",
                "- Контур: `direct_api` (`DIRECT`)\n",
                "- Стриминг: WebSocket `chat.delta` -> `chat.completed`\n",
                *context_chunks,
                "\n\n```python\ndef omniai_ping() -> dict[str, str]:\n",
                f'    return {{"model": "{model_slug}", "status": "ok"}}\n```\n\n',
                "| Параметр | Значение |\n",
                "| :--- | :--- |\n",
                f"| Модель | `{model_slug}` |\n",
                "| Режим | `mock_deterministic` |\n\n",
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
