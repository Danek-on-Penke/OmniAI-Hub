# 04. Мультиагентный Оркестратор кода (Zero-Collision Architecture)

## 1. Матрица режимов программирования

| Сложность (`complexity`) | Критерии задачи | Режим (`execution_mode`) | Изоляция | Утверждение (HITL) |
| :---: | :--- | :--- | :--- | :--- |
| **1–2** | Вопрос по коду, объяснение, небольшой однофайловый патч / сниппет | `direct_chat` | Без worktree (пользователь применяет патч или копирует) | Не требуется |
| **3** | Локальная фича или багфикс в 1–4 файлах одного модуля, генерация тестов | `single_cli_agent` | 1 выделенный `git worktree` и ветка; 1 узел DAG | Опционально (при командах уровня `ASK_USER` и перед мёржем) |
| **4–5** | Многомодульная фича, изменение схемы + бэкенд + UI, рефакторинг с параллельными воркерами | `multi_agent_orchestrator` | Отдельный `git worktree` на каждый параллельный/последовательный узел DAG | **Обязательно:** 1) Утверждение DAG-плана, 2) Команды `ASK_USER`, 3) Merge Gate |

---

## 2. Полный четырёхфазный жизненный цикл оркестрации

```mermaid
stateDiagram-v2
    [*] --> PLANNING
    PLANNING --> AWAITING_PLAN_APPROVAL: "DAG-план сгенерирован и провалидирован"
    AWAITING_PLAN_APPROVAL --> CANCELLED: "Отклонено пользователем"
    AWAITING_PLAN_APPROVAL --> CONTRACT_FREEZING: "Утверждено (HITL Approve)"
    CONTRACT_FREEZING --> EXECUTING: "Общие контракты применены на базовой ветке"
    EXECUTING --> VERIFYING: "Все узлы DAG завершены"
    VERIFYING --> EXECUTING: "Ошибка проверки -> Self-Heal (<= 3 попыток)"
    VERIFYING --> FAILED: "Исчерпаны 3 попытки -> Эскалация пользователю"
    VERIFYING --> AWAITING_MERGE_APPROVAL: "Все гейты (diff + lint + tests) пройдены"
    AWAITING_MERGE_APPROVAL --> MERGING: "Пользователь подтвердил Merge"
    AWAITING_MERGE_APPROVAL --> ROLLED_BACK: "Пользователь отклонил / откатил"
    MERGING --> COMPLETED: "Слияние веток + обновление AGENTS.md + очистка worktrees"
    MERGING --> ROLLED_BACK: "Конфликт мёржа / откат к snapshot"
```

### Последовательность взаимодействия компонентов (4 фазы)

```mermaid
sequenceDiagram
    autonumber
    actor U as Пользователь
    participant OR as Orchestrator Core
    participant PL as Planner Model (Reasoning)
    participant GIT as Git & Worktree Manager
    participant PTY as Windows ConPTY Runner
    participant VG as Verification Gate

    Note over OR,PL: Фаза 1: Планирование и заморозка контрактов
    OR->>PL: AGENTS.md + дерево файлов + релевантные чанки Obsidian
    PL-->>OR: DAG JSON (dag-plan.schema.json) с непересекающимися allowed_paths
    OR->>OR: Валидация отсутствия пересечений allowed_paths у параллельных узлов
    OR-->>U: WS approval.requested (DAG_PLAN)
    U-->>OR: Approve DAG_PLAN
    OR->>GIT: Создание snapshot-тега + применение shared_contracts на базовой ветке (Contract Freeze)

    Note over OR,GIT: Фаза 2: Изоляция через git worktree
    loop Для каждого готового узла DAG
        OR->>GIT: git worktree add <short_path> -b hub/run-<id>/task-<id>
        GIT-->>OR: Worktree готов (WORKTREE_READY)

        Note over OR,PTY: Фаза 3: Исполнение (ConPTY)
        OR->>PTY: Запуск CLI-агента (Codex / Kimi Code / Freebuff / Gemini CLI) с PYTHONUTF8=1 + Proxy Env
        PTY-->>U: Стриминг stdout/stderr через WS (pty.output)
        PTY-->>OR: Завершение процесса + отчёт .hub/reports/task-<id>.md

        Note over OR,VG: Фаза 4: Верификация (Per-Task Gate)
        OR->>VG: git diff --name-only проверка allowed_paths + lint + tests
        alt Нарушение allowed_paths или падение тестов (attempt < 3)
            VG->>PTY: Возврат stderr/нарушений воркеру (SELF_HEALING)
        else Проверка пройдена
            VG-->>OR: Узел COMPLETED
        end
    end

    OR-->>U: WS approval.requested (MERGE_WORKTREE) + сводный Diff Review
    U-->>OR: Approve Merge
    OR->>GIT: Последовательный merge в целевую ветку + обновление AGENTS.md Оркестратором + prune worktrees
```

---

## 3. Детализация по фазам

