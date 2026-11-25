# ruff: noqa: RUF001
"""50-prompt RU/EN Triage Engine benchmark covering all 25 canonical categories."""

from __future__ import annotations

import asyncio
import json
import time
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from app.core.config import load_settings
from app.core.models import ChatPromptRequest, TriageSource
from app.core.yaml_loader import load_routing_matrix_config
from app.router.triage_engine import TriageEngine

# Exactly 50 prompts: 2 distinct RU/EN realistic user queries per each canonical category 1..25.
_BENCHMARK_50: list[tuple[int, str]] = [
    # Block I — Text, Knowledge & Analytics (1..4)
    (
        1,
        "Сравни плюсы и минусы монолитной архитектуры и микросервисов для стартапа и обоснуй выбор.",
    ),
    (
        1,
        "Brainstorm pros and cons of remote-first policy and give a strategic analysis for leadership.",
    ),
    (
        2,
        "Проведи deep research и подготовь отчёт с источниками про твердотельные аккумуляторы, найди в интернете свежие данные.",
    ),
    (
        2,
        "Conduct a literature review and fact check recent peer-reviewed claims about solid-state battery density.",
    ),
    (
        3,
        "Отредактируй текст пресс-релиза, выровняй tone of voice и сделай финальную корректуру без потери смысла.",
    ),
    (
        3,
        "Translate to English this announcement and perform editorial copywriting with clean tone of voice.",
    ),
    (
        4,
        "Напиши SQL-запрос для ClickHouse и PostgreSQL, чтобы посчитать когортный анализ и воронку конверсии из events.csv.",
    ),
    (
        4,
        "Load sales_q3.xlsx into pandas and polars, run an A/B summary, and prepare metrics for Tableau.",
    ),
    # Block II — Dev, DevOps & Automation (5..8)
    (
        5,
        "Реализуй модуль rate limiter на Python для сервиса FastAPI и исправь баг с утечкой в worker.py.",
    ),
    (
        5,
        "Fix bug in the React TypeScript hook inside store.ts and refactor the async state handler.",
    ),
    (
        6,
        "Сделай быстрый MVP через вайб-кодинг: сверстай макет одностраничный лендинг с интерактивным прототипом калькулятора.",
    ),
    (
        6,
        "Build a vibe coding Tailwind mockup and interactive landing page demo app with animated cards.",
    ),
    (
        7,
        "Проведи код-ревью и аудит безопасности: проверь на OWASP уязвимость, SQL injection и XSS, настрой pytest и ruff.",
    ),
    (
        7,
        "Review this GitHub Actions CI/CD workflow, multi-stage Dockerfile, Kubernetes manifest, and Playwright e2e setup.",
    ),
    (
        8,
        "Спроектируй DAG и мультиагентный пайплайн для оркестрации: параллельные воркеры, cron-задача и автоматизация браузера через RPA.",
    ),
    (
        8,
        "Set up n8n workflow automation combining computer use desktop actions and scheduled DAG triggers.",
    ),
    # Block III — Graphics, Design, Video & 3D (9..14)
    (
        9,
        "Сгенерируй картинку в стиле киберпанк через ComfyUI с нодами FLUX и SDXL: обложку и логотип для подкаста.",
    ),
    (
        9,
        "Generate image prompts for Midjourney and Stable Diffusion text-to-image workflow with studio lighting.",
    ),
    (
        10,
        "Сделай апскейл портрета, улучши разрешение фото, удали фон на снимке, выполни инпейнтинг и ретушь фото.",
    ),
    (
        10,
        "Run virtual try-on garment swap, remove background cleanly, inpaint damaged edges, and upscale studio shots 4x.",
    ),
    (
        11,
        "Подготовь раскадровку для ролика и сгенерируй видео: пролёт камеры над ночным городом и анимация сцены в Kling и Sora.",
    ),
    (
        11,
        "Create a cinematic storyboard and Runway text-to-video generation prompts with smooth tracking shots.",
    ),
    (
        12,
        "Сделай монтаж видео и дубляж ролика: цифровой аватар в HeyGen, точный липсинк и субтитры к видео.",
    ),
    (
        12,
        "Produce a talking avatar walkthrough in HeyGen with natural lip sync and multilingual dubbing.",
    ),
    (
        13,
        "Создай 3D-модель кресла в Blender: сделай UV-развёртку, запеки PBR текстуры и экспортируй mesh в asset.glb для рендера интерьера.",
    ),
    (
        13,
        "Build a mesh with Tripo3D and Blender, generate normal map textures, and export prop.fbx for interior visualization.",
    ),
    (
        14,
        "Сделай презентацию и слайд-дек для инвесторов в Slidev, нарисуй C4-диаграмму в Mermaid и UI/UX вайрфрейм в Figma.",
    ),
    (
        14,
        "Design a startup pitch deck in Marp and Gamma, map the user flow, and draw a Mermaid diagram.",
    ),
    # Block IV — Voice, Speech & Music (15..17)
    (
        15,
        "Настрой локальный синтез речи TTS через F5-TTS и XTTS: создай клон голоса диктора и озвучь текст с низкой задержкой.",
    ),
    (
        15,
        "Configure realtime voice synthesis with ElevenLabs and Fish Audio voice clone APIs for narration.",
    ),
    (
        16,
        "Сочини музыку и саундтрек в стиле синтвейв через Suno, раздели на стемы в Demucs и выполни мастеринг аудио.",
    ),
    (
        16,
        "Separate vocals and instrument stems with Demucs, craft crisp SFX cues, and finalize stereo mastering.",
    ),
    (
        17,
        "Выполни транскрибацию записи через Whisper и GigaAM: распознай речь в текст, сделай диаризацию и саммари созвона.",
    ),
    (
        17,
        "Run ASR speech-to-text with Whisper, diarize speakers, and build a structured meeting summary with action items.",
    ),
    # Block V — Business, Productivity & Science (18..22)
    (
        18,
        "Разбери почту по методике GTD, составь вежливый ответ на письмо, чек-лист дня и план на неделю в ежедневник.",
    ),
    (
        18,
        "Organize my mailbox toward Inbox Zero using GTD priorities and draft concise replies for urgent threads.",
    ),
    (
        19,
        "Собери SEO семантическое ядро, пропиши UTP, контент-план для SMM в телеграм-канал и коммерческое предложение для лидогенерации.",
    ),
    (
        19,
        "Outline an SEO marketing funnel strategy, B2B UTP positioning, and outbound sales campaign KPIs.",
    ),
    (
        20,
        "Выступи как репетитор и объясни простыми словами тему, докажи теорему Стокса и реши интеграл и дифференциал.",
    ),
    (
        20,
        "Act as a STEM tutor: explain quantum mechanics intuitively and solve this differential equation step by step.",
    ),
    (
        21,
        "Проверь договор поставки и NDA по нормам налогового учёта, оцени НДФЛ и обнови финмодель P&L и бюджет компании.",
    ),
    (
        21,
        "Draft a mutual NDA agreement, align our P&L financial budget review, and define HR interview resume screening.",
    ),
    (
        22,
        "Составь программу тренировок на гипертрофию и фитнес, рассчитай КБЖУ, рацион питания и режим для качества сна.",
    ),
    (
        22,
        "Как психолог КПТ помоги снизить тревожность и профессиональное выгорание, используя дыхательную практику и улучшение качества сна.",
    ),
    # Block VI — Gamedev, CV & AI Infra (23..25)
    (
        23,
        "Продумай лор игры, квесты и диалоги NPC для инди-RPG на Godot, а также баланс боёвки и пиксельные спрайты.",
    ),
    (
        23,
        "Implement a branching NPC dialogue state machine in Unity and Unreal Engine gamedev prototype.",
    ),
    (
        24,
        "Настрой OCR-пайплайн: распознай текст со скана и распарси скан PDF счетов, затем добавь детекцию объектов на YOLO и OpenCV.",
    ),
    (
        24,
        "Build a ROS2 robotics computer vision node combining YOLO, OpenCV object detection, and LiDAR SLAM.",
    ),
    (
        25,
        "Оптимизируй локальный инференс: сравни vLLM и llama.cpp для GGUF квантизации на 16 ГБ VRAM, настрой QLoRA дообучение модели и LLMOps.",
    ),
    (
        25,
        "Tune LoRA fine-tuning hyperparameters and vLLM quantized GGUF serving with VRAM telemetry and circuit breaker thresholds in LLMOps.",
    ),
]


