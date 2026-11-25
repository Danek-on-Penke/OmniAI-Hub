# 03. Единая память: AGENTS.md, Obsidian RAG, двусторонний MCP и Скиллы

## 1. Архитектура разделения памяти (Project vs Personal Long-Term)

Чтобы избежать перемешивания правил конкретного репозитория с личными заметками, стилем письма и накопленными исследованиями пользователя, память жёстко разделена на два независимых уровня:

```mermaid
flowchart LR
    subgraph ProjectMem["Уровень 1: Память проекта (Per-Repository)"]
        AgentsMD["AGENTS.md<br/>(стек, границы модулей, команды, конвенции)"]
        HubState[".hub/state.json<br/>(текущие прогоны, активные ветки)"]
        HubReports[".hub/reports/task-*.md<br/>(отчёты воркеров)"]
    end

    subgraph PersonalMem["Уровень 2: Долговременная память (Obsidian Vault + Git)"]
        Notes["Markdown-заметки<br/>(YAML frontmatter + #теги + [[wikilinks]])"]
        Watcher["Watchdog Watcher<br/>(Windows debounce + Git exclude)"]
        FTS["SQLite FTS5 (BM25)"]
        VEC["sqlite-vec (vec0 embeddings)"]
        RRF["Гибридный RRF Ranker (k=60)"]
    end

    subgraph SkillsSys["Уровень 3: Модульные Скиллы (.agents/skills/)"]
        SkillHeaders["Этап Роутинга:<br/>только YAML-шапки"]
        SkillBodies["Этап Исполнения:<br/>SKILL.md + references/ + scripts/"]
    end

    ContextBuilder["Context Assembler"]
    ProjectMem --> ContextBuilder
    RRF --> ContextBuilder
    Notes --> Watcher --> FTS --> RRF
    Watcher --> VEC --> RRF
    SkillsSys --> ContextBuilder
```

| Критерий | Память проекта (`AGENTS.md` + `.hub/`) | Долговременная память (`Obsidian Vault`) |
| :--- | :--- | :--- |
| **Область действия** | Строго один репозиторий кода (`projects.root_path`) | Все проекты, учёба, исследования, личный стиль автора |
| **Хранение и версионирование** | Git-репозиторий самого проекта | Отдельный локальный Git-репозиторий Obsidian Vault |
| **Кто может писать** | Воркеры пишут **только** в `.hub/reports/task-<id>.md`; **`AGENTS.md` обновляет исключительно Оркестратор** после успешного мёржа | Пользователь вручную, Deep Research пайплайн или явно подтверждённый MCP-инструмент `obsidian_write_note` |
| **Синхронизация/индексация** | Читается напрямую с диска перед Triage и планированием DAG | Фоновая индексация через `watchdog` в `obsidian_notes`, `obsidian_chunks`, `FTS5` и `vec0` |

---

## 2. Локальный RAG на базе Obsidian Vault (`sqlite-vec` + `FTS5`)

### 2.1. Фоновый индексатор (`watchdog` на Windows 11)
1. **Мониторинг ФС:** используется `watchdog` (на Windows работает через Win32 `ReadDirectoryChangesW`).
2. **Учёт особенностей Obsidian на Windows:** Obsidian при сохранении файла часто генерирует серию быстрых событий (`modified` -> temp -> rename). Индексатор использует **per-path debounce 750 мс** и игнорирует `.git/`, `.obsidian/workspace*.json`, `.trash/`, бинарные файлы (кроме индексируемых метаданных PDF).
3. **Идемпотентная переиндексация:** перед разбиением вычисляется `sha256` содержимого заметки и сравнивается с `obsidian_notes.content_hash`. Если хэш совпал — пересчёт эмбеддингов не запускается.

### 2.2. Парсинг Markdown и чанкинг
Каждая заметка (`.md`) проходит 4 шага обработки:
1. **YAML Frontmatter Extraction:** извлекаются `title`, `tags`, `aliases`, `type` (например, `style_sample`, `study_note`, `architecture_ref`, `daily`), `created`, `updated`.
2. **Граф связей (`wikilinks`):** регулярное выражение извлекает все `[[Target Note#Heading|Alias]]` и встроенные `#теги`, сохраняя список связей в JSON-поле `outgoing_links` (для возможного 1-hop graph expansion при RAG).
3. **Структурное разбиение (Heading-Aware Chunking):**
   - Текст режется по границам заголовков `H1` -> `H2` -> `H3`.
   - Блоки кода (`` ```...``` ``) и таблицы не разрываются посередине, если их размер <= `max_chunk_tokens` (`600` токенов).
   - Если секция превышает `600` токенов, она дополнительно делится по границам абзацев с перекрытием `80` токенов и префиксом контекста (`[Заметка > H1 > H2]`).
