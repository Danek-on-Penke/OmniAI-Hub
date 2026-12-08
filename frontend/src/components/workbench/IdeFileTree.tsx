/** Hierarchical IDE file tree with folder collapse, filter, create file/folder, delete confirmation & @file chip attach. */

import {
  Check,
  ChevronDown,
  ChevronRight,
  FileCode,
  FilePlus2,
  Folder,
  FolderOpen,
  FolderPlus,
  Loader2,
  Plus,
  RefreshCw,
  Search,
  Trash2,
  X,
} from "lucide-react";
import { useMemo, useState } from "react";
import type { ProjectFileEntry } from "../../types/api";

interface TreeNode {
  name: string;
  relPath: string;
  isDir: boolean;
  sizeBytes: number;
  children: TreeNode[];
}

export interface IdeFileTreeProps {
  projectName: string;
  entries: ProjectFileEntry[];
  isLoading: boolean;
  isFetching: boolean;
  filter: string;
  onFilterChange: (value: string) => void;
  activeFilePath: string | null;
  attachedFileFeedback: string | null;
  onSelectFile: (relPath: string) => void;
  onAttachFileChip: (relPath: string) => void;
  onRefresh: () => void;
  onCreateFile: (relPath: string) => Promise<void>;
  onCreateDirectory: (relPath: string) => Promise<void>;
  onDeleteFile: (relPath: string) => Promise<void>;
}

function buildHierarchy(entries: ProjectFileEntry[]): TreeNode[] {
  const roots: TreeNode[] = [];
  const dirMap = new Map<string, TreeNode>();

  const ensureDir = (dirPath: string): TreeNode => {
    const existing = dirMap.get(dirPath);
    if (existing) return existing;

    const parts = dirPath.split("/");
    const name = parts[parts.length - 1] ?? dirPath;
    const node: TreeNode = {
      name,
      relPath: dirPath,
      isDir: true,
      sizeBytes: 0,
      children: [],
    };
    dirMap.set(dirPath, node);

    if (parts.length > 1) {
      const parentPath = parts.slice(0, -1).join("/");
      const parent = ensureDir(parentPath);
      parent.children.push(node);
    } else {
      roots.push(node);
    }
    return node;
  };

  for (const entry of entries) {
    const clean = entry.rel_path.replace(/\\/g, "/").replace(/^\/+|\/+$/g, "");
    if (!clean) continue;

    if (entry.entry_type === "dir") {
      ensureDir(clean);
      continue;
    }

    const parts = clean.split("/");
    const fileName = parts[parts.length - 1] ?? clean;
    const fileNode: TreeNode = {
      name: fileName,
      relPath: clean,
      isDir: false,
      sizeBytes: entry.size_bytes,
      children: [],
    };

    if (parts.length > 1) {
      const parent = ensureDir(parts.slice(0, -1).join("/"));
      parent.children.push(fileNode);
    } else {
      roots.push(fileNode);
    }
  }

  const sortNodes = (nodes: TreeNode[]): void => {
    nodes.sort((a, b) => {
      if (a.isDir !== b.isDir) return a.isDir ? -1 : 1;
      return a.name.localeCompare(b.name, undefined, { sensitivity: "base" });
    });
    for (const node of nodes) {
      if (node.isDir && node.children.length > 0) {
        sortNodes(node.children);
      }
    }
  };

  sortNodes(roots);
  return roots;
}

