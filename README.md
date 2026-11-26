# OmniAI Hub

**OmniAI Hub** — локальный десктопный агрегатор, маршрутизатор и мультиагентный оркестратор ИИ-инструментов для личного использования под **Windows 11** (разработка ПО, исследования и учёба, работа с текстом, мультимедиа, автоматизация и локальный LLMOps).

> **Статус репозитория:** `Этапы 0–5 реализованы (v0.5.0)`.
> Полностью реализованы и верифицированы:
> - **Этапы 0–1 (MVP):** конфигурация, SQLite WAL + `sqlite-vec` + `FTS5`, `SecretVault` (`keyring`) / `SecretRedactor` / `SafePathResolver`, локальный FastAPI/WebSocket шлюз (`127.0.0.1:18470`), per-provider изоляция прокси + Geo-Drift Protection, Контур A (`direct_api`) + Контур B (`local_runtime` / Ollama) + встроенный офлайн `mock` провайдер, `usage_ledger`, Circuit Breaker и тёмный React-интерфейс.
> - **Этап 2:** двухуровневый Triage Engine (6 блоков / 25 категорий) + Rule Engine + Routing Receipt с эскалацией, локальный Obsidian RAG (`watchdog` + `sqlite-vec` + `FTS5` + RRF), прогрессивные скиллы `.agents/skills/**/SKILL.md` и двусторонний MCP (Client + Local MCP Server с HITL).
> - **Этап 3:** экран «Аналитика и Аудит», контроль квот и неизменяемая хэш-цепочка аудита (`/api/v1/audit/verify-chain`). *(Десктопная оболочка `desktop/` на Tauri v2 отложена до установки Rust/Cargo на рабочей машине; основной интерфейс работает как локальное веб-приложение + браузерное расширение).*
> - **Этап 4:** мультиагентный Оркестратор кода (DAG-планировщик, Contract Freeze, HITL-подтверждение плана и мёржа, изоляция через `git worktree`, Windows ConPTY `pywinpty` с UTF-8 / `chcp 65001`, Verification Gate и самоисправление).
> - **Этап 5:** движок мультимодальных пайплайнов (`backend/app/pipelines/`), `ArtifactStoreService`, 7 декларативных шаблонов в `pipelines/`, 100% офлайн-детерминированный `MockPipelineRunner` (плюс адаптерные интерфейсы для `Slidev/Marp`, `GigaAM/Faster-Whisper`, `F5-TTS/XTTS`, `ComfyUI`, `ElevenLabs/Suno`), браузерное расширение Manifest V3 (`extension/`) с Smart-Handoff брокером (`backend/app/handoff/`) и экран **«Пайплайны и Артефакты»**.
>
> Подробные критерии этапов описаны в [Дорожной карте реализации](docs/architecture/10_IMPLEMENTATION_ROADMAP.md).

---

## Ключевые возможности архитектуры

1. **Четырёхконтурная интеграция (Anti-Ban by Design):**
   - **Контур A (`direct_api`)** — прямые облачные API и агрегаторы (OpenAI, Moonshot/Kimi, DeepSeek, Qwen, Gemini, GigaChat, Mistral, Perplexity, OpenRouter, Fal.ai, Replicate, Fish Audio, ElevenLabs, Exa, Tavily).
   - **Контур B (`local_runtime`)** — локальные серверы инференса и генерации на ПК пользователя (Ollama, LM Studio, ComfyUI API, F5-TTS/XTTS-v2, Faster-Whisper/GigaAM, Slidev/Marp CLI).
   - **Контур C (`cli_agent_bridge`)** — официальные CLI-агенты (Codex CLI, Kimi Code CLI, Gemini CLI, Freebuff CLI, Aider, OpenCode, интеграция с Antigravity) через Windows ConPTY (`pywinpty`).
   - **Контур D (`web_handoff`)** — безопасный Smart-Handoff для веб-сервисов без публичного API (Claude Free, Gamma, Алиса AI, Suno) строго через локальное расширение Chrome / Yandex Browser (Manifest V3) без headless-скрапинга.
