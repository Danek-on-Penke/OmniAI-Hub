/** Local Vite initialization of Monaco Editor (Zero Telemetry, no CDN) and Smoked Quartz theme. */

import { loader, type Monaco } from "@monaco-editor/react";
import * as monaco from "monaco-editor";
import workerUrls from "virtual:monaco-workers";
import type { ThemeMode, ThemeVariant } from "../store/useHubStore";

export const SMOKED_QUARTZ_LIGHT_THEME = "smoked-quartz-light";
export const SMOKED_QUARTZ_DARK_THEME = "smoked-quartz-dark";
export const SMOKED_QUARTZ_THEME_NAME = SMOKED_QUARTZ_LIGHT_THEME;

export const ALABASTER_OPTICS_LIGHT_THEME = "alabaster-optics-light";
export const ALABASTER_OPTICS_DARK_THEME = "alabaster-optics-dark";
export const APPLE_LIQUID_LIGHT_THEME = "apple-liquid-light";
export const APPLE_LIQUID_DARK_THEME = "apple-liquid-dark";

const MONACO_THEME_MAP: Record<ThemeVariant, Record<ThemeMode, string>> = {
  smoked: {
    light: SMOKED_QUARTZ_LIGHT_THEME,
    dark: SMOKED_QUARTZ_DARK_THEME,
  },
  alabaster: {
    light: ALABASTER_OPTICS_LIGHT_THEME,
    dark: ALABASTER_OPTICS_DARK_THEME,
  },
  apple: {
    light: APPLE_LIQUID_LIGHT_THEME,
    dark: APPLE_LIQUID_DARK_THEME,
  },
};

export function getSmokedQuartzMonacoTheme(mode: ThemeMode): string {
  return mode === "dark" ? SMOKED_QUARTZ_DARK_THEME : SMOKED_QUARTZ_LIGHT_THEME;
}

export function getMonacoTheme(variant: ThemeVariant, mode: ThemeMode): string {
  return MONACO_THEME_MAP[variant]?.[mode] ?? getSmokedQuartzMonacoTheme(mode);
}

let initialized = false;
let themeRegistered = false;

export function initLocalMonaco(): void {
  if (initialized) return;
  initialized = true;

  if (typeof self !== "undefined") {
    const g = self as typeof globalThis & {
      MonacoEnvironment?: {
        getWorker: (_moduleId: string, label: string) => Worker;
      };
    };
    g.MonacoEnvironment = {
      getWorker(_moduleId: string, label: string): Worker {
        if (label === "json") {
          return new Worker(workerUrls.json, { name: "json-worker" });
        }
        if (label === "css" || label === "scss" || label === "less") {
          return new Worker(workerUrls.css, { name: "css-worker" });
        }
        if (label === "html" || label === "handlebars" || label === "razor") {
          return new Worker(workerUrls.html, { name: "html-worker" });
        }
        if (label === "typescript" || label === "javascript") {
          return new Worker(workerUrls.ts, { name: "ts-worker" });
        }
        return new Worker(workerUrls.editor, { name: "editor-worker" });
      },
    };
  }

  loader.config({ monaco });
}

