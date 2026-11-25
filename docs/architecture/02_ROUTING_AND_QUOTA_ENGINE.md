# 02. Семантический роутер, учёт квот, биллинг и Circuit Breaker

## 1. Назначение подсистемы

Подсистема маршрутизации и отказоустойчивости отвечает за то, чтобы каждый пользовательский запрос:
1. Был классифицирован менее чем за `500 мс` по блоку (I–VI), категории (1–25), сложности (1–5) и оптимальному режиму исполнения (`execution_mode`).
2. Был детерминированно направлен к наиболее подходящему и **доступному прямо сейчас** провайдеру с учётом бюджета, остатков квот, состояния Circuit Breaker и здоровья прокси.
3. Сопровождался прозрачной «Квитанцией маршрутизации» (**Routing Receipt**) в UI с возможностью 1-клик эскалации на более сильную модель без потери контекста.

---

## 2. Двухступенчатый конвейер маршрутизации (Triage -> Rule Engine)

```mermaid
flowchart TB
    Input["Запрос пользователя + контекст проекта + заголовки скиллов"]
    S1["Ступень 1: Triage Engine<br/>(быстрая/локальная LLM, таймаут 450ms)"]
    S1Fallback["Аварийный эвристический классификатор<br/>(ключевые слова + расширения файлов + @теги)"]
    Validate{"Валидация по<br/>triage-output.schema.json"}

    S2["Ступень 2: Детерминированный Rule Engine<br/>(Без LLM!)"]
    Matrix["routing-matrix.example.yaml<br/>(правила для 25 категорий)"]
    Quota["Quota Engine<br/>(exact_api + heuristic_window)"]
    CB["Circuit Breaker State<br/>(CLOSED / OPEN / HALF_OPEN)"]
    Net["Proxy & Geo-Drift Health<br/>(HEALTHY / GEO_BLOCKED)"]

    Receipt["Формирование Routing Receipt<br/>(primary + fallback_chain + reason + cost_estimate)"]
    Exec["Передача в Исполнитель"]

    Input --> S1
    S1 --> Validate
    Validate -- "OK (<500ms)" --> S2
    Validate -- "Timeout / Invalid JSON" --> S1Fallback --> S2
    Matrix --> S2
    Quota --> S2
    CB --> S2
    Net --> S2
    S2 --> Receipt --> Exec
```

### 2.1. Ступень 1: Семантический классификатор (Triage Engine)
- **Модель классификатора:** назначается пользователем с тегом `triage_fast` (приоритет: локальная модель уровня 1.5B–7B в Ollama при разогретом GPU, либо сверхбыстрый облачный API вроде `gemini-flash-lite` / `gpt-4o-mini` / `qwen-turbo`).
- **Целевой бюджет задержки:** `< 500 мс` (жёсткий таймаут ожидания: `1200 мс`).
- **Входной промпт классификатора (минимальный контекст):**
  1. Текст запроса пользователя (обрезается до первых 2000 символов с сохранением хвостового блока, если длиннее).
  2. Явные `@`-упоминания (`@file`, `@obsidian`, `@skill`, `@provider`).
  3. Метаданные активного проекта (язык/стек из `AGENTS.md`, наличие Git-репозитория, число открытых файлов).
  4. **Только индекс YAML-заголовков скиллов** (`name`, `description`, `triggers`) — экономия контекста по принципу Progressive Disclosure.
- **Выходной контракт:** строгий JSON, валидируемый по `schemas/triage-output.schema.json`:
  - `block_id` (`"I".."VI"`)
  - `category_id` (`1..25`) и `category_slug`
  - `complexity` (`1..5`)
  - `needs_web_search` (`boolean`)
  - `skills` (массив имён скиллов для активации)
  - `obsidian_queries` (0–3 поисковые фразы для Obsidian RAG)
  - `execution_mode`:
    - `direct_chat` — текст/вопросы/код сложности 1–2
    - `single_cli_agent` — программирование сложности 3
    - `multi_agent_orchestrator` — программирование/архитектурный рефакторинг сложности 4–5
    - `specialized_pipeline` — мультимодальная задача (авторский текст, клон голоса, презентация, музыка, deep research)
    - `web_handoff` — при явном выборе или отсутствии доступного API для категории (например, Suno / Gamma / Claude Free)
  - `confidence` (`0.0..1.0`) и `reasoning_brief` (1 короткое предложение).
