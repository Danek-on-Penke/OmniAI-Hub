# 06. Сеть, изоляция прокси, секреты и песочница безопасности (Windows 11)

## 1. Per-Provider Proxy Isolation (без глобального VPN)

Использование системного VPN на Windows 11 для одновременной работы с российскими (GigaChat, Алиса AI, SaluteSpeech) и зарубежными сервисами (Google/Antigravity/Gemini, OpenAI, Kimi) создаёт высокий риск гео-скачков, конфликтов маршрутизации и блокировки аккаунтов. В OmniAI Hub сетевая политика задаётся **изолированно на уровне каждого провайдера** через `httpx.AsyncClient` пулы и изолированные `env` для ConPTY.

```mermaid
flowchart LR
    subgraph Hub["OmniAI Hub Network Router"]
        P1["GigaChat / SaluteSpeech / Ollama / GigaAM<br/>policy = DIRECT"]
        P2["Google / Gemini / Antigravity<br/>policy = STATIC_PINNED_PROXY (DE)"]
        P3["OpenAI / Perplexity / Fal.ai / Exa<br/>policy = PROXY_POOL"]
    end

    GeoCheck{"Geo-Drift Check<br/>(IP + Country == expected?)"}

    P1 -->|"Напрямую (NO_PROXY)"| RU["РФ-сервисы и Localhost"]
    P2 --> GeoCheck
    GeoCheck -- "MATCH (DE)" --> Pin["Выделенный резидентный<br/>SOCKS5H (Static Pin)"] --> Google["Google / Gemini"]
    GeoCheck -- "MISMATCH / LEAK" --> Block["GEO_BLOCKED<br/>Circuit Breaker = OPEN<br/>Алерт пользователю"]
    P3 --> Pool["Пул прокси (Sticky/Failover)<br/>SOCKS5H / HTTP"] --> Foreign["Зарубежные API"]
```

### 1.1. Три политики маршрутизации (`proxy_policy`)
| Политика | Назначение | Технические правила |
| :--- | :--- | :--- |
| **`DIRECT`** | Локальные рантаймы (`127.0.0.1`), РФ-провайдеры (GigaChat, SaluteSpeech, Яндекс/Алиса), доступные без прокси сервисы | Прямое TCP-соединение; в ConPTY принудительно очищаются `HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY` от возможных системных переменных Windows |
| **`STATIC_PINNED_PROXY`** | Чувствительные к смене географии и IP аккаунты (в первую очередь Google/Gemini/Antigravity) | Жёсткая привязка к одному `proxy_profile_id` (резидентный SOCKS5/HTTP прокси одной страны). Запрещена авто-ротация на другой IP при ошибке! |
| **`PROXY_POOL`** | Отказоустойчивые зарубежные API (OpenAI, DeepSeek, Kimi, Perplexity, Fal.ai, Replicate, ElevenLabs) | Основной прокси + список резервных прокси в профиле. При сетевом таймауте переключается на следующий узел пула без изменения аккаунтной привязки чувствительных сервисов |

### 1.2. Защита от DNS-утечек и Geo-Drift Protection
1. **Remote DNS Resolution (`socks5h://`):** все SOCKS5-прокси обязаны использовать схему `socks5h://` (DNS-резолвинг выполняется на стороне прокси-сервера, а не через локальный DNS провайдера пользователя).
2. **Pre-Flight Geo-Drift Check (`POST /api/v1/proxies/check-geo` и авто-проверка):**
   - Перед стартом сессии для любого провайдера с `proxy_policy = "STATIC_PINNED_PROXY"` (и периодически раз в `geo_check_ttl_sec`, по умолчанию `300` секунд) выполняется лёгкий HTTPS-запрос к конфигурируемому эхо-эндпоинту определения egress IP/страны (через тот же прокси-клиент).
   - Сравнивается полученный `country_code` с `proxy_profiles.expected_country` (и опционально `expected_ip_cidr` / `expected_asn`).
   - **Действие при расхождении (Geo-Drift):**
     1. Запрос к целевому провайдеру **не отправляется вообще**.
     2. Провайдер помечается `provider_health = "GEO_BLOCKED"`, его Circuit Breaker переводится в `OPEN` с блокировкой авто-восстановления до вмешательства пользователя.
     3. Генерируется событие `circuit.changed` и запись в `audit_logs`.
