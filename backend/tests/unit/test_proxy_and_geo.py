"""Unit and integration tests for ProxyRouter (trust_env=False, socks5h, PROXY_POOL) and GeoDriftChecker."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest

from app.core.config import load_settings
from app.core.database import AuditLogger, DatabaseManager
from app.core.models import CircuitState, ProviderHealth, ProxyPolicy
from app.core.security import SecretRedactor, SecretVault
from app.core.yaml_loader import load_providers_config
from app.network.geo_drift import GeoDriftChecker
from app.network.proxy_router import ProxyConfigError, ProxyRouter, build_proxy_url
from app.providers.circuit_breaker import CircuitBreakerService
from app.providers.direct_api import DirectApiAdapter
from app.providers.quota_ledger import QuotaLedgerService
from app.providers.registry import ProviderRegistryService


class InMemoryKeyring:
    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service_name: str, username: str) -> str | None:
        return self.store.get((service_name, username))

    def set_password(self, service_name: str, username: str, password: str) -> None:
        self.store[(service_name, username)] = password

    def delete_password(self, service_name: str, username: str) -> None:
        self.store.pop((service_name, username), None)


@pytest.mark.asyncio
async def test_proxy_router_direct_uses_trust_env_false_even_with_os_proxy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9999")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9999")
    monkeypatch.setenv("ALL_PROXY", "socks5://127.0.0.1:9999")

    settings = load_settings(argv=["--data-dir", str(tmp_path)], environ={})
    settings.ensure_directories()
    db = DatabaseManager(settings.effective_db_path, settings.repo_root / "schemas" / "database.sql")
    await db.initialize()
    await db.seed_registry(load_providers_config(settings), include_mock=True)

    redactor = SecretRedactor()
    vault = SecretVault(redactor=redactor, backend=InMemoryKeyring())
    router = ProxyRouter(db=db, vault=vault, redactor=redactor)
    try:
        clients = await router.get_clients_for_provider("gigachat")
        assert len(clients) == 1
        assert clients[0].proxy_policy == ProxyPolicy.DIRECT
        assert clients[0].client.trust_env is False
        assert not clients[0].client._mounts  # No proxy mounts attached
    finally:
        await router.aclose()


def test_build_proxy_url_socks5h_and_redaction() -> None:
    redactor = SecretRedactor()
    vault = SecretVault(redactor=redactor, backend=InMemoryKeyring())
    vault.set_secret("keyring://OmniAIHub/proxy:pin_de_google", "alice:s3cr3tPass!")

    url = build_proxy_url(
        scheme="socks5h",
        host="de-res.example.net",
        port=1080,
        credential_ref="keyring://OmniAIHub/proxy:pin_de_google",
        vault=vault,
        redactor=redactor,
    )
    assert url == "socks5h://alice:s3cr3tPass%21@de-res.example.net:1080"
    scrubbed = redactor.redact(f"Proxy error on {url}")
    assert "s3cr3tPass" not in scrubbed
    assert "alice" not in scrubbed

    with pytest.raises(ProxyConfigError, match="socks5h"):
        build_proxy_url(
            scheme="socks5",
            host="127.0.0.1",
            port=1080,
            credential_ref=None,
            vault=vault,
            redactor=redactor,
        )


@pytest.mark.asyncio
async def test_geo_drift_mismatch_blocks_static_pinned_provider_before_request(
    tmp_path: Path,
) -> None:
    settings = load_settings(argv=["--data-dir", str(tmp_path)], environ={})
    settings.ensure_directories()
    db = DatabaseManager(settings.effective_db_path, settings.repo_root / "schemas" / "database.sql")
    await db.initialize()
    await db.seed_registry(load_providers_config(settings), include_mock=False)

    redactor = SecretRedactor()
    vault = SecretVault(redactor=redactor, backend=InMemoryKeyring())
    vault.set_secret("keyring://OmniAIHub/provider:gemini", "AIzaFakeGeminiKey12345678901234567890123")
    audit = AuditLogger(db=db, redactor=redactor)

    upstream_calls: list[str] = []

    def transport_factory(*, proxy_url: str | None) -> httpx.MockTransport:
        del proxy_url

        def handler(request: httpx.Request) -> httpx.Response:
            if "ipinfo.io" in str(request.url):
                return httpx.Response(200, json={"ip": "95.10.20.30", "country": "RU"})
            upstream_calls.append(str(request.url))
            return httpx.Response(200, json={"ok": True})

        return httpx.MockTransport(handler)

    proxy_router = ProxyRouter(
        db=db,
        vault=vault,
        redactor=redactor,
        transport_factory=transport_factory,
    )
    ws_events: list[dict[str, Any]] = []

    async def capture_ws(direction: Any, event_type: Any, payload: dict[str, Any]) -> None:
        ws_events.append({"direction": direction, "event_type": event_type, "payload": payload})

    geo_checker = GeoDriftChecker(
        db=db,
        proxy_router=proxy_router,
        audit=audit,
        geo_check_endpoint="https://ipinfo.io/json",
        ws_emit=capture_ws,
    )
    cb = CircuitBreakerService(db=db, audit=audit, redactor=redactor, ws_emit=capture_ws)
    adapter = DirectApiAdapter(
        db=db,
        proxy_router=proxy_router,
        geo_checker=geo_checker,
        vault=vault,
        redactor=redactor,
    )
    registry = ProviderRegistryService(
        db=db,
        vault=vault,
        redactor=redactor,
        audit=audit,
        circuit_breaker=cb,
        adapters={"direct_api": adapter},
    )

    try:
        gemini = await registry.get_provider("gemini")
        assert gemini is not None
        assert gemini.proxy_policy == ProxyPolicy.STATIC_PINNED_PROXY

        with pytest.raises(Exception, match="Geo-Drift"):
            async for _ in adapter.stream_chat(
                provider=gemini,
                model_slug="gemini-2.5-flash-lite",
                messages=[{"role": "user", "content": "hello"}],
            ):
                pass

        # CRITICAL: Zero requests were sent to Gemini API!
        assert upstream_calls == []

        gemini_after = await registry.get_provider("gemini")
        assert gemini_after is not None
        assert gemini_after.health == ProviderHealth.GEO_BLOCKED
        assert gemini_after.circuit_state == CircuitState.OPEN

        can_exec, state, reason = await cb.can_execute("gemini")
        assert can_exec is False
        assert state == CircuitState.OPEN
        assert reason is not None and "GEO_BLOCKED" in reason

        entries = await audit.list_entries()
        assert any(e.event_type == "GEO_DRIFT_DETECTED" and e.target_id == "gemini" for e in entries)
        assert any(ev["payload"].get("geo_blocked") is True for ev in ws_events)
    finally:
        await proxy_router.aclose()


@pytest.mark.asyncio
async def test_proxy_pool_failover_switches_to_backup_node(tmp_path: Path) -> None:
    settings = load_settings(argv=["--data-dir", str(tmp_path)], environ={})
    settings.ensure_directories()
    db = DatabaseManager(settings.effective_db_path, settings.repo_root / "schemas" / "database.sql")
    await db.initialize()
    await db.seed_registry(load_providers_config(settings), include_mock=False)

    redactor = SecretRedactor()
    vault = SecretVault(redactor=redactor, backend=InMemoryKeyring())
    vault.set_secret("keyring://OmniAIHub/provider:openai", "sk-test-openai-key-123456789012345")
    audit = AuditLogger(db=db, redactor=redactor)

    attempted_proxies: list[str | None] = []

    def transport_factory(*, proxy_url: str | None) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            attempted_proxies.append(proxy_url)
            if proxy_url and "nl-edge1" in proxy_url:
                raise httpx.ProxyError("NL proxy node down", request=request)
            sse_body = (
                'data: {"choices":[{"delta":{"content":"OK from backup node"}}]}\n\n'
                'data: {"choices":[],"usage":{"prompt_tokens":10,"completion_tokens":5}}\n\n'
                "data: [DONE]\n\n"
            )
            return httpx.Response(200, content=sse_body.encode("utf-8"))

        return httpx.MockTransport(handler)

    proxy_router = ProxyRouter(
        db=db,
        vault=vault,
        redactor=redactor,
        transport_factory=transport_factory,
    )
    geo_checker = GeoDriftChecker(db=db, proxy_router=proxy_router, audit=audit)
    cb = CircuitBreakerService(db=db, audit=audit, redactor=redactor)
    _ = QuotaLedgerService(db=db)
    adapter = DirectApiAdapter(
        db=db,
        proxy_router=proxy_router,
        geo_checker=geo_checker,
        vault=vault,
        redactor=redactor,
    )
    registry = ProviderRegistryService(
        db=db,
        vault=vault,
        redactor=redactor,
        audit=audit,
        circuit_breaker=cb,
        adapters={"direct_api": adapter},
    )

    try:
        openai = await registry.get_provider("openai")
        assert openai is not None
        chunks: list[str] = []
        async for chunk in adapter.stream_chat(
            provider=openai,
            model_slug="gpt-4o-mini",
            messages=[{"role": "user", "content": "ping"}],
        ):
            if chunk.delta_text:
                chunks.append(chunk.delta_text)

        assert "".join(chunks) == "OK from backup node"
        assert len(attempted_proxies) == 2
        assert any("nl-edge1" in (p or "") for p in attempted_proxies)
        assert any("fi-edge2" in (p or "") for p in attempted_proxies)
    finally:
        await proxy_router.aclose()