4. **Векторизация:** каждый чанк сохраняется в `obsidian_chunks`, его текст индексируется в `obsidian_chunks_fts` (`FTS5` с триграммным/unicode61 токенизатором с поддержкой кириллицы), а вектор (локальная модель эмбеддингов, например `bge-m3` или `nomic-embed-text` через Ollama/ONNX, размерность фиксируется в конфиге коллекции, по умолчанию `1024`) пишется в `obsidian_chunks_vec` (`vec0`).

### 2.3. Гибридный поиск и Reciprocal Rank Fusion (RRF)
При поисковом запросе (из `@obsidian` в чате, `obsidian_queries` из Triage Engine или через MCP `obsidian_search`) выполняются два параллельных поиска:
1. **Lexical BM25 (`FTS5`):** топ-30 кандидатов с нормализацией спецсимволов FTS5.
2. **Semantic Vector (`sqlite-vec`):** топ-30 ближайших соседей (L2 / Cosine distance).
3. **Слияние RRF:**
   $$\text{RRF\_Score}(c) = \frac{w_{\text{vec}}}{60 + \text{rank}_{\text{vec}}(c)} + \frac{w_{\text{fts}}}{60 + \text{rank}_{\text{fts}}(c)}$$
   где по умолчанию $w_{\text{vec}} = 1.0$, $w_{\text{fts}} = 1.0$, $k = 60$.
4. **Post-Filtering & Budget Packing:** опциональная фильтрация по `tags` / `type` / `folder`, дедупликация смежных чанков одной заметки и упаковка в промпт строго в пределах token-budget (по умолчанию до `2500` токенов с обязательным указанием источника `[[Note Title#Heading]]`).

---

## 3. Двусторонний Model Context Protocol (MCP)

OmniAI Hub одновременно выступает в двух ролях, что делает его центральным связующим звеном между внешними инструментами и личной базой знаний.

```mermaid
flowchart LR
    subgraph ExternalServers["Внешние MCP-серверы (Hub = MCP Client)"]
        S1["Filesystem / Git / GitHub MCP"]
        S2["Postgres / SQLite MCP"]
        S3["Fetch / Playwright-read / Calendar MCP"]
    end

    HubMCP["OmniAI Hub<br/>MCP Broker & Guardrails"]

    subgraph ExternalAgents["Внешние агенты (Hub = Local MCP Server)"]
        A1["Antigravity"]
        A2["Codex CLI"]
        A3["Kimi Code CLI"]
        A4["Freebuff / Gemini CLI"]
    end

    ExternalServers <-->|"stdio / Streamable HTTP<br/>(под контролем Guardrails)"| HubMCP
    HubMCP <-->|"Local MCP Server<br/>(stdio bridge или http://127.0.0.1:18470/mcp)"| ExternalAgents
```

### 3.1. Hub как MCP-клиент
- Конфигурация подключаемых серверов хранится в таблице `mcp_servers` (`transport`: `stdio` | `streamable_http` | `sse`).
- На Windows запуск `stdio` MCP-серверов идёт через явный `cmd` / `npx.cmd` / `uvx.exe` wrapper с принудительным `PYTHONUTF8=1` и привязкой к Job Object.
- **Прогрессивная загрузка схем MCP:** чтобы не переполнять контекст LLM десятками JSON-схем инструментов, при старте диалога передаётся краткий каталог доступных MCP-серверов, а полные `inputSchema` конкретных tools подтягиваются по запросу категории или явному выбору.
- **Guardrails на вызовы MCP:** любой инструмент, помеченный как `mutating` (запись файлов, SQL `INSERT/UPDATE/DELETE`, отправка писем), проходит через политику Guardrails (`ASK_USER` или `HARD_DENY`).

### 3.2. Hub как локальный MCP-сервер
Позволяет внешним CLI-агентам (Codex CLI, Kimi Code, Freebuff, Gemini CLI) и IDE (Antigravity) обращаться к памяти и скиллам Hub по единому стандарту:
- **Транспорт:**
  1. `Streamable HTTP / SSE` на `http://127.0.0.1:18470/mcp` (защищён Bearer-токеном).
  2. Легковесный `stdio` MCP-прокси (запускается внешним клиентом, пробрасывает вызовы в локальный Hub API).