2. **Полный функциональный охват:** 6 блоков и 25 категорий ИИ-задач.
3. **Интеллектуальная маршрутизация и контроль расходов:** двухступенчатый Triage Engine (локальный/быстрый классификатор `<500 мс` -> детерминированный Rule Engine), Routing Receipt в UI с 1-клик эскалацией, двухконтурные квоты (точный API-биллинг в USD/RUB + эвристика подписок), Circuit Breaker и Fallback-цепочки.
4. **Мультиагентный оркестратор кода без коллизий:** 4-фазный цикл (`Planner + Contract Freeze + HITL` -> `git worktree` -> `Windows ConPTY Runner` -> `Verification Gate` с проверкой `allowed_paths`, тестами и до 3 итераций самоисправления).
5. **Единая долговременная и проектная память:** чёткое разделение `AGENTS.md` (уровень проекта), локального Git-контролируемого **Obsidian Vault** (гибридный RAG `sqlite-vec` + `FTS5` с RRF), двустороннего **MCP** и модульных скиллов `.agents/skills/**/SKILL.md` с принципом Progressive Disclosure.
6. **Per-Provider Proxy Isolation & Windows 11 Security:** изолированные политики сети (`DIRECT`, `STATIC_PINNED_PROXY`, `PROXY_POOL`), защита от Geo-Drift, секреты в Windows Credential Manager (`keyring`), Secret Redaction Middleware, 3-уровневый Guardrails (`AUTO_ALLOW`, `ASK_USER`, `HARD_DENY`) и неизменяемый Audit Log.

---

## Целевой технологический стек

| Слой | Технологии | Назначение |
| :--- | :--- | :--- |
| **Desktop Shell** | Tauri v2 (Rust + WebView2) | Лёгкое десктопное окно, системный трей, глобальный хоткей `Alt+Space`, запуск локального backend sidecar |
| **Frontend UI** | React + TypeScript + Vite + Tailwind CSS + React Flow + Monaco | Единый чат, DAG-визуализатор, живые PTY-консоли, Diff-ревью, студия пайплайнов |
| **Backend Core** | Python 3.12+ (FastAPI + asyncio + uvicorn) | Локальный HTTP/WebSocket-шлюз (`127.0.0.1:18470` по умолчанию), оркестратор, пайплайны, Smart-Handoff, MCP |
| **Storage & Search** | SQLite (WAL) + `sqlite-vec` (`vec0`) + `FTS5` (BM25 + RRF) | Состояние системы, биллинг, аудит и гибридный RAG-поиск по Obsidian |
| **LLM & HTTP Gateway** | LiteLLM SDK + `httpx` (SOCKS5/HTTP proxy transport) | Унифицированный шлюз к API с per-provider изоляцией прокси |
| **Secrets** | Windows Credential Manager (`keyring`) | Хранение API-ключей, proxy credentials, OAuth/handoff-секретов вне файлов конфига |
| **Terminal Bridge** | Windows ConPTY (`pywinpty`) | Полноценный интерактивный PTY-мост для CLI-агентов с принудительным UTF-8 |
| **Browser Bridge** | Chrome / Yandex Browser Extension (Manifest V3) | Безопасный Smart-Handoff для контура D через Content Scripts + paired WebSocket |

---

## Карта документации

### 1. Контракты агентов и обзор
- [AGENTS.md](AGENTS.md) — **Главный контракт для всех ИИ-агентов разработки** (канонический словарь, ownership, запреты, правила Windows 11, команды проверок).
- [00_SYSTEM_OVERVIEW.md](docs/architecture/00_SYSTEM_OVERVIEW.md) — C4-диаграммы, 6-слойная архитектура, потоки данных, локальный транспорт и переопределяемые пути/порты.
- [01_TAXONOMY_AND_PROVIDERS.md](docs/architecture/01_TAXONOMY_AND_PROVIDERS.md) — Полная матрица 6 блоков / 25 категорий ИИ-задач, 4 контура интеграции и модель метаданных провайдеров.

