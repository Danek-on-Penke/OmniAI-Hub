# 10. Дорожная карта реализации (Implementation Roadmap: Этапы 0–5)

## 1. Общая последовательность этапов

Реализация OmniAI Hub разбита на 6 инкрементальных этапов (0–5). Переход к следующему этапу разрешён только после выполнения всех критериев приёмки (**Definition of Done**) текущего этапа.

```mermaid
gantt
    title Дорожная карта реализации OmniAI Hub
    dateFormat  X
    axisFormat %s

    section Этап 0: Каркас и Контракты
    Инфраструктура, Конфиг, БД WAL, Keyring, Redactor :e0, 0, 2

    section Этап 1: Ядро шлюза и Контур A/B
    FastAPI Auth/Origin, Direct API + Ollama + Proxy/Geo-Drift :e1, 2, 5

    section Этап 2: Роутер, Квоты и Память
    Triage + Rule Engine, Quotas + CB, Obsidian RAG + MCP + Skills :e2, 5, 9

    section Этап 3: UI/UX и Tauri Desktop
    React SPA (Chat/Quotas/Memory), Tauri v2 Tray + Alt+Space :e3, 9, 13

    section Этап 4: Оркестратор кода (Контур C)
    DAG Planner, git worktree, ConPTY pywinpty, Verification Gate, UI Cockpit :e4, 13, 18

    section Этап 5: Handoff (Контур D) и Пайплайны
    MV3 Browser Extension, 5 Multimodal Pipelines, LLMOps & Chaos QA :e5, 18, 23
```

---

## 2. Детальный план по этапам и критерии приёмки (DoD)

### Этап 0. Фундамент, конфигурация, БД и безопасность ядра
**Задачи:**
1. Развернуть структуру Python-проекта (`backend/`), React-проекта (`frontend/`) и Tauri v2 (`desktop/`) согласно `AGENTS.md`.
2. Реализовать загрузчик конфигурации с иерархией приоритетов (`CLI -> ENV -> config.yaml -> defaults`) для `OMNIAI_HOST`, `OMNIAI_PORT`, `OMNIAI_DATA_DIR`, `OMNIAI_WORKTREE_DIR`, `OMNIAI_ARTIFACTS_DIR`, `OMNIAI_MODE`.
3. Поднять инициализатор SQLite (WAL mode) по `schemas/database.sql` с подключением `FTS5` и `sqlite-vec` + проверкой триггеров неизменяемости `audit_logs`.
4. Реализовать `SecretVault` поверх Windows `keyring`, `SecretRedactor` и `SafePathResolver` (полная защита от Win32 Path Traversal).
5. Сгенерировать Pydantic v2 модели строго по `schemas/*.schema.json`.

