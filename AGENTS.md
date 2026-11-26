# AGENTS.md — Главный архитектурный контракт OmniAI Hub

Этот документ является обязательным системным контрактом для всех ИИ-агентов разработки (Antigravity, Codex CLI, Kimi Code CLI, Freebuff CLI, Gemini CLI и др.) и разработчиков, работающих с репозиторием **OmniAI Hub**.

---

## 1. Назначение и границы проекта

**OmniAI Hub** — локальное десктопное приложение под **Windows 11**, объединяющее облачные API, локальные рантаймы, CLI-агентов кода и веб-инструменты без публичного API в единый интерфейс с маршрутизацией, учётом квот, памятью на базе Obsidian, двусторонним MCP и мультиагентным оркестратором.

### Ключевые инварианты архитектуры
1. **Local-First & Zero Telemetry:** все данные, индексы, история чатов и биллинг хранятся локально в SQLite (`%LOCALAPPDATA%\OmniAIHub\data\omniai_hub.db`, путь переопределяется). Исходящие запросы отправляются только к явно настроенным провайдерам и MCP-серверам.
2. **No Headless Scraping:** запрещено автоматизировать вход или работу в веб-сервисах без публичного API (Контур D) через Playwright/Selenium/Puppeteer. Используется строго расширение браузера (Manifest V3) с подтверждением пользователя (Smart-Handoff).
3. **Contract-First:** файлы в `schemas/` (`database.sql`, `openapi.yaml`, `*.schema.json`) являются единым источником истины (Single Source of Truth). Код обязан соответствовать схемам; изменение контрактов выполняется Оркестратором/Планировщиком до ветвления воркеров.
4. **Secret Safety:** ни один API-ключ, пароль прокси или токен сессии никогда не записывается в YAML/JSON-конфиги, SQLite, git-историю или логи. Допустимы только ссылки вида `keyring://<service>/<account>`.

---

## 2. Канонический словарь сущностей и идентификаторов

Все агенты, модули бэкенда, фронтенда, расширения браузера, SQL-таблицы, OpenAPI-маршруты и JSON-схемы обязаны использовать **строго указанные ниже идентификаторы** без синонимов и самовольных переименований.

### 2.1. Перечисления (Canonical Enums)

| Домен | Имя поля / типа | Допустимые значения (строго) |
| :--- | :--- | :--- |
| **Контур интеграции** | `contour` | `direct_api`, `local_runtime`, `cli_agent_bridge`, `web_handoff` |
| **Политика прокси** | `proxy_policy` | `DIRECT`, `STATIC_PINNED_PROXY`, `PROXY_POOL` |
| **Circuit Breaker** | `circuit_state` | `CLOSED`, `OPEN`, `HALF_OPEN` *(состояние `OPEN` с `cooldown_until > now` означает активный Cooldown)* |
| **Ценовой уровень** | `cost_tier` | `local_free`, `subscription`, `cheap_api`, `flagship_api` |
| **Режим исполнения** | `execution_mode` | `direct_chat`, `single_cli_agent`, `multi_agent_orchestrator`, `specialized_pipeline`, `web_handoff` |
| **Политика Guardrails** | `guardrail_decision` | `AUTO_ALLOW`, `ASK_USER`, `HARD_DENY` |
| **Здоровье провайдера** | `provider_health` | `HEALTHY`, `DEGRADED`, `UNAVAILABLE`, `GEO_BLOCKED` |
| **Режим учёта квоты** | `quota_mode` | `exact_api`, `heuristic_window`, `unlimited_local` |
| **Статус прогона оркестратора** | `orchestrator_run_status` | `PLANNING`, `AWAITING_PLAN_APPROVAL`, `CONTRACT_FREEZING`, `EXECUTING`, `VERIFYING`, `AWAITING_MERGE_APPROVAL`, `MERGING`, `COMPLETED`, `FAILED`, `ROLLED_BACK`, `CANCELLED` |
| **Статус узла DAG** | `dag_task_status` | `PENDING`, `BLOCKED`, `WORKTREE_READY`, `RUNNING`, `VERIFYING`, `SELF_HEALING`, `COMPLETED`, `FAILED`, `ESCALATED`, `SKIPPED` |
| **Статус пайплайна** | `pipeline_run_status` | `PENDING`, `RUNNING`, `AWAITING_HANDOFF`, `QUALITY_GATE_FAILED`, `COMPLETED`, `FAILED`, `CANCELLED` |
| **Статус Browser Handoff** | `handoff_session_status` | `CREATED`, `DISPATCHED`, `INJECTED`, `AWAITING_USER_ACTION`, `CAPTURED`, `COMPLETED`, `EXPIRED`, `CANCELLED`, `FAILED` |
| **Тип подтверждения (HITL)** | `approval_type` | `DAG_PLAN`, `GUARDRAIL_COMMAND`, `MERGE_WORKTREE`, `ESCALATION_OVERRIDE`, `HANDOFF_SUBMIT` |
| **Статус подтверждения** | `approval_status` | `PENDING`, `APPROVED`, `REJECTED`, `EXPIRED` |
| **Статус индекса Obsidian** | `obsidian_sync_status` | `IDLE`, `SCANNING`, `EMBEDDING`, `ERROR` |
| **Функциональный блок** | `block_id` | `"I"`, `"II"`, `"III"`, `"IV"`, `"V"`, `"VI"` |