### 2. Архитектура подсистем
- [02_ROUTING_AND_QUOTA_ENGINE.md](docs/architecture/02_ROUTING_AND_QUOTA_ENGINE.md) — Triage Engine, Rule Engine, Routing Receipt, квоты, биллинг, Circuit Breaker и Fallback.
- [03_MEMORY_OBSIDIAN_MCP_SKILLS.md](docs/architecture/03_MEMORY_OBSIDIAN_MCP_SKILLS.md) — Двухуровневая память, Obsidian RAG, двусторонний MCP и Progressive Disclosure для `SKILL.md`.
- [04_CODE_ORCHESTRATOR_SPEC.md](docs/architecture/04_CODE_ORCHESTRATOR_SPEC.md) — 4-фазный цикл оркестрации, DAG-планировщик, `git worktree`, ConPTY Runner (Windows 11) и Verification Gate.
- [05_MULTIMODAL_PIPELINES.md](docs/architecture/05_MULTIMODAL_PIPELINES.md) — Универсальный движок пайплайнов и мультимодальные шаблоны (`pipelines/*/pipeline.yaml`).
- [06_NETWORK_PROXY_SECURITY.md](docs/architecture/06_NETWORK_PROXY_SECURITY.md) — Per-provider прокси, Geo-Drift Protection, `keyring`, Secret Redaction, Guardrails, Path Traversal на Windows и Audit Log.
- [07_BROWSER_HANDOFF_PROTOCOL.md](docs/architecture/07_BROWSER_HANDOFF_PROTOCOL.md) — Протокол первичного сопряжения и обмена `Backend <-> MV3 Extension`.
- [08_UI_UX_ARCHITECTURE.md](docs/architecture/08_UI_UX_ARCHITECTURE.md) — 6 экранов интерфейса, WebSocket-UX, state management и Tauri v2 интеграция.
- [09_TESTING_AND_OBSERVABILITY.md](docs/architecture/09_TESTING_AND_OBSERVABILITY.md) — Стратегия тестирования (Unit/Contract/Integration/Chaos), логи, метрики и локальный LLMOps.
- [10_IMPLEMENTATION_ROADMAP.md](docs/architecture/10_IMPLEMENTATION_ROADMAP.md) — Поэтапный план реализации (Этапы 0–5), DoD и распределение работы между ИИ-агентами.

### 3. Архитектурные решения (ADR)
- [ADR-001](docs/adr/ADR-001-local-first-stack.md) — Локальный стек (FastAPI + React + Tauri v2 + SQLite)
- [ADR-002](docs/adr/ADR-002-four-contour-integration.md) — Четыре контура интеграции и отказ от headless-скрапинга
- [ADR-003](docs/adr/ADR-003-git-worktree-isolation.md) — Изоляция кодинг-агентов через `git worktree` + `allowed_paths`
- [ADR-004](docs/adr/ADR-004-windows-conpty-bridge.md) — Windows ConPTY (`pywinpty`) и UTF-8 политика
- [ADR-005](docs/adr/ADR-005-per-provider-proxy.md) — Изоляция прокси на уровне провайдера вместо глобального VPN
- [ADR-006](docs/adr/ADR-006-obsidian-mcp-separation.md) — Разделение `AGENTS.md` и Obsidian Vault + двусторонний MCP
- [ADR-007](docs/adr/ADR-007-progressive-skills.md) — Стандарт `.agents/skills/**/SKILL.md` и Progressive Disclosure