- **Аварийный fallback Ступени 1:** если Triage LLM недоступна, превысила таймаут или дважды вернула невалидный JSON (несмотря на `response_format: json_schema`), срабатывает детерминированный **Heuristic Fallback Classifier** (regex по ключевым словам, явным `@skill` и MIME-типам вложений) с отметкой `triage_source: "heuristic_fallback"`.

### 2.2. Ступень 2: Детерминированный Rule Engine (без участия LLM)
Алгоритм выбора провайдера и модели выполняется строго детерминированно за `< 5 мс`:

1. **Загрузка кандидатов из матрицы (`routing-matrix.example.yaml`):**
   - Извлекается правило для `category_id` (и поправка по `complexity`).
   - Если пользователь указал явный override (`@provider` или режим *«Только локальные»* / *«Только флагманы»*), список кандидатов фильтруется соответственно.
2. **Учёт режима исполнения (`execution_mode`):**
   - Для `coding_autonomous_agents` (`category_id = 5`):
     - `complexity <= 2` -> `direct_chat`
     - `complexity == 3` -> `single_cli_agent` (выбирается CLI-мост из контура `cli_agent_bridge`)
     - `complexity >= 4` -> `multi_agent_orchestrator` (выбирается `code_planner` из `flagship_api`/`subscription` + пул воркеров)
   - Для задач с `needs_web_search = true` кандидаты, не поддерживающие поиск или не имеющие привязанного search-пайплайна, понижаются или оборачиваются в Deep Research / Search-инструмент.
3. **Многокритериальная фильтрация кандидатов (Eligibility Pipeline):**
   Для каждого кандидата из упорядоченного списка `[primary, free_local_alternative, ...fallback_chain]` проверяется 6 гейтов:
   - Гейт 1: `provider.enabled == true` и все нужные модальности присутствуют в `model.modalities`.
   - Гейт 2: `circuit_breaker.state != "OPEN"` (или `OPEN` с `now >= cooldown_until`, что переводит его в `HALF_OPEN` для пробного запроса).
   - Гейт 3: `quota_bucket.remaining_ratio > 0` (или не превышен дневной/месячный лимит бюджета пользователя).
   - Гейт 4: `proxy_health != "GEO_BLOCKED"` и прокси для `STATIC_PINNED_PROXY` прошёл актуальную проверку Geo-Drift.
   - Гейт 5: Если контур `local_runtime` — проверка, что локальный демон (Ollama/ComfyUI) отвечает на health-probe.
   - Гейт 6: Если контур `web_handoff` — проверка, что расширение браузера подключено по WebSocket.
4. **Сортировка (при отсутствии принудительного pin):**
   Внутри допустимых кандидатов сохраняется приоритет правил матрицы с учётом режима стоимости пользователя (`eco_first`: `local_free -> subscription -> cheap_api -> flagship_api`; `balanced`: правило матрицы; `quality_first`: `flagship_api -> subscription -> cheap_api -> local_free`).
5. **Исчерпание всех кандидатов:** если ни один провайдер в цепочке не прошёл гейты, запрос не падает молча — пользователю возвращается структурированная ошибка `ROUTE_EXHAUSTED` с перечислением причин блокировки каждого кандидата (например, `Kimi: cooldown 180s`, `Gemini: GEO_BLOCKED`, `Ollama: offline`) и кнопками быстрого действия (включить локальный fallback / сбросить Circuit Breaker / отправить в `web_handoff`).

---

## 3. Квитанция маршрутизации (Routing Receipt) и 1-клик эскалация

Перед началом или одновременно со стримингом ответа в UI отправляется WebSocket-событие `chat.receipt` и сохраняется запись в таблице `routing_receipts`.

