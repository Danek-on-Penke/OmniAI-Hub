# ruff: noqa: RUF001
"""Code-Safe RU <-> EN prompt translator with triple-engine selection and native-RU skip."""

from __future__ import annotations

import asyncio
import importlib
import importlib.util
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal

import httpx
from pydantic import BaseModel

from app.core.models import ProviderModel, ProviderStatus
from app.core.security import SecretRedactor, SecretVault

TranslatorDirection = Literal["ru->en", "en->ru"]


class TranslatorEngine(StrEnum):
    EXTERNAL = "external"
    OFFLINE_CPU = "offline_cpu"
    LOCAL_LLM = "local_llm"


class ExternalTranslatorProvider(StrEnum):
    GOOGLE = "google"
    YANDEX = "yandex"


class TranslatorUnavailableError(RuntimeError):
    """Raised when a locked or unavailable translation engine is requested directly."""


class TranslatorConfigState(BaseModel):
    enabled: bool = False
    engine: TranslatorEngine = TranslatorEngine.EXTERNAL
    external_provider: ExternalTranslatorProvider = ExternalTranslatorProvider.GOOGLE
    round_trip: bool = False


class TranslatorStatusResponse(BaseModel):
    enabled: bool
    engine: TranslatorEngine
    external_provider: ExternalTranslatorProvider
    round_trip: bool
    has_yandex_key: bool = False
    offline_cpu_ready: bool = False
    offline_cpu_backend: str | None = None
    offline_cpu_status: str = ""
    local_llm_ready: bool = False
    local_llm_status: str = "В разработке · Нет подключения"


class TranslatorUpdateRequest(BaseModel):
    enabled: bool | None = None
    engine: TranslatorEngine | None = None
    external_provider: ExternalTranslatorProvider | None = None
    round_trip: bool | None = None
    yandex_api_key: str | None = None
    clear_yandex_key: bool = False


@dataclass(slots=True)
class CodeSafeMaskResult:
    masked_text: str
    placeholders: list[str]


@dataclass(slots=True)
class TranslationExecutionResult:
    translated_text: str
    applied: bool
    engine_used: str
    provider_used: str | None
    tokens_before: int
    tokens_after: int
    tokens_saved: int
    used_fallback: bool = False
    fallback_reason: str | None = None


_YANDEX_KEYRING_REF = "keyring://OmniAIHub/translator:yandex"
_NATIVE_RU_PROVIDERS = frozenset({"gigachat", "yandexgpt", "yandex_gpt", "yandex", "alice_ai_web"})
_NATIVE_RU_KEYWORDS = (
    "gigachat",
    "yandexgpt",
    "yandex-gpt",
    "alice_ai",
    "vikhr",
    "saiga",
    "t-lite",
    "t-pro",
    "rugpt",
    "cotype",
)

_CYRILLIC_RE = re.compile(r"[А-Яа-яЁё]")
_LATIN_RE = re.compile(r"[A-Za-z]")
_PLACEHOLDER_TOKEN_RE = re.compile(r"⟦\s*[Tt](\d+)\s*⟧")