export function ensureSmokedQuartzMonacoTheme(monacoInstance: Monaco): void {
  if (themeRegistered) return;
  themeRegistered = true;

  monacoInstance.editor.defineTheme(SMOKED_QUARTZ_THEME_NAME, {
    base: "vs",
    inherit: true,
    rules: [
      { token: "", foreground: "1E1611", background: "F7F3EE" },
      { token: "comment", foreground: "7C6D61", fontStyle: "italic" },
      { token: "keyword", foreground: "9E522A", fontStyle: "bold" },
      { token: "keyword.control", foreground: "9E522A", fontStyle: "bold" },
      { token: "storage", foreground: "9E522A", fontStyle: "bold" },
      { token: "type", foreground: "6D3B7E" },
      { token: "type.identifier", foreground: "6D3B7E" },
      { token: "class.name", foreground: "6D3B7E", fontStyle: "bold" },
      { token: "string", foreground: "166534" },
      { token: "number", foreground: "A44B1A" },
      { token: "constant", foreground: "8C4A28" },
      { token: "variable", foreground: "1E1611" },
      { token: "delimiter", foreground: "6E5544" },
      { token: "operator", foreground: "9E522A" },
      { token: "attribute.name", foreground: "1E4D6B" },
      { token: "attribute.value", foreground: "166534" },
      { token: "tag", foreground: "9E522A" },
    ],
    colors: {
      "editor.background": "#F7F3EE",
      "editor.foreground": "#1E1611",
      "editorCursor.foreground": "#9E522A",
      "editor.lineHighlightBackground": "#EFE7DC99",
      "editor.lineHighlightBorder": "#D8C6B455",
      "editor.selectionBackground": "#9E522A2E",
      "editor.inactiveSelectionBackground": "#9E522A1A",
      "editor.findMatchBackground": "#E5A37966",
      "editor.findMatchHighlightBackground": "#E5A37933",
      "editorLineNumber.foreground": "#8B7566",
      "editorLineNumber.activeForeground": "#7C3B1A",
      "editorGutter.background": "#F2ECE4",
      "editorIndentGuide.background1": "#D8C8B870",
      "editorIndentGuide.activeBackground1": "#9E522A66",
      "editorWidget.background": "#F9F5F0",
      "editorWidget.border": "#B89C8688",
      "editorHoverWidget.background": "#FAF6F1",
      "editorHoverWidget.border": "#B89C8688",
      "editorSuggestWidget.background": "#FAF6F1",
      "editorSuggestWidget.border": "#B89C8688",
      "editorSuggestWidget.selectedBackground": "#9E522A1F",
      "diffEditor.insertedTextBackground": "#15803D1F",
      "diffEditor.removedTextBackground": "#B91C1C1F",
      "diffEditor.insertedLineBackground": "#15803D14",
      "diffEditor.removedLineBackground": "#B91C1C14",
      "scrollbarSlider.background": "#60443028",
      "scrollbarSlider.hoverBackground": "#9E522A55",
      "scrollbarSlider.activeBackground": "#9E522A88",
    },
  });

  monacoInstance.editor.defineTheme(SMOKED_QUARTZ_DARK_THEME, {
    base: "vs-dark",
    inherit: true,
    rules: [
      { token: "", foreground: "F2EAE2", background: "17120F" },
      { token: "comment", foreground: "96887D", fontStyle: "italic" },
      { token: "keyword", foreground: "DF8E5C", fontStyle: "bold" },
      { token: "keyword.control", foreground: "DF8E5C", fontStyle: "bold" },
      { token: "storage", foreground: "DF8E5C", fontStyle: "bold" },
      { token: "type", foreground: "D8B4FE" },
      { token: "type.identifier", foreground: "D8B4FE" },
      { token: "class.name", foreground: "E2B2F5", fontStyle: "bold" },
      { token: "string", foreground: "86EFAC" },
      { token: "number", foreground: "FDBA74" },
      { token: "constant", foreground: "F0B084" },
      { token: "variable", foreground: "F2EAE2" },
      { token: "delimiter", foreground: "C8BBB0" },
      { token: "operator", foreground: "DF8E5C" },
      { token: "attribute.name", foreground: "93C5FD" },
      { token: "attribute.value", foreground: "86EFAC" },
      { token: "tag", foreground: "DF8E5C" },
    ],
    colors: {
      "editor.background": "#17120F",
      "editor.foreground": "#F2EAE2",
      "editorCursor.foreground": "#DF8E5C",
      "editor.lineHighlightBackground": "#261D18",
      "editor.lineHighlightBorder": "#D69A7026",
      "editor.selectionBackground": "#DF8E5C38",
      "editor.inactiveSelectionBackground": "#DF8E5C1E",
      "editor.findMatchBackground": "#DF8E5C55",
      "editor.findMatchHighlightBackground": "#DF8E5C28",
      "editorLineNumber.foreground": "#7D6F65",
      "editorLineNumber.activeForeground": "#DF8E5C",
      "editorGutter.background": "#130F0C",
      "editorIndentGuide.background1": "#D69A7020",
      "editorIndentGuide.activeBackground1": "#DF8E5C66",
      "editorWidget.background": "#1E1713",
      "editorWidget.border": "#D69A7038",
      "editorHoverWidget.background": "#211914",
      "editorHoverWidget.border": "#D69A7038",
      "editorSuggestWidget.background": "#211914",
      "editorSuggestWidget.border": "#D69A7038",
      "editorSuggestWidget.selectedBackground": "#DF8E5C2E",
      "diffEditor.insertedTextBackground": "#22C55E24",
      "diffEditor.removedTextBackground": "#EF444424",
      "diffEditor.insertedLineBackground": "#22C55E16",
      "diffEditor.removedLineBackground": "#EF444416",
      "scrollbarSlider.background": "#E2B29028",
      "scrollbarSlider.hoverBackground": "#DF8E5C55",
      "scrollbarSlider.activeBackground": "#DF8E5C88",
    },
  });

  monacoInstance.editor.defineTheme(ALABASTER_OPTICS_LIGHT_THEME, {
    base: "vs",
    inherit: true,
    rules: [
      { token: "", foreground: "14171C", background: "F5F7FA" },
      { token: "comment", foreground: "6B7480", fontStyle: "italic" },
      { token: "keyword", foreground: "1F4E8C", fontStyle: "bold" },
      { token: "keyword.control", foreground: "1F4E8C", fontStyle: "bold" },
      { token: "storage", foreground: "2E435A", fontStyle: "bold" },
      { token: "type", foreground: "5B3B96" },
      { token: "type.identifier", foreground: "5B3B96" },
      { token: "string", foreground: "0F6E4E" },
      { token: "number", foreground: "8C4A12" },
      { token: "constant", foreground: "2E435A" },
      { token: "operator", foreground: "2E435A" },
    ],
    colors: {
      "editor.background": "#F5F7FA",
      "editor.foreground": "#14171C",
      "editorCursor.foreground": "#2E435A",
      "editor.lineHighlightBackground": "#E7EDF499",
      "editor.selectionBackground": "#2E435A29",
      "editor.inactiveSelectionBackground": "#2E435A16",
      "editorLineNumber.foreground": "#7D8896",
      "editorLineNumber.activeForeground": "#2E435A",
      "editorGutter.background": "#EDF1F6",
      "editorWidget.background": "#F8FAFC",
      "editorWidget.border": "#C2CBD6",
      "editorHoverWidget.background": "#FFFFFF",
      "editorHoverWidget.border": "#C2CBD6",
      "editorSuggestWidget.background": "#FFFFFF",
      "editorSuggestWidget.border": "#C2CBD6",
      "editorSuggestWidget.selectedBackground": "#2E435A1A",
      "diffEditor.insertedTextBackground": "#15803D1F",
      "diffEditor.removedTextBackground": "#B91C1C1F",
      "scrollbarSlider.background": "#2E435A24",
      "scrollbarSlider.hoverBackground": "#2E435A48",
    },
  });

  monacoInstance.editor.defineTheme(ALABASTER_OPTICS_DARK_THEME, {
    base: "vs-dark",
    inherit: true,
    rules: [
      { token: "", foreground: "EDF2F7", background: "11151B" },
      { token: "comment", foreground: "8892A0", fontStyle: "italic" },
      { token: "keyword", foreground: "93B4D8", fontStyle: "bold" },
      { token: "keyword.control", foreground: "93B4D8", fontStyle: "bold" },
      { token: "storage", foreground: "7DA2CB", fontStyle: "bold" },
      { token: "type", foreground: "C4B5FD" },
      { token: "string", foreground: "86EFAC" },
      { token: "number", foreground: "FCD34D" },
      { token: "constant", foreground: "7DD3FC" },
      { token: "operator", foreground: "93B4D8" },
    ],
    colors: {
      "editor.background": "#11151B",
      "editor.foreground": "#EDF2F7",
      "editorCursor.foreground": "#9CB8D6",
      "editor.lineHighlightBackground": "#1A2029",
      "editor.selectionBackground": "#587A9E44",
      "editor.inactiveSelectionBackground": "#587A9E24",
      "editorLineNumber.foreground": "#667486",
      "editorLineNumber.activeForeground": "#9CB8D6",
      "editorGutter.background": "#0E1116",
      "editorWidget.background": "#161B23",
      "editorWidget.border": "#445060",
      "editorHoverWidget.background": "#1A2029",
      "editorHoverWidget.border": "#445060",
      "editorSuggestWidget.background": "#1A2029",
      "editorSuggestWidget.border": "#445060",
      "editorSuggestWidget.selectedBackground": "#587A9E36",
      "diffEditor.insertedTextBackground": "#22C55E24",
      "diffEditor.removedTextBackground": "#EF444424",
      "scrollbarSlider.background": "#9CB8D624",
      "scrollbarSlider.hoverBackground": "#9CB8D64D",
    },
  });

  monacoInstance.editor.defineTheme(APPLE_LIQUID_LIGHT_THEME, {
    base: "vs",
    inherit: true,
    rules: [
      { token: "", foreground: "0B0D12", background: "F5F9FD" },
      { token: "comment", foreground: "6C7986", fontStyle: "italic" },
      { token: "keyword", foreground: "9B2393", fontStyle: "bold" },
      { token: "keyword.control", foreground: "9B2393", fontStyle: "bold" },
      { token: "storage", foreground: "9B2393", fontStyle: "bold" },
      { token: "type", foreground: "3900A0" },
      { token: "type.identifier", foreground: "3900A0" },
      { token: "class.name", foreground: "3900A0", fontStyle: "bold" },
      { token: "string", foreground: "C41A16" },
      { token: "number", foreground: "1C00CF" },
      { token: "constant", foreground: "007AFF" },
      { token: "operator", foreground: "0B0D12" },
    ],
    colors: {
      "editor.background": "#F5F9FD",
      "editor.foreground": "#0B0D12",
      "editorCursor.foreground": "#007AFF",
      "editor.lineHighlightBackground": "#E5F0FC99",
      "editor.selectionBackground": "#007AFF29",
      "editor.inactiveSelectionBackground": "#007AFF14",
      "editorLineNumber.foreground": "#8694A6",
      "editorLineNumber.activeForeground": "#007AFF",
      "editorGutter.background": "#EDF4FC",
      "editorWidget.background": "#FFFFFF",
      "editorWidget.border": "#D1DFEE",
      "editorHoverWidget.background": "#FFFFFF",
      "editorHoverWidget.border": "#D1DFEE",
      "editorSuggestWidget.background": "#FFFFFF",
      "editorSuggestWidget.border": "#D1DFEE",
      "editorSuggestWidget.selectedBackground": "#007AFF1C",
      "diffEditor.insertedTextBackground": "#15803D1F",
      "diffEditor.removedTextBackground": "#D700151F",
      "scrollbarSlider.background": "#007AFF24",
      "scrollbarSlider.hoverBackground": "#007AFF4C",
    },
  });

  monacoInstance.editor.defineTheme(APPLE_LIQUID_DARK_THEME, {
    base: "vs-dark",
    inherit: true,
    rules: [
      { token: "", foreground: "F3F7FC", background: "0D121E" },
      { token: "comment", foreground: "7F91AB", fontStyle: "italic" },
      { token: "keyword", foreground: "FC5FA3", fontStyle: "bold" },
      { token: "keyword.control", foreground: "FC5FA3", fontStyle: "bold" },
      { token: "storage", foreground: "FC5FA3", fontStyle: "bold" },
      { token: "type", foreground: "5DD8FF" },
      { token: "type.identifier", foreground: "5DD8FF" },
      { token: "string", foreground: "FC6A5D" },
      { token: "number", foreground: "D0BF69" },
      { token: "constant", foreground: "5AACFF" },
      { token: "operator", foreground: "A1B6D4" },
    ],
    colors: {
      "editor.background": "#0D121E",
      "editor.foreground": "#F3F7FC",
      "editorCursor.foreground": "#0A84FF",
      "editor.lineHighlightBackground": "#172034",
      "editor.selectionBackground": "#0A84FF42",
      "editor.inactiveSelectionBackground": "#0A84FF22",
      "editorLineNumber.foreground": "#5B6D88",
      "editorLineNumber.activeForeground": "#0A84FF",
      "editorGutter.background": "#0A0E18",
      "editorWidget.background": "#121828",
      "editorWidget.border": "#2E3E5C",
      "editorHoverWidget.background": "#161E32",
      "editorHoverWidget.border": "#2E3E5C",
      "editorSuggestWidget.background": "#161E32",
      "editorSuggestWidget.border": "#2E3E5C",
      "editorSuggestWidget.selectedBackground": "#0A84FF38",
      "diffEditor.insertedTextBackground": "#22C55E24",
      "diffEditor.removedTextBackground": "#FF453A24",
      "scrollbarSlider.background": "#5AACFF26",
      "scrollbarSlider.hoverBackground": "#5AACFF52",
    },
  });
}