**Definition of Done (Этап 0):**
- База `omniai_hub.db` создаётся с нуля на Windows 11 со всеми таблицами, индексами и триггерами; попытка `UPDATE/DELETE` на `audit_logs` падает с исключением SQLite.
- Unit-тесты `SafePathResolver` (Win32 ADS, `\\?\`, UNC, `CON/NUL`, traversal) и `SecretRedactor` проходят на 100%.

---

### Этап 1. Локальный шлюз, Контур A (`direct_api`), Контур B (`local_runtime`) и Proxy Isolation
**Задачи:**
1. Реализовать FastAPI Gateway (`127.0.0.1:18470`) с генерацией `per-boot` Bearer-токена, `Host` header check и `Origin` check (`dev`: `localhost:5173`, `prod`: `tauri://localhost`, `http(s)://tauri.localhost`, `chrome-extension://<id>`).
2. Реализовать Per-Provider Proxy Manager (`DIRECT`, `STATIC_PINNED_PROXY`, `PROXY_POOL` на `socks5h://` через `httpx`) и `GeoDriftChecker`.
3. Реализовать адаптеры **Контура A** (LiteLLM + прямой `httpx` для OpenAI, Kimi, DeepSeek, Qwen, Gemini, GigaChat, OpenRouter, Perplexity) и **Контура B** (Ollama / LM Studio health-probe + streaming).
4. Подключить структурированное JSONL-логирование с обязательным прохождением через `SecretRedactor`.

**Definition of Done (Этап 1):**
- Запрос без токена или с неразрешённым `Origin` (например, `https://evil.com`) получает `401`/`403` и пишется в `audit_logs`.
- Интеграционный тест подтверждает: РФ-провайдер идёт `DIRECT`, чувствительный `STATIC_PINNED_PROXY` блокируется со статусом `GEO_BLOCKED` до отправки запроса при несовпадении страны egress IP.

---

### Этап 2. Семантический роутер, квоты, Circuit Breaker, Obsidian RAG, MCP и Skills
**Задачи:**
1. Реализовать двухступенчатый маршрутизатор: Triage Engine (`triage-output.schema.json`, таймаут 1200 мс + heuristic fallback) -> детерминированный Rule Engine -> `Routing Receipt` -> 1-клик эскалация.
2. Реализовать двухконтурный Quota Engine (`exact_api` в USD/RUB + `heuristic_window` 3ч/24ч/30д + ручная калибровка) и машину состояний Circuit Breaker (`CLOSED` / `OPEN` / `HALF_OPEN`).
3. Реализовать индексатор Obsidian Vault (`watchdog` с Windows debounce 750 мс, парсинг frontmatter/wikilinks, heading chunking, `FTS5` + `sqlite-vec` + RRF ranker).
4. Реализовать систему скиллов (`.agents/skills/**/SKILL.md` с 3-фазным Progressive Disclosure) и двусторонний MCP (Client + Local MCP Server на `/mcp` и `stdio` proxy).

**Definition of Done (Этап 2):**
- Triage Engine классифицирует тестовый набор из 50 запросов (по всем 25 категориям) с валидным JSON по схеме и fallback при отключении классификатора.
- Гибридный поиск Obsidian находит заметки как по точному ключевому слову (рус./англ. через BM25), так и по смыслу (через `sqlite-vec`), выдавая цитаты `[[Note#Section]]`.
- Внешний MCP-клиент (например, тестовый скрипт/CLI) успешно вызывает `obsidian_search`, `project_context_get` и `skill_load`.

---

### Этап 3. Десктопная оболочка Tauri v2 и базовый Frontend UI
**Задачи:**
1. Собрать React + TypeScript + Vite + Tailwind каркас с Zustand + TanStack Query + WebSocket-клиентом.
2. Реализовать Экраны 1 (Единый чат с `@file`/`@obsidian`/`@skill`, стриминг, Routing Receipt, 1-клик эскалация), 2 (Дашборд провайдеров, квот, прокси и CB), 5 (Менеджер Obsidian/AGENTS.md/Skills/MCP) и 6 (Настройки, Keyring-ввод, Guardrails, Audit Log).
3. Реализовать оболочку Tauri v2 (`desktop/`): запуск FastAPI sidecar, передачу `per-boot` токена, иконку системного трея с бейджем pending approvals и глобальный Quick Launcher по `Alt+Space`.

**Definition of Done (Этап 3):**
- Tauri-приложение запускается на Windows 11, поднимает backend на `127.0.0.1`, отображает чат с Routing Receipt и сохраняет/редактирует ключи через `keyring` без утечки в конфиги.
- Хоткей `Alt+Space` вызывает Quick Launcher поверх других окон, позволяет задать вопрос и перейти в главный экран.

---

### Этап 4. Мультиагентный Оркестратор кода (Контур C — Zero-Collision)
**Задачи:**
1. Реализовать 3-уровневый Guardrails Engine (`AUTO_ALLOW`, `ASK_USER`, `HARD_DENY`) и систему `approval_requests` по WebSocket.
2. Реализовать `GitWorktreeManager` для Windows 11 (`core.longpaths`, `autocrlf=input`, короткий путь `%LOCALAPPDATA%\OmniAIHub\wt\`, prune осиротевших worktree, rollback snapshot).
3. Реализовать `ConPTYRunner` (`pywinpty`, `PYTHONUTF8=1`, Win32 Job Object `KILL_ON_JOB_CLOSE`, стриминг `pty.output`/`pty.input`/`pty.resize`, парсер лимитов в `stderr`).
4. Реализовать 4-фазный Оркестратор (DAG Planner + Zero-Collision validator `allowed_paths` + Contract Freeze + Verification Gate с до 3 попытками Self-Heal + исключительное обновление `AGENTS.md`).
5. Реализовать Экран 3 UI (React Flow DAG + `xterm.js` терминалы + Monaco Diff Viewer + кнопки Approve/Merge/Rollback).

**Definition of Done (Этап 4):**
- Реальный тестовый прогон из 2 параллельных задач в тестовом репозитории с разными CLI-агентами (например, Codex CLI + Kimi Code или mock-CLI в ConPTY) успешно проходит все 4 фазы без конфликтов, блокирует попытку воркера изменить чужой файл за пределами `allowed_paths`, прогоняет self-heal и чисто сливает изменения после подтверждения пользователя.

---

### Этап 5. Browser Smart-Handoff (Контур D), 5 Пайплайнов, LLMOps и Chaos QA
**Задачи:**
1. Реализовать Manifest V3 расширение Chrome / Yandex Browser (`extension/`): церемонию однократного сопряжения (`pairing_code` -> `client_secret` -> per-boot `handoff-token`), persistent WS-соединение, контент-адаптеры для Claude Free, Gamma, Алиса AI, Suno с плавающим оверлеем и clipboard-fallback.
2. Реализовать универсальный движок пайплайнов (`pipeline-manifest.schema.json`), `Artifact Store` и 5 встроенных пайплайнов (Авторский текст, Клон голоса с F5-TTS/XTTS/Fish Audio, Презентации Slidev/Marp/Gamma, Музыка Suno/Demucs, Deep Research -> Obsidian).
3. Реализовать Экран 4 UI (Студия пайплайнов + Галерея артефактов) и панель LLMOps-аналитики.
4. Выполнить полный набор Integration и Chaos-тестов (раздел 1.3 и 1.4 из [09_TESTING_AND_OBSERVABILITY.md](09_TESTING_AND_OBSERVABILITY.md)).

**Definition of Done (Этап 5):**
- Расширение браузера переживает перезапуск ПК и перезапуск backend без повторного ручного ввода токена, корректно вставляет промпт в активную вкладку и возвращает результат в Hub.
- Все 5 эталонных пайплайнов проходят end-to-end (с реальными локальными/API бэкендами или моками для недоступных ключей) и сохраняют артефакты.
- Все Unit, Contract, Integration и Chaos-тесты зелёные; сборка Tauri под Windows 11 успешна.

---

## 3. Матрица распределения реализации между ИИ-агентами

При запуске реализации через сам OmniAI Hub (или вручную через несколько CLI-агентов) рекомендуется следующее распределение без пересечения `allowed_paths`:

| Роль / Воркер | Рекомендуемый инструмент (Контур C/A) | Выделенные `allowed_paths` | Ключевые этапы |
| :--- | :--- | :--- | :--- |
| **Оркестратор / Планировщик** | **Antigravity / Kimi K3.1 Pro / GPT-6 Astra** | `AGENTS.md`, `schemas/*`, корневые манифесты, финальный merge | Фаза 1 и Фаза 4 каждого этапа |
| **Core & Security Worker** | **Codex CLI** (сильная точность в типах и безопасности) | `backend/app/core/**`, `backend/app/network/**`, `backend/tests/unit/test_security*` | Этапы 0, 1 |
| **Router & Providers Worker** | **Kimi Code CLI** или **DeepSeek / Codex** | `backend/app/router/**`, `backend/app/providers/**`, `backend/tests/unit/test_router*` | Этапы 1, 2 |
| **Memory & MCP Worker** | **Freebuff CLI** / **Gemini CLI** | `backend/app/memory/**`, `backend/tests/integration/test_obsidian*` | Этап 2 |
| **Orchestrator & ConPTY Worker** | **Codex CLI** / **Antigravity** | `backend/app/orchestrator/**`, `backend/tests/integration/test_worktree*` | Этап 4 |
| **Pipelines Worker** | **Kimi Code CLI** / **Gemini CLI** | `backend/app/pipelines/**`, `pipelines/**`, `backend/tests/unit/test_pipelines*` | Этап 5 |
| **Frontend UI Worker** | **Antigravity** / **Gemini CLI** / **Codex CLI** | `frontend/**` | Этапы 3, 4, 5 |
| **Desktop & Extension Worker** | **Codex CLI** (Rust/Tauri + MV3 TS) | `desktop/**`, `extension/**` | Этапы 3, 5 |