# Ordered highest-precedence Code-Safe protection patterns.
_FENCED_CODE_RE = re.compile(r"```[\s\S]*?```|~~~[\s\S]*?~~~")
_INLINE_CODE_RE = re.compile(r"`[^`\r\n]+`")
_URL_RE = re.compile(r"(?:https?|wss?)://[^\s<>\"'\)\]]+|(?:keyring|file):///[^\s<>\"'\)\]]+|keyring://[^\s<>\"'\)\]]+")
_WIKILINK_RE = re.compile(r"\[\[[^\]\r\n]+\]\]")
_MENTION_TAG_RE = re.compile(
    r"(?:^|(?<=[\s(\[{,\"']))@(?:skill|obsidian|file)(?:[:/][^\s,;!?\)\]}\"']+|\b)"
    r"|(?:^|(?<=[\s(\[{,\"']))@[A-Za-z0-9_.-]+(?:[:/][A-Za-z0-9_.-]+)+",
    re.MULTILINE,
)
_JSON_KEY_RE = re.compile(r'([\{,]\s*)("[^"\r\n]{1,120}")(?=\s*:)')
_WIN_DRIVE_PATH_RE = re.compile(r"[A-Za-z]:\\(?:[^\s\"'`,;<>|*?()\[\]{}\r\n]+)?")
_WIN_REL_PATH_RE = re.compile(r"(?:\\\\|\.\.?\\)(?:[A-Za-z0-9_.()-]+\\)+[A-Za-z0-9_.()-]*|(?:[A-Za-z0-9_.()-]+\\)+[A-Za-z0-9_.()-]+")
_UNIX_ABS_OR_REL_PATH_RE = re.compile(
    r"(?<![\w/:])(?:\.\.?/|/)[A-Za-z0-9_.@-]+(?:/[A-Za-z0-9_.@-]+)*/?"
    r"|(?<![\w/:])(?:[a-z0-9_.-]+/)+[A-Za-z0-9_.-]+(?:\.[A-Za-z0-9]{1,8})?"
)
_CODE_FILENAME_RE = re.compile(
    r"(?<![\w./\\-])(?:[A-Za-z0-9_-]+\.(?:py|ts|tsx|js|jsx|mjs|cjs|json|yaml|yml|toml|sql|md|rs|css|scss|html|sh|ps1|bat|env|lock|mp3|wav|ogg|m4a|mp4|mkv|webm))\b"
)


# Compact deterministic technical lexicon for graceful offline fallback when
# neither cloud connectivity nor downloaded Argos/Opus-MT weights exist.
_RU_TO_EN_PHRASES: tuple[tuple[str, str], ...] = (
    ("привет мир", "hello world"),
    ("сделай рефакторинг", "refactor"),
    ("напиши тест", "write a test"),
    ("напиши тесты", "write tests"),
    ("исправь ошибку", "fix the bug"),
    ("исправь баг", "fix the bug"),
    ("объясни код", "explain the code"),
    ("добавь обработку ошибок", "add error handling"),
    ("проверь файл", "check the file"),
    ("проверь проект", "check the project"),
    ("оптимизируй запрос", "optimize the query"),
    ("создай компонент", "create a component"),
)

_RU_TO_EN_WORDS: dict[str, str] = {
    "привет": "hello",
    "мир": "world",
    "сделай": "make",
    "напиши": "write",
    "создай": "create",
    "добавь": "add",
    "удали": "delete",
    "обнови": "update",
    "исправь": "fix",
    "проверь": "check",
    "объясни": "explain",
    "оптимизируй": "optimize",
    "рефакторинг": "refactor",
    "функцию": "function",
    "функция": "function",
    "класс": "class",
    "метод": "method",
    "модуль": "module",
    "файл": "file",
    "файле": "in file",
    "папке": "in folder",
    "проект": "project",
    "проекта": "of project",
    "ошибку": "error",
    "ошибка": "error",
    "баг": "bug",
    "тест": "test",
    "тесты": "tests",
    "данные": "data",
    "базу": "database",
    "таблицу": "table",
    "ответ": "response",
    "запрос": "request",
    "список": "list",
    "пользователя": "user",
    "пользователей": "users",
    "настройки": "settings",
    "кнопку": "button",
    "экран": "screen",
    "пожалуйста": "please",
    "для": "for",
    "из": "from",
    "в": "in",
    "на": "on",
    "и": "and",
    "или": "or",
    "без": "without",
    "с": "with",
    "через": "via",
    "которая": "which",
    "который": "which",
    "возвращает": "returns",
    "принимает": "accepts",
    "обрабатывает": "handles",
    "сохраняет": "saves",
    "читает": "reads",
}

_EN_TO_RU_PHRASES: tuple[tuple[str, str], ...] = (
    ("hello world", "привет мир"),
    ("done!", "готово!"),
    ("completed successfully", "успешно выполнено"),
    ("here is the", "вот"),
    ("here is", "вот"),
    ("i fixed", "я исправил"),
    ("i updated", "я обновил"),
    ("check the file", "проверь файл"),
    ("write tests", "напиши тесты"),
)

