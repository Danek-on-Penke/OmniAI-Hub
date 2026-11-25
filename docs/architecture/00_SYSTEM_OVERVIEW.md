# 00. Обзор системы и сквозная архитектура (System Overview)

## 1. Назначение и архитектурная философия

**OmniAI Hub** — это локальная десктопная операционная среда для персонального использования под **Windows 11**, объединяющая разрозненные ИИ-сервисы (облачные LLM, локальные модели, CLI-агенты программирования, генераторы медиа, веб-интерфейсы без API, базу знаний Obsidian и MCP-серверы) в единый управляемый контур.

### Базовые принципы проектирования
1. **Local-First & Data Sovereignty:** вся история диалогов, векторные индексы Obsidian, учёт расходов, аудит действий и сгенерированные медиа-артефакты хранятся локально на машине пользователя.
2. **Anti-Ban by Design:** система строго разделяет способы подключения (4 контура интеграции) и маршрутизацию трафика на уровне каждого провайдера (Per-Provider Proxy Isolation + Geo-Drift Protection). Никакой эмуляции браузера и обхода антибот-защит.
3. **Zero-Collision Multi-Agent Execution:** параллельная работа нескольких кодинг-агентов допускается только после фиксации контрактов, разделения `allowed_paths` и физической изоляции рабочих деревьев через `git worktree`.
4. **Progressive Context Disclosure:** в промпт и в этап роутинга подаётся минимально достаточный контекст (YAML-заголовки скиллов, топ-N чанков RRF из Obsidian, релевантные секции `AGENTS.md`).
5. **Deterministic Control Plane + Probabilistic Execution:** классификация (Triage) и генерация выполняются моделями, но итоговый выбор маршрута, списание квот, Circuit Breaker, Guardrails и Verification Gate работают полностью детерминированно.

---

## 2. C4 Level 1 — Контекстная диаграмма (System Context)

```mermaid
flowchart TB
    User["Пользователь (Windows 11 Desktop)<br/>Разработка, учёба, исследования, контент"]

    Hub["OmniAI Hub<br/>(Tauri v2 + React UI + Python FastAPI Core)"]

    Obsidian[("Obsidian Vault<br/>(Локальный Git-репозиторий Markdown)")]
    Projects[("Локальные репозитории кода<br/>(AGENTS.md + Git)")]
    CredMgr[("Windows Credential Manager<br/>(API Keys, Proxy Auth, Handoff Secrets)")]
    Browser["Chrome / Yandex Browser<br/>(Расширение MV3 Smart-Handoff)"]

    ContourA["Контур A: Облачные API<br/>OpenAI, Kimi, DeepSeek, Gemini,<br/>GigaChat, Perplexity, Fal.ai, Fish Audio"]
    ContourB["Контур B: Локальные рантаймы<br/>Ollama, LM Studio, ComfyUI,<br/>F5-TTS/XTTS, Faster-Whisper/GigaAM, Slidev"]
    ContourC["Контур C: CLI-агенты через ConPTY<br/>Codex CLI, Kimi Code, Gemini CLI,<br/>Freebuff, Aider, OpenCode, Antigravity"]
    ContourD["Контур D: Веб-сервисы без API<br/>Claude Free, Gamma, Алиса AI, Suno"]
    ExtMCP["Внешние MCP-серверы и клиенты<br/>(GitHub, Postgres, Fetch, внешние IDE/CLI)"]

    User -->|"Чат, Alt+Space, Diff Review,<br/>Approval / Escalation"| Hub
    Hub <-->|"Watchdog + RRF RAG + заметки"| Obsidian
    Hub <-->|"git worktree + ConPTY + MCP"| Projects
    Hub <-->|"Чтение/сохранение секретов"| CredMgr
    Hub <-->|"Paired WebSocket + REST (127.0.0.1)"| Browser
    Browser -->|"Вставка промпта и захват<br/>ответа по клику пользователя"| ContourD

    Hub -->|"Direct / Static Pinned Proxy / Proxy Pool"| ContourA
    Hub -->|"Loopback HTTP / CLI (DIRECT)"| ContourB
    Hub -->|"Windows ConPTY (pywinpty) + Proxy Env"| ContourC
    Hub <-->|"MCP Client & Local MCP Server"| ExtMCP
```