const EXT_TO_MONACO_LANG: Record<string, string> = {
  ts: "typescript",
  tsx: "typescript",
  mts: "typescript",
  cts: "typescript",
  js: "javascript",
  jsx: "javascript",
  mjs: "javascript",
  cjs: "javascript",
  py: "python",
  pyi: "python",
  json: "json",
  css: "css",
  scss: "scss",
  less: "less",
  html: "html",
  htm: "html",
  xml: "xml",
  svg: "xml",
  sql: "sql",
  rs: "rust",
  md: "markdown",
  mdx: "markdown",
  yml: "yaml",
  yaml: "yaml",
  toml: "ini",
  ini: "ini",
  sh: "shell",
  bash: "shell",
  ps1: "powershell",
  psm1: "powershell",
  dockerfile: "dockerfile",
  txt: "plaintext",
};

export function inferMonacoLanguage(relPath: string): string {
  const lower = relPath.toLowerCase();
  if (lower.endsWith("dockerfile") || lower.includes("/dockerfile.")) {
    return "dockerfile";
  }
  const dotIdx = lower.lastIndexOf(".");
  if (dotIdx < 0) return "plaintext";
  return EXT_TO_MONACO_LANG[lower.slice(dotIdx + 1)] ?? "plaintext";
}

export interface ParsedFileDiff {
  path: string;
  original: string;
  modified: string;
}