- **Публикуемые MCP-инструменты:**
  - `obsidian_search(query, tags?, folder?, limit?)` — гибридный RRF-поиск с возвратом чанков и цитат.
  - `obsidian_read_note(note_path, section?)` — чтение полной заметки или конкретной секции.
  - `obsidian_write_note(note_path, content, mode, frontmatter?)` — создание/обновление заметки (требует подтверждения `ASK_USER` или разрешено для whitelist-папки `Inbox/AI_Drafts/`).
  - `project_context_get(project_id)` — чтение `AGENTS.md`, активного `.hub/state.json` и последних отчётов `.hub/reports/`.
  - `skill_list()` — список заголовков всех скиллов.
  - `skill_load(skill_name)` — загрузка полного `SKILL.md` и списка файлов в `references/`.
  - `artifact_list(project_id?, limit?)` — поиск сгенерированных ранее артефактов.

---

## 4. Система Agent Skills (`.agents/skills/**/SKILL.md`) и Progressive Disclosure

Скиллы представляют собой переносимые, декларативные инструкции, которые могут использоваться как внутренними агентами Hub, так и внешними CLI-агентами.

### 4.1. Структура каталога скилла
```text
.agents/skills/<skill-name>/
├── SKILL.md           # Обязательно: YAML frontmatter + пошаговая инструкция
├── references/        # Опционально: гайды, чек-листы, примеры стиля (читаются лениво)
├── scripts/           # Опционально: вспомогательные скрипты (выполнение только через Guardrails)
└── resources/         # Опционально: шаблоны конфигов/презентаций
```

### 4.2. Трёхступенчатая модель Progressive Disclosure

```mermaid
sequenceDiagram
    participant T as Triage Engine
    participant SL as Skill Loader
    participant AG as Agent / Pipeline
    participant GR as Guardrails

    Note over T,SL: Фаза 1: Discovery (При старте / на этапе Triage)
    SL->>T: Передаёт только YAML-шапки всех скиллов (~40-60 токенов/скилл)
    T-->>SL: Возвращает selected skills: ["author-style-writer", "meta-feature-delivery"]

    Note over SL,AG: Фаза 2: Activation (После выбора маршрута)
    SL->>AG: Инжектирует полное тело SKILL.md только выбранных скиллов

    Note over AG,GR: Фаза 3: Deep Resources (По требованию во время исполнения)
    AG->>SL: Запрос файла из references/ (если нужен по инструкции скилла)
    AG->>GR: Запрос на запуск скрипта из scripts/ (проверка AUTO_ALLOW / ASK_USER)
```

### 4.3. Контракт YAML Frontmatter скилла
Обязательные и опциональные поля шапки `SKILL.md`:
- `name` — уникальный слаг в `kebab-case` (должен совпадать с именем папки).
- `description` — 1–2 предложения: **когда** и **для чего** применять скилл (используется Triage Engine).
- `version` — semver (`1.0.0`).
- `categories` — массив `category_id` (`1..25`), к которым относится скилл.
- `triggers` — ключевые слова и фразы активации.
- `is_meta_skill` — `true`, если это композитный Мета-скилл.
- `composed_skills` — список дочерних скиллов (для Мета-скилла), порядок их активации и условия передачи артефактов между шагами.
- `required_mcp_tools` / `required_contours` — зависимости скилла.

### 4.4. Композитные Мета-скиллы (Meta-Skills)
**Мета-скилл** (например, `.agents/skills/meta-feature-delivery/SKILL.md`) координирует цепочку специализированных скиллов и стадий:
1. На этапе активации Skill Loader проверяет, что все `composed_skills` существуют и совместимы с доступными контурами.
2. Тело Мета-скилла задаёт строгий граф переходов между фазами (например: `Phase 1: obsidian-context-scout` -> `Phase 2: contract-dag-architect` -> `Phase 3: code-worker-executor` -> `Phase 4: security-qa-reviewer` -> `Phase 5: release-note-obsidian-sync`).
3. Для каждого шага загружается тело соответствующего дочернего скилла только в момент входа в этот шаг — контекстное окно каждого воркера остаётся чистым и сфокусированным.
