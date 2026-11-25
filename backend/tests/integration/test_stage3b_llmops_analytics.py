# ruff: noqa: RUF001
"""Integration tests for Stage 3B extended GET /api/v1/analytics/llmops."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import httpx
import yaml
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker

from app.core.config import load_settings
from app.main import create_app


class InMemoryKeyring:
    """In-memory Keyring double isolating tests from Windows Credential Manager."""

    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service_name: str, username: str) -> str | None:
        return self.store.get((service_name, username))

    def set_password(self, service_name: str, username: str, password: str) -> None:
        self.store[(service_name, username)] = password

    def delete_password(self, service_name: str, username: str) -> None:
        self.store.pop((service_name, username), None)


def _llmops_validator(repo_root: Path) -> Draft202012Validator:
    spec = yaml.safe_load((repo_root / "schemas" / "openapi.yaml").read_text(encoding="utf-8"))
    schema = {
        "$ref": "#/components/schemas/LlmOpsAnalytics",
        "components": spec["components"],
    }
    return Draft202012Validator(schema, format_checker=FormatChecker())


def _drain_ws_until_terminal(ws: Any, message_id: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for _ in range(200):
        evt = ws.receive_json()
        events.append(evt)
        evt_type = evt.get("event_type")
        payload = evt.get("payload", {})
        if evt_type == "chat.completed" and payload.get("message_id") == message_id:
            return events
    raise AssertionError(f"Timed out waiting for chat.completed for message_id={message_id}")


def test_llmops_analytics_empty_db_returns_zeroes(tmp_path: Path) -> None:
    """Empty ledger must return valid zeroed LlmOpsAnalytics strictly matching openapi.yaml."""
    settings = load_settings(argv=["--data-dir", str(tmp_path), "--mode", "dev"], environ={})
    app = create_app(settings=settings, keyring_backend=InMemoryKeyring())
    token = settings.boot_session_token
    validator = _llmops_validator(settings.repo_root)

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        res = client.get("/api/v1/analytics/llmops", headers={"Authorization": f"Bearer {token}"})
        assert res.status_code == 200
        body = res.json()
        validator.validate(body)

        assert body["total_requests"] == 0
        assert body["total_prompt_tokens"] == 0
        assert body["total_completion_tokens"] == 0
        assert body["total_cost_usd"] == 0.0
        assert body["total_cost_rub"] == 0.0
        assert body["avg_latency_ms"] == 0.0
        assert body["escalation_rate_pct"] == 0.0
        assert body["fallback_count"] == 0
        assert body["fallback_rate_pct"] == 0.0
        assert body["circuit_trip_count"] == 0
        assert body["estimated_savings_usd"] == 0.0
        assert body["estimated_savings_rub"] == 0.0
        assert body["fx_usd_rub"] > 0.0
        assert body["by_provider"] == []
        assert body["by_category"] == []
        assert body["by_day"] == []


def test_llmops_analytics_aggregates_categories_days_fallbacks_cb_and_savings(tmp_path: Path) -> None:
    """End-to-end verification of by_category, by_day, fallback_rate_pct, circuit_trip_count, and savings."""
    settings = load_settings(argv=["--data-dir", str(tmp_path), "--mode", "dev"], environ={})

    def failing_remote_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "geo" in url:
            return httpx.Response(200, json={"country": "DE", "ip": "198.51.100.42"})
        if "127.0.0.1" in url or "localhost" in url:
            raise httpx.ConnectError("local runtime offline in test", request=request)
        return httpx.Response(500, json={"error": {"message": "synthetic upstream 500"}})

    def make_transport(*, proxy_url: str | None = None) -> httpx.MockTransport:
        _ = proxy_url
        return httpx.MockTransport(failing_remote_handler)

    app = create_app(
        settings=settings,
        keyring_backend=InMemoryKeyring(),
        proxy_transport_factory=make_transport,
    )
    token = settings.boot_session_token
    headers = {"Authorization": f"Bearer {token}", "Origin": "http://localhost:5173"}
    validator = _llmops_validator(settings.repo_root)

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        # Enable deepseek with a dummy key so auto-router picks it and triggers runtime fallback to mock.
        r_secret = client.put(
            "/api/v1/providers/deepseek/secret",
            headers=headers,
            json={"secret_value": "sk-test-deepseek-fallback"},
        )
        assert r_secret.status_code == 204

        with client.websocket_connect(
            f"/api/v1/ws?token={token}",
            headers={"Host": "127.0.0.1:18470", "Origin": "http://localhost:5173"},
        ) as ws:
            # 1) Category 4 (SQL/BI): remote deepseek fails HTTP 500 -> runtime fallback to mock
            r1 = client.post(
                "/api/v1/chat/completions",
                headers=headers,
                json={
                    "prompt": "Напиши SQL-запрос для ClickHouse и PostgreSQL и посчитай воронку конверсии из events.csv.",
                    "cost_preference": "balanced",
                },
            )
            assert r1.status_code == 202
            d1 = r1.json()
            ev1 = _drain_ws_until_terminal(ws, d1["message_id"])
            assert any(e.get("event_type") == "chat.completed" for e in ev1)

            # 2) Category 5 (Coding) on eco_first -> mock/mock-fast (local_free) + subsequent 1-click escalation
            r2 = client.post(
                "/api/v1/chat/completions",
                headers=headers,
                json={
                    "prompt": "Реализуй модуль rate limiter на Python для сервиса FastAPI и исправь баг в worker.py.",
                    "cost_preference": "eco_first",
                },
            )
            assert r2.status_code == 202
            d2 = r2.json()
            ev2 = _drain_ws_until_terminal(ws, d2["message_id"])
            assert any(e.get("event_type") == "chat.completed" for e in ev2)

            # 3) 1-click escalation from receipt d2 -> mock/mock-reasoning
            r_esc = client.post(
                "/api/v1/chat/escalate",
                headers=headers,
                json={
                    "receipt_id": d2["receipt"]["id"],
                    "target_model_id": "mock/mock-reasoning",
                },
            )
            assert r_esc.status_code == 202
            d_esc = r_esc.json()
            ev_esc = _drain_ws_until_terminal(ws, d_esc["message_id"])
            assert any(e.get("event_type") == "chat.completed" for e in ev_esc)

            # 4) Category 3 (Copywriting & Translation)
            r3 = client.post(
                "/api/v1/chat/completions",
                headers=headers,
                json={
                    "prompt": "Отредактируй текст пресс-релиза, выровняй tone of voice и сделай финальную корректуру.",
                    "cost_preference": "eco_first",
                },
            )
            assert r3.status_code == 202
            d3 = r3.json()
            ev3 = _drain_ws_until_terminal(ws, d3["message_id"])
            assert any(e.get("event_type") == "chat.completed" for e in ev3)

            # 5) Trigger CIRCUIT_OPENED via [mock:429] on explicit mock, then reset
            for _ in range(3):
                r_err = client.post(
                    "/api/v1/chat/completions",
                    headers=headers,
                    json={
                        "prompt": "[mock:429] trigger synthetic rate limit",
                        "explicit_provider_id": "mock",
                        "explicit_model_id": "mock/mock-fast",
                    },
                )
                if r_err.status_code != 202:
                    break
                ev_err = _drain_ws_until_terminal(ws, r_err.json()["message_id"])
                if any(
                    e.get("event_type") == "circuit.changed"
                    and e.get("payload", {}).get("state") == "OPEN"
                    for e in ev_err
                ):
                    break

        r_reset = client.post("/api/v1/providers/mock/circuit/reset", headers=headers)
        assert r_reset.status_code == 200

        r_analytics = client.get("/api/v1/analytics/llmops", headers=headers)
        assert r_analytics.status_code == 200
        analytics = r_analytics.json()
        validator.validate(analytics)

        assert analytics["total_requests"] >= 4
        assert analytics["total_prompt_tokens"] > 0
        assert analytics["total_completion_tokens"] > 0
        assert analytics["avg_latency_ms"] >= 0.0
        assert analytics["escalation_rate_pct"] > 0.0
        assert analytics["fallback_count"] >= 1
        assert analytics["fallback_rate_pct"] > 0.0
        assert analytics["circuit_trip_count"] >= 1
        assert analytics["estimated_savings_usd"] > 0.0
        assert analytics["estimated_savings_rub"] > 0.0

        provider_ids = {item["provider_id"]: item for item in analytics["by_provider"]}
        assert "mock" in provider_ids
        assert provider_ids["mock"]["requests"] >= 4

        by_cat = {item["category_id"]: item for item in analytics["by_category"]}
        assert 3 in by_cat
        assert 4 in by_cat
        assert 5 in by_cat
        assert by_cat[3]["category_slug"] == "copywriting_editing_translation"
        assert by_cat[3]["block_id"] == "I"
        assert by_cat[4]["category_slug"] == "data_analysis_bi_sql"
        assert by_cat[4]["block_id"] == "I"
        assert by_cat[5]["category_slug"] == "coding_autonomous_agents"
        assert by_cat[5]["block_id"] == "II"
        assert by_cat[5]["escalated_count"] >= 1

        today_utc = dt.datetime.now(tz=dt.UTC).strftime("%Y-%m-%d")
        days = {item["date"]: item for item in analytics["by_day"]}
        assert today_utc in days
        assert sum(item["requests"] for item in analytics["by_day"]) == analytics["total_requests"]