_EN_TO_RU_WORDS: dict[str, str] = {
    "hello": "привет",
    "world": "мир",
    "refactor": "рефакторинг",
    "function": "функция",
    "class": "класс",
    "method": "метод",
    "module": "модуль",
    "file": "файл",
    "project": "проект",
    "error": "ошибка",
    "bug": "баг",
    "test": "тест",
    "tests": "тесты",
    "data": "данные",
    "response": "ответ",
    "request": "запрос",
    "list": "список",
    "user": "пользователь",
    "users": "пользователи",
    "settings": "настройки",
    "button": "кнопка",
    "screen": "экран",
    "please": "пожалуйста",
    "for": "для",
    "from": "из",
    "in": "в",
    "on": "на",
    "and": "и",
    "or": "или",
    "with": "с",
    "without": "без",
    "via": "через",
    "returns": "возвращает",
    "updated": "обновлено",
    "created": "создано",
    "fixed": "исправлено",
    "checked": "проверено",
    "done": "готово",
}


def has_cyrillic(text: str) -> bool:
    return bool(_CYRILLIC_RE.search(text))


def has_latin(text: str) -> bool:
    return bool(_LATIN_RE.search(text))


def estimate_multilingual_tokens(text: str) -> int:
    """Realistic token approximation separating Cyrillic/Unicode density from ASCII."""
    if not text:
        return 0
    cyr_count = len(_CYRILLIC_RE.findall(text))
    other_count = len(text) - cyr_count
    approx = int(cyr_count * 0.68 + other_count * 0.25)
    return max(1, approx)


def is_native_russian_model(
    provider_id: str,
    model: ProviderModel,
    provider: ProviderStatus | None = None,
) -> bool:
    """Return True if the target model handles Russian natively and does not need RU->EN translation."""
    if model.origin_country and model.origin_country.strip().upper() == "RU":
        return True
    if provider is not None and provider.origin_country and provider.origin_country.strip().upper() == "RU":
        return True
    if model.native_language and model.native_language.strip().lower() == "ru":
        return True
    if any(tag.strip().lower() == "russian_native" for tag in model.role_tags):
        return True
    if provider_id.strip().lower() in _NATIVE_RU_PROVIDERS:
        return True
    combined = f"{provider_id} {model.id} {model.model_slug} {model.display_name}".lower()
    return any(kw in combined for kw in _NATIVE_RU_KEYWORDS)


def _apply_mask_pattern(
    segments: list[tuple[bool, str]],
    pattern: re.Pattern[str],
    placeholders: list[str],
    *,
    group_index: int = 0,
    prefix_group_index: int | None = None,
) -> list[tuple[bool, str]]:
    next_segments: list[tuple[bool, str]] = []
    for is_masked, text in segments:
        if is_masked:
            next_segments.append((True, text))
            continue
        cursor = 0
        for match in pattern.finditer(text):
            if prefix_group_index is not None:
                prefix_start, prefix_end = match.span(prefix_group_index)
                tok_start, tok_end = match.span(group_index)
                if tok_start > cursor:
                    next_segments.append((False, text[cursor:tok_start]))
                token_str = match.group(group_index)
                idx = len(placeholders)
                placeholders.append(token_str)
                next_segments.append((True, f"⟦T{idx}⟧"))
                _ = prefix_start, prefix_end
                cursor = tok_end
            else:
                start, end = match.span(group_index)
                if start > cursor:
                    next_segments.append((False, text[cursor:start]))
                token_str = match.group(group_index)
                idx = len(placeholders)
                placeholders.append(token_str)
                next_segments.append((True, f"⟦T{idx}⟧"))
                cursor = end
        if cursor < len(text):
            next_segments.append((False, text[cursor:]))
    return next_segments


