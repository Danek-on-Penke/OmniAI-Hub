# 05. Движок специализированных мультимодальных пайплайнов

## 1. Универсальная плагинная модель пайплайнов

Сложные мультимодальные задачи не решаются одним вызовом чата: они требуют цепочки разнородных провайдеров (например, LLM + RAG + локальная нейросеть генерации речи + постобработка аудио + сохранение файла). Движок пайплайнов реализует единый декларативный контракт по схеме `schemas/pipeline-manifest.schema.json`.

### Четырёхступенчатая анатомия каждого шага (`Stage`)

```mermaid
flowchart LR
    In["Входные данные<br/>(Text / Obsidian / Files)"]
    S["Stage<br/>(Provider Execution:<br/>API / Local / Handoff / Skill)"]
    T["Transform<br/>(Нормализация / Regex /<br/>JSON Parse / FFmpeg)"]
    QG{"Quality Gate<br/>(Авто-валидация /<br/>Critic LLM / Audio Check)"}
    AS[("Artifact Store<br/>%LOCALAPPDATA%\\OmniAIHub\\artifacts")]
    Retry["Retry / Fallback Stage<br/>(до max_retries)"]

    In --> S --> T --> QG
    QG -- "PASS" --> AS
    QG -- "FAIL" --> Retry --> S
    AS -- "Следующий Stage" --> S
```

### Контракт сущностей движка
- **`pipeline_manifest` (YAML/JSON в `pipelines/<id>/pipeline.yaml`):** описывает входную форму UI (`inputs_schema`), список этапов `stages[]`, политику fallback каждого этапа, правила Quality Gate и тип выходного артефакта.
- **`pipeline_runs` (SQLite):** состояние прогона (`PENDING`, `RUNNING`, `AWAITING_HANDOFF`, `QUALITY_GATE_FAILED`, `COMPLETED`, `FAILED`, `CANCELLED`), текущий шаг, накопленные метрики стоимости и времени.
- **`Artifact Store` (`pipeline_artifacts` + ФС):**
  - Путь по умолчанию: `%LOCALAPPDATA%\OmniAIHub\artifacts\<YYYY-MM>\<pipeline_run_id>\` (переопределяется `OMNIAI_ARTIFACTS_DIR`).
  - Для каждого артефакта сохраняются `artifact_id`, `mime_type`, `file_path`, `size_bytes`, `sha256`, `metadata_json` (длительность аудио, разрешение картинки, список источников исследования, промпт).
  - Политика очистки: помеченные `pinned=true` хранятся бессрочно; временные промежуточные файлы (например, несжатые WAV-черновики) могут очищаться по TTL (по умолчанию 30 дней).

---

## 2. Пять эталонных мультимодальных пайплайнов

### Пайплайн 1: Текст в авторском стиле (`author_style_text`)
**Категория:** `3` (`copywriting_editing_translation`) | **Режим:** полностью локальный или гибридный.

```mermaid
flowchart LR
    U["Тема + целевой формат + длина"] --> R["Stage 1: Style & Fact RAG<br/>(Obsidian RRF: type='style_sample'<br/>+ тематические заметки)"]
    R --> SK["Stage 2: Load Skill<br/>(author-style-writer SKILL.md)"]
    SK --> GEN["Stage 3: Draft Generator<br/>(Kimi / OpenAI / Claude Handoff / Local)"]
    GEN --> CRIT["Stage 4: Anti-Cliché Critic LLM<br/>(проверка на ИИ-штампы, ритм, тон)"]
    CRIT -- "Найден 'пластик' / штампы" --> REW["Stage 5: Targeted Rewrite"]
    CRIT -- "Score >= 0.8" --> ART["Artifact Store: .md + diff черновика"]
    REW --> ART
```

- **Детали этапов:**
  1. *Obsidian Style Extraction:* извлекает 3–5 релевантных эталонных текстов автора (тег `#мой-стиль` или `type: style_sample`) и формирует динамический Few-Shot блок (стилистические маркеры: длина предложений, степень формальности, любимые переходы, запрещённые слова).
  2. *Draft Generation:* генерирует черновик с сохранением фактов из контекста.
  3. *Critic Quality Gate:* отдельный проход (можно на быстрой/локальной модели или другой LLM) ищет типичные клише (*«В современном мире»*, *«Таким образом, подводя итог»*, чрезмерные буллиты), оценивает соответствие тона по шкале `0..1`. При оценке `< 0.8` (максимум 2 итерации) передаёт конкретные замечания на переписывание.
