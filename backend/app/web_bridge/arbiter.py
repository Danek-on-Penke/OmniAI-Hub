# ruff: noqa: RUF001
"""Smart ChannelArbiter & Contour D WebBridgeProviderAdapter with mandatory DLP Secret Scrubber."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Any, cast
from uuid import uuid4

from app.core.database import AuditLogger, DatabaseManager
from app.core.dlp_guard import scrub_secrets_for_egress
from app.core.models import (
    AuditSeverity,
    ProviderHealth,
    ProviderStatus,
    RoutingTransportKind,
    WebAdapterRecipe,
    WebBridgeArbiterPolicy,
    WebBridgeChallengeType,
    WebBridgeSettingsPayload,
    WebBridgeSettingsUpdateRequest,
    WebBridgeStatusResponse,
    WebBridgeTransportName,
    WsDirection,
    WsEventType,
    utc_now_iso,
)
from app.core.security import SecretRedactor
from app.providers.base import ProviderAdapter, StreamChunk
from app.web_bridge.adapter_loader import WebAdapterLoader, WebAdapterNotFoundError
from app.web_bridge.extension_transport import ExtensionWebBridgeTransport
from app.web_bridge.playwright_worker import PlaywrightWebBridgeWorker
from app.web_bridge.types import WebBridgeCallError

WsEmitCallback = Callable[[WsDirection, WsEventType, dict[str, Any]], Awaitable[Any]]


@dataclass(slots=True)
class WebTransportPlan:
    primary: WebBridgeTransportName | None
    fallback: WebBridgeTransportName | None
    routing_transport: RoutingTransportKind | None
    reason: str


@dataclass(slots=True)
class ChannelDecision:
    channel: LiteralChannel
    transport: RoutingTransportKind
    adapter_id: str | None
    fallback_transport: WebBridgeTransportName | None
    reason: str


LiteralChannel = str  # "api" | "web_bridge" | "unavailable"


def _transport_to_routing_kind(name: WebBridgeTransportName) -> RoutingTransportKind:
    return "web_extension" if name == "extension" else "web_playwright"


class ChannelArbiter:
    """Arbitrates between Free API pool, MV3 Browser Extension, and background Playwright/CDP worker."""

    def __init__(
        self,
        *,
        db: DatabaseManager,
        loader: WebAdapterLoader,
        extension_transport: ExtensionWebBridgeTransport,
        playwright_worker: PlaywrightWebBridgeWorker,
        audit: AuditLogger,
        redactor: SecretRedactor,
        ws_emit: WsEmitCallback | None = None,
    ) -> None:
        self._db = db
        self._loader = loader
        self._extension = extension_transport
        self._playwright = playwright_worker
        self._audit = audit
        self._redactor = redactor
        self._ws_emit = ws_emit

    @property
    def loader(self) -> WebAdapterLoader:
        return self._loader

    @property
    def extension_transport(self) -> ExtensionWebBridgeTransport:
        return self._extension

    @property
    def playwright_worker(self) -> PlaywrightWebBridgeWorker:
        return self._playwright

    async def get_settings(self) -> WebBridgeSettingsPayload:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT * FROM web_bridge_settings WHERE id = 'default';"
            )
            row = await cur.fetchone()
            await cur.close()
        finally:
            await conn.close()

        if row is None:
            return WebBridgeSettingsPayload()
        return WebBridgeSettingsPayload(
            arbiter_policy=cast("WebBridgeArbiterPolicy", str(row["arbiter_policy"])),
            playwright_enabled=bool(row["playwright_enabled"]),
            playwright_headless=bool(row["playwright_headless"]),
            playwright_user_data_dir=str(row["playwright_user_data_dir"] or ""),
            playwright_cdp_url=(str(row["playwright_cdp_url"]).strip() or None)
            if row["playwright_cdp_url"]
            else None,
            playwright_max_concurrent_tabs=int(row["playwright_max_concurrent_tabs"] or 2),
        )

    async def update_settings(
        self,
        req: WebBridgeSettingsUpdateRequest,
    ) -> WebBridgeSettingsPayload:
        current = await self.get_settings()
        updated = WebBridgeSettingsPayload(
            arbiter_policy=req.arbiter_policy
            if req.arbiter_policy is not None
            else current.arbiter_policy,
            playwright_enabled=req.playwright_enabled
            if req.playwright_enabled is not None
            else current.playwright_enabled,
            playwright_headless=req.playwright_headless
            if req.playwright_headless is not None
            else current.playwright_headless,
            playwright_user_data_dir=req.playwright_user_data_dir.strip()
            if req.playwright_user_data_dir is not None
            else current.playwright_user_data_dir,
            playwright_cdp_url=(req.playwright_cdp_url.strip() or None)
            if req.playwright_cdp_url is not None
            else current.playwright_cdp_url,
            playwright_max_concurrent_tabs=req.playwright_max_concurrent_tabs
            if req.playwright_max_concurrent_tabs is not None
            else current.playwright_max_concurrent_tabs,
        )
        now = utc_now_iso()
        conn = await self._db.open_connection()
        try:
            await conn.execute(
                """
                UPDATE web_bridge_settings
                SET arbiter_policy = ?,
                    playwright_enabled = ?,
                    playwright_headless = ?,
                    playwright_user_data_dir = ?,
                    playwright_cdp_url = ?,
                    playwright_max_concurrent_tabs = ?,
                    updated_at = ?
                WHERE id = 'default';
                """,
                (
                    updated.arbiter_policy,
                    1 if updated.playwright_enabled else 0,
                    1 if updated.playwright_headless else 0,
                    updated.playwright_user_data_dir,
                    updated.playwright_cdp_url,
                    updated.playwright_max_concurrent_tabs,
                    now,
                ),
            )
            await conn.commit()
        finally:
            await conn.close()

        await self._audit.log_event(
            event_type="WEB_BRIDGE_SETTINGS_UPDATED",
            actor="user",
            severity=AuditSeverity.INFO,
            payload=updated.model_dump(mode="json"),
        )
        return updated

    async def get_available_transports(self) -> list[WebBridgeTransportName]:
        settings = await self.get_settings()
        available: list[WebBridgeTransportName] = []
        if self._extension.is_online():
            available.append("extension")
        if self._playwright.is_ready(settings):
            available.append("playwright")
        return available

    async def get_status_summary(self) -> WebBridgeStatusResponse:
        settings = await self.get_settings()
        ext_status = await self._extension.get_status()
        pw_status = await self._playwright.get_status(settings)
        transports = await self.get_available_transports()
        adapters = await self._loader.list_adapters(available_transports=transports)
        return WebBridgeStatusResponse(
            extension=ext_status,
            playwright=pw_status,
            settings=settings,
            adapters_count=len(adapters),
            enabled_adapters_count=sum(1 for a in adapters if a.enabled),
        )

    async def choose_web_transport(
        self,
        recipe: WebAdapterRecipe,
        *,
        explicit_web: bool = False,
    ) -> WebTransportPlan:
        """Select optimal Web-Bridge transport (Extension vs Playwright/CDP) for a recipe."""
        settings = await self.get_settings()
        if settings.arbiter_policy == "api_only" and not explicit_web:
            return WebTransportPlan(
                primary=None,
                fallback=None,
                routing_transport=None,
                reason="Политика Арбитра «Только API»: веб-мост отключён для автоматической маршрутизации",
            )

        exec_ok, exec_reason = await self._loader.check_executable(recipe.id)
        if not exec_ok:
            return WebTransportPlan(
                primary=None,
                fallback=None,
                routing_transport=None,
                reason=f"Адаптер {recipe.id} недоступен: {exec_reason}",
            )

        ext_online = self._extension.is_online()
        pw_ready = self._playwright.is_ready(settings)

        if not ext_online and not pw_ready:
            return WebTransportPlan(
                primary=None,
                fallback=None,
                routing_transport=None,
                reason="Оба транспорта веб-моста оффлайн (расширение не подключено, Playwright/CDP не активен)",
            )

        policy = settings.arbiter_policy
        if policy == "prefer_extension":
            if ext_online:
                fb: WebBridgeTransportName | None = "playwright" if pw_ready else None
                return WebTransportPlan(
                    primary="extension",
                    fallback=fb,
                    routing_transport="web_extension",
                    reason=f"Приоритет Расширения: живой браузер онлайн для {recipe.display_name}",
                )
            return WebTransportPlan(
                primary="playwright",
                fallback=None,
                routing_transport="web_playwright",
                reason=f"Расширение оффлайн -> резервный Playwright/CDP для {recipe.display_name}",
            )

        if policy == "prefer_playwright":
            if recipe.antibot_strictness == "high" and ext_online and not pw_ready:
                return WebTransportPlan(
                    primary="extension",
                    fallback=None,
                    routing_transport="web_extension",
                    reason=f"Playwright недоступен -> выбран живой браузер (Extension) для {recipe.display_name}",
                )
            if pw_ready:
                fb_ext: WebBridgeTransportName | None = "extension" if ext_online else None
                return WebTransportPlan(
                    primary="playwright",
                    fallback=fb_ext,
                    routing_transport="web_playwright",
                    reason=f"Приоритет Playwright: выбран фоновый Playwright/CDP воркер для {recipe.display_name}",
                )
            return WebTransportPlan(
                primary="extension",
                fallback=None,
                routing_transport="web_extension",
                reason=f"Playwright оффлайн -> резервное Расширение (Extension) для {recipe.display_name}",
            )

        # Default 'auto' policy (safest & most cost-effective):
        # 1) High antibot strictness or online authorized Extension -> prefer Extension (live browser)
        # 2) Extension offline (e.g. remote Tailscale request) & Playwright active -> Playwright/CDP
        if recipe.antibot_strictness == "high" and ext_online:
            return WebTransportPlan(
                primary="extension",
                fallback="playwright" if pw_ready else None,
                routing_transport="web_extension",
                reason=(
                    f"Арбитр (Авто): высокий антибот ({recipe.display_name}, strictness=high) "
                    "-> выбран живой браузер через Extension"
                ),
            )
        if ext_online:
            auth_note = (
                "с активной сессией"
                if self._extension.has_authorized_session(recipe.id)
                else "онлайн"
            )
            return WebTransportPlan(
                primary="extension",
                fallback="playwright" if pw_ready else None,
                routing_transport="web_extension",
                reason=f"Арбитр (Авто): расширение браузера {auth_note} -> безопасный канал Extension",
            )

        return WebTransportPlan(
            primary="playwright",
            fallback=None,
            routing_transport="web_playwright",
            reason=(
                f"Арбитр (Авто): расширение оффлайн -> автоматический выбор фонового "
                f"Playwright/CDP воркера для {recipe.display_name}"
            ),
        )

    async def choose_web_transport_by_id(
        self,
        adapter_id: str,
        *,
        explicit_web: bool = False,
    ) -> WebTransportPlan:
        try:
            recipe = await self._loader.get_recipe(adapter_id)
        except WebAdapterNotFoundError:
            return WebTransportPlan(
                primary=None,
                fallback=None,
                routing_transport=None,
                reason=f"Рецепт {adapter_id} не найден",
            )
        return await self.choose_web_transport(recipe, explicit_web=explicit_web)

    async def decide_channel(
        self,
        *,
        has_free_api_quota: bool,
        adapter_id: str,
        explicit_web: bool = False,
    ) -> ChannelDecision:
        """High-level arbitration between Free API pool and Web-Chat Bridge transports."""
        if has_free_api_quota and not explicit_web:
            return ChannelDecision(
                channel="api",
                transport="api",
                adapter_id=None,
                fallback_transport=None,
                reason=(
                    "Арбитр: доступен бесплатный API подходящего класса с живой квотой "
                    "(быстрее, стабильнее и нулевой риск для веб-аккаунтов)"
                ),
            )

        plan = await self.choose_web_transport_by_id(adapter_id, explicit_web=explicit_web)
        if plan.routing_transport is None or plan.primary is None:
            return ChannelDecision(
                channel="unavailable",
                transport="api",
                adapter_id=adapter_id,
                fallback_transport=None,
                reason=plan.reason,
            )
        return ChannelDecision(
            channel="web_bridge",
            transport=plan.routing_transport,
            adapter_id=adapter_id,
            fallback_transport=plan.fallback,
            reason=plan.reason,
        )

    async def record_challenge_or_failure(
        self,
        exc: WebBridgeCallError,
        *,
        conversation_id: str | None = None,
        message_id: str | None = None,
    ) -> None:
        """Apply cooldown, emit UI challenge alert on CAPTCHA/Login, and write immutable audit log."""
        adapter_id = exc.adapter_id
        safe_detail = self._redactor.redact(exc.message)

        if exc.error_code in {"CAPTCHA_REQUIRED", "LOGIN_REQUIRED"}:
            challenge_type = cast("WebBridgeChallengeType", exc.error_code)
            cd_sec = exc.retry_after_sec or 300
            until_iso = await self._loader.set_cooldown(
                adapter_id,
                error_code=exc.error_code,
                message=safe_detail,
                cooldown_sec=cd_sec,
            )
            await self._audit.log_event(
                event_type="WEB_BRIDGE_CHALLENGE",
                actor="web_bridge",
                severity=AuditSeverity.WARN,
                target_type="web_adapter",
                target_id=adapter_id,
                payload={
                    "challenge_type": challenge_type,
                    "transport": exc.transport,
                    "cooldown_until": until_iso,
                    "detail": safe_detail,
                },
            )
            if self._ws_emit is not None:
                await self._ws_emit(
                    WsDirection.SERVER_TO_CLIENT,
                    WsEventType.WEB_BRIDGE_CHALLENGE,
                    {
                        "challenge_id": uuid4().hex,
                        "conversation_id": conversation_id,
                        "message_id": message_id,
                        "adapter_id": adapter_id,
                        "display_name": exc.display_name or adapter_id,
                        "target_url": exc.target_url,
                        "challenge_type": challenge_type,
                        "transport": exc.transport,
                        "detail": safe_detail,
                    },
                )
            return

        if exc.error_code == "RATE_LIMITED" or exc.status_code == 429:
            until_iso = await self._loader.set_cooldown(
                adapter_id,
                error_code="RATE_LIMITED",
                message=safe_detail,
                cooldown_sec=exc.retry_after_sec or 240,
            )
            await self._audit.log_event(
                event_type="WEB_BRIDGE_RATE_LIMITED",
                actor="web_bridge",
                severity=AuditSeverity.WARN,
                target_type="web_adapter",
                target_id=adapter_id,
                payload={
                    "transport": exc.transport,
                    "cooldown_until": until_iso,
                    "detail": safe_detail,
                },
            )

    async def open_adapter_tab_and_clear_cooldown(
        self,
        adapter_id: str,
    ) -> tuple[str, bool, bool]:
        """Clear CAPTCHA/Login cooldown and ask connected MV3 extension to open/focus tab."""
        recipe = await self._loader.get_recipe(adapter_id)
        await self._loader.patch_adapter(adapter_id, reset_cooldown=True)
        dispatched = await self._extension.open_tab(
            adapter_id=adapter_id,
            target_url=recipe.base_url,
        )
        await self._audit.log_event(
            event_type="WEB_BRIDGE_TAB_OPENED",
            actor="user",
            severity=AuditSeverity.INFO,
            target_type="web_adapter",
            target_id=adapter_id,
            payload={"target_url": recipe.base_url, "dispatched_to_extension": dispatched},
        )
        return recipe.base_url, dispatched, True


class WebBridgeProviderAdapter(ProviderAdapter):
    """Contour D ProviderAdapter executing Web-Chat recipes with mandatory DLP scrubbing and transport fallback."""

    def __init__(
        self,
        *,
        arbiter: ChannelArbiter,
        redactor: SecretRedactor,
        audit: AuditLogger,
    ) -> None:
        self._arbiter = arbiter
        self._redactor = redactor
        self._audit = audit
        self.last_execution_meta: dict[str, Any] = {}

    @staticmethod
    def compose_and_scrub_messages(
        messages: list[dict[str, str]],
        redactor: SecretRedactor | None = None,
    ) -> tuple[str, int]:
        """Mandatory DLP Secret Scrubber pass before ANY Web-Chat Bridge egress."""
        user_turns: list[str] = []
        prior_turns: list[str] = []
        total_redacted = 0

        non_system = [m for m in messages if m.get("role") != "system"]
        for idx, msg in enumerate(non_system):
            role = str(msg.get("role") or "user")
            raw_content = str(msg.get("content") or "").strip()
            if not raw_content:
                continue
            dlp_res = scrub_secrets_for_egress(raw_content)
            clean_text = dlp_res.text
            total_redacted += dlp_res.redacted_count
            if redactor is not None:
                after_vault = redactor.redact(clean_text)
                if after_vault != clean_text:
                    total_redacted += 1
                    clean_text = after_vault

            if idx == len(non_system) - 1 and role == "user":
                user_turns.append(clean_text)
            else:
                label = "Пользователь" if role == "user" else "Ассистент"
                prior_turns.append(f"{label}: {clean_text}")

        latest_prompt = "\n\n".join(user_turns) if user_turns else ""
        if prior_turns:
            recent_context = "\n".join(prior_turns[-4:])
            combined = f"Контекст диалога:\n{recent_context}\n\nЗапрос:\n{latest_prompt}"
        else:
            combined = latest_prompt

        # Final DLP pass on combined text for defense-in-depth
        final_scrub = scrub_secrets_for_egress(combined)
        total_redacted += final_scrub.redacted_count
        return final_scrub.text, total_redacted

    async def stream_chat(
        self,
        *,
        provider: ProviderStatus,
        model_slug: str,
        messages: list[dict[str, str]],
        timeout_sec: float = 120.0,
        conversation_id: str | None = None,
        message_id: str | None = None,
    ) -> AsyncIterator[StreamChunk]:
        recipe = await self._arbiter.loader.get_recipe(provider.id)
        plan = await self._arbiter.choose_web_transport(recipe, explicit_web=True)
        if plan.primary is None or plan.routing_transport is None:
            raise WebBridgeCallError(
                plan.reason,
                error_code="WEB_BRIDGE_UNAVAILABLE",
                adapter_id=recipe.id,
                display_name=recipe.display_name,
                target_url=recipe.base_url,
            )

        scrubbed_prompt, dlp_count = self.compose_and_scrub_messages(messages, self._redactor)
        settings = await self._arbiter.get_settings()

        transports_to_try: list[WebBridgeTransportName] = [plan.primary]
        if plan.fallback is not None and plan.fallback not in transports_to_try:
            transports_to_try.append(plan.fallback)

        last_exc: WebBridgeCallError | None = None
        for idx, t_name in enumerate(transports_to_try):
            r_kind = _transport_to_routing_kind(t_name)
            emitted_any = False
            try:
                await self._arbiter.loader.record_request(recipe.id, r_kind)
                self.last_execution_meta[message_id or "latest"] = {
                    "transport_used": r_kind,
                    "arbiter_reason": plan.reason
                    if idx == 0
                    else f"{plan.reason} (резервный транспорт: {r_kind})",
                    "dlp_redacted_count": dlp_count,
                }
                if t_name == "extension":
                    stream = self._arbiter.extension_transport.stream_execute(
                        recipe=recipe,
                        model_slug=model_slug,
                        scrubbed_prompt=scrubbed_prompt,
                        timeout_sec=timeout_sec,
                    )
                else:
                    stream = self._arbiter.playwright_worker.stream_execute(
                        recipe=recipe,
                        model_slug=model_slug,
                        scrubbed_prompt=scrubbed_prompt,
                        settings=settings,
                        timeout_sec=timeout_sec,
                    )

                async for chunk in stream:
                    if chunk.delta_text:
                        emitted_any = True
                    yield chunk
                return
            except WebBridgeCallError as exc:
                last_exc = exc
                await self._arbiter.record_challenge_or_failure(
                    exc,
                    conversation_id=conversation_id,
                    message_id=message_id,
                )
                # Never retry CAPTCHA/LOGIN/429 on the same site with a second transport!
                if (
                    emitted_any
                    or exc.error_code in {"CAPTCHA_REQUIRED", "LOGIN_REQUIRED", "RATE_LIMITED"}
                    or idx + 1 >= len(transports_to_try)
                ):
                    raise

                next_t = transports_to_try[idx + 1]
                await self._audit.log_event(
                    event_type="WEB_BRIDGE_TRANSPORT_FALLBACK",
                    actor="web_bridge",
                    severity=AuditSeverity.WARN,
                    target_type="web_adapter",
                    target_id=recipe.id,
                    payload={
                        "from_transport": t_name,
                        "to_transport": next_t,
                        "error_code": exc.error_code,
                        "reason": self._redactor.redact(exc.message),
                    },
                )

        if last_exc is not None:
            raise last_exc

    async def ping(
        self,
        *,
        provider: ProviderStatus,
    ) -> tuple[bool, ProviderHealth, int, str, str | None, str | None]:
        plan = await self._arbiter.choose_web_transport_by_id(provider.id, explicit_web=True)
        if plan.routing_transport is not None:
            return (
                True,
                ProviderHealth.HEALTHY,
                1,
                f"Web-Bridge готов ({plan.routing_transport}): {plan.reason}",
                provider.origin_country,
                None,
            )
        return (
            False,
            ProviderHealth.UNAVAILABLE,
            1,
            plan.reason,
            provider.origin_country,
            None,
        )