3. **Изоляция ConPTY-процессов:** при запуске CLI-агентов (Контур C) proxy URI с учётными данными из `keyring` передаётся **только в словарь `env` конкретного процесса ConPTY**, без изменения переменных среды Windows (`HKCU\Environment`) или глобального `~/.gitconfig`.

---

## 2. Хранение секретов и Secret Redaction Middleware

### 2.1. Windows Credential Manager (`keyring`)
- Все конфиденциальные данные (API-ключи, пароли/логины прокси, OAuth/session-секреты MCP, хэш-соль/секреты сопряжения) хранятся **исключительно** в Windows Credential Manager через библиотеку Python `keyring` (бэкенд `WinVaultKeyring`).
- Именование записей: `service = "OmniAIHub"`, `username = "<category>:<entity_id>"` (например, `provider:openai`, `proxy:de_residential_1`, `handoff:client_master`).
- В YAML-файлах (`providers.yaml`) и таблицах SQLite хранится только строковая ссылка `keyring://OmniAIHub/provider:openai`.
- **Запрещено:** передавать секреты в аргументах командной строки (где их видно через `Get-Process` / Task Manager / `wmic`), писать их в `.hub/state.json` или `logs/`. Для CLI-агентов секреты передаются через изолированный блок `env` или `stdin`.

### 2.2. Secret Redaction Middleware
Единый синглтон `SecretRedactor` держит в оперативной памяти актуальную Aho-Corasick / regex-таблицу всех загруженных секретов (длиной >= 8 символов) плюс типовые паттерны токенов (`sk-...`, `AIza...`, `xoxb-...`, `ghp_...`, `socks5h://user:pass@`, `Bearer ...`).
Любая строка, проходящая через:
- структурированные логи приложения (`logs/*.jsonl`);
- стриминг ConPTY (`pty.output`) в WebSocket и UI;
- диагностику/stderr Verification Gate, передаваемую на самоисправление;
- запись в `audit_logs` и `.hub/reports/*.md`
проходит принудительную замену чувствительных фрагментов на `[REDACTED:<hint>]`.

---

## 3. Трёхуровневые Guardrails и защита от Path Traversal (Windows 11)

### 3.1. Политика исполнения команд (`guardrail_decision`)
Каждая shell-команда (от ConPTY-агента, скрипта скилла или mutating MCP-инструмента) до выполнения разбирается парсером команд и классифицируется по правилам `configs/guardrails.example.yaml`:

