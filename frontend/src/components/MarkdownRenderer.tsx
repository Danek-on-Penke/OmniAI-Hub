/** Markdown, GFM table, and syntax-highlighted code block renderer with Copy button. */

import { Check, Copy } from "lucide-react";
import { isValidElement, useState, type ReactNode } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import rehypeHighlight from "rehype-highlight";
import remarkGfm from "remark-gfm";

function extractPlainText(node: ReactNode): string {
  if (typeof node === "string" || typeof node === "number") {
    return String(node);
  }
  if (Array.isArray(node)) {
    return node.map(extractPlainText).join("");
  }
  if (isValidElement<{ children?: ReactNode }>(node)) {
    return extractPlainText(node.props.children);
  }
  return "";
}

function CodeBlockPre({ children }: { children?: ReactNode }) {
  const [copied, setCopied] = useState(false);

  let lang = "text";
  if (isValidElement<{ className?: string }>(children)) {
    const className = children.props.className ?? "";
    const match = /language-([\w-]+)/.exec(className);
    if (match?.[1]) {
      lang = match[1];
    }
  }

  const rawCode = extractPlainText(children).replace(/\n$/, "");

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(rawCode);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard API unavailable in non-secure context
    }
  };

  return (
    <div className="not-prose my-3 overflow-hidden rounded-lg border border-hub-border bg-[#0d1117]">
      <div className="flex items-center justify-between border-b border-hub-border bg-[#131924] px-3 py-1.5 text-xs text-slate-400">
        <span className="font-mono uppercase tracking-wider text-slate-300">
          {lang}
        </span>
        <button
          type="button"
          onClick={() => void handleCopy()}
          className="inline-flex items-center gap-1 rounded px-2 py-0.5 text-xs text-slate-300 transition hover:bg-slate-700/60 hover:text-white"
        >
          {copied ? (
            <>
              <Check className="h-3.5 w-3.5 text-emerald-400" />
              <span className="text-emerald-300">Скопировано</span>
            </>
          ) : (
            <>
              <Copy className="h-3.5 w-3.5" />
              <span>Копировать</span>
            </>
          )}
        </button>
      </div>
      <pre className="m-0 overflow-x-auto p-3 text-xs leading-relaxed">
        {children}
      </pre>
    </div>
  );
}

const markdownComponents: Components = {
  pre({ children }) {
    return <CodeBlockPre>{children}</CodeBlockPre>;
  },
  code({ className, children, ...props }) {
    const isBlock = Boolean(className && className.includes("language-"));
    if (isBlock) {
      return (
        <code className={className} {...props}>
          {children}
        </code>
      );
    }
    return (
      <code
        className="rounded bg-slate-800/90 px-1.5 py-0.5 font-mono text-[0.82em] text-sky-300"
        {...props}
      >
        {children}
      </code>
    );
  },
  table({ children }) {
    return (
      <div className="not-prose my-3 overflow-x-auto rounded-lg border border-hub-border bg-[#0d1117]">
        <table className="min-w-full border-collapse divide-y divide-hub-border text-left text-xs">
          {children}
        </table>
      </div>
    );
  },
  thead({ children }) {
    return <thead className="bg-hub-elevated">{children}</thead>;
  },
  th({ children }) {
    return (
      <th className="border-b border-hub-border px-3 py-2 font-semibold text-slate-200">
        {children}
      </th>
    );
  },
  td({ children }) {
    return (
      <td className="border-t border-hub-border/70 px-3 py-2 text-slate-300">
        {children}
      </td>
    );
  },
};

export function MarkdownRenderer({ content }: { content: string }) {
  return (
    <div className="prose prose-invert prose-sm max-w-none break-words prose-headings:text-slate-100 prose-p:leading-relaxed prose-a:text-sky-400 prose-strong:text-white prose-li:marker:text-slate-500">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        rehypePlugins={[rehypeHighlight]}
        components={markdownComponents}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
}
