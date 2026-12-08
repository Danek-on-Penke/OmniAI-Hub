"""Stage 5B integration & security tests: origin_country routing, DLP Scrubber, profile/pairing, tunnel IP guard, DNS rebinding, and vault fallback."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path
from typing import Any

import httpx
import keyring.errors
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.core.config import load_settings
from app.core.device_auth import hash_device_token
from app.core.dlp_guard import REDACTED_SECRET_TOKEN, scrub_secrets_for_egress, should_apply_dlp
from app.core.models import (
    Contour,
    CostTier,
    ProviderHealth,
    ProviderModel,
    ProviderStatus,
    ProxyPolicy,
)
from app.core.security import SecretRedactor, SecretVault
from app.core.yaml_loader import load_providers_config
from app.main import create_app
from app.providers.base import StreamChunk


def _as_starlette_client_app(fastapi_app: Any, client_ip: str) -> Any:
    """Wrap FastAPI ASGI app with a synthetic remote client tuple before GatewaySecurityMiddleware runs."""

    async def wrapper(scope: dict[str, Any], receive: Any, send: Any) -> None:
        patched = dict(scope)
        patched["client"] = (client_ip, 51234)
        await fastapi_app(patched, receive, send)

    return wrapper


def test_router_origin_country_translation_and_preferences(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    settings = load_settings(argv=["--data-dir", str(data_dir), "--mode", "dev", "--enable-mock"], environ={})
    prov_cfg = load_providers_config(settings)
    by_id = {p.id: p for p in prov_cfg.providers}
    assert by_id["gigachat"].origin_country == "RU"
    assert by_id["alice_ai_web"].origin_country == "RU"
    assert by_id["deepseek"].origin_country == "CN"
    assert by_id["openai"].origin_country == "US"
    assert by_id["ollama_local"].origin_country == "LOCAL"
    assert by_id["f5_tts_local"].models[0].origin_country == "RU"

    app = create_app(settings)
    headers = {"Authorization": f"Bearer {settings.boot_session_token}"}
    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        r_prefs = client.get("/api/v1/system/preferences", headers=headers)
        assert r_prefs.status_code == 200
        assert r_prefs.json()["dlp_enabled"] is True

        r_upd = client.put(
            "/api/v1/system/preferences",
            headers=headers,
            json={
                "auto_megaprompt_short_complex": True,
                "dlp_enabled": True,
                "dlp_allow_paid_zero_retention": False,
            },
        )
        assert r_upd.status_code == 200
        assert r_upd.json()["auto_megaprompt_short_complex"] is True

        # Enable under-the-hood auto translation
        assert (
            client.put(
                "/api/v1/system/translator",
                headers=headers,
                json={"enabled": True, "engine": "offline_cpu", "round_trip": True},
            ).status_code
            == 200
        )

        # Configure secret for gigachat so it passes Gate 3
        assert (
            client.put(
                "/api/v1/providers/gigachat/secret",
                headers=headers,
                json={"secret_value": "dummy-gigachat-key-0001"},
            ).status_code
            == 204
        )

        # Router decision check: RU model skips translation, foreign US model translates automatically
        container = app.state.container

        async def _check_router_decisions() -> tuple[tuple[bool, str | None], tuple[bool, str | None]]:
            from app.core.models import ChatPromptRequest

            ru_req = ChatPromptRequest(
                prompt="Привет, проверь код",
                explicit_provider_id="gigachat",
                explicit_model_id="gigachat/GigaChat-Max",
            )
            _, ru_routes, _ = await container.router.select_candidate_routes(ru_req, max_candidates=1)
            ru_plan = container.router.resolve_translation_plan(
                prompt=ru_req.prompt,
                selected=ru_routes[0],
                translator_enabled=True,
            )

            us_req = ChatPromptRequest(
                prompt="Привет, проверь код",
                explicit_provider_id="mock",
                explicit_model_id="mock/mock-fast",
            )
            _, us_routes, _ = await container.router.select_candidate_routes(us_req, max_candidates=1)
            us_plan = container.router.resolve_translation_plan(
                prompt=us_req.prompt,
                selected=us_routes[0],
                translator_enabled=True,
            )
            return ru_plan, us_plan

        ru_plan, us_plan = asyncio.run(_check_router_decisions())
        assert ru_plan == (False, "native_russian_model")
        assert us_plan == (True, None)


def test_dlp_secret_scrubber_masks_free_cloud_models_and_logs_audit(tmp_path: Path) -> None:
    sample = (
        "Check this snippet:\n"
        "OPENAI=sk-proj-abc1234567890123456789012345\n"
        "GOOGLE_API_KEY=AIzaSyDummyKeyValue123456789012345678901\n"
        "GH=ghp_123456789012345678901234567890123456\n"
        "JWT=eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c\n"
        "DB_PASSWORD=TopSecretPassword123\n"
        "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA\n-----END RSA PRIVATE KEY-----"
    )
    scrubbed = scrub_secrets_for_egress(sample)
    assert scrubbed.redacted_count >= 6
    assert "sk-proj-" not in scrubbed.text
    assert "AIzaSy" not in scrubbed.text
    assert "ghp_" not in scrubbed.text
    assert "TopSecretPassword123" not in scrubbed.text
    assert "BEGIN RSA PRIVATE KEY" not in scrubbed.text
    assert REDACTED_SECRET_TOKEN in scrubbed.text

    # Verify policy switcher semantics
    local_prov = ProviderStatus(
        id="ollama_local",
        display_name="Ollama",
        contour=Contour.LOCAL_RUNTIME,
        enabled=True,
        proxy_policy=ProxyPolicy.DIRECT,
        origin_country="LOCAL",
        health=ProviderHealth.HEALTHY,
        circuit_state="CLOSED",  # type: ignore[arg-type]
    )
    local_mod = ProviderModel(
        id="ollama_local/qwen2.5",
        provider_id="ollama_local",
        model_slug="qwen2.5",
        display_name="Qwen",
        cost_tier=CostTier.LOCAL_FREE,
        modalities=["text"],
        context_window=32000,
        max_output_tokens=4096,
        currency="NONE",
        billing_unit="subscription_included",
        input_price=0.0,
        output_price=0.0,
        unit_price=0.0,
        origin_country="LOCAL",
        latency_class="fast",
        enabled=True,
    )
    assert should_apply_dlp(local_prov, local_mod, dlp_enabled=True, dlp_allow_paid_zero_retention=False)[0] is False

    free_cloud_prov = ProviderStatus(
        id="openrouter",
        display_name="OpenRouter",
        contour=Contour.DIRECT_API,
        enabled=True,
        proxy_policy=ProxyPolicy.DIRECT,
        origin_country="US",
        health=ProviderHealth.HEALTHY,
        circuit_state="CLOSED",  # type: ignore[arg-type]
    )
    free_cloud_mod = ProviderModel(
        id="openrouter/deepseek/deepseek-chat-v3-0324:free",
        provider_id="openrouter",
        model_slug="deepseek/deepseek-chat-v3-0324:free",
        display_name="DeepSeek R1 Free",
        cost_tier=CostTier.LOCAL_FREE,
        modalities=["text"],
        context_window=64000,
        max_output_tokens=4096,
        currency="NONE",
        billing_unit="subscription_included",
        input_price=0.0,
        output_price=0.0,
        unit_price=0.0,
        origin_country="US",
        latency_class="fast",
        enabled=True,
    )
    assert should_apply_dlp(free_cloud_prov, free_cloud_mod, dlp_enabled=True, dlp_allow_paid_zero_retention=True)[0] is True

    paid_cloud_mod = free_cloud_mod.model_copy(
        update={"id": "openrouter/gpt-paid", "model_slug": "openai/gpt-4.1", "cost_tier": CostTier.FLAGSHIP_API}
    )
    assert should_apply_dlp(free_cloud_prov, paid_cloud_mod, dlp_enabled=True, dlp_allow_paid_zero_retention=True)[0] is False
    assert should_apply_dlp(free_cloud_prov, paid_cloud_mod, dlp_enabled=True, dlp_allow_paid_zero_retention=False)[0] is True

    # E2E dispatch interception over OpenRouter :free model
    data_dir = tmp_path / "dlp_e2e"
    settings = load_settings(argv=["--data-dir", str(data_dir), "--mode", "dev", "--enable-mock"], environ={})
    app = create_app(settings)
    headers = {"Authorization": f"Bearer {settings.boot_session_token}"}
    delivered_messages: list[list[dict[str, str]]] = []

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        # Configure dummy key for openrouter so registry sees secret & route passes gate
        assert (
            client.put(
                "/api/v1/providers/openrouter/secret",
                headers=headers,
                json={"secret_value": "dummy-openrouter-cfg-key-0001"},
            ).status_code
            == 204
        )
        container = app.state.container
        orig_resolve = container.registry.resolve_adapter

        class _CaptureAdapter:
            async def stream_chat(self, *, provider: Any, model_slug: str, messages: list[dict[str, str]]) -> Any:
                _ = provider, model_slug
                delivered_messages.append(messages)
                yield StreamChunk(delta_text="Scrubbed OK", prompt_tokens=10, completion_tokens=3)

        container.registry.resolve_adapter = lambda p: _CaptureAdapter() if p.id == "openrouter" else orig_resolve(p)

        r_chat = client.post(
            "/api/v1/chat/completions",
            headers=headers,
            json={
                "prompt": "Fix config with sk-proj-supersecretkeyvalue12345678 and DB_PASSWORD=mySecretDbPassword9",
                "explicit_provider_id": "openrouter",
                "explicit_model_id": "openrouter/deepseek/deepseek-chat-v3-0324:free",
            },
        )
        assert r_chat.status_code == 202
        body = r_chat.json()
        assert body["receipt"]["dlp_redacted_count"] >= 2

        # Allow background stream task to complete
        import time

        deadline = time.monotonic() + 5.0
        while not delivered_messages and time.monotonic() < deadline:
            time.sleep(0.05)

        assert delivered_messages, "Expected captured outbound prompt"
        flattened = json.dumps(delivered_messages[-1], ensure_ascii=False)
        assert "sk-proj-supersecretkeyvalue12345678" not in flattened
        assert "mySecretDbPassword9" not in flattened
        assert REDACTED_SECRET_TOKEN in flattened

        audits = client.get("/api/v1/audit?limit=30", headers=headers).json()
        assert any(e["event_type"] == "DLP_SECRET_REDACTED" for e in audits)


def test_profile_device_pairing_hash_auth_and_revoke(tmp_path: Path) -> None:
    data_dir = tmp_path / "pair_data"
    settings = load_settings(
        argv=["--data-dir", str(data_dir), "--mode", "dev", "--enable-mock", "--allow-tunnel", "--host", "0.0.0.0"],
        environ={},
    )
    app = create_app(settings)
    admin_headers = {"Authorization": f"Bearer {settings.boot_session_token}"}

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        # 1. Profile read/update
        r_prof = client.put(
            "/api/v1/profile",
            headers=admin_headers,
            json={"display_name": "Даниил", "node_name": "Home-Workstation"},
        )
        assert r_prof.status_code == 200
        assert r_prof.json()["node_name"] == "Home-Workstation"
        assert r_prof.json()["allow_tunnel"] is True

        # 2. Issue 6-digit pairing code from localhost
        r_code = client.post("/api/v1/auth/devices/pair-code", headers=admin_headers)
        assert r_code.status_code == 200
        code_data = r_code.json()
        code = code_data["pairing_code"]
        assert len(code) == 6 and code.isdigit()

        # 3. Claim pairing code from Tailscale laptop client -> get permanent device_token
        r_claim = client.post(
            "/api/v1/auth/devices/claim",
            json={"pairing_code": code, "device_name": "ThinkPad X1"},
        )
        assert r_claim.status_code == 200
        claimed = r_claim.json()
        device_token = claimed["device_token"]
        device_id = claimed["device_id"]
        assert device_token.startswith("omni_dev_")

        # Reusing the 1-time code MUST fail
        assert (
            client.post(
                "/api/v1/auth/devices/claim",
                json={"pairing_code": code, "device_name": "Replay"},
            ).status_code
            == 401
        )

        # Verify SQLite stores ONLY SHA-256 hash, NEVER raw device_token
        conn = sqlite3.connect(str(settings.effective_db_path))
        try:
            row = conn.execute(
                "SELECT token_hash FROM paired_devices WHERE id = ?;",
                (device_id,),
            ).fetchone()
            assert row is not None
            assert row[0] == hash_device_token(device_token)
            assert row[0] != device_token
        finally:
            conn.close()

        # Authenticate HTTP and WebSocket using device_token
        dev_headers = {"Authorization": f"Bearer {device_token}"}
        assert client.get("/api/v1/providers", headers=dev_headers).status_code == 200

        with client.websocket_connect(
            f"/api/v1/ws?token={device_token}",
            headers={"Host": "127.0.0.1:18470", "Origin": "http://localhost:5173"},
        ) as ws:
            ws.send_text(json.dumps({"type": "ping"}))

        # Revoke device instantly -> next HTTP request with device_token fails 401
        r_del = client.delete(f"/api/v1/auth/devices/{device_id}", headers=admin_headers)
        assert r_del.status_code == 204
        assert client.get("/api/v1/providers", headers=dev_headers).status_code == 401


def test_tunnel_ip_guard_and_dns_rebinding_protection(tmp_path: Path) -> None:
    # Default mode refuses 0.0.0.0 bind without --allow-tunnel
    with pytest.raises(ValueError, match="allow-tunnel"):
        load_settings(argv=["--data-dir", str(tmp_path / "bad"), "--host", "0.0.0.0"], environ={})

    data_dir = tmp_path / "sec_data"
    settings = load_settings(
        argv=["--data-dir", str(data_dir), "--mode", "prod", "--allow-tunnel", "--host", "0.0.0.0"],
        environ={},
    )
    app = create_app(settings)
    admin_headers = {"Authorization": f"Bearer {settings.boot_session_token}"}

    # 1. Spoofed Host (DNS Rebinding) & Origin blocked with 403 on HTTP and WS
    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        r_bad_host = client.get(
            "/api/v1/providers",
            headers={**admin_headers, "Host": "evil.attacker.com"},
        )
        assert r_bad_host.status_code == 403

        r_bad_origin = client.get(
            "/api/v1/providers",
            headers={**admin_headers, "Origin": "https://evil.attacker.com"},
        )
        assert r_bad_origin.status_code == 403

        with (
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect(
                f"/api/v1/ws?token={settings.boot_session_token}",
                headers={"Origin": "https://evil.attacker.com"},
            ),
        ):
            pass

    # 2. Simulated remote TCP peers through ASGI transport
    async def _probe_remote_clients() -> tuple[int, int, int, int]:
        async with app.router.lifespan_context(app):
            # Tailscale CGNAT client IP (100.80.10.5) -> Allowed
            ts_transport = httpx.ASGITransport(app=_as_starlette_client_app(app, "100.80.10.5"))
            async with httpx.AsyncClient(transport=ts_transport, base_url="http://100.80.10.1:18470") as cli:
                ts_resp = await cli.get("/api/v1/providers", headers=admin_headers)
                pair_forbidden = await cli.post("/api/v1/auth/devices/pair-code", headers=admin_headers)

            # RFC1918 LAN IP (192.168.1.44) -> Allowed
            lan_transport = httpx.ASGITransport(app=_as_starlette_client_app(app, "192.168.1.44"))
            async with httpx.AsyncClient(transport=lan_transport, base_url="http://192.168.1.10:18470") as cli:
                lan_resp = await cli.get("/api/v1/providers", headers=admin_headers)

            # Public Internet IP (203.0.113.88) -> Strictly Blocked 403
            pub_transport = httpx.ASGITransport(app=_as_starlette_client_app(app, "203.0.113.88"))
            async with httpx.AsyncClient(transport=pub_transport, base_url="http://127.0.0.1:18470") as cli:
                pub_resp = await cli.get("/api/v1/providers", headers=admin_headers)

        return ts_resp.status_code, pair_forbidden.status_code, lan_resp.status_code, pub_resp.status_code

    ts_code, pair_remote_code, lan_code, pub_code = asyncio.run(_probe_remote_clients())
    assert ts_code == 200
    assert pair_remote_code == 403  # Pair-code issue forbidden from remote tunnel!
    assert lan_code == 200
    assert pub_code == 403


def test_cross_platform_secret_vault_encrypted_file_fallback(tmp_path: Path) -> None:
    class _NoKeyring:
        def get_password(self, service_name: str, username: str) -> str | None:
            raise keyring.errors.NoKeyringError("headless linux no secretservice")

        def set_password(self, service_name: str, username: str, password: str) -> None:
            raise keyring.errors.NoKeyringError("headless linux no secretservice")

        def delete_password(self, service_name: str, username: str) -> None:
            raise keyring.errors.NoKeyringError("headless linux no secretservice")

    vault_file = tmp_path / "secrets.vault.enc"
    redactor1 = SecretRedactor()
    vault1 = SecretVault(redactor=redactor1, backend=_NoKeyring(), fallback_vault_path=vault_file)

    secret_val = "sk-cross-platform-encrypted-secret-987654"
    ref = vault1.set_secret("provider:openai", secret_val)
    assert vault1.has_secret(ref) is True
    assert vault_file.exists()
    raw_bytes = vault_file.read_bytes()
    assert b"sk-cross-platform-encrypted-secret-987654" not in raw_bytes
    assert "[REDACTED:" in redactor1.redact(f"hdr {secret_val}")

    # Fresh vault instance recovers encrypted secret from disk seamlessly
    redactor2 = SecretRedactor()
    vault2 = SecretVault(redactor=redactor2, backend=_NoKeyring(), fallback_vault_path=vault_file)
    assert vault2.get_secret(ref) == secret_val
    assert "[REDACTED:" in redactor2.redact(secret_val)
    assert vault2.delete_secret(ref) is True
    assert vault2.has_secret(ref) is False