---

## 3. C4 Level 2 — Контейнерная архитектура (Container Diagram)

```mermaid
flowchart LR
    subgraph Desktop["Desktop Shell (Tauri v2 / Rust)"]
        TauriWin["Main Window (WebView2)"]
        QuickLaunch["Quick Launcher (Alt+Space)"]
        Tray["System Tray & Lifecycle Manager"]
    end

    subgraph Frontend["Frontend SPA (React + TS + Vite)"]
        UIViews["6 экранов UI<br/>(Chat, Quotas, Orchestrator DAG,<br/>Pipelines, Memory/Skills, Quick Launch)"]
        WSClient["WebSocket & REST Client<br/>(Bearer Auth)"]
    end

    subgraph Backend["Backend Core (Python 3.12+ FastAPI @ 127.0.0.1:18470)"]
        Gateway["HTTP/WS Gateway + Origin/Auth Middleware"]
        Router["Triage & Deterministic Rule Engine"]
        QuotaCB["Quota Ledger & Circuit Breaker"]
        Orch["Code Orchestrator<br/>(DAG + Worktree + ConPTY + Gate)"]
        PipeEngine["Multimodal Pipeline Engine"]
        Memory["Obsidian RAG + Skills + MCP Server/Client"]
        SecNet["Guardrails + Secret Redactor + Proxy Router"]
    end

    subgraph Storage["Локальное хранилище (%LOCALAPPDATA%\\OmniAIHub)"]
        SQLite[("SQLite (WAL)<br/>FTS5 + sqlite-vec + Audit Log")]
        Artifacts[("Artifact Store<br/>Audio, Images, PDF, PPTX")]
        Worktrees[("Short-Path Worktrees<br/>wt/<project>/<task>")]
    end

    subgraph Extension["Browser Extension (Chrome / Yandex MV3)"]
        BG["Service Worker (WS + Pairing)"]
        CS["Content Scripts (Per-Site Adapters)"]
    end

    TauriWin --> UIViews
    QuickLaunch --> UIViews
    Tray -->|"Запуск + передача per-boot token"| Gateway
    UIViews --> WSClient
    WSClient <-->|"REST + WS + Origin Check"| Gateway

    Gateway --> Router
    Gateway --> Orch
    Gateway --> PipeEngine
    Gateway --> Memory
    Router --> QuotaCB
    Orch --> SecNet
    PipeEngine --> SecNet
    Router --> SecNet

    Memory <--> SQLite
    QuotaCB <--> SQLite
    Orch <--> SQLite
    Orch <--> Worktrees
    PipeEngine --> Artifacts
    SecNet --> SQLite

    BG <-->|"ws://127.0.0.1:18470/api/v1/handoff/ws"| Gateway
    BG <--> CS
```

---

## 4. Шестислойная модель архитектуры

Вся внутренняя структура бэкенда и десктопа строго стратифицирована на 6 слоёв с однонаправленными зависимостями сверху вниз:

