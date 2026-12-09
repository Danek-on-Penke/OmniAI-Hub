"""Transport B — Optional background Playwright/CDP worker with soft import, tab semaphore, and passive challenge detection."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import random
import time
from collections.abc import AsyncIterator, Callable
from contextlib import suppress
from pathlib import Path
from typing import Any

from app.core.models import (
    WebAdapterRecipe,
    WebBridgePlaywrightTransportStatus,
    WebBridgeSettingsPayload,
)
from app.memory.embeddings import estimate_tokens
from app.providers.base import StreamChunk
from app.web_bridge.types import WebBridgeCallError, extract_json_dot_path

logger = logging.getLogger("omniai.web_bridge.playwright")

PLAYWRIGHT_INSTALL_CMD = (
    r"backend\.venv\Scripts\pip install playwright && backend\.venv\Scripts\playwright install chromium"
)

CustomPlaywrightExecutor = Callable[
    [WebAdapterRecipe, str, str, WebBridgeSettingsPayload],
    AsyncIterator[StreamChunk],
]


class PlaywrightWebBridgeWorker:
    """Local Playwright/CDP transport supporting persistent user_data_dir or external --remote-debugging-port."""

    def __init__(self, *, default_user_data_dir: Path) -> None:
        self._default_user_data_dir = default_user_data_dir
        self._semaphore = asyncio.Semaphore(2)
        self._configured_max_tabs = 2
        self._active_tabs = 0
        self._custom_executor: CustomPlaywrightExecutor | None = None
        self._simulated_installed: bool | None = None

    def configure_simulation(
        self,
        *,
        installed: bool | None = None,
        executor: CustomPlaywrightExecutor | None = None,
    ) -> None:
        """Inject an offline executor for deterministic unit/integration testing."""
        self._simulated_installed = installed
        self._custom_executor = executor

    def is_library_installed(self) -> bool:
        if self._simulated_installed is not None:
            return self._simulated_installed
        if self._custom_executor is not None:
            return True
        return importlib.util.find_spec("playwright") is not None

    def _sync_concurrency_limit(self, max_tabs: int) -> None:
        clamped = max(1, min(8, int(max_tabs)))
        if clamped != self._configured_max_tabs and self._active_tabs == 0:
            self._configured_max_tabs = clamped
            self._semaphore = asyncio.Semaphore(clamped)

    def is_ready(self, settings: WebBridgeSettingsPayload) -> bool:
        self._sync_concurrency_limit(settings.playwright_max_concurrent_tabs)
        return bool(settings.playwright_enabled and self.is_library_installed())

    async def get_status(
        self,
        settings: WebBridgeSettingsPayload,
        *,
        verify_filesystem: bool = False,
    ) -> WebBridgePlaywrightTransportStatus:
        self._sync_concurrency_limit(settings.playwright_max_concurrent_tabs)
        installed = self.is_library_installed()
        profile_dir = (
            settings.playwright_user_data_dir.strip()
            or str(self._default_user_data_dir)
        )
        cdp_url = (settings.playwright_cdp_url or "").strip() or None

        if not installed:
            detail = f"Playwright не установлен. Выполните: {PLAYWRIGHT_INSTALL_CMD}"
            ready = False
        elif not settings.playwright_enabled:
            detail = "Playwright установлен, фоновый воркер выключен в настройках."
            ready = False
        else:
            ready = True
            if verify_filesystem and not cdp_url:
                try:
                    Path(profile_dir).mkdir(parents=True, exist_ok=True)
                    mode_lbl = "headless" if settings.playwright_headless else "headed"
                    detail = f"Готов (профиль: {profile_dir}, режим: {mode_lbl}, макс. вкладок: {self._configured_max_tabs})."
                except OSError as exc:
                    ready = False
                    detail = f"Ошибка доступа к директории профиля {profile_dir}: {exc}"
            elif cdp_url:
                detail = f"Готов к подключению по внешнему CDP ({cdp_url}, макс. вкладок: {self._configured_max_tabs})."
            else:
                mode_lbl = "headless" if settings.playwright_headless else "headed"
                detail = f"Активен (профиль Chromium, режим: {mode_lbl}, вкладок: {self._active_tabs}/{self._configured_max_tabs})."

        return WebBridgePlaywrightTransportStatus(
            installed=installed,
            enabled=settings.playwright_enabled,
            ready=ready,
            headless=settings.playwright_headless,
            user_data_dir=profile_dir,
            cdp_url=cdp_url,
            max_concurrent_tabs=self._configured_max_tabs,
            active_tabs=self._active_tabs,
            install_command=PLAYWRIGHT_INSTALL_CMD,
            detail=detail,
        )

    async def stream_execute(
        self,
        *,
        recipe: WebAdapterRecipe,
        model_slug: str,
        scrubbed_prompt: str,
        settings: WebBridgeSettingsPayload,
        timeout_sec: float = 120.0,
    ) -> AsyncIterator[StreamChunk]:
        """Execute declarative recipe under tab concurrency guard with human pacing and SSE/DOM capture."""
        self._sync_concurrency_limit(settings.playwright_max_concurrent_tabs)
        if not self.is_library_installed():
            raise WebBridgeCallError(
                f"Playwright не установлен ({PLAYWRIGHT_INSTALL_CMD}).",
                error_code="PLAYWRIGHT_NOT_INSTALLED",
                adapter_id=recipe.id,
                display_name=recipe.display_name,
                target_url=recipe.base_url,
                transport="web_playwright",
            )
        if not settings.playwright_enabled:
            raise WebBridgeCallError(
                "Фоновый Playwright/CDP воркер отключён в настройках.",
                error_code="PLAYWRIGHT_DISABLED",
                adapter_id=recipe.id,
                display_name=recipe.display_name,
                target_url=recipe.base_url,
                transport="web_playwright",
            )

        async with self._semaphore:
            self._active_tabs += 1
            try:
                if self._custom_executor is not None:
                    async for chunk in self._custom_executor(
                        recipe,
                        model_slug,
                        scrubbed_prompt,
                        settings,
                    ):
                        yield chunk
                    return

                async for chunk in self._execute_real_playwright(
                    recipe=recipe,
                    scrubbed_prompt=scrubbed_prompt,
                    settings=settings,
                    timeout_sec=timeout_sec,
                ):
                    yield chunk
            finally:
                self._active_tabs = max(0, self._active_tabs - 1)

    @staticmethod
    async def _human_sleep(min_ms: int, max_ms: int) -> None:
        lo = max(10, min_ms)
        hi = max(lo, max_ms)
        await asyncio.sleep(random.uniform(lo, hi) / 1000.0)

    @staticmethod
    async def _first_visible_selector(page: Any, selectors: list[str]) -> str | None:
        for sel in selectors:
            with suppress(Exception):
                loc = page.locator(sel).first
                if await loc.count() > 0 and await loc.is_visible():
                    return sel
        return None

    async def _execute_real_playwright(
        self,
        *,
        recipe: WebAdapterRecipe,
        scrubbed_prompt: str,
        settings: WebBridgeSettingsPayload,
        timeout_sec: float,
    ) -> AsyncIterator[StreamChunk]:
        # Soft dynamic import so backend runs cleanly without playwright package installed
        pw_mod = importlib.import_module("playwright.async_api")
        async_playwright = pw_mod.async_playwright

        profile_dir = Path(
            settings.playwright_user_data_dir.strip()
            or str(self._default_user_data_dir)
        )
        cdp_url = (settings.playwright_cdp_url or "").strip() or None
        hb = recipe.human_behavior
        t0 = time.perf_counter()

        async with async_playwright() as pw:
            browser: Any = None
            context: Any = None
            page: Any = None
            owns_context = False
            try:
                if cdp_url:
                    browser = await pw.chromium.connect_over_cdp(cdp_url)
                    contexts = browser.contexts
                    context = contexts[0] if contexts else await browser.new_context()
                else:
                    profile_dir.mkdir(parents=True, exist_ok=True)
                    context = await pw.chromium.launch_persistent_context(
                        str(profile_dir),
                        headless=settings.playwright_headless,
                        viewport={"width": 1366, "height": 860},
                    )
                    owns_context = True

                page = await context.new_page()
                sse_queue: asyncio.Queue[str | Exception | None] = asyncio.Queue()

                async def _on_response(response: Any) -> None:
                    url = str(response.url)
                    if not any(pat in url for pat in recipe.network_intercept.sse_url_patterns):
                        return
                    if int(response.status) == 429:
                        await sse_queue.put(
                            WebBridgeCallError(
                                f"{recipe.display_name} вернул HTTP 429 Rate Limit.",
                                error_code="RATE_LIMITED",
                                adapter_id=recipe.id,
                                display_name=recipe.display_name,
                                target_url=url,
                                transport="web_playwright",
                                status_code=429,
                                retry_after_sec=240,
                            )
                        )
                        return
                    ctype = str(response.headers.get("content-type") or "").lower()
                    if "event-stream" in ctype:
                        with suppress(Exception):
                            body_text = await response.text()
                            for line in body_text.splitlines():
                                trimmed = line.strip()
                                if not trimmed.startswith("data:"):
                                    continue
                                raw_data = trimmed[5:].strip()
                                if not raw_data or raw_data == "[DONE]":
                                    continue
                                with suppress(json.JSONDecodeError):
                                    obj = json.loads(raw_data)
                                    for dpath in recipe.network_intercept.json_content_paths:
                                        extracted = extract_json_dot_path(obj, dpath)
                                        if extracted:
                                            await sse_queue.put(extracted)
                                            break

                page.on("response", lambda resp: asyncio.create_task(_on_response(resp)))
                await page.goto(recipe.base_url, wait_until="domcontentloaded", timeout=30000)
                await self._human_sleep(hb.min_delay_ms, hb.max_delay_ms)

                # Passive challenge & auth check — NEVER click, wait out, or bypass CAPTCHA!
                captcha_sel = await self._first_visible_selector(
                    page,
                    recipe.selectors.captcha_indicators,
                )
                if captcha_sel is not None:
                    raise WebBridgeCallError(
                        f"Сайт {recipe.display_name} запросил проверку безопасности ({captcha_sel}).",
                        error_code="CAPTCHA_REQUIRED",
                        adapter_id=recipe.id,
                        display_name=recipe.display_name,
                        target_url=str(page.url),
                        transport="web_playwright",
                        challenge_type="CAPTCHA_REQUIRED",
                        retry_after_sec=300,
                    )

                input_sel = await self._first_visible_selector(page, recipe.selectors.input)
                login_sel = await self._first_visible_selector(
                    page,
                    recipe.selectors.login_indicators,
                )
                if login_sel is not None and input_sel is None:
                    raise WebBridgeCallError(
                        f"Сайт {recipe.display_name} требует авторизации пользователя.",
                        error_code="LOGIN_REQUIRED",
                        adapter_id=recipe.id,
                        display_name=recipe.display_name,
                        target_url=str(page.url),
                        transport="web_playwright",
                        challenge_type="LOGIN_REQUIRED",
                        retry_after_sec=300,
                    )
                if input_sel is None:
                    raise WebBridgeCallError(
                        f"Поле ввода не найдено на {recipe.display_name} (возможно, требуется вход).",
                        error_code="LOGIN_REQUIRED",
                        adapter_id=recipe.id,
                        display_name=recipe.display_name,
                        target_url=str(page.url),
                        transport="web_playwright",
                        challenge_type="LOGIN_REQUIRED",
                        retry_after_sec=180,
                    )

                # Gentle human scroll & focus
                with suppress(Exception):
                    await page.mouse.wheel(0, random.randint(20, 90))
                await self._human_sleep(hb.min_delay_ms, hb.max_delay_ms)

                input_loc = page.locator(input_sel).first
                await input_loc.click()
                await self._human_sleep(hb.min_delay_ms // 2, hb.max_delay_ms // 2)

                if hb.typing_mode == "chunked_type":
                    step = 18
                    for idx in range(0, len(scrubbed_prompt), step):
                        piece = scrubbed_prompt[idx : idx + step]
                        await page.keyboard.insert_text(piece)
                        await self._human_sleep(max(15, hb.min_delay_ms // 4), max(45, hb.max_delay_ms // 4))
                else:
                    await page.keyboard.insert_text(scrubbed_prompt)

                await self._human_sleep(hb.min_delay_ms, hb.max_delay_ms)
                submit_sel = await self._first_visible_selector(
                    page,
                    recipe.selectors.submit_button,
                )
                if submit_sel is not None:
                    await page.locator(submit_sel).first.click()
                else:
                    await page.keyboard.press("Enter")

                # Stream via SSE queue or DOM diff polling with strict passive CAPTCHA check
                prev_dom_len = 0
                ttft_sent = False
                emitted_total = 0
                idle_ticks = 0
                deadline = time.monotonic() + timeout_sec

                while time.monotonic() < deadline:
                    captcha_mid = await self._first_visible_selector(
                        page,
                        recipe.selectors.captcha_indicators,
                    )
                    if captcha_mid is not None:
                        raise WebBridgeCallError(
                            f"Сайт {recipe.display_name} запросил проверку безопасности.",
                            error_code="CAPTCHA_REQUIRED",
                            adapter_id=recipe.id,
                            display_name=recipe.display_name,
                            target_url=str(page.url),
                            transport="web_playwright",
                            challenge_type="CAPTCHA_REQUIRED",
                            retry_after_sec=300,
                        )

                    drained_sse = False
                    while not sse_queue.empty():
                        item = await sse_queue.get()
                        if isinstance(item, Exception):
                            raise item
                        if isinstance(item, str) and item:
                            drained_sse = True
                            ttft = round((time.perf_counter() - t0) * 1000.0, 2) if not ttft_sent else None
                            ttft_sent = True
                            emitted_total += len(item)
                            idle_ticks = 0
                            yield StreamChunk(delta_text=item, ttft_ms=ttft)

                    if not drained_sse:
                        resp_sel = await self._first_visible_selector(
                            page,
                            recipe.selectors.response_container,
                        )
                        if resp_sel is not None:
                            nodes = page.locator(resp_sel)
                            cnt = await nodes.count()
                            if cnt > 0:
                                latest_txt = (await nodes.nth(cnt - 1).inner_text()).strip()
                                if len(latest_txt) > prev_dom_len and emitted_total == 0:
                                    delta = latest_txt[prev_dom_len:]
                                    prev_dom_len = len(latest_txt)
                                    ttft = (
                                        round((time.perf_counter() - t0) * 1000.0, 2)
                                        if not ttft_sent
                                        else None
                                    )
                                    ttft_sent = True
                                    idle_ticks = 0
                                    yield StreamChunk(delta_text=delta, ttft_ms=ttft)
                                elif prev_dom_len > 0 or emitted_total > 0:
                                    stop_sel = await self._first_visible_selector(
                                        page,
                                        recipe.selectors.stop_button,
                                    )
                                    if stop_sel is None:
                                        idle_ticks += 1
                                        if idle_ticks >= 3:
                                            break

                    await asyncio.sleep(0.35)

                final_chars = max(emitted_total, prev_dom_len)
                yield StreamChunk(
                    delta_text="",
                    finish_reason="stop",
                    prompt_tokens=estimate_tokens(scrubbed_prompt),
                    completion_tokens=max(1, final_chars // 4),
                )
            finally:
                if page is not None:
                    with suppress(Exception):
                        await page.close()
                if owns_context and context is not None:
                    with suppress(Exception):
                        await context.close()
                if browser is not None:
                    with suppress(Exception):
                        await browser.close()