/** Parse a unified git diff patch into per-file original/modified previews for Monaco DiffEditor. */
export function parseUnifiedDiffByFile(diffPatch: string): ParsedFileDiff[] {
  if (!diffPatch.trim()) return [];

  const fileBlocks = diffPatch.split(/^diff --git /m).filter(Boolean);
  const results: ParsedFileDiff[] = [];

  for (const block of fileBlocks) {
    const lines = block.split(/\r?\n/);
    const header = lines[0] ?? "";
    const match = header.match(/^a\/(.+?)\s+b\/(.+)$/);
    let filePath = match?.[2] ?? "";

    const origLines: string[] = [];
    const modLines: string[] = [];
    let inHunk = false;

    for (let i = 1; i < lines.length; i += 1) {
      const line = lines[i];
      if (!inHunk) {
        if (line.startsWith("+++ ")) {
          const cand = line.slice(4).trim();
          if (cand.startsWith("b/")) {
            filePath = cand.slice(2);
          } else if (cand !== "/dev/null" && !filePath) {
            filePath = cand;
          }
          continue;
        }
        if (line.startsWith("@@")) {
          inHunk = true;
          continue;
        }
        continue;
      }

      if (line.startsWith("@@")) {
        if (origLines.length > 0 || modLines.length > 0) {
          origLines.push("");
          modLines.push("");
        }
        continue;
      }
      if (line.startsWith("\\ No newline")) {
        continue;
      }
      if (line.startsWith("-")) {
        origLines.push(line.slice(1));
      } else if (line.startsWith("+")) {
        modLines.push(line.slice(1));
      } else if (line.startsWith(" ")) {
        const text = line.slice(1);
        origLines.push(text);
        modLines.push(text);
      } else {
        origLines.push(line);
        modLines.push(line);
      }
    }

    if (filePath || origLines.length > 0 || modLines.length > 0) {
      results.push({
        path: filePath || "patch.diff",
        original: origLines.join("\n"),
        modified: modLines.join("\n"),
      });
    }
  }

  return results;
}
