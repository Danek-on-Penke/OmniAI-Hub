# 07. Протокол Browser Smart-Handoff (Контур D: Backend <-> MV3 Extension)

## 1. Назначение и границы Anti-Ban модели

**Контур D (`web_handoff`)** предназначен для безопасного использования веб-сервисов без публичного или доступного API (`Claude Free`, `Gamma`, `Алиса AI`, `Suno`).

### Фундаментальные правила Контура D
1. **Никакого headless-браузера:** запрещено запускать Playwright/Selenium/Puppeteer против личных или защищённых аккаунтов пользователя.
2. **Работа только в обычном браузере пользователя:** пользователь уже авторизован в своём Chrome или Yandex Browser. Расширение (Manifest V3) работает как локальный помощник внутри видимой вкладки.
3. **Human-in-the-Loop Submit:** расширение подготавливает и вставляет промпт/лирику/параметры в активную форму сайта (или копирует в буфер с подсказкой, если сайт обновил верстку). Финальную отправку/капчу/проверку и нажатие **«Захватить результат»** подтверждает человек.

---

## 2. Механизм первичного сопряжения (Pairing) и аутентификации с Per-Boot токеном

Поскольку локальный backend генерирует **новый случайный `per-boot` Bearer-токен при каждом запуске**, заставлять пользователя вручную копировать токен в расширение после каждой перезагрузки Windows неприемлемо. Для решения задачи вводится одноразовая **Церемония сопряжения (Pairing Ceremony)** с последующим криптографическим обменом токена на каждом старте.

```mermaid
sequenceDiagram
    autonumber
    actor U as Пользователь
    participant UI as OmniAI Hub UI
    participant BE as Backend (127.0.0.1:18470)
    participant DB as SQLite + keyring
    participant EXT as Browser Extension (MV3)

    Note over U,EXT: Фаза 1: Однократное первичное сопряжение (1 раз при установке)
    U->>UI: Нажимает "Подключить расширение браузера"
    UI->>BE: POST /api/v1/auth/pairing/start (Admin Boot Bearer)
    BE-->>UI: Возвращает 8-значный одноразовый pairing_code (TTL 60s)
    U->>EXT: Открывает Popup расширения и вводит pairing_code
    EXT->>EXT: Генерирует локальный 256-bit client_secret
    EXT->>BE: POST /api/v1/auth/pairing/exchange<br/>(Origin: chrome-extension://<id>, pairing_code, client_secret)
    BE->>BE: Проверяет Origin, TTL pairing_code и одноразовость
    BE->>DB: Сохраняет client_id + pinned_extension_id + SHA256(client_secret)
    BE-->>EXT: { client_id, handoff_bearer_token, expires_at }
    EXT->>EXT: Сохраняет client_id + client_secret в chrome.storage.local

    Note over BE,EXT: Фаза 2: Автоматическая авторизация при каждом новом старте Hub / Windows
    EXT->>BE: POST /api/v1/auth/handoff-token<br/>(Origin: chrome-extension://<pinned_id>, client_id, ts, nonce, HMAC_SHA256)
    BE->>DB: Проверка pinned_extension_id, окна ts (+-60s), уникальности nonce и HMAC
    BE-->>EXT: { handoff_bearer_token (scoped только на /handoff/*), boot_id }
    EXT->>BE: WS Connect: ws://127.0.0.1:18470/api/v1/handoff/ws?token=<handoff_bearer_token>
```

### Гарантии безопасности схемы сопряжения
1. **Привязка к ID расширения (`pinned_extension_id`):** при первом успешном `pairing/exchange` backend фиксирует `Origin: chrome-extension://<id>` в `handoff_clients`. Постороннее расширение или обычная веб-страница не сможет использовать даже украденный `client_secret`.
2. **Scope-ограничение токена:** выдаваемый расширению `handoff_bearer_token` имеет права **только** на эндпоинты `/api/v1/handoff/*` и WebSocket `/api/v1/handoff/ws`. Он не может запускать ConPTY-команды, читать файлы проекта или Obsidian.
3. **Защита от Replays и перебора:** `pairing_code` одноразовый, живёт 60 секунд, сгорает после 3 неверных попыток. На этапе `handoff-token` проверяются timestamp (±60 сек) и кэш использованных `nonce`.
4. **Отзыв доступа (Revoke):** в UI настроек OmniAI Hub пользователь может одним кликом отозвать сопряжённое расширение (`DELETE /api/v1/handoff/clients/{id}`).
5. **Динамический порт:** в настройках popup-окна расширения можно указать порт backend (по умолчанию `18470`, синхронно с `OMNIAI_PORT`).

---

## 3. Жизненный цикл Handoff-сессии (`handoff_sessions`)

```mermaid
stateDiagram-v2
    [*] --> CREATED
    CREATED --> DISPATCHED: "Задача отправлена в Extension по WS"
    DISPATCHED --> INJECTED: "Content Script вставил данные в форму вкладки"
    DISPATCHED --> AWAITING_USER_ACTION: "Авто-вставка не удалась -> данные в буфере, тост пользователю"
    INJECTED --> AWAITING_USER_ACTION: "Поля заполнены, ждём действий пользователя на сайте"
    AWAITING_USER_ACTION --> CAPTURED: "Пользователь нажал 'Забрать результат' в overlay/popup"
    CAPTURED --> COMPLETED: "Результат провалидирован и сохранён в чат / Artifact Store"
    AWAITING_USER_ACTION --> EXPIRED: "Таймаут ожидания (по умолчанию 30 мин)"
    CREATED --> CANCELLED: "Отмена пользователем из Hub UI"
    DISPATCHED --> FAILED: "Расширение отключено / критическая ошибка"
```