| Слой | Компоненты | Ключевая ответственность |
| :--- | :--- | :--- |
| **Слой 1. Presentation & Shell** | Tauri v2, React SPA, React Flow, Monaco, Extension Popup | Отображение 6 экранов, системный трей, хоткей `Alt+Space`, сбор подтверждений пользователя (HITL) |
| **Слой 2. Local Gateway & Auth** | FastAPI REST (`openapi.yaml`), WebSocket Hub (`ws-events.schema.json`), Origin/Bearer Middleware | Единая точка входа на `127.0.0.1`, проверка per-boot токена, валидация `Origin`, стриминг событий |
| **Слой 3. Intelligence & Routing** | Triage Engine (`triage-output.schema.json`), Rule Engine, Quota Tracker, Circuit Breaker, Fallback Resolver | Классификация запроса по блокам I–VI и категориям 1–25, выдача Routing Receipt, контроль квот и сбоев |
| **Слой 4. Execution & Orchestration** | Direct API Adapter, Local Runtime Adapter, ConPTY Runner (`pywinpty`), Browser Handoff Broker, Code Orchestrator (4 фазы), Pipeline Engine | Исполнение задач в одном из 5 режимов (`direct_chat`, `single_cli_agent`, `multi_agent_orchestrator`, `specialized_pipeline`, `web_handoff`) |
| **Слой 5. Memory, Skills & MCP** | Obsidian Watchdog Indexer, Hybrid RRF Search (`sqlite-vec` + `FTS5`), Skill Loader (Progressive Disclosure), MCP Client & Local MCP Server | Обогащение контекста проектной (`AGENTS.md`) и личной (Obsidian) памятью, публикация контекста внешним агентам |
| **Слой 6. Security, Network & Persistence** | Per-Provider Proxy Router, Geo-Drift Checker, `keyring` Secret Vault, Secret Redactor, 3-tier Guardrails, Path Traversal Guard, SQLite WAL + Artifact Store | Изоляция трафика, предотвращение утечки секретов и банов аккаунтов, песочница команд/путей, неизменяемый Audit Log |

---

## 5. Локальный транспорт, конфигурация путей и безопасность loopback

### 5.1. Переопределение порта и директорий хранения
По умолчанию система использует:
- **Bind host & port:** `127.0.0.1:18470`
- **Data Root:** `%LOCALAPPDATA%\OmniAIHub\`
  - `data\omniai_hub.db` — основная БД SQLite (WAL)
  - `artifacts\` — сгенерированные аудио, изображения, PDF/PPTX, промежуточные стемы
  - `wt\` — короткие пути `git worktree` (критично для обхода ограничений длины пути Windows)
  - `logs\` — структурированные JSON-логи (после прохода Secret Redactor)
  - `cache\` — кэш моделей эмбеддингов / временных аудио-файлов

Вся конфигурация адресов и путей обязана поддерживать переопределение по следующей строгой иерархии приоритетов (сверху вниз):
1. **CLI-аргументы запуска backend/sidecar** (`--host`, `--port`, `--data-dir`, `--worktree-dir`, `--artifacts-dir`, `--mode`).
2. **Переменные окружения:**
   - `OMNIAI_HOST` (по умолчанию `127.0.0.1`; запрещено `0.0.0.0` без явного флага `--unsafe-allow-lan`, который для MVP отключён).
   - `OMNIAI_PORT` (по умолчанию `18470`; при `0` или `--auto-port` выбирается свободный порт и пишется в runtime manifest для Tauri).
   - `OMNIAI_DATA_DIR` (по умолчанию `%LOCALAPPDATA%\OmniAIHub`).
   - `OMNIAI_ARTIFACTS_DIR` (позволяет вынести тяжёлые медиа-артефакты на отдельный SSD, например `D:\OmniAI_Artifacts`).
   - `OMNIAI_WORKTREE_DIR` (позволяет вынести worktree на быстрый диск или в короткий корень, например `F:\wt`).
   - `OMNIAI_OBSIDIAN_VAULT` (путь к локальному Obsidian Vault).
   - `OMNIAI_MODE` (`dev` или `prod`, по умолчанию `prod`).
3. **Локальный конфигурационный файл** (`%LOCALAPPDATA%\OmniAIHub\config.yaml`).
4. **Встроенные значения по умолчанию.**

### 5.2. Защита локального HTTP/WebSocket-шлюза (Anti-CSRF & Anti-DNS-Rebinding)
Поскольку на ПК пользователя могут быть открыты произвольные сайты в браузере, любой сайт теоретически может попытаться обратиться к `127.0.0.1:18470`. Для полной блокировки таких атак вводятся 4 барьера:
1. **Host Header Check:** принимаются только `Host: 127.0.0.1:<port>` или `Host: localhost:<port>`.
2. **Strict Origin Policy (зависит от `OMNIAI_MODE`):**
   - **Режим `prod`:** разрешены строго:
     - `tauri://localhost`
     - `http://tauri.localhost` и `https://tauri.localhost` *(стандартные origin WebView2 в Tauri v2 на Windows)*
     - `chrome-extension://<pinned_extension_id>` *(зафиксированный ID локального расширения Chrome/Yandex)*
   - **Режим `dev`:** дополнительно к prod-списку разрешены `http://localhost:5173` и `http://127.0.0.1:5173` (локальный Vite dev-server).
   - Любой иной `Origin` (кроме локальных non-browser клиентов вроде CLI/MCP без заголовка `Origin`, которые обязаны предъявлять Bearer-токен) получает `403 Forbidden` и запись в `audit_logs`.
