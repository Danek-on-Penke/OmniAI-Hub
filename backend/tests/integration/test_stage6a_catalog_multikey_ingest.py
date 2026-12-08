# ruff: noqa: RUF001
"""Stage 6A integration tests: Dynamic 500+ ModelCatalogSync, Multi-Key Pool rotation & quota summation, 1-click Auto-Ingest, and Smart Router scoring (Free Priority + Health + Live TTFT)."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path
from typing import Any

import httpx
import yaml
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker

from app.core.config import load_settings
from app.core.dlp_guard import should_apply_dlp
from app.core.models import ChatPromptRequest, CostPreference
from app.main import create_app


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


def _schema_validator(repo_root: Path, schema_name: str) -> Draft202012Validator:
    spec = yaml.safe_load((repo_root / "schemas" / "openapi.yaml").read_text(encoding="utf-8"))
    schema = {
        "$ref": f"#/components/schemas/{schema_name}",
        "components": spec["components"],
    }
    return Draft202012Validator(schema, format_checker=FormatChecker())


def _sse_ok(text: str, *, prompt_tokens: int = 48, completion_tokens: int = 32) -> bytes:
    chunks = [
        {"choices": [{"delta": {"content": text}}]},
        {
            "choices": [{"delta": {}}],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
            },
        },
    ]
    lines = [f"data: {json.dumps(c, ensure_ascii=False)}\n\n" for c in chunks]
    lines.append("data: [DONE]\n\n")
    return "".join(lines).encode("utf-8")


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


def test_catalog_sync_openrouter_and_custom_openai_auto_ingest(tmp_path: Path) -> None:
    """1) Syncing /v1/models for OpenRouter (:free) and 1-click Custom Auto-Ingest persists is_free, origin_country, and tier in SQLite."""
    settings = load_settings(argv=["--data-dir", str(tmp_path), "--mode", "dev"], environ={})
    keyring = InMemoryKeyring()

    openrouter_models_payload = {
        "data": [
            {
                "id": "deepseek/deepseek-r1:free",
                "name": "DeepSeek: R1 (free)",
                "context_length": 163840,
                "pricing": {"prompt": "0", "completion": "0"},
                "supported_parameters": ["max_tokens", "temperature"],
                "architecture": {"input_modalities": ["text"]},
            },
            {
                "id": "qwen/qwen-2.5-72b-instruct:free",
                "name": "Qwen 2.5 72B Instruct (free)",
                "context_length": 131072,
                "pricing": {"prompt": "0", "completion": "0"},
                "supported_parameters": ["tools", "tool_choice"],
                "architecture": {"input_modalities": ["text"]},
            },
            {
                "id": "mistralai/pixtral-12b:free",
                "name": "Mistral Pixtral 12B Vision (free)",
                "context_length": 128000,
                "pricing": {"prompt": "0", "completion": "0"},
                "supported_parameters": ["tools"],
                "architecture": {"input_modalities": ["text", "image"]},
            },
            {
                "id": "sberbank/gigachat-max-preview",
                "name": "GigaChat Max Preview",
                "context_length": 128000,
                "pricing": {"prompt": "0.0000005", "completion": "0.0000015"},
                "supported_parameters": ["tools"],
            },
            {
                "id": "anthropic/claude-opus-4",
                "name": "Anthropic Claude Opus 4",
                "context_length": 200000,
                "pricing": {"prompt": "0.000015", "completion": "0.000075"},
                "supported_parameters": ["tools"],
                "architecture": {"input_modalities": ["text", "image"]},
            },
        ]
    }

    ollama_tags_payload = {
        "models": [
            {
                "name": "llama3.2:8b-instruct",
                "details": {"parameter_size": "8B"},
            }
        ]
    }

    custom_ingest_models_payload = {
        "object": "list",
        "data": [
            {
                "id": "zai-org/GLM-4.5-Air",
                "context_window": 128000,
            },
            {
                "id": "meta-llama/Llama-3.3-70B-Instruct",
                "context_window": 131072,
            },
        ],
    }

    seen_custom_auth_headers: list[str] = []

    def mock_transport_factory(*, proxy_url: str | None) -> httpx.MockTransport:
        del proxy_url

        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if "openrouter.ai/api/v1/models" in url:
                return httpx.Response(200, json=openrouter_models_payload)
            if "127.0.0.1:11434/api/tags" in url:
                return httpx.Response(200, json=ollama_tags_payload)
            if "custom-combine.example.org/v1/models" in url:
                seen_custom_auth_headers.append(request.headers.get("Authorization", ""))
                return httpx.Response(200, json=custom_ingest_models_payload)
            return httpx.Response(404, json={"error": "not mocked"})

        return httpx.MockTransport(handler)

    app = create_app(
        settings=settings,
        keyring_backend=keyring,
        proxy_transport_factory=mock_transport_factory,
    )
    headers = {
        "Authorization": f"Bearer {settings.boot_session_token}",
        "Origin": "http://localhost:5173",
    }
    sync_validator = _schema_validator(settings.repo_root, "CatalogSyncResponse")
    list_validator = _schema_validator(settings.repo_root, "CatalogListResponse")
    ingest_validator = _schema_validator(settings.repo_root, "CustomProviderIngestResponse")

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        # 1. Force catalog sync
        r_sync = client.post("/api/v1/providers/catalog/sync", headers=headers)
        assert r_sync.status_code == 200
        sync_data = r_sync.json()
        sync_validator.validate(sync_data)
        assert sync_data["synced_providers"] >= 2
        assert sync_data["free_discovered"] >= 4

        # 2. Query filtered catalog for OpenRouter
        r_cat = client.get(
            "/api/v1/providers/catalog",
            headers=headers,
            params={"provider_id": "openrouter", "limit": 100},
        )
        assert r_cat.status_code == 200
        cat_data = r_cat.json()
        list_validator.validate(cat_data)

        by_slug = {item["model_slug"]: item for item in cat_data["items"]}
        assert by_slug["deepseek/deepseek-r1:free"]["is_free"] is True
        assert by_slug["deepseek/deepseek-r1:free"]["tier"] == "local_free"
        assert by_slug["deepseek/deepseek-r1:free"]["origin_country"] == "CN"

        assert by_slug["qwen/qwen-2.5-72b-instruct:free"]["is_free"] is True
        assert by_slug["qwen/qwen-2.5-72b-instruct:free"]["tier"] == "local_free"
        assert by_slug["qwen/qwen-2.5-72b-instruct:free"]["origin_country"] == "CN"
        assert by_slug["qwen/qwen-2.5-72b-instruct:free"]["supports_tools"] is True

        assert by_slug["mistralai/pixtral-12b:free"]["is_free"] is True
        assert by_slug["mistralai/pixtral-12b:free"]["tier"] == "local_free"
        assert by_slug["mistralai/pixtral-12b:free"]["origin_country"] == "EU"
        assert by_slug["mistralai/pixtral-12b:free"]["supports_vision"] is True

        assert by_slug["sberbank/gigachat-max-preview"]["is_free"] is False
        assert by_slug["sberbank/gigachat-max-preview"]["origin_country"] == "RU"
        assert by_slug["sberbank/gigachat-max-preview"]["tier"] in {"cheap_api", "balanced"}

        assert by_slug["anthropic/claude-opus-4"]["is_free"] is False
        assert by_slug["anthropic/claude-opus-4"]["tier"] == "flagship_api"
        assert by_slug["anthropic/claude-opus-4"]["origin_country"] == "US"
        assert by_slug["anthropic/claude-opus-4"]["context_length"] == 200000

        # Verify Ollama /api/tags model classified as LOCAL + local_free
        r_ollama = client.get(
            "/api/v1/providers/catalog",
            headers=headers,
            params={"provider_id": "ollama_local"},
        )
        assert r_ollama.status_code == 200
        ollama_by_slug = {m["model_slug"]: m for m in r_ollama.json()["items"]}
        assert ollama_by_slug["llama3.2:8b-instruct"]["is_free"] is True
        assert ollama_by_slug["llama3.2:8b-instruct"]["origin_country"] == "LOCAL"
        assert ollama_by_slug["llama3.2:8b-instruct"]["tier"] == "local_free"

        # 3. 1-Click Auto-Ingest of a custom OpenAI-compatible provider (notice base_url without /v1 auto-discovers /v1/models)
        secret_k1 = "sk-custom-ingest-secret-alpha-1001"
        secret_k2 = "sk-custom-ingest-secret-beta-2002"
        r_ingest = client.post(
            "/api/v1/providers/custom/ingest",
            headers=headers,
            json={
                "name": "Custom Free Combine",
                "base_url": "https://custom-combine.example.org",
                "api_keys": [secret_k1, secret_k2],
                "is_free_tier": True,
            },
        )
        assert r_ingest.status_code == 200
        ingested = r_ingest.json()
        ingest_validator.validate(ingested)
        assert seen_custom_auth_headers == [f"Bearer {secret_k1}"]
        assert ingested["imported_models_count"] == 2
        assert ingested["free_models_count"] == 2
        assert ingested["active_keys_count"] == 2
        custom_pid = ingested["provider"]["id"]
        assert custom_pid == "custom_free_combine"
        assert ingested["provider"]["enabled"] is True
        assert ingested["provider"]["total_key_count"] == 2
        assert ingested["provider"]["active_key_count"] == 2

        # Secret Safety invariant: raw secret strings never leak into API payload or SQLite database!
        raw_json_dump = json.dumps(ingested)
        assert secret_k1 not in raw_json_dump
        assert secret_k2 not in raw_json_dump

        conn = sqlite3.connect(str(settings.effective_db_path))
        try:
            db_rows = conn.execute(
                """
                SELECT model_slug, tier, is_free, origin_country, enabled
                FROM discovered_models
                WHERE provider_id = ?
                ORDER BY model_slug ASC;
                """,
                (custom_pid,),
            ).fetchall()
            assert len(db_rows) == 2
            # GLM-4.5-Air -> CN, free; Llama-3.3-70B -> US, free
            assert db_rows[0] == ("meta-llama/Llama-3.3-70B-Instruct", "local_free", 1, "US", 1)
            assert db_rows[1] == ("zai-org/GLM-4.5-Air", "local_free", 1, "CN", 1)

            key_pool_dump = str(conn.execute("SELECT * FROM provider_key_pool;").fetchall())
            assert secret_k1 not in key_pool_dump
            assert secret_k2 not in key_pool_dump
        finally:
            conn.close()

        # Verify model toggle endpoint updates discovered_models and provider models list
        r_toggle = client.patch(
            "/api/v1/providers/catalog/models",
            headers=headers,
            json={"model_id": f"{custom_pid}/zai-org/GLM-4.5-Air", "enabled": False},
        )
        assert r_toggle.status_code == 200
        assert r_toggle.json()["enabled"] is False


def test_multikey_pool_rotates_three_keys_on_429_and_sums_quotas(tmp_path: Path) -> None:
    """2) Multi-Key Pool sums sliding quotas across 3 keys, instantly rotates key_1 -> key_2 on 429, and rotates key_2 -> key_3 on per-key window exhaustion."""
    settings = load_settings(argv=["--data-dir", str(tmp_path), "--mode", "dev"], environ={})
    keyring = InMemoryKeyring()
    keyring.set_password("OmniAIHub", "provider:deepseek", "sk-ds-backup-waterfall-9999")

    k1 = "sk-or-multikey-slot1-1111111111"
    k2 = "sk-or-multikey-slot2-2222222222"
    k3 = "sk-or-multikey-slot3-3333333333"
    seen_bearers: list[str] = []
    fail_key3_too = False

    def multikey_transport_factory(*, proxy_url: str | None) -> httpx.MockTransport:
        del proxy_url

        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            auth = request.headers.get("Authorization", "")
            if "openrouter.ai" in url and "/chat/completions" in url:
                seen_bearers.append(auth)
                if auth == f"Bearer {k1}":
                    return httpx.Response(
                        429,
                        headers={"Retry-After": "180"},
                        json={"error": {"message": "Rate limit exceeded for key 1"}},
                    )
                if auth == f"Bearer {k2}":
                    return httpx.Response(
                        200,
                        headers={"content-type": "text/event-stream"},
                        content=_sse_ok("Ответ через второй ключ пула!", prompt_tokens=70, completion_tokens=50),
                    )
                if auth == f"Bearer {k3}":
                    if fail_key3_too:
                        return httpx.Response(
                            429,
                            headers={"Retry-After": "180"},
                            json={"error": {"message": "Rate limit exceeded for key 3"}},
                        )
                    return httpx.Response(
                        200,
                        headers={"content-type": "text/event-stream"},
                        content=_sse_ok("Ответ через третий ключ пула!", prompt_tokens=30, completion_tokens=20),
                    )
            if "deepseek.com" in url and "/chat/completions" in url:
                return httpx.Response(
                    200,
                    headers={"content-type": "text/event-stream"},
                    content=_sse_ok("Waterfall фолбэк на DeepSeek после исчерпания всех 3 ключей."),
                )
            raise httpx.ConnectError("Offline in test")

        return httpx.MockTransport(handler)

    app = create_app(
        settings=settings,
        keyring_backend=keyring,
        proxy_transport_factory=multikey_transport_factory,
    )
    headers = {
        "Authorization": f"Bearer {settings.boot_session_token}",
        "Origin": "http://localhost:5173",
    }

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        # Configure per-key sliding limits: 100 tokens per 5h, 1000 per 7d, 5000 per 30d
        r_lim = client.put(
            "/api/v1/providers/openrouter/limits",
            headers=headers,
            json={
                "limit_5h_tokens": 100,
                "limit_7d_tokens": 1000,
                "limit_30d_tokens": 5000,
                "rpm_limit": 20,
                "rpd_requests": 200,
            },
        )
        assert r_lim.status_code == 200

        # Upload 3 keys into OpenRouter's Multi-Key Pool
        r_keys = client.put(
            "/api/v1/providers/openrouter/keys",
            headers=headers,
            json={"api_keys": [k1, k2, k3], "append": False},
        )
        assert r_keys.status_code == 200
        keys_status = r_keys.json()
        assert keys_status["total_key_count"] == 3
        assert keys_status["active_key_count"] == 3
        assert [s["key_slot"] for s in keys_status["key_pool"]] == ["key_1", "key_2", "key_3"]
        assert k1 not in json.dumps(keys_status)

        # Verify quotas analytics sums all 3 keys: 5h = 300, 7d = 3000, 30d = 15000
        r_quotas = client.get("/api/v1/analytics/quotas", headers=headers)
        assert r_quotas.status_code == 200
        or_q = next(p for p in r_quotas.json()["providers"] if p["provider_id"] == "openrouter")
        assert or_q["total_key_count"] == 3
        assert or_q["active_key_count"] == 3
        win_by_key = {w["window_key"]: w for w in or_q["windows"]}
        assert win_by_key["5h"]["limit"] == 300
        assert win_by_key["30d"]["limit"] == 15000

        r_cat_before = client.get("/api/v1/providers/catalog", headers=headers, params={"limit": 5})
        assert r_cat_before.status_code == 200
        # Only openrouter has free models + active keys right now -> 3 * 5000 = 15000 pool tokens
        assert r_cat_before.json()["available_free_tokens_pool"] == 15000

        with client.websocket_connect(
            f"/api/v1/ws?token={settings.boot_session_token}",
            headers={"Host": "127.0.0.1:18470", "Origin": "http://localhost:5173"},
        ) as ws:
            # Request #1: key_1 returns 429 -> instant rotation to key_2 -> succeeds with 120 tokens (>100 per-key 5h limit!)
            r_chat1 = client.post(
                "/api/v1/chat/completions",
                headers=headers,
                json={
                    "prompt": "Кратко: что такое индекс в SQLite?",
                    "cost_preference": "eco_first",
                },
            )
            assert r_chat1.status_code == 202
            msg_id_1 = r_chat1.json()["message_id"]
            evts_1 = _drain_ws_until_completed(ws, msg_id_1)
            text_1 = "".join(
                e["payload"]["delta_text"]
                for e in evts_1
                if e.get("event_type") == "chat.delta" and e.get("payload", {}).get("message_id") == msg_id_1
            )
            assert "Ответ через второй ключ пула!" in text_1
            assert seen_bearers == [f"Bearer {k1}", f"Bearer {k2}"]

            # Provider circuit MUST still be CLOSED because key_2 served it, while key_1 is OPEN (cooldown)!
            provs_mid = {p["id"]: p for p in client.get("/api/v1/providers", headers=headers).json()}
            assert provs_mid["openrouter"]["circuit_state"] == "CLOSED"
            assert provs_mid["openrouter"]["total_key_count"] == 3
            assert provs_mid["openrouter"]["active_key_count"] == 2
            pool_mid = {s["key_slot"]: s for s in provs_mid["openrouter"]["key_pool"]}
            assert pool_mid["key_1"]["is_active"] is False
            assert pool_mid["key_1"]["state"] == "OPEN"
            assert pool_mid["key_2"]["is_active"] is True
            assert pool_mid["key_3"]["is_active"] is True

            # Request #2: key_1 is in 429 cooldown AND key_2 used 120/100 5h tokens -> gateway skips BOTH and uses key_3!
            seen_bearers.clear()
            r_chat2 = client.post(
                "/api/v1/chat/completions",
                headers=headers,
                json={
                    "prompt": "Кратко: зачем нужен WAL режим?",
                    "cost_preference": "eco_first",
                },
            )
            assert r_chat2.status_code == 202
            msg_id_2 = r_chat2.json()["message_id"]
            evts_2 = _drain_ws_until_completed(ws, msg_id_2)
            text_2 = "".join(
                e["payload"]["delta_text"]
                for e in evts_2
                if e.get("event_type") == "chat.delta" and e.get("payload", {}).get("message_id") == msg_id_2
            )
            assert "Ответ через третий ключ пула!" in text_2
            assert seen_bearers == [f"Bearer {k3}"]

            # Request #3: now force key_3 to return 429 too -> all 3 keys exhausted/cooldown -> Waterfall switches to DeepSeek!
            fail_key3_too = True
            seen_bearers.clear()
            r_chat3 = client.post(
                "/api/v1/chat/completions",
                headers=headers,
                json={
                    "prompt": "Кратко: что такое VACUUM?",
                    "cost_preference": "eco_first",
                },
            )
            assert r_chat3.status_code == 202
            msg_id_3 = r_chat3.json()["message_id"]
            evts_3 = _drain_ws_until_completed(ws, msg_id_3)
            text_3 = "".join(
                e["payload"]["delta_text"]
                for e in evts_3
                if e.get("event_type") == "chat.delta" and e.get("payload", {}).get("message_id") == msg_id_3
            )
            assert "Waterfall фолбэк на DeepSeek" in text_3


def test_router_picks_best_free_model_by_health_and_ttft_for_complex_task(tmp_path: Path) -> None:
    """3) Stage1Router prioritizes free flagship-class model with best health_score/TTFT on complex tasks while preserving RU<->EN & DLP."""
    settings = load_settings(argv=["--data-dir", str(tmp_path), "--mode", "dev"], environ={})
    keyring = InMemoryKeyring()
    keyring.set_password("OmniAIHub", "provider:openrouter", "sk-or-router-scoring-key")
    keyring.set_password("OmniAIHub", "provider:openai", "sk-oa-paid-flagship-key")

    catalog_payload = {
        "data": [
            {
                "id": "meta-llama/llama-3.2-3b-instruct:free",
                "name": "Llama 3.2 3B Tiny (free)",
                "context_length": 32768,
                "pricing": {"prompt": "0", "completion": "0"},
                "supported_parameters": ["tools"],
            },
            {
                "id": "deepseek/deepseek-r1-degraded:free",
                "name": "DeepSeek R1 Slow Degraded (free)",
                "context_length": 128000,
                "pricing": {"prompt": "0", "completion": "0"},
                "supported_parameters": ["tools"],
            },
            {
                "id": "qwen/qwen-2.5-72b-instruct:free",
                "name": "Qwen 2.5 72B Fast Healthy (free)",
                "context_length": 131072,
                "pricing": {"prompt": "0", "completion": "0"},
                "supported_parameters": ["tools"],
            },
        ]
    }

    def scoring_transport_factory(*, proxy_url: str | None) -> httpx.MockTransport:
        del proxy_url

        def handler(request: httpx.Request) -> httpx.Response:
            if "openrouter.ai/api/v1/models" in str(request.url):
                return httpx.Response(200, json=catalog_payload)
            raise httpx.ConnectError("Offline in test")

        return httpx.MockTransport(handler)

    app = create_app(
        settings=settings,
        keyring_backend=keyring,
        proxy_transport_factory=scoring_transport_factory,
    )
    headers = {
        "Authorization": f"Bearer {settings.boot_session_token}",
        "Origin": "http://localhost:5173",
    }

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        assert client.post("/api/v1/providers/catalog/sync", headers=headers).status_code == 200

        # Seed realistic live telemetry (health_score & avg_ttft_ms) in discovered_models
        conn = sqlite3.connect(str(settings.effective_db_path))
        try:
            conn.execute(
                """
                UPDATE discovered_models
                SET health_score = 0.55, avg_ttft_ms = 3400.0
                WHERE id = 'openrouter/deepseek/deepseek-r1-degraded:free';
                """
            )
            conn.execute(
                """
                UPDATE discovered_models
                SET health_score = 0.98, avg_ttft_ms = 240.0
                WHERE id = 'openrouter/qwen/qwen-2.5-72b-instruct:free';
                """
            )
            conn.execute(
                """
                UPDATE discovered_models
                SET health_score = 0.99, avg_ttft_ms = 120.0
                WHERE id = 'openrouter/meta-llama/llama-3.2-3b-instruct:free';
                """
            )
            conn.commit()
        finally:
            conn.close()

        complex_prompt = (
            "Спроектируй распределённую архитектуру микросервисов с нуля и миграцию базы данных "
            "для высоконагруженной системы с учётом concurrency, race condition и sharding.\n"
            "Шаг 1: опиши границы контекстов и контракты.\n"
            "Шаг 2: спроектируй отказоустойчивость и идемпотентность.\n"
            "```python\nasync def dispatch_shard():\n    pass\n```"
        )

        # Balanced mode on complex task (c >= 4):
        # - Skips tiny 3B model (quality_rank too low for c >= 4)
        # - Prioritizes FREE 72B/R1 over paid openai/gpt-6-astra
        # - Picks qwen-2.5-72b-instruct:free (health=0.98, ttft=240ms) over deepseek-r1-degraded:free (health=0.55, ttft=3400ms)!
        r_triage = client.post(
            "/api/v1/chat/triage",
            headers=headers,
            json={
                "prompt": complex_prompt,
                "cost_preference": CostPreference.BALANCED.value,
                "requires_tools": True,
            },
        )
        assert r_triage.status_code == 200
        preview = r_triage.json()
        assert preview["triage"]["complexity"] >= 4
        assert preview["receipt_preview"]["model_id"] == "openrouter/qwen/qwen-2.5-72b-instruct:free"
        assert preview["receipt_preview"]["cost_tier"] == "local_free"
        assert "FREE" in preview["receipt_preview"]["decision_reason"]
        assert "ttft=240ms" in preview["receipt_preview"]["decision_reason"]

        # Verify RU<->EN auto-translation & DLP Secret Scrubber compatibility on the selected route
        container = app.state.container

        async def _verify_translation_and_dlp() -> tuple[tuple[bool, str | None], tuple[bool, str]]:
            req_obj = ChatPromptRequest(
                prompt=complex_prompt,
                cost_preference=CostPreference.BALANCED,
                requires_tools=True,
            )
            _, routes, _ = await container.router.select_candidate_routes(req_obj, max_candidates=2)
            top = routes[0]
            assert top.model.origin_country == "CN"
            trans_plan = container.router.resolve_translation_plan(
                prompt=req_obj.prompt,
                selected=top,
                translator_enabled=True,
            )
            dlp_decision = should_apply_dlp(
                top.provider,
                top.model,
                dlp_enabled=True,
                dlp_allow_paid_zero_retention=True,
            )
            return trans_plan, dlp_decision

        trans_plan, dlp_decision = asyncio.run(_verify_translation_and_dlp())
        assert trans_plan == (True, None)  # CN model translates Cyrillic -> EN automatically
        assert dlp_decision == (True, "external_free_tier")  # Free external model enforces DLP even when paid zero-retention is allowed

        # Exhaust OpenRouter quota -> router seamlessly falls back to paid flagship openai/gpt-6-astra!
        conn = sqlite3.connect(str(settings.effective_db_path))
        try:
            conn.execute(
                """
                UPDATE provider_limit_profiles
                SET limit_5h_tokens = 10
                WHERE provider_id = 'openrouter';
                """
            )
            conn.execute(
                """
                INSERT INTO usage_ledger (
                    id, provider_id, model_id, category_id, quota_mode,
                    prompt_tokens, completion_tokens, total_tokens,
                    original_currency, original_cost, fx_usd_rub, cost_usd, cost_rub,
                    key_slot, created_at
                ) VALUES (
                    'u_exhaust_or', 'openrouter', 'openrouter/qwen/qwen-2.5-72b-instruct:free',
                    5, 'exact_api', 20, 20, 40, 'NONE', 0.0, 98.5, 0.0, 0.0,
                    'key_1', strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                );
                """
            )
            conn.commit()
        finally:
            conn.close()

        r_fallback = client.post(
            "/api/v1/chat/triage",
            headers=headers,
            json={
                "prompt": complex_prompt,
                "cost_preference": CostPreference.BALANCED.value,
            },
        )
        assert r_fallback.status_code == 200
        assert r_fallback.json()["receipt_preview"]["provider_id"] == "openai"
        assert r_fallback.json()["receipt_preview"]["cost_tier"] == "flagship_api"