- **Выход:** Markdown-артефакт в Artifact Store + опциональная кнопка *«Сохранить в Obsidian»*.

---

### Пайплайн 2: Генерация аудио с голосом пользователя из текста (`voice_clone_tts`)
**Категория:** `15` (`tts_voice_cloning_realtime`) | **Контуры:** `direct_api` (Fish Audio / ElevenLabs) или `local_runtime` (F5-TTS / XTTS-v2).

```mermaid
flowchart LR
    Txt["Исходный текст (RU/EN,<br/>формулы, числа, аббревиатуры)"] --> Norm["Stage 1: LLM Text Normalizer<br/>(раскрытие дат/чисел/единиц,<br/>расстановка ударений '+', паузы)"]
    Norm --> Chunk["Stage 2: Semantic Chunking<br/>(разбивка по 250-400 символов<br/>по знакам препинания)"]
    Chunk --> TTS{"Выбор TTS-бэкенда"}
    TTS -- "Local Privacy / Free" --> Loc["Stage 3A: F5-TTS / XTTS-v2<br/>(Loopback HTTP + ref_audio.wav)"]
    TTS -- "Cloud Quality" --> Cloud["Stage 3B: Fish Audio / ElevenLabs API<br/>(voice_id из профиля)"]
    Loc --> Stitch["Stage 4: Audio Stitch + Loudness Norm<br/>(склейка с паузами + -16 LUFS)"]
    Cloud --> Stitch
    Stitch --> QG{"Quality Gate:<br/>длительность > 0, нет клиппинга,<br/>опц. ASR back-check"}
    QG -- "PASS" --> Out["Artifact: .mp3 / .wav + таймкоды"]
```

- **Ключевые инженерные нюансы:**
  - **Нормализация русского текста:** без Stage 1 нейросети часто искажают `2026 г.`, `15%`, `API`, `Омографы (зАмок/замОк)`. LLM-нормализатор преобразует `15%` -> `пятнадцати процентов`, расставляет ударения (`+` или фонетические подсказки под конкретный движок F5-TTS/XTTS) и длительность пауз.
  - **Голосовой профиль:** ссылка на референсный клип (`6–15 сек` чистого голоса в `Artifact Store`) или облачный `voice_id` хранится в профиле пайплайна.
  - **Fallback:** при падении локального F5-TTS (OOM/офлайн) или отказе облачного API (429) выполняется переключение на резервный движок из пары `(Local <-> Cloud)`.
  - **Quality Gate:** проверка валидности заголовков аудио, отсутствия тишины на всём протяжении (`RMS > threshold`) и отсутствия перегрузки (`peak < -0.5 dBFS`).

---

### Пайплайн 3: Генерация презентаций (`presentations_builder`)
**Категория:** `14` (`ui_ux_presentations_diagrams`) | **Две ветки исполнения:** локальный рендер (`Slidev` / `Marp`) или облачный `Gamma` через Smart-Handoff.

- **Общий старт (Stage 1 — Outline & Content Architect):**
  - Вход: тема / документ / заметки из Obsidian + целевое число слайдов + аудитория.
  - LLM генерирует строгий JSON/Markdown-план слайдов: заголовок, тезисы (<= 40 слов на слайд для читаемости), заметки спикера, рекомендации по визуалу / Mermaid-диаграммы.
- **Ветка A (Локальный детерминированный рендер — Контур B):**
  - *Stage 2A:* Генерация Markdown в синтаксисе **Marp** или **Slidev** (с выбором локальной CSS-темы + встроенных Mermaid/SVG диаграмм или сгенерированных через ComfyUI/Fal.ai иллюстраций).
  - *Stage 3A:* Вызов `marp-cli` или `slidev export` (с таймаутом и изоляцией в папке запуска).
  - *Quality Gate:* проверка, что выходной `.pdf` / `.pptx` существует, не пустой, и число страниц соответствует числу слайдов плана.
