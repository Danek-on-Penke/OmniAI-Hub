# 01. Таксономия ИИ-задач, 4 контура интеграции и модель провайдеров

## 1. Полная таксономия: 6 функциональных блоков и 25 категорий

Таксономия является каркасом для **Triage Engine**, матрицы маршрутизации (`routing-matrix.example.yaml`), каталога скиллов и UI-фильтров. Каждая категория имеет неизменный числовой `category_id` (`1..25`) и машинный `category_slug`.

### Блок I (`text_knowledge_analytics`): Текст, знания, поиск и аналитика

| ID | `category_slug` | Назначение и подзадачи | Типичный режим (`execution_mode`) | Примеры инструментов по контурам |
| :---: | :--- | :--- | :--- | :--- |
| **1** | `llm_reasoning_analytics` | Универсальные LLM, сложное рассуждение, декомпозиция, системная аналитика | `direct_chat`, `web_handoff` | **A:** OpenAI (GPT-4o/o3/GPT-6 Astra), Kimi K3.1 Pro, DeepSeek R1/V3, Gemini 2.5/3 Pro, Qwen, GigaChat Max; **B:** Qwen2.5/DeepSeek-R1 через Ollama/LM Studio; **D:** Claude Free, Алиса AI |
| **2** | `deep_research_rag` | Веб-исследования, поиск научных статей, проверка фактов, RAG по Obsidian/PDF | `specialized_pipeline`, `direct_chat` | **A:** Perplexity Sonar Pro/Deep Research, Exa, Tavily, Semantic Scholar / OpenAlex; **B:** Локальный RAG (`sqlite-vec` + `FTS5`) |
| **3** | `copywriting_editing_translation` | Копирайтинг (в т.ч. в авторском стиле), редактура, сторителлинг, перевод | `specialized_pipeline`, `direct_chat` | **A:** OpenAI, Kimi, GigaChat, DeepL/LLM; **B:** Локальные Qwen/Llama + авторский Few-Shot из Obsidian; **D:** Claude Free |
| **4** | `data_analysis_bi_sql` | Анализ таблиц (Excel/CSV), BI-метрики, Text-to-SQL, Data Science песочницы | `direct_chat`, `single_cli_agent` | **A:** OpenAI, DeepSeek, Qwen Coder/Math; **B:** DuckDB / Python sandbox + локальная модель |

### Блок II (`dev_devops_automation`): Разработка, тестирование, DevOps и автоматизация

| ID | `category_slug` | Назначение и подзадачи | Типичный режим | Примеры инструментов по контурам |
| :---: | :--- | :--- | :--- | :--- |
| **5** | `coding_autonomous_agents` | Написание фич, рефакторинг, автономные ИИ-агенты кода | `single_cli_agent`, `multi_agent_orchestrator`, `direct_chat` | **A:** OpenAI, DeepSeek, Kimi K3.1 Pro, Gemini; **B:** Qwen2.5-Coder / Devstral в Ollama; **C:** Antigravity, Codex CLI, Kimi Code CLI, Freebuff CLI, Gemini CLI, Aider, OpenCode |
| **6** | `vibe_coding_prototyping` | Быстрое Full-Stack прототипирование, лендинги, прототипы UI/мобильных приложений | `single_cli_agent`, `multi_agent_orchestrator`, `direct_chat` | **A:** OpenRouter/OpenAI/Gemini; **C:** Codex CLI, Kimi Code, Antigravity; **D:** Claude Free (Artifacts) |
| **7** | `code_review_qa_devops_appsec` | Code Review, генерация unit/integration тестов, CI/CD, SRE, поиск уязвимостей (AppSec) | `single_cli_agent`, `direct_chat` | **A:** DeepSeek R1, Kimi, OpenAI; **C:** Codex CLI / Aider + локальные статические анализаторы (`ruff`, `mypy`, `semgrep`) |
| **8** | `workflow_orchestration_computer_use` | Автоматизация рабочих процессов (Workflow), мультиагентная оркестрация, браузерные агенты | `multi_agent_orchestrator`, `specialized_pipeline` | **A:** MCP Tool-Calling модели; **B:** Встроенный движок пайплайнов / MCP-серверы; **C:** Antigravity |

### Блок III (`graphics_design_video_3d`): Графика, дизайн, видео и 3D

