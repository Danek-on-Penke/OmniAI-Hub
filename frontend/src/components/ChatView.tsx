import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
  type UIEvent,
} from "react";
import {
  AlertCircle,
  AlertTriangle,
  ArrowUpRight,
  AtSign,
  BookOpen,
  ChevronDown,
  ChevronUp,
  Compass,
  Cpu,
  FileCode,
  FolderGit2,
  Layers,
  Loader2,
  Send,
  ShieldCheck,
  Sparkles,
  Square,
  Wrench,
  X,
} from "lucide-react";
import {
  NEW_CHAT_DRAFT_KEY,
  useHubStore,
  type ActiveStreamState,
  type ChatContextChip,
  type MemoryTab,
} from "../store/useHubStore";
import { GlassSelect } from "./GlassSelect";
import type {
  ChatMessage,
  MessageUsage,
  ObsidianNoteSummary,
  ObsidianRefItem,
  Project,
  ProjectFileEntry,
  RoutingReceipt,
  SkillHeader,
  TriagePreviewResponse,
} from "../types/api";
import type { SystemErrorPayload } from "../types/ws";
import { MarkdownRenderer } from "./MarkdownRenderer";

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
}

interface ChatViewProps {
  headerSlot?: ReactNode;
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

type MentionSuggestion =
  | {
      type: "prefix";
      key: string;
      prefix: "@skill:" | "@obsidian:" | "@file:";
      label: string;
      description: string;
    }
  | {
      type: "chip";
      key: string;
      chip: ChatContextChip;
      description: string;
    };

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

