# 09. Стратегия тестирования, наблюдаемость и локальный LLMOps

## 1. Пирамида тестирования (Testing Pyramid)

Любой код реализации на этапах 1–5 обязан сопровождаться тестами на всех четырёх уровнях пирамиды:

```mermaid
flowchart TB
    E2E["4. Chaos & E2E Tests<br/>(Падение прокси, Geo-Drift, 429, ConPTY timeout, битый JSON роутера)"]
    INT["3. Integration Tests<br/>(Реальный SQLite WAL/FTS5/vec0 + реальный temp git worktree + ConPTY в Win11)"]
    CON["2. Contract Tests<br/>(OpenAPI 3.1, ws-events, triage-output, dag-plan, pipeline-manifest)"]
    UNIT["1. Unit Tests<br/>(Rule Engine, RRF, Guardrails, SafePathResolver, SecretRedactor, CB FSM)"]

    UNIT --> CON --> INT --> E2E
```

### 1.1. Уровень 1 — Unit Tests (`pytest` / `vitest` / `cargo test`)
- **Rule Engine & Quotas:** покрытие всех 25 категорий, приоритетов `cost_tier`, вычисления остатков окон `3h/24h/30d`, переходов Circuit Breaker (`CLOSED -> OPEN -> HALF_OPEN -> CLOSED`), расчёта USD/RUB.
- **Security & Guardrails:** проверка парсера команд (`AUTO_ALLOW` / `ASK_USER` / `HARD_DENY`, обходы через `&&`, `;`, `-EncodedCommand`), проверка `SafePathResolver` на Win32 traversal (`..\`, `\\?\`, UNC, NTFS ADS `file:stream`, зарезервированные имена `CON`/`NUL`, case-insensitivity, symlink escape), проверка `SecretRedactor` на всех форматах ключей и proxy URI.
- **Memory & RRF:** расчёт RRF-скоринга (`sqlite-vec` + `FTS5`), chunking Markdown по заголовкам и кодовым блокам, парсинг YAML frontmatter и wikilinks.

### 1.2. Уровень 2 — Contract Tests (обязательно на каждом PR/воркере)
- **Schema Validation:** прогон фикстур ответов API, WebSocket-событий и сгенерированных YAML/JSON против всех схем в `schemas/*.schema.json` и `schemas/openapi.yaml` (через `jsonschema` Draft 2020-12 и `openapi-spec-validator`).
- **DDL & Migration Integrity:** запуск чистого `schemas/database.sql` в in-memory / temp SQLite с проверкой создания всех индексов, `FTS5`, `vec0` (при наличии расширения) и срабатывания триггеров запрета `UPDATE`/`DELETE` на `audit_logs`.

### 1.3. Уровень 3 — Integration Tests (Windows 11 Real Environment)
- **Git Worktree & Verification Gate:** создание реального временного Git-репозитория в `tempfile`, прогон цикла: `Contract Freeze` -> `git worktree add` в коротком пути -> модификация разрешённого файла -> намеренная модификация запрещённого файла -> проверка, что Verification Gate перехватывает `PATH_BOUNDARY_VIOLATION` -> успешный Self-Heal -> `git merge` -> `git worktree remove`.
- **Windows ConPTY Bridge:** запуск тестового Python-скрипта через `pywinpty` с кириллицей (`"Тест кириллицы 🚀"`), ANSI-цветами, вводом через `pty.input`, изменением размера `pty.resize` и проверкой корректного убийства дочернего дерева процессов через Windows Job Object при отмене.
- **Obsidian Watchdog:** создание/редактирование/переименование `.md`-файлов в тестовом Vault и проверка debounce + инкрементального обновления `obsidian_notes`/`obsidian_chunks`.

### 1.4. Уровень 4 — Chaos & Failure Injection Tests
Обязательные сценарии сбоев, симулируемые в автоматическом прогоне:
1. **Malicious / Broken Triage LLM:** классификатор возвращает мусорную строку, невалидный JSON или зависает на 3 секунды -> система за `<1.3с` переключается на `heuristic_fallback`, запрос не теряется.
2. **Mid-Run Proxy Drop & Geo-Drift:** mock-сервер эхо-IP возвращает `country: "RU"` вместо ожидаемого `"DE"` для `STATIC_PINNED_PROXY` -> запрос к Google/Gemini **блокируется до отправки**, провайдер переходит в `GEO_BLOCKED` + `OPEN`, срабатывает fallback.
3. **Cascade 429 & CLI Stderr Quota Exhaustion:** эмуляция вывода `"Error: you have reached your 3-hour limit, try again in 45 minutes"` в ConPTY -> парсер переводит окно подписки в `100%`, CB в `OPEN` на 45 минут, оркестратор предлагает переназначить задачу другому агенту.
4. **Infinite Self-Heal Prevention:** воркер 3 раза подряд возвращает падающий тест -> после 3-й попытки задача жёстко переходит в `ESCALATED` (не зависает в бесконечном цикле сжигания токенов).
5. **Browser Extension Disconnect Mid-Handoff:** закрытие WS соединения расширением после `INJECTED` -> восстановление сессии при переподключении через `handoff_sessions` в SQLite и REST submission.

---

## 2. Наблюдаемость, логирование и метрики

### 2.1. Структурированное логирование (JSONL + Secret Redaction)
- Все компоненты backend пишут логи в `%LOCALAPPDATA%\OmniAIHub\logs\hub-YYYY-MM-DD.jsonl` (ротация по размеру 20 МБ, хранение последних 14 дней).
- Каждая запись содержит обязательные поля: `ts`, `level`, `logger`, `trace_id`, `run_id` / `conversation_id`, `provider_id`, `event`, `duration_ms`, `msg`.
- **Обязательный фильтр:** ни одна строка не попадает в файл или консоль без пропуска через `SecretRedactor`.

### 2.2. Диагностический пакет (Support / Debug Bundle)
В UI предусмотрена кнопка *«Собрать диагностику»*, формирующая ZIP-архив из:
- последних 1000 строк redacted-логов;
- состояния таблиц `circuit_breakers`, `quota_buckets`, `providers` (без ключей);
- версий Python, Git, Tauri, `sqlite-vec`, ОС Windows 11;
- сводки ошибок Verification Gate.

---

## 3. Локальный LLMOps (Метрики качества и стоимости)

Все данные для локального LLMOps агрегируются из таблиц `routing_receipts`, `usage_ledger`, `orchestrator_runs`, `pipeline_runs`:

| Метрика | Как считается | Зачем нужна пользователю |
| :--- | :--- | :--- |
| **Triage Latency (P50 / P95)** | Время от запроса до выдачи `chat.receipt` | Контроль цели `< 500 мс` на маршрутизацию |
| **Escalation Rate (%)** | Доля `routing_receipts`, на которые нажали *«Эскалировать»*, по каждой из 25 категорий | Показывает, где экономная модель (`cheap_api`/`local_free`) не справляется и стоит повысить базовый порог в `routing-matrix.yaml` |
| **First-Pass Verification Rate (%)** | Доля задач Оркестратора кода, прошедших Verification Gate с `attempt == 1` | Оценка качества конкретных CLI-агентов (Codex vs Kimi Code vs Freebuff) и качества `AGENTS.md` |
| **Fallback & Circuit Trip Count** | Число срабатываний `OPEN` и переключений по провайдерам/прокси | Выявление нестабильных прокси и перегруженных подписок |
| **Cost per Category & Savings** | Сумма расходов в USD/RUB по категориям + оценочная экономия от маршрутизации в `local_free` / `subscription` | Финансовый контроль личного бюджета ИИ |
