"""Shared normalized error and execution context types for Stage 6B Web-Chat Bridge."""

from __future__ import annotations

from app.core.models import RoutingTransportKind, WebBridgeChallengeType
from app.providers.base import ProviderCallError


class WebBridgeCallError(ProviderCallError):
    """Structured Web-Bridge failure preserving transport and passive challenge alerts."""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "WEB_BRIDGE_ERROR",
        adapter_id: str = "",
        display_name: str = "",
        target_url: str = "",
        transport: RoutingTransportKind = "web_extension",
        challenge_type: WebBridgeChallengeType | None = None,
        status_code: int | None = None,
        retry_after_sec: int | None = None,
    ) -> None:
        super().__init__(
            message,
            error_code=error_code,
            status_code=status_code,
            retry_after_sec=retry_after_sec,
            is_auth_error=(error_code == "LOGIN_REQUIRED"),
        )
        self.adapter_id = adapter_id
        self.display_name = display_name
        self.target_url = target_url
        self.transport = transport
        self.challenge_type = challenge_type


def extract_json_dot_path(obj: object, dot_path: str) -> str | None:
    """Safely extract a string leaf using a dot-separated path (e.g. 'choices.0.delta.content')."""
    curr: object = obj
    for part in dot_path.split("."):
        if isinstance(curr, dict):
            if part not in curr:
                return None
            curr = curr[part]
        elif isinstance(curr, list):
            if not part.isdigit():
                return None
            idx = int(part)
            if idx < 0 or idx >= len(curr):
                return None
            curr = curr[idx]
        else:
            return None
    if isinstance(curr, str) and curr:
        return curr
    return None
