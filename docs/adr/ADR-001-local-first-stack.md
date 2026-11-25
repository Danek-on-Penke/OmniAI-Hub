# ADR-001: Выбор локального стека (FastAPI + React + Tauri v2 + SQLite WAL/sqlite-vec/FTS5)

- **Статус:** Принято (Accepted)
- **Дата:** 2026-11-25
- **Область:** Базовая платформа, Backend Core, UI, Desktop Shell, Storage

## Контекст
OmniAI Hub разрабатывается для личного использования на **Windows 11** и должен объединять облачные API, локальный инференс (Ollama, ComfyUI, F5-TTS), интерактивные ConPTY-сессии, гибридный векторно-текстовый RAG по Obsidian, графовый интерфейс DAG-оркестратора и глобальный хоткей `Alt+Space`, оставаясь лёгким и полностью локальным без запуска тяжёлых серверных кластеров (Docker/Postgres/Redis).

## Принятое решение
Выбран единый Local-First стек:
1. **Backend Core:** Python 3.12+ (`FastAPI` + `uvicorn` + `asyncio`) на `127.0.0.1:18470` (переопределяется).
2. **Frontend UI:** `React` + `TypeScript` + `Vite` + `Tailwind CSS` + `React Flow` (DAG) + `Monaco` (Diff).
3. **Desktop Shell:** `Tauri v2` (Rust + системный WebView2 Windows 11, трей, `Alt+Space`, sidecar lifecycle).
4. **Storage & Search:** единая база `SQLite` в режиме `WAL` с `FTS5` (BM25) и `sqlite-vec` (`vec0`) + RRF.

## Рассмотренные альтернативы
| Вариант | Причины отклонения |
| :--- | :--- |
| **Electron + Node.js backend** | Значительно выше потребление RAM (~300–500 МБ в простое против WebView2 в Tauri); худшая интеграция с Python-экосистемой ИИ/ML (`litellm`, `pywinpty`, локальные TTS/ASR/OCR библиотеки). |
| **Чистый Web UI без Desktop Shell** | Невозможны глобальный системный хоткей `Alt+Space` поверх всех окон Windows, системный трей и защищённый sidecar-запуск с передачей `per-boot` токена вне браузера. |
| **PostgreSQL + pgvector + Qdrant + Redis** | Требует фоновых демонов/Docker на десктопе пользователя, усложняет резервное копирование и установку на Windows 11. SQLite + `sqlite-vec` + `FTS5` даёт один файл `.db` с нулевым администрированием. |
| **Pure Rust backend (Axum)** | Потребовал бы ручной переимплементации LiteLLM-адаптеров для десятков провайдеров, MCP SDK и Python ML-инструментария. |

## Последствия
- **Положительные:** минимальный footprint памяти; единый файл БД легко бэкапить; моментальный доступ к богатейшей Python-экосистеме ИИ и `pywinpty`; чистая типизация UI через OpenAPI/JSON Schema.
- **Отрицательные / Риски:** SQLite допускает одного писателя одновременно -> требуется режим `WAL`, `busy_timeout`, короткие транзакции и перенос бинарных медиа-артефактов в ФС (`Artifact Store`).
- **Проверка соблюдения:** фиксируется в `AGENTS.md`, `schemas/database.sql` и `10_IMPLEMENTATION_ROADMAP.md` (Этапы 0–3).