### Пошаговая механика выполнения
1. **Подготовка (`CREATED`):** Backend формирует структурированный пакет `handoff.dispatch` (включая `session_id`, `target_site` (`claude_free` | `gamma` | `alice_ai` | `suno`), `target_url`, `payload` (текст промпта / style+lyrics / слайды), `return_format` (`markdown` | `audio_url` | `presentation_url` | `file_download`)).
2. **Диспетчеризация (`DISPATCHED`):** Service Worker расширения находит уже открытую вкладку с доменом `target_site` и фокусирует её, либо открывает новую вкладку с `target_url`.
3. **Внедрение (`INJECTED`):**
   - Если пользователь не залогинен на сайте (обнаружен экран логина / кнопка Sign In) — Content Script **не трогает форму**, а показывает ненавязчивый плавающий баннер-оверлей *«OmniAI Hub: войдите в аккаунт и нажмите "Вставить промпт"»*.
   - Если рабочее поле найдено через цепочку устойчивых селекторов (ARIA-роли, `data-testid`, placeholder, contenteditable), Content Script бережно вставляет текст (через безопасный `InputEvent` / `execCommand('insertText')` для совместимости с React/ProseMirror/Lexical в современных SPA) и подсвечивает вставленную форму.
4. **Действие пользователя (`AWAITING_USER_ACTION`):** Пользователь просматривает вставленный запрос, при необходимости корректирует и нажимает кнопку отправки на сайте. В углу вкладки отображается компактный плавающий виджет **«OmniAI Hub Handoff»** с кнопками:
   - *«Забрать последний ответ»*
   - *«Вставить повторно (копировать в буфер)»*
   - *«Отмена»*
5. **Захват результата (`CAPTURED` -> `COMPLETED`):**
   - Пользователь нажимает *«Забрать последний ответ»* в оверлее (или кликает *«Получить из буфера/вкладки»* в самом OmniAI Hub).
   - Content Script извлекает последний блок ответа (текст/Markdown, ссылки на сгенерированные аудио/презентацию или скачанный артефакт через `chrome.downloads` API с разрешения пользователя) и отправляет событие `handoff.capture` в Backend.
   - Backend сохраняет результат в историю диалога или `Artifact Store` (если Handoff был шагом пайплайна) и переводит сессию в `COMPLETED`.

---

## 4. Адаптеры целевых площадок (Контур D)

| Площадка (`target_site`) | Целевой URL | Что передаётся в `payload` | Что захватывается обратно | Запасной режим при смене DOM |
| :--- | :--- | :--- | :--- | :--- |
| **`claude_free`** | `https://claude.ai/*` | Системные инструкции + текст задачи + фрагменты кода/Obsidian | Текст последнего ответа + блоки кода / содержимое Artifact | Копирование промпта в буфер + чтение выделенного текста/буфера |
| **`gamma`** | `https://gamma.app/*` | Структурированный outline слайдов (с разделителями карточек), язык, тема, число карточек | Ссылка на созданную презентацию + скачанный `.pdf`/`.pptx` (если пользователь экспортировал) | Копирование markdown-структуры + вставка URL результата пользователем |
| **`alice_ai`** | `https://alice.yandex.ru/*` *(или веб-интерфейс Алисы)* | Промпт на русском языке + контекст | Текстовый ответ Алисы | Копирование в буфер + захват выделения |
| **`suno`** | `https://suno.com/create` | `custom_mode: true`, `title`, `style_prompt` (до 200 симв.), `lyrics` (со структурными тегами), `instrumental` | Ссылки на сгенерированные вариации трека / аудио-файл `.mp3` в `Artifact Store` | Пошаговое копирование полей `Style` и `Lyrics` из оверлея расширения |

---

## 5. Обработка сбоев расширения (Failure Modes)

- **Расширение не запущено или браузер закрыт:** при проверке Gate 6 (см. [02_ROUTING_AND_QUOTA_ENGINE.md](02_ROUTING_AND_QUOTA_ENGINE.md)) Rule Engine видит отсутствие активного WS-клиента, предупреждает пользователя в Routing Receipt (*«Расширение не подключено»*) и предлагает либо открыть браузер, либо переключиться на резервный API/локальный контур.
- **Смена DOM-селекторов на сайте (Claude/Suno/Gamma обновили UI):** если цепочка селекторов не нашла поле ввода, статус переходит в `AWAITING_USER_ACTION` с флагом `fallback_clipboard: true` — промпт автоматически помещается в буфер обмена (по клику пользователя в оверлее или активном окне), а после генерации результат можно забрать через выделение текста + кнопку оверлея *«Отправить выделенное в Hub»*.
- **Разрыв WebSocket во время ожидания ответа человека:** состояние `handoff_session` хранится в SQLite; при переподключении расширение синхронизирует активные `session_id` и может доставить захваченный результат даже после перезапуска Service Worker (в MV3 Service Worker усыпляется через 30с простоя — поэтому при активной `handoff_session` используется `chrome.alarms` / Content Script ping + REST fallback `POST /api/v1/handoff/sessions/{id}/submit`).