def mask_code_safe(text: str) -> CodeSafeMaskResult:
    """Mask fenced code, inline code, URLs, paths, JSON keys, and @-tags with ⟦T0⟧ placeholders."""
    if not text:
        return CodeSafeMaskResult(masked_text="", placeholders=[])

    placeholders: list[str] = []
    segments: list[tuple[bool, str]] = [(False, text)]

    segments = _apply_mask_pattern(segments, _FENCED_CODE_RE, placeholders)
    segments = _apply_mask_pattern(segments, _INLINE_CODE_RE, placeholders)
    segments = _apply_mask_pattern(segments, _URL_RE, placeholders)
    segments = _apply_mask_pattern(segments, _WIKILINK_RE, placeholders)
    segments = _apply_mask_pattern(segments, _MENTION_TAG_RE, placeholders)
    segments = _apply_mask_pattern(
        segments,
        _JSON_KEY_RE,
        placeholders,
        group_index=2,
        prefix_group_index=1,
    )
    segments = _apply_mask_pattern(segments, _WIN_DRIVE_PATH_RE, placeholders)
    segments = _apply_mask_pattern(segments, _WIN_REL_PATH_RE, placeholders)
    segments = _apply_mask_pattern(segments, _UNIX_ABS_OR_REL_PATH_RE, placeholders)
    segments = _apply_mask_pattern(segments, _CODE_FILENAME_RE, placeholders)

    return CodeSafeMaskResult(
        masked_text="".join(chunk for _, chunk in segments),
        placeholders=placeholders,
    )


def unmask_code_safe(masked_text: str, placeholders: list[str]) -> str:
    """Restore ⟦T0⟧ placeholders verbatim even if whitespace inside brackets shifted slightly."""
    if not placeholders:
        return masked_text

    def _replace(match: re.Match[str]) -> str:
        idx = int(match.group(1))
        if 0 <= idx < len(placeholders):
            return placeholders[idx]
        return match.group(0)

    return _PLACEHOLDER_TOKEN_RE.sub(_replace, masked_text)


def _has_translatable_natural_text(masked_text: str, direction: TranslatorDirection) -> bool:
    stripped = _PLACEHOLDER_TOKEN_RE.sub(" ", masked_text)
    if direction == "ru->en":
        return has_cyrillic(stripped)
    return has_latin(stripped)


def _deterministic_fallback_translate(masked_text: str, direction: TranslatorDirection) -> str:
    """Offline fallback preserving ⟦T*⟧ placeholders and translating known technical phrases/words."""
    parts = _PLACEHOLDER_TOKEN_RE.split(masked_text)
    phrases = _RU_TO_EN_PHRASES if direction == "ru->en" else _EN_TO_RU_PHRASES
    word_map = _RU_TO_EN_WORDS if direction == "ru->en" else _EN_TO_RU_WORDS

    out_chunks: list[str] = []
    for idx, chunk in enumerate(parts):
        if idx % 2 == 1:
            out_chunks.append(f"⟦T{chunk}⟧")
            continue
        transformed = chunk
        for src_phrase, tgt_phrase in phrases:
            transformed = re.sub(
                re.escape(src_phrase),
                lambda m, rep=tgt_phrase: rep.capitalize() if m.group(0)[:1].isupper() else rep,
                transformed,
                flags=re.IGNORECASE,
            )

        def _replace_word(match: re.Match[str]) -> str:
            token = match.group(0)
            rep = word_map.get(token.lower())
            if not rep:
                return token
            if token[0].isupper():
                return rep[0].upper() + rep[1:]
            return rep

        word_re = re.compile(r"[А-Яа-яЁё]+|[A-Za-z]+")
        transformed = word_re.sub(_replace_word, transformed)
        out_chunks.append(transformed)
    return "".join(out_chunks)


def _probe_argostranslate_ready() -> bool:
    if importlib.util.find_spec("argostranslate") is None:
        return False
    try:
        argos_translate = importlib.import_module("argostranslate.translate")
        langs = argos_translate.get_installed_languages()
        codes = {getattr(lang, "code", "") for lang in langs}
        return "ru" in codes and "en" in codes
    except Exception:
        return False


def _probe_opus_mt_cached() -> bool:
    if importlib.util.find_spec("transformers") is None:
        return False
    try:
        transformers_mod = importlib.import_module("transformers")
        transformers_mod.AutoTokenizer.from_pretrained(
            "Helsinki-NLP/opus-mt-ru-en",
            local_files_only=True,
        )
        return True
    except Exception:
        return False


def _translate_via_argos_sync(text: str, source_lang: str, target_lang: str) -> str:
    argos_translate = importlib.import_module("argostranslate.translate")
    return str(argos_translate.translate(text, source_lang, target_lang))


