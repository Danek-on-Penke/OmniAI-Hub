import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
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
  Loader2,
  Send,
  Sparkles,
  Square,
  Wrench,
  X,
} from "lucide-react";
import { MarkdownRenderer } from "./MarkdownRenderer";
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
import type { ActiveStreamState, MemoryTab } from "../store/useHubStore";

export interface ChatContextChip {
  kind: "skill" | "obsidian" | "file";
  id: string;
  label: string;
  sublabel?: string;
}

export interface SendChatPayload {
  prompt: string;
  mentioned_skills: string[];
  mentioned_obsidian_notes: string[];
  mentioned_files: string[];
  project_id?: string;
}

interface ChatViewProps {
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
  badge: string;
  title: string;
  description: string;
  prompt: string;
}

const STARTER_PROMPTS: StarterPromptCard[] = [
  {
    badge: "Архитектура • Demo",
    title: "Контуры и локальный шлюз",
    description:
      "Проверка офлайн-режима через mock/mock-fast и разбор архитектуры контуров A/B/C/D.",
    prompt:
      "Кратко объясни роль 4 контуров интеграции OmniAI Hub (A/B/C/D) и как работает Local-First SQLite + per-boot токен.",
  },
  {
    badge: "Код и Guardrails • Demo",
    title: "Аудит безопасности Windows 11",
    description:
      "Быстрый тест ответа модели со стримингом и квитанцией маршрутизации.",
    prompt:
      "Перечисли 5 ключевых правил защиты путей и процессов на Windows 11 из контракта OmniAI Hub (SafePathResolver, Job Objects, UTF-8).",
  },
  {
    badge: "Память и MCP • Demo",
    title: "Obsidian RAG + Двусторонний MCP",
    description:
      "Демонстрация квитанции, токенов и проверки режима без внешних API-ключей.",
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
      title={item.rel_path}
      className="inline-flex items-center gap-1.5 rounded border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 text-[11px] text-amber-200 transition hover:border-amber-400/60 hover:bg-amber-500/20 disabled:cursor-default disabled:hover:bg-amber-500/10"
    >
      <BookOpen className="h-3 w-3 shrink-0 text-amber-400" />
      <span className="max-w-[220px] truncate font-medium">{label}</span>
      {score && <span className="text-[10px] text-amber-300/75">{score}</span>}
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
    <div className="mt-2 rounded-lg border border-hub-border bg-hub-bg/80 px-3 py-2 text-xs text-slate-300">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1 rounded bg-hub-elevated px-1.5 py-0.5 font-mono text-[11px] text-sky-300">
            <Cpu className="h-3 w-3 text-sky-400" />
            {receipt.model_id}
          </span>
          <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] uppercase tracking-wide text-slate-400">
            {receipt.execution_mode}
          </span>
          {receipt.triage_source && (
            <span
              title={`Источник Triage: ${receipt.triage_source}${receipt.triage_latency_ms !== undefined ? ` (${receipt.triage_latency_ms} ms)` : ""}`}
              className="rounded border border-slate-700 bg-slate-800/80 px-1.5 py-0.5 font-mono text-[10px] text-slate-300"
            >
              {receipt.triage_source}
              {receipt.triage_latency_ms !== undefined
                ? ` · ${receipt.triage_latency_ms}ms`
                : ""}
            </span>
          )}
          {receipt.fallback_used && (
            <span
              title={
                receipt.fallback_reason ??
                "Сработал автоматический fallback на резервного провайдера"
              }
              className="inline-flex items-center gap-1 rounded border border-amber-500/40 bg-amber-500/15 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-amber-300"
            >
              <AlertTriangle className="h-3 w-3" />
              FALLBACK
            </span>
          )}
          <span className="rounded bg-hub-elevated px-1.5 py-0.5 text-[10px] text-sky-300">
            {receipt.proxy_policy_applied}
            {receipt.egress_country ? ` (${receipt.egress_country})` : ""}
          </span>
          {usage ? (
            <>
              <span className="text-[11px] text-slate-400">
                {usage.latency_ms} ms • {usage.prompt_tokens}+
                {usage.completion_tokens} tok
              </span>
              <span className="text-[11px] text-emerald-300">
                ${usage.cost_usd.toFixed(5)} ({usage.cost_rub.toFixed(3)} ₽)
              </span>
            </>
          ) : (
            <span className="text-[11px] text-slate-400">
              оценка: ${receipt.estimated_cost_usd.toFixed(4)} (
              {receipt.estimated_cost_rub.toFixed(2)} ₽)
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {canEscalate && (
            <div className="inline-flex items-center gap-1">
              {receipt.escalation_targets.length > 1 && (
                <select
                  aria-label="Цель эскалации"
                  value={targetEscalateModel}
                  onChange={(e) => setSelectedEscalateTarget(e.target.value)}
                  className="max-w-[165px] rounded border border-hub-border bg-hub-panel px-1.5 py-0.5 font-mono text-[10px] text-slate-200 outline-none focus:border-hub-accent"
                >
                  {receipt.escalation_targets.map((target) => (
                    <option key={target} value={target}>
                      {target}
                    </option>
                  ))}
                </select>
              )}
              <button
                type="button"
                onClick={() => onEscalate(receipt.id, targetEscalateModel)}
                title={`Эскалировать на ${targetEscalateModel}`}
                className="inline-flex items-center gap-1 rounded border border-hub-border bg-hub-elevated px-2 py-0.5 text-[11px] font-medium text-slate-200 transition hover:border-hub-accent hover:text-white"
              >
                <ArrowUpRight className="h-3 w-3 text-hub-accent" />
                <span>Эскалация</span>
              </button>
            </div>
          )}
          <button
            type="button"
            onClick={() => setExpanded((prev) => !prev)}
            className="inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[11px] text-slate-400 transition hover:bg-hub-elevated hover:text-slate-200"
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

      {/* Stage 2 Context Summary Strip */}
      {hasContext && (
        <div className="mt-2 flex flex-wrap items-center gap-1.5 border-t border-hub-border/60 pt-2">
          {activatedSkills.map((skillName) => (
            <button
              key={`skill-${skillName}`}
              type="button"
              onClick={() => onOpenSkill?.(skillName)}
              disabled={!onOpenSkill}
              className="inline-flex items-center gap-1 rounded border border-violet-500/30 bg-violet-500/10 px-2 py-0.5 text-[11px] text-violet-200 transition hover:border-violet-400/60 hover:bg-violet-500/20 disabled:cursor-default"
            >
              <Sparkles className="h-3 w-3 text-violet-400" />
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
              className="inline-flex items-center gap-1 rounded border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[11px] text-emerald-200 transition hover:border-emerald-400/60 hover:bg-emerald-500/20 disabled:cursor-default"
            >
              <FileCode className="h-3 w-3 text-emerald-400" />
              <span className="max-w-[200px] truncate">{filePath}</span>
            </button>
          ))}
        </div>
      )}

      {expanded && (
        <div className="mt-2 space-y-1 border-t border-hub-border/70 pt-2 text-[11px] text-slate-400">
          <div className="flex flex-wrap gap-3">
            <span>
              Блок: <strong className="text-white">{receipt.block_id}</strong>
            </span>
            <span>
              Категория:{" "}
              <strong className="text-white">
                #{receipt.category_id} ({receipt.category_slug})
              </strong>
            </span>
            <span>
              Сложность:{" "}
              <strong className="text-white">{receipt.complexity}/5</strong>
            </span>
            <span>
              Контур: <strong className="text-white">{receipt.contour}</strong>
            </span>
            <span>
              Уровень:{" "}
              <strong className="text-white">{receipt.cost_tier}</strong>
            </span>
            {receipt.triage_source && (
              <span>
                Triage:{" "}
                <strong className="text-white">{receipt.triage_source}</strong>
                {receipt.triage_latency_ms !== undefined
                  ? ` (${receipt.triage_latency_ms} ms)`
                  : ""}
              </span>
            )}
          </div>
          {receipt.fallback_reason && (
            <div className="text-amber-300">
              <span className="font-medium">Fallback:</span>{" "}
              {receipt.fallback_reason}
            </div>
          )}
          <div>
            <span className="font-medium text-slate-300">Причина выбора:</span>{" "}
            {receipt.decision_reason}
          </div>
          <div className="font-mono text-[10px] text-slate-500">
            receipt_id: {receipt.id}
          </div>
        </div>
      )}
    </div>
  );
}

export function ChatView({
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
  const [input, setInput] = useState("");
  const [cursorPos, setCursorPos] = useState(0);
  const [attachedChips, setAttachedChips] = useState<ChatContextChip[]>([]);
  const [dismissedAtPos, setDismissedAtPos] = useState<number | null>(null);
  const [selectedIndex, setSelectedIndex] = useState(0);
  const [triagePreview, setTriagePreview] =
    useState<TriagePreviewResponse | null>(null);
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
  const messagesEndRef = useRef<HTMLDivElement | null>(null);

  const activeStream = streamingMessageId
    ? activeStreams[streamingMessageId]
    : undefined;

  const isStreaming = Boolean(
    streamingMessageId && activeStreams[streamingMessageId],
  );

  // Scroll to bottom when new messages or stream chunks arrive
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length, activeStream?.content]);

  // Reset dismissed state when input changes or conversation resets
  const activeMention = useMemo(() => {
    const token = detectActiveMention(input, cursorPos);
    if (!token) return null;
    if (dismissedAtPos !== null && dismissedAtPos === token.start) return null;
    return token;
  }, [input, cursorPos, dismissedAtPos]);

  // Fetch remote suggestions when user types @obsidian: or @file:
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
              ? `${n.rel_path} • #${n.tags.slice(0, 3).join(" #")}`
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

  // Clamp selectedIndex when suggestions list shrinks
  const safeSelectedIndex =
    suggestions.length > 0 ? Math.min(selectedIndex, suggestions.length - 1) : 0;

  const addChip = useCallback((chip: ChatContextChip) => {
    setAttachedChips((prev) => {
      if (prev.some((c) => c.kind === chip.kind && c.id === chip.id)) {
        return prev;
      }
      return [...prev, chip];
    });
  }, []);

  const removeChip = useCallback((kind: ChatContextChip["kind"], id: string) => {
    setAttachedChips((prev) =>
      prev.filter((c) => !(c.kind === kind && c.id === id)),
    );
  }, []);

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
      // Cleanly remove the @token trigger text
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
    [activeMention, addChip, input],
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
    [input],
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
    const payload = buildPayload(trimmed);
    onSendMessage(payload);
    setInput("");
    setCursorPos(0);
    setDismissedAtPos(null);
    setAttachedChips([]);
    setTriagePreview(null);
    setTriagePreviewError(null);
  }, [buildPayload, input, isSending, isStreaming, onSendMessage]);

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
        err instanceof Error ? err.message : "Ошибка предпросмотра Triage",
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

  // Merge active streaming assistant message if not yet present in DB messages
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

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-hub-bg">
      {/* Error Banner */}
      {(sendError || lastSystemError) && (
        <div className="border-b border-red-500/30 bg-red-950/40 px-4 py-2.5 text-xs text-red-200">
          <div className="mx-auto flex max-w-4xl items-start justify-between gap-3">
            <div className="flex items-start gap-2">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" />
              <div className="space-y-0.5">
                {sendError && <div className="font-medium">{sendError}</div>}
                {lastSystemError && (
                  <div>
                    <span className="font-mono text-red-300">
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
                className="rounded border border-red-400/40 px-2 py-0.5 text-[11px] font-medium text-red-100 hover:bg-red-500/20"
              >
                Открыть настройки
              </button>
              <button
                type="button"
                onClick={onDismissErrors}
                className="rounded p-0.5 text-red-300 hover:bg-red-500/20 hover:text-white"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Messages Area */}
      <div className="flex-1 overflow-y-auto px-4 py-5">
        {isEmpty ? (
          <div className="mx-auto flex h-full max-w-4xl flex-col items-center justify-center py-8">
            <div className="mb-2 inline-flex items-center gap-2 rounded-full border border-hub-border bg-hub-panel px-3 py-1 text-xs text-slate-300">
              <Sparkles className="h-3.5 w-3.5 text-hub-accent" />
              <span>Local-First шлюз • @skill / @obsidian / @file контекст</span>
            </div>
            <h1 className="mt-2 text-center text-2xl font-semibold tracking-tight text-white">
              OmniAI Hub — Единая точка работы с ИИ и памятью
            </h1>
            <p className="mt-2 max-w-2xl text-center text-sm text-slate-400">
              Нажмите на любую демо-карточку ниже — она автоматически выберет{" "}
              <code className="rounded bg-hub-elevated px-1.5 py-0.5 text-xs text-sky-300">
                mock/mock-fast
              </code>{" "}
              и отправит запрос в 1 клик (работает офлайн без API-ключей), или
              используйте <code className="text-violet-300">@</code> для
              подключения скиллов, заметок Obsidian и файлов проекта.
            </p>

            <div className="mt-7 grid w-full grid-cols-1 gap-3 md:grid-cols-3">
              {STARTER_PROMPTS.map((card) => (
                <button
                  key={card.title}
                  type="button"
                  disabled={isSending || isStreaming}
                  onClick={() => onSelectMockAndSend(buildPayload(card.prompt))}
                  className="group flex flex-col justify-between rounded-xl border border-hub-border bg-hub-panel p-4 text-left transition hover:border-hub-accent/70 hover:bg-hub-elevated disabled:opacity-50"
                >
                  <div>
                    <div className="text-[11px] font-medium text-sky-400">
                      {card.badge}
                    </div>
                    <div className="mt-1.5 text-sm font-semibold text-white group-hover:text-sky-200">
                      {card.title}
                    </div>
                    <p className="mt-1.5 text-xs leading-relaxed text-slate-400">
                      {card.description}
                    </p>
                  </div>
                  <div className="mt-4 inline-flex items-center gap-1 text-xs font-medium text-hub-accent">
                    <span>Запустить на mock/mock-fast</span>
                    <ArrowUpRight className="h-3.5 w-3.5 transition group-hover:translate-x-0.5 group-hover:-translate-y-0.5" />
                  </div>
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="mx-auto max-w-4xl space-y-5">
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
                    className={`max-w-[88%] rounded-2xl px-4 py-3 text-sm leading-relaxed ${
                      isUser
                        ? "border border-hub-accent/40 bg-hub-accent/15 text-slate-100"
                        : "w-full border border-hub-border bg-hub-panel text-slate-100"
                    }`}
                  >
                    {isUser &&
                      (userSkills.length > 0 ||
                        userObsidian.length > 0 ||
                        userAttachments.length > 0) && (
                        <div className="mb-2 flex flex-wrap gap-1.5 border-b border-hub-accent/25 pb-2">
                          {userSkills.map((s) => (
                            <span
                              key={`us-${s}`}
                              className="inline-flex items-center gap-1 rounded bg-violet-500/20 px-1.5 py-0.5 text-[11px] text-violet-200"
                            >
                              <Sparkles className="h-3 w-3 text-violet-300" />
                              @skill:{s}
                            </span>
                          ))}
                          {userObsidian.map((o, i) => (
                            <span
                              key={`uo-${o.rel_path}-${i}`}
                              className="inline-flex items-center gap-1 rounded bg-amber-500/20 px-1.5 py-0.5 text-[11px] text-amber-200"
                            >
                              <BookOpen className="h-3 w-3 text-amber-300" />
                              {o.citation || o.rel_path}
                            </span>
                          ))}
                          {userAttachments.map((f) => (
                            <span
                              key={`uf-${f}`}
                              className="inline-flex items-center gap-1 rounded bg-emerald-500/20 px-1.5 py-0.5 text-[11px] text-emerald-200"
                            >
                              <FileCode className="h-3 w-3 text-emerald-300" />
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
                          <span className="mt-1 inline-block h-4 w-1.5 animate-pulse bg-sky-400 align-middle" />
                        )}
                      </div>
                    )}
                  </div>

                  {!isUser && msg.receipt && (
                    <div className="w-full max-w-[88%]">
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
            <div ref={messagesEndRef} />
          </div>
        )}
      </div>

      {/* Composer */}
      <div className="border-t border-hub-border bg-hub-panel/90 px-4 py-3">
        <div className="relative mx-auto max-w-4xl">
          {/* @-mention Autocomplete Popover */}
          {activeMention && suggestions.length > 0 && (
            <div className="absolute bottom-full left-0 z-30 mb-2 w-full max-w-xl overflow-hidden rounded-xl border border-hub-border bg-hub-elevated shadow-2xl">
              <div className="flex items-center justify-between border-b border-hub-border/70 px-3 py-1.5 text-[11px] text-slate-400">
                <span>
                  Упоминание{" "}
                  <code className="text-sky-300">{activeMention.raw}</code>
                </span>
                <span>↑/↓ • Enter/Tab — выбрать • Esc — скрыть</span>
              </div>
              <div className="max-h-64 overflow-y-auto py-1">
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
                      className={`flex w-full items-start gap-2.5 px-3 py-2 text-left text-xs transition ${
                        selected
                          ? "bg-hub-accent/25 text-white"
                          : "text-slate-200 hover:bg-hub-bg/60"
                      }`}
                    >
                      <span className="mt-0.5 shrink-0">
                        {item.type === "prefix" ? (
                          <AtSign className="h-3.5 w-3.5 text-sky-400" />
                        ) : item.chip.kind === "skill" ? (
                          <Sparkles className="h-3.5 w-3.5 text-violet-400" />
                        ) : item.chip.kind === "obsidian" ? (
                          <BookOpen className="h-3.5 w-3.5 text-amber-400" />
                        ) : (
                          <FileCode className="h-3.5 w-3.5 text-emerald-400" />
                        )}
                      </span>
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <span className="truncate font-medium">
                            {item.type === "prefix"
                              ? item.label
                              : item.chip.label}
                          </span>
                          {item.type === "chip" && item.chip.sublabel && (
                            <span className="rounded bg-hub-bg px-1.5 py-0.5 text-[10px] text-slate-400">
                              {item.chip.sublabel}
                            </span>
                          )}
                        </div>
                        <div className="truncate text-[11px] text-slate-400">
                          {item.description}
                        </div>
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          {/* Active Project + Context Chips Bar */}
          <div className="mb-2 flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              onClick={() => onNavigateToMemory?.("projects")}
              title="Управление активным проектом и AGENTS.md"
              className={`inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-[11px] font-medium transition ${
                activeProject
                  ? "border-sky-500/40 bg-sky-500/10 text-sky-200 hover:bg-sky-500/20"
                  : "border-hub-border bg-hub-bg text-slate-400 hover:border-slate-500 hover:text-slate-200"
              }`}
            >
              <FolderGit2 className="h-3 w-3" />
              <span>
                {activeProject
                  ? `Проект: ${activeProject.name}`
                  : "Проект не выбран"}
              </span>
            </button>

            <button
              type="button"
              onClick={() => insertPrefixAtCursor("@skill:")}
              className="inline-flex items-center gap-1 rounded-md border border-hub-border bg-hub-bg px-2 py-0.5 text-[11px] text-slate-300 transition hover:border-violet-500/50 hover:text-violet-200"
            >
              <Wrench className="h-3 w-3 text-violet-400" />
              <span>@skill</span>
            </button>
            <button
              type="button"
              onClick={() => insertPrefixAtCursor("@obsidian:")}
              className="inline-flex items-center gap-1 rounded-md border border-hub-border bg-hub-bg px-2 py-0.5 text-[11px] text-slate-300 transition hover:border-amber-500/50 hover:text-amber-200"
            >
              <BookOpen className="h-3 w-3 text-amber-400" />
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
              className="inline-flex items-center gap-1 rounded-md border border-hub-border bg-hub-bg px-2 py-0.5 text-[11px] text-slate-300 transition hover:border-emerald-500/50 hover:text-emerald-200 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <FileCode className="h-3 w-3 text-emerald-400" />
              <span>@file</span>
            </button>

            {attachedChips.map((chip) => {
              const colorCls =
                chip.kind === "skill"
                  ? "border-violet-500/40 bg-violet-500/15 text-violet-200"
                  : chip.kind === "obsidian"
                    ? "border-amber-500/40 bg-amber-500/15 text-amber-200"
                    : "border-emerald-500/40 bg-emerald-500/15 text-emerald-200";
              return (
                <span
                  key={`${chip.kind}:${chip.id}`}
                  className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] ${colorCls}`}
                >
                  {chip.kind === "skill" && <Sparkles className="h-3 w-3" />}
                  {chip.kind === "obsidian" && <BookOpen className="h-3 w-3" />}
                  {chip.kind === "file" && <FileCode className="h-3 w-3" />}
                  <span className="max-w-[180px] truncate">{chip.label}</span>
                  <button
                    type="button"
                    onClick={() => removeChip(chip.kind, chip.id)}
                    aria-label={`Удалить ${chip.label}`}
                    className="rounded-full p-0.5 hover:bg-black/25"
                  >
                    <X className="h-2.5 w-2.5" />
                  </button>
                </span>
              );
            })}

            {onPreviewTriage && (
              <button
                type="button"
                disabled={!input.trim() || isPreviewLoading || isStreaming}
                onClick={() => void handlePreviewTriage()}
                title="Определить категорию, сложность, маршрут и скиллы до отправки"
                className="ml-auto inline-flex items-center gap-1 rounded-md border border-sky-500/35 bg-sky-500/10 px-2.5 py-0.5 text-[11px] font-medium text-sky-200 transition hover:border-sky-400 hover:bg-sky-500/20 disabled:cursor-not-allowed disabled:opacity-45"
              >
                {isPreviewLoading ? (
                  <Loader2 className="h-3 w-3 animate-spin" />
                ) : (
                  <Compass className="h-3 w-3 text-sky-400" />
                )}
                <span>Превью Triage</span>
              </button>
            )}
          </div>

          {/* Triage Preview Banner */}
          {triagePreviewError && (
            <div className="mb-2 flex items-center justify-between gap-2 rounded-lg border border-rose-500/40 bg-rose-950/30 px-3 py-1.5 text-[11px] text-rose-200">
              <span>Превью Triage: {triagePreviewError}</span>
              <button
                type="button"
                onClick={() => setTriagePreviewError(null)}
                className="rounded p-0.5 hover:bg-rose-500/20"
              >
                <X className="h-3 w-3" />
              </button>
            </div>
          )}

          {triagePreview && (
            <div className="mb-2 rounded-xl border border-sky-500/35 bg-[#0e1726] px-3 py-2.5 text-xs text-slate-200">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="inline-flex items-center gap-1 font-medium text-sky-300">
                    <Compass className="h-3.5 w-3.5" />
                    Блок {triagePreview.triage.block_id} · #
                    {triagePreview.triage.category_id} (
                    {triagePreview.triage.category_slug})
                  </span>
                  <span className="rounded bg-hub-elevated px-1.5 py-0.5 font-mono text-[10px] text-slate-200">
                    сложность {triagePreview.triage.complexity}/5
                  </span>
                  <span className="rounded border border-slate-700 bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                    {triagePreview.triage_source} ·{" "}
                    {triagePreview.triage_latency_ms} ms
                  </span>
                  <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 font-mono text-[10px] text-emerald-300">
                    маршрут: {triagePreview.receipt_preview.provider_id}/
                    {triagePreview.receipt_preview.model_id}
                  </span>
                  {triagePreview.escalation_recommended && (
                    <span className="rounded border border-amber-500/40 bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-medium text-amber-300">
                      Рекомендована эскалация
                    </span>
                  )}
                </div>

                <button
                  type="button"
                  onClick={() => setTriagePreview(null)}
                  aria-label="Закрыть предпросмотр Triage"
                  className="rounded p-0.5 text-slate-400 hover:bg-slate-800 hover:text-white"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>

              <div className="mt-1.5 text-[11px] text-slate-400">
                {triagePreview.triage.reasoning_brief}
              </div>

              {triagePreview.suggested_skills.length > 0 && (
                <div className="mt-2 flex flex-wrap items-center gap-1.5">
                  <span className="text-[10px] text-slate-400">
                    Предложенные скиллы (нажмите для прикрепления):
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
                      className="inline-flex items-center gap-1 rounded-full border border-violet-500/35 bg-violet-500/10 px-2 py-0.5 text-[10px] text-violet-200 transition hover:border-violet-400 hover:bg-violet-500/25"
                    >
                      <Sparkles className="h-2.5 w-2.5 text-violet-400" />
                      <span>@skill:{skillName}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Input Box */}
          <div className="flex items-end gap-2 rounded-xl border border-hub-border bg-hub-bg p-2 focus-within:border-hub-accent">
            <textarea
              ref={textareaRef}
              rows={2}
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
              placeholder="Напишите запрос... Используйте @skill:, @obsidian: или @file: для контекста (Enter — отправить, Shift+Enter — перенос)"
              className="max-h-44 min-h-[46px] flex-1 resize-y bg-transparent px-2 py-1.5 text-sm text-slate-100 placeholder-slate-500 focus:outline-none"
            />

            {isStreaming && streamingMessageId ? (
              <button
                type="button"
                onClick={() => onStopGeneration(streamingMessageId)}
                className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-lg bg-red-600 px-3 text-xs font-medium text-white transition hover:bg-red-500"
              >
                <Square className="h-3.5 w-3.5 fill-current" />
                <span>Стоп</span>
              </button>
            ) : (
              <button
                type="button"
                disabled={!input.trim() || isSending}
                onClick={handleSubmit}
                className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-lg bg-hub-accent px-3.5 text-xs font-medium text-white transition hover:bg-hub-accentHover disabled:cursor-not-allowed disabled:opacity-50"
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
    </div>
  );
}