- **Ветка B (Smart-Handoff в Gamma — Контур D):**
  - *Stage 2B:* Формирование оптимизированного структурированного промпта/текста для Gamma (разметка карточек `---`).
  - *Stage 3B:* Создание `handoff_session`, открытие/активация вкладки Gamma в браузере пользователя через MV3-расширение, вставка структуры, ожидание подтверждения и сохранение ссылки/экспортированного PDF в `Artifact Store`.

---

### Пайплайн 4: Музыка, вокал и аудио-ассеты (`music_audio_studio`)
**Категория:** `16` (`music_sfx_mastering_stems`) | **Контуры:** `web_handoff` (Suno) и `direct_api` / `local_runtime` (Fal.ai, Demucs).

1. **Stage 1 (`suno-prompt-engineer` Skill):**
   - Преобразование сырой идеи пользователя (настроение, жанр, язык, референсы) в:
     - **Style Prompt** (до 200 символов на английском: BPM, инструменты, вокал, продакшн, например `melancholic synthwave, 108 bpm, warm analog bass, male baritone, crisp snare, wide stereo`).
     - **Structured Lyrics** со стандартными мета-тегами (`[Intro]`, `[Verse 1]`, `[Pre-Chorus]`, `[Chorus]`, `[Bridge]`, `[Guitar Solo]`, `[Outro]`).
2. **Stage 2 (Генерация):**
   - *Основной путь (Контур D — Suno Handoff):* расширение MV3 переключает Suno в режим Custom Mode, заполняет поля `Lyrics`, `Style of Music` и `Title`. Пользователь нажимает Create в своей авторизованной вкладке и подтверждает захват результата (аудиоссылка / скачанный `.mp3`/`.wav` файл попадает в `Artifact Store`).
   - *Альтернативный путь (Контур A — API / Контур B — Local):* для инструментала/SFX вызывается Fal.ai (`stable-audio` / `audiogen`) или локальный AudioCraft.
3. **Stage 3 (Опциональная постобработка — Разделение на стемы):**
   - Запуск локального `Demucs` (если установлен в Контуре B) для разделения готового трека на `vocals.wav`, `drums.wav`, `bass.wav`, `other.wav` и сохранение всех стемов как связанных артефактов одного `pipeline_run_id`.

---

### Пайплайн 5: Deep Research & Study Pipeline (`deep_research_obsidian`)
**Категория:** `2` (`deep_research_rag`) и `20` (`education_tutoring_stem`) | **Итог:** структурированный верифицированный конспект в Obsidian Vault.

```mermaid
flowchart TB
    Q["Исследовательский вопрос / тема учёбы"] --> Dec["Stage 1: Query Decomposer<br/>(3-6 поисковых подзапросов + критерии)"]
    Dec --> Search["Stage 2: Multi-Source Search<br/>(Perplexity / Exa / Tavily / Semantic Scholar<br/>+ существующие заметки Obsidian)"]
    Search --> Verify["Stage 3: Source Verification & Deduplication<br/>(проверка URL/DOI, отсев слабых источников,<br/>выделение противоречий)"]
    Verify --> Synth["Stage 4: Structured Synthesizer<br/>(резюме, таблицы сравнения, формулы LaTeX,<br/>[[wikilinks]] к текущим заметкам, библиография)"]
    Synth --> QG{"Quality Gate:<br/>каждый ключевой тезис<br/>имеет ссылку [n] на источник?"}
    QG -- "FAIL (есть неподтверждённые факты)" --> Fix["Пометка [требует проверки] или доп. поиск"] --> Sync
    QG -- "PASS" --> Sync["Stage 5: Obsidian Safe Writer + Reindex<br/>(сохранение в Research/Inbox/<slug>.md<br/>+ немедленное обновление FTS5/vec0)"]
```

- **Гарантия достоверности:** Quality Gate сверяет, что в финальном тексте все приведённые ссылки реально присутствовали в результатах Stage 2 (защита от галлюцинированных URL/DOI).
- **Интеграция с Obsidian:** сгенерированный конспект сохраняется с корректным YAML frontmatter (`type: research_note`, `sources: [...]`, `tags: [...]`, `created: ISO-8601`), и Watchdog мгновенно добавляет его в локальный RAG-индекс.
