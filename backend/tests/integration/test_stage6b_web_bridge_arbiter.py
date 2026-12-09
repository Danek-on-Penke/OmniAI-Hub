# ruff: noqa: RUF001
"""Stage 6B integration tests: Declarative Web-Adapter recipes & CRUD, ChannelArbiter (Free API > Extension > Playwright + CAPTCHA cooldown), and mandatory DLP Secret Scrubber before Web-Bridge egress."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import yaml
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker

from app.core.config import load_settings
from app.core.models import (
    CostPreference,
    WebAdapterRecipe,
    WebBridgeSettingsPayload,
)
from app.main import create_app
from app.providers.base import StreamChunk
from app.web_bridge.types import WebBridgeCallError


class InMemoryKeyring:
    """Isolated in-memory keyring double preventing touches to host Windows Credential Manager."""

    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service_name: str, username: str) -> str | None:
        return self.store.get((service_name, username))

    def set_password(self, service_name: str, username: str, password: str) -> None:
        self.store[(service_name, username)] = password

    def delete_password(self, service_name: str, username: str) -> None:
        self.store.pop((service_name, username), None)


def _openapi_validator(repo_root: Path, schema_name: str) -> Draft202012Validator:
    spec = yaml.safe_load((repo_root / "schemas" / "openapi.yaml").read_text(encoding="utf-8"))
    schema = {
        "$ref": f"#/components/schemas/{schema_name}",
        "components": spec["components"],
    }
    return Draft202012Validator(schema, format_checker=FormatChecker())


def _ws_validator(repo_root: Path) -> Draft202012Validator:
    schema = json.loads(
        (repo_root / "schemas" / "ws-events.schema.json").read_text(encoding="utf-8")
    )
    return Draft202012Validator(schema, format_checker=FormatChecker())


def _drain_ws_until_completed(ws: Any, message_id: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for _ in range(250):
        evt = ws.receive_json()
        events.append(evt)
        if (
            evt.get("event_type") == "chat.completed"
            and evt.get("payload", {}).get("message_id") == message_id
        ):
            return events
    raise AssertionError(f"Timed out waiting for chat.completed on {message_id}")


def test_builtin_web_adapter_recipes_validate_and_custom_recipe_crud(tmp_path: Path) -> None:
    """1) Validate all configs/web_adapters/*.yaml against schemas/web-adapter.schema.json and verify custom recipe CRUD."""
    settings = load_settings(argv=["--data-dir", str(tmp_path), "--mode", "dev"], environ={})
    repo_root = settings.repo_root

    schema_path = repo_root / "schemas" / "web-adapter.schema.json"
    recipe_schema = json.loads(schema_path.read_text(encoding="utf-8"))
    recipe_validator = Draft202012Validator(recipe_schema, format_checker=FormatChecker())

    adapters_dir = repo_root / "configs" / "web_adapters"
    yaml_files = sorted(adapters_dir.glob("*.yaml"))
    assert len(yaml_files) >= 6

    loaded_ids: set[str] = set()
    for yf in yaml_files:
        parsed = yaml.safe_load(yf.read_text(encoding="utf-8"))
        recipe_validator.validate(parsed)
        loaded_ids.add(str(parsed["id"]))

    assert {
        "deepseek_web",
        "qwen_web",
        "kimi_web",
        "chatgpt_web",
        "claude_web",
        "gemini_web",
    }.issubset(loaded_ids)

    app = create_app(settings=settings, keyring_backend=InMemoryKeyring())
    headers = {
        "Authorization": f"Bearer {settings.boot_session_token}",
        "Origin": "http://localhost:5173",
    }
    adapter_status_validator = _openapi_validator(repo_root, "WebAdapterStatus")
    bridge_status_validator = _openapi_validator(repo_root, "WebBridgeStatusResponse")
    test_resp_validator = _openapi_validator(repo_root, "WebAdapterTestResponse")

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        r_status = client.get("/api/v1/web-bridge/status", headers=headers)
        assert r_status.status_code == 200
        bridge_status_validator.validate(r_status.json())

        r_list = client.get("/api/v1/web-bridge/adapters", headers=headers)
        assert r_list.status_code == 200
        items = r_list.json()
        assert len(items) >= 6
        for item in items:
            adapter_status_validator.validate(item)

        # Invalid recipe (missing selectors.captcha_indicators) -> 422
        bad_yaml = """
id: "broken_web"
display_name: "Broken Web"
base_url: "https://broken.example.org/chat"
origin_country: "EU"
tier: "local_free"
antibot_strictness: "low"
models:
  - "broken-1"
selectors:
  input: ["textarea"]
  submit_button: ["button"]
  stop_button: []
  response_container: [".msg"]
  new_chat_button: []
network_intercept:
  sse_url_patterns: ["/sse"]
human_behavior:
  typing_mode: "paste_with_jitter"
  min_delay_ms: 100
  max_delay_ms: 200
  cooldown_between_requests_sec: 2
  max_requests_per_hour: 20
"""
        r_bad = client.post(
            "/api/v1/web-bridge/adapters",
            headers=headers,
            json={"raw_recipe": bad_yaml},
        )
        assert r_bad.status_code == 422
        assert r_bad.json()["error_code"] == "INVALID_WEB_ADAPTER_RECIPE"

        # Valid custom recipe YAML -> 201 Created
        custom_yaml = """
schema_version: "1.0"
id: "mistral_lechat_web"
display_name: "Mistral Le Chat Web"
base_url: "https://chat.mistral.ai/chat"
origin_country: "EU"
tier: "balanced"
enabled: true
antibot_strictness: "medium"
models:
  - slug: "mistral-large-web"
    display_name: "Mistral Large 2 (Web)"
    context_length: 128000
    quality_rank: 86
selectors:
  input:
    - "textarea"
  submit_button:
    - "button[type='submit']"
  stop_button:
    - "button[aria-label*='Stop']"
  response_container:
    - ".prose"
  new_chat_button:
    - "a[href='/chat']"
  captcha_indicators:
    - "#cf-turnstile"
network_intercept:
  sse_url_patterns:
    - "/api/chat"
human_behavior:
  typing_mode: "paste_with_jitter"
  min_delay_ms: 120
  max_delay_ms: 340
  cooldown_between_requests_sec: 4
  max_requests_per_hour: 25
"""
        r_create = client.post(
            "/api/v1/web-bridge/adapters",
            headers=headers,
            json={"raw_recipe": custom_yaml},
        )
        assert r_create.status_code == 201
        created = r_create.json()
        adapter_status_validator.validate(created)
        assert created["id"] == "mistral_lechat_web"
        assert created["is_builtin"] is False
        assert created["origin_country"] == "EU"
        assert created["models"][0]["slug"] == "mistral-large-web"

        # Test endpoint & patch toggle
        r_test = client.post("/api/v1/web-bridge/adapters/mistral_lechat_web/test", headers=headers)
        assert r_test.status_code == 200
        test_resp_validator.validate(r_test.json())

        r_patch = client.patch(
            "/api/v1/web-bridge/adapters/mistral_lechat_web",
            headers=headers,
            json={"enabled": False},
        )
        assert r_patch.status_code == 200
        assert r_patch.json()["enabled"] is False

        # Built-in recipe cannot be deleted (409 Conflict)
        r_del_builtin = client.delete("/api/v1/web-bridge/adapters/claude_web", headers=headers)
        assert r_del_builtin.status_code == 409

        # Custom recipe deletes cleanly (204 No Content)
        r_del_custom = client.delete(
            "/api/v1/web-bridge/adapters/mistral_lechat_web",
            headers=headers,
        )
        assert r_del_custom.status_code == 204

        remaining_ids = {
            a["id"]
            for a in client.get("/api/v1/web-bridge/adapters", headers=headers).json()
        }
        assert "mistral_lechat_web" not in remaining_ids


def test_channel_arbiter_free_api_priority_extension_vs_playwright_and_captcha_cooldown(
    tmp_path: Path,
) -> None:
    """2) ChannelArbiter: Free API priority -> Extension for antibot=high when online -> Playwright when Extension offline -> CAPTCHA_REQUIRED cooldown & fallback."""
    settings = load_settings(argv=["--data-dir", str(tmp_path), "--mode", "dev"], environ={})
    keyring = InMemoryKeyring()
    keyring.set_password("OmniAIHub", "provider:openrouter", "sk-or-free-api-pool-key")

    def offline_local_transport_factory(*, proxy_url: str | None) -> httpx.MockTransport:
        del proxy_url

        def handler(_request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("Local runtime offline in test")

        return httpx.MockTransport(handler)

    app = create_app(
        settings=settings,
        keyring_backend=keyring,
        proxy_transport_factory=offline_local_transport_factory,
    )
    headers = {
        "Authorization": f"Bearer {settings.boot_session_token}",
        "Origin": "http://localhost:5173",
    }
    ws_validator = _ws_validator(settings.repo_root)

    playwright_calls: list[tuple[str, str]] = []
    extension_calls: list[tuple[str, str]] = []
    trigger_captcha_on: set[str] = set()

    async def fake_playwright_executor(
        recipe: WebAdapterRecipe,
        model_slug: str,
        scrubbed_prompt: str,
        _wb_settings: WebBridgeSettingsPayload,
    ) -> AsyncIterator[StreamChunk]:
        playwright_calls.append((recipe.id, scrubbed_prompt))
        yield StreamChunk(delta_text=f"Ответ через Playwright от {recipe.id}/{model_slug}.", ttft_ms=180.0)
        yield StreamChunk(delta_text="", finish_reason="stop", prompt_tokens=20, completion_tokens=12)

    async def fake_extension_handler(task_payload: dict[str, Any]) -> AsyncIterator[StreamChunk]:
        adapter_id = str(task_payload["adapter_id"])
        prompt = str(task_payload["prompt"])
        extension_calls.append((adapter_id, prompt))
        if adapter_id in trigger_captcha_on:
            raise WebBridgeCallError(
                f"Cloudflare Turnstile challenge detected on {adapter_id}",
                error_code="CAPTCHA_REQUIRED",
                adapter_id=adapter_id,
                display_name=str(task_payload.get("display_name") or adapter_id),
                target_url=str(task_payload.get("target_url") or ""),
                transport="web_extension",
                challenge_type="CAPTCHA_REQUIRED",
                retry_after_sec=300,
            )
        yield StreamChunk(delta_text=f"Ответ через Extension от {adapter_id}.", ttft_ms=140.0)
        yield StreamChunk(delta_text="", finish_reason="stop", prompt_tokens=20, completion_tokens=10)

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        container = app.state.container
        container.playwright_worker.configure_simulation(
            installed=True,
            executor=fake_playwright_executor,
        )
        container.extension_transport.configure_simulation(
            online=True,
            authorized_sites={"claude_web", "chatgpt_web", "deepseek_web"},
            handler=fake_extension_handler,
        )
        r_enable_pw = client.patch(
            "/api/v1/web-bridge/settings",
            headers=headers,
            json={"arbiter_policy": "auto", "playwright_enabled": True},
        )
        assert r_enable_pw.status_code == 200

        # A) Free API has live quota -> Free API ALWAYS takes priority over Web-Bridge
        arb_decision_api = asyncio.run(
            container.channel_arbiter.decide_channel(
                has_free_api_quota=True,
                adapter_id="claude_web",
            )
        )
        assert arb_decision_api.channel == "api"
        assert arb_decision_api.transport == "api"

        r_triage_api = client.post(
            "/api/v1/chat/triage",
            headers=headers,
            json={
                "prompt": "Кратко объясни разницу между индексом B-Tree и Hash в SQL.",
                "cost_preference": CostPreference.BALANCED.value,
            },
        )
        assert r_triage_api.status_code == 200
        assert r_triage_api.json()["receipt_preview"]["provider_id"] == "openrouter"
        assert r_triage_api.json()["receipt_preview"]["transport_used"] == "api"

        # B) Remove Free API secret -> Arbiter routes to Web-Bridge; antibot_strictness == "high" picks Extension when online
        assert client.delete("/api/v1/providers/openrouter/secret", headers=headers).status_code == 204

        arb_high = asyncio.run(
            container.channel_arbiter.decide_channel(
                has_free_api_quota=False,
                adapter_id="claude_web",
            )
        )
        assert arb_high.channel == "web_bridge"
        assert arb_high.transport == "web_extension"
        assert arb_high.fallback_transport == "playwright"

        r_triage_ext = client.post(
            "/api/v1/chat/triage",
            headers=headers,
            json={
                "prompt": "Спроектируй отказоустойчивую архитектуру распределённого брокера очереди с нуля и миграцию шардов.",
                "cost_preference": CostPreference.BALANCED.value,
                "explicit_provider_id": "claude_web",
            },
        )
        assert r_triage_ext.status_code == 200
        assert r_triage_ext.json()["receipt_preview"]["transport_used"] == "web_extension"

        # C) Extension goes offline (e.g. Tailscale remote session) -> automatic switch to Playwright/CDP
        container.extension_transport.configure_simulation(
            online=False,
            handler=fake_extension_handler,
        )
        arb_offline = asyncio.run(
            container.channel_arbiter.decide_channel(
                has_free_api_quota=False,
                adapter_id="deepseek_web",
            )
        )
        assert arb_offline.channel == "web_bridge"
        assert arb_offline.transport == "web_playwright"

        with client.websocket_connect(
            f"/api/v1/ws?token={settings.boot_session_token}",
            headers={"Host": "127.0.0.1:18470", "Origin": "http://localhost:5173"},
        ) as ws:
            r_chat_pw = client.post(
                "/api/v1/chat/completions",
                headers=headers,
                json={
                    "prompt": "Напиши пример функции суммы на Python.",
                    "cost_preference": CostPreference.BALANCED.value,
                },
            )
            assert r_chat_pw.status_code == 202
            accepted_pw = r_chat_pw.json()
            assert accepted_pw["receipt"]["contour"] == "web_handoff"
            assert accepted_pw["receipt"]["transport_used"] == "web_playwright"
            events_pw = _drain_ws_until_completed(ws, accepted_pw["message_id"])
            for ev in events_pw:
                ws_validator.validate(ev)
            assert len(playwright_calls) == 1

            # D) Extension online, but claude_web triggers CAPTCHA_REQUIRED:
            # - claude_web enters cooldown immediately
            # - Playwright is NOT invoked on claude_web (zero CAPTCHA bypass!)
            # - web_bridge.challenge WS event is broadcast & Waterfall fails over to another adapter
            container.extension_transport.configure_simulation(
                online=True,
                authorized_sites={"claude_web", "deepseek_web"},
                handler=fake_extension_handler,
            )
            trigger_captcha_on.add("claude_web")
            pw_calls_before = len(playwright_calls)

            # Disable other high-rank web adapters except claude_web & deepseek_web to observe clean claude_web -> deepseek_web Waterfall
            for aid in ("chatgpt_web", "gemini_web", "qwen_web", "kimi_web"):
                client.patch(
                    f"/api/v1/web-bridge/adapters/{aid}",
                    headers=headers,
                    json={"enabled": False},
                )

            r_chat_cap = client.post(
                "/api/v1/chat/completions",
                headers=headers,
                json={
                    "prompt": (
                        "Спроектируй микросервисную архитектуру с нуля для highload системы, "
                        "учитывая sharding, race condition и concurrency.\n"
                        "Шаг 1: границы сервисов.\nШаг 2: паттерны идемпотентности.\n"
                        "```python\nasync def run_node():\n    pass\n```"
                    ),
                    "cost_preference": CostPreference.BALANCED.value,
                },
            )
            assert r_chat_cap.status_code == 202
            accepted_cap = r_chat_cap.json()
            assert accepted_cap["receipt"]["provider_id"] == "claude_web"

            events_cap = _drain_ws_until_completed(ws, accepted_cap["message_id"])
            for ev in events_cap:
                ws_validator.validate(ev)

            challenges = [
                ev["payload"]
                for ev in events_cap
                if ev.get("event_type") == "web_bridge.challenge"
            ]
            assert len(challenges) == 1
            assert challenges[0]["adapter_id"] == "claude_web"
            assert challenges[0]["challenge_type"] == "CAPTCHA_REQUIRED"

            # Playwright was NOT called to bypass claude_web CAPTCHA; Waterfall failed over to deepseek_web via Extension
            assert len(playwright_calls) == pw_calls_before
            receipts_cap = [
                ev["payload"]
                for ev in events_cap
                if ev.get("event_type") == "chat.receipt"
                and ev.get("payload", {}).get("message_id") == accepted_cap["message_id"]
            ]
            assert receipts_cap[-1]["provider_id"] == "deepseek_web"
            assert receipts_cap[-1]["fallback_used"] is True

        # Verify claude_web is in cooldown and open-tab clears it
        adapters_after = {
            a["id"]: a
            for a in client.get("/api/v1/web-bridge/adapters", headers=headers).json()
        }
        assert adapters_after["claude_web"]["in_cooldown"] is True
        assert adapters_after["claude_web"]["last_error_code"] == "CAPTCHA_REQUIRED"

        r_open = client.post("/api/v1/web-bridge/adapters/claude_web/open-tab", headers=headers)
        assert r_open.status_code == 200
        assert r_open.json()["cooldown_cleared"] is True

        adapters_cleared = {
            a["id"]: a
            for a in client.get("/api/v1/web-bridge/adapters", headers=headers).json()
        }
        assert adapters_cleared["claude_web"]["in_cooldown"] is False


def test_dlp_secret_scrubber_masks_secrets_before_web_bridge_egress(tmp_path: Path) -> None:
    """3) DLP Secret Scrubber unconditionally masks API keys, PRIVATE KEY blocks, and .env secrets before Web-Bridge egress."""
    settings = load_settings(argv=["--data-dir", str(tmp_path), "--mode", "dev"], environ={})
    app = create_app(settings=settings, keyring_backend=InMemoryKeyring())
    headers = {
        "Authorization": f"Bearer {settings.boot_session_token}",
        "Origin": "http://localhost:5173",
    }

    captured_egress_prompts: list[str] = []

    async def spy_extension_handler(task_payload: dict[str, Any]) -> AsyncIterator[StreamChunk]:
        captured_egress_prompts.append(str(task_payload["prompt"]))
        yield StreamChunk(delta_text="Секреты не утекли, ревью выполнено.", ttft_ms=95.0)
        yield StreamChunk(delta_text="", finish_reason="stop", prompt_tokens=35, completion_tokens=10)

    raw_openai_key = "sk-proj-LiveLeakTestKey1234567890ABCDEFGH"
    raw_env_secret = "UltraSecretPostgresPass_2026!"
    raw_pem_body = "MIIEpAIBAAKCAQEASuperSensitivePrivateKeyPayload98765"
    sensitive_prompt = (
        "Проверь конфиг деплоя:\n"
        f"Ключ OpenAI: {raw_openai_key}\n"
        f"DB_PASSWORD={raw_env_secret}\n"
        "-----BEGIN RSA PRIVATE KEY-----\n"
        f"{raw_pem_body}\n"
        "-----END RSA PRIVATE KEY-----\n"
    )

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        # Even if user turns general API DLP off, Web-Chat Bridge (Contour D) MUST enforce DLP!
        r_prefs = client.put(
            "/api/v1/system/preferences",
            headers=headers,
            json={"dlp_enabled": False, "dlp_allow_paid_zero_retention": True},
        )
        assert r_prefs.status_code == 200

        container = app.state.container
        container.extension_transport.configure_simulation(
            online=True,
            authorized_sites={"deepseek_web"},
            handler=spy_extension_handler,
        )

        with client.websocket_connect(
            f"/api/v1/ws?token={settings.boot_session_token}",
            headers={"Host": "127.0.0.1:18470", "Origin": "http://localhost:5173"},
        ) as ws:
            r_chat = client.post(
                "/api/v1/chat/completions",
                headers=headers,
                json={
                    "prompt": sensitive_prompt,
                    "explicit_provider_id": "deepseek_web",
                    "explicit_model_id": "deepseek_web/deepseek-r1-web",
                    "translation_enabled": False,
                },
            )
            assert r_chat.status_code == 202
            accepted = r_chat.json()
            assert accepted["receipt"]["contour"] == "web_handoff"
            assert accepted["receipt"]["dlp_redacted_count"] >= 3
            _drain_ws_until_completed(ws, accepted["message_id"])

        assert len(captured_egress_prompts) == 1
        sent_to_web = captured_egress_prompts[0]
        assert raw_openai_key not in sent_to_web
        assert raw_env_secret not in sent_to_web
        assert raw_pem_body not in sent_to_web
        assert "BEGIN RSA PRIVATE KEY" not in sent_to_web
        assert sent_to_web.count("[REDACTED_SECRET]") >= 3

        r_audit = client.get("/api/v1/audit", headers=headers, params={"limit": 30})
        assert r_audit.status_code == 200
        audit_dump = json.dumps(r_audit.json(), ensure_ascii=False)
        assert "DLP_SECRET_REDACTED" in audit_dump
        assert raw_openai_key not in audit_dump
        assert raw_env_secret not in audit_dump
        assert raw_pem_body not in audit_dump