### Фаза 1. Планирование и заморозка контрактов (Planner & Contract Freeze)
1. **Вход Планировщика:** сильная reasoning-модель (`code_planner`, например Kimi K3.1 Pro, GPT-6 Astra, Gemini 2.5/3 Pro) получает:
   - Содержимое `AGENTS.md` проекта.
   - Дерево файлов репозитория (с фильтрацией `.git/`, `node_modules/`, `.venv/`, `target/`).
   - Список доступных CLI-агентов (Контур C) и активированные скиллы.
2. **Генерация DAG (`schemas/dag-plan.schema.json`):**
   - Определяются общие изменения (`contract_freeze_steps`): правки `schemas/*`, общих типов/интерфейсов, `pyproject.toml`/`package.json`, миграций БД.
   - Определяются узлы исполнения (`tasks[]`): `task_id`, `depends_on[]`, `assigned_provider_id`, `allowed_paths[]`, `forbidden_paths[]`, `verification_commands[]`, `acceptance_criteria[]`.
3. **Математическая проверка Zero-Collision до показа пользователю:**
   - Детерминированный валидатор проверяет, что для любых двух узлов $A$ и $B$, которые могут выполняться параллельно (ни один не зависит транзитивно от другого), пересечение их `allowed_paths` (с учётом glob-масок и вложенных директорий) **пусто**.
   - Ни одному обычному воркеру не разрешается включать в `allowed_paths` shared-файлы (`AGENTS.md`, `schemas/*`, `pyproject.toml`, `package.json`, `Cargo.toml`).
4. **Human-in-the-Loop (HITL):** план с визуальным DAG и оценкой стоимости/времени отправляется пользователю (`approval.requested` типа `DAG_PLAN`). До явного `Approve` не создаётся ни одной ветки и не запускается ни один агент.
5. **Contract Freeze:** после утверждения Оркестратор создаёт точку отката (`git tag hub-rollback-<run_id>`) и применяет/проверяет `contract_freeze_steps` на базовой ветке **до создания** worktree воркеров. Все воркеры стартуют от уже зафиксированного коммита контрактов.

### Фаза 2. Изоляция через `git worktree` (Windows 11 Safe)
1. **Предполетная проверка Git-репозитория:**
   - Проверка, что в базовой ветке нет несохранённых конфликтующих изменений (если рабочее дерево грязное — предложение пользователю сделать auto-stash или прервать запуск).
   - Принудительное выставление локальных параметров репозитория:
     - `git config core.longpaths true`
     - `git config core.autocrlf input`
2. **Короткие пути Worktree:**
   - Чтобы не упереться в лимит Win32 `MAX_PATH` (260 символов при сборках Node/Rust/Python), worktree создаются не глубоко внутри проекта, а по короткому пути:
     `%LOCALAPPDATA%\OmniAIHub\wt\<run_short_8>\<task_short_8>` (переопределяется через `OMNIAI_WORKTREE_DIR`).
   - Ветка именуется строго `hub/run-<run_short_8>/task-<task_id>`.
3. **Защита от зависших worktree:** перед созданием и при старте приложения Оркестратор сверяет таблицу `worktrees` в SQLite со списком `git worktree list --porcelain` и выполняет `git worktree prune` для осиротевших записей (после аварийного закрытия ПК).

### Фаза 3. Исполнение через Windows ConPTY (`pywinpty`)
Многие современные CLI-агенты (`Codex CLI`, `Kimi Code`, `Gemini CLI`, `Freebuff`, `Aider`, `OpenCode`) используют TUI-элементы, прогресс-бары, цветной ANSI-вывод или интерактивные запросы, которые ломаются при обычном `subprocess.PIPE`.
- **ConPTY-обёртка (`pywinpty`):**
  - Для каждого узла запускается псевдотерминал Windows ConPTY с настраиваемым размером (`cols=120, rows=40`), динамически синхронизируемым с UI по событию `pty.resize`.
  - **Принудительная UTF-8 среда:** перед запуском в окружение процесса инжектируются:
    `PYTHONUTF8=1`, `PYTHONIOENCODING=utf-8`, `TERM=xterm-256color`, `FORCE_COLOR=1`, `NO_INTERACTION_IF_SUPPORTED` (при headless-флагах), а также кодовая страница UTF-8 (`65001`).
  - **Proxy Env Injection:** если выбранный CLI-провайдер имеет `proxy_policy != "DIRECT"`, в изолированное окружение **только этого PTY-процесса** подставляются `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`, `NO_PROXY=127.0.0.1,localhost`. Секреты прокси и ключи передаются только в память дочернего процесса и вырезаются из всех логов через `SecretRedactor`.
  - **Инжекция задания и скиллов:** воркер получает системный промпт-задание (включающий явный перечень его `allowed_paths`, запрет на редактирование shared-файлов, требование писать отчёт только в `.hub/reports/task-<task_id>.md` и загруженное тело активированных `SKILL.md`).
  - **Job Object (Win32):** PID процесса `pywinpty` немедленно привязывается к Win32 **Job Object** с флагом `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`. При отмене задачи, таймауте (`task_timeout_sec`) или падении OmniAI Hub Windows гарантированно убивает всё дерево дочерних процессов (`node.exe`, `python.exe`, `cargo.exe`), освобождая файловые блокировки перед удалением worktree.
  - **Двунаправленный стриминг и перехват:**
    - Вывод потока проходит через `SecretRedactor` и транслируется в UI (`pty.output`) + пишется в кольцевой буфер и лог-файл запуска.
    - Пользователь в любой момент может кликнуть в терминал задачи в UI и ввести текст/подтверждение (`pty.input`).
    - Параллельно `QuotaStderrParser` отслеживает известные сигнатуры исчерпания квоты CLI-подписки.

