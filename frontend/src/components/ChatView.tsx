import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type DragEvent,
  type KeyboardEvent,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
  type UIEvent,
} from "react";
import { createPortal } from "react-dom";
import {
  AlertCircle,
  AlertTriangle,
  ArrowUpRight,
  AudioLines,
  BookOpen,
  BookPlus,
  Check,
  ChevronDown,
  ChevronRight,
  ChevronUp,
  Compass,
  Copy,
  Cpu,
  ExternalLink,
  FileAudio,
  FileCode,
  Globe,
  Image as ImageIcon,
  Languages,
  Layers,
  Loader2,
  RefreshCw,
  Save,
  Send,
  ShieldCheck,
  Sparkles,
  Square,
  Upload,
  X,
} from "lucide-react";
import type { HubApiClient } from "../api/client";
import {
  DEFAULT_WORKBENCH_WIDTH_PCT,
  NEW_CHAT_DRAFT_KEY,
  useHubStore,
  type ActiveStreamState,
  type ChatContextChip,
  type MemoryTab,
  type WorkspaceMode,
} from "../store/useHubStore";
import { GlassCheckbox } from "./GlassCheckbox";
import { GlassSelect, type GlassSelectOption } from "./GlassSelect";
import { ChatWorkbench } from "./ChatWorkbench";
import { ModelSelector } from "./ModelSelector";
import type { MediaStudioKind } from "./workbench/MediaWorkbenchPanel";
import type {
  ChatMessage,
  MediaTranscribeEngine,
  MegapromptPrepareResponse,
  MessageUsage,
  ObsidianNoteSummary,
  ObsidianRefItem,
  OrchestratorRun,
  Project,
  ProjectFileEntry,
  ProviderStatus,
  RoutingReceipt,
  SkillHeader,
  SystemPreferencesResponse,
  TriagePreviewResponse,
} from "../types/api";
import type { SystemErrorPayload } from "../types/ws";
import { MarkdownRenderer } from "./MarkdownRenderer";
import { ThinkingSphere } from "./ThinkingSphere";

export type { ChatContextChip };

const EMPTY_CHIPS: ChatContextChip[] = [];

const BLOCK_HUMAN_LABELS: Record<string, string> = {
  I: "Текст и аналитика",
  II: "Код и автоматизация",
  III: "Графика и видео",
  IV: "Голос и музыка",
  V: "Бизнес и наука",
  VI: "Gamedev и AI-инфра",
};

export interface SendChatPayload {
  prompt: string;
  mentioned_skills: string[];
  mentioned_obsidian_notes: string[];
  mentioned_files: string[];
  project_id?: string;
  draftKeyToClear?: string;
  translation_enabled?: boolean;
}

interface ChatViewProps {
  headerSlot?: ReactNode;
  apiClient?: HubApiClient | null;
  providers?: ProviderStatus[];
  orchestratorRuns?: OrchestratorRun[];
  systemPreferences?: SystemPreferencesResponse;
  mockEnabled?: boolean;
  projects?: Project[];
  onSelectProject?: (projectId: string) => void;
  isActivatingProject?: boolean;
  conversationId: string | null;
  messages: ChatMessage[];
  activeStreams: Record<string, ActiveStreamState>;
  streamingMessageId: string | null;
  isSending: boolean;
  sendError: string | null;
  lastSystemError: SystemErrorPayload | null;
  activeProject: Project | null;
  skills: SkillHeader[];
  obsidianNotes: ObsidianNoteSummary[];
  onFetchObsidianSuggestions?: (query: string) => Promise<ObsidianNoteSummary[]>;
  onFetchProjectFileSuggestions?: (
    projectId: string,
    query: string,
  ) => Promise<ProjectFileEntry[]>;
  onDismissErrors: () => void;
  onSendMessage: (payload: SendChatPayload) => void;
  onSelectMockAndSend: (payload: SendChatPayload) => void;
  onStopGeneration: (messageId: string) => void;
  onEscalate: (receiptId: string, targetModelId?: string) => void;
  onPreviewTriage?: (payload: SendChatPayload) => Promise<TriagePreviewResponse>;
  onOpenSettings: () => void;
  onNavigateToMemory?: (tab: MemoryTab, queryOrPath?: string) => void;
  onNavigateToOrchestrator?: () => void;
}

const MEDIA_TYPE_OPTIONS: ReadonlyArray<GlassSelectOption<MediaStudioKind>> = [
  { value: "image", label: "Изображение" },
  { value: "video", label: "Видео" },
  { value: "3d_model", label: "3D-сцена" },
];

const MEDIA_RATIO_OPTIONS: ReadonlyArray<GlassSelectOption> = [
  { value: "default", label: "Формат: Авто" },
  { value: "16:9", label: "16:9" },
  { value: "1:1", label: "1:1" },
  { value: "9:16", label: "9:16" },
  { value: "4:3", label: "4:3" },
];

const MEDIA_STYLE_OPTIONS: ReadonlyArray<GlassSelectOption> = [
  { value: "default", label: "Стиль: По умолчанию" },
  { value: "Фотореализм", label: "Фотореализм" },
  { value: "Кинематограф", label: "Кинематограф" },
  { value: "UI / Концепт", label: "UI / Концепт" },
  { value: "Иллюстрация", label: "Иллюстрация" },
];

const AUDIO_MODE_OPTIONS: ReadonlyArray<GlassSelectOption> = [
  { value: "Озвучка / TTS", label: "Озвучка / TTS" },
  { value: "Музыка", label: "Музыка" },
  { value: "SFX", label: "SFX" },
];

const AUDIO_LANG_OPTIONS: ReadonlyArray<GlassSelectOption> = [
  { value: "RU", label: "Язык: RU" },
  { value: "EN", label: "Язык: EN" },
  { value: "Авто", label: "Язык: Авто" },
];

const AUDIO_TEMPO_OPTIONS: ReadonlyArray<GlassSelectOption> = [
  { value: "Стандартный", label: "Темп: Стандартный" },
  { value: "Медленный (0.85x)", label: "Медленный (0.85x)" },
  { value: "Динамичный (1.15x)", label: "Динамичный (1.15x)" },
  { value: "Короткий (15 сек)", label: "Длит.: 15 сек" },
  { value: "Средний (30 сек)", label: "Длит.: 30 сек" },
  { value: "Длинный (60 сек)", label: "Длит.: 60 сек" },
];

const MEDIA_MODEL_REGEX =
  /(flux|kling|tripo|tripo3d|runway|midjourney|dall|comfyui|imagen|sora|veo|\bimage\b|\bvideo\b|\b3d\b)/i;
const AUDIO_MODEL_REGEX =
  /(elevenlabs|fish|stable-audio|suno|whisper|gigaam|f5-tts|\btts\b|\baudio\b|\bmusic\b|\bvoice\b|\bspeech\b)/i;
const CODE_MODEL_REGEX =
  /(codex|code[-_ ]?cli|cli_agent_bridge|deepseek[-_ ]?r1|qwen[-_ ]?coder|devstral|starcoder|copilot|opencode|aider|kimi[-_ ]?code|\bcoder\b)/i;

const AUDIO_PROMPT_REGEX =
  /(озвуч|голос|аудио|музык|трек|\bsfx\b|звуков|подкаст|\btts\b|whisper|транскриб|elevenlabs|suno|fish audio)/i;
const MEDIA_PROMPT_REGEX =
  /(сгенерируй\s+(изображен|картинк|фото|видео|ролик)|нарисуй|картинк|видео|ролик|раскадров|3d\s*модел|рендер|обложк|иллюстрац|фотореализ|midjourney|flux|kling|tripo)/i;
const CODE_PROMPT_REGEX =
  /(typescript|javascript|python|react|sql|refactor|stacktrace|traceback|pytest|eslint|docker|fastapi|vite|исправь\s+баг|рефакторинг|напиши\s+код|ошибка\s+в\s+коде|юнит-тест|трассировк|\bdiff\b|\bgit\b|```)/i;

function detectModelWorkspaceMode(
  providerId: string | null,
  modelId: string | null,
  providers: ProviderStatus[],
): Exclude<WorkspaceMode, "chat"> | null {
  if (!modelId) return null;
  const combined = `${providerId ?? ""} ${modelId}`.toLowerCase();
  const provider = providers.find((p) => p.id === providerId);
  if (MEDIA_MODEL_REGEX.test(combined)) return "media";
  if (AUDIO_MODEL_REGEX.test(combined)) return "audio";
  if (
    provider?.contour === "cli_agent_bridge" ||
    CODE_MODEL_REGEX.test(combined)
  ) {
    return "code";
  }
  return null;
}

function detectPromptWorkspaceMode(
  promptText: string,
): Exclude<WorkspaceMode, "chat"> | null {
  const trimmed = promptText.trim();
  if (trimmed.length < 3) return null;
  if (AUDIO_PROMPT_REGEX.test(trimmed)) return "audio";
  if (MEDIA_PROMPT_REGEX.test(trimmed)) return "media";
  if (CODE_PROMPT_REGEX.test(trimmed)) return "code";
  return null;
}

interface StarterPromptCard {
  icon: "layers" | "shield" | "book";
  tag: string;
  title: string;
  description: string;
  prompt: string;
}

const STARTER_PROMPTS: StarterPromptCard[] = [
  {
    icon: "layers",
    tag: "Контуры A–D",
    title: "Контуры и шлюз",
    description: "Четыре контура интеграции и локальная память на SQLite.",
    prompt:
      "Кратко объясни роль 4 контуров интеграции OmniAI Hub (A/B/C/D) и как работает Local-First SQLite + per-boot токен.",
  },
  {
    icon: "shield",
    tag: "Guardrails",
    title: "Защита Windows 11",
    description: "Контроль путей, процессы и аудит без облачных ключей.",
    prompt:
      "Перечисли 5 ключевых правил защиты путей и процессов на Windows 11 из контракта OmniAI Hub (SafePathResolver, Job Objects, UTF-8).",
  },
  {
    icon: "book",
    tag: "RAG · MCP",
    title: "Obsidian и MCP-мост",
    description: "Гибридный поиск по заметкам и безопасные инструменты.",
    prompt:
      "Как в OmniAI Hub объединяются поиск FTS5 + sqlite-vec через RRF и двусторонний MCP с Guardrails?",
  },
];

const DYNAMIC_TAGLINES: ReadonlyArray<string> = [
  "С чего начнём сегодня?",
  "Опишите задачу — подберу модель и среду",
  "Код, заметки и генерация в одном потоке",
  "Напишите запрос или перетащите файл сюда",
  "База знаний Obsidian уже подключена к диалогу",
  "Введите @ для быстрого выбора скилла",
];

function getTimeGreeting(date = new Date()): string {
  const hour = date.getHours();
  if (hour >= 5 && hour < 12) return "Доброе утро";
  if (hour >= 12 && hour < 17) return "Продуктивного дня";
  if (hour >= 17 && hour < 23) return "Добрый вечер";
  return "Ночной фокус";
}

const DROPPED_FILE_PREFIX = "dropped:";
const MAX_DROPPED_FILE_BYTES = 64 * 1024;

function formatDroppedSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} Б`;
  return `${Math.max(1, Math.round(bytes / 1024))} КБ`;
}

function buildAutoObsidianQuery(promptText: string): string | null {
  const stripped = promptText
    .replace(/\[(?:Медиа|Аудио)-параметры:[^\]]*\]/gi, " ")
    .replace(/<attached_file[\s\S]*?<\/attached_file>/gi, " ")
    .replace(/\s+/g, " ")
    .trim();
  if (stripped.length < 3) return null;
  return stripped.slice(0, 140);
}

function escapeAttr(val: string): string {
  return val.replace(/["<>]/g, "_");
}

type MentionSuggestion =
  | {
      type: "chip";
      key: string;
      chip: ChatContextChip;
      description: string;
    }
  | {
      type: "megaprompt";
      key: string;
      label: string;
      sublabel: string;
      description: string;
    };

const INLINE_MEGAPROMPT_RE = /(?:^|\s)@(?:megaprompt|мегапромпт)\b/gi;

function hasMegapromptDirective(text: string): boolean {
  INLINE_MEGAPROMPT_RE.lastIndex = 0;
  return INLINE_MEGAPROMPT_RE.test(text);
}

function stripMegapromptDirective(text: string): string {
  return text
    .replace(/(?:^|\s)@(?:megaprompt|мегапромпт)\b/gi, " ")
    .replace(/\s{2,}/g, " ")
    .trim();
}

interface ActiveMentionToken {
  start: number;
  end: number;
  raw: string;
  mode: "any" | "skill" | "obsidian" | "file";
  query: string;
}

function detectActiveMention(
  value: string,
  cursorPos: number,
): ActiveMentionToken | null {
  const beforeCursor = value.slice(0, cursorPos);
  const match = beforeCursor.match(/(?:^|\s)(@[^\s]*)$/);
  if (!match) return null;

  const raw = match[1];
  const start = cursorPos - raw.length;
  const end = cursorPos;

  if (raw.startsWith("@skill:")) {
    return {
      start,
      end,
      raw,
      mode: "skill",
      query: raw.slice("@skill:".length),
    };
  }
  if (raw.startsWith("@obsidian:")) {
    return {
      start,
      end,
      raw,
      mode: "obsidian",
      query: raw.slice("@obsidian:".length),
    };
  }
  if (raw.startsWith("@file:")) {
    return {
      start,
      end,
      raw,
      mode: "file",
      query: raw.slice("@file:".length),
    };
  }

  return {
    start,
    end,
    raw,
    mode: "any",
    query: raw.slice(1),
  };
}

function parseInlineMentions(prompt: string): {
  skills: string[];
  obsidianNotes: string[];
  files: string[];
} {
  const skills: string[] = [];
  const obsidianNotes: string[] = [];
  const files: string[] = [];

  for (const m of prompt.matchAll(/@skill:([^\s,;]+)/g)) {
    if (m[1]) skills.push(m[1]);
  }
  for (const m of prompt.matchAll(/@obsidian:"([^"]+)"|@obsidian:([^\s,;]+)/g)) {
    const val = m[1] || m[2];
    if (val) obsidianNotes.push(val);
  }
  for (const m of prompt.matchAll(/@file:"([^"]+)"|@file:([^\s,;]+)/g)) {
    const val = m[1] || m[2];
    if (val) files.push(val);
  }

  return { skills, obsidianNotes, files };
}

function uniqueStrings(items: string[]): string[] {
  return Array.from(new Set(items.map((item) => item.trim()).filter(Boolean)));
}

function formatProxyHuman(receipt: RoutingReceipt): string {
  if (receipt.proxy_policy_applied === "DIRECT") return "Прямой канал";
  if (receipt.proxy_policy_applied === "PROXY_POOL") return "Пул прокси";
  return receipt.egress_country
    ? `Прокси · ${receipt.egress_country}`
    : "Фикс. прокси";
}

function ObsidianRefPill({
  item,
  onClick,
}: {
  item: ObsidianRefItem;
  onClick?: () => void;
}) {
  const label = item.citation || `[[${item.note_title || item.rel_path}]]`;
  const score =
    typeof item.rrf_score === "number"
      ? `RRF ${item.rrf_score.toFixed(3)}`
      : null;

  return (
    <button
      type="button"
      onClick={onClick}
      disabled={!onClick}
      title={score ? `${item.rel_path} (${score})` : item.rel_path}
      className="glass-chip inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-medium disabled:cursor-default"
    >
      <BookOpen className="h-3 w-3 shrink-0 text-hub-warn" />
      <span className="max-w-[220px] truncate">{label}</span>
    </button>
  );
}