  return (
    <div className="mt-2 rounded-2xl border border-hub-border/75 bg-hub-panel/80 px-3.5 py-2 text-xs text-hub-textSecondary backdrop-blur-md">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1.5 font-mono text-[11px] font-medium text-hub-text">
            <Cpu className="h-3.5 w-3.5 text-hub-accentText" />
            <span>{receipt.model_id}</span>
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

          {usage ? (
            <span className="tabular-nums text-[11px] text-hub-textMuted">
              · {usage.latency_ms} мс ·{" "}
              {usage.prompt_tokens + usage.completion_tokens} ток ·{" "}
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
      {expanded && (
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
      )}
    </div>
  );
}

export function ChatView({
  headerSlot,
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
  onFetchObsidianSuggestions,
  onFetchProjectFileSuggestions,
  onDismissErrors,
  onSendMessage,
  onSelectMockAndSend,
  onStopGeneration,
  onEscalate,
  onPreviewTriage,
  onOpenSettings,
  onNavigateToMemory,
}: ChatViewProps) {
  const dialogKey = conversationId ?? NEW_CHAT_DRAFT_KEY;
  const draftsByDialogId = useHubStore((s) => s.draftsByDialogId);
  const setDialogDraft = useHubStore((s) => s.setDialogDraft);
  const setDialogScrollTop = useHubStore((s) => s.setDialogScrollTop);
  const settingsOpen = useHubStore((s) => s.settingsOpen);

  const currentDraft = draftsByDialogId[dialogKey];
  const input = currentDraft?.text ?? "";
  const attachedChips = currentDraft?.chips ?? EMPTY_CHIPS;

  const setInput = useCallback(
    (text: string) => {
      setDialogDraft(dialogKey, { text });
    },
    [dialogKey, setDialogDraft],
  );

  const [cursorPos, setCursorPos] = useState(0);
  const [dismissedAtPos, setDismissedAtPos] = useState<number | null>(null);
  const [selectedIndex, setSelectedIndex] = useState(0);
  const [triagePreview, setTriagePreview] =
    useState<TriagePreviewResponse | null>(null);
  const [triageDetailsOpen, setTriageDetailsOpen] = useState(false);
  const [isMultilineComposer, setIsMultilineComposer] = useState(false);
  const [isPreviewLoading, setIsPreviewLoading] = useState(false);
  const [triagePreviewError, setTriagePreviewError] = useState<string | null>(
    null,
  );
  const [remoteObsidianNotes, setRemoteObsidianNotes] = useState<
    ObsidianNoteSummary[]
  >([]);
  const [remoteProjectFiles, setRemoteProjectFiles] = useState<
    ProjectFileEntry[]
  >([]);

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

  useEffect(() => {
    setDismissedAtPos(null);
    setTriagePreview(null);
    setTriagePreviewError(null);
    setTriageDetailsOpen(false);
    const savedLen =
      useHubStore.getState().draftsByDialogId[dialogKey]?.text.length ?? 0;
    setCursorPos(savedLen);
  }, [dialogKey]);

  // Auto-resize composer textarea cleanly up to max-h-44 (176px) & toggle pill vs capsule radius
  useLayoutEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    const maxHeight = 176;
    const rawScrollHeight = el.scrollHeight;
    const nextHeight = Math.min(rawScrollHeight, maxHeight);
    el.style.height = `${Math.max(nextHeight, 36)}px`;
    el.style.overflowY = rawScrollHeight > maxHeight ? "auto" : "hidden";
    const nextMultiline = rawScrollHeight > 46 || input.includes("\n");
    setIsMultilineComposer((prev) =>
      prev === nextMultiline ? prev : nextMultiline,
    );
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
    if (!activeMention) return;
    let cancelled = false;

    const timer = window.setTimeout(() => {
      if (
        (activeMention.mode === "obsidian" || activeMention.mode === "any") &&
        onFetchObsidianSuggestions
      ) {
        void onFetchObsidianSuggestions(activeMention.query)
          .then((items) => {
            if (!cancelled) setRemoteObsidianNotes(items);
          })
          .catch(() => {
            // Silently fallback to preloaded notes
          });
      }

      if (
        (activeMention.mode === "file" || activeMention.mode === "any") &&
        activeProject &&
        onFetchProjectFileSuggestions
      ) {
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
      }
    }, 120);

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [
    activeMention,
    activeProject,
    onFetchObsidianSuggestions,
    onFetchProjectFileSuggestions,
  ]);

  const effectiveObsidianNotes = useMemo(() => {
    const merged = new Map<string, ObsidianNoteSummary>();
    for (const n of obsidianNotes) merged.set(n.rel_path, n);
    for (const n of remoteObsidianNotes) merged.set(n.rel_path, n);
    return Array.from(merged.values());
  }, [obsidianNotes, remoteObsidianNotes]);

  const suggestions: MentionSuggestion[] = useMemo(() => {
    if (!activeMention) return [];
    const q = activeMention.query.toLowerCase();
    const list: MentionSuggestion[] = [];

    if (activeMention.mode === "any") {
      const prefixes: Extract<MentionSuggestion, { type: "prefix" }>[] = [
        {
          type: "prefix",
          key: "prefix-skill",
          prefix: "@skill:",
          label: "@skill:<имя>",
          description: "Подключить скилл из .agents/skills/",
        },
        {
          type: "prefix",
          key: "prefix-obsidian",
          prefix: "@obsidian:",
          label: "@obsidian:<заметка>",
          description: "Прикрепить заметку из Obsidian Vault",
        },
        {
          type: "prefix",
          key: "prefix-file",
          prefix: "@file:",
          label: "@file:<путь>",
          description: activeProject
            ? `Файл проекта ${activeProject.name}`
            : "Файл активного проекта (выберите проект)",
        },
      ];
      for (const p of prefixes) {
        if (
          !q ||
          p.prefix.slice(1).includes(q) ||
          p.description.toLowerCase().includes(q)
        ) {
          list.push(p);
        }
      }
    }

    if (activeMention.mode === "skill" || (activeMention.mode === "any" && q)) {
      const matchedSkills = skills
        .filter(
          (s) =>
            !q ||
            s.name.toLowerCase().includes(q) ||
            s.description.toLowerCase().includes(q),
        )
        .slice(0, activeMention.mode === "skill" ? 8 : 3);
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

    if (
      activeMention.mode === "obsidian" ||
      (activeMention.mode === "any" && q)
    ) {
      const matchedNotes = effectiveObsidianNotes
        .filter(
          (n) =>
            !q ||
            n.title.toLowerCase().includes(q) ||
            n.rel_path.toLowerCase().includes(q) ||
            n.tags.some((t) => t.toLowerCase().includes(q)),
        )
        .slice(0, activeMention.mode === "obsidian" ? 8 : 3);
      for (const n of matchedNotes) {
        list.push({
          type: "chip",
          key: `obsidian:${n.rel_path}`,
          chip: {
            kind: "obsidian",
            id: n.rel_path,
            label: n.title || n.rel_path,
            sublabel: n.rel_path,
          },
          description:
            n.tags.length > 0
              ? `${n.rel_path} · #${n.tags.slice(0, 3).join(" #")}`
              : n.rel_path,
        });
      }
    }

    if (
      (activeMention.mode === "file" || (activeMention.mode === "any" && q)) &&
      activeProject
    ) {
      const matchedFiles = remoteProjectFiles
        .filter((f) => !q || f.rel_path.toLowerCase().includes(q))
        .slice(0, activeMention.mode === "file" ? 8 : 3);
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
  }, [
    activeMention,
    activeProject,
    skills,
    effectiveObsidianNotes,
    remoteProjectFiles,
  ]);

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
      const existing =
        useHubStore.getState().draftsByDialogId[dialogKey]?.chips ?? EMPTY_CHIPS;
      setDialogDraft(dialogKey, {
        chips: existing.filter((c) => !(c.kind === kind && c.id === id)),
      });
    },
    [dialogKey, setDialogDraft],
  );

  const applySuggestion = useCallback(
    (item: MentionSuggestion) => {
      if (!activeMention) return;
      const before = input.slice(0, activeMention.start);
      const after = input.slice(activeMention.end);

      if (item.type === "prefix") {
        const nextValue = `${before}${item.prefix}${after}`;
        const nextCursor = before.length + item.prefix.length;
        setInput(nextValue);
        setCursorPos(nextCursor);
        setDismissedAtPos(null);
        setSelectedIndex(0);
        window.requestAnimationFrame(() => {
          textareaRef.current?.focus();
          textareaRef.current?.setSelectionRange(nextCursor, nextCursor);
        });
        return;
      }

      addChip(item.chip);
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

  const insertPrefixAtCursor = useCallback(
    (prefix: "@skill:" | "@obsidian:" | "@file:") => {
      const el = textareaRef.current;
      const pos = el?.selectionStart ?? input.length;
      const before = input.slice(0, pos);
      const after = input.slice(pos);
      const needsSpace = before.length > 0 && !/\s$/.test(before);
      const inserted = `${needsSpace ? " " : ""}${prefix}`;
      const nextValue = `${before}${inserted}${after}`;
      const nextPos = before.length + inserted.length;
      setInput(nextValue);
      setCursorPos(nextPos);
      setDismissedAtPos(null);
      setSelectedIndex(0);
      window.requestAnimationFrame(() => {
        textareaRef.current?.focus();
        textareaRef.current?.setSelectionRange(nextPos, nextPos);
      });
    },
    [input, setInput],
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

      return {
        prompt: promptText,
        mentioned_skills: uniqueStrings([...chipSkills, ...inline.skills]),
        mentioned_obsidian_notes: uniqueStrings([
          ...chipObsidian,
          ...inline.obsidianNotes,
        ]),
        mentioned_files: uniqueStrings([...chipFiles, ...inline.files]),
        project_id: activeProject?.id,
      };
    },
    [activeProject?.id, attachedChips],
  );

  const handleSubmit = useCallback(() => {
    const trimmed = input.trim();
    if (!trimmed || isSending || isStreaming) return;
    const payload: SendChatPayload = {
      ...buildPayload(trimmed),
      draftKeyToClear: dialogKey,
    };
    onSendMessage(payload);
    setCursorPos(0);
    setDismissedAtPos(null);
    setTriagePreview(null);
    setTriagePreviewError(null);
    setTriageDetailsOpen(false);
  }, [buildPayload, dialogKey, input, isSending, isStreaming, onSendMessage]);

  const handlePreviewTriage = useCallback(async () => {
    const trimmed = input.trim();
    if (!trimmed || !onPreviewTriage || isPreviewLoading) return;
    setIsPreviewLoading(true);
    setTriagePreviewError(null);
    try {
      const res = await onPreviewTriage(buildPayload(trimmed));
      setTriagePreview(res);
    } catch (err) {
      setTriagePreviewError(
        err instanceof Error ? err.message : "Ошибка предпросмотра маршрута",
      );
    } finally {
      setIsPreviewLoading(false);
    }
  }, [buildPayload, input, isPreviewLoading, onPreviewTriage]);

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
    <>
      <div className="glass-window lg-glass flex min-h-0 flex-1 flex-col rounded-[26px]">
        {headerSlot}

        <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-b-[26px]">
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
                  OmniAI Hub — Единая точка работы
                </h1>
                <p className="mt-2 text-sm text-hub-textSecondary">
                  Выберите сценарий для быстрого старта или добавьте контекст
                  через{" "}
                  <span className="font-mono font-medium text-[#8C4A28]">
                    @
                  </span>
                </p>
              </div>

              <div className="grid w-full grid-cols-1 gap-4 md:grid-cols-3">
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

              const userAttachments = msg.attachments ?? [];
              const userSkills = msg.skills_used ?? [];
              const userObsidian = msg.obsidian_refs ?? [];

              return (
                <div
                  key={msg.id}
                  className={`flex flex-col ${isUser ? "items-end" : "items-start"}`}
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
                        <MarkdownRenderer
                          content={msg.content || (isThisStreaming ? "▌" : "")}
                        />
                        {isThisStreaming && msg.content && (
                          <span className="mt-1 inline-block h-4 w-1.5 animate-pulse rounded-full bg-hub-accentText align-middle" />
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
          </div>
        )}
        </div>
        </div>
      </div>

      {/* External Floating Composer Dock & Smoked Pills directly over ambient canvas */}
      <div className="shrink-0 px-2 pb-1">
        <div className="relative mx-auto w-full max-w-2xl">
          {/* @-mention Autocomplete Glass Popover */}
          {activeMention && suggestions.length > 0 && (
            <div className="glass-island-strong absolute bottom-full left-0 z-30 mb-3 w-full max-w-xl overflow-hidden rounded-2xl text-hub-text">
              <div className="flex items-center justify-between border-b border-hub-border/70 px-3.5 py-2 text-[11px] text-hub-textMuted">
                <span>
                  Контекст:{" "}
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
                          ? "bg-hub-elevated text-hub-text ring-1 ring-hub-borderStrong/60"
                          : "text-hub-textSecondary hover:bg-hub-elevated/60 hover:text-hub-text"
                      }`}
                    >
                      <span className="mt-0.5 shrink-0">
                        {item.type === "prefix" ? (
                          <AtSign className="h-3.5 w-3.5 text-hub-accentText" />
                        ) : item.chip.kind === "skill" ? (
                          <Sparkles className="h-3.5 w-3.5 text-hub-accentText" />
                        ) : item.chip.kind === "obsidian" ? (
                          <BookOpen className="h-3.5 w-3.5 text-hub-warn" />
                        ) : (
                          <FileCode className="h-3.5 w-3.5 text-hub-ok" />
                        )}
                      </span>
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <span className="truncate font-medium text-hub-text">
                            {item.type === "prefix"
                              ? item.label
                              : item.chip.label}
                          </span>
                          {item.type === "chip" && item.chip.sublabel && (
                            <span className="rounded-full bg-hub-panel/80 px-2 py-0.5 text-[10px] text-hub-textMuted">
                              {item.chip.sublabel}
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

          {/* Centered Floating Smoked Context Pills above Composer Capsule */}
          <div className="mb-2.5 flex flex-wrap items-center justify-center gap-2 px-1">
            <button
              type="button"
              onClick={() => onNavigateToMemory?.("projects")}
              title="Управление активным проектом"
              className="glass-smoked lg-glass tactile-btn inline-flex items-center gap-1.5 rounded-full px-3.5 py-1 text-xs font-medium text-[#FFFAF4] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/35"
            >
              <FolderGit2 className="h-3 w-3 text-[#D9956E]" />
              <span className="max-w-[140px] truncate">
                {activeProject ? activeProject.name : "Без проекта"}
              </span>
            </button>

            <button
              type="button"
              onClick={() => insertPrefixAtCursor("@skill:")}
              className="glass-smoked lg-glass tactile-btn inline-flex items-center gap-1 rounded-full px-3.5 py-1 text-xs font-medium text-[#FFFAF4] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/35"
            >
              <Wrench className="h-3 w-3 text-[#D9956E]" />
              <span>@skill</span>
            </button>
            <button
              type="button"
              onClick={() => insertPrefixAtCursor("@obsidian:")}
              className="glass-smoked lg-glass tactile-btn inline-flex items-center gap-1 rounded-full px-3.5 py-1 text-xs font-medium text-[#FFFAF4] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/35"
            >
              <BookOpen className="h-3 w-3 text-[#D9956E]" />
              <span>@obsidian</span>
            </button>
            <button
              type="button"
              onClick={() => insertPrefixAtCursor("@file:")}
              disabled={!activeProject}
              title={
                activeProject
                  ? `Прикрепить файл из ${activeProject.name}`
                  : "Сначала выберите активный проект"
              }
              className="glass-smoked lg-glass tactile-btn inline-flex items-center gap-1 rounded-full px-3.5 py-1 text-xs font-medium text-[#FFFAF4] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/35 disabled:cursor-not-allowed disabled:opacity-55"
            >
              <FileCode className="h-3 w-3 text-[#D9956E]" />
              <span>@file</span>
            </button>

            {attachedChips.map((chip) => (
              <span
                key={`${chip.kind}:${chip.id}`}
                className="glass-smoked lg-glass inline-flex items-center gap-1 rounded-full px-3.5 py-1 text-xs font-medium text-[#FFFAF4]"
              >
                {chip.kind === "skill" && (
                  <Sparkles className="h-3 w-3 text-[#D9956E]" />
                )}
                {chip.kind === "obsidian" && (
                  <BookOpen className="h-3 w-3 text-[#D9956E]" />
                )}
                {chip.kind === "file" && (
                  <FileCode className="h-3 w-3 text-[#D9956E]" />
                )}
                <span className="max-w-[160px] truncate">{chip.label}</span>
                <button
                  type="button"
                  onClick={() => removeChip(chip.kind, chip.id)}
                  aria-label={`Удалить ${chip.label}`}
                  className="rounded-full p-0.5 opacity-75 transition hover:opacity-100"
                >
                  <X className="h-2.5 w-2.5" />
                </button>
              </span>
            ))}

            {onPreviewTriage && (
              <button
                type="button"
                disabled={!input.trim() || isPreviewLoading || isStreaming}
                onClick={() => void handlePreviewTriage()}
                title="Определить маршрут и скиллы до отправки"
                className="glass-smoked lg-glass tactile-btn inline-flex items-center gap-1 rounded-full px-3.5 py-1 text-xs font-medium text-[#FFFAF4] disabled:cursor-not-allowed disabled:opacity-55"
              >
                {isPreviewLoading ? (
                  <Loader2 className="h-3 w-3 animate-spin text-[#D9956E]" />
                ) : (
                  <Compass className="h-3 w-3 text-[#D9956E]" />
                )}
                <span>Превью маршрута</span>
              </button>
            )}
          </div>

          {/* Elongated Smoked Glass Composer Capsule */}
          <div
            className={`glass-smoked lg-glass mx-auto flex w-full max-w-2xl gap-3 ${
              isMultilineComposer
                ? "items-end rounded-[26px] p-2"
                : "items-center rounded-full py-1.5 pl-4 pr-1.5"
            }`}
          >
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
              placeholder="Напишите запрос… (/ — фокус, @ — контекст, Enter — отправить)"
              className={`max-h-44 min-h-[36px] flex-1 resize-none bg-transparent py-1.5 text-sm leading-relaxed text-[#FFFAF4] placeholder:text-[#EFE4D8]/85 focus:outline-none ${
                isMultilineComposer ? "px-2" : "px-1"
              }`}
            />

            {isStreaming && streamingMessageId ? (
              <button
                type="button"
                onClick={() => onStopGeneration(streamingMessageId)}
                className="tactile-btn inline-flex shrink-0 items-center gap-1.5 rounded-full bg-hub-err px-5 py-2 text-xs font-semibold text-white hover:opacity-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-err/40"
              >
                <Square className="h-3 w-3 fill-current" />
                <span>Стоп</span>
              </button>
            ) : (
              <button
                type="button"
                disabled={!input.trim() || isSending}
                onClick={handleSubmit}
                className="btn-amber-glass tactile-btn inline-flex shrink-0 items-center gap-1.5 rounded-full px-5 py-2 text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/40 disabled:cursor-not-allowed disabled:opacity-45"
              >
                {isSending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Send className="h-3.5 w-3.5" />
                )}
                <span>Отправить</span>
              </button>
            )}
          </div>
        </div>
      </div>
    </>
  );
}