### 2.2. Канонические `block_id`, `category_id` (1–25) и `category_slug`

| `block_id` | `block_slug` | `category_id` | `category_slug` |
| :--- | :--- | :---: | :--- |
| `I` | `text_knowledge_analytics` | `1` | `llm_reasoning_analytics` |
| `I` | `text_knowledge_analytics` | `2` | `deep_research_rag` |
| `I` | `text_knowledge_analytics` | `3` | `copywriting_editing_translation` |
| `I` | `text_knowledge_analytics` | `4` | `data_analysis_bi_sql` |
| `II` | `dev_devops_automation` | `5` | `coding_autonomous_agents` |
| `II` | `dev_devops_automation` | `6` | `vibe_coding_prototyping` |
| `II` | `dev_devops_automation` | `7` | `code_review_qa_devops_appsec` |
| `II` | `dev_devops_automation` | `8` | `workflow_orchestration_computer_use` |
| `III` | `graphics_design_video_3d` | `9` | `image_generation_nodes` |
| `III` | `graphics_design_video_3d` | `10` | `photo_editing_upscale_tryon` |
| `III` | `graphics_design_video_3d` | `11` | `video_generation_storyboard` |
| `III` | `graphics_design_video_3d` | `12` | `video_editing_avatars_dubbing` |
| `III` | `graphics_design_video_3d` | `13` | `3d_generation_textures_arch` |
| `III` | `graphics_design_video_3d` | `14` | `ui_ux_presentations_diagrams` |
| `IV` | `voice_speech_music` | `15` | `tts_voice_cloning_realtime` |
| `IV` | `voice_speech_music` | `16` | `music_sfx_mastering_stems` |
| `IV` | `voice_speech_music` | `17` | `stt_asr_meeting_summary` |
| `V` | `business_productivity_science` | `18` | `personal_productivity_notes_mail` |
| `V` | `business_productivity_science` | `19` | `marketing_seo_smm_sales` |
| `V` | `business_productivity_science` | `20` | `education_tutoring_stem` |
| `V` | `business_productivity_science` | `21` | `legal_finance_hr_career` |
| `V` | `business_productivity_science` | `22` | `health_psychology_fitness` |
| `VI` | `gamedev_cv_ai_infra` | `23` | `gamedev_assets_npc_narrative` |
| `VI` | `gamedev_cv_ai_infra` | `24` | `ocr_pdf_cv_robotics` |
| `VI` | `gamedev_cv_ai_infra` | `25` | `ai_infra_local_llmops` |

### 2.3. Канонические таблицы SQLite (`schemas/database.sql`)
`projects`, `proxy_profiles`, `providers`, `models`, `quota_buckets`, `circuit_breakers`, `conversations`, `messages`, `routing_receipts`, `orchestrator_runs`, `dag_tasks`, `worktrees`, `pipeline_runs`, `pipeline_artifacts`, `handoff_clients`, `handoff_sessions`, `obsidian_notes`, `obsidian_chunks`, `obsidian_chunks_fts`, `obsidian_chunks_vec`, `skills`, `mcp_servers`, `usage_ledger`, `approval_requests`, `audit_logs`.

---

## 3. Целевой стек и сетевые/системные параметры