### 4. Машиночитаемые контракты, конфигурации и скиллы
- База данных: [schemas/database.sql](schemas/database.sql)
- REST API: [schemas/openapi.yaml](schemas/openapi.yaml)
- JSON Schema контракты: [ws-events](schemas/ws-events.schema.json), [providers](schemas/providers.schema.json), [routing-matrix](schemas/routing-matrix.schema.json), [triage-output](schemas/triage-output.schema.json), [dag-plan](schemas/dag-plan.schema.json), [pipeline-manifest](schemas/pipeline-manifest.schema.json)
- Эталонные конфигурации: [providers.example.yaml](configs/providers.example.yaml), [routing-matrix.example.yaml](configs/routing-matrix.example.yaml), [guardrails.example.yaml](configs/guardrails.example.yaml)
- Скиллы: [шаблон скилла](.agents/skills/_template/SKILL.md), [мета-скилл поставки фич](.agents/skills/meta-feature-delivery/SKILL.md)

---

## Целевая структура директорий репозитория

```text
/
├── README.md
├── AGENTS.md
├── backend/                     # Python 3.12+ (FastAPI, Router, Memory, Orchestrator, Pipelines, Handoff)
├── frontend/                    # React + TypeScript + Vite + Tailwind (Чат, Память, Оркестратор, Пайплайны, Аналитика)
├── desktop/                     # Tauri v2 (отложено: требует установки Rust / Cargo)
├── extension/                   # Chrome / Yandex Browser Extension (Manifest V3 для контура D)
├── pipelines/                   # 7 декларативных YAML-пайплайнов (и алиасы)
├── configs/                     # Эталонные конфигурации провайдеров, маршрутизации и guardrails
├── schemas/                     # SQLite DDL, OpenAPI 3.1 и JSON Schema (Draft 2020-12)
├── docs/
│   ├── architecture/            # Спецификации всех 11 системных разделов (00..10)
│   └── adr/                     # Architectural Decision Records (ADR-001..ADR-007)
├── .agents/
│   └── skills/                  # Скиллы в формате Progressive Disclosure (SKILL.md)
└── .hub/
    └── reports/                 # Отчёты воркеров оркестратора (task-<id>.md)
```

---

## Быстрый старт и локальный запуск MVP (Windows 11)

### 1. Первичная настройка окружения
Требуются **Python 3.12+** (рекомендуется через `uv`), **Node.js 20+** (`npm.cmd`) и **Git**.

```powershell
# 1. Backend: виртуальное окружение на Python 3.12 и зависимости
uv venv backend\.venv --python 3.12
uv pip install --python backend\.venv\Scripts\python.exe -e "backend[dev]"

# 2. Frontend: зависимости Node.js (используйте npm.cmd, если ExecutionPolicy блокирует npm.ps1)
npm.cmd --prefix frontend install
```

### 2. Конфигурация провайдеров и API-ключей
1. Скопируйте эталонный реестр провайдеров (файл `configs/providers.yaml` уже добавлен в `.gitignore`):
   ```powershell
   Copy-Item configs\providers.example.yaml configs\providers.yaml
   ```
   При необходимости настройте профили прокси (`DIRECT`, `STATIC_PINNED_PROXY`, `PROXY_POOL`) и `fx_usd_rub`. Секреты в YAML писать **запрещено** — там хранятся только ссылки `keyring://OmniAIHub/...`.
2. Запустите единый dev-стенд одной командой:
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\dev.ps1
   ```
   Скрипт поднимет Backend (`http://127.0.0.1:18470`, `OMNIAI_MODE=dev`, встроенный `mock` провайдер включён) и Frontend (`http://localhost:5173`), автоматически передаст `per-boot` токен через dev-bridge Vite и корректно остановит оба дерева процессов по `Ctrl+C`.
3. Для добавления реальных API-ключей откройте в интерфейсе **Настройки -> Провайдеры и ключи**, вставьте ключ и нажмите **«Сохранить в Keyring»** (ключ сохраняется в Windows Credential Manager, не возвращается в UI и не попадает в SQLite/логи), затем нажмите **«Проверить соединение / Прокси»**.

### 3. Реализованные мультимодальные пайплайны (`pipelines/`)
Все 7 шаблонов работают 100% офлайн и без облачных ключей через встроенный детерминированный `MockPipelineRunner` (при наличии локальных рендереров или API-ключей адаптерный слой переключается на целевые движки):