| ID | `category_slug` | Назначение и подзадачи | Типичный режим | Примеры инструментов по контурам |
| :---: | :--- | :--- | :--- | :--- |
| **9** | `image_generation_nodes` | Text-to-Image, вектор SVG, типографика, нодовые генераторы | `specialized_pipeline`, `direct_chat` | **A:** Fal.ai (FLUX/Recraft/Ideogram), Replicate, OpenAI Image; **B:** ComfyUI (FLUX/SDXL/ControlNet) |
| **10** | `photo_editing_upscale_tryon` | Ретушь, inpainting/outpainting, апскейл, предметная съёмка, Virtual Try-On | `specialized_pipeline` | **A:** Fal.ai (Inpaint/Upscale/TryOn), Replicate; **B:** ComfyUI (Upscale/IP-Adapter/Inpaint workflows) |
| **11** | `video_generation_storyboard` | Text-to-Video, Image-to-Video, AI-режиссура и раскадровки | `specialized_pipeline`, `direct_chat` | **A:** Fal.ai (Kling/Hailuo/Wan/Veo), Replicate; **B:** ComfyUI (Wan2.1/LTX-Video локально на мощном GPU) |
| **12** | `video_editing_avatars_dubbing` | Монтаж, говорящие аватары, Shorts/Reels, дубляж и липсинк | `specialized_pipeline` | **A:** Fal.ai / ElevenLabs Dubbing / HeyGen API; **B:** Whisper + F5-TTS + FFmpeg / ComfyUI Lipsync |
| **13** | `3d_generation_textures_arch` | Генерация 3D-моделей (GLB/OBJ), 3D-миры, риггинг/мокап, PBR-текстуры, архитектура | `specialized_pipeline` | **A:** Fal.ai / Replicate (Tripo/Meshy/Hunyuan3D); **B:** ComfyUI 3D-ноды / TripoSR локально |
| **14** | `ui_ux_presentations_diagrams` | UI/UX-дизайн, презентации, брендинг, Mermaid/архитектурные диаграммы | `specialized_pipeline`, `web_handoff` | **A:** Gemini / OpenAI (Mermaid/SVG/структура); **B:** Slidev / Marp CLI (PDF/PPTX); **D:** Gamma |

### Блок IV (`voice_speech_music`): Голос, речь и музыка

| ID | `category_slug` | Назначение и подзадачи | Типичный режим | Примеры инструментов по контурам |
| :---: | :--- | :--- | :--- | :--- |
| **15** | `tts_voice_cloning_realtime` | Синтез речи (TTS), клонирование голоса пользователя, Realtime Voice Agents | `specialized_pipeline` | **A:** Fish Audio, ElevenLabs, SaluteSpeech; **B:** F5-TTS, XTTS-v2, Piper |
| **16** | `music_sfx_mastering_stems` | Генерация музыки с вокалом, инструментала, SFX/Foley, мастеринг, разделение на стемы | `specialized_pipeline`, `web_handoff` | **A:** Fal.ai / Replicate (AudioGen/Demucs/MusicGen); **B:** Demucs / AudioCraft локально; **D:** Suno |
| **17** | `stt_asr_meeting_summary` | Распознавание речи (STT/ASR), диаризация, конспекты лекций и встреч | `specialized_pipeline` | **A:** OpenAI Whisper API, SaluteSpeech; **B:** Faster-Whisper, GigaAM (оптимально для русского языка) |

### Блок V (`business_productivity_science`): Бизнес, продуктивность, наука и отраслевые задачи

| ID | `category_slug` | Назначение и подзадачи | Типичный режим | Примеры инструментов по контурам |
| :---: | :--- | :--- | :--- | :--- |
| **18** | `personal_productivity_notes_mail` | Личная продуктивность, структурирование заметок, письма, планировщики | `direct_chat`, `specialized_pipeline` | **A:** OpenAI, GigaChat, Qwen; **B:** Локальные LLM + Obsidian MCP + Calendar/Mail MCP |
| **19** | `marketing_seo_smm_sales` | Маркетинговые стратегии, SEO-семантика, SMM-контент, воронки продаж | `direct_chat`, `specialized_pipeline` | **A:** Perplexity, OpenAI, GigaChat; **D:** Claude Free, Алиса AI |
| **20** | `education_tutoring_stem` | Репетиторство, адаптивное обучение, языки, математика, физика и научные доказательства | `direct_chat`, `specialized_pipeline` | **A:** DeepSeek R1, Gemini Pro, OpenAI o-series, Kimi; **B:** Qwen-Math / DeepSeek-R1 локально + Obsidian Study |
| **21** | `legal_finance_hr_career` | Анализ договоров (РФ/междунар.), финмодели, резюме, подготовка к собеседованиям | `direct_chat` | **A:** GigaChat Max (РФ-право), OpenAI, Kimi; **B:** Локальная LLM (для конфиденциальных документов без облака!) |
| **22** | `health_psychology_fitness` | Информационная поддержка (без постановки диагнозов), рефлексия/дневники, фитнес/питание | `direct_chat` | **B:** Локальная LLM (максимальная приватность личных дневников); **A:** OpenAI / Gemini + дисклеймеры |

