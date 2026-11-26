"""End-to-end integration tests for FastAPI Gateway, Auth/Origin, Mock WS streaming, 429 CB, and Audit."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker
from starlette.testclient import WebSocketDenialResponse

from app.core.config import load_settings
from app.main import create_app


class InMemoryKeyring:
    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service_name: str, username: str) -> str | None:
        return self.store.get((service_name, username))

    def set_password(self, service_name: str, username: str, password: str) -> None:
        self.store[(service_name, username)] = password

    def delete_password(self, service_name: str, username: str) -> None:
        self.store.pop((service_name, username), None)


def _ws_validator() -> Draft202012Validator:
    repo_root = Path(__file__).resolve().parents[3]
    schema = json.loads((repo_root / "schemas" / "ws-events.schema.json").read_text(encoding="utf-8"))
    return Draft202012Validator(schema, format_checker=FormatChecker())


def test_gateway_auth_origin_and_dev_session_lifecycle(tmp_path: Path) -> None:
    settings = load_settings(argv=["--data-dir", str(tmp_path), "--mode", "dev"], environ={})
    app = create_app(settings=settings, keyring_backend=InMemoryKeyring())
    token = settings.boot_session_token
    session_file = settings.effective_run_dir / "dev-session.json"

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        assert session_file.exists()
        session_data = json.loads(session_file.read_text(encoding="utf-8"))
        assert session_data["token"] == token

        # 1. /health is unauthenticated
        r_health = client.get("/api/v1/health")
        assert r_health.status_code == 200
        assert r_health.json()["status"] == "ok"

        # 2. Missing Bearer token -> 401
        r_unauth = client.get("/api/v1/providers")
        assert r_unauth.status_code == 401
        assert r_unauth.json()["error_code"] == "UNAUTHORIZED"

        # 3. Foreign Origin -> 403 even with valid Bearer token
        r_evil = client.get(
            "/api/v1/providers",
            headers={
                "Authorization": f"Bearer {token}",
                "Origin": "https://evil.com",
            },
        )
        assert r_evil.status_code == 403
        assert r_evil.json()["error_code"] == "ORIGIN_BLOCKED"

        # 4. Allowed dev Origin succeeds
        r_ok = client.get(
            "/api/v1/providers",
            headers={
                "Authorization": f"Bearer {token}",
                "Origin": "http://localhost:5173",
            },
        )
        assert r_ok.status_code == 200
        assert any(p["id"] == "mock" for p in r_ok.json())

        # 5. Audit log recorded AUTH_FAILURE and ORIGIN_BLOCKED and hash-chain is intact
        r_audit = client.get("/api/v1/audit", headers={"Authorization": f"Bearer {token}"})
        assert r_audit.status_code == 200
        event_types = {entry["event_type"] for entry in r_audit.json()}
        assert "APP_BOOT" in event_types
        assert "AUTH_FAILURE" in event_types
        assert "ORIGIN_BLOCKED" in event_types

        r_verify = client.get(
            "/api/v1/audit/verify-chain",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r_verify.status_code == 200
        assert r_verify.json()["valid"] is True

        # 6. WebSocket must reject missing token and foreign Origin before accept
        with (
            pytest.raises(WebSocketDenialResponse),
            client.websocket_connect(
                "/api/v1/ws",
                headers={"Host": "127.0.0.1:18470", "Origin": "http://localhost:5173"},
            ),
        ):
            pass

        with (
            pytest.raises(WebSocketDenialResponse),
            client.websocket_connect(
                f"/api/v1/ws?token={token}",
                headers={"Host": "127.0.0.1:18470", "Origin": "https://evil.com"},
            ),
        ):
            pass

        # 7. Stage 5 pipelines endpoint is active and returns declarative pipeline manifests
        r_pipelines = client.get("/api/v1/pipelines", headers={"Authorization": f"Bearer {token}"})
        assert r_pipelines.status_code == 200
        manifests = r_pipelines.json()
        assert len(manifests) >= 7
        assert any(m["pipeline_id"] == "slides_deck" for m in manifests)

    # Graceful shutdown cleans up dev-session.json
    assert not session_file.exists()


def test_prod_mode_rejects_vite_dev_origin_and_writes_no_session_file(tmp_path: Path) -> None:
    settings = load_settings(argv=["--data-dir", str(tmp_path), "--mode", "prod"], environ={})
    app = create_app(settings=settings, keyring_backend=InMemoryKeyring())
    token = settings.boot_session_token
    session_file = settings.effective_run_dir / "dev-session.json"

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        assert not session_file.exists()

        r_dev_origin = client.get(
            "/api/v1/providers",
            headers={
                "Authorization": f"Bearer {token}",
                "Origin": "http://localhost:5173",
            },
        )
        assert r_dev_origin.status_code == 403

        r_tauri_origin = client.get(
            "/api/v1/providers",
            headers={
                "Authorization": f"Bearer {token}",
                "Origin": "https://tauri.localhost",
            },
        )
        assert r_tauri_origin.status_code == 200


def test_ws_streaming_mock_429_cb_reset_and_stop(tmp_path: Path) -> None:
    settings = load_settings(
        argv=["--data-dir", str(tmp_path), "--mode", "dev", "--enable-mock"],
        environ={},
    )
    keyring = InMemoryKeyring()
    app = create_app(settings=settings, keyring_backend=keyring)
    token = settings.boot_session_token
    headers = {"Authorization": f"Bearer {token}", "Origin": "http://localhost:5173"}
    ws_validator = _ws_validator()

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        # Store & delete secret without ever exposing secret in GET /providers
        r_put_sec = client.put(
            "/api/v1/providers/openai/secret",
            headers=headers,
            json={"secret_value": "sk-test-never-leak-1234567890abcdef"},
        )
        assert r_put_sec.status_code == 204
        provs = client.get("/api/v1/providers", headers=headers).json()
        openai_p = next(p for p in provs if p["id"] == "openai")
        assert openai_p["has_secret"] is True
        assert "sk-test-never-leak" not in json.dumps(provs)

        # Toggle enabled & delete secret cleanly
        r_patch = client.patch(
            "/api/v1/providers/openai",
            headers=headers,
            json={"enabled": False},
        )
        assert r_patch.status_code == 200
        assert r_patch.json()["enabled"] is False
        r_del_sec = client.delete("/api/v1/providers/openai/secret", headers=headers)
        assert r_del_sec.status_code == 204
        provs_after_del = client.get("/api/v1/providers", headers=headers).json()
        assert next(p for p in provs_after_del if p["id"] == "openai")["has_secret"] is False

        # Ping mock provider
        r_ping = client.post("/api/v1/providers/mock/ping", headers=headers)
        assert r_ping.status_code == 200
        assert r_ping.json()["ok"] is True

        # Open WebSocket and stream normal completion through mock
        with client.websocket_connect(
            f"/api/v1/ws?token={token}",
            headers={"Host": "127.0.0.1:18470", "Origin": "http://localhost:5173"},
        ) as ws:
            r_chat = client.post(
                "/api/v1/chat/completions",
                headers=headers,
                json={
                    "prompt": "Напиши пример функции Python",
                    "explicit_provider_id": "mock",
                    "explicit_model_id": "mock/mock-fast",
                },
            )
            assert r_chat.status_code == 202
            accepted = r_chat.json()
            conv_id = accepted["conversation_id"]
            msg_id = accepted["message_id"]
            receipt_id = accepted["receipt"]["id"]

            events: list[dict[str, Any]] = []
            while True:
                ev = ws.receive_json()
                ws_validator.validate(ev)
                events.append(ev)
                if ev["event_type"] == "chat.completed" and ev["payload"]["message_id"] == msg_id:
                    break

            types = [e["event_type"] for e in events]
            assert types[0] == "chat.receipt"
            assert "chat.delta" in types
            assert "quota.updated" in types
            assert types[-1] == "chat.completed"
            assert events[-1]["payload"]["finish_reason"] == "stop"

            # Verify persistence in conversation detail & usage_ledger
            r_conv = client.get(f"/api/v1/conversations/{conv_id}", headers=headers)
            assert r_conv.status_code == 200
            conv_detail = r_conv.json()
            assert len(conv_detail["messages"]) == 2
            assert conv_detail["messages"][1]["receipt"]["id"] == receipt_id
            assert conv_detail["messages"][1]["usage"]["provider_id"] == "mock"

            # Verify escalation flow
            r_esc = client.post(
                "/api/v1/chat/escalate",
                headers=headers,
                json={"receipt_id": receipt_id, "target_model_id": "mock/mock-reasoning"},
            )
            assert r_esc.status_code == 202
            esc_msg_id = r_esc.json()["message_id"]
            while True:
                ev = ws.receive_json()
                ws_validator.validate(ev)
                if ev["event_type"] == "chat.completed" and ev["payload"]["message_id"] == esc_msg_id:
                    break

            # Verify Stop generation mid-stream with [mock:slow]
            r_slow = client.post(
                "/api/v1/chat/completions",
                headers=headers,
                json={
                    "conversation_id": conv_id,
                    "prompt": "[mock:slow] длинная генерация",
                    "explicit_provider_id": "mock",
                    "explicit_model_id": "mock/mock-fast",
                },
            )
            assert r_slow.status_code == 202
            slow_msg_id = r_slow.json()["message_id"]

            # Wait for first delta, then call /stop
            while True:
                ev = ws.receive_json()
                ws_validator.validate(ev)
                if ev["event_type"] == "chat.delta" and ev["payload"]["message_id"] == slow_msg_id:
                    break

            r_stop = client.post(f"/api/v1/chat/completions/{slow_msg_id}/stop", headers=headers)
            assert r_stop.status_code == 200
            assert r_stop.json()["cancelled"] is True

            while True:
                ev = ws.receive_json()
                ws_validator.validate(ev)
                if ev["event_type"] == "chat.completed" and ev["payload"]["message_id"] == slow_msg_id:
                    assert ev["payload"]["finish_reason"] == "cancelled"
                    break

            # Verify [mock:429] trips Circuit Breaker to OPEN, blocks next request, and reset restores it
            r_429 = client.post(
                "/api/v1/chat/completions",
                headers=headers,
                json={
                    "conversation_id": conv_id,
                    "prompt": "[mock:429] trigger rate limit",
                    "explicit_provider_id": "mock",
                    "explicit_model_id": "mock/mock-fast",
                },
            )
            assert r_429.status_code == 202
            rl_msg_id = r_429.json()["message_id"]

            seen_open = False
            while True:
                ev = ws.receive_json()
                ws_validator.validate(ev)
                if (
                    ev["event_type"] == "circuit.changed"
                    and ev["payload"]["provider_id"] == "mock"
                    and ev["payload"]["state"] == "OPEN"
                ):
                    seen_open = True
                if ev["event_type"] == "chat.completed" and ev["payload"]["message_id"] == rl_msg_id:
                    assert ev["payload"]["finish_reason"] == "fallback_required"
                    break
            assert seen_open is True

        # Next request to explicit mock must fail at route gate (503 ROUTE_EXHAUSTED)
        r_blocked = client.post(
            "/api/v1/chat/completions",
            headers=headers,
            json={
                "conversation_id": conv_id,
                "prompt": "should be blocked",
                "explicit_provider_id": "mock",
            },
        )
        assert r_blocked.status_code == 503
        assert r_blocked.json()["error_code"] == "ROUTE_EXHAUSTED"

        # Reset Circuit Breaker -> succeeds again
        r_reset = client.post("/api/v1/providers/mock/circuit/reset", headers=headers)
        assert r_reset.status_code == 200
        assert r_reset.json()["circuit_state"] == "CLOSED"

        with client.websocket_connect(
            f"/api/v1/ws?token={token}",
            headers={"Host": "127.0.0.1:18470", "Origin": "http://localhost:5173"},
        ) as ws2:
            r_after_reset = client.post(
                "/api/v1/chat/completions",
                headers=headers,
                json={
                    "conversation_id": conv_id,
                    "prompt": "ok after reset",
                    "explicit_provider_id": "mock",
                },
            )
            assert r_after_reset.status_code == 202
            after_msg_id = r_after_reset.json()["message_id"]
            while True:
                ev = ws2.receive_json()
                ws_validator.validate(ev)
                if ev["event_type"] == "chat.completed" and ev["payload"]["message_id"] == after_msg_id:
                    assert ev["payload"]["finish_reason"] == "stop"
                    break

        # Verify LLMOps analytics & append-only audit_logs
        r_llmops = client.get("/api/v1/analytics/llmops", headers=headers)
        assert r_llmops.status_code == 200
        assert r_llmops.json()["total_requests"] >= 2

        # Delete conversation cleanly
        r_del_conv = client.delete(f"/api/v1/conversations/{conv_id}", headers=headers)
        assert r_del_conv.status_code == 204

    # Verify DB file has canonical usage_ledger rows and audit_logs triggers work
    conn = sqlite3.connect(str(settings.effective_db_path))
    try:
        ledger_cnt = conn.execute("SELECT COUNT(*) FROM usage_ledger;").fetchone()[0]
        assert ledger_cnt >= 2
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute("DELETE FROM audit_logs;")
    finally:
        conn.close()


def test_check_geo_endpoint_marks_gemini_geo_blocked_and_blocks_chat(tmp_path: Path) -> None:
    settings = load_settings(argv=["--data-dir", str(tmp_path), "--mode", "dev"], environ={})
    keyring = InMemoryKeyring()
    keyring.set_password("OmniAIHub", "provider:gemini", "AIzaFakeGeminiKey12345678901234567890123")

    def transport_factory(*, proxy_url: str | None) -> httpx.MockTransport:
        del proxy_url

        def handler(request: httpx.Request) -> httpx.Response:
            if "ipinfo.io" in str(request.url):
                return httpx.Response(200, json={"ip": "91.1.2.3", "country": "RU"})
            return httpx.Response(500, json={"error": "should never reach upstream"})

        return httpx.MockTransport(handler)

    app = create_app(
        settings=settings,
        keyring_backend=keyring,
        proxy_transport_factory=transport_factory,
    )
    headers = {"Authorization": f"Bearer {settings.boot_session_token}"}

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        r_geo = client.post(
            "/api/v1/proxies/check-geo",
            headers=headers,
            json={"proxy_profile_id": "pin_de_google"},
        )
        assert r_geo.status_code == 200
        res = r_geo.json()
        assert len(res) == 1
        assert res[0]["is_healthy"] is False
        assert res[0]["actual_country"] == "RU"

        r_chat = client.post(
            "/api/v1/chat/completions",
            headers=headers,
            json={
                "prompt": "test gemini",
                "explicit_provider_id": "gemini",
            },
        )
        assert r_chat.status_code == 503
        assert r_chat.json()["error_code"] == "ROUTE_EXHAUSTED"