3. **Per-Boot Session Bearer Token:**
   - При каждом старте backend генерирует в памяти случайный 256-битный `boot_session_token` (не сохраняется на диск в открытом виде).
   - Tauri-оболочка запускает backend как дочерний sidecar (или подключается к нему) и получает токен через защищённый канал при старте (pipe/stdout-handshake до открытия WebView), передавая его во фронтенд через Tauri Command (`get_api_session`).
   - Расширение браузера (Контур D) получает короткоживущий scoped handoff-токен на основе однократного сопряжения (Pairing Ceremony, см. [07_BROWSER_HANDOFF_PROTOCOL.md](07_BROWSER_HANDOFF_PROTOCOL.md)).
4. **Исключения:** единственные неаутентифицированные точки — `GET /api/v1/health` (возвращает только `status`, `version`, `mode`, `uptime_sec` без чувствительных данных) и `POST /api/v1/auth/pairing/exchange` (принимает только активный 60-секундный одноразовый pairing-код, сгенерированный пользователем в UI).

---

## 6. Сквозной поток обработки запроса (End-to-End Sequence)

```mermaid
sequenceDiagram
    autonumber
    actor U as Пользователь
    participant UI as React UI / Quick Launcher
    participant GW as FastAPI Gateway
    participant TR as Triage Engine (LLM <500ms)
    participant RE as Rule Engine + Quota/CB
    participant MEM as Obsidian RAG + Skills
    participant EX as Execution Layer (API/Local/ConPTY/Handoff/Orch)

    U->>UI: Вводит запрос (+ @file / @obsidian / @skill)
    UI->>GW: POST /api/v1/chat/triage (Bearer Token)
    GW->>MEM: Получить заголовки скиллов (Progressive Disclosure) + контекст проекта
    GW->>TR: Промпт + контекст + заголовки скиллов
    TR-->>GW: JSON (triage-output.schema.json)
    GW->>RE: Подбор маршрута по матрице, квотам, Circuit Breaker и прокси
    RE-->>GW: Routing Decision + Routing Receipt
    GW-->>UI: WS event: chat.receipt (Routing Receipt)

    alt Режим direct_chat
        GW->>MEM: Подгрузить тело выбранных скиллов + top-K чанков Obsidian (RRF)
        GW->>EX: Запрос к выбранному API / Local Runtime через ProxyPolicy
        EX-->>GW: Stream tokens
        GW-->>UI: WS event: chat.delta / chat.completed
    else Режим single_cli_agent или multi_agent_orchestrator
        GW->>EX: Создание плана DAG + запрос APPROVAL (HITL)
        EX-->>UI: WS event: approval.requested (DAG_PLAN)
        U->>UI: Approve
        EX->>EX: Contract Freeze -> git worktree -> ConPTY -> Verification Gate
    else Режим specialized_pipeline
        GW->>EX: Запуск стадий пайплайна -> Quality Gate -> Artifact Store
        EX-->>UI: WS event: pipeline.stage_update
    else Режим web_handoff
        GW->>EX: Подготовка Handoff Session -> Extension WS
        EX-->>UI: WS event: handoff.status (AWAITING_USER_ACTION)
    end
```