- **Backend:** Python 3.12+, FastAPI, `uvicorn`, `asyncio`, `pydantic v2`, `aiosqlite`, `sqlite-vec`, `httpx[socks]`, `litellm`, `pywinpty`, `watchdog`, `keyring`, `mcp`.
- **Frontend:** React 18+, TypeScript 5+, Vite, Tailwind CSS, Zustand / TanStack Query, `@xyflow/react` (React Flow), `@monaco-editor/react`.
- **Desktop:** Tauri v2 (Rust), WebView2, tray icon, global shortcut `Alt+Space`, sidecar lifecycle management.
- **Browser Extension:** Chrome / Yandex Browser Manifest V3 (TypeScript -> bundled extension assets).
- **Локальный адрес и переопределение конфигурации:**
  - По умолчанию HTTP/WebSocket-шлюз слушает `127.0.0.1:18470`.
  - Корневая директория данных по умолчанию: `%LOCALAPPDATA%\OmniAIHub\`.
  - Все ключевые адреса и пути обязаны переопределяться в приоритете: `CLI flags` -> `Environment Variables` (`OMNIAI_HOST`, `OMNIAI_PORT`, `OMNIAI_DATA_DIR`, `OMNIAI_WORKTREE_DIR`, `OMNIAI_ARTIFACTS_DIR`, `OMNIAI_OBSIDIAN_VAULT`, `OMNIAI_MODE=dev|prod`) -> локальный `config.yaml` -> значения по умолчанию.
- **Политика `Origin` и аутентификации:**
  - Каждый запуск backend генерирует криптостойкий случайный `per-boot` Bearer-токен (256 бит).
  - В `prod`-режиме разрешены только `Origin`: `tauri://localhost`, `http://tauri.localhost`, `https://tauri.localhost` и `chrome-extension://<pinned_extension_id>`.
  - В `dev`-режиме дополнительно разрешены `http://localhost:5173` и `http://127.0.0.1:5173`.
  - Запросы без валидного `Authorization: Bearer <token>` или с чужим `Origin` отклоняются с `401` / `403`.

---

## 4. Границы модулей (Module Ownership)

| Директория | Ответственность | Кто может редактировать |
| :--- | :--- | :--- |
| `backend/app/core/` | Конфигурация, `keyring`, `SecretRedactor`, Guardrails, `audit_logs` | Один выделенный воркер или Оркестратор на фазе контрактов |
| `backend/app/network/` | Per-provider proxy client, Geo-Drift detector, DNS-leak guard | Изолированный воркер сетевого слоя |
| `backend/app/providers/` | Адаптеры контуров A/B/C/D, реестр моделей, Circuit Breaker, квоты | Воркеры провайдеров (по одному адаптеру на воркера при параллелизме) |
| `backend/app/router/` | Triage Engine, Rule Engine, Routing Receipt | Воркер маршрутизации |
| `backend/app/memory/` | Obsidian `watchdog`, RRF (`sqlite-vec` + `FTS5`), MCP Client/Server, Skills loader | Воркер памяти и MCP |
| `backend/app/orchestrator/` | DAG Planner, `git worktree` manager, ConPTY Runner, Verification Gate | Воркер оркестратора |
| `backend/app/pipelines/` | Универсальный раннер пайплайнов, 7 шаблонов пайплайнов (и алиасы), `ArtifactStoreService`, офлайн `MockPipelineRunner` | Воркеры пайплайнов |
| `backend/app/handoff/` | Smart-Handoff брокер Контура D (`pairing_code`, HMAC-SHA256 аутентификация, `HandoffScopedAuth`, клиппинг в Obsidian/Чат/Пайплайн) | Интеграционный воркер / воркер Контура D |
| `backend/app/api/` | FastAPI роуты и WebSocket hub строго по `openapi.yaml` и `ws-events.schema.json` | Интеграционный воркер после заморозки контрактов |
| `frontend/` | SPA-интерфейс (5 основных экранов: Чат, Память, Оркестратор, Пайплайны, Аналитика + SettingsModal с Pairing UI) | Frontend-воркеры с непересекающимися `pages/` или `features/` |
| `desktop/` | Tauri v2 оболочка, трей, `Alt+Space` *(отложено: требует установки Rust/Cargo)* | Desktop-воркер |
| `extension/` | Manifest V3 расширение Chrome/Yandex для контура D (`dist/` собирается через esbuild) | Extension-воркер |
| `schemas/`, `configs/`, `AGENTS.md`, `pyproject.toml`, `package.json` | **Shared Contract & Root Files** | **ТОЛЬКО Оркестратор / Фаза планирования до старта worktree.** Воркерам запрещено менять эти файлы! |
| `.hub/reports/` | Отчёты воркеров `task-<id>.md` | Каждый воркер пишет строго в свой `.hub/reports/task-<task_id>.md` |

---

## 5. Протокол работы ИИ-агентов (Zero-Collision Rules)

