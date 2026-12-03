import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { GlassCheckbox } from "./GlassCheckbox";
import { GlassSelect } from "./GlassSelect";
import { MarkdownRenderer } from "./MarkdownRenderer";
import { ObsidianGraphCanvas } from "./ObsidianGraphCanvas";
import {
  AlertTriangle,
  BookOpen,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Copy,
  Database,
  Eye,
  FileCode,
  FolderGit2,
  FolderOpen,
  Loader2,
  Pencil,
  Play,
  Plug,
  Plus,
  RefreshCw,
  Save,
  Search,
  Send,
  Server,
  ShieldAlert,
  Sparkles,
  Trash2,
  X,
  XCircle,
} from "lucide-react";
import type { HubApiClient } from "../api/client";
import type { MemoryTab } from "../store/useHubStore";
import type {
  ApprovalRequestItem,
  McpServerCreateRequest,
  McpServerStatus,
  McpToolCallResult,
  McpTransport,
  ObsidianEmbeddingMode,
  ObsidianNoteDetail,
  ObsidianSearchChunk,
  Project,
  SkillDetail,
} from "../types/api";
import type { ObsidianIndexProgressPayload } from "../types/ws";

interface MemorySkillsViewProps {
  apiClient: HubApiClient | null;
  activeTab: MemoryTab;
  onChangeTab: (tab: MemoryTab) => void;
  obsidianProgress: ObsidianIndexProgressPayload | null;
  pendingApprovalsCount: number;
  initialContextTarget?: string | null;
  onClearContextTarget?: () => void;
  onSendObsidianToChat?: (relPath: string, title: string) => void;
}

const TAB_ITEMS: { id: MemoryTab; label: string }[] = [
  { id: "obsidian", label: "Obsidian RAG" },
  { id: "skills", label: "Скиллы" },
  { id: "projects", label: "Проекты и AGENTS.md" },
  { id: "mcp", label: "MCP и Approvals" },
];

const EMBEDDING_MODE_OPTIONS: {
  value: ObsidianEmbeddingMode;
  label: string;
  description: string;
}[] = [
  {
    value: "local_deterministic",
    label: "Локальный (офлайн)",
    description: "Детерминированные векторы без сети",
  },
  {
    value: "ollama",
    label: "Ollama (локальный)",
    description: "Семантические эмбеддинги через Ollama",
  },
  {
    value: "fts_only",
    label: "Только полнотекст",
    description: "Поиск по индексу FTS5 без векторов",
  },
];

const SEARCH_MODE_OPTIONS: {
  value: "hybrid" | "fts" | "vec";
  label: string;
  description: string;
}[] = [
  { value: "hybrid", label: "Гибридный", description: "Сочетание текста и смысла (RRF)" },
  { value: "fts", label: "Текстовый", description: "Точный поиск BM25" },
  { value: "vec", label: "Смысловой", description: "Ближайшие векторы" },
];

const TRANSPORT_OPTIONS: { value: McpTransport; label: string }[] = [
  { value: "stdio", label: "stdio (процесс)" },
  { value: "streamable_http", label: "Streamable HTTP" },
  { value: "sse", label: "SSE" },
];

function extractErrorMessage(err: unknown): string {
  if (err instanceof Error) return err.message;
  if (typeof err === "string") return err;
  return "Неизвестная ошибка запроса";
}

function CopyButton({ text, label = "Копировать" }: { text: string; label?: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      onClick={() => {
        void navigator.clipboard.writeText(text).then(() => {
          setCopied(true);
          window.setTimeout(() => setCopied(false), 1800);
        });
      }}
      className="topbar-glass-pill tactile-btn inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-medium text-hub-textSecondary hover:text-hub-text"
    >
      {copied ? (
        <>
          <Check className="h-3 w-3 text-emerald-700" />
          <span className="text-emerald-800">Скопировано</span>
        </>
      ) : (
        <>
          <Copy className="h-3 w-3 text-[#8C4A28]" />
          <span>{label}</span>
        </>
      )}
    </button>
  );
}

