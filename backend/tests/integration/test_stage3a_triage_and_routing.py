# ruff: noqa: RUF001
"""Stage 3A tests: 25-cat Triage Engine (LLM + fallback), context-window gate, runtime fallback, and mock formatting."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker

from app.core.config import load_settings
from app.core.models import (
    BlockId,
    ChatPromptRequest,
    CostPreference,
    ExecutionMode,
    SkillHeader,
    TriageSource,
)
from app.core.yaml_loader import load_routing_matrix_config
from app.main import create_app
from app.router.triage_engine import TriageEngine, heuristic_classify_prompt_full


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


def _triage_validator() -> Draft202012Validator:
    repo_root = Path(__file__).resolve().parents[3]
    schema = json.loads((repo_root / "schemas" / "triage-output.schema.json").read_text(encoding="utf-8"))
    return Draft202012Validator(schema, format_checker=FormatChecker())


_CATEGORY_SAMPLES: list[tuple[int, str]] = [
    (1, "Сравни плюсы и минусы монолитной и микросервисной архитектуры и обоснуй вывод"),
    (2, "Сделай deep research и найди в интернете актуальные источники по RAG за 2026 год"),
    (3, "Переведи статью на русский язык и отредактируй стилистику текста"),
    (4, "Напиши SQL запрос в PostgreSQL для когортного анализа и выгрузки CSV в pandas"),
    (5, "Реализуй новый модуль Python FastAPI и исправь баг в эндпоинте auth.py"),
    (6, "Сделай быстрый интерактивный прототип и лендинг в стиле vibe coding на Tailwind"),
    (7, "Проведи code review этого PR, напиши pytest автотесты и настрой CI/CD в GitHub Actions"),
    (8, "Построй мультиагентную оркестрацию DAG и RPA автоматизацию браузера через n8n"),
    (9, "Сгенерируй картинку логотипа в Flux ComfyUI по текстовому описанию"),
    (10, "Сделай апскейл фотографии, удали фон и поправь цветокоррекцию через inpainting"),
    (11, "Сгенерируй видеоролик с пролётом камеры и раскадровкой в Kling storyboard"),
    (12, "Выполни дубляж и липсинк цифрового аватара в HeyGen с переводом видео"),
    (13, "Создай 3D модель персонажа в Blender с PBR текстурами и экспортом в .glb"),
    (14, "Подготовь презентацию слайдов для pitch deck в Marp и нарисуй Mermaid блок-схему"),
    (15, "Сделай клонирование голоса в F5-TTS и озвучь текст с интонациями"),
    (16, "Сочини музыкальный трек саундтрек в Suno и раздели готовую песню на стемы в Demucs"),
    (17, "Сделай транскрибацию аудио записи через Whisper ASR и составь саммари созвона"),
    (18, "Разбери входящую почту по GTD и составь чек-лист дня и план на неделю"),
    (19, "Собери SEO семантическое ядро, контент-план для SMM и коммерческое предложение"),
    (20, "Репетитор: докажи теорему, реши дифференциальное уравнение и объясни интеграл"),
    (21, "Проверь договор NDA с точки зрения трудового кодекса, налогов НДФЛ и HR оферты"),
    (22, "Составь программу тренировок на гипертрофию, посчитай КБЖУ рациона и сон"),
    (23, "Продумай диалоги NPC, лор мира и квесты для RPG игры на Unreal Engine / Godot"),
    (24, "Сделай OCR распознавание текста со скана PDF и настрой YOLO детекцию объектов в ROS2"),
    (25, "Настрой vLLM и квантизацию GGUF моделей, оцени VRAM и QLoRA fine-tuning в LLMOps"),
]


def test_offline_classifier_covers_all_25_categories_and_skill_triggers(tmp_path: Path) -> None:
    settings = load_settings(argv=["--data-dir", str(tmp_path)], environ={})
    matrix = load_routing_matrix_config(settings)
    validator = _triage_validator()

    seen_categories: set[int] = set()
    for expected_cat, prompt in _CATEGORY_SAMPLES:
        triage, rule = heuristic_classify_prompt_full(prompt=prompt, matrix=matrix)
        validator.validate(triage.model_dump(mode="json"))
        assert triage.category_id == expected_cat, (
            f"Prompt {prompt!r} classified as #{triage.category_id} ({triage.category_slug}), expected #{expected_cat}"
        )
        assert rule.category_id == expected_cat
        seen_categories.add(triage.category_id)

    assert seen_categories == set(range(1, 26))

    # Skill triggers & Category 5 complexity rules
    skill_hdr = SkillHeader(
        id="sec-audit",
        name="sec-audit",
        description="AppSec audit",
        version="1.0.0",
        file_path="skills/sec-audit/SKILL.md",
        categories=[7],
        triggers=["секретный аудит"],
        is_meta_skill=False,
        composed_skills=[],
        enabled=True,
    )
    high_complex_prompt = (
        "Выполни полный цикл рефакторинга архитектуры распределённого Python сервиса с нуля, "
        "миграцию базы данных, параллельные worktree и секретный аудит модулей. "
        + ("Детали реализации. " * 25)
    )
    triage_c, _ = heuristic_classify_prompt_full(
        prompt=high_complex_prompt,
        matrix=matrix,
        mentioned_files=["backend/a.py", "backend/b.py"],
        skill_headers=[skill_hdr],
    )
    validator.validate(triage_c.model_dump(mode="json"))
    assert triage_c.category_id == 5
    assert triage_c.complexity >= 4
    assert triage_c.execution_mode == ExecutionMode.MULTI_AGENT_ORCHESTRATOR
    assert "sec-audit" in triage_c.skills


@pytest.mark.asyncio
async def test_triage_engine_llm_mode_timeout_and_malformed_json_fallback(tmp_path: Path) -> None:
    settings = load_settings(argv=["--data-dir", str(tmp_path)], environ={})
    matrix = load_routing_matrix_config(settings)
    req = ChatPromptRequest(prompt="Напиши SQL запрос для выгрузки CSV метрик")

    # 1. Valid LLM JSON output -> TriageSource.LLM_TRIAGE
    async def good_llm(_ref: str, _prompt: str, _timeout_ms: int) -> str:
        return json.dumps(
            {
                "block_id": BlockId.I.value,
                "category_id": 4,
                "category_slug": "data_analysis_bi_sql",
                "complexity": 2,
                "needs_web_search": False,
                "skills": [],
                "obsidian_queries": [],
                "execution_mode": "direct_chat",
                "recommended_pipeline_id": None,
                "confidence": 0.94,
                "reasoning_brief": "LLM classified SQL analytics query accurately.",
            }
        )

    engine_ok = TriageEngine(repo_root=settings.repo_root, matrix=matrix, llm_caller=good_llm)
    res_ok = await engine_ok.classify(request=req, triage_model_ref="ollama_local/qwen2.5:7b-instruct")
    assert res_ok.triage_source == TriageSource.LLM_TRIAGE
    assert res_ok.triage.category_id == 4

    # 2. Timeout -> fast fallback to HEURISTIC_FALLBACK
    async def slow_llm(_ref: str, _prompt: str, _timeout_ms: int) -> str:
        await asyncio.sleep(0.5)
        return "{}"

    engine_slow = TriageEngine(repo_root=settings.repo_root, matrix=matrix, llm_caller=slow_llm)
    res_slow = await engine_slow.classify(
        request=req,
        triage_model_ref="ollama_local/qwen2.5:7b-instruct",
        timeout_ms=60,
    )
    assert res_slow.triage_source == TriageSource.HEURISTIC_FALLBACK
    assert res_slow.triage.category_id == 4

    # 3. Malformed / invalid schema JSON -> retry fails cleanly -> HEURISTIC_FALLBACK
    async def bad_llm(_ref: str, _prompt: str, _timeout_ms: int) -> str:
        return "```json\n{not valid json at all\n```"

    engine_bad = TriageEngine(repo_root=settings.repo_root, matrix=matrix, llm_caller=bad_llm)
    res_bad = await engine_bad.classify(request=req, triage_model_ref="ollama_local/qwen2.5:7b-instruct")
    assert res_bad.triage_source == TriageSource.HEURISTIC_FALLBACK
    assert res_bad.triage.category_id == 4


def test_rule_engine_triage_preview_context_window_cost_pref_and_runtime_fallback(
    tmp_path: Path,
) -> None:
    settings = load_settings(
        argv=["--data-dir", str(tmp_path), "--mode", "dev", "--enable-mock"],
        environ={},
    )
    keyring = InMemoryKeyring()
    # Configure deepseek secret while transport forces HTTP 500 -> triggers runtime fallback to mock/mock-fast
    keyring.set_password("OmniAIHub", "provider:deepseek", "sk-deepseek-fake-runtime-fallback-test")

    def failing_transport_factory(*, proxy_url: str | None) -> httpx.MockTransport:
        del proxy_url

        def handler(request: httpx.Request) -> httpx.Response:
            url_str = str(request.url)
            if "deepseek" in url_str:
                return httpx.Response(500, json={"error": {"message": "Upstream overloaded"}})
            if "ipinfo.io" in url_str:
                return httpx.Response(200, json={"ip": "127.0.0.1", "country": "RU"})
            raise httpx.ConnectError("Local runtime offline in test")

        return httpx.MockTransport(handler)

    app = create_app(
        settings=settings,
        keyring_backend=keyring,
        proxy_transport_factory=failing_transport_factory,
    )
    headers = {"Authorization": f"Bearer {settings.boot_session_token}", "Origin": "http://localhost:5173"}
    ws_validator = _ws_validator()
    triage_validator = _triage_validator()

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        # 1. Preview Triage endpoint returns enriched contract fields & valid TriageOutput
        r_prev = client.post(
            "/api/v1/chat/triage",
            headers=headers,
            json={
                "prompt": "Сделай презентацию в Marp и схему архитектуры в Mermaid",
                "cost_preference": "quality_first",
            },
        )
        assert r_prev.status_code == 200
        prev = r_prev.json()
        triage_validator.validate(prev["triage"])
        assert prev["triage"]["category_id"] == 14
        assert prev["triage_source"] == "heuristic_fallback"
        assert prev["receipt_preview"]["model_id"] == "mock/mock-reasoning"
        assert "direct_api" in prev["required_contours"]

        # 2. Context window gate skips 64k deepseek & 128k mock-fast on ~175k token prompt -> selects 256k mock-reasoning
        giant_prompt = "Напиши код Python FastAPI " + ("tokenword " * 70000)
        r_giant = client.post(
            "/api/v1/chat/triage",
            headers=headers,
            json={"prompt": giant_prompt, "cost_preference": "balanced"},
        )
        assert r_giant.status_code == 200
        giant_receipt = r_giant.json()["receipt_preview"]
        assert giant_receipt["model_id"] == "mock/mock-reasoning"

        # 135k-word SQL prompt triggers context-window skip directly on deepseek (64k/128k) & mock-fast (128k)
        giant_sql = "Напиши SQL PostgreSQL " + ("selectcol " * 70000)
        r_giant_sql = client.post(
            "/api/v1/chat/triage",
            headers=headers,
            json={"prompt": giant_sql, "cost_preference": "balanced"},
        )
        assert r_giant_sql.status_code == 200
        assert r_giant_sql.json()["receipt_preview"]["model_id"] == "mock/mock-reasoning"
        assert "context window" in r_giant_sql.json()["receipt_preview"]["decision_reason"]

        # 3. Runtime automatic fallback before first token (Auto selects deepseek/deepseek-v3 -> 500 -> mock/mock-fast)
        with client.websocket_connect(
            f"/api/v1/ws?token={settings.boot_session_token}",
            headers={"Host": "127.0.0.1:18470", "Origin": "http://localhost:5173"},
        ) as ws:
            r_chat = client.post(
                "/api/v1/chat/completions",
                headers=headers,
                json={
                    "prompt": "Реализуй функцию валидации на Python",
                    "cost_preference": "balanced",
                },
            )
            assert r_chat.status_code == 202
            accepted = r_chat.json()
            conv_id = accepted["conversation_id"]
            msg_id = accepted["message_id"]
            assert accepted["receipt"]["provider_id"] == "deepseek"

            receipts_seen: list[dict[str, Any]] = []
            deltas: list[str] = []
            while True:
                ev = ws.receive_json()
                ws_validator.validate(ev)
                if ev["event_type"] == "chat.receipt" and ev["payload"]["message_id"] == msg_id:
                    receipts_seen.append(ev["payload"])
                elif ev["event_type"] == "chat.delta" and ev["payload"]["message_id"] == msg_id:
                    deltas.append(ev["payload"]["delta_text"])
                elif ev["event_type"] == "chat.completed" and ev["payload"]["message_id"] == msg_id:
                    assert ev["payload"]["finish_reason"] == "stop"
                    break

            assert len(receipts_seen) == 2
            assert receipts_seen[0]["provider_id"] == "deepseek"
            assert receipts_seen[1]["provider_id"] == "mock"
            assert receipts_seen[1]["fallback_used"] is True
            assert "deepseek" in str(receipts_seen[1]["fallback_reason"])

            reply_text = "".join(deltas)
            assert "| Параметр | Значение |\n| :--- | :--- |\n" in reply_text
            assert "\n\n| Параметр | Значение |\n" in reply_text

            # Reloaded conversation preserves updated fallback receipt
            r_conv = client.get(f"/api/v1/conversations/{conv_id}", headers=headers)
            assert r_conv.status_code == 200
            persisted_receipt = r_conv.json()["messages"][1]["receipt"]
            assert persisted_receipt["provider_id"] == "mock"
            assert persisted_receipt["fallback_used"] is True

        # Verify audit_logs logged ROUTE_FALLBACK cleanly
        r_audit = client.get("/api/v1/audit", headers=headers, params={"limit": 50})
        assert r_audit.status_code == 200
        assert any(entry["event_type"] == "ROUTE_FALLBACK" for entry in r_audit.json())

        # Local-only rejects mock when Ollama is offline
        r_local = client.post(
            "/api/v1/chat/triage",
            headers=headers,
            json={"prompt": "Привет", "cost_preference": CostPreference.LOCAL_ONLY.value},
        )
        assert r_local.status_code == 503
        assert r_local.json()["error_code"] == "ROUTE_EXHAUSTED"