### Блок VI (`gamedev_cv_ai_infra`): Геймдев, компьютерное зрение и инфраструктура ИИ

| ID | `category_slug` | Назначение и подзадачи | Типичный режим | Примеры инструментов по контурам |
| :---: | :--- | :--- | :--- | :--- |
| **23** | `gamedev_assets_npc_narrative` | Геймдев-спрайты/текстуры, диалоги NPC, лор, ролевые движки | `specialized_pipeline`, `direct_chat` | **A:** Fal.ai, OpenRouter; **B:** ComfyUI + локальные roleplay-модели |
| **24** | `ocr_pdf_cv_robotics` | Сложный OCR (формулы LaTeX, многоколоночные PDF, таблицы), VLM/детекция, робототехника | `specialized_pipeline`, `direct_chat` | **A:** Gemini (мультимодальный PDF/Vision), Qwen-VL; **B:** PaddleOCR / Surya / Marker / Qwen2.5-VL в Ollama |
| **25** | `ai_infra_local_llmops` | Настройка шлюзов, квантизация, промпт-инжиниринг, LLMOps-оценка и Guardrails | `direct_chat`, `single_cli_agent` | **A:** OpenRouter, OpenAI; **B:** Ollama, LM Studio, vLLM/llama.cpp, встроенный LLMOps Hub |

---

## 2. Четырёхконтурная модель интеграции (Anti-Ban by Design)

```mermaid
flowchart TB
    Router["Диспетчер задач<br/>(Rule Engine + Provider Adapter Factory)"]

    subgraph CA["Контур A: direct_api"]
        A1["REST / SSE / WebSocket / gRPC"]
        A2["LiteLLM SDK + httpx"]
        A3["Per-Provider Proxy + Rate Limiter + Exact Usage"]
    end

    subgraph CB["Контур B: local_runtime"]
        B1["Loopback HTTP (127.0.0.1) & Local CLI"]
        B2["Ollama, LM Studio, ComfyUI,<br/>F5-TTS, XTTS-v2, Faster-Whisper, GigaAM, Slidev"]
        B3["Всегда DIRECT, cost=0, контроль VRAM"]
    end

    subgraph CC["Контур C: cli_agent_bridge"]
        C1["Windows ConPTY (pywinpty)"]
        C2["Codex, Kimi Code, Gemini CLI,<br/>Freebuff, Aider, OpenCode, Antigravity"]
        C3["PYTHONUTF8=1 + git worktree + Proxy Env + Guardrails"]
    end

    subgraph CD["Контур D: web_handoff"]
        D1["Paired Local WebSocket (127.0.0.1)"]
        D2["Chrome / Yandex Extension (MV3)"]
        D3["Claude Free, Gamma, Алиса AI, Suno<br/>(Без headless-скрапинга!)"]
    end

    Router --> CA
    Router --> CB
    Router --> CC
    Router --> CD
```

### Сравнительная таблица контуров

| Характеристика | Контур A (`direct_api`) | Контур B (`local_runtime`) | Контур C (`cli_agent_bridge`) | Контур D (`web_handoff`) |
| :--- | :--- | :--- | :--- | :--- |
| **Транспорт** | HTTPS REST / SSE / WebSocket через `httpx` / LiteLLM | `http://127.0.0.1:<port>` или локальный процесс | Windows ConPTY (`pywinpty`) поверх `git worktree` | Paired `ws://127.0.0.1:18470` -> MV3 Content Script |
| **Прокси-политика** | `DIRECT` (РФ), `STATIC_PINNED_PROXY` (Google/чувствительные), `PROXY_POOL` | Строго `DIRECT` | Наследуется через `HTTP_PROXY`/`HTTPS_PROXY` в окружении PTY по `proxy_policy` провайдера | Трафик сайта идёт через собственный браузер пользователя |
| **Хранение учётных данных** | API-ключи в Windows `keyring` | Не требуются или локальный токен | OAuth/API-ключи внутри официального CLI или через `keyring` в env PTY | Активная сессия пользователя в его обычном браузере |
| **Учёт квот** | `exact_api` (заголовки `x-ratelimit-*`, usage tokens/sec, USD/RUB) | `unlimited_local` (ограничение по VRAM/CPU/очереди) | `heuristic_window` или `exact_api` (парсинг stderr + окна 3ч/24ч/30д) | `heuristic_window` (оценка по числу переданных сессий + ручная калибровка) |
| **Уровень риска бана** | Минимальный (официальный API) | Нулевой | Минимальный (официальный CLI + pinned proxy) | Минимальный (человек сам работает в своей вкладке, нет эмуляции/бота) |

