# ruff: noqa: RUF001
"""Stage 2 integration tests: indestructible token ledger, 5h/7d/30d sliding quotas, and complexity/429 waterfall."""

from __future__ import annotations

import datetime as dt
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
    """In-memory Keyring double isolating tests from Windows Credential Manager."""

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


def _drain_ws_until_terminal(ws: Any, message_id: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for _ in range(250):
        evt = ws.receive_json()
        events.append(evt)
        if (
            evt.get("event_type") == "chat.completed"
            and evt.get("payload", {}).get("message_id") == message_id
        ):
            return events
    raise AssertionError(f"Timed out waiting for chat.completed for message_id={message_id}")


def test_indestructible_tokens_survive_conversation_deletion(tmp_path: Path) -> None:
    """Deleting a conversation must keep all token records with is_deleted=true and title/project snapshots."""
    settings = load_settings(
        argv=["--data-dir", str(tmp_path), "--mode", "dev", "--enable-mock"],
        environ={},
    )
    app = create_app(settings=settings, keyring_backend=InMemoryKeyring())
    token = settings.boot_session_token
    headers = {"Authorization": f"Bearer {token}", "Origin": "http://localhost:5173"}
    tokens_validator = _schema_validator(settings.repo_root, "TokensSummaryResponse")

    proj_dir = tmp_path / "proj_alpha"
    proj_dir.mkdir(parents=True, exist_ok=True)

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        r_proj = client.post(
            "/api/v1/projects",
            headers=headers,
            json={
                "name": "Alpha Stage2 Project",
                "root_path": str(proj_dir),
                "default_branch": "main",
            },
        )
        assert r_proj.status_code == 201
        project_id = r_proj.json()["id"]

        r_conv = client.post(
            "/api/v1/conversations",
            headers=headers,
            json={"title": "Временный чат для удаления", "project_id": project_id},
        )
        assert r_conv.status_code == 201
        conv_id = r_conv.json()["id"]

        with client.websocket_connect(
            f"/api/v1/ws?token={token}",
            headers={"Host": "127.0.0.1:18470", "Origin": "http://localhost:5173"},
        ) as ws:
            r_chat = client.post(
                "/api/v1/chat/completions",
                headers=headers,
                json={
                    "conversation_id": conv_id,
                    "project_id": project_id,
                    "prompt": "Объясни разницу между list и tuple на Python",
                    "cost_preference": "balanced",
                },
            )
            assert r_chat.status_code == 202
            msg_id = r_chat.json()["message_id"]
            evts = _drain_ws_until_terminal(ws, msg_id)
            assert any(e.get("event_type") == "chat.completed" for e in evts)

        r_before = client.get("/api/v1/analytics/tokens/summary", headers=headers)
        assert r_before.status_code == 200
        before = r_before.json()
        tokens_validator.validate(before)
        assert before["lifetime_requests"] == 1
        assert before["lifetime_total_tokens"] > 0
        assert before["deleted_conversations_count"] == 0

        # Rename conversation right before deletion to verify latest title snapshot is captured
        r_rename = client.patch(
            f"/api/v1/conversations/{conv_id}",
            headers=headers,
            json={"title": "Удалённый секретный диалог"},
        )
        assert r_rename.status_code == 200

        r_del = client.delete(f"/api/v1/conversations/{conv_id}", headers=headers)
        assert r_del.status_code == 204

        convs_after = client.get("/api/v1/conversations", headers=headers).json()
        assert all(c["id"] != conv_id for c in convs_after)

        r_after = client.get("/api/v1/analytics/tokens/summary", headers=headers)
        assert r_after.status_code == 200
        after = r_after.json()
        tokens_validator.validate(after)

        assert after["lifetime_requests"] == 1
        assert after["lifetime_total_tokens"] == before["lifetime_total_tokens"]
        assert after["deleted_conversations_count"] == 1
        assert after["deleted_conversations_tokens"] == before["lifetime_total_tokens"]

        chat_rows = {c["conversation_id"]: c for c in after["by_conversation"]}
        assert conv_id in chat_rows
        assert chat_rows[conv_id]["is_deleted"] is True
        assert chat_rows[conv_id]["title"] == "Удалённый секретный диалог"
        assert chat_rows[conv_id]["project_name"] == "Alpha Stage2 Project"
        assert chat_rows[conv_id]["total_tokens"] == before["lifetime_total_tokens"]

        proj_rows = {p["project_id"]: p for p in after["by_project"]}
        assert project_id in proj_rows
        assert proj_rows[project_id]["total_tokens"] == before["lifetime_total_tokens"]


def test_sliding_window_quotas_5h_7d_30d_and_exhaustion(tmp_path: Path) -> None:
    """Sliding windows must aggregate exact 5h / 7d / 30d slices, compute reset ETA, and enforce caps."""
    settings = load_settings(
        argv=["--data-dir", str(tmp_path), "--mode", "dev", "--enable-mock"],
        environ={},
    )
    app = create_app(settings=settings, keyring_backend=InMemoryKeyring())
    token = settings.boot_session_token
    headers = {"Authorization": f"Bearer {token}", "Origin": "http://localhost:5173"}
    quotas_validator = _schema_validator(settings.repo_root, "QuotasAnalyticsResponse")

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        r_set = client.put(
            "/api/v1/providers/mock/limits",
            headers=headers,
            json={
                "limit_5h_tokens": 500,
                "limit_7d_tokens": 2000,
                "limit_30d_tokens": 5000,
                "rpm_limit": 10,
                "rpd_requests": 50,
            },
        )
        assert r_set.status_code == 200
        assert r_set.json()["limit_5h_tokens"] == 500

        now_dt = dt.datetime.now(tz=dt.UTC)

        def _iso(delta: dt.timedelta) -> str:
            return (now_dt - delta).isoformat(timespec="milliseconds").replace("+00:00", "Z")

        # Seed usage_ledger rows at 30m, 2d, 12d, and 40d ago for provider 'mock'
        conn = sqlite3.connect(str(settings.effective_db_path))
        try:
            samples = [
                ("u_30m", 300, _iso(dt.timedelta(minutes=30))),
                ("u_2d", 600, _iso(dt.timedelta(days=2))),
                ("u_12d", 1500, _iso(dt.timedelta(days=12))),
                ("u_40d", 9000, _iso(dt.timedelta(days=40))),
            ]
            for row_id, total_tok, ts in samples:
                p_tok = total_tok // 2
                c_tok = total_tok - p_tok
                conn.execute(
                    """
                    INSERT INTO usage_ledger (
                        id, provider_id, model_id, receipt_id, conversation_id,
                        conversation_title_snapshot, project_id, project_name_snapshot,
                        category_id, quota_mode, prompt_tokens, completion_tokens,
                        reasoning_tokens, total_tokens, media_units,
                        original_currency, original_cost, fx_usd_rub, cost_usd, cost_rub,
                        latency_ms, escalated, created_at
                    ) VALUES (?, 'mock', 'mock/mock-fast', NULL, NULL, '', NULL, '', 1, 'exact_api',
                              ?, ?, 0, ?, 0.0, 'USD', 0.0, 98.5, 0.0, 0.0, 100, 0, ?);
                    """,
                    (row_id, p_tok, c_tok, total_tok, ts),
                )
            conn.commit()
        finally:
            conn.close()

        r_q = client.get("/api/v1/analytics/quotas", headers=headers)
        assert r_q.status_code == 200
        quotas = r_q.json()
        quotas_validator.validate(quotas)

        mock_q = next(p for p in quotas["providers"] if p["provider_id"] == "mock")
        win = {w["window_key"]: w for w in mock_q["windows"]}

        assert win["5h"]["used"] == 300
        assert win["5h"]["remaining"] == 200
        assert win["5h"]["pct_remaining"] == 40.0
        assert win["5h"]["exhausted"] is False
        assert win["5h"]["seconds_until_reset"] is not None
        assert 4 * 3600 <= win["5h"]["seconds_until_reset"] <= 5 * 3600

        assert win["7d"]["used"] == 900  # 300 + 600
        assert win["7d"]["remaining"] == 1100
        assert win["7d"]["pct_remaining"] == 55.0

        assert win["30d"]["used"] == 2400  # 300 + 600 + 1500 (40d excluded)
        assert win["30d"]["remaining"] == 2600
        assert win["30d"]["pct_remaining"] == 52.0

        # Push 5h window over limit (300 + 250 = 550 >= 500) and verify exhaustion gate
        conn = sqlite3.connect(str(settings.effective_db_path))
        try:
            conn.execute(
                """
                INSERT INTO usage_ledger (
                    id, provider_id, model_id, receipt_id, conversation_id,
                    conversation_title_snapshot, project_id, project_name_snapshot,
                    category_id, quota_mode, prompt_tokens, completion_tokens,
                    reasoning_tokens, total_tokens, media_units,
                    original_currency, original_cost, fx_usd_rub, cost_usd, cost_rub,
                    latency_ms, escalated, created_at
                ) VALUES ('u_now', 'mock', 'mock/mock-fast', NULL, NULL, '', NULL, '', 1, 'exact_api',
                          100, 150, 0, 250, 0.0, 'USD', 0.0, 98.5, 0.0, 0.0, 100, 0, ?);
                """,
                (_iso(dt.timedelta(seconds=10)),),
            )
            conn.commit()
        finally:
            conn.close()

        r_q2 = client.get("/api/v1/analytics/quotas", headers=headers)
        assert r_q2.status_code == 200
        mock_q2 = next(p for p in r_q2.json()["providers"] if p["provider_id"] == "mock")
        win2 = {w["window_key"]: w for w in mock_q2["windows"]}
        assert win2["5h"]["used"] == 550
        assert win2["5h"]["remaining"] == 0
        assert win2["5h"]["exhausted"] is True
        assert mock_q2["any_exhausted"] is True


def test_complexity_tier_routing_and_429_waterfall_failover(tmp_path: Path) -> None:
    """Complexity 1-2 picks Free tier, 4-5 picks Flagship, and 429 cascades OpenRouter Free -> DeepSeek."""
    settings = load_settings(
        argv=["--data-dir", str(tmp_path), "--mode", "dev"],
        environ={},
    )
    keyring = InMemoryKeyring()
    keyring.set_password("OmniAIHub", "provider:openrouter", "sk-or-test-free-pool")
    keyring.set_password("OmniAIHub", "provider:deepseek", "sk-ds-test-backup")
    keyring.set_password("OmniAIHub", "provider:openai", "sk-oa-test-flagship")

    def sse_ok(text: str) -> bytes:
        chunks = [
            {"choices": [{"delta": {"content": text}}]},
            {
                "choices": [{"delta": {}}],
                "usage": {"prompt_tokens": 40, "completion_tokens": 25},
            },
        ]
        lines = [f"data: {json.dumps(c, ensure_ascii=False)}\n\n" for c in chunks]
        lines.append("data: [DONE]\n\n")
        return "".join(lines).encode("utf-8")

    def waterfall_transport_factory(*, proxy_url: str | None) -> httpx.MockTransport:
        del proxy_url

        def handler(request: httpx.Request) -> httpx.Response:
            url_str = str(request.url)
            if "openrouter" in url_str:
                return httpx.Response(
                    429,
                    headers={"Retry-After": "90"},
                    json={"error": {"message": "OpenRouter upstream rate limit exceeded"}},
                )
            if "deepseek" in url_str:
                return httpx.Response(
                    200,
                    headers={"content-type": "text/event-stream"},
                    content=sse_ok("Ответ от резервного DeepSeek."),
                )
            if "openai.com" in url_str:
                return httpx.Response(
                    200,
                    headers={"content-type": "text/event-stream"},
                    content=sse_ok("Ответ от Flagship OpenAI."),
                )
            raise httpx.ConnectError("Local runtime offline in test")

        return httpx.MockTransport(handler)

    app = create_app(
        settings=settings,
        keyring_backend=keyring,
        proxy_transport_factory=waterfall_transport_factory,
    )
    token = settings.boot_session_token
    headers = {"Authorization": f"Bearer {token}", "Origin": "http://localhost:5173"}

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        # 1) Low complexity (1-2) -> automatically selects Free tier (:free OpenRouter)
        r_simple = client.post(
            "/api/v1/chat/triage",
            headers=headers,
            json={
                "prompt": "Привет! Объясни кратко, что такое SQL индекс.",
                "cost_preference": "balanced",
            },
        )
        assert r_simple.status_code == 200
        prev_simple = r_simple.json()
        assert prev_simple["triage"]["complexity"] <= 2
        assert prev_simple["receipt_preview"]["cost_tier"] == "local_free"
        assert prev_simple["receipt_preview"]["provider_id"] == "openrouter"
        assert ":free" in prev_simple["receipt_preview"]["model_id"]

        # 2) High complexity (4-5) -> automatically selects Flagship tier (flagship_api)
        r_hard = client.post(
            "/api/v1/chat/triage",
            headers=headers,
            json={
                "prompt": (
                    "Спроектируй архитектуру микросервисов с нуля и миграцию БД для production highload, "
                    "учитывая concurrency, race condition и sharding.\n"
                    "Шаг 1: выдели границы сервисов.\n"
                    "Шаг 2: опиши паттерны отказоустойчивости.\n"
                    "```python\nasync def process_event():\n    pass\n```"
                ),
                "cost_preference": "balanced",
            },
        )
        assert r_hard.status_code == 200
        prev_hard = r_hard.json()
        assert prev_hard["triage"]["complexity"] >= 4
        assert prev_hard["receipt_preview"]["cost_tier"] == "flagship_api"

        # 3) Live 429 Waterfall Failover: OpenRouter Free returns 429 -> CB opens -> seamless switch to DeepSeek
        with client.websocket_connect(
            f"/api/v1/ws?token={token}",
            headers={"Host": "127.0.0.1:18470", "Origin": "http://localhost:5173"},
        ) as ws:
            r_chat = client.post(
                "/api/v1/chat/completions",
                headers=headers,
                json={
                    "prompt": "Напиши простой SQL запрос SELECT пользователей.",
                    "cost_preference": "balanced",
                },
            )
            assert r_chat.status_code == 202
            accepted = r_chat.json()
            assert accepted["receipt"]["provider_id"] == "openrouter"
            msg_id = accepted["message_id"]

            events = _drain_ws_until_terminal(ws, msg_id)
            receipts = [
                e["payload"]
                for e in events
                if e.get("event_type") == "chat.receipt" and e.get("payload", {}).get("message_id") == msg_id
            ]
            assert len(receipts) == 2
            assert receipts[0]["provider_id"] == "openrouter"
            assert receipts[1]["provider_id"] == "deepseek"
            assert receipts[1]["fallback_used"] is True
            assert "429" in str(receipts[1]["fallback_reason"])

            deltas = "".join(
                e["payload"]["delta_text"]
                for e in events
                if e.get("event_type") == "chat.delta" and e.get("payload", {}).get("message_id") == msg_id
            )
            assert "Ответ от резервного DeepSeek." in deltas

        # OpenRouter must now be in Circuit OPEN cooldown, and audit log must record ROUTE_FALLBACK
        provs = {p["id"]: p for p in client.get("/api/v1/providers", headers=headers).json()}
        assert provs["openrouter"]["circuit_state"] == "OPEN"
        assert provs["openrouter"]["cooldown_until"] is not None

        audit = client.get("/api/v1/audit", headers=headers).json()
        fallback_events = [a for a in audit if a["event_type"] == "ROUTE_FALLBACK"]
        assert len(fallback_events) >= 1
        assert fallback_events[0]["payload"]["from_provider"] == "openrouter"
        assert fallback_events[0]["payload"]["to_provider"] == "deepseek"

        # 4) Local 5h sliding quota exhaustion on DeepSeek forces automatic switchover to next healthy provider
        r_limit = client.put(
            "/api/v1/providers/deepseek/limits",
            headers=headers,
            json={
                "limit_5h_tokens": 50,
                "limit_7d_tokens": 5000,
                "limit_30d_tokens": 10000,
                "rpm_limit": 0,
                "rpd_requests": 0,
            },
        )
        assert r_limit.status_code == 200

        # DeepSeek already logged >50 tokens from request #3, so next simple balanced triage skips BOTH
        # openrouter (OPEN circuit) and deepseek (exhausted 5h sliding quota) and switches to openai fallback.
        r_post_quota = client.post(
            "/api/v1/chat/triage",
            headers=headers,
            json={
                "prompt": "Скажи привет и проверь резервный маршрут.",
                "cost_preference": "balanced",
            },
        )
        assert r_post_quota.status_code == 200
        receipt_pq = r_post_quota.json()["receipt_preview"]
        assert receipt_pq["provider_id"] == "openai"
        assert "Sliding quota" in receipt_pq["decision_reason"]


def test_legacy_usage_ledger_migrates_safely_on_initialize(tmp_path: Path) -> None:
    """Existing Stage 0-1 usage_ledger without snapshot columns must migrate without transaction PRAGMA errors."""
    import asyncio

    from app.core.database import DatabaseManager

    settings = load_settings(argv=["--data-dir", str(tmp_path), "--mode", "dev"], environ={})
    settings.ensure_directories()

    # Pre-create a minimal legacy usage_ledger table lacking Stage 2 snapshot columns
    conn = sqlite3.connect(str(settings.effective_db_path))
    try:
        conn.executescript(
            """
            CREATE TABLE usage_ledger (
                id TEXT PRIMARY KEY,
                provider_id TEXT NOT NULL,
                model_id TEXT NOT NULL,
                receipt_id TEXT,
                orchestrator_run_id TEXT,
                pipeline_run_id TEXT,
                category_id INTEGER NOT NULL,
                quota_mode TEXT NOT NULL,
                prompt_tokens INTEGER NOT NULL DEFAULT 0,
                completion_tokens INTEGER NOT NULL DEFAULT 0,
                reasoning_tokens INTEGER NOT NULL DEFAULT 0,
                media_units REAL NOT NULL DEFAULT 0.0,
                original_currency TEXT NOT NULL,
                original_cost REAL NOT NULL DEFAULT 0.0,
                fx_usd_rub REAL NOT NULL DEFAULT 100.0,
                cost_usd REAL NOT NULL DEFAULT 0.0,
                cost_rub REAL NOT NULL DEFAULT 0.0,
                latency_ms INTEGER NOT NULL DEFAULT 0,
                escalated INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            """
        )
        conn.commit()
    finally:
        conn.close()

    db = DatabaseManager(settings.effective_db_path, settings.repo_root / "schemas" / "database.sql")
    asyncio.run(db.initialize())

    check = sqlite3.connect(str(settings.effective_db_path))
    try:
        cols = {row[1] for row in check.execute("PRAGMA table_info(usage_ledger);").fetchall()}
        assert {
            "conversation_id",
            "conversation_title_snapshot",
            "project_id",
            "project_name_snapshot",
            "total_tokens",
        }.issubset(cols)
    finally:
        check.close()