| Уровень | Значение | Поведение системы | Примеры |
| :--- | :--- | :--- | :--- |
| **`AUTO_ALLOW`** | Безопасные операции чтения и проверок внутри worktree | Выполняется сразу, факт пишется в `audit_logs` | `git status`, `git diff`, `pytest`, `ruff check`, `mypy`, `npm run typecheck`, `npm test`, `cargo check` |
| **`ASK_USER`** | Потенциально значимые или сетевые/мутирующие действия | Выполнение блокируется, в UI уходит `approval.requested` (`GUARDRAIL_COMMAND`), ждёт `Approve` / `Reject` | `pip install`, `npm install`, `git push`, `git reset --hard`, удаление >5 файлов, запуск скрипта из `.agents/skills/*/scripts/` |
| **`HARD_DENY`** | Деструктивные команды, эскалация привилегий, доступ к секретам/системе | Мгновенная жёсткая блокировка без кнопки «Разрешить», инцидент в `audit_logs` | `cmdkey /list`, `reg add/delete` в `HKLM`/`HKCU`, чтение `%USERPROFILE%\.ssh`, `Format-Volume`, `Remove-Item -Recurse C:\`, `curl` с подстановкой env-секретов, `Set-ExecutionPolicy Bypass`, `powershell -EncodedCommand` |

> **Защита от обхода через цепочки команд:** команды вида `pytest && cmdkey /list` или переданные через `powershell -enc ...` / backticks разбираются AST/лексером; если хотя бы один сегмент даёт `HARD_DENY` — вся команда получает `HARD_DENY`; если есть `ASK_USER` — вся команда требует подтверждения.

### 3.2. Защита от Path Traversal и Win32-атак на файловую систему
Все операции чтения/записи файлов (агентами, MCP-сервером, пайплайнами, Artifact Store) проходят через `SafePathResolver`:
1. **Декодирование и запрет спец-синтаксиса Windows:**
   - Блокировка UNC-путей (`\\server\share`), префиксов устройств Win32 (`\\?\`, `\\.\`).
   - Блокировка NTFS Alternate Data Streams (наличие `:` в пути после буквы диска `C:\`, например `note.md:hidden`).
   - Блокировка зарезервированных имён Win32 (`CON`, `PRN`, `AUX`, `NUL`, `COM1..COM9`, `LPT1..LPT9` с любым расширением).
2. **Канонизация и проверка границ:**
   - Вычисляется `resolved_target = Path(base_dir, user_path).resolve(strict=False)` и `resolved_base = Path(base_dir).resolve(strict=True)`.
   - Для существующих промежуточных сегментов проверяется отсутствие symlink / NTFS junction (`os.path.islink` и reparse points `FILE_ATTRIBUTE_REPARSE_POINT`), выводящих за пределы `resolved_base`.
   - Сравнение выполняется case-insensitive (`str(resolved_target).lower()` против `str(resolved_base).lower()`) с помощью `Path.is_relative_to`.
3. **Жёсткий чёрный список защищённых директорий (`protected_paths`):**
   Даже при случайном открытии проекта в родительской папке абсолютно запрещён доступ к:
   - `%USERPROFILE%\.ssh`, `%USERPROFILE%\.aws`, `%USERPROFILE%\.gnupg`, `%USERPROFILE%\.kube`
   - Профилям браузеров (`%LOCALAPPDATA%\Google\Chrome\User Data`, `%LOCALAPPDATA%\Yandex\YandexBrowser\User Data`, cookies/Login Data)
   - Системным каталогам Windows (`C:\Windows`, `C:\Program Files`, `C:\Program Files (x86)`, `C:\ProgramData\Microsoft`)
   - Хранилищу секретов и системным таблицам самого Hub при обращении через MCP/воркеров.

---

## 4. Неизменяемый журнал аудита (`audit_logs`)

Каждое критически важное действие в системе оставляет запись в таблице `audit_logs`:
- **События:** `APP_BOOT`, `AUTH_FAILURE`, `ORIGIN_BLOCKED`, `PAIRING_CREATED`, `GEO_DRIFT_DETECTED`, `GUARDRAIL_BLOCKED`, `GUARDRAIL_APPROVED`, `WORKTREE_CREATED`, `WORKTREE_MERGED`, `WORKTREE_ROLLBACK`, `MCP_TOOL_CALL`, `OBSIDIAN_NOTE_WRITTEN`, `HANDOFF_DISPATCHED`, `CIRCUIT_OPENED`, `SECRET_UPDATED`.
- **Защита целостности на двух уровнях:**
  1. **Уровень БД (SQLite Triggers):** в `schemas/database.sql` определены триггеры `BEFORE UPDATE ON audit_logs` и `BEFORE DELETE ON audit_logs`, вызывающие `RAISE(ABORT, 'audit_logs is append-only')`.
  2. **Криптографическая цепочка хэшей (Hash-Chain):** каждая новая строка вычисляет `entry_hash = SHA256(prev_hash || created_at || event_type || actor || payload_json)`. В интерфейсе настроек/безопасности доступна кнопка проверки целостности цепочки.