| `pipeline_id` | Категория | Локальный режим | Выходной артефакт | Примечание |
| :--- | :---: | :---: | :---: | :--- |
| `slides_deck` | 14 | `true` | `html` / `markdown` / `pdf` | Алиас: `presentations_builder` (Marp/Slidev или Gamma Handoff) |
| `tts_voiceover` | 15 | `true` | `audio` (`.wav`) | Алиас: `voice_clone_tts` (F5-TTS / Fish Audio / офлайн WAV) |
| `audio_transcribe_to_md` | 17 | `true` | `markdown` | Принимает `source_artifact_id` (`.wav`) или синтезирует демо-запись |
| `media_storyboard` | 11 | `false` | `image` (`.svg`) / `json` | Сценарий и SVG-кадры раскадровки |
| `author_style_text` | 3 | `true` | `markdown` | Извлечение стиля из Obsidian + Anti-Cliché Critic |
| `music_audio_studio` | 16 | `false` | `audio` (`.wav`) | Генерация аудиодорожки / стем-описания или Suno Handoff |
| `deep_research_obsidian` | 2 | `true` | `markdown` | Многошаговый обзор и сохранение результата в Obsidian Vault |

### 4. Сборка и подключение браузерного расширения MV3 (`extension/`)
Расширение использует уже установленные инструменты из `frontend/node_modules` (TypeScript + esbuild) и **не требует** отдельного `npm install` в `extension/`:

```powershell
# Проверка типов и сборка бандлов в extension/dist/
npm.cmd --prefix extension run typecheck
npm.cmd --prefix extension run build
```

Загрузка в **Google Chrome** или **Яндекс Браузер**:
1. Откройте `chrome://extensions` (или `browser://extensions`) и включите **Режим разработчика**.
2. Нажмите **«Загрузить распакованное расширение»** и выберите папку `extension/` в корне репозитория.
3. Откройте веб-интерфейс OmniAI Hub -> **Настройки -> Расширение (Контур D)** и нажмите **«Сгенерировать pairing code»** (код действует 60 секунд).
4. Откройте popup-окно расширения, убедитесь что порт равен `18470`, вставьте `pairing_code` и нажмите **«Сопрячь расширение»**. После перезапуска браузера или бэкенда расширение автоматически обновляет `handoff_bearer_token` по HMAC-SHA256.

### 5. Проверки качества и тесты
```powershell
# Backend (ruff, mypy, pytest)
backend\.venv\Scripts\ruff.exe check backend/
backend\.venv\Scripts\mypy.exe backend/app --config-file backend/pyproject.toml
backend\.venv\Scripts\pytest.exe backend/tests -c backend/pyproject.toml -q

# Browser Extension MV3 (typecheck, bundle build)
npm.cmd --prefix extension run typecheck
npm.cmd --prefix extension run build

# Frontend (typecheck, lint, production build)
npm.cmd --prefix frontend run typecheck
npm.cmd --prefix frontend run lint
npm.cmd --prefix frontend run build
```

---

## Контракты для разработчиков и ИИ-агентов

1. **Прочитайте** [AGENTS.md](AGENTS.md) и зафиксируйте канонический словарь идентификаторов и правила границ модулей.
2. **Изучите** [00_SYSTEM_OVERVIEW.md](docs/architecture/00_SYSTEM_OVERVIEW.md) и [10_IMPLEMENTATION_ROADMAP.md](docs/architecture/10_IMPLEMENTATION_ROADMAP.md) для понимания очередности этапов (Этап 0 -> Этап 5).
3. **Генерируйте типы и валидаторы** строго из каталога `schemas/` — любая схема из `schemas/*.schema.json`, `schemas/openapi.yaml` и `schemas/database.sql` является первичным контрактом истины.
4. **При работе в мультиагентном режиме** соблюдайте правило Zero-Collision: каждый воркер редактирует только свои `allowed_paths` в выделенном `git worktree` и пишет отчёт в `.hub/reports/task-<id>.md`.