// ============================================================================
// Tab 1: Obsidian RAG
// ============================================================================
function ObsidianTab({
  apiClient,
  obsidianProgress,
  initialNotePath,
  onClearInitialTarget,
  onSendObsidianToChat,
}: {
  apiClient: HubApiClient;
  obsidianProgress: ObsidianIndexProgressPayload | null;
  initialNotePath?: string | null;
  onClearInitialTarget?: () => void;
  onSendObsidianToChat?: (relPath: string, title: string) => void;
}) {
  const queryClient = useQueryClient();

  const statusQuery = useQuery({
    queryKey: ["obsidian-status"],
    queryFn: () => apiClient.getObsidianStatus(),
  });

  const notesQuery = useQuery({
    queryKey: ["obsidian-notes"],
    queryFn: () => apiClient.listObsidianNotes(undefined, 50),
  });

  const [obsidianViewMode, setObsidianViewMode] = useState<"index" | "graph">(
    "index",
  );
  const [graphFolderFilter, setGraphFolderFilter] = useState<string>("__all__");
  const [graphTagFilter, setGraphTagFilter] = useState<string>("");
  const [selectedGraphNodeId, setSelectedGraphNodeId] = useState<string | null>(
    null,
  );

  const graphQuery = useQuery({
    queryKey: ["obsidian-graph"],
    queryFn: () => apiClient.getObsidianGraph(250),
    enabled:
      obsidianViewMode === "graph" ||
      Boolean(statusQuery.data?.vault_configured),
    staleTime: 30_000,
  });

  const [vaultPathInput, setVaultPathInput] = useState("");
  const [embeddingMode, setEmbeddingMode] =
    useState<ObsidianEmbeddingMode>("local_deterministic");
  const [autoReindex, setAutoReindex] = useState(true);
  const [configNotice, setConfigNotice] = useState<string | null>(null);
  const [configError, setConfigError] = useState<string | null>(null);

  const [searchQuery, setSearchQuery] = useState("");
  const [searchMode, setSearchMode] = useState<"hybrid" | "fts" | "vec">(
    "hybrid",
  );
  const [searchTags, setSearchTags] = useState("");
  const [searchFolder, setSearchFolder] = useState("");
  const [searchResults, setSearchResults] = useState<
    ObsidianSearchChunk[] | null
  >(null);
  const [searchModeUsed, setSearchModeUsed] = useState<string | null>(null);

  const [openedNote, setOpenedNote] = useState<ObsidianNoteDetail | null>(null);
  const [noteError, setNoteError] = useState<string | null>(null);
  const [noteLoading, setNoteLoading] = useState(false);
  const [noteEditorMode, setNoteEditorMode] = useState<"view" | "edit">("view");
  const [noteDraftContent, setNoteDraftContent] = useState("");
  const [noteDraftPath, setNoteDraftPath] = useState<string | null>(null);
  const [noteSaveError, setNoteSaveError] = useState<string | null>(null);
  const [techDetailsOpen, setTechDetailsOpen] = useState(false);

  // Sync config inputs when status first loads
  useEffect(() => {
    const s = statusQuery.data;
    if (!s) return;
    setVaultPathInput((prev) => (prev === "" ? (s.vault_path ?? "") : prev));
    setEmbeddingMode(s.embedding_mode);
  }, [statusQuery.data]);

  const startCreateUnresolvedNote = (relPath: string, title?: string) => {
    const normalized = relPath.trim().replace(/\\/g, "/").replace(/^\/+/, "");
    const finalRelPath = normalized.toLowerCase().endsWith(".md")
      ? normalized
      : `${normalized}.md`;
    const baseName =
      title?.trim() ||
      finalRelPath.replace(/\.md$/i, "").split("/").pop() ||
      "Новая заметка";
    setNoteError(null);
    setNoteSaveError(null);
    setOpenedNote(null);
    setNoteDraftPath(finalRelPath);
    setNoteDraftContent(`---\ntags: []\n---\n\n# ${baseName}\n\n`);
    setNoteEditorMode("edit");
  };

  const openNote = async (
    relPath: string,
    initialMode: "view" | "edit" = "view",
  ) => {
    setNoteError(null);
    setNoteSaveError(null);
    setNoteLoading(true);
    try {
      const detail = await apiClient.readObsidianNote(relPath);
      setOpenedNote(detail);
      setNoteDraftPath(null);
      setNoteDraftContent(detail.content);
      setNoteEditorMode(initialMode);
    } catch (err) {
      setNoteError(extractErrorMessage(err));
    } finally {
      setNoteLoading(false);
    }
  };

  useEffect(() => {
    if (!initialNotePath) return;
    void apiClient
      .readObsidianNote(initialNotePath)
      .then((detail) => {
        setOpenedNote(detail);
        setNoteDraftPath(null);
        setNoteDraftContent(detail.content);
        setNoteEditorMode("view");
        setNoteSaveError(null);
        setNoteError(null);
      })
      .catch(() => {
        // If navigated from an unresolved link/node, jump straight into note creator
        const normalized = initialNotePath
          .trim()
          .replace(/\\/g, "/")
          .replace(/^\/+/, "");
        const finalRelPath = normalized.toLowerCase().endsWith(".md")
          ? normalized
          : `${normalized}.md`;
        const heading =
          finalRelPath.replace(/\.md$/i, "").split("/").pop() || "Новая заметка";
        setOpenedNote(null);
        setNoteError(null);
        setNoteSaveError(null);
        setNoteDraftPath(finalRelPath);
        setNoteDraftContent(`---\ntags: []\n---\n\n# ${heading}\n\n`);
        setNoteEditorMode("edit");
      })
      .finally(() => {
        onClearInitialTarget?.();
      });
  }, [apiClient, initialNotePath, onClearInitialTarget]);

  const saveNoteMutation = useMutation({
    mutationFn: ({ path, content }: { path: string; content: string }) =>
      apiClient.saveObsidianNote(path, content),
    onSuccess: (saved) => {
      setNoteSaveError(null);
      setNoteError(null);
      setOpenedNote(saved);
      setNoteDraftPath(null);
      setNoteDraftContent(saved.content);
      setNoteEditorMode("view");
      setSelectedGraphNodeId(saved.rel_path);
      void queryClient.refetchQueries({ queryKey: ["obsidian-graph"] });
      void queryClient.invalidateQueries({ queryKey: ["obsidian-notes"] });
      void queryClient.invalidateQueries({ queryKey: ["obsidian-status"] });
      void queryClient.invalidateQueries({ queryKey: ["home-obsidian-graph"] });
      void queryClient.invalidateQueries({ queryKey: ["home-obsidian-status"] });
    },
    onError: (err) => {
      setNoteSaveError(extractErrorMessage(err));
    },
  });

  const saveConfigMutation = useMutation({
    mutationFn: () =>
      apiClient.updateObsidianConfig({
        vault_path: vaultPathInput.trim(),
        embedding_mode: embeddingMode,
        auto_reindex: autoReindex,
      }),
    onSuccess: (status) => {
      setConfigError(null);
      setConfigNotice(
        `Vault сохранён (${status.notes_count} заметок, ${status.chunks_count} чанков).`,
      );
      void queryClient.invalidateQueries({ queryKey: ["obsidian-status"] });
      void queryClient.invalidateQueries({ queryKey: ["obsidian-notes"] });
      void queryClient.invalidateQueries({ queryKey: ["obsidian-graph"] });
    },
    onError: (err) => {
      setConfigNotice(null);
      setConfigError(extractErrorMessage(err));
    },
  });

  const reindexMutation = useMutation({
    mutationFn: (full: boolean) => apiClient.reindexObsidian(full),
    onSuccess: (res) => {
      setConfigError(null);
      setConfigNotice(
        `Переиндексация завершена: обновлено ${res.indexed_notes}, пропущено ${res.skipped_notes}, удалено ${res.deleted_notes}, всего чанков ${res.total_chunks}.`,
      );
      void queryClient.invalidateQueries({ queryKey: ["obsidian-status"] });
      void queryClient.invalidateQueries({ queryKey: ["obsidian-notes"] });
      void queryClient.invalidateQueries({ queryKey: ["obsidian-graph"] });
    },
    onError: (err) => {
      setConfigNotice(null);
      setConfigError(extractErrorMessage(err));
    },
  });

  const searchMutation = useMutation({
    mutationFn: () =>
      apiClient.searchObsidian({
        query: searchQuery.trim(),
        mode: searchMode,
        tags: searchTags
          .split(",")
          .map((t) => t.trim().replace(/^#/, ""))
          .filter(Boolean),
        folder: searchFolder.trim() || undefined,
        limit: 12,
      }),
    onSuccess: (res) => {
      setSearchResults(res.chunks);
      setSearchModeUsed(res.mode_used);
    },
    onError: (err) => {
      setConfigError(extractErrorMessage(err));
    },
  });

  const status = statusQuery.data;
  const syncState = obsidianProgress?.sync_status ?? status?.sync_status ?? "IDLE";
  const syncLabel =
    syncState === "ERROR"
      ? "Ошибка"
      : syncState === "SCANNING"
        ? "Сканирование..."
        : syncState === "EMBEDDING"
          ? "Индексация..."
          : "Готов";

  const graphFolderOptions = useMemo(() => {
    const folders = graphQuery.data?.stats.folders ?? [];
    return [
      { value: "__all__", label: "Все папки" },
      ...folders.map((folder) => ({ value: folder, label: folder })),
    ];
  }, [graphQuery.data?.stats.folders]);

  const activeNotePath = noteDraftPath ?? openedNote?.rel_path ?? null;
  const isCreatingNewNote = Boolean(
    noteDraftPath && (!openedNote || openedNote.rel_path !== noteDraftPath),
  );
  const isNoteDirty =
    noteEditorMode === "edit" &&
    (isCreatingNewNote || noteDraftContent !== (openedNote?.content ?? ""));
  const activeNoteTitle = isCreatingNewNote
    ? noteDraftPath?.replace(/\.md$/i, "").split("/").pop() || "Новая заметка"
    : (openedNote?.title ?? "Ошибка открытия заметки");

  const renderNoteEditorOrViewer = ({ compactViewer }: { compactViewer: boolean }) => {
    if (noteLoading) {
      return (
        <div className="flex flex-1 flex-col items-center justify-center py-12 text-center text-xs text-hub-textMuted">
          <Loader2 className="mb-2 h-5 w-5 animate-spin text-[#8C4A28]" />
          <span>Загрузка заметки...</span>
        </div>
      );
    }

    if (!activeNotePath) {
      if (noteError) {
        return <div className="mt-3 text-xs text-hub-err">{noteError}</div>;
      }
      return (
        <div className="flex flex-1 flex-col items-center justify-center py-12 text-center">
          <div className="inline-flex h-10 w-10 items-center justify-center rounded-2xl border border-[#B56840]/30 bg-[rgba(181,104,64,0.12)] text-[#8C4A28]">
            <BookOpen className="h-5 w-5" />
          </div>
          <div className="mt-3 text-sm font-semibold text-hub-text">
            Предпросмотр и редактор
          </div>
          <p className="mt-1 max-w-[240px] text-xs leading-relaxed text-hub-textMuted">
            Кликните по узлу на графе, чтобы открыть или отредактировать заметку,
            либо нажмите на незавершённую ссылку для создания.
          </p>
        </div>
      );
    }

    return (
      <div className="flex min-h-0 flex-1 flex-col">
        <div className="shrink-0 border-b border-[#B8A898]/30 pb-3">
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-1.5">
                <h4 className="truncate text-sm font-semibold text-hub-text">
                  {activeNoteTitle}
                </h4>
                {isNoteDirty && (
                  <span className="shrink-0 rounded-full border border-amber-700/30 bg-amber-100/80 px-2 py-0.5 text-[10px] font-medium text-amber-900">
                    Не сохранено
                  </span>
                )}
              </div>
              <div className="mt-0.5 truncate font-mono text-[11px] text-hub-textMuted">
                {activeNotePath}
              </div>
            </div>
            <div className="flex shrink-0 items-center gap-1.5">
              {onSendObsidianToChat && !isCreatingNewNote && openedNote && (
                <button
                  type="button"
                  onClick={() =>
                    onSendObsidianToChat(openedNote.rel_path, openedNote.title)
                  }
                  className="topbar-glass-pill tactile-btn inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-medium text-hub-text"
                >
                  <Send className="h-3 w-3 text-[#7C3B1A]" />
                  <span>В чат</span>
                </button>
              )}
              <button
                type="button"
                onClick={() => {
                  setOpenedNote(null);
                  setNoteError(null);
                  setNoteDraftPath(null);
                  setNoteEditorMode("view");
                  setNoteSaveError(null);
                  setSelectedGraphNodeId(null);
                }}
                aria-label="Закрыть заметку"
                className="topbar-glass-pill tactile-btn rounded-full p-1 text-hub-textMuted hover:text-hub-text"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>

          {/* Sticky Visible Mode Switcher: Просмотр | Редактировать */}
          <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
            <div
              role="tablist"
              aria-label="Режим панели заметки"
              className="glass-segmented inline-flex items-center gap-0.5 rounded-xl p-0.5"
            >
              <button
                type="button"
                role="tab"
                aria-selected={noteEditorMode === "view"}
                onClick={() => setNoteEditorMode("view")}
                className={`tactile-btn inline-flex items-center gap-1 rounded-[9px] px-2.5 py-1 text-[11px] font-medium ${
                  noteEditorMode === "view"
                    ? "glass-segmented-tab-active text-hub-text"
                    : "text-hub-textSecondary hover:text-hub-text"
                }`}
              >
                <Eye className="h-3 w-3 text-[#8C4A28]" />
                <span>Просмотр</span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={noteEditorMode === "edit"}
                onClick={() => {
                  setNoteDraftContent(
                    noteEditorMode === "edit"
                      ? noteDraftContent
                      : (openedNote?.content ?? noteDraftContent),
                  );
                  setNoteSaveError(null);
                  setNoteEditorMode("edit");
                }}
                className={`tactile-btn inline-flex items-center gap-1 rounded-[9px] px-2.5 py-1 text-[11px] font-medium ${
                  noteEditorMode === "edit"
                    ? "glass-segmented-tab-active text-hub-text"
                    : "text-hub-textSecondary hover:text-hub-text"
                }`}
              >
                <Pencil className="h-3 w-3 text-[#8C4A28]" />
                <span>Редактировать</span>
              </button>
            </div>

            {isCreatingNewNote && (
              <span className="rounded-full border border-[#9E522A]/35 bg-[rgba(158,82,42,0.12)] px-2 py-0.5 text-[10px] font-medium text-[#7C3B1A]">
                Создание .md
              </span>
            )}
          </div>
        </div>

        {noteError && (
          <div className="mt-2.5 rounded-xl border border-hub-err/25 bg-hub-errBg px-3 py-2 text-xs text-hub-err">
            {noteError}
          </div>
        )}

        {noteEditorMode === "edit" ? (
          <div className="mt-3 flex min-h-0 flex-1 flex-col gap-2.5">
            <textarea
              value={noteDraftContent}
              onChange={(e) => setNoteDraftContent(e.target.value)}
              onKeyDown={(e) => {
                if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
                  e.preventDefault();
                  if (!saveNoteMutation.isPending) {
                    saveNoteMutation.mutate({
                      path: activeNotePath,
                      content: noteDraftContent,
                    });
                  }
                }
              }}
              aria-label="Редактор Markdown заметки"
              className="glass-input min-h-[260px] w-full flex-1 resize-none rounded-xl p-3.5 font-mono text-xs leading-relaxed text-hub-text"
            />

            {noteSaveError && (
              <div className="rounded-xl border border-hub-err/25 bg-hub-errBg px-3 py-2 text-xs text-hub-err">
                {noteSaveError}
              </div>
            )}

            <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
              <span className="text-[10px] text-hub-textMuted">
                Ctrl+S — сохранить и обновить граф
              </span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => {
                    if (isCreatingNewNote) {
                      setNoteDraftPath(null);
                      setNoteDraftContent("");
                    } else {
                      setNoteDraftContent(openedNote?.content ?? "");
                    }
                    setNoteSaveError(null);
                    setNoteEditorMode("view");
                  }}
                  className="topbar-glass-pill tactile-btn rounded-full px-3 py-1.5 text-xs font-medium text-hub-textSecondary hover:text-hub-text"
                >
                  Отмена
                </button>
                <button
                  type="button"
                  disabled={
                    saveNoteMutation.isPending ||
                    (!isNoteDirty && !isCreatingNewNote)
                  }
                  onClick={() =>
                    saveNoteMutation.mutate({
                      path: activeNotePath,
                      content: noteDraftContent,
                    })
                  }
                  className="btn-amber-glass tactile-btn inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs disabled:cursor-not-allowed disabled:opacity-45"
                >
                  {saveNoteMutation.isPending ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Save className="h-3.5 w-3.5" />
                  )}
                  <span>Сохранить</span>
                </button>
              </div>
            </div>
          </div>
        ) : (
          <>
            {openedNote &&
              (openedNote.tags.length > 0 ||
                openedNote.outgoing_links.length > 0) && (
                <div className="mt-3 flex flex-wrap gap-1.5 text-[11px]">
                  {openedNote.tags.map((tag) => (
                    <button
                      key={tag}
                      type="button"
                      onClick={() => {
                        if (obsidianViewMode === "graph") {
                          setGraphTagFilter(tag);
                        } else {
                          setSearchTags(tag);
                        }
                      }}
                      className="rounded-full border border-[#B56840]/25 bg-[rgba(181,104,64,0.12)] px-2 py-0.5 text-[#8C4A28] transition hover:bg-[rgba(181,104,64,0.22)]"
                    >
                      #{tag}
                    </button>
                  ))}
                  {openedNote.outgoing_links.slice(0, 8).map((link) => (
                    <span
                      key={link}
                      className="rounded-full border border-[#B8A898]/40 bg-[#EAE3DA]/75 px-2 py-0.5 text-[#4A423B]"
                    >
                      [[{link}]]
                    </span>
                  ))}
                </div>
              )}

            <div
              className={`glass-code-surface mt-3 overflow-y-auto rounded-xl p-4 ${
                compactViewer ? "min-h-[260px] flex-1" : "max-h-96"
              }`}
            >
              <MarkdownRenderer
                content={
                  isCreatingNewNote
                    ? noteDraftContent
                    : (openedNote?.content ?? "")
                }
              />
            </div>
          </>
        )}
      </div>
    );
  };

  return (
    <div className="space-y-4">
      {/* Sub-mode Segmented Toggle: Index & Search vs Interactive Graph */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div
          role="tablist"
          aria-label="Режим работы с Obsidian RAG"
          className="glass-segmented inline-flex items-center gap-1 rounded-2xl p-1"
        >
          <button
            type="button"
            role="tab"
            aria-selected={obsidianViewMode === "index"}
            onClick={() => setObsidianViewMode("index")}
            className={`tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3.5 py-1.5 text-xs font-medium ${
              obsidianViewMode === "index"
                ? "glass-segmented-tab-active text-hub-text"
                : "text-hub-textSecondary hover:text-hub-text"
            }`}
          >
            <Database className="h-3.5 w-3.5 text-[#8C4A28]" />
            <span>Индекс и поиск</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={obsidianViewMode === "graph"}
            onClick={() => setObsidianViewMode("graph")}
            className={`tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3.5 py-1.5 text-xs font-medium ${
              obsidianViewMode === "graph"
                ? "glass-segmented-tab-active text-hub-text"
                : "text-hub-textSecondary hover:text-hub-text"
            }`}
          >
            <Sparkles className="h-3.5 w-3.5 text-[#8C4A28]" />
            <span>Граф связей</span>
            {graphQuery.data?.vault_configured && (
              <span className="tabular-nums rounded-full border border-[#B56840]/30 bg-[rgba(181,104,64,0.12)] px-1.5 py-0.5 text-[10px] font-semibold text-[#8C4A28]">
                {graphQuery.data.stats.total_nodes}
              </span>
            )}
          </button>
        </div>

        {obsidianViewMode === "graph" && graphQuery.data?.vault_configured && (
          <div className="tabular-nums flex items-center gap-2 text-[11px] text-hub-textMuted">
            <span>
              Узлов: <strong className="text-hub-text">{graphQuery.data.stats.total_nodes}</strong>
            </span>
            <span>·</span>
            <span>
              Связей: <strong className="text-hub-text">{graphQuery.data.stats.total_edges}</strong>
            </span>
          </div>
        )}
      </div>

      {obsidianViewMode === "graph" ? (
        <div className="view-enter motion-stagger grid grid-cols-1 gap-4 lg:grid-cols-12">
          {/* Interactive Full Graph Area */}
          <section className="glass-inner-card flex flex-col gap-3 rounded-[20px] p-4 lg:col-span-8">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <GlassSelect
                  ariaLabel="Фильтр графа по папке"
                  size="sm"
                  value={graphFolderFilter}
                  onChange={setGraphFolderFilter}
                  options={graphFolderOptions}
                  className="min-w-[160px]"
                />
                <input
                  type="text"
                  value={graphTagFilter}
                  onChange={(e) => setGraphTagFilter(e.target.value)}
                  placeholder="Фильтр по #тегу…"
                  aria-label="Фильтр графа по тегу"
                  className="glass-input w-44 rounded-xl px-3 py-1.5 text-xs placeholder:text-hub-textMuted"
                />
              </div>

              <div className="flex items-center gap-2">
                {graphQuery.data?.vault_configured && (
                  <button
                    type="button"
                    onClick={() =>
                      startCreateUnresolvedNote(
                        `Note-${new Date().toISOString().slice(0, 10)}.md`,
                        "Новая заметка",
                      )
                    }
                    className="topbar-glass-pill tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-medium text-[#7C3B1A]"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    <span>Новая заметка</span>
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => void graphQuery.refetch()}
                  className="topbar-glass-pill tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-medium text-hub-text"
                >
                  <RefreshCw
                    className={`h-3.5 w-3.5 text-[#8C4A28] ${
                      graphQuery.isFetching ? "animate-spin" : ""
                    }`}
                  />
                  <span>Обновить</span>
                </button>
              </div>
            </div>

            <ObsidianGraphCanvas
              graph={graphQuery.data}
              isLoading={graphQuery.isFetching}
              folderFilter={
                graphFolderFilter === "__all__" ? "" : graphFolderFilter
              }
              tagFilter={graphTagFilter}
              selectedNodeId={selectedGraphNodeId}
              onSelectNode={(node) => {
                setSelectedGraphNodeId(node?.id ?? null);
                if (!node) return;
                if (node.unresolved) {
                  if (graphQuery.data?.vault_configured) {
                    startCreateUnresolvedNote(node.path, node.title);
                  }
                } else if (graphQuery.data?.vault_configured) {
                  void openNote(node.path, "view");
                }
              }}
              onOpenNote={(relPath) => void openNote(relPath, "view")}
              onEditNote={(relPath) => void openNote(relPath, "edit")}
              onCreateNote={(relPath, title) =>
                startCreateUnresolvedNote(relPath, title)
              }
              onSendToChat={onSendObsidianToChat}
              onConfigureVault={() => setObsidianViewMode("index")}
              className="h-[540px] w-full"
            />
          </section>

          {/* Side Note Preview & Editor Panel in Graph Mode */}
          <aside className="glass-inner-card flex min-h-[540px] max-h-[660px] flex-col overflow-hidden rounded-[20px] p-5 lg:col-span-4">
            {renderNoteEditorOrViewer({ compactViewer: true })}
          </aside>
        </div>
      ) : (
        <div className="view-enter motion-stagger grid grid-cols-1 gap-4 lg:grid-cols-12">
      {/* Left Column: Config + Status + Notes List */}
      <div className="space-y-4 lg:col-span-5">
        <section className="glass-inner-card rounded-[20px] p-5">
          <div className="flex items-center justify-between gap-2">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-hub-text">
              <Database className="h-4 w-4 text-[#8C4A28]" />
              <span>Obsidian Vault и индекс</span>
            </h3>
            <span
              title={`Статус индексатора: ${syncState}`}
              className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${
                syncState === "ERROR"
                  ? "border-hub-err/25 bg-hub-errBg text-hub-err"
                  : syncState === "SCANNING" || syncState === "EMBEDDING"
                    ? "border-[#B56840]/30 bg-[rgba(181,104,64,0.14)] text-[#8C4A28]"
                    : "border-hub-ok/25 bg-hub-okBg text-hub-ok"
              }`}
            >
              {syncLabel}
            </span>
          </div>

          <div className="mt-3.5 space-y-3 text-xs">
            <div>
              <label className="mb-1 block text-[11px] font-medium text-hub-textSecondary">
                Путь к Obsidian Vault
              </label>
              <input
                type="text"
                value={vaultPathInput}
                onChange={(e) => setVaultPathInput(e.target.value)}
                placeholder="C:\Users\...\ObsidianVault или f:\vault"
                className="glass-input w-full rounded-xl px-3 py-1.5 font-mono text-xs placeholder:text-hub-textMuted"
              />
            </div>

            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-[11px] font-medium text-hub-textSecondary">
                  Режим индексации
                </label>
                <GlassSelect
                  ariaLabel="Режим индексации Obsidian"
                  size="sm"
                  value={embeddingMode}
                  onChange={setEmbeddingMode}
                  options={EMBEDDING_MODE_OPTIONS}
                  className="w-full"
                />
              </div>
              <div className="flex items-end pb-1">
                <GlassCheckbox
                  checked={autoReindex}
                  onChange={setAutoReindex}
                  label="Автоиндексация"
                />
              </div>
            </div>

            <div className="flex flex-wrap gap-2 pt-1">
              <button
                type="button"
                disabled={!vaultPathInput.trim() || saveConfigMutation.isPending}
                onClick={() => saveConfigMutation.mutate()}
                className="btn-amber-glass tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3.5 py-1.5 text-xs disabled:cursor-not-allowed disabled:opacity-45"
              >
                {saveConfigMutation.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Save className="h-3.5 w-3.5" />
                )}
                <span>Сохранить Vault</span>
              </button>

              <button
                type="button"
                disabled={!status?.vault_configured || reindexMutation.isPending}
                onClick={() => reindexMutation.mutate(false)}
                className="topbar-glass-pill tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-medium text-hub-text disabled:cursor-not-allowed disabled:opacity-45"
              >
                <RefreshCw
                  className={`h-3.5 w-3.5 text-[#8C4A28] ${
                    reindexMutation.isPending ? "animate-spin" : ""
                  }`}
                />
                <span>Переиндексировать</span>
              </button>

              <button
                type="button"
                disabled={!status?.vault_configured || reindexMutation.isPending}
                onClick={() => reindexMutation.mutate(true)}
                className="topbar-glass-pill tactile-btn inline-flex items-center gap-1 rounded-xl px-2.5 py-1.5 text-xs text-hub-textSecondary hover:text-hub-text disabled:cursor-not-allowed disabled:opacity-45"
              >
                <span>Полный сброс</span>
              </button>
            </div>
          </div>

          {/* Clean Index Summary + Collapsible Technical Details */}
          {status && (
            <div className="glass-code-surface mt-3.5 rounded-xl p-3 text-xs">
              <div className="grid grid-cols-3 gap-2">
                <div>
                  <div className="text-[11px] text-hub-textMuted">Заметок</div>
                  <div className="tabular-nums font-semibold text-hub-text">
                    {status.notes_count}
                  </div>
                </div>
                <div>
                  <div className="text-[11px] text-hub-textMuted">Фрагментов</div>
                  <div className="tabular-nums font-semibold text-hub-text">
                    {status.chunks_count}
                  </div>
                </div>
                <div className="truncate">
                  <div className="text-[11px] text-hub-textMuted">Обновлён</div>
                  <div className="tabular-nums font-medium text-hub-text">
                    {status.last_indexed_at
                      ? new Date(status.last_indexed_at).toLocaleTimeString("ru-RU")
                      : "—"}
                  </div>
                </div>
              </div>

              {obsidianProgress &&
                obsidianProgress.total_notes > 0 &&
                (syncState === "SCANNING" || syncState === "EMBEDDING") && (
                  <div className="mt-2 flex justify-between border-t border-[#B8A898]/25 pt-2 text-[11px] text-[#8C4A28]">
                    <span className="tabular-nums">
                      Прогресс: {obsidianProgress.indexed_notes}/
                      {obsidianProgress.total_notes}
                    </span>
                    {obsidianProgress.last_note_path && (
                      <span className="max-w-[180px] truncate font-mono">
                        {obsidianProgress.last_note_path}
                      </span>
                    )}
                  </div>
                )}

              <button
                type="button"
                onClick={() => setTechDetailsOpen((prev) => !prev)}
                aria-expanded={techDetailsOpen}
                className="mt-2 inline-flex items-center gap-1 text-[11px] font-medium text-hub-textMuted transition hover:text-hub-text"
              >
                <span>Технические детали</span>
                {techDetailsOpen ? (
                  <ChevronUp className="h-3 w-3" />
                ) : (
                  <ChevronDown className="h-3 w-3" />
                )}
              </button>

              <div
                className="glass-accordion"
                data-open={techDetailsOpen ? "true" : "false"}
                aria-hidden={!techDetailsOpen}
              >
                <div className="glass-accordion-inner overflow-hidden">
                  <div className="mt-2 grid grid-cols-2 gap-1.5 border-t border-[#B8A898]/25 pt-2 font-mono text-[11px] text-hub-textSecondary">
                    <div>
                      Watcher:{" "}
                      <span className={status.watcher_active ? "text-hub-ok" : "text-hub-textMuted"}>
                        {status.watcher_active ? "активен" : "выключен"}
                      </span>
                    </div>
                    <div>
                      sqlite-vec:{" "}
                      <span className={status.sqlite_vec_available ? "text-hub-ok" : "text-hub-warn"}>
                        {status.sqlite_vec_available
                          ? `ok (${status.embedding_dim}d)`
                          : "fallback"}
                      </span>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          )}

          {configNotice && (
            <div className="mt-2.5 rounded-xl border border-hub-ok/25 bg-hub-okBg px-3 py-2 text-xs text-hub-ok">
              {configNotice}
            </div>
          )}
          {(configError || status?.last_error) && (
            <div className="mt-2.5 rounded-xl border border-hub-err/25 bg-hub-errBg px-3 py-2 text-xs text-hub-err">
              {configError ?? status?.last_error}
            </div>
          )}
        </section>

        {/* Indexed Notes Browser */}
        <section className="glass-inner-card rounded-[20px] p-5">
          <div className="mb-2.5 flex items-center justify-between">
            <h4 className="text-xs font-semibold uppercase tracking-wide text-hub-textMuted">
              Индексированные заметки ({notesQuery.data?.length ?? 0})
            </h4>
          </div>
          <div className="max-h-72 space-y-1.5 overflow-y-auto pr-1">
            {(notesQuery.data ?? []).map((note) => (
              <button
                key={note.id}
                type="button"
                onClick={() => void openNote(note.rel_path)}
                className={`w-full rounded-xl border px-3 py-2 text-left text-xs transition ${
                  openedNote?.rel_path === note.rel_path
                    ? "border-[#B56840]/60 bg-[rgba(181,104,64,0.12)] ring-1 ring-[#B56840]/20"
                    : "border-transparent bg-white/35 hover:border-[#B8A898]/45 hover:bg-white/60"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate font-medium text-hub-text">
                    {note.title || note.rel_path}
                  </span>
                  <span className="tabular-nums shrink-0 text-[10px] text-hub-textMuted">
                    {note.word_count} сл.
                  </span>
                </div>
                <div className="mt-0.5 truncate font-mono text-[10px] text-hub-textMuted">
                  {note.rel_path}
                </div>
                {note.tags.length > 0 && (
                  <div className="mt-1.5 flex flex-wrap gap-1">
                    {note.tags.slice(0, 4).map((tag) => (
                      <span
                        key={tag}
                        className="rounded-full border border-[#B56840]/25 bg-[rgba(181,104,64,0.12)] px-2 py-0.5 text-[10px] font-medium text-[#8C4A28]"
                      >
                        #{tag}
                      </span>
                    ))}
                  </div>
                )}
              </button>
            ))}
            {notesQuery.data?.length === 0 && (
              <div className="py-6 text-center text-xs text-hub-textMuted">
                Заметки ещё не проиндексированы. Укажите Vault выше и нажмите
                «Сохранить Vault».
              </div>
            )}
          </div>
        </section>
      </div>

      {/* Right Column: Search & Note Reader */}
      <div className="space-y-4 lg:col-span-7">
        <section className="glass-inner-card rounded-[20px] p-5">
          <div className="flex items-center justify-between gap-2">
            <h3
              title="Гибридный поиск RRF объединяет полнотекст FTS5 и векторное сходство sqlite-vec"
              className="flex items-center gap-2 text-sm font-semibold text-hub-text"
            >
              <Search className="h-4 w-4 text-[#8C4A28]" />
              <span>Поиск по заметкам</span>
            </h3>
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (searchQuery.trim()) searchMutation.mutate();
            }}
            className="mt-3 space-y-2.5"
          >
            <div className="flex flex-wrap gap-2">
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Запрос к базе знаний (например: архитектура, прокси, RAG)..."
                className="glass-input min-w-[220px] flex-1 rounded-xl px-3 py-1.5 text-xs placeholder:text-hub-textMuted"
              />
              <GlassSelect
                ariaLabel="Режим поиска по заметкам"
                size="sm"
                align="right"
                value={searchMode}
                onChange={setSearchMode}
                options={SEARCH_MODE_OPTIONS}
                className="min-w-[138px]"
              />
              <button
                type="submit"
                disabled={!searchQuery.trim() || searchMutation.isPending}
                className="btn-amber-glass tactile-btn inline-flex items-center gap-1.5 rounded-xl px-4 py-1.5 text-xs disabled:cursor-not-allowed disabled:opacity-45"
              >
                {searchMutation.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Search className="h-3.5 w-3.5" />
                )}
                <span>Поиск</span>
              </button>
            </div>

            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <input
                type="text"
                value={searchTags}
                onChange={(e) => setSearchTags(e.target.value)}
                placeholder="Фильтр тегов (через запятую)"
                className="glass-input rounded-xl px-3 py-1.5 text-[11px] placeholder:text-hub-textMuted"
              />
              <input
                type="text"
                value={searchFolder}
                onChange={(e) => setSearchFolder(e.target.value)}
                placeholder="Папка (например: Architecture)"
                className="glass-input rounded-xl px-3 py-1.5 text-[11px] placeholder:text-hub-textMuted"
              />
            </div>
          </form>

          {searchResults && (
            <div className="mt-4 space-y-2.5">
              <div className="flex items-center justify-between text-[11px] text-hub-textMuted">
                <span title={searchModeUsed ? `Режим ранжирования: ${searchModeUsed}` : undefined}>
                  Найдено фрагментов: {searchResults.length}
                </span>
              </div>

              {searchResults.length === 0 ? (
                <div className="glass-code-surface rounded-xl p-4 text-center text-xs text-hub-textMuted">
                  Совпадений не найдено. Попробуйте другой запрос или режим
                  поиска.
                </div>
              ) : (
                <div className="max-h-80 space-y-2 overflow-y-auto pr-1">
                  {searchResults.map((chunk) => (
                    <div
                      key={chunk.chunk_id}
                      className="glass-code-surface rounded-xl p-3 text-xs"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <button
                          type="button"
                          onClick={() => void openNote(chunk.rel_path)}
                          className="inline-flex items-center gap-1.5 font-semibold text-[#8C4A28] hover:underline"
                        >
                          <BookOpen className="h-3.5 w-3.5" />
                          <span>{chunk.citation}</span>
                        </button>
                        <span
                          title={`RRF: ${chunk.rrf_score.toFixed(4)}${chunk.fts_rank != null ? ` · FTS #${chunk.fts_rank}` : ""}${chunk.vec_rank != null ? ` · Vec #${chunk.vec_rank}` : ""}`}
                          className="tabular-nums rounded-full border border-[#B56840]/25 bg-[rgba(181,104,64,0.12)] px-2 py-0.5 font-mono text-[10px] font-medium text-[#8C4A28]"
                        >
                          {Math.min(99, Math.round(chunk.rrf_score * 1000))}%
                        </span>
                      </div>
                      <p className="mt-1.5 whitespace-pre-wrap text-xs leading-relaxed text-hub-textSecondary">
                        {chunk.content}
                      </p>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </section>

        {/* Note Reader & Editor Panel */}
        {(openedNote || noteDraftPath || noteError) && (
          <section className="glass-inner-card rounded-[20px] p-5">
            {renderNoteEditorOrViewer({ compactViewer: false })}
          </section>
        )}
      </div>
        </div>
      )}
    </div>
  );
}

// ============================================================================
// Tab 2: Skills (.agents/skills/)
// ============================================================================
function SkillsTab({
  apiClient,
  initialSkillName,
  onClearInitialTarget,
}: {
  apiClient: HubApiClient;
  initialSkillName?: string | null;
  onClearInitialTarget?: () => void;
}) {
  const queryClient = useQueryClient();
  const skillsQuery = useQuery({
    queryKey: ["skills"],
    queryFn: () => apiClient.listSkills(),
  });

  const [selectedName, setSelectedName] = useState<string | null>(null);
  const [filterText, setFilterText] = useState("");
  const [editorContent, setEditorContent] = useState("");
  const [dirty, setDirty] = useState(false);
  const [skillMessage, setSkillMessage] = useState<string | null>(null);
  const [skillError, setSkillError] = useState<string | null>(null);

  const [selectedRefPath, setSelectedRefPath] = useState<string | null>(null);
  const [refContent, setRefContent] = useState<string | null>(null);

  const [creating, setCreating] = useState(false);
  const [newName, setNewName] = useState("");
  const [newDesc, setNewDesc] = useState("");
  const [newTriggers, setNewTriggers] = useState("");
  const [newMarkdown, setNewMarkdown] = useState("");

  useEffect(() => {
    if (initialSkillName) {
      setSelectedName(initialSkillName);
      setCreating(false);
      onClearInitialTarget?.();
    } else if (!selectedName && skillsQuery.data && skillsQuery.data.length > 0) {
      setSelectedName(skillsQuery.data[0].name);
    }
  }, [initialSkillName, onClearInitialTarget, selectedName, skillsQuery.data]);

  const detailQuery = useQuery({
    queryKey: ["skill-detail", selectedName],
    queryFn: () => apiClient.getSkill(selectedName!),
    enabled: Boolean(selectedName),
  });

  useEffect(() => {
    if (detailQuery.data) {
      setEditorContent(detailQuery.data.markdown_content);
      setDirty(false);
      setSelectedRefPath(null);
      setRefContent(null);
    }
  }, [detailQuery.data]);

  const saveSkillMutation = useMutation({
    mutationFn: () => apiClient.putSkill(selectedName!, editorContent),
    onSuccess: (updated: SkillDetail) => {
      setDirty(false);
      setSkillError(null);
      setSkillMessage(`Скилл «${updated.header.name}» сохранён.`);
      void queryClient.invalidateQueries({ queryKey: ["skills"] });
      void queryClient.invalidateQueries({
        queryKey: ["skill-detail", selectedName],
      });
    },
    onError: (err) => {
      setSkillMessage(null);
      setSkillError(extractErrorMessage(err));
    },
  });

  const startCreateSkill = async () => {
    setCreating(true);
    setSkillError(null);
    setSkillMessage(null);
    setNewName("");
    setNewDesc("");
    setNewTriggers("");
    try {
      const tpl = await apiClient.getSkillTemplate();
      setNewMarkdown(tpl.markdown_content);
    } catch {
      setNewMarkdown(
        "---\nname: my-new-skill\ndescription: Описание скилла\nversion: 0.1.0\ntriggers:\n  - example\n---\n\n# Инструкции\n\nОпишите шаги выполнения.\n",
      );
    }
  };

  const createSkillMutation = useMutation({
    mutationFn: () =>
      apiClient.createSkill({
        name: newName.trim(),
        description: newDesc.trim(),
        triggers: newTriggers
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean),
        markdown_content: newMarkdown.trim() ? newMarkdown : undefined,
      }),
    onSuccess: (created) => {
      setCreating(false);
      setSelectedName(created.header.name);
      setSkillError(null);
      setSkillMessage(`Создан новый скилл «${created.header.name}».`);
      void queryClient.invalidateQueries({ queryKey: ["skills"] });
    },
    onError: (err) => {
      setSkillMessage(null);
      setSkillError(extractErrorMessage(err));
    },
  });

  const openReference = async (relPath: string) => {
    if (!selectedName) return;
    setSelectedRefPath(relPath);
    try {
      const res = await apiClient.readSkillReference(selectedName, relPath);
      setRefContent(res.content);
    } catch (err) {
      setRefContent(`Ошибка загрузки файла: ${extractErrorMessage(err)}`);
    }
  };

  const filteredSkills = useMemo(() => {
    const q = filterText.trim().toLowerCase();
    const list = skillsQuery.data ?? [];
    if (!q) return list;
    return list.filter(
      (s) =>
        s.name.toLowerCase().includes(q) ||
        s.description.toLowerCase().includes(q) ||
        s.triggers.some((t) => t.toLowerCase().includes(q)),
    );
  }, [filterText, skillsQuery.data]);

  const detail = detailQuery.data;

  return (
    <div className="motion-stagger grid grid-cols-1 gap-4 lg:grid-cols-12">
      {/* Left: Skills List */}
      <div className="space-y-3 lg:col-span-4">
        <div className="glass-inner-card rounded-[20px] p-5">
          <div className="flex items-center justify-between gap-2">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-hub-text">
              <Sparkles className="h-4 w-4 text-[#8C4A28]" />
              <span>Скиллы ({skillsQuery.data?.length ?? 0})</span>
            </h3>
            <button
              type="button"
              onClick={() => void startCreateSkill()}
              className="btn-amber-glass tactile-btn inline-flex items-center gap-1 rounded-xl px-3 py-1.5 text-[11px]"
            >
              <Plus className="h-3.5 w-3.5" />
              <span>Новый</span>
            </button>
          </div>

          <input
            type="text"
            value={filterText}
            onChange={(e) => setFilterText(e.target.value)}
            placeholder="Фильтр по имени или триггеру..."
            className="glass-input mt-3 w-full rounded-xl px-3 py-1.5 text-xs placeholder:text-hub-textMuted"
          />

          <div className="mt-3 max-h-[520px] space-y-1.5 overflow-y-auto pr-1">
            {filteredSkills.map((skill) => (
              <button
                key={skill.id}
                type="button"
                onClick={() => {
                  setCreating(false);
                  setSelectedName(skill.name);
                  setSkillMessage(null);
                  setSkillError(null);
                }}
                className={`w-full rounded-xl border px-3 py-2.5 text-left text-xs transition ${
                  !creating && selectedName === skill.name
                    ? "border-[#B56840]/60 bg-[rgba(181,104,64,0.12)] ring-1 ring-[#B56840]/25"
                    : "border-transparent bg-white/35 hover:border-[#B8A898]/45 hover:bg-white/60"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate font-semibold text-hub-text">
                    {skill.name}
                  </span>
                  <span className="shrink-0 rounded-full border border-[#B8A898]/35 bg-[#EAE3DA]/75 px-2 py-0.5 text-[10px] text-hub-textSecondary">
                    {skill.source}
                  </span>
                </div>
                <p className="mt-1 line-clamp-2 text-[11px] leading-relaxed text-hub-textSecondary">
                  {skill.description}
                </p>
                {(skill.is_meta_skill || skill.has_references) && (
                  <div className="mt-1.5 flex flex-wrap gap-1">
                    {skill.is_meta_skill && (
                      <span className="rounded-full border border-[#B56840]/30 bg-[rgba(181,104,64,0.12)] px-2 py-0.5 text-[10px] font-medium text-[#8C4A28]">
                        meta-skill
                      </span>
                    )}
                    {skill.has_references && (
                      <span className="rounded-full border border-[#B8A898]/40 bg-[#EAE3DA]/75 px-2 py-0.5 text-[10px] font-medium text-hub-textSecondary">
                        references
                      </span>
                    )}
                  </div>
                )}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Right: Editor or Create Form */}
      <div className="lg:col-span-8">
        {skillMessage && (
          <div className="mb-3 rounded-xl border border-hub-ok/25 bg-hub-okBg px-3.5 py-2 text-xs text-hub-ok">
            {skillMessage}
          </div>
        )}
        {skillError && (
          <div className="mb-3 rounded-xl border border-hub-err/25 bg-hub-errBg px-3.5 py-2 text-xs text-hub-err">
            {skillError}
          </div>
        )}

        {creating ? (
          <section className="glass-inner-card rounded-[20px] p-5">
            <div className="flex items-center justify-between border-b border-[#B8A898]/30 pb-3">
              <h3 className="text-sm font-semibold text-hub-text">
                Создание нового скилла из шаблона
              </h3>
              <button
                type="button"
                onClick={() => setCreating(false)}
                className="topbar-glass-pill tactile-btn rounded-xl px-2.5 py-1 text-xs text-hub-textSecondary hover:text-hub-text"
              >
                Отмена
              </button>
            </div>

            <div className="mt-3.5 space-y-3 text-xs">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-[11px] font-medium text-hub-textSecondary">
                    Имя скилла (slug)
                  </label>
                  <input
                    type="text"
                    value={newName}
                    onChange={(e) => setNewName(e.target.value)}
                    placeholder="code-audit-helper"
                    className="glass-input w-full rounded-xl px-3 py-1.5 font-mono text-xs"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[11px] font-medium text-hub-textSecondary">
                    Триггеры (через запятую)
                  </label>
                  <input
                    type="text"
                    value={newTriggers}
                    onChange={(e) => setNewTriggers(e.target.value)}
                    placeholder="audit, security, review"
                    className="glass-input w-full rounded-xl px-3 py-1.5 text-xs"
                  />
                </div>
              </div>

              <div>
                <label className="mb-1 block text-[11px] font-medium text-hub-textSecondary">
                  Краткое описание (для автоподбора)
                </label>
                <input
                  type="text"
                  value={newDesc}
                  onChange={(e) => setNewDesc(e.target.value)}
                  placeholder="Автоматический аудит архитектуры и границ модулей"
                  className="glass-input w-full rounded-xl px-3 py-1.5 text-xs"
                />
              </div>

              <div>
                <label className="mb-1 block text-[11px] font-medium text-hub-textSecondary">
                  Содержимое SKILL.md
                </label>
                <textarea
                  rows={14}
                  value={newMarkdown}
                  onChange={(e) => setNewMarkdown(e.target.value)}
                  className="glass-input w-full rounded-xl p-3 font-mono text-xs leading-relaxed"
                />
              </div>

              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setCreating(false)}
                  className="topbar-glass-pill tactile-btn rounded-xl px-3 py-1.5 text-xs text-hub-textSecondary hover:text-hub-text"
                >
                  Отмена
                </button>
                <button
                  type="button"
                  disabled={
                    !newName.trim() ||
                    !newDesc.trim() ||
                    createSkillMutation.isPending
                  }
                  onClick={() => createSkillMutation.mutate()}
                  className="btn-amber-glass tactile-btn inline-flex items-center gap-1.5 rounded-xl px-4 py-1.5 text-xs disabled:cursor-not-allowed disabled:opacity-45"
                >
                  {createSkillMutation.isPending ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Plus className="h-3.5 w-3.5" />
                  )}
                  <span>Создать скилл</span>
                </button>
              </div>
            </div>
          </section>
        ) : detail ? (
          <section className="glass-inner-card space-y-4 rounded-[20px] p-5">
            <div className="flex flex-wrap items-start justify-between gap-2 border-b border-[#B8A898]/30 pb-3">
              <div>
                <div className="flex items-center gap-2">
                  <h3 className="text-base font-semibold text-hub-text">
                    {detail.header.name}
                  </h3>
                  <span
                    title={`Файл: ${detail.header.file_path}`}
                    className="rounded-full border border-[#B8A898]/40 bg-[#EAE3DA]/75 px-2.5 py-0.5 text-[11px] font-medium text-hub-textSecondary"
                  >
                    v{detail.header.version}
                  </span>
                </div>
                <p className="mt-1 text-xs text-hub-textSecondary">
                  {detail.header.description}
                </p>
              </div>

              <button
                type="button"
                disabled={!dirty || saveSkillMutation.isPending}
                onClick={() => saveSkillMutation.mutate()}
                className="btn-amber-glass tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3.5 py-1.5 text-xs disabled:cursor-not-allowed disabled:opacity-45"
              >
                {saveSkillMutation.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Save className="h-3.5 w-3.5" />
                )}
                <span>{dirty ? "Сохранить SKILL.md*" : "Сохранено"}</span>
              </button>
            </div>

            {/* Progressive Disclosure Reference & Script Files */}
            {(detail.references.length > 0 || detail.scripts.length > 0) && (
              <div className="glass-code-surface space-y-2 rounded-xl p-3">
                <div className="text-[11px] font-medium text-hub-textSecondary">
                  Вложенные ресурсы и скрипты скилла:
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {detail.references.map((refPath) => (
                    <button
                      key={refPath}
                      type="button"
                      onClick={() => void openReference(refPath)}
                      className={`tactile-btn rounded-lg border px-2.5 py-1 text-[11px] ${
                        selectedRefPath === refPath
                          ? "border-[#B56840]/60 bg-[rgba(181,104,64,0.14)] font-medium text-[#8C4A28]"
                          : "border-[#B8A898]/40 bg-white/55 text-hub-textSecondary hover:border-[#B56840]/45 hover:text-hub-text"
                      }`}
                    >
                      {refPath}
                    </button>
                  ))}
                  {detail.scripts.map((sc) => (
                    <span
                      key={sc}
                      className="rounded-lg border border-[#B8A898]/35 bg-[#EAE3DA]/70 px-2.5 py-1 font-mono text-[11px] text-hub-textSecondary"
                    >
                      script: {sc}
                    </span>
                  ))}
                </div>

                {selectedRefPath && refContent !== null && (
                  <div className="mt-2 rounded-xl border border-[#B8A898]/35 bg-white/70 p-3">
                    <div className="mb-2 flex items-center justify-between text-[11px] font-medium text-[#8C4A28]">
                      <span className="font-mono">{selectedRefPath}</span>
                      <button
                        type="button"
                        onClick={() => {
                          setSelectedRefPath(null);
                          setRefContent(null);
                        }}
                        className="text-hub-textMuted hover:text-hub-text"
                      >
                        Скрыть
                      </button>
                    </div>
                    <pre className="max-h-60 overflow-auto whitespace-pre-wrap font-mono text-xs leading-relaxed text-hub-text">
                      {refContent}
                    </pre>
                  </div>
                )}
              </div>
            )}

            <div>
              <label className="mb-1.5 block text-[11px] font-medium text-hub-textSecondary">
                Редактор SKILL.md
              </label>
              <textarea
                rows={18}
                value={editorContent}
                onChange={(e) => {
                  setEditorContent(e.target.value);
                  setDirty(true);
                }}
                className="glass-input w-full rounded-xl p-3.5 font-mono text-xs leading-relaxed text-hub-text"
              />
            </div>
          </section>
        ) : (
          <div className="glass-inner-card rounded-[20px] p-8 text-center text-xs text-hub-textMuted">
            Выберите скилл слева или создайте новый.
          </div>
        )}
      </div>
    </div>
  );
}

// ============================================================================
// Tab 3: Projects & AGENTS.md
// ============================================================================
function ProjectsTab({
  apiClient,
  initialFilePath,
  onClearInitialTarget,
}: {
  apiClient: HubApiClient;
  initialFilePath?: string | null;
  onClearInitialTarget?: () => void;
}) {
  const queryClient = useQueryClient();

  const projectsQuery = useQuery({
    queryKey: ["projects"],
    queryFn: () => apiClient.listProjects(),
  });

  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(
    null,
  );
  const [nameInput, setNameInput] = useState("");
  const [pathInput, setPathInput] = useState("");
  const [branchInput, setBranchInput] = useState("main");
  const [projectError, setProjectError] = useState<string | null>(null);
  const [projectNotice, setProjectNotice] = useState<string | null>(null);

  const [fileFilter, setFileFilter] = useState("");
  const [openedFilePath, setOpenedFilePath] = useState<string | null>(null);

  const projects = useMemo(() => projectsQuery.data ?? [], [projectsQuery.data]);
  const activeProject = projects.find((p) => p.is_active) ?? null;
  const effectiveProjectId =
    selectedProjectId ?? activeProject?.id ?? projects[0]?.id ?? null;

  useEffect(() => {
    if (initialFilePath && effectiveProjectId) {
      setOpenedFilePath(initialFilePath);
      onClearInitialTarget?.();
    }
  }, [effectiveProjectId, initialFilePath, onClearInitialTarget]);

  const agentsMdQuery = useQuery({
    queryKey: ["project-agents-md", effectiveProjectId],
    queryFn: () => apiClient.getProjectAgentsMd(effectiveProjectId!),
    enabled: Boolean(effectiveProjectId),
  });

  const filesQuery = useQuery({
    queryKey: ["project-files", effectiveProjectId, fileFilter],
    queryFn: () =>
      apiClient.listProjectFiles(effectiveProjectId!, fileFilter, 60),
    enabled: Boolean(effectiveProjectId),
  });

  const fileContentQuery = useQuery({
    queryKey: ["project-file-content", effectiveProjectId, openedFilePath],
    queryFn: () => apiClient.readProjectFile(effectiveProjectId!, openedFilePath!),
    enabled: Boolean(effectiveProjectId && openedFilePath),
  });

  const createProjectMutation = useMutation({
    mutationFn: () =>
      apiClient.createProject({
        name: nameInput.trim(),
        root_path: pathInput.trim(),
        default_branch: branchInput.trim() || "main",
      }),
    onSuccess: (created: Project) => {
      setNameInput("");
      setPathInput("");
      setSelectedProjectId(created.id);
      setProjectError(null);
      setProjectNotice(`Проект «${created.name}» зарегистрирован.`);
      void queryClient.invalidateQueries({ queryKey: ["projects"] });
    },
    onError: (err) => {
      setProjectNotice(null);
      setProjectError(extractErrorMessage(err));
    },
  });

  const activateMutation = useMutation({
    mutationFn: (id: string) => apiClient.activateProject(id),
    onSuccess: (proj) => {
      setSelectedProjectId(proj.id);
      setProjectError(null);
      setProjectNotice(`Проект «${proj.name}» активирован для чата и MCP.`);
      void queryClient.invalidateQueries({ queryKey: ["projects"] });
    },
    onError: (err) => {
      setProjectNotice(null);
      setProjectError(extractErrorMessage(err));
    },
  });

  return (
    <div className="motion-stagger grid grid-cols-1 gap-4 lg:grid-cols-12">
      {/* Left: Register + List */}
      <div className="space-y-4 lg:col-span-5">
        <section className="glass-inner-card rounded-[20px] p-5">
          <h3 className="flex items-center gap-2 text-sm font-semibold text-hub-text">
            <FolderGit2 className="h-4 w-4 text-[#8C4A28]" />
            <span>Добавить проект</span>
          </h3>
          <div className="mt-3 space-y-2 text-xs">
            <input
              type="text"
              value={nameInput}
              onChange={(e) => setNameInput(e.target.value)}
              placeholder="Название проекта (напр. OmniAI Hub)"
              className="glass-input w-full rounded-xl px-3 py-1.5 placeholder:text-hub-textMuted"
            />
            <input
              type="text"
              value={pathInput}
              onChange={(e) => setPathInput(e.target.value)}
              placeholder="Абсолютный путь (напр. f:\dev\omniai-hub)"
              className="glass-input w-full rounded-xl px-3 py-1.5 font-mono placeholder:text-hub-textMuted"
            />
            <div className="flex gap-2">
              <input
                type="text"
                value={branchInput}
                onChange={(e) => setBranchInput(e.target.value)}
                placeholder="main"
                className="glass-input w-32 rounded-xl px-3 py-1.5 font-mono"
              />
              <button
                type="button"
                disabled={
                  !nameInput.trim() ||
                  !pathInput.trim() ||
                  createProjectMutation.isPending
                }
                onClick={() => createProjectMutation.mutate()}
                className="btn-amber-glass tactile-btn inline-flex flex-1 items-center justify-center gap-1.5 rounded-xl px-3 py-1.5 text-xs disabled:cursor-not-allowed disabled:opacity-45"
              >
                {createProjectMutation.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Plus className="h-3.5 w-3.5" />
                )}
                <span>Зарегистрировать</span>
              </button>
            </div>
          </div>

          {projectNotice && (
            <div className="mt-2.5 rounded-xl border border-hub-ok/25 bg-hub-okBg px-3 py-2 text-xs text-hub-ok">
              {projectNotice}
            </div>
          )}
          {projectError && (
            <div className="mt-2.5 rounded-xl border border-hub-err/25 bg-hub-errBg px-3 py-2 text-xs text-hub-err">
              {projectError}
            </div>
          )}
        </section>

        <section className="glass-inner-card rounded-[20px] p-5">
          <h4 className="mb-2.5 text-xs font-semibold uppercase tracking-wide text-hub-textMuted">
            Проекты ({projects.length})
          </h4>
          <div className="space-y-2">
            {projects.map((proj) => {
              const selected = proj.id === effectiveProjectId;
              return (
                <div
                  key={proj.id}
                  onClick={() => {
                    setSelectedProjectId(proj.id);
                    setOpenedFilePath(null);
                  }}
                  className={`cursor-pointer rounded-xl border p-3 text-xs transition ${
                    selected
                      ? "border-[#B56840]/60 bg-[rgba(181,104,64,0.12)] ring-1 ring-[#B56840]/20"
                      : "border-transparent bg-white/35 hover:border-[#B8A898]/45 hover:bg-white/60"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <FolderOpen className="h-3.5 w-3.5 text-[#8C4A28]" />
                      <span className="font-semibold text-hub-text">
                        {proj.name}
                      </span>
                      {proj.is_active && (
                        <span className="rounded-full border border-hub-ok/25 bg-hub-okBg px-2 py-0.5 text-[10px] font-medium text-hub-ok">
                          Активный
                        </span>
                      )}
                    </div>
                    {!proj.is_active && (
                      <button
                        type="button"
                        disabled={activateMutation.isPending}
                        onClick={(e) => {
                          e.stopPropagation();
                          activateMutation.mutate(proj.id);
                        }}
                        className="topbar-glass-pill tactile-btn rounded-lg px-2.5 py-0.5 text-[11px] font-medium text-hub-text"
                      >
                        Активировать
                      </button>
                    )}
                  </div>
                  <div className="mt-1 truncate font-mono text-[11px] text-hub-textMuted">
                    {proj.root_path}
                  </div>
                </div>
              );
            })}
            {projects.length === 0 && (
              <div className="py-5 text-center text-xs text-hub-textMuted">
                Нет зарегистрированных проектов. Добавьте папку репозитория
                выше.
              </div>
            )}
          </div>
        </section>
      </div>

      {/* Right: AGENTS.md & Files Explorer */}
      <div className="space-y-4 lg:col-span-7">
        {effectiveProjectId ? (
          <>
            <section className="glass-inner-card rounded-[20px] p-5">
              <div className="flex items-center justify-between gap-2 border-b border-[#B8A898]/30 pb-2.5">
                <h3
                  title={
                    agentsMdQuery.data?.sha256
                      ? `Контрольная сумма SHA-256: ${agentsMdQuery.data.sha256}`
                      : undefined
                  }
                  className="text-sm font-semibold text-hub-text"
                >
                  AGENTS.md проекта
                </h3>
                {agentsMdQuery.data?.exists && (
                  <span
                    title={
                      agentsMdQuery.data.sha256
                        ? `SHA-256: ${agentsMdQuery.data.sha256}`
                        : undefined
                    }
                    className="rounded-full border border-[#B8A898]/35 bg-[#EAE3DA]/70 px-2.5 py-0.5 text-[10px] font-medium text-hub-textSecondary"
                  >
                    Актуальный контракт
                  </span>
                )}
              </div>

              {agentsMdQuery.isLoading ? (
                <div className="py-6 text-center text-xs text-hub-textMuted">
                  Загрузка AGENTS.md...
                </div>
              ) : agentsMdQuery.data?.exists ? (
                <div className="glass-code-surface mt-3 max-h-64 overflow-y-auto rounded-xl p-4">
                  <MarkdownRenderer content={agentsMdQuery.data.content} />
                </div>
              ) : (
                <div className="glass-code-surface mt-3 rounded-xl p-4 text-xs text-hub-textMuted">
                  Файл AGENTS.md в корне этого проекта не найден.
                </div>
              )}
            </section>

            <section className="glass-inner-card rounded-[20px] p-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="flex items-center gap-2 text-sm font-semibold text-hub-text">
                  <FileCode className="h-4 w-4 text-[#8C4A28]" />
                  <span>Файлы проекта</span>
                </h3>
                <input
                  type="text"
                  value={fileFilter}
                  onChange={(e) => setFileFilter(e.target.value)}
                  placeholder="Фильтр по пути файла..."
                  className="glass-input w-56 rounded-xl px-3 py-1.5 text-xs placeholder:text-hub-textMuted"
                />
              </div>

              <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-12">
                <div className="max-h-64 space-y-1 overflow-y-auto pr-1 md:col-span-5">
                  {(filesQuery.data ?? []).map((file) => (
                    <button
                      key={file.rel_path}
                      type="button"
                      onClick={() => setOpenedFilePath(file.rel_path)}
                      className={`flex w-full items-center justify-between gap-2 rounded-lg border px-2.5 py-1.5 text-left text-[11px] transition ${
                        openedFilePath === file.rel_path
                          ? "border-[#B56840]/60 bg-[rgba(181,104,64,0.12)] font-medium text-[#8C4A28]"
                          : "border-transparent bg-white/35 text-hub-textSecondary hover:border-[#B8A898]/45 hover:bg-white/65 hover:text-hub-text"
                      }`}
                    >
                      <span className="truncate font-mono">
                        {file.rel_path}
                      </span>
                      <span className="tabular-nums shrink-0 text-[10px] text-hub-textMuted">
                        {Math.max(1, Math.round(file.size_bytes / 1024))}K
                      </span>
                    </button>
                  ))}
                  {filesQuery.data?.length === 0 && (
                    <div className="py-4 text-center text-xs text-hub-textMuted">
                      Файлы не найдены.
                    </div>
                  )}
                </div>

                <div className="md:col-span-7">
                  {openedFilePath && fileContentQuery.data ? (
                    <div className="glass-code-surface rounded-xl p-3.5">
                      <div className="mb-2 flex items-center justify-between text-[11px] text-hub-textSecondary">
                        <span className="truncate font-mono font-medium text-[#8C4A28]">
                          {fileContentQuery.data.rel_path}
                        </span>
                        {fileContentQuery.data.truncated && (
                          <span className="rounded-full border border-[#B56840]/30 bg-[rgba(181,104,64,0.12)] px-2 py-0.5 text-[10px] font-medium text-[#8C4A28]">
                            фрагмент
                          </span>
                        )}
                      </div>
                      <pre className="max-h-56 overflow-auto font-mono text-[11px] leading-relaxed text-hub-text">
                        {fileContentQuery.data.content}
                      </pre>
                    </div>
                  ) : (
                    <div className="glass-code-surface flex h-full min-h-[160px] items-center justify-center rounded-xl p-4 text-xs text-hub-textMuted">
                      Выберите файл слева для предпросмотра содержимого.
                    </div>
                  )}
                </div>
              </div>
            </section>
          </>
        ) : (
          <div className="glass-inner-card rounded-[20px] p-8 text-center text-xs text-hub-textMuted">
            Добавьте или выберите проект слева, чтобы увидеть AGENTS.md и
            дерево файлов.
          </div>
        )}
      </div>
    </div>
  );
}

// ============================================================================
// Tab 4: Bilateral MCP & HITL Approvals
// ============================================================================
function McpApprovalsTab({ apiClient }: { apiClient: HubApiClient }) {
  const queryClient = useQueryClient();

  const localMcpQuery = useQuery({
    queryKey: ["mcp-local"],
    queryFn: () => apiClient.getLocalMcpInfo(),
  });

  const serversQuery = useQuery({
    queryKey: ["mcp-servers"],
    queryFn: () => apiClient.listMcpServers(),
  });

  const approvalsQuery = useQuery({
    queryKey: ["approvals"],
    queryFn: () => apiClient.listApprovals(),
  });

  const [selectedSnippetKey, setSelectedSnippetKey] = useState<string>("");
  const [selectedServerId, setSelectedServerId] = useState<string | null>(null);
  const [selectedToolName, setSelectedToolName] = useState<string>("");
  const [toolArgsJson, setToolArgsJson] = useState("{}");
  const [approvalIdOverride, setApprovalIdOverride] = useState("");
  const [lastCallResult, setLastCallResult] = useState<McpToolCallResult | null>(
    null,
  );
  const [mcpError, setMcpError] = useState<string | null>(null);

  // Add Server form
  const [srvName, setSrvName] = useState("");
  const [srvTransport, setSrvTransport] = useState<McpTransport>("stdio");
  const [srvTarget, setSrvTarget] = useState("");
  const [srvArgs, setSrvArgs] = useState("");
  const [srvEnvRefs, setSrvEnvRefs] = useState("");
  const [srvMutating, setSrvMutating] = useState("");
  const [approvalNotes, setApprovalNotes] = useState<Record<string, string>>({});
  const [mcpTechOpen, setMcpTechOpen] = useState(false);

  const snippets = useMemo(
    () => localMcpQuery.data?.client_snippets ?? {},
    [localMcpQuery.data],
  );
  const snippetKeys = useMemo(() => Object.keys(snippets), [snippets]);
  const activeSnippetKey =
    selectedSnippetKey && snippets[selectedSnippetKey]
      ? selectedSnippetKey
      : (snippetKeys[0] ?? "");

  const servers = useMemo(() => serversQuery.data ?? [], [serversQuery.data]);
  const clientServers = useMemo(
    () => servers.filter((s) => s.direction === "client"),
    [servers],
  );

  useEffect(() => {
    if (!selectedServerId && clientServers.length > 0) {
      setSelectedServerId(clientServers[0].id);
    }
  }, [clientServers, selectedServerId]);

  const toolsQuery = useQuery({
    queryKey: ["mcp-server-tools", selectedServerId],
    queryFn: () => apiClient.listMcpServerTools(selectedServerId!),
    enabled: Boolean(selectedServerId),
  });

  useEffect(() => {
    const tools = toolsQuery.data ?? [];
    if (tools.length > 0 && !tools.some((t) => t.name === selectedToolName)) {
      setSelectedToolName(tools[0].name);
    }
  }, [selectedToolName, toolsQuery.data]);

  const registerServerMutation = useMutation({
    mutationFn: () => {
      const envRefsObj: Record<string, string> = {};
      for (const line of srvEnvRefs.split("\n")) {
        const trimmed = line.trim();
        if (!trimmed || !trimmed.includes("=")) continue;
        const eqIdx = trimmed.indexOf("=");
        const k = trimmed.slice(0, eqIdx).trim();
        const v = trimmed.slice(eqIdx + 1).trim();
        if (k && v) envRefsObj[k] = v;
      }

      const payload: McpServerCreateRequest = {
        name: srvName.trim(),
        transport: srvTransport,
        command_or_url: srvTarget.trim(),
        args: srvArgs
          .split(/\s+/)
          .map((a) => a.trim())
          .filter(Boolean),
        env_refs: envRefsObj,
        mutating_tools: srvMutating
          .split(",")
          .map((m) => m.trim())
          .filter(Boolean),
      };
      return apiClient.registerMcpServer(payload);
    },
    onSuccess: (created: McpServerStatus) => {
      setMcpError(null);
      setSrvName("");
      setSrvTarget("");
      setSrvArgs("");
      setSrvEnvRefs("");
      setSrvMutating("");
      setSelectedServerId(created.id);
      void queryClient.invalidateQueries({ queryKey: ["mcp-servers"] });
      void queryClient.invalidateQueries({ queryKey: ["mcp-server-tools", created.id] });
    },
    onError: (err) => setMcpError(extractErrorMessage(err)),
  });

  const reconnectMutation = useMutation({
    mutationFn: (serverId: string) => apiClient.reconnectMcpServer(serverId),
    onSuccess: (_, serverId) => {
      setMcpError(null);
      void queryClient.invalidateQueries({ queryKey: ["mcp-servers"] });
      void queryClient.invalidateQueries({
        queryKey: ["mcp-server-tools", serverId],
      });
    },
    onError: (err) => setMcpError(extractErrorMessage(err)),
  });

  const deleteMutation = useMutation({
    mutationFn: (serverId: string) => apiClient.deleteMcpServer(serverId),
    onSuccess: (_, deletedId) => {
      setMcpError(null);
      if (selectedServerId === deletedId) setSelectedServerId(null);
      void queryClient.invalidateQueries({ queryKey: ["mcp-servers"] });
    },
    onError: (err) => setMcpError(extractErrorMessage(err)),
  });

  const callToolMutation = useMutation({
    mutationFn: () => {
      let parsedArgs: Record<string, unknown> = {};
      if (toolArgsJson.trim()) {
        parsedArgs = JSON.parse(toolArgsJson) as Record<string, unknown>;
      }
      return apiClient.callMcpServerTool(selectedServerId!, {
        tool_name: selectedToolName,
        arguments: parsedArgs,
        approval_id: approvalIdOverride.trim() || undefined,
      });
    },
    onSuccess: (res) => {
      setMcpError(null);
      setLastCallResult(res);
      if (res.status === "APPROVAL_REQUIRED" && res.approval_id) {
        setApprovalIdOverride(res.approval_id);
        void queryClient.invalidateQueries({ queryKey: ["approvals"] });
      } else if (res.status === "COMPLETED") {
        setApprovalIdOverride("");
      }
    },
    onError: (err) => setMcpError(extractErrorMessage(err)),
  });

  const resolveApprovalMutation = useMutation({
    mutationFn: ({
      id,
      decision,
      note,
    }: {
      id: string;
      decision: "APPROVED" | "REJECTED";
      note?: string;
    }) =>
      apiClient.resolveApproval(id, {
        decision,
        decision_note: note?.trim() || undefined,
      }),
    onSuccess: () => {
      setMcpError(null);
      void queryClient.invalidateQueries({ queryKey: ["approvals"] });
    },
    onError: (err) => setMcpError(extractErrorMessage(err)),
  });

  const approvals = approvalsQuery.data ?? [];
  const pendingApprovals = approvals.filter((a) => a.status === "PENDING");
  const historyApprovals = approvals
    .filter((a) => a.status !== "PENDING")
    .slice(0, 6);

  return (
    <div className="space-y-4">
      {mcpError && (
        <div className="rounded-xl border border-hub-err/25 bg-hub-errBg px-3.5 py-2 text-xs text-hub-err">
          {mcpError}
        </div>
      )}

      {/* Top Grid: Local Hub MCP Server + HITL Approvals */}
      <div className="motion-stagger grid grid-cols-1 gap-4 lg:grid-cols-12">
        {/* Local Hub MCP Server */}
        <section className="glass-inner-card rounded-[20px] p-5 lg:col-span-6">
          <div className="flex items-center justify-between gap-2">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-hub-text">
              <Server className="h-4 w-4 text-[#8C4A28]" />
              <span>Локальный MCP-сервер OmniAI Hub</span>
            </h3>
            <span
              title="Локальный MCP работает в безопасном режиме только для чтения (read-only)"
              className="rounded-full border border-hub-ok/25 bg-hub-okBg px-2.5 py-0.5 text-[11px] font-medium text-hub-ok"
            >
              Активен
            </span>
          </div>

          {localMcpQuery.data ? (
            <div className="mt-3.5 space-y-3 text-xs">
              <div>
                <div className="mb-1.5 text-[11px] font-medium text-hub-textSecondary">
                  Доступные инструменты ({localMcpQuery.data.tools.length}):
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {localMcpQuery.data.tools.map((t) => (
                    <span
                      key={t.name}
                      title={t.description}
                      className="rounded-full border border-[#B56840]/25 bg-[rgba(181,104,64,0.1)] px-2.5 py-0.5 font-mono text-[11px] font-medium text-[#8C4A28]"
                    >
                      {t.name}
                    </span>
                  ))}
                </div>
              </div>

              {snippetKeys.length > 0 && (
                <div>
                  <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                    <div className="glass-segmented inline-flex flex-wrap gap-1 rounded-xl p-1">
                      {snippetKeys.map((key) => (
                        <button
                          key={key}
                          type="button"
                          onClick={() => setSelectedSnippetKey(key)}
                          className={`tactile-btn rounded-lg px-2.5 py-1 text-[11px] font-medium ${
                            activeSnippetKey === key
                              ? "glass-segmented-tab-active"
                              : "text-hub-textSecondary hover:text-hub-text"
                          }`}
                        >
                          {key}
                        </button>
                      ))}
                    </div>
                    {activeSnippetKey && (
                      <CopyButton text={snippets[activeSnippetKey]} />
                    )}
                  </div>
                  <pre className="glass-code-surface max-h-36 overflow-auto rounded-xl p-3 font-mono text-[11px] leading-relaxed text-hub-text">
                    {snippets[activeSnippetKey]}
                  </pre>
                </div>
              )}

              <div className="border-t border-[#B8A898]/25 pt-2.5">
                <button
                  type="button"
                  onClick={() => setMcpTechOpen((prev) => !prev)}
                  aria-expanded={mcpTechOpen}
                  className="inline-flex items-center gap-1 text-[11px] font-medium text-hub-textMuted transition hover:text-hub-text"
                >
                  <span>Технические детали подключения</span>
                  {mcpTechOpen ? (
                    <ChevronUp className="h-3 w-3" />
                  ) : (
                    <ChevronDown className="h-3 w-3" />
                  )}
                </button>

                {mcpTechOpen && (
                  <div className="glass-code-surface mt-2 space-y-2 rounded-xl p-3">
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate font-mono text-[11px] text-[#8C4A28]">
                        {localMcpQuery.data.http_endpoint}
                      </span>
                      <CopyButton text={localMcpQuery.data.http_endpoint} />
                    </div>
                    <div className="border-t border-[#B8A898]/25 pt-2 font-mono text-[11px] text-hub-textSecondary">
                      {localMcpQuery.data.stdio_command}{" "}
                      {localMcpQuery.data.stdio_args.join(" ")}
                    </div>
                  </div>
                )}
              </div>
            </div>
          ) : (
            <div className="py-6 text-center text-xs text-hub-textMuted">
              Загрузка параметров локального MCP...
            </div>
          )}
        </section>

        {/* HITL Approvals Queue */}
        <section className="glass-inner-card rounded-[20px] p-5 lg:col-span-6">
          <div className="flex items-center justify-between gap-2">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-hub-text">
              <ShieldAlert className="h-4 w-4 text-[#8C4A28]" />
              <span>Очередь подтверждений HITL</span>
            </h3>
            {pendingApprovals.length > 0 && (
              <span className="tabular-nums rounded-full border border-[#B56840]/30 bg-[rgba(181,104,64,0.14)] px-2.5 py-0.5 text-[11px] font-semibold text-[#8C4A28]">
                Ожидает: {pendingApprovals.length}
              </span>
            )}
          </div>

          <div className="mt-3.5 max-h-80 space-y-2.5 overflow-y-auto pr-1">
            {pendingApprovals.map((item: ApprovalRequestItem) => (
              <div
                key={item.id}
                className="rounded-xl border border-[#B56840]/40 bg-[rgba(181,104,64,0.08)] p-3.5 text-xs"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-hub-text">
                    {item.title}
                  </span>
                  <span
                    title={`Тип проверки: ${item.approval_type}`}
                    className="rounded-full border border-[#B56840]/30 bg-[rgba(181,104,64,0.14)] px-2 py-0.5 text-[10px] font-medium text-[#8C4A28]"
                  >
                    Требует решения
                  </span>
                </div>
                <p className="mt-1 text-[11px] leading-relaxed text-hub-textSecondary">
                  {item.description}
                </p>

                <details className="mt-2">
                  <summary className="cursor-pointer text-[11px] font-medium text-hub-textMuted hover:text-hub-text">
                    Параметры запроса
                  </summary>
                  <pre className="glass-code-surface mt-1.5 max-h-24 overflow-auto rounded-lg p-2 font-mono text-[10px] text-hub-text">
                    {JSON.stringify(item.payload, null, 2)}
                  </pre>
                </details>

                <div className="mt-2.5 flex flex-wrap items-center gap-2">
                  <input
                    type="text"
                    value={approvalNotes[item.id] ?? ""}
                    onChange={(e) =>
                      setApprovalNotes((prev) => ({
                        ...prev,
                        [item.id]: e.target.value,
                      }))
                    }
                    placeholder="Комментарий (опционально)"
                    className="glass-input min-w-[140px] flex-1 rounded-xl px-2.5 py-1 text-[11px] placeholder:text-hub-textMuted"
                  />
                  <button
                    type="button"
                    disabled={resolveApprovalMutation.isPending}
                    onClick={() =>
                      resolveApprovalMutation.mutate({
                        id: item.id,
                        decision: "APPROVED",
                        note: approvalNotes[item.id],
                      })
                    }
                    className="tactile-btn inline-flex items-center gap-1 rounded-xl border border-emerald-700/25 bg-emerald-600 px-3 py-1.5 text-[11px] font-semibold text-white shadow-sm hover:bg-emerald-700 disabled:opacity-50"
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    <span>Одобрить</span>
                  </button>
                  <button
                    type="button"
                    disabled={resolveApprovalMutation.isPending}
                    onClick={() =>
                      resolveApprovalMutation.mutate({
                        id: item.id,
                        decision: "REJECTED",
                        note: approvalNotes[item.id],
                      })
                    }
                    className="tactile-btn inline-flex items-center gap-1 rounded-xl border border-hub-err/25 bg-hub-errBg px-3 py-1.5 text-[11px] font-semibold text-hub-err hover:opacity-90 disabled:opacity-50"
                  >
                    <XCircle className="h-3.5 w-3.5" />
                    <span>Отклонить</span>
                  </button>
                </div>
              </div>
            ))}

            {pendingApprovals.length === 0 && (
              <div className="glass-code-surface rounded-xl p-4 text-center text-xs text-hub-textMuted">
                Ожидающих подтверждений нет. Запросы на изменяющие действия
                появятся здесь перед выполнением.
              </div>
            )}

            {historyApprovals.length > 0 && (
              <div className="pt-2">
                <div className="mb-1.5 text-[10px] font-semibold uppercase tracking-wide text-hub-textMuted">
                  Недавние решения
                </div>
                <div className="space-y-1">
                  {historyApprovals.map((item) => (
                    <div
                      key={item.id}
                      className="glass-code-surface flex items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-[11px]"
                    >
                      <span className="truncate text-hub-text">
                        {item.title}
                      </span>
                      <span
                        className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium ${
                          item.status === "APPROVED"
                            ? "bg-hub-okBg text-hub-ok"
                            : "bg-hub-errBg text-hub-err"
                        }`}
                      >
                        {item.status === "APPROVED" ? "Одобрено" : "Отклонено"}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        </section>
      </div>

      {/* Bottom Grid: External MCP Servers + Tool Runner */}
      <div className="motion-stagger grid grid-cols-1 gap-4 lg:grid-cols-12">
        {/* External MCP Servers Registration & List */}
        <section className="glass-inner-card space-y-4 rounded-[20px] p-5 lg:col-span-6">
          <h3 className="flex items-center gap-2 text-sm font-semibold text-hub-text">
            <Plug className="h-4 w-4 text-[#8C4A28]" />
            <span>Внешние MCP-серверы</span>
          </h3>

          <div className="glass-code-surface space-y-2.5 rounded-xl p-3.5 text-xs">
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <input
                type="text"
                value={srvName}
                onChange={(e) => setSrvName(e.target.value)}
                placeholder="Имя сервера (напр. demo-echo)"
                className="glass-input rounded-xl px-3 py-1.5 placeholder:text-hub-textMuted"
              />
              <GlassSelect
                ariaLabel="Транспорт MCP-сервера"
                size="sm"
                value={srvTransport}
                onChange={setSrvTransport}
                options={TRANSPORT_OPTIONS}
                className="w-full"
              />
            </div>
            <input
              type="text"
              value={srvTarget}
              onChange={(e) => setSrvTarget(e.target.value)}
              placeholder={
                srvTransport === "stdio"
                  ? "Команда (напр. python или npx)"
                  : "URL эндпоинта (напр. http://127.0.0.1:9000/mcp)"
              }
              className="glass-input w-full rounded-xl px-3 py-1.5 font-mono placeholder:text-hub-textMuted"
            />
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <input
                type="text"
                value={srvArgs}
                onChange={(e) => setSrvArgs(e.target.value)}
                placeholder="Аргументы через пробел"
                className="glass-input rounded-xl px-3 py-1.5 font-mono placeholder:text-hub-textMuted"
              />
              <input
                type="text"
                value={srvMutating}
                onChange={(e) => setSrvMutating(e.target.value)}
                placeholder="Изменяющие инструменты (через запятую)"
                className="glass-input rounded-xl px-3 py-1.5 font-mono placeholder:text-hub-textMuted"
              />
            </div>
            <textarea
              rows={2}
              value={srvEnvRefs}
              onChange={(e) => setSrvEnvRefs(e.target.value)}
              placeholder="Ссылки на секреты: API_TOKEN=keyring://omniai/mcp-demo"
              className="glass-input w-full rounded-xl px-3 py-1.5 font-mono text-[11px] placeholder:text-hub-textMuted"
            />
            <button
              type="button"
              disabled={
                !srvName.trim() ||
                !srvTarget.trim() ||
                registerServerMutation.isPending
              }
              onClick={() => registerServerMutation.mutate()}
              className="btn-amber-glass tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3.5 py-1.5 text-xs disabled:cursor-not-allowed disabled:opacity-45"
            >
              {registerServerMutation.isPending ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Plus className="h-3.5 w-3.5" />
              )}
              <span>Подключить сервер</span>
            </button>
          </div>

          <div className="space-y-2">
            {servers.map((srv) => {
              const isLocal = srv.direction === "local_server";
              const isSelected = selectedServerId === srv.id;
              return (
                <div
                  key={srv.id}
                  className={`rounded-xl border p-3 text-xs transition ${
                    isSelected
                      ? "border-[#B56840]/60 bg-[rgba(181,104,64,0.1)]"
                      : "border-[#B8A898]/35 bg-white/40"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-hub-text">
                        {srv.name}
                      </span>
                      <span className="rounded-full border border-[#B8A898]/35 bg-[#EAE3DA]/75 px-2 py-0.5 font-mono text-[10px] text-hub-textSecondary">
                        {srv.transport}
                      </span>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                          srv.health_status === "CONNECTED"
                            ? "bg-hub-okBg text-hub-ok"
                            : srv.health_status === "ERROR"
                              ? "bg-hub-errBg text-hub-err"
                              : "bg-[#EAE3DA] text-hub-textMuted"
                        }`}
                      >
                        {srv.health_status} ({srv.tools_count})
                      </span>
                    </div>

                    <div className="flex items-center gap-1">
                      {!isLocal && (
                        <>
                          <button
                            type="button"
                            onClick={() => setSelectedServerId(srv.id)}
                            className="topbar-glass-pill tactile-btn rounded-lg px-2.5 py-1 text-[11px] font-medium text-hub-text"
                          >
                            Инструменты
                          </button>
                          <button
                            type="button"
                            title="Переподключить"
                            disabled={reconnectMutation.isPending}
                            onClick={() => reconnectMutation.mutate(srv.id)}
                            className="topbar-glass-pill tactile-btn rounded-lg p-1.5 text-hub-textSecondary hover:text-hub-text"
                          >
                            <RefreshCw className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            title="Удалить сервер"
                            disabled={deleteMutation.isPending}
                            onClick={() => deleteMutation.mutate(srv.id)}
                            className="tactile-btn rounded-lg border border-hub-err/25 bg-hub-errBg p-1.5 text-hub-err hover:opacity-90"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </>
                      )}
                    </div>
                  </div>
                  <div className="mt-1 truncate font-mono text-[11px] text-hub-textMuted">
                    {srv.command_or_url} {srv.args.join(" ")}
                  </div>
                  {srv.last_error && (
                    <div className="mt-1 text-[11px] text-hub-err">
                      {srv.last_error}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </section>

        {/* Tool Discovery & Test Call Runner */}
        <section className="glass-inner-card rounded-[20px] p-5 lg:col-span-6">
          <h3 className="flex items-center gap-2 text-sm font-semibold text-hub-text">
            <Play className="h-4 w-4 text-[#8C4A28]" />
            <span>Вызов инструмента MCP</span>
          </h3>

          {selectedServerId ? (
            <div className="mt-3.5 space-y-3 text-xs">
              <div>
                <label className="mb-1 block text-[11px] font-medium text-hub-textSecondary">
                  Инструмент выбранного сервера
                </label>
                <GlassSelect
                  ariaLabel="Выбор инструмента MCP"
                  size="sm"
                  value={selectedToolName}
                  onChange={setSelectedToolName}
                  placeholder="Инструменты не обнаружены"
                  options={(toolsQuery.data ?? []).map((tool) => ({
                    value: tool.name,
                    label: tool.name,
                    description: tool.is_mutating
                      ? "Изменяет состояние · требует HITL"
                      : "Только чтение",
                  }))}
                  className="w-full font-mono"
                />
              </div>

              <div>
                <label className="mb-1 block text-[11px] font-medium text-hub-textSecondary">
                  Аргументы (JSON)
                </label>
                <textarea
                  rows={4}
                  value={toolArgsJson}
                  onChange={(e) => setToolArgsJson(e.target.value)}
                  className="glass-input w-full rounded-xl p-2.5 font-mono text-xs"
                />
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <input
                  type="text"
                  value={approvalIdOverride}
                  onChange={(e) => setApprovalIdOverride(e.target.value)}
                  placeholder="Код одобрения HITL (подставляется автоматически)"
                  className="glass-input min-w-[200px] flex-1 rounded-xl px-3 py-1.5 font-mono text-[11px] placeholder:text-hub-textMuted"
                />
                <button
                  type="button"
                  disabled={!selectedToolName || callToolMutation.isPending}
                  onClick={() => callToolMutation.mutate()}
                  className="btn-amber-glass tactile-btn inline-flex items-center gap-1.5 rounded-xl px-4 py-1.5 text-xs disabled:cursor-not-allowed disabled:opacity-45"
                >
                  {callToolMutation.isPending ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Play className="h-3.5 w-3.5" />
                  )}
                  <span>Вызвать</span>
                </button>
              </div>

              {lastCallResult && (
                <div className="glass-code-surface rounded-xl p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                    <span className="font-semibold text-hub-text">
                      Статус:{" "}
                      <span
                        className={
                          lastCallResult.status === "COMPLETED"
                            ? "text-hub-ok"
                            : lastCallResult.status === "APPROVAL_REQUIRED"
                              ? "text-[#8C4A28]"
                              : "text-hub-err"
                        }
                      >
                        {lastCallResult.status}
                      </span>
                    </span>
                    <span
                      title="Политика Guardrails для этого вызова"
                      className="rounded-full border border-[#B8A898]/40 bg-[#EAE3DA]/70 px-2 py-0.5 font-mono text-[10px] text-hub-textSecondary"
                    >
                      {lastCallResult.guardrail_decision}
                    </span>
                  </div>

                  {lastCallResult.status === "APPROVAL_REQUIRED" && (
                    <div className="mt-2 flex items-start gap-2 rounded-xl border border-[#B56840]/35 bg-[rgba(181,104,64,0.1)] p-2.5 text-[11px] text-[#8C4A28]">
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                      <span>
                        Вызов ожидает подтверждения HITL. Нажмите{" "}
                        <strong>Одобрить</strong> в очереди выше, затем нажмите{" "}
                        <strong>Вызвать</strong> повторно.
                      </span>
                    </div>
                  )}

                  <pre className="mt-2 max-h-48 overflow-auto font-mono text-[11px] text-hub-text">
                    {JSON.stringify(lastCallResult.content, null, 2)}
                  </pre>
                </div>
              )}
            </div>
          ) : (
            <div className="glass-code-surface mt-4 rounded-xl p-6 text-center text-xs text-hub-textMuted">
              Подключите или выберите внешний MCP-сервер слева, чтобы просмотреть
              его инструменты и выполнить вызов.
            </div>
          )}
        </section>
      </div>
    </div>
  );
}

// ============================================================================
// Main Screen Component
// ============================================================================
export function MemorySkillsView({
  apiClient,
  activeTab,
  onChangeTab,
  obsidianProgress,
  pendingApprovalsCount,
  initialContextTarget,
  onClearContextTarget,
  onSendObsidianToChat,
}: MemorySkillsViewProps) {
  if (!apiClient) {
    return (
      <div className="flex flex-1 items-center justify-center text-xs text-hub-textMuted">
        Подключение к шлюзу OmniAI Hub...
      </div>
    );
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-transparent">
      {/* Screen Sub-Header & Segmented Tabs */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#B8A898]/25 px-6 py-3.5">
        <div>
          <h2 className="text-base font-semibold tracking-tight text-hub-text">
            Память, Скиллы и MCP
          </h2>
          <p className="mt-0.5 text-xs text-hub-textSecondary">
            База знаний Obsidian, локальные скиллы, контекст проектов и инструменты MCP.
          </p>
        </div>

        <div
          role="tablist"
          aria-label="Разделы памяти и инструментов"
          className="glass-segmented inline-flex flex-wrap gap-1 rounded-2xl p-1"
        >
          {TAB_ITEMS.map((tab) => {
            const active = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => onChangeTab(tab.id)}
                className={`tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-medium ${
                  active
                    ? "glass-segmented-tab-active"
                    : "text-hub-textSecondary hover:text-hub-text"
                }`}
              >
                <span>{tab.label}</span>
                {tab.id === "mcp" && pendingApprovalsCount > 0 && (
                  <span className="tabular-nums rounded-full border border-[#B56840]/30 bg-[rgba(181,104,64,0.14)] px-1.5 py-0.5 text-[10px] font-semibold text-[#8C4A28]">
                    {pendingApprovalsCount}
                  </span>
                )}
              </button>
            );
          })}
        </div>
      </div>

      {/* Tab Body */}
      <div className="flex-1 overflow-y-auto p-6">
        {activeTab === "obsidian" && (
          <ObsidianTab
            apiClient={apiClient}
            obsidianProgress={obsidianProgress}
            initialNotePath={initialContextTarget}
            onClearInitialTarget={onClearContextTarget}
            onSendObsidianToChat={onSendObsidianToChat}
          />
        )}
        {activeTab === "skills" && (
          <SkillsTab
            apiClient={apiClient}
            initialSkillName={initialContextTarget}
            onClearInitialTarget={onClearContextTarget}
          />
        )}
        {activeTab === "projects" && (
          <ProjectsTab
            apiClient={apiClient}
            initialFilePath={initialContextTarget}
            onClearInitialTarget={onClearContextTarget}
          />
        )}
        {activeTab === "mcp" && <McpApprovalsTab apiClient={apiClient} />}
      </div>
    </div>
  );
}