### Содержимое Routing Receipt
- `receipt_id`, `message_id`
- `block_id`, `category_id`, `category_slug`, `complexity`
- `execution_mode`
- `selected_provider_id`, `selected_model_id`, `contour`, `cost_tier`
- `proxy_policy_applied` (`DIRECT` / `STATIC_PINNED_PROXY` / `PROXY_POOL`) и `egress_country`
- `activated_skills[]` и число подтянутых чанков `obsidian_chunks_count`
- `estimated_cost_usd`, `estimated_cost_rub`
- `decision_reason` (человекочитаемое пояснение, например: *«Категория 5, сложность 2 -> выбран DeepSeek V3 (`cheap_api`), так как окно подписки Kimi Plus за 3ч заполнено на 94%»*)
- `escalation_targets[]` (список 1–3 более сильных моделей/режимов для 1-клик эскалации)

### Механизм 1-клик эскалации (`POST /api/v1/chat/escalate`)
Если ответ выбранной модели недостаточен, пользователь нажимает в UI кнопку **«Эскалировать на Flagship»** (или выбирает конкретного провайдера из `escalation_targets`):
1. Новый прогон получает тот же собранный контекст (`system`, `obsidian_chunks`, `skills`, прикреплённые файлы) без повторного Triage.
2. Помечается `escalated_from_receipt_id` для аналитики LLMOps (позволяет системе отслеживать, на каких категориях экономные модели слишком часто требуют эскалации).
3. Если исходный запрос был оценён как `complexity = 2`, но пользователь эскалировал его в `single_cli_agent` или `multi_agent_orchestrator`, происходит бесшовный переход в режим оркестратора кода.

---

## 4. Двухконтурный учёт квот и биллинг (USD / RUB)

Система различает три режима `quota_mode`:

### 4.1. Контур 1: Точный учёт (`exact_api`)
Используется для pay-as-you-go API (`OpenAI`, `DeepSeek`, `Kimi API`, `Gemini API`, `GigaChat`, `OpenRouter`, `Fal.ai`, `Fish Audio`, `ElevenLabs` и др.):
- **Источники данных:**
  1. Тело ответа провайдера (`usage.prompt_tokens`, `usage.completion_tokens`, `usage.reasoning_tokens`, длительность аудио в секундах, число изображений).
  2. HTTP-заголовки Rate Limits (`x-ratelimit-remaining-requests`, `x-ratelimit-remaining-tokens`, `x-ratelimit-reset-requests`, `retry-after`).
- **Расчёт стоимости (`usage_ledger`):**
  - Записывается стоимость в исходной валюте (`USD` или `RUB` для РФ-провайдеров вроде GigaChat / SaluteSpeech).
  - Пересчёт в единую витрину (USD + RUB) по настраиваемому локальному курсу `fx_usd_rub` (кэшируемый курс + ручное обновление в настройках, без обязательного похода в сеть).
- **Бюджетные лимиты:** пользователь задаёт `daily_budget_usd` / `monthly_budget_usd` и `soft_warn_pct` (например, `80%`). При `100%` дорогие API (`flagship_api`) автоматически исключаются Rule Engine'ом в пользу `subscription` и `local_free` (кроме явного override пользователем).

### 4.2. Контур 2: Эвристический учёт (`heuristic_window`)
Используется для подписок с фиксированной платой и непрозрачными/скользящими лимитами (`Kimi Plus`, `ChatGPT Plus`, `Antigravity` / `Claude Free` / `Suno` / CLI-подписки):
- **Скользящие окна (`quota_buckets`):** для одного провайдера могут быть заданы одновременно несколько окон (`window_3h`, `window_24h`, `window_30d`) с конфигурируемой ёмкостью (в сообщениях или условных единицах нагрузки `weight`).
- **Парсер ошибок лимита из CLI `stdout/stderr`:** ConPTY Runner и Direct/CLI адаптеры прогоняют поток вывода через набор regex-паттернов из конфига провайдера (`quota_exhausted_patterns`, например `rate limit exceeded`, `reached your 3-hour limit`, `try again in (\d+) minutes`). При срабатывании:
  - Текущее окно мгновенно калибруется до `used = limit` (`100%`).
  - Извлечённое время сброса записывается в `reset_at` (и передаётся в Circuit Breaker как `cooldown_until`).