export function IdeFileTree({
  projectName,
  entries,
  isLoading,
  isFetching,
  filter,
  onFilterChange,
  activeFilePath,
  attachedFileFeedback,
  onSelectFile,
  onAttachFileChip,
  onRefresh,
  onCreateFile,
  onCreateDirectory,
  onDeleteFile,
}: IdeFileTreeProps) {
  const [expandedDirs, setExpandedDirs] = useState<Record<string, boolean>>({});
  const [selectedFolder, setSelectedFolder] = useState<string>("");
  const [createMode, setCreateMode] = useState<"file" | "dir" | null>(null);
  const [createPathDraft, setCreatePathDraft] = useState("");
  const [createBusy, setCreateBusy] = useState(false);
  const [confirmDeletePath, setConfirmDeletePath] = useState<string | null>(
    null,
  );
  const [deleteBusyPath, setDeleteBusyPath] = useState<string | null>(null);
  const [treeError, setTreeError] = useState<string | null>(null);

  const tree = useMemo(() => buildHierarchy(entries), [entries]);
  const isFiltering = filter.trim().length > 0;

  const isDirExpanded = (dirPath: string): boolean => {
    if (isFiltering) return true;
    if (dirPath in expandedDirs) return expandedDirs[dirPath];
    // Expand top-level directories by default for quick orientation
    return !dirPath.includes("/");
  };

  const toggleDir = (dirPath: string) => {
    setSelectedFolder(dirPath);
    setExpandedDirs((prev) => ({
      ...prev,
      [dirPath]: !isDirExpanded(dirPath),
    }));
  };

  const openCreateInput = (mode: "file" | "dir") => {
    setTreeError(null);
    setConfirmDeletePath(null);
    const prefix = selectedFolder ? `${selectedFolder}/` : "";
    setCreateMode(mode);
    setCreatePathDraft(
      mode === "file" ? `${prefix}untitled.ts` : `${prefix}new-folder`,
    );
  };

  const submitCreate = async () => {
    const clean = createPathDraft.trim();
    if (!clean || !createMode || createBusy) return;
    setCreateBusy(true);
    setTreeError(null);
    try {
      if (createMode === "file") {
        await onCreateFile(clean);
      } else {
        await onCreateDirectory(clean);
        setExpandedDirs((prev) => ({ ...prev, [clean]: true }));
      }
      setCreateMode(null);
      setCreatePathDraft("");
    } catch (err) {
      setTreeError(err instanceof Error ? err.message : "Ошибка создания");
    } finally {
      setCreateBusy(false);
    }
  };

  const handleConfirmDelete = async (relPath: string) => {
    setDeleteBusyPath(relPath);
    setTreeError(null);
    try {
      await onDeleteFile(relPath);
      setConfirmDeletePath(null);
    } catch (err) {
      setTreeError(err instanceof Error ? err.message : "Ошибка удаления");
    } finally {
      setDeleteBusyPath(null);
    }
  };

  const renderNode = (node: TreeNode, depth: number) => {
    if (node.isDir) {
      const expanded = isDirExpanded(node.relPath);
      const isFolderSelected = selectedFolder === node.relPath;
      return (
        <div key={`dir:${node.relPath}`}>
          <button
            type="button"
            onClick={() => toggleDir(node.relPath)}
            style={{ paddingLeft: `${8 + depth * 12}px` }}
            className={`flex w-full items-center gap-1.5 rounded-lg py-1 pr-2 text-left text-[11px] transition ${
              isFolderSelected
                ? "bg-[rgba(158,82,42,0.12)] font-medium text-hub-text"
                : "text-hub-textSecondary hover:bg-white/55 hover:text-hub-text"
            }`}
          >
            {expanded ? (
              <ChevronDown className="h-3 w-3 shrink-0 text-hub-textMuted" />
            ) : (
              <ChevronRight className="h-3 w-3 shrink-0 text-hub-textMuted" />
            )}
            {expanded ? (
              <FolderOpen className="h-3.5 w-3.5 shrink-0 text-[#9E522A]" />
            ) : (
              <Folder className="h-3.5 w-3.5 shrink-0 text-[#9E522A]/85" />
            )}
            <span className="truncate font-mono">{node.name}</span>
          </button>
          {expanded &&
            node.children.map((child) => renderNode(child, depth + 1))}
        </div>
      );
    }

    const isSelected = node.relPath === activeFilePath;
    const isAttached = attachedFileFeedback === node.relPath;
    const confirmingDelete = confirmDeletePath === node.relPath;
    const deleting = deleteBusyPath === node.relPath;

    return (
      <div
        key={`file:${node.relPath}`}
        style={{ paddingLeft: `${22 + depth * 12}px` }}
        className={`group flex items-center justify-between gap-1 rounded-lg py-1 pr-1.5 text-[11px] transition ${
          isSelected
            ? "border border-[#9E522A]/35 bg-[rgba(158,82,42,0.14)] font-medium text-hub-text"
            : "text-hub-textSecondary hover:bg-white/60 hover:text-hub-text"
        }`}
      >
        <button
          type="button"
          onClick={() => {
            const parentIdx = node.relPath.lastIndexOf("/");
            if (parentIdx > 0) {
              setSelectedFolder(node.relPath.slice(0, parentIdx));
            }
            onSelectFile(node.relPath);
          }}
          title={node.relPath}
          className="flex min-w-0 flex-1 items-center gap-1.5 text-left"
        >
          <FileCode className="h-3.5 w-3.5 shrink-0 text-[#8C4A28]" />
          <span className="truncate font-mono">{node.name}</span>
        </button>

        <div className="flex shrink-0 items-center gap-1">
          {confirmingDelete ? (
            <div className="flex items-center gap-0.5 rounded-md border border-hub-err/30 bg-hub-errBg px-1 py-0.5 text-[10px]">
              <button
                type="button"
                disabled={deleting}
                onClick={() => void handleConfirmDelete(node.relPath)}
                className="font-semibold text-hub-err hover:underline disabled:opacity-50"
              >
                {deleting ? "…" : "Да"}
              </button>
              <span className="text-hub-textMuted">/</span>
              <button
                type="button"
                disabled={deleting}
                onClick={() => setConfirmDeletePath(null)}
                className="text-hub-textSecondary hover:text-hub-text"
              >
                Нет
              </button>
            </div>
          ) : (
            <>
              <button
                type="button"
                onClick={() => onAttachFileChip(node.relPath)}
                title="Прикрепить к чату как @file"
                className={`inline-flex items-center gap-0.5 rounded-full border px-1.5 py-0.5 text-[9px] font-medium transition ${
                  isAttached
                    ? "border-emerald-600/35 bg-emerald-500/15 text-emerald-800"
                    : "border-[#9E522A]/25 bg-white/75 text-[#7C3B1A] opacity-85 group-hover:opacity-100 hover:bg-white"
                }`}
              >
                {isAttached ? (
                  <Check className="h-2.5 w-2.5" />
                ) : (
                  <Plus className="h-2.5 w-2.5" />
                )}
                <span>@file</span>
              </button>
              <button
                type="button"
                onClick={() => {
                  setTreeError(null);
                  setConfirmDeletePath(node.relPath);
                }}
                title={`Удалить ${node.relPath}`}
                aria-label={`Удалить ${node.relPath}`}
                className="rounded p-0.5 text-hub-textMuted opacity-0 transition hover:bg-hub-errBg hover:text-hub-err group-hover:opacity-100 focus:opacity-100"
              >
                <Trash2 className="h-3 w-3" />
              </button>
            </>
          )}
        </div>
      </div>
    );
  };

  return (
    <div className="glass-inner-card flex h-full min-h-0 flex-col rounded-2xl p-2">
      {/* Header Toolbar */}
      <div className="flex shrink-0 items-center justify-between gap-1 border-b border-[#604430]/15 pb-1.5">
        <button
          type="button"
          onClick={() => setSelectedFolder("")}
          title={
            selectedFolder
              ? `Выбрана папка: ${selectedFolder} (нажмите для сброса на корень)`
              : projectName
          }
          className="truncate pl-1 text-left text-[11px] font-semibold uppercase tracking-wide text-hub-textSecondary hover:text-[#7C3B1A]"
        >
          {projectName}
        </button>
        <div className="flex shrink-0 items-center gap-0.5">
          <button
            type="button"
            onClick={() => openCreateInput("file")}
            title="+ Файл"
            aria-label="Создать файл"
            className="tactile-btn inline-flex items-center gap-0.5 rounded-lg border border-[#604430]/20 bg-white/70 px-1.5 py-1 text-[10px] font-medium text-hub-textSecondary hover:bg-white hover:text-[#7C3B1A]"
          >
            <FilePlus2 className="h-3 w-3 text-[#7C3B1A]" />
            <span>Файл</span>
          </button>
          <button
            type="button"
            onClick={() => openCreateInput("dir")}
            title="+ Папка"
            aria-label="Создать папку"
            className="tactile-btn inline-flex items-center gap-0.5 rounded-lg border border-[#604430]/20 bg-white/70 px-1.5 py-1 text-[10px] font-medium text-hub-textSecondary hover:bg-white hover:text-[#7C3B1A]"
          >
            <FolderPlus className="h-3 w-3 text-[#7C3B1A]" />
            <span>Папка</span>
          </button>
          <button
            type="button"
            onClick={onRefresh}
            disabled={isFetching}
            title="Обновить дерево файлов"
            aria-label="Обновить дерево файлов"
            className="tactile-btn inline-flex h-6 w-6 items-center justify-center rounded-lg border border-[#604430]/20 bg-white/70 text-hub-textSecondary hover:bg-white"
          >
            <RefreshCw
              className={`h-3 w-3 ${isFetching ? "animate-spin" : ""}`}
            />
          </button>
        </div>
      </div>

      {/* Filter Input */}
      <div className="mt-1.5 flex shrink-0 items-center gap-1.5 rounded-xl glass-input px-2 py-1">
        <Search className="h-3 w-3 shrink-0 text-hub-textMuted" />
        <input
          type="text"
          value={filter}
          onChange={(e) => onFilterChange(e.target.value)}
          placeholder="Поиск пути…"
          className="w-full bg-transparent text-[11px] text-hub-text placeholder:text-hub-textMuted focus:outline-none"
        />
        {filter && (
          <button
            type="button"
            onClick={() => onFilterChange("")}
            aria-label="Очистить фильтр"
            className="rounded p-0.5 text-hub-textMuted hover:text-hub-text"
          >
            <X className="h-3 w-3" />
          </button>
        )}
      </div>

      {/* Inline Create File/Folder Input */}
      {createMode && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void submitCreate();
          }}
          className="mt-1.5 shrink-0 space-y-1 rounded-xl border border-[#9E522A]/35 bg-[rgba(158,82,42,0.08)] p-1.5"
        >
          <div className="text-[10px] font-semibold text-[#7C3B1A]">
            {createMode === "file" ? "Новый файл:" : "Новая папка:"}
          </div>
          <div className="flex items-center gap-1">
            <input
              type="text"
              autoFocus
              value={createPathDraft}
              onChange={(e) => setCreatePathDraft(e.target.value)}
              placeholder="path/to/file.ts"
              className="glass-input min-w-0 flex-1 rounded-lg px-2 py-1 font-mono text-[11px] text-hub-text focus:outline-none"
            />
            <button
              type="submit"
              disabled={!createPathDraft.trim() || createBusy}
              className="btn-amber-glass tactile-btn rounded-lg px-2 py-1 text-[10px] disabled:opacity-45"
            >
              {createBusy ? "…" : "OK"}
            </button>
            <button
              type="button"
              onClick={() => {
                setCreateMode(null);
                setCreatePathDraft("");
              }}
              aria-label="Отменить создание"
              className="rounded-lg p-1 text-hub-textMuted hover:bg-white/60 hover:text-hub-text"
            >
              <X className="h-3 w-3" />
            </button>
          </div>
        </form>
      )}

      {treeError && (
        <div className="mt-1.5 flex shrink-0 items-center justify-between gap-1 rounded-lg border border-hub-err/30 bg-hub-errBg px-2 py-1 text-[10px] text-hub-err">
          <span className="truncate">{treeError}</span>
          <button
            type="button"
            onClick={() => setTreeError(null)}
            className="shrink-0"
          >
            <X className="h-3 w-3" />
          </button>
        </div>
      )}

      {/* Scrollable Tree */}
      <div className="mt-1.5 min-h-0 flex-1 overflow-y-auto pr-0.5">
        {isLoading ? (
          <div className="flex items-center justify-center gap-1.5 py-6 text-[11px] text-hub-textMuted">
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
            <span>Сканирование…</span>
          </div>
        ) : tree.length === 0 ? (
          <div className="py-6 text-center text-[11px] text-hub-textMuted">
            Файлы не найдены
          </div>
        ) : (
          <div className="space-y-0.5">
            {tree.map((node) => renderNode(node, 0))}
          </div>
        )}
      </div>
    </div>
  );
}
