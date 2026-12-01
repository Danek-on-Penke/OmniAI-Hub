/** Fallback session authentication screen when running outside Vite dev middleware. */

import { KeyRound, RefreshCw } from "lucide-react";
import { useState, type FormEvent } from "react";
import {
  buildSessionCredentials,
  HubApiClient,
  saveManualSession,
  type SessionCredentials,
} from "../api/client";

interface AuthGateModalProps {
  errorMessage: string | null;
  onRetryAutoDev: () => Promise<void>;
  onAuthenticated: (creds: SessionCredentials) => void;
}

export function AuthGateModal({
  errorMessage,
  onRetryAutoDev,
  onAuthenticated,
}: AuthGateModalProps) {
  const [host, setHost] = useState("127.0.0.1");
  const [port, setPort] = useState("18470");
  const [token, setToken] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [localError, setLocalError] = useState<string | null>(errorMessage);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const cleanToken = token.trim();
    if (!cleanToken) return;
    setSubmitting(true);
    setLocalError(null);
    try {
      const creds = buildSessionCredentials(
        host,
        Number.parseInt(port, 10) || 18470,
        cleanToken,
        "manual",
      );
      const client = new HubApiClient(creds);
      await client.listProviders();
      saveManualSession(creds);
      onAuthenticated(creds);
    } catch (err) {
      setLocalError(
        err instanceof Error
          ? err.message
          : "Не удалось авторизоваться по указанному токену",
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="app-ambient-canvas flex h-full items-center justify-center p-4 text-hub-text">
      <div className="glass-island-strong w-full max-w-md rounded-2xl p-6">
        <div className="mb-5 flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-hub-border bg-hub-accentTint text-hub-accentText">
            <KeyRound className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-base font-semibold tracking-tight text-hub-text">
              Подключение к OmniAI Hub
            </h1>
            <p className="text-xs text-hub-textMuted">
              Введите временный Bearer-токен локального шлюза
            </p>
          </div>
        </div>

        {(localError || errorMessage) && (
          <div className="mb-4 rounded-xl border border-hub-err/35 bg-hub-errBg px-3 py-2 text-xs text-hub-err">
            {localError ?? errorMessage}
          </div>
        )}

        {import.meta.env.DEV && (
          <button
            type="button"
            onClick={() => void onRetryAutoDev()}
            className="mb-4 flex w-full items-center justify-center gap-2 rounded-xl border border-hub-border bg-hub-panel px-3 py-2 text-xs font-medium text-hub-text transition hover:bg-hub-elevated focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/35"
          >
            <RefreshCw className="h-3.5 w-3.5 text-hub-textSecondary" />
            <span>Повторить чтение dev-session.json</span>
          </button>
        )}

        <form onSubmit={(e) => void handleSubmit(e)} className="space-y-3">
          <div className="grid grid-cols-3 gap-2.5">
            <div className="col-span-2">
              <label
                htmlFor="auth-host"
                className="mb-1 block text-xs font-medium text-hub-textSecondary"
              >
                Адрес хоста
              </label>
              <input
                id="auth-host"
                type="text"
                value={host}
                onChange={(e) => setHost(e.target.value)}
                className="w-full rounded-lg border border-hub-border bg-hub-panel px-3 py-1.5 font-mono text-xs text-hub-text outline-none transition focus:border-hub-borderStrong focus:ring-2 focus:ring-hub-accent/20"
              />
            </div>
            <div>
              <label
                htmlFor="auth-port"
                className="mb-1 block text-xs font-medium text-hub-textSecondary"
              >
                Порт
              </label>
              <input
                id="auth-port"
                type="number"
                value={port}
                onChange={(e) => setPort(e.target.value)}
                className="tabular-nums w-full rounded-lg border border-hub-border bg-hub-panel px-3 py-1.5 font-mono text-xs text-hub-text outline-none transition focus:border-hub-borderStrong focus:ring-2 focus:ring-hub-accent/20"
              />
            </div>
          </div>

          <div>
            <label
              htmlFor="auth-token"
              className="mb-1 block text-xs font-medium text-hub-textSecondary"
            >
              Токен сессии
            </label>
            <input
              id="auth-token"
              type="password"
              value={token}
              onChange={(e) => setToken(e.target.value)}
              placeholder="Вставьте boot_session_token..."
              className="w-full rounded-lg border border-hub-border bg-hub-panel px-3 py-1.5 text-xs text-hub-text placeholder:text-hub-textMuted outline-none transition focus:border-hub-borderStrong focus:ring-2 focus:ring-hub-accent/20"
            />
          </div>

          <button
            type="submit"
            disabled={!token.trim() || submitting}
            className="w-full rounded-xl bg-hub-accent py-2 text-xs font-semibold text-hub-accentFg transition hover:bg-hub-accentHover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/40 disabled:opacity-45"
          >
            {submitting ? "Подключение..." : "Подключиться"}
          </button>
        </form>
      </div>
    </div>
  );
}
