"""Transport A — Browser Extension (MV3) declarative Web-Chat Bridge dispatcher over WebSocket."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from app.core.models import (
    WebAdapterRecipe,
    WebBridgeExtensionTransportStatus,
    WsDirection,
    WsEventEnvelope,
    WsEventType,
)
from app.handoff.service import HandoffService
from app.memory.embeddings import estimate_tokens
from app.providers.base import StreamChunk
from app.web_bridge.types import WebBridgeCallError

logger = logging.getLogger("omniai.web_bridge.extension")

SimulatedExtensionHandler = Callable[[dict[str, Any]], AsyncIterator[StreamChunk]]


@dataclass(slots=True)
class _PendingExtensionStream:
    request_id: str
    adapter_id: str
    display_name: str
    target_url: str
    queue: asyncio.Queue[dict[str, Any]]


class ExtensionWebBridgeTransport:
    """Dispatches declarative web_bridge.execute tasks to paired MV3 extension clients."""

    def __init__(self, *, handoff_service: HandoffService) -> None:
        self._handoff = handoff_service
        self._pending: dict[str, _PendingExtensionStream] = {}
        self._authorized_sites: set[str] = set()
        self._simulated_online: bool = False
        self._simulated_handler: SimulatedExtensionHandler | None = None
        self._handoff.set_web_bridge_event_callback(self.handle_ws_event)

    def configure_simulation(
        self,
        *,
        online: bool,
        authorized_sites: set[str] | None = None,
        handler: SimulatedExtensionHandler | None = None,
    ) -> None:
        """Deterministic hook for integration tests when no real Chrome process is attached."""
        self._simulated_online = online
        if authorized_sites is not None:
            self._authorized_sites = set(authorized_sites)
        self._simulated_handler = handler

    def is_online(self) -> bool:
        return self._simulated_online or self._handoff.has_connected_client()

    def has_authorized_session(self, adapter_id: str) -> bool:
        if adapter_id in self._authorized_sites:
            return True
        return self.is_online()

    async def get_status(self) -> WebBridgeExtensionTransportStatus:
        clients = await self._handoff.list_clients()
        paired_active = sum(1 for c in clients if not c.is_revoked)
        connected = self._handoff.connected_client_count() + (1 if self._simulated_online else 0)
        return WebBridgeExtensionTransportStatus(
            online=self.is_online(),
            connected_clients=connected,
            paired_clients=paired_active,
            authorized_sites=sorted(self._authorized_sites),
        )

    async def open_tab(self, *, adapter_id: str, target_url: str) -> bool:
        """Ask the connected MV3 extension to open/focus the target web-chat tab for manual verification."""
        if not self._handoff.has_connected_client():
            return False
        envelope = WsEventEnvelope(
            seq=0,
            direction=WsDirection.SERVER_TO_CLIENT,
            event_type=WsEventType.WEB_BRIDGE_OPEN_TAB,
            payload={
                "adapter_id": adapter_id,
                "target_url": target_url,
            },
        )
        return await self._handoff.broadcast_to_extensions(envelope)

    async def handle_ws_event(
        self,
        client_id: str,
        event_type: str,
        payload: dict[str, Any],
    ) -> None:
        del client_id
        if event_type == WsEventType.WEB_BRIDGE_STATUS.value:
            auth_sites = payload.get("authorized_sites")
            if isinstance(auth_sites, list):
                for s in auth_sites:
                    if isinstance(s, str) and s.strip():
                        self._authorized_sites.add(s.strip())

        req_id = payload.get("request_id")
        if not isinstance(req_id, str):
            return
        pending = self._pending.get(req_id)
        if pending is None:
            return
        await pending.queue.put({"event_type": event_type, "payload": payload})

    async def stream_execute(
        self,
        *,
        recipe: WebAdapterRecipe,
        model_slug: str,
        scrubbed_prompt: str,
        timeout_sec: float = 120.0,
    ) -> AsyncIterator[StreamChunk]:
        """Dispatch web_bridge.execute and stream response chunks back from MV3 extension."""
        if not self.is_online():
            raise WebBridgeCallError(
                "MV3 Browser Extension is offline.",
                error_code="EXTENSION_OFFLINE",
                adapter_id=recipe.id,
                display_name=recipe.display_name,
                target_url=recipe.base_url,
                transport="web_extension",
            )

        task_payload: dict[str, Any] = {
            "request_id": uuid4().hex,
            "adapter_id": recipe.id,
            "display_name": recipe.display_name,
            "target_url": recipe.base_url,
            "model_slug": model_slug,
            "prompt": scrubbed_prompt,
            "selectors": recipe.selectors.model_dump(mode="json"),
            "network_intercept": recipe.network_intercept.model_dump(mode="json"),
            "human_behavior": recipe.human_behavior.model_dump(mode="json"),
        }

        if self._simulated_handler is not None and not self._handoff.has_connected_client():
            async for chunk in self._simulated_handler(task_payload):
                yield chunk
            return

        req_id = str(task_payload["request_id"])
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        pending = _PendingExtensionStream(
            request_id=req_id,
            adapter_id=recipe.id,
            display_name=recipe.display_name,
            target_url=recipe.base_url,
            queue=queue,
        )
        self._pending[req_id] = pending
        t0 = time.perf_counter()
        ttft_recorded = False
        collected_len = 0

        try:
            envelope = WsEventEnvelope(
                seq=0,
                direction=WsDirection.SERVER_TO_CLIENT,
                event_type=WsEventType.WEB_BRIDGE_EXECUTE,
                payload=task_payload,
            )
            delivered = await self._handoff.broadcast_to_extensions(envelope)
            if not delivered:
                raise WebBridgeCallError(
                    "Failed to deliver web_bridge.execute to MV3 extension WebSocket.",
                    error_code="EXTENSION_DISCONNECTED",
                    adapter_id=recipe.id,
                    display_name=recipe.display_name,
                    target_url=recipe.base_url,
                    transport="web_extension",
                )

            while True:
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=timeout_sec)
                except TimeoutError as exc:
                    raise WebBridgeCallError(
                        f"Timed out waiting for response from {recipe.display_name} via MV3 extension.",
                        error_code="EXTENSION_TIMEOUT",
                        adapter_id=recipe.id,
                        display_name=recipe.display_name,
                        target_url=recipe.base_url,
                        transport="web_extension",
                    ) from exc

                evt_type = str(msg.get("event_type") or "")
                pl = msg.get("payload") or {}

                if evt_type == WsEventType.WEB_BRIDGE_CHUNK.value:
                    delta = str(pl.get("delta_text") or "")
                    if delta:
                        ttft = None
                        if not ttft_recorded:
                            ttft = round((time.perf_counter() - t0) * 1000.0, 2)
                            ttft_recorded = True
                        collected_len += len(delta)
                        yield StreamChunk(delta_text=delta, ttft_ms=ttft)

                elif evt_type == WsEventType.WEB_BRIDGE_STATUS.value:
                    st = str(pl.get("status") or "").upper()
                    detail = str(pl.get("detail") or f"{recipe.display_name} reported {st}")
                    tab_url = str(pl.get("tab_url") or recipe.base_url)
                    if st == "CAPTCHA_REQUIRED":
                        raise WebBridgeCallError(
                            detail,
                            error_code="CAPTCHA_REQUIRED",
                            adapter_id=recipe.id,
                            display_name=recipe.display_name,
                            target_url=tab_url,
                            transport="web_extension",
                            challenge_type="CAPTCHA_REQUIRED",
                            retry_after_sec=300,
                        )
                    if st == "LOGIN_REQUIRED":
                        self._authorized_sites.discard(recipe.id)
                        raise WebBridgeCallError(
                            detail,
                            error_code="LOGIN_REQUIRED",
                            adapter_id=recipe.id,
                            display_name=recipe.display_name,
                            target_url=tab_url,
                            transport="web_extension",
                            challenge_type="LOGIN_REQUIRED",
                            retry_after_sec=300,
                        )
                    if st == "RATE_LIMITED":
                        raise WebBridgeCallError(
                            detail,
                            error_code="RATE_LIMITED",
                            adapter_id=recipe.id,
                            display_name=recipe.display_name,
                            target_url=tab_url,
                            transport="web_extension",
                            status_code=429,
                            retry_after_sec=180,
                        )
                    if st == "FAILED":
                        raise WebBridgeCallError(
                            detail,
                            error_code="EXTENSION_EXEC_FAILED",
                            adapter_id=recipe.id,
                            display_name=recipe.display_name,
                            target_url=tab_url,
                            transport="web_extension",
                        )

                elif evt_type == WsEventType.WEB_BRIDGE_COMPLETED.value:
                    self._authorized_sites.add(recipe.id)
                    final_text = str(pl.get("final_text") or "")
                    if collected_len == 0 and final_text:
                        ttft = round((time.perf_counter() - t0) * 1000.0, 2)
                        yield StreamChunk(delta_text=final_text, ttft_ms=ttft)
                        collected_len = len(final_text)
                    yield StreamChunk(
                        delta_text="",
                        finish_reason="stop",
                        prompt_tokens=estimate_tokens(scrubbed_prompt),
                        completion_tokens=max(1, collected_len // 4),
                    )
                    break
        finally:
            self._pending.pop(req_id, None)
