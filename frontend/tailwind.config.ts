import typography from "@tailwindcss/typography";
import type { Config } from "tailwindcss";

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  darkMode: "class",
  theme: {
    extend: {
      fontFamily: {
        sans: [
          '"Segoe UI Variable Text"',
          '"Inter"',
          '"Segoe UI"',
          "system-ui",
          "-apple-system",
          "sans-serif",
        ],
        mono: [
          '"JetBrains Mono"',
          '"Cascadia Mono"',
          '"Cascadia Code"',
          '"Consolas"',
          "monospace",
        ],
      },
      colors: {
        hub: {
          bg: "rgb(var(--hub-bg) / <alpha-value>)",
          panel: "rgb(var(--hub-panel) / <alpha-value>)",
          elevated: "rgb(var(--hub-elevated) / <alpha-value>)",
          surface: "rgb(var(--hub-surface) / <alpha-value>)",
          border: "rgb(var(--hub-border) / <alpha-value>)",
          borderStrong: "rgb(var(--hub-border-strong) / <alpha-value>)",
          text: "rgb(var(--hub-text) / <alpha-value>)",
          textSecondary: "rgb(var(--hub-text-secondary) / <alpha-value>)",
          textMuted: "rgb(var(--hub-text-muted) / <alpha-value>)",
          accent: "rgb(var(--hub-accent) / <alpha-value>)",
          accentHover: "rgb(var(--hub-accent-hover) / <alpha-value>)",
          accentFg: "rgb(var(--hub-accent-fg) / <alpha-value>)",
          accentTint: "rgb(var(--hub-accent-tint) / <alpha-value>)",
          accentText: "rgb(var(--hub-accent-text) / <alpha-value>)",
          ok: "rgb(var(--status-ok) / <alpha-value>)",
          okBg: "rgb(var(--status-ok-bg) / <alpha-value>)",
          warn: "rgb(var(--status-warn) / <alpha-value>)",
          warnBg: "rgb(var(--status-warn-bg) / <alpha-value>)",
          err: "rgb(var(--status-err) / <alpha-value>)",
          errBg: "rgb(var(--status-err-bg) / <alpha-value>)",
          info: "rgb(var(--status-info) / <alpha-value>)",
          infoBg: "rgb(var(--status-info-bg) / <alpha-value>)",
        },
      },
    },
  },
  plugins: [typography],
} satisfies Config;