function ObsidianContextAccordionPill({
  refs,
  chunksCount,
  onOpenNote,
}: {
  refs: ObsidianRefItem[];
  chunksCount: number;
  onOpenNote?: (relPath: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const count = Math.max(chunksCount, refs.length);
  if (count <= 0) return null;

  return (
    <div className="mb-3">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        aria-expanded={open}
        className="topbar-glass-pill tactile-btn inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-[11px] font-medium text-[#7C3B1A] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/35"
      >
        <BookOpen className="h-3 w-3 shrink-0 text-[#9E522A]" />
        <span>Obsidian: {count} фрагм.</span>
        <ChevronRight
          className={`h-3 w-3 shrink-0 transition-transform duration-[460ms] [transition-timing-function:cubic-bezier(0.16,1,0.3,1)] ${
            open ? "rotate-90" : "rotate-0"
          }`}
        />
      </button>

      <div
        className="glass-accordion"
        data-open={open ? "true" : "false"}
        aria-hidden={!open}
      >
        <div className="glass-accordion-inner overflow-hidden">
          <div className="mt-2 space-y-2 rounded-2xl border border-[#B56840]/25 bg-[rgba(248,243,237,0.72)] p-2.5 text-xs">
            {refs.length === 0 ? (
              <div className="px-1 py-0.5 text-[11px] text-hub-textMuted">
                В контекст модели передано фрагментов Obsidian: {count}.
              </div>
            ) : (
              refs.map((refItem, idx) => (
                <div
                  key={`${refItem.rel_path}:${refItem.heading_path}:${idx}`}
                  className="rounded-xl border border-[#604430]/15 bg-white/75 px-3 py-2"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <button
                      type="button"
                      disabled={!onOpenNote}
                      onClick={() => onOpenNote?.(refItem.rel_path)}
                      className="inline-flex min-w-0 items-center gap-1.5 text-left text-[11px] font-semibold text-[#7C3B1A] hover:underline disabled:cursor-default disabled:no-underline"
                    >
                      <BookOpen className="h-3 w-3 shrink-0 text-[#9E522A]" />
                      <span className="truncate">
                        {refItem.citation || refItem.note_title || refItem.rel_path}
                      </span>
                    </button>
                    <div className="flex shrink-0 items-center gap-1.5 text-[10px] text-hub-textMuted">
                      <span className="max-w-[160px] truncate font-mono">
                        {refItem.rel_path}
                      </span>
                      {typeof refItem.rrf_score === "number" && (
                        <span className="tabular-nums rounded-full border border-[#B56840]/25 bg-[rgba(181,104,64,0.12)] px-1.5 py-0.5 font-mono text-[10px] font-medium text-[#8C4A28]">
                          RRF {refItem.rrf_score.toFixed(3)}
                        </span>
                      )}
                    </div>
                  </div>
                  <p className="mt-1 line-clamp-3 text-[11px] leading-relaxed text-hub-textSecondary">
                    {refItem.snippet?.trim()
                      ? refItem.snippet
                      : refItem.heading_path
                        ? `Раздел: ${refItem.heading_path}`
                        : "Загружено в контекст модели"}
                  </p>
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

function defaultInboxNotePath(): string {
  const now = new Date();
  const yyyy = now.getFullYear();
  const mm = String(now.getMonth() + 1).padStart(2, "0");
  const dd = String(now.getDate()).padStart(2, "0");
  return `Inbox/Заметка ${yyyy}-${mm}-${dd}.md`;
}

function SaveToObsidianModal({
  apiClient,
  initialContent,
  onClose,
  onNavigateToObsidian,
}: {
  apiClient: HubApiClient | null | undefined;
  initialContent: string;
  onClose: () => void;
  onNavigateToObsidian?: (relPath?: string) => void;
}) {
  const queryClient = useQueryClient();
  const [saveMode, setSaveMode] = useState<"create" | "append">("create");
  const [newPath, setNewPath] = useState<string>(() => defaultInboxNotePath());
  const [appendTargetPath, setAppendTargetPath] = useState<string>("");
  const [noteBodyDraft, setNoteBodyDraft] = useState<string>(initialContent);
  const [savedPathResult, setSavedPathResult] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);

  const statusQuery = useQuery({
    queryKey: ["obsidian-status"],
    queryFn: () => apiClient!.getObsidianStatus(),
    enabled: Boolean(apiClient),
    staleTime: 15_000,
  });

  const notesQuery = useQuery({
    queryKey: ["obsidian-notes"],
    queryFn: () => apiClient!.listObsidianNotes(undefined, 100),
    enabled: Boolean(apiClient && statusQuery.data?.vault_configured),
    staleTime: 15_000,
  });

  const existingNotes = useMemo(
    () => notesQuery.data ?? [],
    [notesQuery.data],
  );

  const effectiveAppendPath = useMemo(() => {
    if (appendTargetPath && existingNotes.some((n) => n.rel_path === appendTargetPath)) {
      return appendTargetPath;
    }
    return existingNotes[0]?.rel_path ?? "";
  }, [appendTargetPath, existingNotes]);

  const appendNoteQuery = useQuery({
    queryKey: ["obsidian-note-detail", effectiveAppendPath],
    queryFn: () => apiClient!.readObsidianNote(effectiveAppendPath),
    enabled: Boolean(
      apiClient && saveMode === "append" && effectiveAppendPath,
    ),
  });

  useEffect(() => {
    const onKeyDown = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  const normalizedNewPath = newPath
    .trim()
    .replace(/\\/g, "/")
    .replace(/^\/+/, "");
  const hasTraversal = normalizedNewPath
    .split("/")
    .some((seg) => seg === "..");
  const isMdPath = normalizedNewPath.toLowerCase().endsWith(".md");
  const duplicateExisting =
    saveMode === "create" &&
    Boolean(normalizedNewPath) &&
    existingNotes.some(
      (n) => n.rel_path.toLowerCase() === normalizedNewPath.toLowerCase(),
    );

  const combinedAppendContent = useMemo(() => {
    const base = appendNoteQuery.data?.content ?? "";
    const stamp = new Date().toLocaleString("ru-RU");
    const trimmedInsert = noteBodyDraft.trim();
    const cleanedBase = base.replace(/\s+$/, "");
    return cleanedBase
      ? `${cleanedBase}\n\n---\n\n### Из чата OmniAI Hub (${stamp})\n\n${trimmedInsert}\n`
      : `${trimmedInsert}\n`;
  }, [appendNoteQuery.data?.content, noteBodyDraft]);

  const saveMutation = useMutation({
    mutationFn: async () => {
      if (!apiClient) {
        throw new Error("Клиент шлюза недоступен.");
      }
      if (saveMode === "create") {
        if (!normalizedNewPath || !isMdPath || hasTraversal) {
          throw new Error("Укажите корректный относительный путь к .md файлу.");
        }
        if (duplicateExisting) {
          throw new Error(
            "Заметка с таким путём уже существует. Используйте «Дописать в конец» или измените имя.",
          );
        }
        return apiClient.saveObsidianNote(normalizedNewPath, noteBodyDraft);
      }
      if (!effectiveAppendPath || !appendNoteQuery.data) {
        throw new Error("Выберите существующую заметку для дозаписи.");
      }
      return apiClient.saveObsidianNote(effectiveAppendPath, combinedAppendContent);
    },
    onSuccess: (saved) => {
      setSaveError(null);
      setSavedPathResult(saved.rel_path);
      void queryClient.invalidateQueries({ queryKey: ["obsidian-notes"] });
      void queryClient.invalidateQueries({ queryKey: ["obsidian-graph"] });
      void queryClient.invalidateQueries({ queryKey: ["obsidian-status"] });
      void queryClient.invalidateQueries({ queryKey: ["home-obsidian-graph"] });
      void queryClient.invalidateQueries({ queryKey: ["home-obsidian-status"] });
    },
    onError: (err) => {
      setSaveError(err instanceof Error ? err.message : "Ошибка сохранения заметки");
    },
  });

  const vaultConfigured = Boolean(statusQuery.data?.vault_configured);
  const canSave =
    Boolean(apiClient) &&
    vaultConfigured &&
    noteBodyDraft.trim().length > 0 &&
    !saveMutation.isPending &&
    (saveMode === "create"
      ? Boolean(normalizedNewPath) && isMdPath && !hasTraversal && !duplicateExisting
      : Boolean(effectiveAppendPath && appendNoteQuery.data));

  return createPortal(
    <div
      className="fixed inset-0 z-[90] flex items-center justify-center bg-[#1C1510]/40 p-4 backdrop-blur-md"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Сохранить ответ в Obsidian"
        className="glass-modal flex max-h-[85vh] w-full max-w-xl flex-col overflow-hidden rounded-[24px] text-hub-text"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Modal Header */}
        <div className="flex items-center justify-between border-b border-[#B8A898]/30 px-5 py-3.5">
          <div className="flex items-center gap-2">
            <span className="inline-flex h-7 w-7 items-center justify-center rounded-xl border border-[#9E522A]/35 bg-[rgba(158,82,42,0.14)] text-[#7C3B1A]">
              <BookPlus className="h-3.5 w-3.5" />
            </span>
            <div>
              <h3 className="text-sm font-semibold text-hub-text">
                Сохранить в Obsidian
              </h3>
              <p className="text-[11px] text-hub-textMuted">
                Безопасная запись внутри настроенного Vault с переиндексацией RAG
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Закрыть окно сохранения в Obsidian"
            className="topbar-glass-pill tactile-btn rounded-full p-1.5 text-hub-textSecondary hover:text-hub-text"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 space-y-3.5 overflow-y-auto px-5 py-4 text-xs">
          {!statusQuery.isLoading && !vaultConfigured ? (
            <div className="rounded-2xl border border-hub-warn/35 bg-hub-warnBg/80 p-3.5 text-hub-warn">
              <div className="font-semibold">Obsidian Vault ещё не подключён</div>
              <p className="mt-1 text-[11px] leading-relaxed">
                Укажите путь к локальной папке Vault в разделе «Память и скиллы»,
                чтобы сохранять заметки прямо из чата.
              </p>
              {onNavigateToObsidian && (
                <button
                  type="button"
                  onClick={() => {
                    onClose();
                    onNavigateToObsidian();
                  }}
                  className="btn-amber-glass tactile-btn mt-2.5 inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-[11px]"
                >
                  <span>Открыть настройки Vault</span>
                  <ArrowUpRight className="h-3 w-3" />
                </button>
              )}
            </div>
          ) : (
            <>
              {/* Save Mode Selector */}
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div
                  role="tablist"
                  aria-label="Режим сохранения заметки"
                  className="glass-segmented inline-flex items-center gap-0.5 rounded-xl p-0.5"
                >
                  <button
                    type="button"
                    role="tab"
                    aria-selected={saveMode === "create"}
                    onClick={() => {
                      setSaveMode("create");
                      setSaveError(null);
                      setSavedPathResult(null);
                    }}
                    className={`tactile-btn rounded-[9px] px-3 py-1 text-[11px] font-medium ${
                      saveMode === "create"
                        ? "glass-segmented-tab-active text-hub-text"
                        : "text-hub-textSecondary hover:text-hub-text"
                    }`}
                  >
                    Создать новую
                  </button>
                  <button
                    type="button"
                    role="tab"
                    disabled={existingNotes.length === 0}
                    aria-selected={saveMode === "append"}
                    onClick={() => {
                      setSaveMode("append");
                      setSaveError(null);
                      setSavedPathResult(null);
                    }}
                    className={`tactile-btn rounded-[9px] px-3 py-1 text-[11px] font-medium disabled:cursor-not-allowed disabled:opacity-45 ${
                      saveMode === "append"
                        ? "glass-segmented-tab-active text-hub-text"
                        : "text-hub-textSecondary hover:text-hub-text"
                    }`}
                  >
                    Дописать в конец
                  </button>
                </div>

                {existingNotes.length > 0 && (
                  <span className="tabular-nums text-[11px] text-hub-textMuted">
                    В Vault: {existingNotes.length} заметок
                  </span>
                )}
              </div>

              {saveMode === "create" ? (
                <div className="space-y-1.5">
                  <label className="block text-[11px] font-medium text-hub-textSecondary">
                    Относительный путь файла (.md)
                  </label>
                  <input
                    type="text"
                    value={newPath}
                    onChange={(e) => {
                      setNewPath(e.target.value);
                      setSavedPathResult(null);
                    }}
                    placeholder="Inbox/Заметка 2026-12-03.md"
                    className="glass-input w-full rounded-xl px-3 py-1.5 font-mono text-xs text-hub-text"
                  />
                  {hasTraversal && (
                    <div className="text-[11px] text-hub-err">
                      Путь не должен содержать `..`.
                    </div>
                  )}
                  {!hasTraversal && normalizedNewPath && !isMdPath && (
                    <div className="text-[11px] text-hub-err">
                      Файл должен иметь расширение `.md`.
                    </div>
                  )}
                  {duplicateExisting && (
                    <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-700/30 bg-amber-100/80 px-3 py-2 text-[11px] text-amber-900">
                      <span>Файл «{normalizedNewPath}» уже существует — защита от перезаписи.</span>
                      <button
                        type="button"
                        onClick={() => {
                          setAppendTargetPath(normalizedNewPath);
                          setSaveMode("append");
                        }}
                        className="font-semibold underline"
                      >
                        Дописать в конец →
                      </button>
                    </div>
                  )}
                </div>
              ) : (
                <div className="space-y-1.5">
                  <label className="block text-[11px] font-medium text-hub-textSecondary">
                    Выберите существующую заметку для добавления в конец
                  </label>
                  <GlassSelect
                    ariaLabel="Выбор заметки для добавления в конец"
                    size="sm"
                    value={effectiveAppendPath}
                    onChange={(val) => {
                      setAppendTargetPath(val);
                      setSavedPathResult(null);
                    }}
                    options={existingNotes.map((n) => ({
                      value: n.rel_path,
                      label: n.title || n.rel_path,
                      description: n.rel_path,
                    }))}
                    className="w-full"
                  />
                </div>
              )}

              {/* Content preview/edit */}
              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-[11px] text-hub-textSecondary">
                  <span>
                    {saveMode === "append"
                      ? "Фрагмент, который будет дописан в конец файла"
                      : "Содержимое новой заметки (Markdown)"}
                  </span>
                  <span className="tabular-nums text-[10px] text-hub-textMuted">
                    {noteBodyDraft.length} симв.
                  </span>
                </div>
                <textarea
                  value={noteBodyDraft}
                  onChange={(e) => {
                    setNoteBodyDraft(e.target.value);
                    setSavedPathResult(null);
                  }}
                  rows={8}
                  aria-label="Текст заметки для сохранения в Obsidian"
                  className="glass-input w-full resize-y rounded-xl p-3 font-mono text-xs leading-relaxed text-hub-text"
                />
              </div>
            </>
          )}

          {saveError && (
            <div className="rounded-xl border border-hub-err/25 bg-hub-errBg px-3 py-2 text-xs text-hub-err">
              {saveError}
            </div>
          )}

          {savedPathResult && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-hub-ok/25 bg-hub-okBg px-3 py-2 text-xs text-hub-ok">
              <span>
                Сохранено и проиндексировано:{" "}
                <strong className="font-mono">{savedPathResult}</strong>
              </span>
              {onNavigateToObsidian && (
                <button
                  type="button"
                  onClick={() => {
                    const target = savedPathResult;
                    onClose();
                    onNavigateToObsidian(target);
                  }}
                  className="font-semibold underline"
                >
                  Открыть в Памяти →
                </button>
              )}
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="flex items-center justify-end gap-2 border-t border-[#B8A898]/25 px-5 py-3">
          <button
            type="button"
            onClick={onClose}
            className="topbar-glass-pill tactile-btn rounded-full px-3.5 py-1.5 text-xs font-medium text-hub-textSecondary hover:text-hub-text"
          >
            {savedPathResult ? "Готово" : "Отмена"}
          </button>
          <button
            type="button"
            disabled={!canSave}
            onClick={() => saveMutation.mutate()}
            className="btn-amber-glass tactile-btn inline-flex items-center gap-1.5 rounded-full px-4 py-1.5 text-xs disabled:cursor-not-allowed disabled:opacity-45"
          >
            {saveMutation.isPending ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Save className="h-3.5 w-3.5" />
            )}
            <span>Сохранить</span>
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}

function formatReceiptTierBadge(receipt: RoutingReceipt): {
  label: string;
  className: string;
} {
  if (
    receipt.cost_tier === "local_free" ||
    receipt.model_id.includes(":free")
  ) {
    return {
      label: "Free",
      className:
        "border-emerald-700/25 bg-emerald-50/85 text-emerald-800",
    };
  }
  if (receipt.cost_tier === "cheap_api") {
    return receipt.complexity >= 3
      ? {
          label: "Balanced",
          className:
            "border-[#9E522A]/30 bg-[rgba(158,82,42,0.12)] text-[#7C3B1A]",
        }
      : {
          label: "Eco",
          className:
            "border-[#9E522A]/30 bg-[rgba(158,82,42,0.12)] text-[#7C3B1A]",
        };
  }
  if (receipt.cost_tier === "subscription") {
    return {
      label: "Balanced",
      className: "border-amber-700/25 bg-amber-50/85 text-amber-900",
    };
  }
  return {
    label: "Flagship",
    className: "border-[#604430]/35 bg-[#EFE3D8]/90 text-[#47352A]",
  };
}

function formatReceiptTransportBadge(receipt: RoutingReceipt): {
  label: string;
  className: string;
} {
  if (receipt.transport_used === "web_extension") {
    return {
      label: "Web: Extension",
      className:
        "border-[#8C4A28]/35 bg-[rgba(181,104,64,0.14)] text-[#7C3B1A]",
    };
  }
  if (receipt.transport_used === "web_playwright") {
    return {
      label: "Web: Playwright",
      className: "border-sky-700/30 bg-sky-50/85 text-sky-900",
    };
  }
  return {
    label: "API",
    className: "border-hub-borderStrong/65 bg-hub-elevated/75 text-hub-textSecondary",
  };
}

function RoutingReceiptCard({
  receipt,
  usage,
  isStreaming,
  onEscalate,
  onOpenObsidianRef,
  onOpenSkill,
  onOpenProjectFile,
}: {
  receipt: RoutingReceipt;
  usage?: MessageUsage | null;
  isStreaming?: boolean;
  onEscalate: (receiptId: string, targetModelId?: string) => void;
  onOpenObsidianRef?: (item: ObsidianRefItem) => void;
  onOpenSkill?: (skillName: string) => void;
  onOpenProjectFile?: (relPath: string) => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const [selectedEscalateTarget, setSelectedEscalateTarget] = useState<string>(
    receipt.escalation_targets[0] ?? "",
  );

  const activatedSkills = receipt.activated_skills ?? [];
  const obsidianRefs = receipt.obsidian_refs ?? [];
  const attachedFiles = receipt.attached_files ?? [];
  const hasContext =
    activatedSkills.length > 0 ||
    obsidianRefs.length > 0 ||
    attachedFiles.length > 0;

  const canEscalate = Boolean(
    receipt.escalation_targets.length > 0 && !isStreaming,
  );
  const targetEscalateModel = receipt.escalation_targets.includes(
    selectedEscalateTarget,
  )
    ? selectedEscalateTarget
    : receipt.escalation_targets[0];

  const tierBadge = formatReceiptTierBadge(receipt);
  const transportBadge = formatReceiptTransportBadge(receipt);
  const exactTotalTokens = usage
    ? usage.prompt_tokens +
      usage.completion_tokens +
      (usage.reasoning_tokens ?? 0)
    : 0;

  return (
    <div className="mt-2 rounded-2xl border border-hub-border/75 bg-hub-panel/80 px-3.5 py-2 text-xs text-hub-textSecondary backdrop-blur-md">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1.5 font-mono text-[11px] font-medium text-hub-text">
            <Cpu className="h-3.5 w-3.5 text-hub-accentText" />
            <span>{receipt.model_id}</span>
          </span>

          <span
            title={`Тарифный уровень маршрута: ${receipt.cost_tier} · сложность ${receipt.complexity}/5`}
            className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${tierBadge.className}`}
          >
            {tierBadge.label}
          </span>

          <span
            title={
              receipt.arbiter_reason
                ? `Фактический транспорт: ${transportBadge.label} · ${receipt.arbiter_reason}`
                : `Фактический транспорт: ${transportBadge.label}`
            }
            className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold ${transportBadge.className}`}
          >
            <Globe className="h-3 w-3" />
            <span>{transportBadge.label}</span>
          </span>

          <span className="text-hub-borderStrong">·</span>

          <span
            title={`Политика сети: ${receipt.proxy_policy_applied}`}
            className="text-[11px] text-hub-textMuted"
          >
            {formatProxyHuman(receipt)}
          </span>

          {receipt.fallback_used && (
            <span
              title={
                receipt.fallback_reason ??
                "Сработал автоматический переход на резервного провайдера"
              }
              className="inline-flex items-center gap-1 rounded-full bg-hub-warnBg px-2 py-0.5 text-[11px] font-medium text-hub-warn"
            >
              <AlertTriangle className="h-3 w-3" />
              <span>Резерв</span>
            </span>
          )}

          {receipt.translation_applied && (
            <span
              title={`Code-Safe перевод (${receipt.translation_direction ?? "ru->en"} · движок: ${
                receipt.translation_provider ?? receipt.translation_engine ?? "external"
              })${
                (receipt.translation_tokens_saved ?? 0) > 0
                  ? ` · экономия ~${receipt.translation_tokens_saved} ток.`
                  : ""
              }`}
              className="inline-flex items-center gap-1 rounded-full border border-[#B56840]/35 bg-[rgba(196,118,78,0.14)] px-2 py-0.5 text-[10px] font-semibold text-[#7C3B1A]"
            >
              <Languages className="h-3 w-3" />
              <span>
                RU⇄EN
                {receipt.translation_round_trip ? " · Круг" : ""}
                {(receipt.translation_tokens_saved ?? 0) > 0
                  ? ` (−${receipt.translation_tokens_saved} ток.)`
                  : ""}
              </span>
            </span>
          )}

          {(receipt.dlp_redacted_count ?? 0) > 0 && (
            <span
              title="DLP Secret Scrubber автоматически замаскировал потенциальные ключи/пароли как [REDACTED_SECRET] перед отправкой во внешнюю модель"
              className="inline-flex items-center gap-1 rounded-full border border-emerald-600/35 bg-emerald-50/85 px-2 py-0.5 text-[10px] font-semibold text-emerald-800"
            >
              <ShieldCheck className="h-3 w-3" />
              <span>DLP · скрыто секретов: {receipt.dlp_redacted_count}</span>
            </span>
          )}

          {usage ? (
            <span
              title={`Вход: ${usage.prompt_tokens} · Выход: ${usage.completion_tokens}${
                usage.reasoning_tokens
                  ? ` · Рассуждения: ${usage.reasoning_tokens}`
                  : ""
              }`}
              className="tabular-nums text-[11px] text-hub-textMuted"
            >
              · {usage.latency_ms} мс ·{" "}
              <span className="font-mono font-medium text-hub-textSecondary">
                {exactTotalTokens.toLocaleString("ru-RU")} ток
              </span>{" "}
              ·{" "}
              <span className="font-medium text-hub-textSecondary">
                ${usage.cost_usd.toFixed(4)} ({usage.cost_rub.toFixed(2)} ₽)
              </span>
            </span>
          ) : (
            <span className="tabular-nums text-[11px] text-hub-textMuted">
              · оценка ~${receipt.estimated_cost_usd.toFixed(4)} (
              {receipt.estimated_cost_rub.toFixed(2)} ₽)
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {canEscalate && (
            <div className="inline-flex items-center gap-1">
              {receipt.escalation_targets.length > 1 && (
                <GlassSelect
                  ariaLabel="Цель эскалации"
                  size="xs"
                  value={targetEscalateModel}
                  onChange={setSelectedEscalateTarget}
                  options={receipt.escalation_targets.map((target) => ({
                    value: target,
                    label: target,
                  }))}
                  className="max-w-[175px] font-mono"
                />
              )}
              <button
                type="button"
                onClick={() => onEscalate(receipt.id, targetEscalateModel)}
                title={`Повторить на более мощной модели: ${targetEscalateModel}`}
                className="glass-chip inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-medium"
              >
                <ArrowUpRight className="h-3 w-3 text-hub-accentText" />
                <span>Эскалация</span>
              </button>
            </div>
          )}

          <button
            type="button"
            onClick={() => setExpanded((prev) => !prev)}
            aria-expanded={expanded}
            className="inline-flex items-center gap-0.5 rounded-full px-2 py-0.5 text-[11px] font-medium text-hub-textMuted transition hover:bg-hub-elevated hover:text-hub-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/35"
          >
            <span>Детали</span>
            {expanded ? (
              <ChevronUp className="h-3.5 w-3.5" />
            ) : (
              <ChevronDown className="h-3.5 w-3.5" />
            )}
          </button>
        </div>
      </div>

      {/* Activated Context Strip */}
      {hasContext && (
        <div className="mt-2 flex flex-wrap items-center gap-1.5 border-t border-hub-border/60 pt-2">
          {activatedSkills.map((skillName) => (
            <button
              key={`skill-${skillName}`}
              type="button"
              onClick={() => onOpenSkill?.(skillName)}
              disabled={!onOpenSkill}
              className="glass-chip inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-medium disabled:cursor-default"
            >
              <Sparkles className="h-3 w-3 text-hub-accentText" />
              <span>@skill:{skillName}</span>
            </button>
          ))}

          {obsidianRefs.map((refItem, idx) => (
            <ObsidianRefPill
              key={`obs-${refItem.rel_path}-${idx}`}
              item={refItem}
              onClick={
                onOpenObsidianRef
                  ? () => onOpenObsidianRef(refItem)
                  : undefined
              }
            />
          ))}

          {attachedFiles.map((filePath) => (
            <button
              key={`file-${filePath}`}
              type="button"
              onClick={() => onOpenProjectFile?.(filePath)}
              disabled={!onOpenProjectFile}
              className="glass-chip inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-medium disabled:cursor-default"
            >
              <FileCode className="h-3 w-3 text-hub-ok" />
              <span className="max-w-[200px] truncate">{filePath}</span>
            </button>
          ))}
        </div>
      )}

      {/* Expandable Technical Details */}
      <div
        className="glass-accordion"
        data-open={expanded ? "true" : "false"}
        aria-hidden={!expanded}
      >
        <div className="glass-accordion-inner overflow-hidden">
          <div className="mt-2 space-y-1.5 border-t border-hub-border/60 pt-2 text-[11px] text-hub-textMuted">
            <div className="flex flex-wrap gap-x-4 gap-y-1">
              <span>
                Блок: <strong className="text-hub-text">{receipt.block_id}</strong>
              </span>
              <span>
                Категория:{" "}
                <strong className="text-hub-text">
                  #{receipt.category_id} ({receipt.category_slug})
                </strong>
              </span>
              <span className="tabular-nums">
                Сложность:{" "}
                <strong className="text-hub-text">{receipt.complexity}/5</strong>
              </span>
              <span>
                Режим:{" "}
                <strong className="font-mono text-hub-text">
                  {receipt.execution_mode}
                </strong>
              </span>
              <span>
                Контур:{" "}
                <strong className="font-mono text-hub-text">
                  {receipt.contour}
                </strong>
              </span>
              <span>
                Уровень:{" "}
                <strong className="font-mono text-hub-text">
                  {receipt.cost_tier}
                </strong>
              </span>
              {receipt.triage_source && (
                <span className="tabular-nums">
                  Triage:{" "}
                  <strong className="font-mono text-hub-text">
                    {receipt.triage_source}
                  </strong>
                  {receipt.triage_latency_ms !== undefined
                    ? ` (${receipt.triage_latency_ms} мс)`
                    : ""}
                </span>
              )}
            </div>
            {receipt.fallback_reason && (
              <div className="text-hub-warn">
                <span className="font-medium">Причина резервирования:</span>{" "}
                {receipt.fallback_reason}
              </div>
            )}
            {receipt.arbiter_reason && (
              <div>
                <span className="font-medium text-hub-textSecondary">
                  Причина выбора Арбитра ({transportBadge.label}):
                </span>{" "}
                {receipt.arbiter_reason}
              </div>
            )}
            <div>
              <span className="font-medium text-hub-textSecondary">
                Обоснование маршрута:
              </span>{" "}
              {receipt.decision_reason}
            </div>
            <div className="font-mono text-[11px] text-hub-textMuted">
              receipt_id: {receipt.id}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

const EMPTY_PROVIDERS: ProviderStatus[] = [];
const EMPTY_RUNS: OrchestratorRun[] = [];
const EMPTY_PROJECTS: Project[] = [];

const MEDIA_DROP_EXTENSIONS = new Set([
  ".mp3",
  ".wav",
  ".ogg",
  ".m4a",
  ".mp4",
  ".mkv",
  ".webm",
]);

export function ChatView({
  headerSlot,
  apiClient = null,
  providers = EMPTY_PROVIDERS,
  orchestratorRuns = EMPTY_RUNS,
  systemPreferences,
  mockEnabled = false,
  projects = EMPTY_PROJECTS,
  onSelectProject,
  isActivatingProject = false,
  conversationId,
  messages,
  activeStreams,
  streamingMessageId,
  isSending,
  sendError,
  lastSystemError,
  activeProject,
  skills,
  obsidianNotes,
  onFetchProjectFileSuggestions,
  onDismissErrors,
  onSendMessage,
  onSelectMockAndSend,
  onStopGeneration,
  onEscalate,
  onPreviewTriage,
  onOpenSettings,
  onNavigateToMemory,
  onNavigateToOrchestrator,
}: ChatViewProps) {
  const dialogKey = conversationId ?? NEW_CHAT_DRAFT_KEY;
  const draftsByDialogId = useHubStore((s) => s.draftsByDialogId);
  const setDialogDraft = useHubStore((s) => s.setDialogDraft);
  const setDialogScrollTop = useHubStore((s) => s.setDialogScrollTop);
  const settingsOpen = useHubStore((s) => s.settingsOpen);
  const selectionMode = useHubStore((s) => s.selectionMode);
  const selectedProviderId = useHubStore((s) => s.selectedProviderId);
  const selectedModelId = useHubStore((s) => s.selectedModelId);
  const costPreference = useHubStore((s) => s.costPreference);
  const setAutoRoute = useHubStore((s) => s.setAutoRoute);
  const setExplicitTarget = useHubStore((s) => s.setExplicitTarget);
  const setCostPreference = useHubStore((s) => s.setCostPreference);
  const webBridgeChallenge = useHubStore((s) => s.webBridgeChallenge);
  const setWebBridgeChallenge = useHubStore((s) => s.setWebBridgeChallenge);
  const [challengeActionBusy, setChallengeActionBusy] = useState(false);
  const workspaceModeByDialogId = useHubStore(
    (s) => s.workspaceModeByDialogId,
  );
  const workbenchCollapsedByDialogId = useHubStore(
    (s) => s.workbenchCollapsedByDialogId,
  );
  const workbenchWidthPct = useHubStore((s) => s.workbenchWidthPct);
  const setWorkspaceMode = useHubStore((s) => s.setWorkspaceMode);
  const autoOpenWorkspaceMode = useHubStore((s) => s.autoOpenWorkspaceMode);
  const setWorkbenchCollapsed = useHubStore((s) => s.setWorkbenchCollapsed);
  const setWorkbenchWidthPct = useHubStore((s) => s.setWorkbenchWidthPct);

  const workspaceMode: WorkspaceMode =
    workspaceModeByDialogId[dialogKey] ?? "chat";
  const workbenchCollapsed = Boolean(workbenchCollapsedByDialogId[dialogKey]);

  const currentDraft = draftsByDialogId[dialogKey];
  const input = currentDraft?.text ?? "";
  const attachedChips = currentDraft?.chips ?? EMPTY_CHIPS;

  const setInput = useCallback(
    (text: string) => {
      setDialogDraft(dialogKey, { text });
    },
    [dialogKey, setDialogDraft],
  );

  const [saveObsidianContent, setSaveObsidianContent] = useState<string | null>(
    null,
  );
  const [copiedMsgId, setCopiedMsgId] = useState<string | null>(null);
  const [mobileSplitTab, setMobileSplitTab] = useState<"chat" | "workbench">(
    "chat",
  );
  const [isDraggingDivider, setIsDraggingDivider] = useState(false);

  // Media Studio preset state
  const [mediaType, setMediaType] = useState<MediaStudioKind>("image");
  const [mediaAspectRatio, setMediaAspectRatio] = useState("default");
  const [mediaStyle, setMediaStyle] = useState("default");

  // Audio Studio preset state
  const [audioModeLabel, setAudioModeLabel] = useState("Озвучка / TTS");
  const [audioLanguage, setAudioLanguage] = useState("RU");
  const [audioTempoOrDuration, setAudioTempoOrDuration] =
    useState("Стандартный");

  const splitContainerRef = useRef<HTMLDivElement | null>(null);
  const composerDockRef = useRef<HTMLDivElement | null>(null);
  const currentModelSignature =
    selectionMode === "explicit" && selectedModelId
      ? `${selectedProviderId ?? ""}:${selectedModelId}`
      : "auto";
  const prevDialogForModelRef = useRef<string>(dialogKey);
  const prevModelSignatureRef = useRef<string>(currentModelSignature);

  useEffect(() => {
    if (prevDialogForModelRef.current !== dialogKey) {
      prevDialogForModelRef.current = dialogKey;
      prevModelSignatureRef.current = currentModelSignature;
      return;
    }
    if (prevModelSignatureRef.current === currentModelSignature) return;
    prevModelSignatureRef.current = currentModelSignature;
    if (selectionMode === "explicit") {
      const detected = detectModelWorkspaceMode(
        selectedProviderId,
        selectedModelId,
        providers,
      );
      if (detected) {
        autoOpenWorkspaceMode(dialogKey, detected);
      }
    }
  }, [
    autoOpenWorkspaceMode,
    currentModelSignature,
    dialogKey,
    providers,
    selectedModelId,
    selectedProviderId,
    selectionMode,
  ]);

  const isWorkbenchActive = workspaceMode !== "chat";
  const isWorkbenchOpen = isWorkbenchActive && !workbenchCollapsed;

  const handleDividerPointerDown = useCallback(
    (e: ReactPointerEvent<HTMLDivElement>) => {
      if (!splitContainerRef.current) return;
      e.preventDefault();
      setIsDraggingDivider(true);
      const prevUserSelect = document.body.style.userSelect;
      const prevCursor = document.body.style.cursor;
      document.body.style.userSelect = "none";
      document.body.style.cursor = "col-resize";

      const updateFromClientX = (clientX: number) => {
        const container = splitContainerRef.current;
        if (!container) return;
        const rect = container.getBoundingClientRect();
        if (rect.width <= 0) return;
        const pctFromRight = ((rect.right - clientX) / rect.width) * 100;
        setWorkbenchWidthPct(pctFromRight);
      };

      const handleMove = (moveEvent: PointerEvent) => {
        updateFromClientX(moveEvent.clientX);
      };
      const handleUp = () => {
        setIsDraggingDivider(false);
        document.body.style.userSelect = prevUserSelect;
        document.body.style.cursor = prevCursor;
        window.removeEventListener("pointermove", handleMove);
        window.removeEventListener("pointerup", handleUp);
        window.removeEventListener("pointercancel", handleUp);
      };

      window.addEventListener("pointermove", handleMove);
      window.addEventListener("pointerup", handleUp);
      window.addEventListener("pointercancel", handleUp);
    },
    [setWorkbenchWidthPct],
  );

  const [cursorPos, setCursorPos] = useState(0);
  const [dismissedAtPos, setDismissedAtPos] = useState<number | null>(null);
  const [selectedIndex, setSelectedIndex] = useState(0);
  const [triagePreview, setTriagePreview] =
    useState<TriagePreviewResponse | null>(null);
  const [triageDetailsOpen, setTriageDetailsOpen] = useState(false);
  const [isPreviewLoading, setIsPreviewLoading] = useState(false);
  const [triagePreviewError, setTriagePreviewError] = useState<string | null>(
    null,
  );
  const [megapromptEnabled, setMegapromptEnabled] = useState(false);
  const [megapromptAutoSend, setMegapromptAutoSend] = useState(false);
  const [megapromptStep, setMegapromptStep] = useState<
    "idle" | "deconstructing" | "architecting"
  >("idle");
  const [megapromptDraft, setMegapromptDraft] =
    useState<MegapromptPrepareResponse | null>(null);
  const [megapromptEditedText, setMegapromptEditedText] = useState("");
  const [megapromptError, setMegapromptError] = useState<string | null>(null);
  const [remoteProjectFiles, setRemoteProjectFiles] = useState<
    ProjectFileEntry[]
  >([]);
  const [isDragOverFiles, setIsDragOverFiles] = useState(false);
  const [pendingDroppedMedia, setPendingDroppedMedia] = useState<{
    file: File;
    engine: MediaTranscribeEngine;
    isTranscribing: boolean;
    error: string | null;
  } | null>(null);

  const [reducedMotion, setReducedMotion] = useState<boolean>(() => {
    if (typeof window === "undefined" || !window.matchMedia) return false;
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  });
  const [greeting, setGreeting] = useState<string>(() => getTimeGreeting());
  const [taglineIndex, setTaglineIndex] = useState<number>(
    () => new Date().getHours() % DYNAMIC_TAGLINES.length,
  );
  const [taglineFading, setTaglineFading] = useState(false);

  const dragDepthRef = useRef(0);
  const droppedFileContentsRef = useRef<
    Record<string, { name: string; text?: string; note?: string }>
  >({});
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const messagesContainerRef = useRef<HTMLDivElement | null>(null);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);
  const restoredDialogRef = useRef<string | null>(null);
  const lastRecordedScrollRef = useRef<{ dialogKey: string; top: number } | null>(
    null,
  );
  const scrollFlushTimerRef = useRef<number | null>(null);
  const prevScrollMetaRef = useRef<{
    dialogKey: string;
    count: number;
    streamLen: number;
  } | null>(null);

  const activeStream = streamingMessageId
    ? activeStreams[streamingMessageId]
    : undefined;

  const isStreaming = Boolean(
    streamingMessageId && activeStreams[streamingMessageId],
  );

  const awaitingFirstToken =
    isSending || Boolean(isStreaming && !(activeStream?.content?.trim()));
  const [spherePhase, setSpherePhase] = useState<
    "hidden" | "thinking" | "ready" | "closing"
  >("hidden");
  const prevAwaitingDialogRef = useRef<{
    dialogKey: string;
    awaiting: boolean;
  }>({
    dialogKey,
    awaiting: awaitingFirstToken,
  });
  const hasAssistantOutput =
    !sendError &&
    !lastSystemError &&
    (Boolean(activeStream?.content?.trim()) ||
      messages.some(
        (m) => m.role === "assistant" && m.content.trim().length > 0,
      ));
  const hasAssistantOutputRef = useRef(hasAssistantOutput);

  useEffect(() => {
    hasAssistantOutputRef.current = hasAssistantOutput;
  }, [hasAssistantOutput]);

  useEffect(() => {
    const prev = prevAwaitingDialogRef.current;
    let readyTimer: number | null = null;
    let closeTimer: number | null = null;

    if (prev.dialogKey !== dialogKey) {
      prevAwaitingDialogRef.current = {
        dialogKey,
        awaiting: awaitingFirstToken,
      };
      setSpherePhase(awaitingFirstToken ? "thinking" : "hidden");
      return;
    }

    if (awaitingFirstToken) {
      prevAwaitingDialogRef.current = { dialogKey, awaiting: true };
      setSpherePhase("thinking");
      return;
    }

    if (prev.awaiting && !awaitingFirstToken) {
      prevAwaitingDialogRef.current = { dialogKey, awaiting: false };
      if (hasAssistantOutputRef.current) {
        setSpherePhase("ready");
        readyTimer = window.setTimeout(() => {
          setSpherePhase("closing");
          closeTimer = window.setTimeout(() => {
            setSpherePhase("hidden");
          }, 340);
        }, 1050);
      } else {
        setSpherePhase("closing");
        closeTimer = window.setTimeout(() => {
          setSpherePhase("hidden");
        }, 240);
      }
    }

    return () => {
      if (readyTimer !== null) window.clearTimeout(readyTimer);
      if (closeTimer !== null) window.clearTimeout(closeTimer);
    };
  }, [awaitingFirstToken, dialogKey]);

  useEffect(() => {
    if (typeof window === "undefined" || !window.matchMedia) return;
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    const handleChange = () => setReducedMotion(mq.matches);
    mq.addEventListener("change", handleChange);
    return () => mq.removeEventListener("change", handleChange);
  }, []);

  useEffect(() => {
    const refreshGreeting = () => setGreeting(getTimeGreeting());
    refreshGreeting();
    const timer = window.setInterval(refreshGreeting, 60_000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    if (reducedMotion) {
      setTaglineFading(false);
      return;
    }
    let fadeTimer: number | null = null;
    const rotateTimer = window.setInterval(() => {
      setTaglineFading(true);
      fadeTimer = window.setTimeout(() => {
        setTaglineIndex((prev) => (prev + 1) % DYNAMIC_TAGLINES.length);
        setTaglineFading(false);
      }, 320);
    }, 7000);

    return () => {
      window.clearInterval(rotateTimer);
      if (fadeTimer !== null) window.clearTimeout(fadeTimer);
    };
  }, [reducedMotion]);

  const effectiveTaglineIndex = reducedMotion
    ? new Date().getHours() % DYNAMIC_TAGLINES.length
    : taglineIndex;

  useEffect(() => {
    setDismissedAtPos(null);
    setTriagePreview(null);
    setTriagePreviewError(null);
    setTriageDetailsOpen(false);
    setMegapromptDraft(null);
    setMegapromptEditedText("");
    setMegapromptError(null);
    setMegapromptStep("idle");
    const savedLen =
      useHubStore.getState().draftsByDialogId[dialogKey]?.text.length ?? 0;
    setCursorPos(savedLen);
  }, [dialogKey]);

  // Auto-resize composer textarea cleanly up to max-h-44 (176px)
  useLayoutEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    const maxHeight = 176;
    const rawScrollHeight = el.scrollHeight;
    const nextHeight = Math.min(rawScrollHeight, maxHeight);
    el.style.height = `${Math.max(nextHeight, 34)}px`;
    el.style.overflowY = rawScrollHeight > maxHeight ? "auto" : "hidden";
  }, [dialogKey, input]);

  // Quick keyboard focus hotkey: `/` or `Ctrl+K` / `Cmd+K` when not editing
  useEffect(() => {
    const handleGlobalKeyDown = (e: globalThis.KeyboardEvent) => {
      if (settingsOpen) return;
      const target = e.target as HTMLElement | null;
      const activeEl = document.activeElement as HTMLElement | null;
      const isEditable = (el: HTMLElement | null) =>
        Boolean(
          el &&
            (el.tagName === "INPUT" ||
              el.tagName === "TEXTAREA" ||
              el.tagName === "SELECT" ||
              el.isContentEditable),
        );
      if (isEditable(target) || isEditable(activeEl)) return;

      const isSlash = e.key === "/" && !e.ctrlKey && !e.metaKey && !e.altKey;
      const isCmdK =
        (e.ctrlKey || e.metaKey) &&
        !e.altKey &&
        !e.shiftKey &&
        e.key.toLowerCase() === "k";
      if (isSlash || isCmdK) {
        e.preventDefault();
        textareaRef.current?.focus();
      }
    };
    window.addEventListener("keydown", handleGlobalKeyDown);
    return () => window.removeEventListener("keydown", handleGlobalKeyDown);
  }, [settingsOpen]);

  // Flush recorded scroll position when leaving dialog or unmounting
  useEffect(() => {
    return () => {
      if (scrollFlushTimerRef.current !== null) {
        window.clearTimeout(scrollFlushTimerRef.current);
        scrollFlushTimerRef.current = null;
      }
      const recorded = lastRecordedScrollRef.current;
      if (recorded) {
        setDialogScrollTop(recorded.dialogKey, recorded.top);
      }
    };
  }, [dialogKey, setDialogScrollTop]);

  const handleMessagesScroll = useCallback(
    (e: UIEvent<HTMLDivElement>) => {
      const top = e.currentTarget.scrollTop;
      lastRecordedScrollRef.current = { dialogKey, top };
      if (scrollFlushTimerRef.current !== null) {
        window.clearTimeout(scrollFlushTimerRef.current);
      }
      scrollFlushTimerRef.current = window.setTimeout(() => {
        scrollFlushTimerRef.current = null;
        setDialogScrollTop(dialogKey, top);
      }, 90);
    },
    [dialogKey, setDialogScrollTop],
  );

  const activeMention = useMemo(() => {
    const token = detectActiveMention(input, cursorPos);
    if (!token) return null;
    if (dismissedAtPos !== null && dismissedAtPos === token.start) return null;
    return token;
  }, [input, cursorPos, dismissedAtPos]);

  useEffect(() => {
    if (
      !activeMention ||
      activeMention.mode !== "file" ||
      !activeProject ||
      !onFetchProjectFileSuggestions
    ) {
      return;
    }
    let cancelled = false;

    const timer = window.setTimeout(() => {
      void onFetchProjectFileSuggestions(
        activeProject.id,
        activeMention.query,
      )
        .then((items) => {
          if (!cancelled) setRemoteProjectFiles(items);
        })
        .catch(() => {
          // Ignore transient fetch error
        });
    }, 120);

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [activeMention, activeProject, onFetchProjectFileSuggestions]);

  const suggestions: MentionSuggestion[] = useMemo(() => {
    if (!activeMention) return [];
    const q = activeMention.query.toLowerCase();
    const list: MentionSuggestion[] = [];

    if (activeMention.mode === "any") {
      const megaMatch =
        !q ||
        "megaprompt".includes(q) ||
        "мегапромпт".includes(q) ||
        "архитектор".includes(q);
      if (megaMatch) {
        list.push({
          type: "megaprompt",
          key: "cmd:megaprompt",
          label: "@megaprompt",
          sublabel: "@мегапромпт · 2-шаговый",
          description:
            "Деконструктор -> Промпт-архитектор: соберёт детальный мегапромпт",
        });
      }
    }

    if (activeMention.mode === "any" || activeMention.mode === "skill") {
      const matchedSkills = skills.filter(
        (s) =>
          s.enabled !== false &&
          (!q ||
            s.name.toLowerCase().includes(q) ||
            s.description.toLowerCase().includes(q)),
      );
      for (const s of matchedSkills) {
        list.push({
          type: "chip",
          key: `skill:${s.name}`,
          chip: {
            kind: "skill",
            id: s.name,
            label: s.name,
            sublabel: s.source,
          },
          description: s.description,
        });
      }
    }

    if (activeMention.mode === "file" && activeProject) {
      const matchedFiles = remoteProjectFiles
        .filter((f) => !q || f.rel_path.toLowerCase().includes(q))
        .slice(0, 15);
      for (const f of matchedFiles) {
        list.push({
          type: "chip",
          key: `file:${f.rel_path}`,
          chip: {
            kind: "file",
            id: f.rel_path,
            label: f.rel_path,
            sublabel: `${Math.max(1, Math.round(f.size_bytes / 1024))} KB`,
          },
          description: `Файл проекта (${f.size_bytes} B)`,
        });
      }
    }

    return list;
  }, [activeMention, activeProject, remoteProjectFiles, skills]);

  const safeSelectedIndex =
    suggestions.length > 0 ? Math.min(selectedIndex, suggestions.length - 1) : 0;

  const addChip = useCallback(
    (chip: ChatContextChip) => {
      const existing =
        useHubStore.getState().draftsByDialogId[dialogKey]?.chips ?? EMPTY_CHIPS;
      if (existing.some((c) => c.kind === chip.kind && c.id === chip.id)) {
        return;
      }
      setDialogDraft(dialogKey, { chips: [...existing, chip] });
    },
    [dialogKey, setDialogDraft],
  );

  const removeChip = useCallback(
    (kind: ChatContextChip["kind"], id: string) => {
      if (kind === "file" && id in droppedFileContentsRef.current) {
        delete droppedFileContentsRef.current[id];
      }
      const existing =
        useHubStore.getState().draftsByDialogId[dialogKey]?.chips ?? EMPTY_CHIPS;
      setDialogDraft(dialogKey, {
        chips: existing.filter((c) => !(c.kind === kind && c.id === id)),
      });
    },
    [dialogKey, setDialogDraft],
  );

  const handleDragEnter = useCallback((e: DragEvent<HTMLDivElement>) => {
    if (!e.dataTransfer.types.includes("Files")) return;
    e.preventDefault();
    e.stopPropagation();
    dragDepthRef.current += 1;
    setIsDragOverFiles(true);
  }, []);

  const handleDragOver = useCallback((e: DragEvent<HTMLDivElement>) => {
    if (!e.dataTransfer.types.includes("Files")) return;
    e.preventDefault();
    e.stopPropagation();
    e.dataTransfer.dropEffect = "copy";
    setIsDragOverFiles(true);
  }, []);

  const handleDragLeave = useCallback((e: DragEvent<HTMLDivElement>) => {
    if (!e.dataTransfer.types.includes("Files")) return;
    e.preventDefault();
    e.stopPropagation();
    dragDepthRef.current = Math.max(0, dragDepthRef.current - 1);
    if (dragDepthRef.current === 0) {
      setIsDragOverFiles(false);
    }
  }, []);

  const handleDrop = useCallback(
    (e: DragEvent<HTMLDivElement>) => {
      if (!e.dataTransfer.files || e.dataTransfer.files.length === 0) {
        dragDepthRef.current = 0;
        setIsDragOverFiles(false);
        return;
      }
      e.preventDefault();
      e.stopPropagation();
      dragDepthRef.current = 0;
      setIsDragOverFiles(false);

      const droppedFiles = Array.from(e.dataTransfer.files);
      void (async () => {
        for (const file of droppedFiles) {
          const dotIdx = file.name.lastIndexOf(".");
          const ext = dotIdx >= 0 ? file.name.slice(dotIdx).toLowerCase() : "";
          if (MEDIA_DROP_EXTENSIONS.has(ext)) {
            setPendingDroppedMedia({
              file,
              engine: mockEnabled ? "mock" : "cloud_free",
              isTranscribing: false,
              error: null,
            });
            continue;
          }

          let matchedProjectRelPath: string | null = null;
          if (activeProject && onFetchProjectFileSuggestions) {
            try {
              const candidates = await onFetchProjectFileSuggestions(
                activeProject.id,
                file.name,
              );
              const exact = candidates.find((c) => c.rel_path === file.name);
              if (exact) {
                matchedProjectRelPath = exact.rel_path;
              } else {
                const suffixMatches = candidates.filter((c) =>
                  c.rel_path.endsWith(`/${file.name}`),
                );
                if (suffixMatches.length === 1) {
                  matchedProjectRelPath = suffixMatches[0].rel_path;
                }
              }
            } catch {
              // Fallback to local text attachment below
            }
          }

          if (matchedProjectRelPath) {
            addChip({
              kind: "file",
              id: matchedProjectRelPath,
              label: matchedProjectRelPath,
              sublabel: activeProject?.name,
            });
            continue;
          }

          const chipId = `${DROPPED_FILE_PREFIX}${file.name}:${file.size}:${file.lastModified}`;
          if (file.size <= MAX_DROPPED_FILE_BYTES) {
            try {
              const rawText = await file.text();
              if (!rawText.includes("\u0000")) {
                droppedFileContentsRef.current[chipId] = {
                  name: file.name,
                  text: rawText,
                };
              } else {
                droppedFileContentsRef.current[chipId] = {
                  name: file.name,
                  note: `Бинарный файл (${formatDroppedSize(file.size)})`,
                };
              }
            } catch {
              droppedFileContentsRef.current[chipId] = {
                name: file.name,
                note: `Локальный файл (${formatDroppedSize(file.size)})`,
              };
            }
          } else {
            droppedFileContentsRef.current[chipId] = {
              name: file.name,
              note: `Файл ${formatDroppedSize(file.size)} (превышает лимит текстовой вставки 64 КБ)`,
            };
          }

          addChip({
            kind: "file",
            id: chipId,
            label: file.name,
            sublabel: formatDroppedSize(file.size),
          });
        }
      })();
    },
    [activeProject, addChip, mockEnabled, onFetchProjectFileSuggestions],
  );

  const applySuggestion = useCallback(
    (item: MentionSuggestion) => {
      if (!activeMention) return;
      const before = input.slice(0, activeMention.start);
      const after = input.slice(activeMention.end);

      if (item.type === "megaprompt") {
        setMegapromptEnabled(true);
      } else {
        addChip(item.chip);
      }
      const trimmedAfter = after.startsWith(" ") ? after.slice(1) : after;
      const separator = before.endsWith(" ") || before.length === 0 ? "" : " ";
      const nextValue = `${before}${separator}${trimmedAfter}`;
      const nextCursor = (before + separator).length;
      setInput(nextValue);
      setCursorPos(nextCursor);
      setDismissedAtPos(null);
      setSelectedIndex(0);
      window.requestAnimationFrame(() => {
        textareaRef.current?.focus();
        textareaRef.current?.setSelectionRange(nextCursor, nextCursor);
      });
    },
    [activeMention, addChip, input, setInput],
  );

  const buildPayload = useCallback(
    (promptText: string): SendChatPayload => {
      const inline = parseInlineMentions(promptText);
      const chipSkills = attachedChips
        .filter((c) => c.kind === "skill")
        .map((c) => c.id);
      const chipObsidian = attachedChips
        .filter((c) => c.kind === "obsidian")
        .map((c) => c.id);
      const chipFiles = attachedChips
        .filter((c) => c.kind === "file")
        .map((c) => c.id);

      const projectFiles = chipFiles.filter(
        (id) => !id.startsWith(DROPPED_FILE_PREFIX),
      );
      const droppedIds = chipFiles.filter((id) =>
        id.startsWith(DROPPED_FILE_PREFIX),
      );

      const droppedBlocks: string[] = [];
      for (const droppedId of droppedIds) {
        const stored = droppedFileContentsRef.current[droppedId];
        const chipMeta = attachedChips.find(
          (c) => c.kind === "file" && c.id === droppedId,
        );
        const displayName = stored?.name ?? chipMeta?.label ?? "dropped-file";
        if (stored?.text !== undefined) {
          droppedBlocks.push(
            `<attached_file name="${escapeAttr(displayName)}">\n${stored.text}\n</attached_file>`,
          );
        } else {
          const note = stored?.note ?? "Локальный прикреплённый файл";
          droppedBlocks.push(
            `<attached_file name="${escapeAttr(displayName)}" note="${escapeAttr(note)}" />`,
          );
        }
      }

      const finalPrompt =
        droppedBlocks.length > 0
          ? `${promptText}\n\n${droppedBlocks.join("\n\n")}`
          : promptText;

      const explicitObsidian = uniqueStrings([
        ...chipObsidian,
        ...inline.obsidianNotes,
      ]);
      const autoObsQuery =
        explicitObsidian.length === 0 && obsidianNotes.length > 0
          ? buildAutoObsidianQuery(promptText)
          : null;
      const mentionedObsidianNotes =
        explicitObsidian.length > 0
          ? explicitObsidian
          : autoObsQuery
            ? [autoObsQuery]
            : [];

      return {
        prompt: finalPrompt,
        mentioned_skills: uniqueStrings([...chipSkills, ...inline.skills]),
        mentioned_obsidian_notes: mentionedObsidianNotes,
        mentioned_files: uniqueStrings([...projectFiles, ...inline.files]),
        project_id: activeProject?.id,
      };
    },
    [activeProject?.id, attachedChips, obsidianNotes.length],
  );

  const formatPromptForWorkspace = useCallback(
    (trimmedPrompt: string): string => {
      if (workspaceMode === "media") {
        const typeLabel =
          mediaType === "video"
            ? "Видео"
            : mediaType === "3d_model"
              ? "3D"
              : "Изображение";
        const parts = [`Тип: ${typeLabel}`];
        if (mediaAspectRatio !== "default") {
          parts.push(`Формат: ${mediaAspectRatio}`);
        }
        if (mediaStyle !== "default") {
          parts.push(`Стиль: ${mediaStyle}`);
        }
        return `${trimmedPrompt}\n\n[Медиа-параметры: ${parts.join(", ")}]`;
      }
      if (workspaceMode === "audio") {
        const parts = [
          `Режим: ${audioModeLabel}`,
          `Язык: ${audioLanguage}`,
          `Темп/Длительность: ${audioTempoOrDuration}`,
        ];
        return `${trimmedPrompt}\n\n[Аудио-параметры: ${parts.join(", ")}]`;
      }
      return trimmedPrompt;
    },
    [
      audioLanguage,
      audioModeLabel,
      audioTempoOrDuration,
      mediaAspectRatio,
      mediaStyle,
      mediaType,
      workspaceMode,
    ],
  );

  const handleInsertTranscriptToChat = useCallback(
    (transcriptText: string) => {
      const clean = transcriptText.trim();
      if (!clean) return;
      const cur = input.trim();
      const next = cur ? `${input.trimEnd()}\n\n${clean}` : clean;
      setInput(next);
      window.requestAnimationFrame(() => {
        textareaRef.current?.focus();
      });
    },
    [input, setInput],
  );

  const handleTranscribeDroppedMedia = useCallback(async () => {
    if (!apiClient || !pendingDroppedMedia) return;
    setPendingDroppedMedia((prev) =>
      prev ? { ...prev, isTranscribing: true, error: null } : null,
    );
    try {
      const res = await apiClient.transcribeMedia({
        file: pendingDroppedMedia.file,
        engine: pendingDroppedMedia.engine,
        language: "auto",
      });
      handleInsertTranscriptToChat(res.text);
      setPendingDroppedMedia(null);
    } catch (err) {
      setPendingDroppedMedia((prev) =>
        prev
          ? {
              ...prev,
              isTranscribing: false,
              error: err instanceof Error ? err.message : String(err),
            }
          : null,
      );
    }
  }, [apiClient, handleInsertTranscriptToChat, pendingDroppedMedia]);

  const handleAttachFileFromWorkbench = useCallback(
    (relPath: string) => {
      addChip({
        kind: "file",
        id: relPath,
        label: relPath,
        sublabel: activeProject?.name,
      });
    },
    [activeProject?.name, addChip],
  );

  const sendResolvedPrompt = useCallback(
    (promptToSend: string) => {
      const detectedFromPrompt = detectPromptWorkspaceMode(promptToSend);
      if (detectedFromPrompt) {
        autoOpenWorkspaceMode(dialogKey, detectedFromPrompt);
      }
      const effectivePrompt = formatPromptForWorkspace(promptToSend);
      const payload: SendChatPayload = {
        ...buildPayload(effectivePrompt),
        draftKeyToClear: dialogKey,
      };
      onSendMessage(payload);
      setMegapromptEnabled(false);
      setCursorPos(0);
      setDismissedAtPos(null);
      setTriagePreview(null);
      setTriagePreviewError(null);
      setTriageDetailsOpen(false);
      setMegapromptDraft(null);
      setMegapromptEditedText("");
      setMegapromptError(null);
    },
    [
      autoOpenWorkspaceMode,
      buildPayload,
      dialogKey,
      formatPromptForWorkspace,
      onSendMessage,
    ],
  );

  const handleSubmit = useCallback(() => {
    const trimmed = input.trim();
    if (!trimmed || isSending || isStreaming || megapromptStep !== "idle") {
      return;
    }
    const inlineMega = hasMegapromptDirective(trimmed);
    const cleanedPrompt = inlineMega
      ? stripMegapromptDirective(trimmed)
      : trimmed;
    const explicitMega = megapromptEnabled || inlineMega;
    const shouldCheckAutoMega =
      !explicitMega &&
      Boolean(systemPreferences?.auto_megaprompt_short_complex) &&
      Boolean(apiClient) &&
      Boolean(onPreviewTriage) &&
      workspaceMode === "chat" &&
      cleanedPrompt.length > 0 &&
      cleanedPrompt.length <= 160;

    if ((explicitMega && apiClient) || shouldCheckAutoMega) {
      const targetPrompt = cleanedPrompt || trimmed;
      void (async () => {
        setMegapromptError(null);
        setMegapromptStep("deconstructing");
        const phaseTimer = window.setTimeout(() => {
          setMegapromptStep((prev) =>
            prev === "deconstructing" ? "architecting" : prev,
          );
        }, 550);
        try {
          const basePayload = buildPayload(formatPromptForWorkspace(targetPrompt));
          let proceedWithMega = explicitMega;
          if (!proceedWithMega && onPreviewTriage) {
            const preview = await onPreviewTriage(basePayload);
            proceedWithMega = preview.triage.complexity >= 4;
          }
          if (!proceedWithMega) {
            window.clearTimeout(phaseTimer);
            setMegapromptStep("idle");
            sendResolvedPrompt(targetPrompt);
            return;
          }
          const res = await apiClient!.prepareMegaprompt({
            prompt: targetPrompt,
            conversation_id:
              dialogKey === NEW_CHAT_DRAFT_KEY ? null : dialogKey,
            project_id: basePayload.project_id ?? null,
            mentioned_files: basePayload.mentioned_files,
            mentioned_obsidian_notes: basePayload.mentioned_obsidian_notes,
            mentioned_skills: basePayload.mentioned_skills,
          });
          if (megapromptAutoSend) {
            sendResolvedPrompt(res.prepared_megaprompt);
          } else {
            setMegapromptDraft(res);
            setMegapromptEditedText(res.prepared_megaprompt);
          }
        } catch (err) {
          setMegapromptError(
            err instanceof Error
              ? err.message
              : "Ошибка подготовки мегапромпта",
          );
        } finally {
          window.clearTimeout(phaseTimer);
          setMegapromptStep("idle");
        }
      })();
      return;
    }
    sendResolvedPrompt(cleanedPrompt || trimmed);
  }, [
    apiClient,
    buildPayload,
    dialogKey,
    formatPromptForWorkspace,
    input,
    isSending,
    isStreaming,
    megapromptAutoSend,
    megapromptEnabled,
    megapromptStep,
    onPreviewTriage,
    sendResolvedPrompt,
    systemPreferences?.auto_megaprompt_short_complex,
    workspaceMode,
  ]);

  const handlePreviewTriage = useCallback(async () => {
    const trimmed = input.trim();
    if (!trimmed || !onPreviewTriage || isPreviewLoading) return;
    setIsPreviewLoading(true);
    setTriagePreviewError(null);
    try {
      const effectivePrompt = formatPromptForWorkspace(trimmed);
      const res = await onPreviewTriage(buildPayload(effectivePrompt));
      setTriagePreview(res);
    } catch (err) {
      setTriagePreviewError(
        err instanceof Error ? err.message : "Ошибка предпросмотра маршрута",
      );
    } finally {
      setIsPreviewLoading(false);
    }
  }, [
    buildPayload,
    formatPromptForWorkspace,
    input,
    isPreviewLoading,
    onPreviewTriage,
  ]);

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (activeMention && suggestions.length > 0) {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        setSelectedIndex((prev) => (prev + 1) % suggestions.length);
        return;
      }
      if (e.key === "ArrowUp") {
        e.preventDefault();
        setSelectedIndex(
          (prev) => (prev - 1 + suggestions.length) % suggestions.length,
        );
        return;
      }
      if (e.key === "Enter" || e.key === "Tab") {
        e.preventDefault();
        applySuggestion(suggestions[safeSelectedIndex]);
        return;
      }
      if (e.key === "Escape") {
        e.preventDefault();
        setDismissedAtPos(activeMention.start);
        return;
      }
    }

    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSubmit();
    }
  };

  const displayedMessages = useMemo(() => {
    if (!activeStream) return messages;
    const exists = messages.some((m) => m.id === activeStream.messageId);
    if (exists) {
      return messages.map((m) =>
        m.id === activeStream.messageId
          ? {
              ...m,
              content: activeStream.content || m.content,
              receipt: activeStream.receipt ?? m.receipt,
              usage: activeStream.usage ?? m.usage,
            }
          : m,
      );
    }
    const synthetic: ChatMessage = {
      id: activeStream.messageId,
      conversation_id: activeStream.conversationId,
      role: "assistant",
      content: activeStream.content,
      created_at: new Date().toISOString(),
      receipt: activeStream.receipt ?? undefined,
      usage: activeStream.usage ?? undefined,
    };
    return [...messages, synthetic];
  }, [activeStream, messages]);

  const isEmpty = !conversationId || displayedMessages.length === 0;

  // Reset scroll restoration marker whenever switching active dialog
  useLayoutEffect(() => {
    restoredDialogRef.current = null;
  }, [dialogKey]);

  // Restore saved scrollTop on mount / dialog switch, or smooth-scroll on new messages / active streaming
  useLayoutEffect(() => {
    const el = messagesContainerRef.current;
    const msgCount = displayedMessages.length;
    const streamLen = activeStream?.content.length ?? 0;
    const prev = prevScrollMetaRef.current;

    if (el && msgCount > 0 && restoredDialogRef.current !== dialogKey) {
      restoredDialogRef.current = dialogKey;
      const savedTop =
        useHubStore.getState().scrollPositionsByDialogId[dialogKey];
      el.scrollTop = savedTop !== undefined ? savedTop : el.scrollHeight;
      prevScrollMetaRef.current = { dialogKey, count: msgCount, streamLen };
      return;
    }

    if (el && prev && prev.dialogKey === dialogKey) {
      const addedMessage = msgCount > prev.count;
      const streamedMore = streamLen > prev.streamLen;
      const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 180;
      if (addedMessage || (streamedMore && nearBottom)) {
        messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
      }
    }

    prevScrollMetaRef.current = { dialogKey, count: msgCount, streamLen };
  }, [activeStream?.content.length, dialogKey, displayedMessages.length]);

  return (
    <div
      onDragEnter={handleDragEnter}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
      className="relative flex min-h-0 flex-1 flex-col gap-4"
    >
      <div className="glass-window lg-glass relative flex min-h-0 flex-1 flex-col rounded-[26px]">
        {headerSlot}

        {/* Translucent Liquid Glass Drag & Drop File Overlay */}
        {isDragOverFiles && (
          <div className="pointer-events-none absolute inset-3 z-50 flex flex-col items-center justify-center rounded-[22px] border-2 border-dashed border-[#9E522A]/70 bg-[rgba(248,242,235,0.88)] p-6 text-center shadow-lg backdrop-blur-md">
            <div className="inline-flex h-12 w-12 items-center justify-center rounded-2xl border border-[#9E522A]/35 bg-[rgba(158,82,42,0.16)] text-[#7C3B1A]">
              <Upload className="h-6 w-6" />
            </div>
            <div className="mt-3 text-sm font-semibold text-hub-text">
              Отпустите файлы, чтобы прикрепить к запросу
            </div>
            <p className="mt-1 text-xs text-hub-textSecondary">
              Файлы проекта прикрепятся через @file, локальные файлы — как текстовый контекст
            </p>
          </div>
        )}

        <div
          ref={splitContainerRef}
          className="flex min-h-0 flex-1 overflow-hidden rounded-b-[26px]"
        >
          {/* Left Pane: Dialog Stream + Empty State */}
          <div
            className={`min-h-0 min-w-0 flex-col overflow-hidden ${
              isWorkbenchOpen && mobileSplitTab === "workbench"
                ? "hidden lg:flex lg:flex-1"
                : "flex flex-1"
            }`}
          >
            {/* Compact Mobile Split Bar (< lg) */}
            {isWorkbenchActive && (
              <div className="flex shrink-0 items-center justify-between gap-2 border-b border-[#604430]/20 px-4 py-2 lg:hidden">
                <div
                  role="tablist"
                  aria-label="Переключение панели"
                  className="glass-segmented inline-flex items-center gap-0.5 rounded-xl p-0.5"
                >
                  <button
                    type="button"
                    role="tab"
                    aria-selected={mobileSplitTab === "chat"}
                    onClick={() => setMobileSplitTab("chat")}
                    className={`rounded-[9px] px-2.5 py-1 text-[11px] font-medium ${
                      mobileSplitTab === "chat"
                        ? "glass-segmented-tab-active text-hub-text"
                        : "text-hub-textSecondary"
                    }`}
                  >
                    Диалог
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={mobileSplitTab === "workbench"}
                    onClick={() => {
                      setWorkbenchCollapsed(dialogKey, false);
                      setMobileSplitTab("workbench");
                    }}
                    className={`rounded-[9px] px-2.5 py-1 text-[11px] font-medium ${
                      mobileSplitTab === "workbench"
                        ? "glass-segmented-tab-active text-hub-text"
                        : "text-hub-textSecondary"
                    }`}
                  >
                    Верстак
                  </button>
                </div>
              </div>
            )}

            {/* Stage 6B: Web-Chat Bridge CAPTCHA / Login Interception Glass Banner */}
            {webBridgeChallenge && (
              <div className="mx-auto mt-3 w-full max-w-4xl px-5">
                <div className="glass-inner-card lg-glass flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-amber-700/35 px-4 py-3 text-xs text-hub-text shadow-sm backdrop-blur-md">
                  <div className="flex min-w-0 flex-1 items-start gap-2.5">
                    <span className="mt-0.5 inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-xl border border-amber-700/35 bg-amber-500/16 text-amber-900">
                      <AlertTriangle className="h-4 w-4" />
                    </span>
                    <div className="min-w-0 space-y-0.5">
                      <div className="flex flex-wrap items-center gap-2 font-semibold text-hub-text">
                        <span>
                          Сайт {webBridgeChallenge.display_name} запросил{" "}
                          {webBridgeChallenge.challenge_type === "CAPTCHA_REQUIRED"
                            ? "проверку"
                            : "вход"}
                        </span>
                        <span className="rounded-full border border-amber-700/30 bg-amber-50/85 px-2 py-0.5 font-mono text-[10px] font-semibold text-amber-900">
                          {webBridgeChallenge.challenge_type} ·{" "}
                          {webBridgeChallenge.transport === "web_extension"
                            ? "Web: Extension"
                            : "Web: Playwright"}
                        </span>
                      </div>
                      <p className="text-[11px] text-hub-textSecondary">
                        {webBridgeChallenge.detail ||
                          "Адаптер временно переведён в cooldown. Завершите проверку/авторизацию в браузере или переключитесь на другой канал."}
                      </p>
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      disabled={challengeActionBusy}
                      onClick={() => {
                        const targetAdapterId = webBridgeChallenge.adapter_id;
                        const fallbackUrl = webBridgeChallenge.target_url;
                        setChallengeActionBusy(true);
                        void (async () => {
                          try {
                            const res = apiClient
                              ? await apiClient.openWebAdapterTab(targetAdapterId)
                              : null;
                            if (!res?.dispatched_to_extension && fallbackUrl) {
                              window.open(
                                res?.target_url || fallbackUrl,
                                "_blank",
                                "noopener,noreferrer",
                              );
                            }
                            setWebBridgeChallenge(null);
                            onDismissErrors();
                          } finally {
                            setChallengeActionBusy(false);
                          }
                        })();
                      }}
                      className="btn-amber-glass tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs disabled:opacity-50"
                    >
                      <ExternalLink className="h-3.5 w-3.5" />
                      <span>Открыть вкладку и продолжить</span>
                    </button>

                    <button
                      type="button"
                      disabled={isSending || isStreaming}
                      onClick={() => {
                        let promptToRetry: string | null = null;
                        for (let i = displayedMessages.length - 1; i >= 0; i -= 1) {
                          const m = displayedMessages[i];
                          if (m.role === "user" && m.content.trim()) {
                            const nextAssistant = displayedMessages[i + 1];
                            if (
                              !nextAssistant ||
                              nextAssistant.content.startsWith("[Ошибка") ||
                              !nextAssistant.content.trim()
                            ) {
                              promptToRetry = m.content.trim();
                            }
                            break;
                          }
                        }
                        setAutoRoute();
                        setWebBridgeChallenge(null);
                        onDismissErrors();
                        if (promptToRetry) {
                          window.setTimeout(() => {
                            onSendMessage({
                              prompt: promptToRetry!,
                              mentioned_skills: [],
                              mentioned_obsidian_notes: [],
                              mentioned_files: [],
                              project_id: activeProject?.id,
                            });
                          }, 20);
                        }
                      }}
                      className="topbar-glass-pill tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-medium text-hub-text disabled:opacity-50"
                    >
                      <RefreshCw className="h-3.5 w-3.5 text-[#8C4A28]" />
                      <span>Переключить на другой канал</span>
                    </button>

                    <button
                      type="button"
                      onClick={() => setWebBridgeChallenge(null)}
                      aria-label="Скрыть уведомление веб-моста"
                      className="rounded-full p-1 text-hub-textMuted hover:bg-black/5 hover:text-hub-text"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              </div>
            )}

            {/* Error Banner */}
            {(sendError || lastSystemError) && (
              <div className="mx-auto mt-3 w-full max-w-4xl px-5">
                <div className="flex items-start justify-between gap-3 rounded-2xl border border-hub-err/30 bg-hub-errBg/95 px-4 py-2.5 text-xs text-hub-err shadow-sm backdrop-blur-md">
                  <div className="flex items-start gap-2">
                    <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                    <div className="space-y-0.5">
                      {sendError && <div className="font-medium">{sendError}</div>}
                      {lastSystemError && (
                        <div>
                          <span className="font-mono">
                            [{lastSystemError.error_code}]
                          </span>{" "}
                          {lastSystemError.message}
                        </div>
                      )}
                    </div>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    <button
                      type="button"
                      onClick={onOpenSettings}
                      className="rounded-full border border-hub-err/35 px-2.5 py-0.5 text-[11px] font-medium hover:bg-hub-err/10"
                    >
                      Настройки
                    </button>
                    <button
                      type="button"
                      onClick={onDismissErrors}
                      aria-label="Скрыть ошибку"
                      className="rounded-full p-1 hover:bg-hub-err/10"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              </div>
            )}

            {/* Scrollable Workspace / Messages Area */}
            <div
              ref={messagesContainerRef}
              onScroll={handleMessagesScroll}
              className="flex-1 overflow-y-auto px-5 py-5"
            >
              {isEmpty ? (
                <div className="mx-auto flex h-full w-full max-w-4xl flex-col justify-center py-4">
                  <div className="mb-6 flex flex-col items-center text-center">
                    <h1 className="text-2xl font-semibold tracking-tight text-hub-text sm:text-3xl">
                      {greeting}
                    </h1>
                    <p
                      className={`tagline-fade-blur mt-2 text-sm text-hub-textSecondary ${
                        taglineFading
                          ? "translate-y-1 opacity-0 blur-[5px]"
                          : "translate-y-0 opacity-100 blur-0"
                      }`}
                    >
                      {DYNAMIC_TAGLINES[effectiveTaglineIndex]}
                    </p>
                  </div>

                  <div
                    className={
                      isWorkbenchOpen
                        ? "grid w-full grid-cols-1 gap-3 xl:grid-cols-2"
                        : "grid w-full grid-cols-1 gap-4 md:grid-cols-3"
                    }
                  >
                {STARTER_PROMPTS.map((card) => (
                  <button
                    key={card.title}
                    type="button"
                    disabled={isSending || isStreaming}
                    onClick={() =>
                      onSelectMockAndSend(buildPayload(card.prompt))
                    }
                    className="glass-inner-card lg-glass tactile-card group flex flex-col justify-between rounded-[20px] p-5 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/35 disabled:opacity-50"
                  >
                    <div>
                      <div className="flex items-center justify-between gap-2">
                        <div className="inline-flex h-8 w-8 items-center justify-center rounded-xl border border-[#B56840]/30 bg-[rgba(181,104,64,0.14)] text-[#8C4A28]">
                          {card.icon === "layers" ? (
                            <Layers className="h-4 w-4" />
                          ) : card.icon === "shield" ? (
                            <ShieldCheck className="h-4 w-4" />
                          ) : (
                            <BookOpen className="h-4 w-4" />
                          )}
                        </div>
                        <span className="rounded-full border border-[#B56840]/30 bg-[rgba(181,104,64,0.14)] px-2.5 py-0.5 text-[11px] font-medium text-[#8C4A28]">
                          {card.tag}
                        </span>
                      </div>
                      <div className="mt-3.5 text-sm font-semibold text-hub-text">
                        {card.title}
                      </div>
                      <p className="mt-1.5 text-xs leading-relaxed text-hub-textSecondary">
                        {card.description}
                      </p>
                    </div>

                    <div className="tactile-child mt-5 inline-flex w-fit items-center gap-1.5 rounded-full border border-[#B56840]/30 bg-[rgba(181,104,64,0.14)] px-3 py-1 text-xs font-semibold text-[#8C4A28] group-hover:bg-[rgba(181,104,64,0.22)] group-hover:shadow-sm">
                      <span>Запустить демо</span>
                      <ArrowUpRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5" />
                    </div>
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="mx-auto max-w-4xl space-y-5 pb-2">
            {displayedMessages.map((msg) => {
              const isUser = msg.role === "user";
              const isThisStreaming =
                isStreaming && streamingMessageId === msg.id;

              if (!isUser && isThisStreaming && !msg.content.trim()) {
                return null;
              }

              const userAttachments = msg.attachments ?? [];
              const userSkills = msg.skills_used ?? [];
              const userObsidian = msg.obsidian_refs ?? [];

              return (
                <div
                  key={msg.id}
                  className={`chat-msg-enter flex flex-col ${isUser ? "items-end" : "items-start"}`}
                >
                  <div
                    className={`rounded-[20px] text-sm leading-relaxed text-hub-text ${
                      isUser
                        ? "max-w-[82%] border border-[var(--glass-border)] px-4 py-3 shadow-sm backdrop-blur-md"
                        : "w-full border border-hub-border/75 px-5 py-4 shadow-sm"
                    }`}
                    style={{
                      background: isUser
                        ? "var(--user-bubble-bg)"
                        : "var(--message-card-bg)",
                    }}
                  >
                    {isUser &&
                      (userSkills.length > 0 ||
                        userObsidian.length > 0 ||
                        userAttachments.length > 0) && (
                        <div className="mb-2 flex flex-wrap gap-1.5 border-b border-hub-border/60 pb-2">
                          {userSkills.map((s) => (
                            <span
                              key={`us-${s}`}
                              className="glass-chip inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium"
                            >
                              <Sparkles className="h-3 w-3 text-hub-accentText" />
                              @skill:{s}
                            </span>
                          ))}
                          {userObsidian.map((o, i) => (
                            <span
                              key={`uo-${o.rel_path}-${i}`}
                              className="glass-chip inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium"
                            >
                              <BookOpen className="h-3 w-3 text-hub-warn" />
                              {o.citation || o.rel_path}
                            </span>
                          ))}
                          {userAttachments.map((f) => (
                            <span
                              key={`uf-${f}`}
                              className="glass-chip inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium"
                            >
                              <FileCode className="h-3 w-3 text-hub-ok" />
                              @file:{f}
                            </span>
                          ))}
                        </div>
                      )}

                    {isUser ? (
                      <div className="whitespace-pre-wrap">{msg.content}</div>
                    ) : (
                      <div>
                        {(msg.receipt?.obsidian_chunks_count ||
                          (msg.receipt?.obsidian_refs?.length ?? 0) > 0 ||
                          (msg.obsidian_refs?.length ?? 0) > 0) && (
                          <ObsidianContextAccordionPill
                            refs={
                              (msg.receipt?.obsidian_refs?.length ?? 0) > 0
                                ? msg.receipt!.obsidian_refs!
                                : msg.obsidian_refs ?? []
                            }
                            chunksCount={msg.receipt?.obsidian_chunks_count ?? 0}
                            onOpenNote={
                              onNavigateToMemory
                                ? (relPath) =>
                                    onNavigateToMemory("obsidian", relPath)
                                : undefined
                            }
                          />
                        )}
                        <MarkdownRenderer
                          content={msg.content || (isThisStreaming ? "▌" : "")}
                        />
                        {isThisStreaming && msg.content && (
                          <span className="mt-1 inline-block h-4 w-1.5 animate-pulse rounded-full bg-hub-accentText align-middle" />
                        )}
                        {!isThisStreaming && msg.content.trim().length > 0 && (
                          <div className="mt-3 flex flex-wrap items-center justify-end gap-1.5 border-t border-hub-border/45 pt-2">
                            <button
                              type="button"
                              onClick={() => {
                                void navigator.clipboard
                                  .writeText(msg.content)
                                  .then(() => {
                                    setCopiedMsgId(msg.id);
                                    window.setTimeout(
                                      () =>
                                        setCopiedMsgId((curr) =>
                                          curr === msg.id ? null : curr,
                                        ),
                                      1600,
                                    );
                                  });
                              }}
                              className="topbar-glass-pill tactile-btn inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-medium text-hub-textSecondary hover:text-hub-text"
                            >
                              {copiedMsgId === msg.id ? (
                                <>
                                  <Check className="h-3 w-3 text-hub-ok" />
                                  <span className="text-hub-ok">Скопировано</span>
                                </>
                              ) : (
                                <>
                                  <Copy className="h-3 w-3 text-[#7C3B1A]" />
                                  <span>Копировать</span>
                                </>
                              )}
                            </button>
                            <button
                              type="button"
                              onClick={() => setSaveObsidianContent(msg.content)}
                              title="Сохранить ответ в Obsidian Vault"
                              className="topbar-glass-pill tactile-btn inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-medium text-[#7C3B1A] hover:border-[#9E522A]/45 hover:bg-[rgba(158,82,42,0.12)]"
                            >
                              <BookPlus className="h-3.5 w-3.5 text-[#9E522A]" />
                              <span>В Obsidian</span>
                            </button>
                          </div>
                        )}
                      </div>
                    )}
                  </div>

                  {!isUser && msg.receipt && (
                    <div className="w-full">
                      <RoutingReceiptCard
                        receipt={msg.receipt}
                        usage={msg.usage}
                        isStreaming={isThisStreaming}
                        onEscalate={onEscalate}
                        onOpenObsidianRef={
                          onNavigateToMemory
                            ? (refItem) =>
                                onNavigateToMemory("obsidian", refItem.rel_path)
                            : undefined
                        }
                        onOpenSkill={
                          onNavigateToMemory
                            ? (skillName) =>
                                onNavigateToMemory("skills", skillName)
                            : undefined
                        }
                        onOpenProjectFile={
                          onNavigateToMemory
                            ? (relPath) =>
                                onNavigateToMemory("projects", relPath)
                            : undefined
                        }
                      />
                    </div>
                  )}
                </div>
              );
            })}

            {spherePhase !== "hidden" && (
              <div
                className={`overflow-hidden transition-all duration-300 ease-out ${
                  spherePhase === "closing"
                    ? "max-h-0 scale-95 opacity-0"
                    : "max-h-48 scale-100 opacity-100"
                }`}
              >
                <div className="glass-inner-card mx-auto flex w-full max-w-sm flex-col items-center rounded-[22px] px-4 py-3 text-center">
                  <ThinkingSphere
                    state={
                      spherePhase === "ready" || spherePhase === "closing"
                        ? "ready"
                        : "thinking"
                    }
                    readyText="Готово."
                    color="#3B2418"
                    particleCount={1200}
                    className="h-28 w-full"
                  />
                  <span className="mt-1 text-[11px] font-medium tracking-tight text-hub-textSecondary">
                    {spherePhase === "ready" || spherePhase === "closing"
                      ? "Ответ сформирован"
                      : "Маршрутизация и подготовка ответа…"}
                  </span>
                </div>
              </div>
            )}
          </div>
        )}
        {isEmpty && spherePhase !== "hidden" && (
          <div
            className={`mx-auto mt-4 max-w-sm overflow-hidden transition-all duration-300 ease-out ${
              spherePhase === "closing"
                ? "max-h-0 scale-95 opacity-0"
                : "max-h-48 scale-100 opacity-100"
            }`}
          >
            <div className="glass-inner-card flex flex-col items-center rounded-[22px] px-4 py-3 text-center">
              <ThinkingSphere
                state={
                  spherePhase === "ready" || spherePhase === "closing"
                    ? "ready"
                    : "thinking"
                }
                readyText="Готово."
                color="#3B2418"
                particleCount={1200}
                className="h-28 w-full"
              />
              <span className="mt-1 text-[11px] font-medium tracking-tight text-hub-textSecondary">
                Маршрутизация и подготовка ответа…
              </span>
            </div>
          </div>
        )}
            </div>
          </div>

          {/* 1px Draggable Split Divider (>= lg) */}
          {isWorkbenchOpen && (
            <div
              role="separator"
              aria-orientation="vertical"
              aria-label="Изменить ширину верстака"
              onPointerDown={handleDividerPointerDown}
              onDoubleClick={() =>
                setWorkbenchWidthPct(DEFAULT_WORKBENCH_WIDTH_PCT)
              }
              title="Потяните для изменения ширины (двойной клик — сброс)"
              className="relative hidden w-px shrink-0 cursor-col-resize select-none bg-[#604430]/25 transition-colors hover:bg-[#9E522A] lg:block"
            >
              <div className="absolute inset-y-0 -left-1.5 -right-1.5 z-10" />
            </div>
          )}

          {/* Right Pane: Adaptive Workbench (slides out smoothly) */}
          {isWorkbenchActive && (
            <div
              aria-hidden={!isWorkbenchOpen}
              style={
                {
                  "--wb-width": isWorkbenchOpen
                    ? `${workbenchWidthPct}%`
                    : "0px",
                } as CSSProperties
              }
              className={`min-h-0 flex-col overflow-hidden rounded-br-[26px] ${
                isDraggingDivider
                  ? ""
                  : "transition-[width,opacity] duration-[640ms] [transition-timing-function:cubic-bezier(0.16,1,0.3,1)]"
              } ${
                isWorkbenchOpen
                  ? mobileSplitTab === "workbench"
                    ? "workbench-reveal flex w-full flex-1 opacity-100 lg:w-[var(--wb-width)] lg:flex-none lg:shrink-0"
                    : "workbench-reveal hidden opacity-100 lg:flex lg:w-[var(--wb-width)] lg:shrink-0"
                  : "pointer-events-none hidden opacity-0 lg:flex lg:w-0 lg:shrink-0"
              }`}
            >
              {isWorkbenchOpen && (
                <ChatWorkbench
                  isOpen={isWorkbenchOpen}
                  mode={workspaceMode}
                  apiClient={apiClient}
                  projects={projects}
                  activeProject={activeProject}
                  onSelectProject={onSelectProject}
                  isActivatingProject={isActivatingProject}
                  orchestratorRuns={orchestratorRuns}
                  conversationId={conversationId}
                  mediaType={mediaType}
                  mediaAspectRatio={mediaAspectRatio}
                  mediaStyle={mediaStyle}
                  audioModeLabel={audioModeLabel}
                  audioLanguage={audioLanguage}
                  audioTempoOrDuration={audioTempoOrDuration}
                  mockEnabled={mockEnabled}
                  onInsertTranscriptToChat={handleInsertTranscriptToChat}
                  onAttachFileChip={handleAttachFileFromWorkbench}
                  onNavigateToMemory={onNavigateToMemory}
                  onNavigateToOrchestrator={onNavigateToOrchestrator}
                  onCollapse={() => {
                    setWorkbenchCollapsed(dialogKey, true);
                    setMobileSplitTab("chat");
                  }}
                  onCloseToChat={() => {
                    setWorkspaceMode(dialogKey, "chat");
                    setMobileSplitTab("chat");
                  }}
                />
              )}
            </div>
          )}
        </div>
      </div>

      {/* External Floating Composer Dock directly over ambient canvas */}
      <div className="shrink-0 px-2 pb-1">
        <div className="relative mx-auto w-full max-w-2xl">
          {/* @-skills Autocomplete Glass Popover */}
          {activeMention && suggestions.length > 0 && (
            <div className="glass-model-popover absolute bottom-full left-0 z-30 mb-3 w-full max-w-xl overflow-hidden rounded-2xl text-hub-text">
              <div className="flex items-center justify-between border-b border-[#604430]/20 px-3.5 py-2 text-[11px] text-hub-textMuted">
                <span>
                  {activeMention.mode === "file" ? "Файлы проекта" : "Скиллы"}:{" "}
                  <code className="font-mono font-medium text-hub-text">
                    {activeMention.raw}
                  </code>
                </span>
                <span>↑/↓ · Enter/Tab — выбрать · Esc</span>
              </div>
              <div className="max-h-64 overflow-y-auto p-1.5">
                {suggestions.map((item, idx) => {
                  const selected = idx === safeSelectedIndex;
                  return (
                    <button
                      key={item.key}
                      type="button"
                      onMouseEnter={() => setSelectedIndex(idx)}
                      onMouseDown={(e) => {
                        e.preventDefault();
                        applySuggestion(item);
                      }}
                      className={`flex w-full items-start gap-2.5 rounded-xl px-3 py-2 text-left text-xs transition ${
                        selected
                          ? "bg-[rgba(158,82,42,0.14)] text-hub-text ring-1 ring-[#9E522A]/40"
                          : "text-hub-textSecondary hover:bg-white/75 hover:text-hub-text"
                      }`}
                    >
                      <span className="mt-0.5 shrink-0">
                        {item.type === "megaprompt" ||
                        item.chip.kind === "skill" ? (
                          <Sparkles className="h-3.5 w-3.5 text-hub-accentText" />
                        ) : (
                          <FileCode className="h-3.5 w-3.5 text-hub-ok" />
                        )}
                      </span>
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <span className="truncate font-medium text-hub-text">
                            {item.type === "megaprompt"
                              ? item.label
                              : item.chip.label}
                          </span>
                          {(item.type === "megaprompt"
                            ? item.sublabel
                            : item.chip.sublabel) && (
                            <span className="rounded-full bg-white/75 px-2 py-0.5 text-[10px] text-hub-textMuted">
                              {item.type === "megaprompt"
                                ? item.sublabel
                                : item.chip.sublabel}
                            </span>
                          )}
                        </div>
                        <div className="truncate text-[11px] text-hub-textMuted">
                          {item.description}
                        </div>
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          {/* Step-by-Step Megaprompt Preparation & Editable Glass Card */}
          {megapromptError && (
            <div className="mb-2.5 flex items-center justify-between gap-2 rounded-2xl border border-hub-err/30 bg-hub-errBg/95 px-3.5 py-2 text-xs text-hub-err backdrop-blur-md">
              <span>Мегапромпт: {megapromptError}</span>
              <button
                type="button"
                onClick={() => setMegapromptError(null)}
                aria-label="Скрыть ошибку мегапромпта"
                className="rounded-full p-0.5 hover:bg-hub-err/10"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}

          {megapromptStep !== "idle" && (
            <div className="glass-island mb-2.5 flex items-center justify-between gap-3 rounded-2xl px-3.5 py-2.5 text-xs text-hub-text">
              <div className="flex items-center gap-2">
                <Loader2 className="h-3.5 w-3.5 animate-spin text-[#8C4A28]" />
                <span className="font-medium">
                  {megapromptStep === "deconstructing"
                    ? "Шаг 1/2 · Деконструктор анализирует требования и контекст…"
                    : "Шаг 2/2 · Промпт-архитектор собирает мегапромпт…"}
                </span>
              </div>
              <span className="font-mono text-[10px] text-hub-textMuted">
                Eco → Balanced/Flagship
              </span>
            </div>
          )}

          {megapromptDraft && (
            <div className="glass-island mb-2.5 space-y-2.5 rounded-2xl px-4 py-3 text-xs text-hub-text">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="inline-flex items-center gap-1.5 font-semibold text-hub-text">
                    <Sparkles className="h-3.5 w-3.5 text-[#8C4A28]" />
                    <span>Мегапромпт готов к проверке</span>
                  </span>
                  <span className="rounded-full border border-[#B8A898]/40 bg-white/65 px-2 py-0.5 font-mono text-[10px] text-hub-textSecondary">
                    {megapromptDraft.deconstructor_model_id} →{" "}
                    {megapromptDraft.architect_model_id}
                  </span>
                  {megapromptDraft.obsidian_refs.length > 0 && (
                    <span className="rounded-full border border-[#B56840]/30 bg-[rgba(181,104,64,0.1)] px-2 py-0.5 text-[10px] text-[#8C4A28]">
                      Obsidian: {megapromptDraft.obsidian_refs.length}
                    </span>
                  )}
                </div>

                <button
                  type="button"
                  onClick={() => {
                    setMegapromptDraft(null);
                    setMegapromptEditedText("");
                  }}
                  aria-label="Закрыть черновик мегапромпта"
                  className="rounded-full p-1 text-hub-textMuted transition hover:bg-white/65 hover:text-hub-text"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>

              <div className="rounded-xl border border-[#B8A898]/30 bg-white/55 px-3 py-2 text-[11px] text-hub-textSecondary">
                <span className="font-semibold text-hub-text">Цель: </span>
                {megapromptDraft.deconstruction.goal}
              </div>

              <textarea
                rows={7}
                value={megapromptEditedText}
                onChange={(e) => setMegapromptEditedText(e.target.value)}
                aria-label="Редактируемый мегапромпт"
                className="glass-input max-h-60 min-h-[120px] w-full resize-y rounded-xl p-3 font-mono text-[11px] leading-relaxed text-hub-text"
              />

              <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5">
                <GlassCheckbox
                  checked={megapromptAutoSend}
                  onChange={setMegapromptAutoSend}
                  label="Авто-отправка без паузы"
                />

                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={isSending || isStreaming}
                    onClick={() => sendResolvedPrompt(input.trim())}
                    className="topbar-glass-pill tactile-btn inline-flex items-center gap-1 rounded-full px-3 py-1 text-[11px] font-medium text-hub-textSecondary hover:text-hub-text disabled:opacity-45"
                  >
                    <span>Отправить исходный</span>
                  </button>
                  <button
                    type="button"
                    disabled={
                      !megapromptEditedText.trim() || isSending || isStreaming
                    }
                    onClick={() =>
                      sendResolvedPrompt(megapromptEditedText.trim())
                    }
                    className="btn-amber-glass tactile-btn inline-flex items-center gap-1.5 rounded-full px-3.5 py-1 text-[11px] font-semibold disabled:opacity-45"
                  >
                    <Send className="h-3 w-3" />
                    <span>Отправить исполнителю</span>
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* Compact Triage Preview Pill */}
          {triagePreviewError && (
            <div className="mb-2.5 flex items-center justify-between gap-2 rounded-2xl border border-hub-err/30 bg-hub-errBg/95 px-3.5 py-2 text-xs text-hub-err backdrop-blur-md">
              <span>Предпросмотр маршрута: {triagePreviewError}</span>
              <button
                type="button"
                onClick={() => setTriagePreviewError(null)}
                aria-label="Скрыть ошибку предпросмотра"
                className="rounded-full p-0.5 hover:bg-hub-err/10"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}

          {triagePreview && (
            <div className="glass-island mb-2.5 rounded-2xl px-3.5 py-2.5 text-xs text-hub-text">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="inline-flex items-center gap-1.5 font-medium text-hub-text">
                    <Compass className="h-3.5 w-3.5 text-hub-accentText" />
                    <span>
                      {BLOCK_HUMAN_LABELS[triagePreview.triage.block_id] ??
                        `Блок ${triagePreview.triage.block_id}`}
                    </span>
                  </span>
                  <span className="rounded-full border border-[rgba(120,96,76,0.14)] bg-white/70 px-2.5 py-0.5 font-mono text-[11px] text-hub-text">
                    {triagePreview.receipt_preview.model_id}
                  </span>
                  {triagePreview.escalation_recommended && (
                    <span className="rounded-full border border-[#B56840]/30 bg-[rgba(181,104,64,0.14)] px-2.5 py-0.5 text-[11px] font-medium text-[#8C4A28]">
                      Совет: доступна более сильная модель
                    </span>
                  )}
                </div>

                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => setTriageDetailsOpen((prev) => !prev)}
                    aria-expanded={triageDetailsOpen}
                    className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium text-hub-textSecondary transition hover:bg-white/65 hover:text-hub-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/35"
                  >
                    <span>Детали</span>
                    {triageDetailsOpen ? (
                      <ChevronUp className="h-3 w-3" />
                    ) : (
                      <ChevronDown className="h-3 w-3" />
                    )}
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setTriagePreview(null);
                      setTriageDetailsOpen(false);
                    }}
                    aria-label="Закрыть предпросмотр маршрута"
                    className="rounded-full p-1 text-hub-textMuted transition hover:bg-white/65 hover:text-hub-text"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>

              {triagePreview.suggested_skills.length > 0 && (
                <div className="mt-2 flex flex-wrap items-center gap-1.5">
                  <span className="text-[11px] text-hub-textMuted">
                    Скиллы:
                  </span>
                  {triagePreview.suggested_skills.map((skillName) => (
                    <button
                      key={`preview-skill-${skillName}`}
                      type="button"
                      onClick={() =>
                        addChip({
                          kind: "skill",
                          id: skillName,
                          label: skillName,
                          sublabel: "triage",
                        })
                      }
                      className="glass-chip inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px]"
                    >
                      <Sparkles className="h-3 w-3 text-hub-accentText" />
                      <span>@skill:{skillName}</span>
                    </button>
                  ))}
                </div>
              )}

              {triageDetailsOpen && (
                <div className="mt-2 space-y-1 border-t border-[rgba(120,96,76,0.12)] pt-2 text-[11px] text-hub-textSecondary">
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                    <span>
                      Блок {triagePreview.triage.block_id} · Категория #
                      {triagePreview.triage.category_id} (
                      <span className="font-mono">
                        {triagePreview.triage.category_slug}
                      </span>
                      )
                    </span>
                    <span className="tabular-nums">
                      Сложность: {triagePreview.triage.complexity}/5
                    </span>
                    <span>
                      Источник:{" "}
                      <span className="font-mono">
                        {triagePreview.triage_source}
                      </span>{" "}
                      ({triagePreview.triage_latency_ms} мс)
                    </span>
                  </div>
                  <div className="text-hub-textMuted">
                    {triagePreview.triage.reasoning_brief}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Media Studio Parameter Bar */}
          {workspaceMode === "media" && (
            <div className="glass-island mb-2 flex flex-wrap items-center justify-center gap-2 rounded-2xl px-3 py-1.5 text-xs">
              <span className="inline-flex items-center gap-1 text-[11px] font-medium text-[#7C3B1A]">
                <ImageIcon className="h-3.5 w-3.5" />
                <span>Параметры:</span>
              </span>
              <GlassSelect
                ariaLabel="Тип медиа-генерации"
                value={mediaType}
                onChange={setMediaType}
                options={MEDIA_TYPE_OPTIONS}
                size="xs"
              />
              <GlassSelect
                ariaLabel="Соотношение сторон"
                value={mediaAspectRatio}
                onChange={setMediaAspectRatio}
                options={MEDIA_RATIO_OPTIONS}
                size="xs"
              />
              <GlassSelect
                ariaLabel="Стиль визуализации"
                value={mediaStyle}
                onChange={setMediaStyle}
                options={MEDIA_STYLE_OPTIONS}
                size="xs"
              />
            </div>
          )}

          {/* Audio Studio Parameter Bar */}
          {workspaceMode === "audio" && (
            <div className="glass-island mb-2 flex flex-wrap items-center justify-center gap-2 rounded-2xl px-3 py-1.5 text-xs">
              <span className="inline-flex items-center gap-1 text-[11px] font-medium text-[#7C3B1A]">
                <AudioLines className="h-3.5 w-3.5" />
                <span>Аудио:</span>
              </span>
              <GlassSelect
                ariaLabel="Режим аудио-студии"
                value={audioModeLabel}
                onChange={setAudioModeLabel}
                options={AUDIO_MODE_OPTIONS}
                size="xs"
              />
              <GlassSelect
                ariaLabel="Язык озвучки"
                value={audioLanguage}
                onChange={setAudioLanguage}
                options={AUDIO_LANG_OPTIONS}
                size="xs"
              />
              <GlassSelect
                ariaLabel="Темп или длительность"
                value={audioTempoOrDuration}
                onChange={setAudioTempoOrDuration}
                options={AUDIO_TEMPO_OPTIONS}
                size="xs"
              />
            </div>
          )}

          {/* Dropped Audio/Video 1-click Transcription Bar */}
          {pendingDroppedMedia && (
            <div className="glass-island mb-2 flex flex-wrap items-center justify-between gap-2 rounded-2xl px-3.5 py-2 text-xs text-hub-text">
              <div className="flex min-w-0 items-center gap-2">
                <span className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-xl bg-[rgba(181,104,64,0.16)] text-[#8C4A28]">
                  <FileAudio className="h-4 w-4" />
                </span>
                <div className="min-w-0">
                  <div className="truncate font-semibold">
                    {pendingDroppedMedia.file.name}
                  </div>
                  <div className="text-[11px] text-hub-textMuted">
                    {formatDroppedSize(pendingDroppedMedia.file.size)}
                    {pendingDroppedMedia.error
                      ? ` · Ошибка: ${pendingDroppedMedia.error}`
                      : " · Готово к расшифровке"}
                  </div>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-1.5">
                <button
                  type="button"
                  disabled={pendingDroppedMedia.isTranscribing}
                  onClick={() =>
                    setPendingDroppedMedia((prev) =>
                      prev
                        ? {
                            ...prev,
                            engine:
                              prev.engine === "cloud_free"
                                ? "local_cpu"
                                : prev.engine === "local_cpu" && mockEnabled
                                  ? "mock"
                                  : "cloud_free",
                          }
                        : null,
                    )
                  }
                  title="Переключить движок распознавания"
                  className="glass-chip rounded-full px-2.5 py-1 text-[11px] font-medium"
                >
                  {pendingDroppedMedia.engine === "cloud_free"
                    ? "Облачный Whisper / Gemini"
                    : pendingDroppedMedia.engine === "local_cpu"
                      ? "Офлайн CPU"
                      : "Mock"}
                </button>

                <button
                  type="button"
                  disabled={!apiClient || pendingDroppedMedia.isTranscribing}
                  onClick={() => void handleTranscribeDroppedMedia()}
                  className="btn-amber-glass tactile-btn inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-[11px] font-semibold disabled:opacity-50"
                >
                  {pendingDroppedMedia.isTranscribing ? (
                    <Loader2 className="h-3 w-3 animate-spin" />
                  ) : (
                    <AudioLines className="h-3 w-3" />
                  )}
                  <span>
                    {pendingDroppedMedia.isTranscribing
                      ? "Расшифровка..."
                      : "Расшифровать в текст"}
                  </span>
                </button>

                <button
                  type="button"
                  onClick={() => setPendingDroppedMedia(null)}
                  aria-label="Скрыть панель расшифровки"
                  className="tactile-btn inline-flex h-7 w-7 items-center justify-center rounded-full border border-[#B8A898]/40 bg-white/70 text-hub-textSecondary hover:text-hub-text"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          )}

          {/* Two-row Antigravity-style Espresso Smoked Composer Capsule */}
          <div
            ref={composerDockRef}
            className="glass-smoked lg-glass relative z-20 mx-auto flex w-full max-w-2xl flex-col gap-1.5 rounded-[24px] px-3.5 pb-2 pt-2.5"
          >
            {/* Attached files / skills / @megaprompt pills (shown strictly when active) */}
            {(attachedChips.length > 0 || megapromptEnabled) && (
              <div className="flex flex-wrap items-center gap-1.5 border-b border-[#C4764E]/25 pb-2">
                {megapromptEnabled && (
                  <span className="inline-flex items-center gap-1 rounded-full border border-[#E5A379]/65 bg-[rgba(196,118,78,0.28)] px-2.5 py-0.5 text-[11px] font-medium text-[#FFFAF4]">
                    <Sparkles className="h-3 w-3 text-[#E5A379]" />
                    <span>@megaprompt (2-шаговый)</span>
                    <button
                      type="button"
                      onClick={() => setMegapromptEnabled(false)}
                      aria-label="Отменить режим мегапромпта"
                      className="rounded-full p-0.5 opacity-80 transition hover:bg-white/15 hover:opacity-100"
                    >
                      <X className="h-2.5 w-2.5" />
                    </button>
                  </span>
                )}
                {attachedChips.map((chip) => (
                  <span
                    key={`${chip.kind}:${chip.id}`}
                    className="inline-flex items-center gap-1 rounded-full border border-[#C4764E]/40 bg-white/[0.1] px-2.5 py-0.5 text-[11px] font-medium text-[#FFFAF4]"
                  >
                    {chip.kind === "skill" ? (
                      <Sparkles className="h-3 w-3 text-[#E2A076]" />
                    ) : chip.kind === "obsidian" ? (
                      <BookOpen className="h-3 w-3 text-[#E2A076]" />
                    ) : (
                      <FileCode className="h-3 w-3 text-[#E2A076]" />
                    )}
                    <span className="max-w-[180px] truncate">{chip.label}</span>
                    <button
                      type="button"
                      onClick={() => removeChip(chip.kind, chip.id)}
                      aria-label={`Удалить ${chip.label}`}
                      className="rounded-full p-0.5 opacity-75 transition hover:bg-white/15 hover:opacity-100"
                    >
                      <X className="h-2.5 w-2.5" />
                    </button>
                  </span>
                ))}
              </div>
            )}

            {/* Top Row: Request Input */}
            <textarea
              ref={textareaRef}
              rows={1}
              value={input}
              onChange={(e) => {
                setInput(e.target.value);
                setCursorPos(e.target.selectionStart ?? e.target.value.length);
                setDismissedAtPos(null);
              }}
              onClick={(e) => {
                setCursorPos(e.currentTarget.selectionStart ?? 0);
              }}
              onKeyUp={(e) => {
                setCursorPos(e.currentTarget.selectionStart ?? 0);
              }}
              onKeyDown={handleKeyDown}
              placeholder="Напишите запрос… (@ — скиллы, перетащите файл или Enter)"
              className="max-h-44 min-h-[34px] w-full resize-none bg-transparent px-1 py-0.5 text-sm leading-relaxed text-[#FFFAF4] placeholder:text-[#EFE4D8]/80 focus:outline-none"
            />

            {/* Bottom Row: Model Selector (left) & Triage Icon + Send CTA (right) */}
            <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5">
              <div className="flex items-center gap-1.5">
                <ModelSelector
                  providers={providers}
                  selectionMode={selectionMode}
                  selectedProviderId={selectedProviderId}
                  selectedModelId={selectedModelId}
                  costPreference={costPreference}
                  onSelectAuto={setAutoRoute}
                  onChangeCostPreference={setCostPreference}
                  onSelectModel={setExplicitTarget}
                  direction="up"
                  variant="dock"
                  anchorRef={composerDockRef}
                />
              </div>

              <div className="flex shrink-0 items-center gap-1.5">
                {onPreviewTriage && input.trim().length > 0 && !isStreaming && (
                  <button
                    type="button"
                    disabled={isPreviewLoading}
                    onClick={() => void handlePreviewTriage()}
                    title="Проверить маршрут до отправки"
                    aria-label="Проверить маршрут до отправки"
                    className="tactile-btn inline-flex h-8 w-8 items-center justify-center rounded-full border border-[#C4764E]/40 bg-white/[0.08] text-[#E6B08A] transition hover:border-[#E2A076]/70 hover:bg-white/[0.15] hover:text-[#FFFAF4] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#E5A379]/50 disabled:cursor-not-allowed disabled:opacity-45"
                  >
                    {isPreviewLoading ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Compass className="h-3.5 w-3.5" />
                    )}
                  </button>
                )}

                {isStreaming && streamingMessageId ? (
                  <button
                    type="button"
                    onClick={() => onStopGeneration(streamingMessageId)}
                    className="tactile-btn inline-flex shrink-0 items-center gap-1.5 rounded-full bg-hub-err px-4 py-1.5 text-xs font-semibold text-white hover:opacity-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-err/40"
                  >
                    <Square className="h-3 w-3 fill-current" />
                    <span>Стоп</span>
                  </button>
                ) : (
                  <button
                    type="button"
                    disabled={
                      !input.trim() ||
                      isSending ||
                      megapromptStep !== "idle"
                    }
                    onClick={handleSubmit}
                    className="btn-amber-glass tactile-btn inline-flex shrink-0 items-center gap-1.5 rounded-full px-4 py-1.5 text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/40 disabled:cursor-not-allowed disabled:opacity-45"
                  >
                    {isSending || megapromptStep !== "idle" ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : megapromptEnabled && apiClient ? (
                      <Sparkles className="h-3.5 w-3.5" />
                    ) : (
                      <Send className="h-3.5 w-3.5" />
                    )}
                    <span>
                      {megapromptEnabled && apiClient
                        ? "Собрать мегапромпт"
                        : "Отправить"}
                    </span>
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>
      </div>
      {saveObsidianContent !== null && (
        <SaveToObsidianModal
          apiClient={apiClient}
          initialContent={saveObsidianContent}
          onClose={() => setSaveObsidianContent(null)}
          onNavigateToObsidian={
            onNavigateToMemory
              ? (relPath) => onNavigateToMemory("obsidian", relPath)
              : undefined
          }
        />
      )}
    </div>
  );
}