1. **Запрет выхода за `allowed_paths`:** агент имеет право создавать, изменять и удалять файлы исключительно в пределах списка `allowed_paths`, указанного в его задании (`dag-plan.schema.json`). Нарушение проверяется автоматически командой `git diff --name-only` на этапе Verification Gate и ведёт к отклонению задачи.
2. **Запрет редактирования shared-файлов:** воркер не имеет права изменять `AGENTS.md`, `schemas/*`, корневые манифесты зависимостей (`pyproject.toml`, `package.json`, `Cargo.toml`) и существующие миграции БД. Если для выполнения задачи не хватает зависимости или поля в схеме, воркер **останавливается**, описывает запрос в `.hub/reports/task-<id>.md` (секция `BLOCKERS`) и передаёт управление Оркестратору.
3. **Изоляция через `git worktree`:** все задачи сложности `3–5` исполняются в отдельном `git worktree` и отдельной ветке `hub/run-<run_id>/task-<task_id>`. Прямые коммиты в `main` запрещены.
4. **Отчётность:** по завершении работы каждый воркер обязан создать или обновить файл `.hub/reports/task-<task_id>.md` со следующими секциями: `Summary`, `Changed Files`, `Checks Executed & Results`, `Contract/Schema Impact`, `Known Limitations / Blockers`.
5. **Обновление `AGENTS.md`:** только Оркестратор после успешного прохождения Verification Gate и мёржа в целевую ветку вправе обновлять `AGENTS.md` (фиксация новых модулей, команд и архитектурных инвариантов).
6. **Progressive Disclosure для скиллов:** при старте задачи агент загружает только заголовок скилла; полное тело `SKILL.md` и вложенные `references/` / `scripts/` подтягиваются только для активированных в `triage-output` скиллов.

---

## 6. Специфические правила Windows 11

Любой код и команды в этом проекте обязаны учитывать особенности **Windows 11**:
- **Кодировка:** для всех дочерних процессов и ConPTY принудительно выставляются `PYTHONUTF8=1`, `PYTHONIOENCODING=utf-8`, `LC_ALL=C.UTF-8` (если поддерживается) и кодовая страница `65001` (`chcp 65001` в ConPTY-сессии, где это применимо), чтобы исключить поломку кириллицы (`cp1251` / `cp866`).
- **Окончания строк и длинные пути:** при инициализации и проверке репозитория/worktree в Git принудительно контролируются `core.longpaths=true` и `core.autocrlf=input` (конфиги и исходники не должны засоряться `CRLF`-диффами).
- **Лимит `MAX_PATH`:** рабочие деревья `git worktree` размещаются в короткой директории `%LOCALAPPDATA%\OmniAIHub\wt\<short_run_id>\<short_task_id>` (переопределяется через `OMNIAI_WORKTREE_DIR`), чтобы суммарный путь с глубокими `node_modules` или `venv` оставался безопасным.
- **Блокировки файлов Win32:** на Windows нельзя удалять открытые файлы и директории (SQLite WAL, процессы CLI-агентов). Завершение воркера обязано убивать всё дерево процессов через Windows **Job Object** (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) до вызова `git worktree remove --force`.
- **Пути и Path Traversal:** все пути канонизируются через `Path.resolve(strict=False)`, сравниваются case-insensitive с проверкой `is_relative_to`, блокируются `\\?\`, `\\.\`, UNC-пути (`\\server\share`), NTFS Alternate Data Streams (`file.txt:stream`), зарезервированные имена (`CON`, `PRN`, `AUX`, `NUL`, `COM1..9`, `LPT1..9`) и несанкционированные symlink/junction.

---

## 7. Команды проверок и сборки (Этапы 0–5, `v0.5.0`)

> Статус: **Этапы 0–5 реализованы и верифицированы** (FastAPI шлюз, Obsidian RAG + MCP, Аналитика и Аудит, Мультиагентный Оркестратор, Мультимодальные пайплайны + 7 шаблонов, MV3-расширение и SPA-интерфейс). Сборка нативной обёртки `desktop/` (Tauri v2 / Rust) остаётся отложенной на окружениях без установленного тулчейна Rust/Cargo.

- **Backend (Python):**
  - Линтинг и типы: `backend\.venv\Scripts\ruff.exe check backend/` и `backend\.venv\Scripts\mypy.exe backend/app --config-file backend/pyproject.toml`
  - Тесты: `backend\.venv\Scripts\pytest.exe backend/tests -c backend/pyproject.toml -q`
- **Browser Extension (MV3):**
  - Типы и сборка (`extension/dist/`): `npm.cmd --prefix extension run typecheck` и `npm.cmd --prefix extension run build`
- **Frontend (TypeScript/React):**
  - Типы, линтинг и сборка: `npm.cmd --prefix frontend run typecheck`, `npm.cmd --prefix frontend run lint`, `npm.cmd --prefix frontend run build`
- **Desktop (Tauri v2 / Rust — при наличии Cargo):**
  - Проверка и тесты: `cargo check --manifest-path desktop/src-tauri/Cargo.toml` и `cargo test --manifest-path desktop/src-tauri/Cargo.toml`
- **Сверка с дорожной картой:** порядок внедрения и критерии приёмки зафиксированы в [10_IMPLEMENTATION_ROADMAP.md](docs/architecture/10_IMPLEMENTATION_ROADMAP.md).
