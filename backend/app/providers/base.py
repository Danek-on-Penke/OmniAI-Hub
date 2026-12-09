"""Base adapter contracts and normalized streaming types for all integration contours."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from app.core.models import ProviderHealth, ProviderStatus


@dataclass(slots=True)
class StreamChunk:
    """Normalized delta chunk yielded by provider adapters."""

    delta_text: str = ""
    is_reasoning: bool = False
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    reasoning_tokens: int | None = None
    finish_reason: str | None = None
    rate_limit_headers: dict[str, str] = field(default_factory=dict)
    key_slot_used: str | None = None
    ttft_ms: float | None = None
    tool_calls_delta: list[dict[str, Any]] | None = None


class ProviderCallError(RuntimeError):
    """Normalized upstream/runtime error mapped to Circuit Breaker actions."""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "PROVIDER_ERROR",
        status_code: int | None = None,
        retry_after_sec: int | None = None,
        is_geo_blocked: bool = False,
        is_auth_error: bool = False,
        is_network_error: bool = False,
        partial_content: str = "",
    ) -> None:
        super().__init__(message)
        self.message = message
        self.error_code = error_code
        self.status_code = status_code
        self.retry_after_sec = retry_after_sec
        self.is_geo_blocked = is_geo_blocked
        self.is_auth_error = is_auth_error
        self.is_network_error = is_network_error
        self.partial_content = partial_content


class ProviderAdapter(ABC):
    """Abstract adapter interface implemented by Contour A, B, and Mock adapters."""

    @abstractmethod
    def stream_chat(
        self,
        *,
        provider: ProviderStatus,
        model_slug: str,
        messages: list[dict[str, str]],
        timeout_sec: float = 60.0,
    ) -> AsyncIterator[StreamChunk]:
        """Stream normalized text/reasoning deltas and final token counts."""

    @abstractmethod
    async def ping(
        self,
        *,
        provider: ProviderStatus,
    ) -> tuple[bool, ProviderHealth, int, str, str | None, str | None]:
        """Probe provider reachability via its configured proxy policy.

        Returns: (ok, health, latency_ms, detail, egress_country, egress_ip).
        """
