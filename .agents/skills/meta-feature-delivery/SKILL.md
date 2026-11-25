---
name: meta-feature-delivery
description: "Композитный Мета-скилл сквозной поставки фич сложности 3-5: сбор контекста Obsidian/AGENTS.md, планирование DAG и заморозка контрактов, параллельное исполнение в git worktree, аудит границ/тестов и обновление проектной памяти."
version: 1.0.0
categories: [5, 6, 7, 8]
triggers:
  - "реализовать фичу"
  - "новая функциональность"
  - "multi-agent feature"
  - "архитектурный рефакторинг"
  - "end-to-end delivery"
is_meta_skill: true
composed_skills:
  - "obsidian-context-scout"
  - "contract-dag-architect"
  - "code-worker-executor"
  - "security-qa-reviewer"
required_contours: ["direct_api", "cli_agent_bridge"]
required_mcp_tools: ["obsidian_search", "project_context_get"]
---

# Мета-скилл сквозной поставки фичи (`meta-feature-delivery`)

Данный Мета-скилл координирует полный цикл **Zero-Collision** разработки фичи в OmniAI Hub, поэтапно активируя дочерние контексты по принципу Progressive Disclosure.

---

## Фаза 1. Разведка и сбор контекста (`obsidian-context-scout`)
1. Прочитать `AGENTS.md` целевого проекта и зафиксировать канонический словарь, стек и границы модулей.
2. Вызвать MCP-инструмент `obsidian_search` по ключевым архитектурным паттернам и известным ограничениям Windows 11.
3. Проверить актуальное дерево файлов репозитория и убедиться, что рабочее дерево Git чистое.

## Фаза 2. Проектирование DAG и Contract Freeze (`contract-dag-architect`)
1. Сформировать план строго по `schemas/dag-plan.schema.json`.
2. Выделить все изменения общих файлов (`schemas/*`, `AGENTS.md`, `pyproject.toml`, `package.json`) в `contract_freeze_steps`.
3. Разбить реализацию на узлы `tasks[]` так, чтобы у любых параллельных узлов списки `allowed_paths` **не пересекались**.
4. Запросить подтверждение пользователя (`approval_type = DAG_PLAN`).
5. После `Approve` создать `rollback_tag` и выполнить `contract_freeze_steps` на базовой ветке **до** создания `git worktree`.

## Фаза 3. Изолированное исполнение воркерами (`code-worker-executor`)
Для каждого готового по зависимостям узла DAG:
1. Создать `git worktree` в коротком пути `%LOCALAPPDATA%\OmniAIHub\wt\` с `core.longpaths=true` и `core.autocrlf=input`.
2. Запустить назначенного CLI-агента через Windows ConPTY (`PYTHONUTF8=1`, изолированный прокси по `proxy_policy`, привязка к Win32 Job Object).
3. Передать воркеру строго его `allowed_paths`, `forbidden_paths` и требование сохранить отчёт в `.hub/reports/task-<task_key>.md`.

## Фаза 4. Verification Gate & QA (`security-qa-reviewer`)
1. Выполнить `git diff --name-only` и заблокировать узел при выходе за `allowed_paths` (`PATH_BOUNDARY_VIOLATION`).
2. Проверить отсутствие утечек секретов, соблюдение Guardrails и прогнать `verification_commands`.
3. При ошибке запустить цикл Self-Heal (строго <= 3 попыток), затем эскалировать пользователю (`ESCALATED`).

## Фаза 5. Слияние и закрытие цикла (Только Оркестратор)
1. Показать пользователю сводный Diff в Monaco Diff Viewer и дождаться `MERGE_WORKTREE` Approve.
2. Выполнить слияние веток в топологическом порядке, прогнать `post_merge_verification_commands` и очистить worktree.
3. **Исключительно Оркестратор** обновляет `AGENTS.md` на основе отчётов `.hub/reports/task-*.md` и при необходимости сохраняет архитектурный конспект в Obsidian Vault.
