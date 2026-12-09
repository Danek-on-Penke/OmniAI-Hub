"""Stage 7A integration tests: OpenAI-compatible API Gateway (/v1/*), SHA-256 sk-omni-* keys, DLP scrubbing, and Self-Healing Proxy failover."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

import httpx
import yaml
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker

from app.core.config import load_settings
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


def _openapi_validator(repo_root: Path, schema_name: str) -> Draft202012Validator:
    spec = yaml.safe_load((repo_root / "schemas" / "openapi.yaml").read_text(encoding="utf-8"))
    schema = {
        "$ref": f"#/components/schemas/{schema_name}",
        "components": spec["components"],
    }
    return Draft202012Validator(schema, format_checker=FormatChecker())


def _sse_openai_bytes(
    chunks_text: list[str],
    *,
    prompt_tokens: int = 24,
    completion_tokens: int = 12,
) -> bytes:
    lines: list[str] = []
    for piece in chunks_text:
        lines.append(
            f"data: {json.dumps({'choices': [{'delta': {'content': piece}}]}, ensure_ascii=False)}\n\n"
        )
    lines.append(
        f"data: {json.dumps({'choices': [{'delta': {}, 'finish_reason': 'stop'}], 'usage': {'prompt_tokens': prompt_tokens, 'completion_tokens': completion_tokens}}, ensure_ascii=False)}\n\n"
    )
    lines.append("data: [DONE]\n\n")
    return "".join(lines).encode("utf-8")


def test_gateway_key_lifecycle_sha256_scope_rpm_and_revocation(tmp_path: Path) -> None:
    """1) Create, verify SHA-256-only storage, enforce /v1/* scope & RPM, and revoke sk-omni-* keys (401)."""
    settings = load_settings(argv=["--data-dir", str(tmp_path), "--mode", "dev", "--enable-mock"], environ={})
    keyring = InMemoryKeyring()
    app = create_app(settings=settings, keyring_backend=keyring)

    admin_headers = {
        "Authorization": f"Bearer {settings.boot_session_token}",
        "Origin": "http://localhost:5173",
    }
    list_validator = _openapi_validator(settings.repo_root, "GatewayKeyListResponse")
    created_validator = _openapi_validator(settings.repo_root, "GatewayKeyCreatedResponse")
    info_validator = _openapi_validator(settings.repo_root, "GatewayKeyInfo")

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        r_empty = client.get("/api/v1/gateway/keys", headers=admin_headers)
        assert r_empty.status_code == 200
        empty_data = r_empty.json()
        list_validator.validate(empty_data)
        assert empty_data["base_url"] == f"http://127.0.0.1:{settings.port}/v1"
        assert empty_data["items"] == []

        r_create = client.post(
            "/api/v1/gateway/keys",
            headers=admin_headers,
            json={
                "name": "Cursor IDE",
                "default_profile": "eco_first",
                "rpm_limit": 1,
                "allow_web_bridge": False,
            },
        )
        assert r_create.status_code == 201
        created = r_create.json()
        created_validator.validate(created)

        raw_key = created["api_key"]
        key_id = created["id"]
        assert raw_key.startswith("sk-omni-")
        assert "..." in created["key_prefix"]
        assert created["is_revoked"] is False
        assert created["rpm_limit"] == 1
        assert created["allow_web_bridge"] is False

        # Verify SQLite stores ONLY SHA-256 hash (raw key never persisted in DB or audit logs)
        conn = sqlite3.connect(str(settings.effective_db_path))
        conn.row_factory = sqlite3.Row
        try:
            row = conn.execute("SELECT * FROM gateway_api_keys WHERE id = ?;", (key_id,)).fetchone()
            assert row is not None
            expected_digest = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
            assert row["key_hash"] == expected_digest
            assert raw_key not in str(dict(row))

            audit_rows = conn.execute("SELECT payload_json FROM audit_logs;").fetchall()
            for ar in audit_rows:
                assert raw_key not in str(ar["payload_json"])
        finally:
            conn.close()

        # Verify scope restriction: sk-omni-* CANNOT access /api/v1/* admin endpoints -> 403
        ext_headers = {"Authorization": f"Bearer {raw_key}"}
        r_forbidden = client.get("/api/v1/providers", headers=ext_headers)
        assert r_forbidden.status_code == 403
        assert r_forbidden.json()["error_code"] == "GATEWAY_KEY_SCOPE_FORBIDDEN"

        # IDE webview origin allowed on /v1/*
        r_models_ide = client.get(
            "/v1/models",
            headers={**ext_headers, "Origin": "vscode-webview://cursor-panel"},
        )
        assert r_models_ide.status_code == 200

        # Verify RPM limit enforcement (rpm_limit=1)
        r_first = client.post(
            "/v1/chat/completions",
            headers=ext_headers,
            json={
                "model": "mock/mock-fast",
                "messages": [{"role": "user", "content": "ping"}],
                "stream": False,
            },
        )
        assert r_first.status_code == 200

        r_rate_limited = client.post(
            "/v1/chat/completions",
            headers=ext_headers,
            json={
                "model": "mock/mock-fast",
                "messages": [{"role": "user", "content": "ping 2"}],
                "stream": False,
            },
        )
        assert r_rate_limited.status_code == 429
        assert "Retry-After" in r_rate_limited.headers
        assert r_rate_limited.json()["error"]["code"] == "rate_limit_exceeded"

        # Revoke key
        r_revoke = client.delete(f"/api/v1/gateway/keys/{key_id}", headers=admin_headers)
        assert r_revoke.status_code == 200
        revoked = r_revoke.json()
        info_validator.validate(revoked)
        assert revoked["is_revoked"] is True
        assert revoked["revoked_at"] is not None

        # Immediately rejected with 401 OpenAI invalid_api_key after revocation
        r_after_models = client.get("/v1/models", headers=ext_headers)
        assert r_after_models.status_code == 401
        assert r_after_models.json()["error"]["code"] == "invalid_api_key"

        r_after_chat = client.post(
            "/v1/chat/completions",
            headers=ext_headers,
            json={
                "model": "omni/auto",
                "messages": [{"role": "user", "content": "should fail"}],
            },
        )
        assert r_after_chat.status_code == 401
        assert r_after_chat.json()["error"]["code"] == "invalid_api_key"


def test_v1_models_returns_virtual_and_catalog_models_respecting_web_bridge_flag(
    tmp_path: Path,
) -> None:
    """2) GET /v1/models lists omni/auto, omni/eco, omni/max, omni/code + catalog models and filters web-bridge."""
    settings = load_settings(argv=["--data-dir", str(tmp_path), "--mode", "dev", "--enable-mock"], environ={})
    keyring = InMemoryKeyring()

    openrouter_models_payload = {
        "data": [
            {
                "id": "deepseek/deepseek-r1:free",
                "name": "DeepSeek R1 Free",
                "context_length": 128000,
                "pricing": {"prompt": "0", "completion": "0"},
                "supported_parameters": ["tools"],
                "architecture": {"input_modalities": ["text"]},
            }
        ]
    }

    def mock_transport_factory(*, proxy_url: str | None) -> httpx.MockTransport:
        del proxy_url

        def handler(request: httpx.Request) -> httpx.Response:
            if "openrouter.ai/api/v1/models" in str(request.url):
                return httpx.Response(200, json=openrouter_models_payload)
            return httpx.Response(404, json={"error": "not mocked"})

        return httpx.MockTransport(handler)

    app = create_app(
        settings=settings,
        keyring_backend=keyring,
        proxy_transport_factory=mock_transport_factory,
    )
    admin_headers = {
        "Authorization": f"Bearer {settings.boot_session_token}",
        "Origin": "http://localhost:5173",
    }
    models_validator = _openapi_validator(settings.repo_root, "OpenAIModelListResponse")

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        r_sync = client.post(
            "/api/v1/providers/catalog/sync",
            headers=admin_headers,
            json={"provider_id": "openrouter"},
        )
        assert r_sync.status_code == 200

        # Key WITHOUT Web-Bridge
        key_no_web = client.post(
            "/api/v1/gateway/keys",
            headers=admin_headers,
            json={"name": "NoWeb", "allow_web_bridge": False},
        ).json()["api_key"]

        # Key WITH Web-Bridge
        key_with_web = client.post(
            "/api/v1/gateway/keys",
            headers=admin_headers,
            json={"name": "WithWeb", "allow_web_bridge": True},
        ).json()["api_key"]

        r_no_web = client.get("/v1/models", headers={"Authorization": f"Bearer {key_no_web}"})
        assert r_no_web.status_code == 200
        payload_no_web = r_no_web.json()
        models_validator.validate(payload_no_web)
        ids_no_web = {m["id"] for m in payload_no_web["data"]}
        assert {"omni/auto", "omni/eco", "omni/max", "omni/code"}.issubset(ids_no_web)
        assert "openrouter/deepseek/deepseek-r1:free" in ids_no_web
        assert "mock/mock-fast" in ids_no_web
        assert not any(mid.startswith("claude_web/") for mid in ids_no_web)

        # Explicit web-bridge model blocked when allow_web_bridge=False
        r_blocked_web = client.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {key_no_web}"},
            json={
                "model": "claude_web/claude-3.7-sonnet-web",
                "messages": [{"role": "user", "content": "hi"}],
            },
        )
        assert r_blocked_web.status_code == 403
        assert r_blocked_web.json()["error"]["code"] == "web_bridge_disabled"

        # With allow_web_bridge=True, web-bridge models appear in /v1/models
        r_with_web = client.get("/v1/models", headers={"Authorization": f"Bearer {key_with_web}"})
        assert r_with_web.status_code == 200
        ids_with_web = {m["id"] for m in r_with_web.json()["data"]}
        assert any(mid.startswith("claude_web/") for mid in ids_with_web)


def test_v1_chat_completions_non_stream_stream_headers_ledger_and_dlp_scrubber(
    tmp_path: Path,
) -> None:
    """3) Verify /v1/chat/completions (stream=false & stream=true), X-OmniAI-* headers, usage_ledger, and DLP Secret Scrubber."""
    settings = load_settings(argv=["--data-dir", str(tmp_path), "--mode", "dev"], environ={})
    keyring = InMemoryKeyring()
    keyring.set_password("OmniAIHub", "provider:openrouter", "sk-or-test-key-0001")

    captured_upstream_bodies: list[dict[str, Any]] = []

    def mock_transport_factory(*, proxy_url: str | None) -> httpx.MockTransport:
        del proxy_url

        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if "openrouter.ai/api/v1/chat/completions" in url:
                body = json.loads(request.content.decode("utf-8"))
                captured_upstream_bodies.append(body)
                return httpx.Response(
                    200,
                    headers={"Content-Type": "text/event-stream"},
                    content=_sse_openai_bytes(
                        ["Ответ ", "через OpenAI Gateway!"],
                        prompt_tokens=40,
                        completion_tokens=15,
                    ),
                )
            return httpx.Response(404, json={"error": "not mocked"})

        return httpx.MockTransport(handler)

    app = create_app(
        settings=settings,
        keyring_backend=keyring,
        proxy_transport_factory=mock_transport_factory,
    )
    admin_headers = {
        "Authorization": f"Bearer {settings.boot_session_token}",
        "Origin": "http://localhost:5173",
    }
    completion_validator = _openapi_validator(settings.repo_root, "OpenAIChatCompletionResponse")

    secret_openai = "sk-proj-supersecretkeyvalue1234567890"
    secret_db = "DB_PASSWORD=TopSecretDbPassword99"
    secret_gh = "ghp_123456789012345678901234567890123456"

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        created_key = client.post(
            "/api/v1/gateway/keys",
            headers=admin_headers,
            json={"name": "Continue VSCode", "default_profile": "eco_first", "rpm_limit": 60},
        ).json()
        ext_headers = {"Authorization": f"Bearer {created_key['api_key']}"}

        # A) Non-streaming (stream=False) with secrets that MUST be scrubbed by DLP
        r_non_stream = client.post(
            "/v1/chat/completions",
            headers=ext_headers,
            json={
                "model": "omni/eco",
                "stream": False,
                "messages": [
                    {
                        "role": "user",
                        "content": f"Fix my config: {secret_openai} and {secret_db}",
                    }
                ],
            },
        )
        assert r_non_stream.status_code == 200
        resp_json = r_non_stream.json()
        completion_validator.validate(resp_json)
        assert resp_json["object"] == "chat.completion"
        assert resp_json["choices"][0]["message"]["role"] == "assistant"
        assert resp_json["choices"][0]["message"]["content"] == "Ответ через OpenAI Gateway!"
        assert resp_json["choices"][0]["finish_reason"] == "stop"
        assert resp_json["usage"] == {
            "prompt_tokens": 40,
            "completion_tokens": 15,
            "total_tokens": 55,
        }

        assert r_non_stream.headers["X-OmniAI-Provider"] == "openrouter"
        assert r_non_stream.headers["X-OmniAI-Model"].startswith("openrouter/")
        assert r_non_stream.headers["X-OmniAI-Transport"] == "api"
        assert r_non_stream.headers["X-OmniAI-Key-Slot"] == "key_1"

        assert len(captured_upstream_bodies) == 1
        sent_1 = json.dumps(captured_upstream_bodies[0], ensure_ascii=False)
        assert secret_openai not in sent_1
        assert "TopSecretDbPassword99" not in sent_1
        assert "[REDACTED_SECRET]" in sent_1

        # B) Streaming (stream=True) with valid SSE chunks + [DONE]
        with client.stream(
            "POST",
            "/v1/chat/completions",
            headers=ext_headers,
            json={
                "model": "omni/auto",
                "stream": True,
                "stream_options": {"include_usage": True},
                "messages": [
                    {
                        "role": "user",
                        "content": f"Check GitHub token {secret_gh}",
                    }
                ],
            },
        ) as r_stream:
            assert r_stream.status_code == 200
            assert r_stream.headers["content-type"].startswith("text/event-stream")
            assert r_stream.headers["X-OmniAI-Provider"] == "openrouter"
            assert r_stream.headers["X-OmniAI-Transport"] == "api"
            assert r_stream.headers["X-OmniAI-Key-Slot"] == "key_1"

            raw_lines = [line for line in r_stream.iter_lines() if line]

        assert raw_lines[-1] == "data: [DONE]"
        sse_events = [
            json.loads(line[5:].strip())
            for line in raw_lines[:-1]
            if line.startswith("data:")
        ]
        assert len(sse_events) >= 4
        assert all(ev["object"] == "chat.completion.chunk" for ev in sse_events)
        assert sse_events[0]["choices"][0]["delta"] == {"role": "assistant"}

        assembled_text = "".join(
            ev["choices"][0]["delta"].get("content", "")
            for ev in sse_events
            if ev.get("choices")
        )
        assert assembled_text == "Ответ через OpenAI Gateway!"
        assert any(
            ev.get("choices") and ev["choices"][0].get("finish_reason") == "stop"
            for ev in sse_events
        )
        usage_events = [ev for ev in sse_events if "usage" in ev]
        assert len(usage_events) == 1
        assert usage_events[0]["usage"]["total_tokens"] == 55

        assert len(captured_upstream_bodies) == 2
        sent_2 = json.dumps(captured_upstream_bodies[1], ensure_ascii=False)
        assert secret_gh not in sent_2
        assert "[REDACTED_SECRET]" in sent_2

        # Verify usage_ledger & gateway_api_keys counters & audit log
        r_keys = client.get("/api/v1/gateway/keys", headers=admin_headers)
        assert r_keys.status_code == 200
        key_entry = next(item for item in r_keys.json()["items"] if item["id"] == created_key["id"])
        assert key_entry["total_requests"] == 2
        assert key_entry["total_tokens"] == 110
        assert key_entry["last_used_at"] is not None

        conn = sqlite3.connect(str(settings.effective_db_path))
        conn.row_factory = sqlite3.Row
        try:
            ledger_rows = conn.execute(
                "SELECT provider_id, total_tokens FROM usage_ledger WHERE provider_id = 'openrouter';"
            ).fetchall()
            assert len(ledger_rows) == 2
            assert sum(int(r["total_tokens"]) for r in ledger_rows) == 110

            audit_completions = conn.execute(
                "SELECT payload_json FROM audit_logs WHERE event_type = 'OPENAI_GATEWAY_COMPLETION' ORDER BY seq_no ASC;"
            ).fetchall()
            assert len(audit_completions) == 2
            p0 = json.loads(audit_completions[0]["payload_json"])
            assert p0["dlp_redacted_count"] >= 2
            p1 = json.loads(audit_completions[1]["payload_json"])
            assert p1["dlp_redacted_count"] >= 1
            assert p1["stream"] is True
        finally:
            conn.close()


def test_self_healing_proxy_protocol_error_cooldown_and_backup_failover(
    tmp_path: Path,
) -> None:
    """4A) ProtocolError: Malformed reply on first pool proxy puts it into cooldown, logs PROXY_FAILOVER, and succeeds via backup proxy."""
    settings = load_settings(argv=["--data-dir", str(tmp_path), "--mode", "dev"], environ={})
    keyring = InMemoryKeyring()
    keyring.set_password("OmniAIHub", "provider:openrouter", "sk-or-test-key-failover")

    proxy_hits: dict[str, int] = {"nl-edge1": 0, "fi-edge2": 0, "direct": 0}

    def mock_transport_factory(*, proxy_url: str | None) -> httpx.MockTransport:
        def handler(_request: httpx.Request) -> httpx.Response:
            if proxy_url and "nl-edge1" in proxy_url:
                proxy_hits["nl-edge1"] += 1
                raise httpx.RemoteProtocolError("ProtocolError: Malformed reply")
            if proxy_url and "fi-edge2" in proxy_url:
                proxy_hits["fi-edge2"] += 1
                return httpx.Response(
                    200,
                    headers={"Content-Type": "text/event-stream"},
                    content=_sse_openai_bytes(["Recovered via backup proxy"]),
                )
            proxy_hits["direct"] += 1
            return httpx.Response(404, json={"error": "unexpected direct"})

        return httpx.MockTransport(handler)

    app = create_app(
        settings=settings,
        keyring_backend=keyring,
        proxy_transport_factory=mock_transport_factory,
    )
    admin_headers = {
        "Authorization": f"Bearer {settings.boot_session_token}",
        "Origin": "http://localhost:5173",
    }

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        # 1st call: node 0 (nl-edge1) fails with Malformed reply -> fails over to node 1 (fi-edge2)
        r1 = client.post(
            "/v1/chat/completions",
            headers=admin_headers,
            json={
                "model": "openrouter/deepseek/deepseek-chat-v3-0324:free",
                "stream": False,
                "messages": [{"role": "user", "content": "test failover"}],
            },
        )
        assert r1.status_code == 200
        assert r1.json()["choices"][0]["message"]["content"] == "Recovered via backup proxy"
        assert proxy_hits["nl-edge1"] == 1
        assert proxy_hits["fi-edge2"] == 1

        proxy_router = app.state.container.proxy_router
        assert proxy_router.is_node_healthy("pool_global", "openrouter", 0) is False
        assert proxy_router.is_node_healthy("pool_global", "openrouter", 1) is True

        snap = proxy_router.get_unhealthy_nodes_snapshot()
        assert "pool_global:0" in snap
        assert snap["pool_global:0"]["error_code"] == "PROXY_PROTOCOL_MISMATCH"

        conn = sqlite3.connect(str(settings.effective_db_path))
        conn.row_factory = sqlite3.Row
        try:
            failovers = conn.execute(
                "SELECT * FROM audit_logs WHERE event_type = 'PROXY_FAILOVER';"
            ).fetchall()
            assert len(failovers) == 1
            f_payload = json.loads(failovers[0]["payload_json"])
            assert f_payload["provider_id"] == "openrouter"
            assert f_payload["proxy_profile_id"] == "pool_global"
            assert f_payload["failed_node_index"] == 0
            assert f_payload["error_code"] == "PROXY_PROTOCOL_MISMATCH"
            assert "fi-edge2.proxy.example.net:8080" in f_payload["fallback_target"]
        finally:
            conn.close()

        # 2nd call: node 0 is in cooldown, so it is skipped immediately -> only fi-edge2 hit
        r2 = client.post(
            "/v1/chat/completions",
            headers=admin_headers,
            json={
                "model": "openrouter/deepseek/deepseek-chat-v3-0324:free",
                "stream": False,
                "messages": [{"role": "user", "content": "second call"}],
            },
        )
        assert r2.status_code == 200
        assert proxy_hits["nl-edge1"] == 1
        assert proxy_hits["fi-edge2"] == 2


def test_self_healing_proxy_error_falls_back_to_direct_channel(tmp_path: Path) -> None:
    """4B) ProxyError on all pool nodes falls back cleanly to DIRECT channel (for non-geo-pinned provider) with PROXY_FAILOVER audit."""
    settings = load_settings(argv=["--data-dir", str(tmp_path), "--mode", "dev"], environ={})
    keyring = InMemoryKeyring()
    keyring.set_password("OmniAIHub", "provider:openai", "sk-openai-test-key-0001")

    hits: dict[str, int] = {"nl-edge1": 0, "fi-edge2": 0, "direct": 0}

    def mock_transport_factory(*, proxy_url: str | None) -> httpx.MockTransport:
        def handler(_request: httpx.Request) -> httpx.Response:
            if proxy_url and "nl-edge1" in proxy_url:
                hits["nl-edge1"] += 1
                raise httpx.ProxyError("ProxyError: 502 Tunnel Connection Failed")
            if proxy_url and "fi-edge2" in proxy_url:
                hits["fi-edge2"] += 1
                raise httpx.ProxyError("ProxyError: 504 Proxy Timeout")
            if proxy_url is None:
                hits["direct"] += 1
                return httpx.Response(
                    200,
                    headers={"Content-Type": "text/event-stream"},
                    content=_sse_openai_bytes(["Recovered via DIRECT channel"]),
                )
            return httpx.Response(500, json={"error": "unexpected"})

        return httpx.MockTransport(handler)

    app = create_app(
        settings=settings,
        keyring_backend=keyring,
        proxy_transport_factory=mock_transport_factory,
    )
    admin_headers = {
        "Authorization": f"Bearer {settings.boot_session_token}",
        "Origin": "http://localhost:5173",
    }

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        r = client.post(
            "/v1/chat/completions",
            headers=admin_headers,
            json={
                "model": "openai/gpt-4o-mini",
                "stream": False,
                "messages": [{"role": "user", "content": "direct fallback test"}],
            },
        )
        assert r.status_code == 200
        assert r.json()["choices"][0]["message"]["content"] == "Recovered via DIRECT channel"
        assert hits == {"nl-edge1": 1, "fi-edge2": 1, "direct": 1}

        proxy_router = app.state.container.proxy_router
        assert proxy_router.is_node_healthy("pool_global", "openai", 0) is False
        assert proxy_router.is_node_healthy("pool_global", "openai", 1) is False

        conn = sqlite3.connect(str(settings.effective_db_path))
        conn.row_factory = sqlite3.Row
        try:
            failovers = conn.execute(
                "SELECT payload_json FROM audit_logs WHERE event_type = 'PROXY_FAILOVER' ORDER BY seq_no ASC;"
            ).fetchall()
            assert len(failovers) == 2
            p0 = json.loads(failovers[0]["payload_json"])
            p1 = json.loads(failovers[1]["payload_json"])
            assert p0["error_code"] == "PROXY_ERROR"
            assert p1["error_code"] == "PROXY_ERROR"
            assert p1["fallback_target"] == "DIRECT"
        finally:
            conn.close()
