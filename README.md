# OmniAI Hub (`v1.0.0`)

**OmniAI Hub** — локальное десктопное приложение (*Local-First, Zero Telemetry*), объединяющее облачные API, локальные рантаймы, CLI-агентов кода и веб-инструменты без публичного API в едином интерфейсе с гибридным поиском по Obsidian, встроенной IDE, мультиагентным оркестратором и защитой от утечек секретов.

---

## Архитектурные инварианты и контуры

- **Local-First & Zero Telemetry:** вся история диалогов, SQLite WAL, граф знаний Obsidian, квоты и хэш-цепочка аудита хранятся локально (`%LOCALAPPDATA%\OmniAIHub\` на Windows или `~/.local/share/OmniAIHub/` на Linux/macOS). Исходящий трафик идёт только к явно настроенным провайдерам и локальным MCP-серверам. Внешние CDN не используются.
- **4 контура интеграции (A / B / C / D):**
  - `direct_api` — облачные LLM API с маршрутизацией по прокси-профилям, проверкой Geo-Drift и Circuit Breaker.
  - `local_runtime` — локальные рантаймы (Ollama, LM Studio, llama.cpp и др.) без отправки данных во внешнюю сеть.
  - `cli_agent_bridge` — запуск CLI-агентов кода в интерактивных терминальных сессиях (ConPTY / PTY).
  - `web_handoff` — **No Headless Scraping:** веб-сервисы без публичного API работают через расширение браузера **Manifest V3** с явным подтверждением пользователя (Smart-Handoff).
- **Безопасность и DLP:** секреты хранятся в системном хранилище ОС через `keyring` (`keyring://<service>/<account>`) и автоматически маскируются `SecretRedactor` и DLP-скраббером во входящих/исходящих потоках и логах.

---

## Ключевые возможности

1. **Оптический интерфейс Liquid Glass (2 публичных стиля × Light / Dark):**
   - **Smoked Quartz & Amber** — светлый холст и дымчато-кварцевый сайдбар с медным акцентом;
   - **Alabaster Optics** — нейтральное кристально-стальное стекло и строгий графит.
   - Живое преломление через SVG displacement-линзу (`frontend/src/utils/liquidGlass.ts`) с поддержкой `prefers-reduced-motion` и 1-клик переключением `Light ⇄ Dark`.
2. **Obsidian Vault RAG и интерактивный граф связей:**
   - Инкрементальная переиндексация через `watchdog`, гибридный поиск RRF (`FTS5` + `sqlite-vec`), вставка контекста `@obsidian` / `@file` / `@skill` и визуальный граф заметок.
3. **Встроенная IDE (Режим «Код»):**
   - Локальный **Monaco Editor** с DiffEditor и синхронизацией тем оформления, дерево файлов проекта с безопасным `SafePathResolver` и живой терминал **xterm.js** поверх ConPTY WebSocket.
4. **3-уровневый мультиагентный оркестратор и `SelfEditGuard`:**
   - Планирование DAG, изоляция воркеров через `git worktree`, интерактивные подтверждения (HITL) и защита собственного ядра от несанкционированных правок.
5. **Калькулятор токенов, квоты `5ч / 7д / 30д` и журнал аудита:**
   - Учёт фактического расхода и экономии, скользящие окна квот (`5h` / `7d` / `30d` + `rpm`/`rpd`), 25 канонических категорий маршрутизации и верифицируемая хэш-цепочка `audit_logs`.
6. **Code-Safe переводчик `RU ⇄ EN`, `@megaprompt` и транскрибация:**
   - Перевод промптов с сохранением блоков кода, путей, URL, JSON-ключей и `@`-тегов (`external`, `offline_cpu`, авто-режим), двухшаговый `@megaprompt`, а также распознавание речи из аудио и видео.
7. **Удалённое подключение ПК ↔ Ноутбук (Tailscale Tunnel):**
   - Одноразовый короткоживущий pairing-код с обменом на bearer-токен устройства, переключением узла из UI Настроек и безопасным отзывом доступа.

---

## Быстрый старт

### Требования
- **Python 3.12+** (`uv` или стандартный `venv`)
- **Node.js 20+** (`npm`)

### 1. Установка зависимостей

```powershell
# Backend (Python 3.12+)
uv venv backend\.venv --python 3.12
uv pip install --python backend\.venv\Scripts\python.exe -e "backend[dev]"

# Frontend (React + Vite)
npm.cmd --prefix frontend install

# Расширение браузера Manifest V3 (опционально для контура web_handoff)
npm.cmd --prefix extension install
npm.cmd --prefix extension run build
```

На macOS / Linux используйте `python3 -m venv backend/.venv`, `backend/.venv/bin/pip install -e "backend[dev]"` и `npm --prefix frontend install`.

### 2. Запуск на Windows 11

Локальный запуск Backend (`127.0.0.1:18470`) + Vite Frontend (`localhost:5173`):

```powershell
.\scripts\dev.ps1
```

Для доступа с ноутбука через защищённый туннель (например, Tailscale; биндинг на `0.0.0.0` + разрешение pairing-туннеля):

```powershell
.\scripts\dev.ps1 -AllowTunnel
```

Дополнительные флаги `scripts/dev.ps1`: `-BindHost`, `-Port`, `-DataDir`, `-DisableMock`.

### 3. Запуск на macOS / Linux

В первом терминале (Backend):

```bash
cd backend
OMNIAI_MODE=dev .venv/bin/python -m app.main --host 127.0.0.1 --port 18470 --mode dev --enable-mock
# Для режима туннеля добавьте: --host 0.0.0.0 --allow-tunnel
```

Во втором терминале (Frontend):

```bash
npm --prefix frontend run dev
```

### 4. Продакшн-сборка фронтенда

```powershell
# Стандартная сборка
npm.cmd --prefix frontend run build

# Открытая релизная сборка без локальных персональных стилей
$env:VITE_ENABLE_PERSONAL_THEMES = "false"
npm.cmd --prefix frontend run build
```

Чтобы загрузить расширение браузера для контура D (`web_handoff`), откройте `chrome://extensions` (или браузер на базе Chromium), включите **Режим разработчика** и выберите распакованную папку `extension/dist/`.

---

## Проверка кода и тесты

```powershell
# Backend: линтинг, строгая типизация и тесты
backend\.venv\Scripts\ruff.exe check backend/
backend\.venv\Scripts\mypy.exe backend/app --config-file backend/pyproject.toml
backend\.venv\Scripts\pytest.exe backend/tests -c backend/pyproject.toml -q

# Frontend & Extension
npm.cmd --prefix frontend run typecheck
npm.cmd --prefix frontend run lint
npm.cmd --prefix frontend run build
npm.cmd --prefix extension run typecheck
npm.cmd --prefix extension run build
```