- **Ручная калибровка в UI (`POST /api/v1/providers/{id}/quota/calibrate`):** пользователь может ползунком или числом задать реальный остаток (например, `used_pct = 75%` или `remaining_units = 10`), если потратил часть лимита вне Hub (в веб-интерфейсе или мобильном приложении).

### 4.3. Контур 3: Локальный безлимит (`unlimited_local`)
Используется для `local_runtime`: стоимость `0`, вместо денежных квот действует **Local Resource Guard** (семафор одновременных тяжёлых GPU-задач, например не более 1 тяжёлой генерации ComfyUI/Video или локальной LLM >14B параллельно, чтобы не допустить OOM на видеокарте).

---

## 5. Машина состояний Circuit Breaker и детерминированный Fallback

Для каждой пары `(provider_id, model_id)` (или на уровне провайдера) в БД и памяти поддерживается независимый Circuit Breaker.

```mermaid
stateDiagram-v2
    [*] --> CLOSED
    CLOSED --> OPEN: "Сбой >= failure_threshold<br/>ИЛИ HTTP 429 / Quota Exhausted<br/>ИЛИ Geo-Drift / Auth Error"
    OPEN --> HALF_OPEN: "now >= cooldown_until<br/>(таймер экспоненциального бэкоффа)"
    HALF_OPEN --> CLOSED: "Пробный запрос успешен<br/>(consecutive_failures = 0)"
    HALF_OPEN --> OPEN: "Пробный запрос провален<br/>(cooldown_until удваивается, max 30m)"
    OPEN --> CLOSED: "Ручной сброс пользователем<br/>(POST /circuit/reset)"
```

### Таблица реакций на отказы (Failure Modes)

| Тип сбоя | Признаки | Действие Circuit Breaker | Действие Fallback / UX |
| :--- | :--- | :--- | :--- |
| **HTTP `429` / Rate Limit** | Код `429` или regex лимита в CLI `stderr` | Мгновенный переход в `OPEN`; `cooldown_until` берётся из `Retry-After` или по формуле (`60s * 2^streak`, cap `30m`) | Немедленное переключение на следующий элемент `fallback_chain` (если запрос ещё не отдал токены пользователю) |
| **Сбой прокси / Таймаут сети** | `ProxyError`, `ConnectTimeout` (>10с) | Инкремент `failure_count`; после `3` подряд — `OPEN` на `120s` | При `PROXY_POOL` — повтор через другой прокси из пула (1 раз), затем fallback на другого провайдера |
| **Geo-Drift (`GEO_BLOCKED`)** | Pre-flight проверка IP показала несовпадение страны для `STATIC_PINNED_PROXY` | Немедленный перевод в `OPEN` с флагом `geo_blocked=true` (автоматический `HALF_OPEN` заблокирован до смены/фикса прокси!) | Запрос **никогда** не отправляется к чувствительному провайдеру; алерт в UI + fallback на безопасного провайдера |
| **Ошибка авторизации (`401`/`403`)** | Неверный или отозванный ключ/токен | Переход в `OPEN` до ручного обновления секрета в `keyring` | Уведомление в UI: *«Требуется обновить ключ провайдера X»* + fallback |
| **Сбой локального рантайма** | `ConnectionRefused` к Ollama/ComfyUI | `OPEN` на `30s` (быстрая проверка, т.к. пользователь может просто запустить Ollama) | Fallback на `cheap_api` с уведомлением в Routing Receipt |
| **Разрыв стрима посередине** | `ChunkedEncodingError` после получения >0 токенов | Инкремент `failure_count` | Частичный ответ сохраняется в чате, в UI показывается кнопка *«Продолжить с fallback-моделью»* (без потери уже сгенерированного текста) |