def _translate_via_opus_sync(text: str, source_lang: str, target_lang: str) -> str:
    transformers_mod = importlib.import_module("transformers")
    model_name = (
        "Helsinki-NLP/opus-mt-ru-en"
        if source_lang == "ru" and target_lang == "en"
        else "Helsinki-NLP/opus-mt-en-ru"
    )
    tokenizer = transformers_mod.AutoTokenizer.from_pretrained(
        model_name,
        local_files_only=True,
    )
    model = transformers_mod.AutoModelForSeq2SeqLM.from_pretrained(
        model_name,
        local_files_only=True,
    )
    encoded = tokenizer(text, return_tensors="pt", truncation=True, max_length=512)
    generated = model.generate(**encoded, max_new_tokens=512)
    return str(tokenizer.decode(generated[0], skip_special_tokens=True))


class PromptTranslatorService:
    """Stateful Stage 4B prompt translator service backed by AppSettings and SecretVault."""

    def __init__(
        self,
        *,
        initial_config: TranslatorConfigState | None = None,
        vault: SecretVault | None = None,
        redactor: SecretRedactor | None = None,
        on_persist_config: Callable[[TranslatorConfigState], Any] | None = None,
        external_translate_override: Callable[[str, str, str, ExternalTranslatorProvider], Awaitable[str]]
        | None = None,
    ) -> None:
        self._config = (initial_config or TranslatorConfigState()).model_copy()
        self._vault = vault
        self._redactor = redactor
        self._on_persist_config = on_persist_config
        self._external_translate_override = external_translate_override
        self._cached_offline_probe: tuple[bool, str | None] | None = None

    @property
    def config(self) -> TranslatorConfigState:
        return self._config.model_copy()

    def _has_yandex_key(self) -> bool:
        if self._vault is None:
            return False
        try:
            return self._vault.has_secret(_YANDEX_KEYRING_REF)
        except Exception:
            return False

    def _detect_offline_cpu(self, *, refresh: bool = False) -> tuple[bool, str | None, str]:
        if refresh or self._cached_offline_probe is None:
            if _probe_argostranslate_ready():
                self._cached_offline_probe = (True, "argostranslate")
            elif _probe_opus_mt_cached():
                self._cached_offline_probe = (True, "opus_mt")
            else:
                self._cached_offline_probe = (False, "fallback")
        ready, backend = self._cached_offline_probe
        if ready and backend == "argostranslate":
            return True, "argostranslate", "Готов локально (Argos Translate CPU)"
        if ready and backend == "opus_mt":
            return True, "opus_mt", "Готов локально (Opus-MT CPU)"
        return (
            False,
            "fallback",
            "Пакеты Argos / Opus-MT не скачаны · активен детерминированный fallback",
        )

    def get_status(self, *, refresh_probe: bool = False) -> TranslatorStatusResponse:
        offline_ready, offline_backend, offline_status = self._detect_offline_cpu(
            refresh=refresh_probe
        )
        return TranslatorStatusResponse(
            enabled=self._config.enabled,
            engine=self._config.engine,
            external_provider=self._config.external_provider,
            round_trip=self._config.round_trip,
            has_yandex_key=self._has_yandex_key(),
            offline_cpu_ready=offline_ready,
            offline_cpu_backend=offline_backend,
            offline_cpu_status=offline_status,
            local_llm_ready=False,
            local_llm_status="В разработке · Нет подключения",
        )

    def update_config(self, body: TranslatorUpdateRequest) -> TranslatorStatusResponse:
        if body.engine == TranslatorEngine.LOCAL_LLM:
            raise TranslatorUnavailableError(
                "Движок «Локальная LLM» находится в разработке (нет подключения)."
            )
        if body.yandex_api_key is not None and body.yandex_api_key.strip():
            if self._vault is None:
                raise RuntimeError("SecretVault is unavailable for storing Yandex API key.")
            clean_key = body.yandex_api_key.strip()
            self._vault.set_secret(_YANDEX_KEYRING_REF, clean_key)
            if self._redactor is not None:
                self._redactor.register_secret(clean_key, hint="translator:yandex")
        elif body.clear_yandex_key and self._vault is not None:
            self._vault.delete_secret(_YANDEX_KEYRING_REF)

        next_cfg = self._config.model_copy()
        if body.enabled is not None:
            next_cfg.enabled = body.enabled
        if body.engine is not None:
            next_cfg.engine = body.engine
        if body.external_provider is not None:
            next_cfg.external_provider = body.external_provider
        if body.round_trip is not None:
            next_cfg.round_trip = body.round_trip

        if self._on_persist_config is not None:
            self._on_persist_config(next_cfg)
        self._config = next_cfg
        return self.get_status(refresh_probe=True)

    async def _call_google_free(
        self,
        text: str,
        *,
        source_lang: str,
        target_lang: str,
    ) -> str:
        async with httpx.AsyncClient(timeout=8.0, trust_env=False) as client:
            resp = await client.get(
                "https://translate.googleapis.com/translate_a/single",
                params={
                    "client": "gtx",
                    "sl": source_lang,
                    "tl": target_lang,
                    "dt": "t",
                    "q": text,
                },
                headers={"User-Agent": "OmniAIHub/1.0"},
            )
            resp.raise_for_status()
            payload = resp.json()
        if not isinstance(payload, list) or not payload or not isinstance(payload[0], list):
            raise ValueError("Unexpected Google Translate payload")
        pieces = [str(seg[0]) for seg in payload[0] if isinstance(seg, list) and seg and seg[0]]
        result = "".join(pieces).strip()
        if not result:
            raise ValueError("Empty Google Translate response")
        return result

    async def _call_yandex_translate(
        self,
        text: str,
        *,
        source_lang: str,
        target_lang: str,
    ) -> str:
        api_key = self._vault.get_secret(_YANDEX_KEYRING_REF) if self._vault is not None else None
        if api_key:
            if self._redactor is not None:
                self._redactor.register_secret(api_key, hint="translator:yandex")
            headers = {
                "Authorization": f"Api-Key {api_key}"
                if not api_key.startswith(("Bearer ", "Api-Key "))
                else api_key,
                "Content-Type": "application/json",
            }
            async with httpx.AsyncClient(timeout=8.0, trust_env=False) as client:
                resp = await client.post(
                    "https://translate.api.cloud.yandex.net/translate/v2/translate",
                    headers=headers,
                    json={
                        "sourceLanguageCode": source_lang,
                        "targetLanguageCode": target_lang,
                        "texts": [text],
                    },
                )
                resp.raise_for_status()
                data = resp.json()
            translations = data.get("translations") or []
            if isinstance(translations, list) and translations:
                translated = str(translations[0].get("text") or "").strip()
                if translated:
                    return translated
            raise ValueError("Yandex Cloud Translate returned empty translations")

        # Free Yandex web/widget fallback before Google/offline fallback
        async with httpx.AsyncClient(timeout=8.0, trust_env=False) as client:
            resp = await client.post(
                "https://translate.yandex.net/api/v1/tr.json/translate",
                params={"lang": f"{source_lang}-{target_lang}", "srv": "android"},
                data={"text": text},
            )
            resp.raise_for_status()
            data = resp.json()
        items = data.get("text") or []
        if isinstance(items, list) and items:
            return "\n".join(str(x) for x in items).strip()
        raise ValueError("Yandex free endpoint returned empty text")

    async def _translate_masked_external(
        self,
        masked_text: str,
        *,
        direction: TranslatorDirection,
        external_provider: ExternalTranslatorProvider,
    ) -> tuple[str, str, bool, str | None]:
        src, tgt = ("ru", "en") if direction == "ru->en" else ("en", "ru")
        if self._external_translate_override is not None:
            try:
                out = await self._external_translate_override(
                    masked_text, src, tgt, external_provider
                )
                return out, f"external:{external_provider.value}", False, None
            except Exception as exc_ovr:
                out = _deterministic_fallback_translate(masked_text, direction)
                return out, "offline_fallback", True, f"external offline: {exc_ovr}"

        if external_provider == ExternalTranslatorProvider.YANDEX:
            try:
                out = await self._call_yandex_translate(masked_text, source_lang=src, target_lang=tgt)
                return out, "external:yandex", False, None
            except Exception as exc_ya:
                try:
                    out = await self._call_google_free(masked_text, source_lang=src, target_lang=tgt)
                    return out, "external:google_fallback", True, f"yandex failed: {exc_ya}"
                except Exception as exc_gg:
                    out = _deterministic_fallback_translate(masked_text, direction)
                    return out, "offline_fallback", True, f"external offline: {exc_gg}"

        try:
            out = await self._call_google_free(masked_text, source_lang=src, target_lang=tgt)
            return out, "external:google", False, None
        except Exception as exc_gg:
            out = _deterministic_fallback_translate(masked_text, direction)
            return out, "offline_fallback", True, f"external offline: {exc_gg}"

    async def _translate_masked_offline_cpu(
        self,
        masked_text: str,
        *,
        direction: TranslatorDirection,
    ) -> tuple[str, str, bool, str | None]:
        src, tgt = ("ru", "en") if direction == "ru->en" else ("en", "ru")
        ready, backend, _ = self._detect_offline_cpu(refresh=False)
        if ready and backend == "argostranslate":
            try:
                out = await asyncio.to_thread(_translate_via_argos_sync, masked_text, src, tgt)
                return out, "offline_cpu:argostranslate", False, None
            except Exception as exc:
                out = _deterministic_fallback_translate(masked_text, direction)
                return out, "offline_cpu:fallback", True, str(exc)
        if ready and backend == "opus_mt":
            try:
                out = await asyncio.to_thread(_translate_via_opus_sync, masked_text, src, tgt)
                return out, "offline_cpu:opus_mt", False, None
            except Exception as exc:
                out = _deterministic_fallback_translate(masked_text, direction)
                return out, "offline_cpu:fallback", True, str(exc)

        out = _deterministic_fallback_translate(masked_text, direction)
        return (
            out,
            "offline_cpu:fallback",
            True,
            "Локальные пакеты Argos / Opus-MT не скачаны",
        )

    async def translate_code_safe(
        self,
        text: str,
        *,
        direction: TranslatorDirection = "ru->en",
        engine: TranslatorEngine | None = None,
        external_provider: ExternalTranslatorProvider | None = None,
    ) -> TranslationExecutionResult:
        """Mask code/paths/@-tags/JSON keys/URLs, translate natural language only, and restore."""
        chosen_engine = engine or self._config.engine
        if chosen_engine == TranslatorEngine.LOCAL_LLM:
            raise TranslatorUnavailableError(
                "Движок «Локальная LLM» находится в разработке (нет подключения)."
            )
        chosen_ext = external_provider or self._config.external_provider
        tokens_before = estimate_multilingual_tokens(text)

        masked = mask_code_safe(text)
        if not _has_translatable_natural_text(masked.masked_text, direction):
            return TranslationExecutionResult(
                translated_text=text,
                applied=False,
                engine_used=chosen_engine.value,
                provider_used=None,
                tokens_before=tokens_before,
                tokens_after=tokens_before,
                tokens_saved=0,
            )

        if chosen_engine == TranslatorEngine.EXTERNAL:
            translated_masked, provider_used, used_fallback, fb_reason = (
                await self._translate_masked_external(
                    masked.masked_text,
                    direction=direction,
                    external_provider=chosen_ext,
                )
            )
        else:
            translated_masked, provider_used, used_fallback, fb_reason = (
                await self._translate_masked_offline_cpu(
                    masked.masked_text,
                    direction=direction,
                )
            )

        restored = unmask_code_safe(translated_masked, masked.placeholders)
        tokens_after = estimate_multilingual_tokens(restored)
        tokens_saved = max(0, tokens_before - tokens_after) if direction == "ru->en" else 0
        applied = restored.strip() != "" and restored != text
        return TranslationExecutionResult(
            translated_text=restored,
            applied=applied,
            engine_used=chosen_engine.value,
            provider_used=provider_used,
            tokens_before=tokens_before,
            tokens_after=tokens_after,
            tokens_saved=tokens_saved,
            used_fallback=used_fallback,
            fallback_reason=fb_reason,
        )