---

## 3. Единая нормализованная модель метаданных провайдера и модели

Каждый провайдер и каждая его модель описываются декларативно по схеме `schemas/providers.schema.json` и хранятся/кэшируются в таблицах `providers`, `models`, `proxy_profiles`, `quota_buckets`, `circuit_breakers`.

### 3.1. Паспорт провайдера (`providers`)
- **`id`**: уникальный слаг (например, `openai`, `moonshot_kimi`, `gemini`, `gigachat`, `ollama_local`, `codex_cli`, `suno_web`).
- **`display_name`**: отображаемое имя в UI.
- **`contour`**: `direct_api | local_runtime | cli_agent_bridge | web_handoff`.
- **`enabled`**: флаг активности (`true/false`).
- **`proxy_policy`**: `DIRECT | STATIC_PINNED_PROXY | PROXY_POOL`.
- **`proxy_profile_id`**: ссылка на `proxy_profiles.id` (обязательно для `STATIC_PINNED_PROXY` и `PROXY_POOL`).
- **`geo_pin_country`**: ожидаемый ISO-код страны (например, `DE`, `NL`, `US`) для Geo-Drift Protection.
- **`secret_ref`**: URI ссылки в Windows Credential Manager (`keyring://omniai_hub/<provider_id>`), никогда не сам ключ.
- **`base_url` / `runtime_endpoint`**: endpoint API или локального сервера (`http://127.0.0.1:11434`).
- **`cli_config`** (только для `cli_agent_bridge`): бинарник/команда, шаблоны флагов non-interactive / interactive, паттерны ошибок квот в `stdout/stderr`.
- **`handoff_config`** (только для `web_handoff`): целевой URL, идентификатор site-адаптера, стратегия ожидания.

### 3.2. Паспорт модели / инструмента (`models`)
- **`id`**: составной ключ `<provider_id>/<model_slug>` (например, `moonshot_kimi/kimi-k3.1-pro`).
- **`cost_tier`**: `local_free | subscription | cheap_api | flagship_api`.
- **`modalities`**: массив поддерживаемых модальностей (`text`, `code`, `vision`, `audio_in`, `audio_out`, `image_out`, `video_out`, `3d_out`, `embedding`, `tool_use`, `reasoning`).
- **`context_window`** и **`max_output_tokens`**: лимиты токенов.
- **`pricing`**:
  - `currency`: `USD | RUB | NONE`
  - `billing_unit`: `per_1m_tokens | per_second | per_image | per_request | subscription_included`
  - `input_price`, `output_price`, `unit_price`
- **`role_tags`**: семантические теги для Rule Engine (например, `triage_fast`, `code_planner`, `code_worker`, `russian_native`, `voice_clone`, `author_style`, `deep_research`, `ocr_latex`, `privacy_local`).
- **`supported_categories`**: массив ID категорий `1..25`.
- **`latency_class`**: `ultra_fast (<500ms)`, `fast`, `balanced`, `slow_reasoning`, `async_media_job`.

### 3.3. Матрица приоритетов по `cost_tier`
Rule Engine по умолчанию сортирует доступных кандидатов в пределах выбранной категории в следующем порядке (если пользователь не включил флаг *«Flagship Only»* или не эскалировал вручную):

```text
1. local_free      (локальный Ollama/ComfyUI/F5-TTS/GigaAM -> 0 руб., полная приватность)
       ↓ (если нет поддержки задачи, не хватает качества для complexity >= 4 или занят GPU)
2. subscription    (оплаченные подписки Kimi Plus, ChatGPT Plus, Antigravity -> 0 доп. расхода при наличии окна)
       ↓ (если окно подписки исчерпано или задача требует чистого API)
3. cheap_api       (DeepSeek, Qwen, Gemini Flash, GPT-4o-mini, GigaChat -> центы/копейки)
       ↓ (если complexity == 5, нужен глубокий Planner или сработал fallback)
4. flagship_api    (флагманские reasoning/multimodal модели -> максимальное качество)
```