def _build_engine(
    tmp_path: Path,
    llm_caller: Any = None,
) -> tuple[TriageEngine, Any, Draft202012Validator]:
    settings = load_settings(argv=["--data-dir", str(tmp_path), "--mode", "dev"], environ={})
    matrix = load_routing_matrix_config(settings)
    schema = json.loads(
        (settings.repo_root / "schemas" / "triage-output.schema.json").read_text(encoding="utf-8")
    )
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    engine = TriageEngine(
        repo_root=settings.repo_root,
        matrix=matrix,
        llm_caller=llm_caller,
    )
    return engine, matrix, validator


@pytest.mark.asyncio
async def test_triage_50_benchmark_accuracy_schema_and_latency(tmp_path: Path) -> None:
    """All 50 canonical RU/EN prompts classify accurately, validate against JSON Schema, and run <50 ms."""
    assert len(_BENCHMARK_50) == 50
    counts = Counter(category_id for category_id, _ in _BENCHMARK_50)
    assert counts == {cat: 2 for cat in range(1, 26)}

    engine, matrix, validator = _build_engine(tmp_path)
    category_map = {c.category_id: c for c in matrix.categories}
    latencies_ms: list[float] = []
    mismatches: list[tuple[int, int, str, str]] = []

    for expected_cat, prompt in _BENCHMARK_50:
        req = ChatPromptRequest(prompt=prompt)
        started = time.perf_counter()
        assessment = await engine.classify(request=req)
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        latencies_ms.append(elapsed_ms)

        payload = assessment.triage.model_dump(mode="json")
        errors = sorted(validator.iter_errors(payload), key=lambda err: list(err.path))
        assert not errors, f"Schema error for prompt={prompt!r}: {[e.message for e in errors]}"
        assert assessment.triage_source == TriageSource.HEURISTIC_FALLBACK
        assert assessment.triage_latency_ms >= 0

        expected_rule = category_map[expected_cat]
        if assessment.triage.category_id != expected_cat:
            mismatches.append(
                (expected_cat, assessment.triage.category_id, assessment.triage.category_slug, prompt)
            )
        assert assessment.rule.category_id == assessment.triage.category_id
        assert assessment.rule.block_id == assessment.triage.block_id
        if assessment.triage.category_id == expected_cat:
            assert assessment.triage.category_slug == expected_rule.category_slug
            assert assessment.triage.block_id == expected_rule.block_id

    assert not mismatches, f"Mismatched classifications: {mismatches}"
    assert max(latencies_ms) < 50.0, f"Max heuristic latency too high: {max(latencies_ms):.2f} ms"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mode", "raw_response"),
    [
        ("timeout", ""),
        ("malformed_json", "not a json object at all {{{"),
        ("schema_violation", json.dumps({"category_id": 99, "unexpected": True})),
    ],
)
async def test_triage_llm_failures_gracefully_fallback_to_valid_heuristic(
    tmp_path: Path,
    mode: str,
    raw_response: str,
) -> None:
    """LLM timeouts, malformed JSON, and schema violations must fall back to heuristic cleanly."""

    async def failing_llm_caller(model_ref: str, system_prompt: str, user_prompt: str) -> str:
        _ = (model_ref, system_prompt, user_prompt)
        if mode == "timeout":
            await asyncio.sleep(0.25)
        return raw_response

    engine, _matrix, validator = _build_engine(tmp_path, llm_caller=failing_llm_caller)
    req = ChatPromptRequest(
        prompt="Напиши SQL-запрос для ClickHouse и PostgreSQL и посчитай когортный анализ."
    )
    assessment = await engine.classify(
        request=req,
        triage_model_ref="mock/mock-fast",
        timeout_ms=25,
    )

    assert assessment.triage_source == TriageSource.HEURISTIC_FALLBACK
    assert assessment.triage_latency_ms >= 0
    assert assessment.triage.category_id == 4
    validator.validate(assessment.triage.model_dump(mode="json"))