### Фаза 4. Verification Gate, Self-Heal и Слияние
Для каждого завершившегося узла DAG запускается автоматический Verification Gate:
1. **Аудит границ `allowed_paths`:**
   - Выполняется `git -C <worktree_path> status --porcelain` и `git diff --name-only <base_commit>..HEAD` (с учётом untracked файлов, исключая `.hub/reports/task-<task_id>.md`).
   - Все пути нормализуются в POSIX-формат с case-insensitive проверкой для Windows.
   - Если найден хотя бы 1 файл за пределами `allowed_paths` или в `forbidden_paths` — гейт немедленно возвращает ошибку `PATH_BOUNDARY_VIOLATION` (если воркер случайно поправил чужой файл — в режиме `SELF_HEALING` ему отдаётся команда откатить лишний файл `git checkout -- <path>`).
2. **Проверка отчёта воркера:** обязательное наличие непустого `.hub/reports/task-<task_id>.md`.
3. **Запуск проверок:** выполняются `verification_commands[]` (например, `ruff check`, `mypy`, `pytest`, `npm run typecheck`) в среде этого worktree, проходя через политику Guardrails.
4. **Ограниченный цикл самоисправления (Bounded Self-Heal Loop):**
   - При провале проверки или нарушении путей счётчик `attempt` увеличивается (`max_attempts = 3`).
   - Воркеру передаётся структурированный фидбэк с точным `stderr`, списком нарушенных путей и указанием оставшихся попыток.
   - После исчерпания 3 попыток задача переходит в статус `ESCALATED`, а пользователь получает уведомление в UI (можно переназначить задачу более сильной модели, поправить вручную в worktree или отменить).
5. **Слияние и обновление `AGENTS.md`:**
   - После прохождения всех узлов формируется сводный Diff (всех изменённых файлов относительно `base_commit`) и запрашивается `MERGE_WORKTREE` HITL-утверждение.
   - При `Approve` Оркестратор последовательно сливает ветки узлов в порядке топологической сортировки DAG (`git merge --no-ff` или rebase/squash по настройке), прогоняет финальную интеграционную проверку на объединённом коде, удаляет временные worktree (`git worktree remove`) и ветки.
   - **Единственный писатель `AGENTS.md`:** если в ходе прогона добавились новые модули, команды сборки или архитектурные инварианты, **исключительно Оркестратор** формирует финальный патч в `AGENTS.md` по данным отчётов `.hub/reports/task-*.md` и коммитит его.

---

## 4. Специфические Failure Modes на Windows 11 и их митигация

| Сбой Windows 11 | Причина | Архитектурная защита |
| :--- | :--- | :--- |
| **`git worktree remove` падает с `PermissionError` / `Access Denied`** | Фоновый процесс (`node.exe`, `tsc`, `pytest`, антивирус Defender) держит дескриптор файла внутри worktree | 1) Завершение через Job Object; 2) Задержка 300 мс + 3 retry-попытки удаления; 3) Если папка всё ещё заблокирована (например, индексатором), помечается `pending_cleanup` и дочищается фоновым сборщиком |
| **Сломанная кириллица (`╨Я╤А╨╕╨▓╨╡╤В`) в CLI-логах** | Локаль Windows Console по умолчанию (`cp866`/`cp1251`) | Принудительные `PYTHONUTF8=1`, `PYTHONIOENCODING=utf-8`, `chcp 65001` при старте ConPTY + декодирование байтов UTF-8 с `errors='replace'` на границе чанков |
| **Ложный массовый diff на тысячах строк** | Автоконвертация `LF <-> CRLF` в Git | Принудительный `core.autocrlf=input` в конфиге worktree при создании |
| **`FileNotFoundError` при `npm` / `cargo` внутри глубоких путей** | Лимит Windows API `MAX_PATH = 260` | Короткий корень `%LOCALAPPDATA%\OmniAIHub\wt\` + `git config core.longpaths true` |
| **Множественные `npx.cmd` / `codex.cmd` не запускаются через `CreateProcess`** | В Windows `.cmd`/`.bat` нельзя запускать напрямую без `cmd.exe /c` или разрешения полного пути через `shutil.which` | Pre-resolve бинарника через `shutil.which`; для `.cmd`/`.bat` обёртка через `cmd.exe /d /s /c ...` с корректным экранированием кавычек в ConPTY |
