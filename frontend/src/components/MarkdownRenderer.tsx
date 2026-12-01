/** Markdown, GFM table, and token-driven syntax-highlighted code block renderer with Copy button. */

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
    <div className="not-prose my-3 overflow-hidden rounded-xl border border-[var(--code-border)] bg-[var(--code-bg)] text-[var(--code-text)]">
      <div className="flex items-center justify-between border-b border-[var(--code-border)] bg-[var(--code-header-bg)] px-3 py-1.5 text-xs text-hub-textSecondary">
        <span className="font-mono text-[11px] uppercase tracking-wider text-hub-textSecondary">
          {lang}
        </span>
        <button
          type="button"
          onClick={() => void handleCopy()}
          className="inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-xs text-hub-textSecondary transition hover:bg-hub-elevated hover:text-hub-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/35"
        >
          {copied ? (
            <>
              <Check className="h-3.5 w-3.5 text-hub-ok" />
              <span className="text-hub-ok">Скопировано</span>
            </>
          ) : (
            <>
              <Copy className="h-3.5 w-3.5" />
              <span>Копировать</span>
            </>
          )}
        </button>
      </div>
      <pre className="m-0 overflow-x-auto p-3 font-mono text-xs leading-relaxed">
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
        className="rounded-md border border-hub-border/70 bg-hub-elevated/80 px-1.5 py-0.5 font-mono text-[0.84em] text-hub-text"
        {...props}
      >
        {children}
      </code>
    );
  },
  table({ children }) {
    return (
      <div className="not-prose my-3 overflow-x-auto rounded-xl border border-hub-border bg-hub-panel">
        <table className="min-w-full border-collapse divide-y divide-hub-border text-left text-xs">
          {children}
        </table>
      </div>
    );
  },
  thead({ children }) {
    return <thead className="bg-hub-elevated/70">{children}</thead>;
  },
  th({ children }) {
    return (
      <th className="border-b border-hub-border px-3 py-2 font-semibold text-hub-text">
        {children}
      </th>
    );
  },
  td({ children }) {
    return (
      <td className="border-t border-hub-border/70 px-3 py-2 text-hub-textSecondary">
        {children}
      </td>
    );
  },
};

export function MarkdownRenderer({ content }: { content: string }) {
  return (
    <div className="prose prose-sm max-w-none break-words text-hub-text prose-headings:text-hub-text prose-p:leading-relaxed prose-p:text-hub-text prose-a:text-hub-accentText prose-strong:text-hub-text prose-li:text-hub-text prose-li:marker:text-hub-textMuted prose-blockquote:border-hub-borderStrong prose-blockquote:text-hub-textSecondary prose-hr:border-hub-border">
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
