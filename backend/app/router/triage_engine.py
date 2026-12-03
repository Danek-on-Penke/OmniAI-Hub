# ruff: noqa: RUF001
"""Two-mode 25-category Triage Engine (fast LLM JSON triage + deterministic RU/EN offline classifier)."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from app.core.models import (
    CategoryRoutingRule,
    ChatPromptRequest,
    CostPreference,
    ExecutionMode,
    Project,
    RoutingMatrixConfig,
    SkillHeader,
    TriageOutput,
    TriageSource,
)
from app.memory.context_builder import extract_inline_mentions

logger = logging.getLogger("omniai.router.triage")

LlmTriageCallable = Callable[[str, str, int], Awaitable[str]]

_SKILL_SLUG_CLEAN_RE = re.compile(r"[^a-z0-9_\-]+")
_TOKEN_RE = re.compile(r"[0-9A-Za-z\u0410-\u042f\u0430-\u044f\u0401\u0451_\-]{3,}")

# Each tuple is (regex_pattern, weight). Longer/domain-specific phrases outweigh generic terms.
_CATEGORY_SIGNALS: dict[int, tuple[tuple[tuple[str, float], ...], bool]] = {
    1: (
        (
            (r"сравни(?:ть|м)?\s+плюс\w*\s+и\s+минус\w*", 4.0),
            (r"pros\s+and\s+cons", 4.0),
            (r"логическ\w*\s+задач", 4.0),
            (r"мозгов\w*\s+штурм|brainstorm", 3.5),
            (r"взвесь\s+аргумент|принять\s+решени|strategic\s+analysis", 3.5),
            (r"reasoning|системный\s+анализ|обоснуй", 2.5),
        ),
        False,
    ),
    2: (
        (
            (r"deep\s*research|глубок\w*\s+исследован", 5.0),
            (r"найд\w*\s+в\s+интернет\w*|поищи\s+в\s+сети|search\s+the\s+web", 4.5),
            (r"собери\s+отч[её]т\s+с\s+источник\w*|актуальн\w*\s+источник", 4.5),
            (r"literature\s+review|обзор\s+литератур|фактчек|fact\s*check", 4.0),
            (r"сравни\s+свежие\s+данн|первоисточник", 3.5),
        ),
        True,
    ),
    3: (
        (
            (r"напиши\s+статью|написать\s+статью|пресс-релиз|press\s+release", 4.5),
            (r"перевед\w*\s+(?:на|с|текст|документ)|translate\s+(?:to|into|this)", 4.5),
            (r"копирайтинг|copywriting|редактур\w*|корректур\w*|proofread", 4.5),
            (r"рерайт|rewrite|tone\s+of\s+voice|авторск\w*\s+стил", 4.0),
            (r"отредактируй\s+текст|стилистик\w*\s+текста", 3.5),
        ),
        False,
    ),
    4: (
        (
            (r"\bsql\b|postgresql|sqlite|clickhouse|bigquery", 4.5),
            (r"\bpandas\b|\bpolars\b|\.csv\b|\.xlsx\b|таблиц\w*\s+excel", 4.5),
            (r"a/b[\s\-]*тест|когортн\w*\s+анализ|cohort\s+analysis", 4.5),
            (r"\bbi[\s\-]*дашборд|power\s*bi|tableau|воронка\s+конверс", 4.0),
            (r"выборк\w*\s+из\s+бд|sql[\s\-]*запрос|агрегац\w*\s+данн", 3.5),
        ),
        False,
    ),
    5: (
        (
            (r"реализуй\s+(?:функци|класс|модуль|метод|эндпоинт|сервис)", 4.5),
            (r"исправь\s+(?:баг|ошибк)|fix\s+(?:this\s+)?bug|stack\s*trace", 4.5),
            (r"рефакторинг|refactor\w*|\bworktree\b|\bmicroservice", 4.0),
            (r"\bfastapi\b|\breact\b|\bpython\b|\btypescript\b|\brust\b", 3.2),
            (r"напиши\s+код|coding\s+task|\.(?:py|ts|tsx|rs|go|java|cpp)\b", 3.5),
        ),
        False,
    ),
    6: (
        (
            (r"вайб[\-\s]*кодинг|vibe[\s\-]*coding", 5.5),
            (r"интерактивн\w*\s+прототип|interactive\s+prototype|быстрый\s+mvp", 5.0),
            (r"лендинг|landing\s+page|сверстай\s+макет|tailwind\s+mockup", 4.5),
            (r"прототип\s+(?:интерфейс|приложени|экрана)|demo\s+app", 4.0),
        ),
        False,
    ),
    7: (
        (
            (r"код[\-\s]*ревью|code\s*review|ревью\s+pr|pull\s*request", 5.0),
            (r"\bpytest\b|unit[\-\s]*тест|автотест|e2e[\s\-]*тест|\bplaywright\b", 4.5),
            (r"\bci/cd\b|github\s+actions|\bdockerfile\b|\bkubernetes\b|\bhelm\b", 4.5),
            (r"\bowasp\b|\bappsec\b|уязвимост|sql\s*injection|\bxss\b", 4.5),
            (r"\bruff\b|\bmypy\b|линтер|аудит\s+безопасност", 4.0),
        ),
        False,
    ),
    8: (
        (
            (r"оркестрац\w*|\bdag\b|computer\s+use|\brpa\b", 5.0),
            (r"\bn8n\b|workflow\s+automation|автоматизац\w*\s+браузера", 4.5),
            (r"мультиагентн\w*\s+пайплайн|параллельн\w*\s+воркер", 4.5),
            (r"автоматизац\w*\s+рутин|webhook\s+trigger|cron[\-\s]*задач", 3.8),
        ),
        False,
    ),
    9: (
        (
            (r"сгенерируй\s+(?:картинк|изображен|логотип|постер|обложк)", 5.0),
            (r"нарисуй\s+(?:арт|иллюстрац|персонажа|концепт)", 4.5),
            (r"\bflux\b|\bsdxl\b|\bcomfyui\b|\bmidjourney\b|stable\s+diffusion", 4.5),
            (r"text[\-\s]*to[\-\s]*image|generate\s+(?:an?\s+)?image|концепт[\-\s]*арт", 4.5),
        ),
        False,
    ),
    10: (
        (
            (r"апскейл|upscale|\binpaint\w*|инпейнтинг", 5.0),
            (r"удал\w*\s+фон|remove\s+background|убер\w*\s+объект\s+с\s+фото", 4.8),
            (r"try[\-\s]*on|виртуальн\w*\s+примерк|ретушь\s+фото|реставрац\w*\s+фото", 4.5),
            (r"цветокоррекц\w*\s+(?:фото|снимк)|улучши\s+разрешение\s+фото", 4.0),
        ),
        False,
    ),
    11: (
        (
            (r"сгенерируй\s+видео|text[\-\s]*to[\-\s]*video|видеоролик\s+по\s+описан", 5.0),
            (r"раскадровк|storyboard|\bkling\b|\brunway\b|\bsora\b", 4.8),
            (r"анимац\w*\s+сцен|видеоклип|прол[её]т\s+камеры", 4.2),
        ),
        False,
    ),
    12: (
        (
            (r"дубляж|озвучк\w*\s+видео|перевод\s+видео", 5.0),
            (r"липсинк|lip[\s\-]*sync|talking\s+avatar|цифров\w*\s+аватар|\bheygen\b", 5.0),
            (r"монтаж\s+видео|субтитры\s+(?:для|к)\s+видео", 4.2),
        ),
        False,
    ),
    13: (
        (
            (r"3d[\s\-]*модел|3d\s+asset|\btripo3d\b", 5.0),
            (r"\.glb\b|\.fbx\b|\bblender\b|pbr[\s\-]*текстур|normal\s+map|uv[\-\s]*разв[её]ртк", 4.8),
            (r"архитектурн\w*\s+визуализац|рендер\s+интерьер|\bmesh\b", 4.5),
        ),
        False,
    ),
    14: (
        (
            (r"презентац\w*|слайд[\-\s]*дек|pitch\s*deck|\bslidev\b|\bmarp\b|\bgamma\b", 5.0),
            (r"\bui/ux\b|вайрфрейм|wireframe|\bfigma\b|user\s+flow", 4.5),
            (r"\bmermaid\b|блок[\-\s]*схем|диаграмм\w*\s+архитектур|c4[\-\s]*диаграмм", 4.5),
        ),
        False,
    ),
    15: (
        (
            (r"клон\w*\s+голос|voice\s*clon|озвучь\s+текст|синтез\s+реч", 5.2),
            (r"\btts\b|f5[\-\s]*tts|\bxtts\b|elevenlabs|fish\s*audio", 4.8),
            (r"голосовой\s+диктор|realtime\s+voice|озвучка\s+голосом", 4.2),
        ),
        False,
    ),
    16: (
        (
            (r"сочини\s+музык|сгенерируй\s+(?:песню|трек|музыку)|саундтрек|\bsuno\b", 5.2),
            (r"раздел\w*\s+на\s+стемы|\bste?ms\b|\bdemucs\b|мастеринг\s+аудио", 5.0),
            (r"\bsfx\b|звуков\w*\s+эффект|минусовк|выдели\s+вокал", 4.5),
        ),
        False,
    ),
    17: (
        (
            (r"транскрибац|расшифруй\s+(?:аудио|запись|созвон)|речь\s+в\s+текст", 5.2),
            (r"\bstt\b|\basr\b|\bwhisper\b|\bgigaam\b|диаризац", 4.8),
            (r"саммари\s+(?:созвона|встречи)|протокол\s+встреч|meeting\s+summary", 4.5),
        ),
        False,
    ),
    18: (
        (
            (r"разбери\s+(?:почту|заметки)|inbox\s+zero|ответ\s+на\s+письмо", 4.8),
            (r"план\s+на\s+недел|чек[\-\s]*лист\s+дня|\bgtd\b|тайм[\-\s]*менеджмент", 4.8),
            (r"организац\w*\s+замет|ежедневник|рабоч\w*\s+задач\w*\s+на\s+день", 4.0),
        ),
        False,
    ),
    19: (
        (
            (r"\bseo\b|сео|семантическ\w*\s+ядр|ключевые\s+слова\s+для\s+сайта", 5.0),
            (r"маркетинг|контент[\-\s]*план|\bsmm\b|телеграм[\-\s]*канал", 4.8),
            (r"воронка\s+продаж|коммерческ\w*\s+предложени|\butp\b|лидогенерац|рекламн\w*\s+кампани", 4.5),
        ),
        False,
    ),
    20: (
        (
            (r"репетитор|объясни\s+(?:тему|простыми\s+словами)|подготовь\s+к\s+экзамену", 4.8),
            (r"докажи\s+теорем|реши\s+(?:задачу|уравнени)|интеграл|дифференциал", 5.0),
            (r"\bstem\b|квант\w*\s+механик|задача\s+по\s+(?:физик|математик|хими)", 4.5),
            (r"учебн\w*\s+план|формул\w*\s+(?:по|для)", 3.5),
        ),
        False,
    ),
    21: (
        (
            (r"договор|оферт|\bnda\b|юридическ|трудовой\s+кодекс", 5.0),
            (r"налог|ндфл|финмодель|p&l|бухгалтер|бюджет\s+компании", 4.8),
            (r"резюме|собеседовани|описание\s+вакансии|\bhr\b|онбординг\s+сотрудник", 4.8),
        ),
        False,
    ),
    22: (
        (
            (r"программа\s+тренировок|тренировк|фитнес|гипертрофи", 5.0),
            (r"\bкбжу\b|рацион\s+питани|калори|диет|нутрициолог", 4.8),
            (r"выгорани|тревожност|психолог|\bкпт\b|качество\s+сна|дыхательн\w*\s+практик", 4.8),
        ),
        False,
    ),
    23: (
        (
            (r"геймдев|gamedev|\bunity\b|unreal\s+engine|\bgodot\b", 5.2),
            (r"диалог\w*\s+npc|лор\s+(?:игры|мира)|квест\w*\s+для\s+игры|нарратив\s+игр", 5.0),
            (r"баланс\s+(?:оружия|бо[её]вки|rpg)|спрайт\w*\s+игр|игровой\s+уровен", 4.5),
        ),
        False,
    ),
    24: (
        (
            (r"\bocr\b|распознай\s+текст\s+с\s+(?:картинк|скан|pdf)|распарси\s+скан", 5.2),
            (r"компьютерн\w*\s+зрени|computer\s+vision|\byolo\b|opencv", 5.0),
            (r"детекц\w*\s+объект|сегментац\w*\s+изображен|робототехник|\bros2\b|\bslam\b|лидар", 4.8),
        ),
        False,
    ),
    25: (
        (
            (r"\bvllm\b|llama\.cpp|\bgguf\b|квантизац|\bqlora\b|\blora\b|fine[\-\s]*tuning", 5.2),
            (r"\bvram\b|\bllmops\b|оптимизац\w*\s+инференс|ollama\s+сервер", 4.8),
            (r"circuit\s+breaker|прокси[\-\s]*изоляц|квот\w*\s+llm|дообучени\w*\s+модел", 4.2),
        ),
        False,
    ),
}

_COMPILED_SIGNALS: dict[int, tuple[list[tuple[re.Pattern[str], float]], bool]] = {
    cat_id: ([(re.compile(pat, re.IGNORECASE | re.UNICODE), weight) for pat, weight in rules], web_flag)
    for cat_id, (rules, web_flag) in _CATEGORY_SIGNALS.items()
}


@dataclass(slots=True)
class TriageAssessment:
    triage: TriageOutput
    rule: CategoryRoutingRule
    triage_source: TriageSource
    triage_latency_ms: int
    required_contours: list[str]
    escalation_recommended: bool


def _load_triage_schema_validator(repo_root: Path) -> Draft202012Validator:
    schema_path = repo_root / "schemas" / "triage-output.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    return Draft202012Validator(schema, format_checker=FormatChecker())


def _sanitize_skill_slug(name: str) -> str:
    cleaned = _SKILL_SLUG_CLEAN_RE.sub("-", name.strip().lower()).strip("-")
    return cleaned


def _condense_prompt_for_triage(prompt: str, max_chars: int = 2000) -> str:
    cleaned = prompt.strip()
    if len(cleaned) <= max_chars:
        return cleaned
    head_len = 1300
    tail_len = max_chars - head_len - 20
    return f"{cleaned[:head_len]}\n... [trimmed] ...\n{cleaned[-tail_len:]}"


def _estimate_complexity(
    *,
    prompt: str,
    category_id: int,
    mentioned_files_count: int,
    mentioned_skills_count: int,
    mentioned_obsidian_count: int,
) -> int:
    low = prompt.lower()
    score = 1
    if len(prompt) > 220:
        score += 1
    if len(prompt) > 850:
        score += 1
    if len(prompt) > 2500:
        score += 1
    attached_total = mentioned_files_count + mentioned_skills_count + mentioned_obsidian_count
    if attached_total >= 2:
        score += 1
    if attached_total >= 4:
        score += 1
    if "```" in prompt or any(
        sig in low for sig in ("traceback (most recent", "stack trace", "exception:", "segmentation fault")
    ):
        score += 1
    if (
        ("шаг 1" in low and "шаг 2" in low)
        or ("step 1" in low and "step 2" in low)
        or "поэтапн" in low
        or "step-by-step" in low
        or (prompt.count("\n1.") >= 1 and prompt.count("\n2.") >= 1)
    ):
        score += 1
    if any(
        kw in low
        for kw in (
            "архитектур",
            "architecture",
            "с нуля",
            "рефакторинг",
            "refactor",
            "миграц",
            "мультиагент",
            "оркестр",
            "worktree",
            "полный цикл",
            "deep research",
        )
    ):
        score += 1
    if category_id in {8, 11, 13, 23, 25} and score < 3:
        score = 3
    if any(
        kw in low
        for kw in (
            "сложно",
            "production",
            "distributed",
            "масштабиру",
            "concurrency",
            "многопоточ",
            "race condition",
            "deadlock",
            "kubernetes",
            "микросервис",
            "microservice",
            "owasp",
            "sharding",
            "highload",
        )
    ):
        score += 1
    return max(1, min(score, 5))


def _resolve_execution_mode(rule: CategoryRoutingRule, complexity: int) -> ExecutionMode:
    for cr in rule.complexity_rules:
        if cr.min_complexity <= complexity <= cr.max_complexity:
            return cr.execution_mode
    return rule.default_execution_mode


def _derive_obsidian_queries(prompt: str, explicit_obsidian: list[str]) -> list[str]:
    queries: list[str] = []
    for item in explicit_obsidian:
        clean = item.strip()
        if 2 <= len(clean) <= 160 and clean not in queries:
            queries.append(clean)
    low = prompt.lower()
    if not queries and any(
        kw in low for kw in ("obsidian", "база знаний", "заметк", "конспект", "документац", "архитект")
    ):
        tokens = _TOKEN_RE.findall(prompt)
        phrase = " ".join(tokens[:6]).strip()
        if 2 <= len(phrase) <= 160:
            queries.append(phrase)
    return queries[:3]


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    text = raw_text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        text = text[start : end + 1]
    parsed = json.loads(text)
    if not isinstance(parsed, dict):
        raise ValueError("Triage JSON root must be an object.")
    return parsed


def heuristic_classify_prompt_full(
    *,
    prompt: str,
    matrix: RoutingMatrixConfig,
    mentioned_skills: list[str] | None = None,
    mentioned_obsidian_notes: list[str] | None = None,
    mentioned_files: list[str] | None = None,
    skill_headers: list[SkillHeader] | None = None,
) -> tuple[TriageOutput, CategoryRoutingRule]:
    """Deterministic <5ms RU/EN 25-category classifier conforming strictly to triage-output.schema.json."""
    inline_skills, inline_obs, inline_files = extract_inline_mentions(prompt)
    all_skills_req = [*list(mentioned_skills or []), *inline_skills]
    all_obs_req = [*list(mentioned_obsidian_notes or []), *inline_obs]
    all_files_req = [*list(mentioned_files or []), *inline_files]

    low = prompt.lower()
    scores: dict[int, float] = {}
    matched_signals: dict[int, int] = {}

    for cat_id, (patterns, _web_default) in _COMPILED_SIGNALS.items():
        total = 0.0
        hits = 0
        for pat, weight in patterns:
            if pat.search(low):
                total += weight
                hits += 1
        if total > 0:
            scores[cat_id] = total
            matched_signals[cat_id] = hits

    # Incorporate installed Phase 1 skill header triggers as weak domain tie-breakers
    matched_skill_slugs: list[str] = []
    for raw_s in all_skills_req:
        slug = _sanitize_skill_slug(raw_s)
        if slug and slug not in matched_skill_slugs:
            matched_skill_slugs.append(slug)

    for hdr in skill_headers or []:
        if not hdr.enabled:
            continue
        trigger_hit = any(trig.lower() in low for trig in hdr.triggers if len(trig.strip()) >= 3)
        if trigger_hit:
            slug = _sanitize_skill_slug(hdr.name)
            if slug and slug not in matched_skill_slugs:
                matched_skill_slugs.append(slug)
            for cid in hdr.categories:
                if 1 <= cid <= 25:
                    scores[cid] = scores.get(cid, 0.0) + 1.2

    # Pick highest-scoring category (default 1 = llm_reasoning_analytics)
    best_cat_id = 1
    best_score = 0.0
    if scores:
        best_cat_id, best_score = max(scores.items(), key=lambda kv: (kv[1], -kv[0]))

    # If @file is explicitly attached with zero domain keywords, lean toward category 5 (coding)
    if best_score == 0.0 and all_files_req:
        best_cat_id = 5
        best_score = 3.0

    rule = next((c for c in matrix.categories if c.category_id == best_cat_id), matrix.categories[0])
    complexity = _estimate_complexity(
        prompt=prompt,
        category_id=rule.category_id,
        mentioned_files_count=len(all_files_req),
        mentioned_skills_count=len(matched_skill_slugs),
        mentioned_obsidian_count=len(all_obs_req),
    )
    execution_mode = _resolve_execution_mode(rule, complexity)

    _, web_default = _COMPILED_SIGNALS.get(rule.category_id, ([], False))
    needs_web = bool(
        web_default
        or any(
            kw in low
            for kw in ("в интернете", "свежие новости", "search the web", "актуальн", "web search")
        )
    )

    combined_skills: list[str] = []
    for s in [*matched_skill_slugs, *rule.default_skills]:
        clean = _sanitize_skill_slug(s)
        if clean and clean not in combined_skills:
            combined_skills.append(clean)
    combined_skills = combined_skills[:5]

    obsidian_queries = _derive_obsidian_queries(prompt, all_obs_req)
    hit_count = matched_signals.get(rule.category_id, 0)
    confidence = min(0.95, 0.52 + 0.06 * min(best_score, 6.0) + 0.04 * min(hit_count, 3))
    if best_score == 0.0:
        confidence = 0.58

    reason_text = (
        f"Heuristic 25-cat match: block {rule.block_id.value} / #{rule.category_id} "
        f"({rule.category_slug}), c={complexity}, score={best_score:.1f}"
    )[:275]

    triage = TriageOutput(
        block_id=rule.block_id,
        category_id=rule.category_id,
        category_slug=rule.category_slug,
        complexity=complexity,
        needs_web_search=needs_web,
        skills=combined_skills,
        obsidian_queries=obsidian_queries,
        execution_mode=execution_mode,
        recommended_pipeline_id=(
            rule.default_pipeline_id if execution_mode == ExecutionMode.SPECIALIZED_PIPELINE else None
        ),
        confidence=round(confidence, 3),
        reasoning_brief=reason_text,
    )
    return triage, rule


class TriageEngine:
    """Executes bounded fast-LLM triage with guaranteed offline 25-category heuristic fallback."""

    def __init__(
        self,
        *,
        repo_root: Path,
        matrix: RoutingMatrixConfig,
        llm_caller: LlmTriageCallable | None = None,
    ) -> None:
        self._matrix = matrix
        self._llm_caller = llm_caller
        self._validator = _load_triage_schema_validator(repo_root)

    def validate_output_dict(self, data: dict[str, Any]) -> TriageOutput:
        self._validator.validate(data)
        return TriageOutput.model_validate(data)

    @staticmethod
    def build_triage_prompt(
        *,
        request: ChatPromptRequest,
        skill_headers: list[SkillHeader],
        active_project: Project | None,
    ) -> str:
        condensed = _condense_prompt_for_triage(request.prompt, max_chars=2000)
        skills_index = [
            {
                "name": h.name,
                "description": h.description[:140],
                "triggers": h.triggers[:5],
            }
            for h in skill_headers[:20]
            if h.enabled
        ]
        project_meta = (
            {"name": active_project.name, "branch": active_project.default_branch}
            if active_project
            else None
        )
        return json.dumps(
            {
                "prompt": condensed,
                "mentions": {
                    "skills": request.mentioned_skills,
                    "obsidian": request.mentioned_obsidian_notes,
                    "files": request.mentioned_files,
                },
                "project": project_meta,
                "available_skills_headers": skills_index,
                "instruction": (
                    "Return ONLY strict JSON matching schemas/triage-output.schema.json "
                    "for categories 1..25."
                ),
            },
            ensure_ascii=False,
        )

    async def classify(
        self,
        *,
        request: ChatPromptRequest,
        skill_headers: list[SkillHeader] | None = None,
        active_project: Project | None = None,
        provider_contours_map: dict[str, str] | None = None,
        triage_model_ref: str | None = None,
        timeout_ms: int | None = None,
    ) -> TriageAssessment:
        t0 = time.perf_counter()
        headers_list = skill_headers or []
        effective_timeout_ms = timeout_ms or self._matrix.triage_config.timeout_ms
        triage_result: TriageOutput | None = None
        triage_source = TriageSource.HEURISTIC_FALLBACK
        selected_rule: CategoryRoutingRule | None = None

        if request.explicit_provider_id or request.explicit_model_id:
            triage_source = TriageSource.MANUAL_OVERRIDE

        # Attempt fast LLM classification only when caller & model exist and route isn't pure manual text override
        if self._llm_caller is not None and triage_model_ref and triage_source != TriageSource.MANUAL_OVERRIDE:
            triage_prompt = self.build_triage_prompt(
                request=request,
                skill_headers=headers_list,
                active_project=active_project,
            )
            deadline = time.monotonic() + (effective_timeout_ms / 1000.0)
            for attempt in range(2):
                remaining = deadline - time.monotonic()
                if remaining <= 0.02:
                    break
                try:
                    raw_reply = await asyncio.wait_for(
                        self._llm_caller(triage_model_ref, triage_prompt, effective_timeout_ms),
                        timeout=remaining,
                    )
                    parsed_dict = _extract_json_object(raw_reply)
                    validated = self.validate_output_dict(parsed_dict)
                    matched_rule = next(
                        (c for c in self._matrix.categories if c.category_id == validated.category_id),
                        None,
                    )
                    if matched_rule is None or matched_rule.block_id != validated.block_id:
                        raise ValueError("Category/block mismatch in LLM triage output")
                    triage_result = validated
                    selected_rule = matched_rule
                    triage_source = TriageSource.LLM_TRIAGE
                    break
                except (TimeoutError, ValueError, json.JSONDecodeError, Exception) as exc:
                    logger.debug("LLM triage attempt %d fell back: %s", attempt + 1, exc)

        if triage_result is None or selected_rule is None:
            triage_result, selected_rule = heuristic_classify_prompt_full(
                prompt=request.prompt,
                matrix=self._matrix,
                mentioned_skills=request.mentioned_skills,
                mentioned_obsidian_notes=request.mentioned_obsidian_notes,
                mentioned_files=request.mentioned_files,
                skill_headers=headers_list,
            )
            # Validate deterministic output strictly against schema as well
            self._validator.validate(triage_result.model_dump(mode="json"))

        contours: list[str] = []
        if provider_contours_map:
            for ref in [*selected_rule.top_targets, *selected_rule.free_local_targets, *selected_rule.fallback_chain]:
                pid = ref.split("/", 1)[0]
                c_val = provider_contours_map.get(pid)
                if c_val and c_val not in contours:
                    contours.append(c_val)
        if not contours:
            contours = ["direct_api"]

        escalation_recommended = bool(
            triage_result.confidence < 0.72
            or triage_result.complexity >= 4
            or (
                request.cost_preference == CostPreference.ECO_FIRST
                and triage_result.complexity >= 3
            )
        )
        latency_ms = max(0, int((time.perf_counter() - t0) * 1000))
        return TriageAssessment(
            triage=triage_result,
            rule=selected_rule,
            triage_source=triage_source,
            triage_latency_ms=latency_ms,
            required_contours=contours,
            escalation_recommended=escalation_recommended,
        )
