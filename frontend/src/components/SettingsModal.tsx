/** Settings modal: Keyring secret management (never echoed back), provider toggles, ping, and Geo-Drift checks. */

import {
  Activity,
  Check,
  CheckCircle2,
  Clock,
  Copy,
  Globe,
  KeyRound,
  Puzzle,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  Trash2,
  X,
  XCircle,
} from "lucide-react";
import { useEffect, useState } from "react";
import type { SettingsTab } from "../store/useHubStore";
import type {
  GeoCheckResult,
  HandoffClientInfo,
  PairingStartResponse,
  PingResult,
  ProviderStatus,
  ProxyProfileStatus,
} from "../types/api";

interface SettingsModalProps {
  open: boolean;
  activeTab: SettingsTab;
  providers: ProviderStatus[];
  proxies: ProxyProfileStatus[];
  handoffClients: HandoffClientInfo[];
  onTabChange: (tab: SettingsTab) => void;
  onClose: () => void;
  onToggleProvider: (providerId: string, enabled: boolean) => Promise<void>;
  onSaveSecret: (providerId: string, secretValue: string) => Promise<void>;
  onDeleteSecret: (providerId: string) => Promise<void>;
  onPingProvider: (providerId: string) => Promise<PingResult>;
  onResetCircuit: (providerId: string) => Promise<void>;
  onCheckAllGeo: (profileId?: string) => Promise<GeoCheckResult[]>;
  onStartExtensionPairing: () => Promise<PairingStartResponse>;
  onRevokeHandoffClient: (clientId: string) => Promise<void>;
  onRefreshHandoffClients: () => Promise<void>;
}

export function SettingsModal({
  open,
  activeTab,
  providers,
  proxies,
  handoffClients,
  onTabChange,
  onClose,
  onToggleProvider,
  onSaveSecret,
  onDeleteSecret,
  onPingProvider,
  onResetCircuit,
  onCheckAllGeo,
  onStartExtensionPairing,
  onRevokeHandoffClient,
  onRefreshHandoffClients,
}: SettingsModalProps) {
  const [secretDrafts, setSecretDrafts] = useState<Record<string, string>>({});
  const [busyProviderId, setBusyProviderId] = useState<string | null>(null);
  const [pingResults, setPingResults] = useState<Record<string, PingResult>>(
    {},
  );
  const [geoChecking, setGeoChecking] = useState(false);
  const [geoResults, setGeoResults] = useState<GeoCheckResult[] | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [pairingInfo, setPairingInfo] = useState<PairingStartResponse | null>(
    null,
  );
  const [pairingSecondsLeft, setPairingSecondsLeft] = useState<number>(0);
  const [pairingBusy, setPairingBusy] = useState(false);
  const [copiedCode, setCopiedCode] = useState(false);
  const [revokingClientId, setRevokingClientId] = useState<string | null>(null);

  useEffect(() => {
    if (!open || !pairingInfo) return;
    const expiresMs = Date.parse(pairingInfo.expires_at);
    const tick = () => {
      if (Number.isNaN(expiresMs)) {
        setPairingSecondsLeft(0);
        return;
      }
      const left = Math.max(0, Math.ceil((expiresMs - Date.now()) / 1000));
      setPairingSecondsLeft(left);
    };
    const timer = window.setInterval(tick, 250);
    return () => window.clearInterval(timer);
  }, [open, pairingInfo]);

  if (!open) return null;

  const handleSaveKey = async (providerId: string) => {
    const val = (secretDrafts[providerId] ?? "").trim();
    if (!val) return;
    setBusyProviderId(providerId);
    setActionError(null);
    try {
      await onSaveSecret(providerId, val);
      setSecretDrafts((prev) => ({ ...prev, [providerId]: "" }));
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Ошибка сохранения ключа");
    } finally {
      setBusyProviderId(null);
    }
  };

  const handleDeleteKey = async (providerId: string) => {
    setBusyProviderId(providerId);
    setActionError(null);
    try {
      await onDeleteSecret(providerId);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Ошибка удаления ключа");
    } finally {
      setBusyProviderId(null);
    }
  };

  const handlePing = async (providerId: string) => {
    setBusyProviderId(providerId);
    setActionError(null);
    try {
      const res = await onPingProvider(providerId);
      setPingResults((prev) => ({ ...prev, [providerId]: res }));
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Ошибка проверки соединения");
    } finally {
      setBusyProviderId(null);
    }
  };

  const handleCheckGeo = async (profileId?: string) => {
    setGeoChecking(true);
    setActionError(null);
    try {
      const results = await onCheckAllGeo(profileId);
      setGeoResults(results);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Ошибка проверки прокси");
    } finally {
      setGeoChecking(false);
    }
  };

  const handleStartPairing = async () => {
    setPairingBusy(true);
    setActionError(null);
    setCopiedCode(false);
    try {
      const started = await onStartExtensionPairing();
      setPairingInfo(started);
      setPairingSecondsLeft(started.ttl_seconds);
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Ошибка генерации кода сопряжения",
      );
    } finally {
      setPairingBusy(false);
    }
  };

  const handleCopyCode = async () => {
    if (!pairingInfo?.pairing_code) return;
    try {
      await navigator.clipboard.writeText(pairingInfo.pairing_code);
      setCopiedCode(true);
      window.setTimeout(() => setCopiedCode(false), 1800);
    } catch {
      setActionError("Не удалось скопировать код в буфер обмена");
    }
  };

  const handleRevokeClient = async (clientId: string) => {
    setRevokingClientId(clientId);
    setActionError(null);
    try {
      await onRevokeHandoffClient(clientId);
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Ошибка отзыва расширения",
      );
    } finally {
      setRevokingClientId(null);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
      onClick={onClose}
    >
      <div
        className="flex max-h-[86vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-hub-border bg-hub-panel shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between border-b border-hub-border px-5 py-3.5">
          <div>
            <h2 className="text-sm font-semibold text-white">
              Настройки провайдеров, Keyring и Proxy
            </h2>
            <p className="text-[11px] text-slate-400">
              API-ключи сохраняются в Windows Credential Manager (keyring) и
              никогда не возвращаются в браузер.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 transition hover:bg-hub-elevated hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Tabs */}
        <div className="flex gap-1 border-b border-hub-border bg-[#0e131d] px-5 pt-2">
          <button
            type="button"
            onClick={() => onTabChange("providers")}
            className={`inline-flex items-center gap-1.5 rounded-t-lg px-3.5 py-2 text-xs font-medium transition ${
              activeTab === "providers"
                ? "border border-b-0 border-hub-border bg-hub-panel text-white"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <KeyRound className="h-3.5 w-3.5" />
            <span>Провайдеры и ключи ({providers.length})</span>
          </button>
          <button
            type="button"
            onClick={() => onTabChange("proxies")}
            className={`inline-flex items-center gap-1.5 rounded-t-lg px-3.5 py-2 text-xs font-medium transition ${
              activeTab === "proxies"
                ? "border border-b-0 border-hub-border bg-hub-panel text-white"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <Globe className="h-3.5 w-3.5" />
            <span>Прокси и Geo-Drift ({proxies.length})</span>
          </button>
          <button
            type="button"
            onClick={() => onTabChange("extension")}
            className={`inline-flex items-center gap-1.5 rounded-t-lg px-3.5 py-2 text-xs font-medium transition ${
              activeTab === "extension"
                ? "border border-b-0 border-hub-border bg-hub-panel text-white"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <Puzzle className="h-3.5 w-3.5" />
            <span>Расширение (Контур D) ({handoffClients.length})</span>
          </button>
        </div>

        {actionError && (
          <div className="border-b border-rose-500/30 bg-rose-950/30 px-5 py-2 text-xs text-rose-300">
            {actionError}
          </div>
        )}

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-5">
          {activeTab === "providers" ? (
            <div className="space-y-3">
              {providers.map((prov) => {
                const draft = secretDrafts[prov.id] ?? "";
                const ping = pingResults[prov.id];
                const isBusy = busyProviderId === prov.id;
                const supportsSecret =
                  prov.contour === "direct_api" && prov.id !== "mock";

                return (
                  <div
                    key={prov.id}
                    className="rounded-xl border border-hub-border bg-hub-bg/70 p-3.5"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2.5">
                        <input
                          type="checkbox"
                          checked={prov.enabled}
                          onChange={(e) =>
                            void onToggleProvider(prov.id, e.target.checked)
                          }
                          className="h-4 w-4 rounded border-hub-border bg-hub-panel accent-hub-accent"
                          title="Включить / отключить провайдера"
                        />
                        <div>
                          <div className="flex items-center gap-2 text-xs font-semibold text-white">
                            <span>{prov.display_name}</span>
                            <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] font-normal text-slate-300">
                              {prov.contour}
                            </span>
                            <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] font-normal text-sky-300">
                              {prov.proxy_policy}
                              {prov.geo_pin_country
                                ? ` · ${prov.geo_pin_country}`
                                : ""}
                            </span>
                          </div>
                          <div className="mt-0.5 font-mono text-[10px] text-slate-500">
                            {prov.base_url ?? prov.runtime_endpoint ?? "—"}
                          </div>
                        </div>
                      </div>

                      <div className="flex items-center gap-2">
                        {prov.circuit_state !== "CLOSED" && (
                          <button
                            type="button"
                            onClick={() => void onResetCircuit(prov.id)}
                            className="inline-flex items-center gap-1 rounded-lg border border-amber-500/40 bg-amber-500/10 px-2.5 py-1 text-[11px] font-medium text-amber-300 hover:bg-amber-500/20"
                          >
                            <RotateCcw className="h-3 w-3" />
                            <span>Сбросить {prov.circuit_state}</span>
                          </button>
                        )}
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => void handlePing(prov.id)}
                          className="inline-flex items-center gap-1 rounded-lg border border-hub-border bg-hub-panel px-2.5 py-1 text-[11px] font-medium text-slate-200 transition hover:border-slate-500 hover:bg-hub-elevated disabled:opacity-50"
                        >
                          <Activity className="h-3 w-3 text-sky-400" />
                          <span>Проверить соединение / Прокси</span>
                        </button>
                      </div>
                    </div>

                    {supportsSecret && (
                      <div className="mt-3 flex flex-wrap items-center gap-2">
                        <span
                          className={`rounded-md px-2 py-1 text-[11px] font-medium ${
                            prov.has_secret
                              ? "bg-emerald-500/15 text-emerald-300"
                              : "bg-slate-800 text-slate-400"
                          }`}
                        >
                          {prov.has_secret
                            ? "Ключ в Keyring задан"
                            : "Ключ не задан"}
                        </span>
                        <input
                          type="password"
                          value={draft}
                          onChange={(e) =>
                            setSecretDrafts((prev) => ({
                              ...prev,
                              [prov.id]: e.target.value,
                            }))
                          }
                          placeholder={
                            prov.has_secret
                              ? "Введите новый ключ для обновления..."
                              : "Вставьте API-ключ..."
                          }
                          className="min-w-[220px] flex-1 rounded-lg border border-hub-border bg-hub-panel px-2.5 py-1 text-xs text-slate-100 placeholder-slate-500 outline-none focus:border-hub-accent"
                        />
                        <button
                          type="button"
                          disabled={!draft.trim() || isBusy}
                          onClick={() => void handleSaveKey(prov.id)}
                          className="rounded-lg bg-hub-accent px-3 py-1 text-xs font-medium text-white transition hover:bg-hub-accentHover disabled:opacity-40"
                        >
                          Сохранить в Keyring
                        </button>
                        {prov.has_secret && (
                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => void handleDeleteKey(prov.id)}
                            title="Удалить ключ из Windows Credential Manager"
                            className="inline-flex items-center gap-1 rounded-lg border border-rose-500/40 bg-rose-500/10 px-2.5 py-1 text-xs text-rose-300 hover:bg-rose-500/20 disabled:opacity-40"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                            <span>Удалить</span>
                          </button>
                        )}
                      </div>
                    )}

                    {ping && (
                      <div
                        className={`mt-2.5 flex items-center gap-2 rounded-lg border px-2.5 py-1.5 text-[11px] ${
                          ping.ok
                            ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                            : "border-rose-500/30 bg-rose-500/10 text-rose-300"
                        }`}
                      >
                        {ping.ok ? (
                          <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
                        ) : (
                          <XCircle className="h-3.5 w-3.5 shrink-0" />
                        )}
                        <span>
                          <strong>{ping.health}</strong> ({ping.latency_ms} ms)
                          {ping.egress_country
                            ? ` · Egress: ${ping.egress_country} (${ping.egress_ip ?? "—"})`
                            : ""}
                          {" — "}
                          {ping.detail}
                        </span>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          ) : (
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <p className="text-xs text-slate-400">
                  Проверка Geo-Drift гарантирует, что запросы к чувствительным
                  провайдерам (например, Gemini) никогда не уйдут без
                  совпадения страны выхода.
                </p>
                <button
                  type="button"
                  disabled={geoChecking}
                  onClick={() => void handleCheckGeo()}
                  className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-hub-accent px-3 py-1.5 text-xs font-medium text-white transition hover:bg-hub-accentHover disabled:opacity-50"
                >
                  <Globe className="h-3.5 w-3.5" />
                  <span>
                    {geoChecking ? "Проверка..." : "Проверить все прокси"}
                  </span>
                </button>
              </div>

              {proxies.map((px) => (
                <div
                  key={px.id}
                  className="rounded-xl border border-hub-border bg-hub-bg/70 p-3.5 text-xs"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-2 font-semibold text-white">
                        <span>{px.name}</span>
                        <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-sky-300">
                          {px.proxy_policy}
                        </span>
                      </div>
                      <div className="mt-1 font-mono text-[11px] text-slate-400">
                        {px.proxy_policy === "DIRECT"
                          ? "Прямое соединение (trust_env=False)"
                          : px.proxy_policy === "PROXY_POOL"
                            ? `Нод в пуле: ${px.pool_nodes_count}`
                            : `${px.scheme ?? "socks5h"}://${px.host ?? "?"}:${px.port ?? "?"}`}
                      </div>
                    </div>

                    <div className="flex items-center gap-2">
                      <span
                        className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                          px.is_healthy
                            ? "bg-emerald-500/15 text-emerald-300"
                            : "bg-rose-500/15 text-rose-300"
                        }`}
                      >
                        {px.is_healthy ? (
                          <CheckCircle2 className="h-3 w-3" />
                        ) : (
                          <ShieldAlert className="h-3 w-3" />
                        )}
                        <span>{px.is_healthy ? "Healthy" : "Blocked / Unhealthy"}</span>
                      </span>
                      <button
                        type="button"
                        disabled={geoChecking}
                        onClick={() => void handleCheckGeo(px.id)}
                        className="rounded-lg border border-hub-border bg-hub-panel px-2.5 py-1 text-[11px] text-slate-200 hover:bg-hub-elevated disabled:opacity-50"
                      >
                        Проверить
                      </button>
                    </div>
                  </div>
                  {(px.expected_country || px.last_egress_country || px.last_egress_ip) && (
                    <div className="mt-2 font-mono text-[11px] text-slate-400">
                      Ожидаемая страна: {px.expected_country ?? "—"} · Последний
                      IP: {px.last_egress_ip ?? "—"} (
                      {px.last_egress_country ?? "—"})
                    </div>
                  )}
                </div>
              ))}

              {geoResults && (
                <div className="rounded-xl border border-hub-border bg-hub-bg p-3 text-xs">
                  <div className="mb-1.5 font-semibold text-slate-200">
                    Результаты последней проверки:
                  </div>
                  <ul className="space-y-1 font-mono text-[11px]">
                    {geoResults.map((r) => (
                      <li
                        key={r.proxy_profile_id}
                        className={
                          r.is_healthy ? "text-emerald-300" : "text-rose-300"
                        }
                      >
                        {r.proxy_profile_id}: {r.is_healthy ? "OK" : "FAIL"} ·
                        country={r.actual_country ?? "—"} (expected{" "}
                        {r.expected_country ?? "—"}) · {r.detail}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}

          {activeTab === "extension" && (
            <div className="space-y-4">
              <div className="rounded-xl border border-hub-border bg-[#0f141e] p-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-200">
                      Сопряжение браузерного расширения MV3 (Контур D)
                    </h3>
                    <p className="mt-1 text-[11px] text-slate-400">
                      Установите расширение из папки <code className="text-slate-200">extension/</code> (Chrome / Яндекс Браузер →
                      Режим разработчика → Загрузить распакованное), затем сгенерируйте одноразовый код и введите его в popup-окне расширения.
                    </p>
                  </div>
                  <button
                    type="button"
                    disabled={pairingBusy}
                    onClick={() => void handleStartPairing()}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
                  >
                    <Puzzle className="h-3.5 w-3.5" />
                    <span>
                      {pairingBusy
                        ? "Генерация..."
                        : pairingInfo && pairingSecondsLeft > 0
                          ? "Новый код"
                          : "Сгенерировать pairing code"}
                    </span>
                  </button>
                </div>

                {pairingInfo && (
                  <div className="mt-3 rounded-lg border border-hub-border bg-hub-bg/70 p-3">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <div className="flex items-center gap-2.5">
                        <span className="text-[11px] text-slate-400">
                          Код сопряжения:
                        </span>
                        <code className="rounded border border-emerald-500/40 bg-emerald-950/30 px-3 py-1 font-mono text-base font-bold tracking-widest text-emerald-300">
                          {pairingInfo.pairing_code}
                        </code>
                        <button
                          type="button"
                          onClick={() => void handleCopyCode()}
                          className="inline-flex items-center gap-1 rounded-md border border-hub-border px-2 py-1 text-[11px] text-slate-300 hover:bg-hub-elevated"
                        >
                          {copiedCode ? (
                            <Check className="h-3.5 w-3.5 text-emerald-400" />
                          ) : (
                            <Copy className="h-3.5 w-3.5" />
                          )}
                          <span>{copiedCode ? "Скопировано" : "Копировать"}</span>
                        </button>
                      </div>

                      <div
                        className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                          pairingSecondsLeft > 15
                            ? "bg-emerald-500/15 text-emerald-300"
                            : pairingSecondsLeft > 0
                              ? "bg-amber-500/15 text-amber-300"
                              : "bg-rose-500/15 text-rose-300"
                        }`}
                      >
                        <Clock className="h-3 w-3" />
                        <span>
                          {pairingSecondsLeft > 0
                            ? `Действителен: ${pairingSecondsLeft} сек`
                            : "Срок действия истёк — сгенерируйте новый код"}
                        </span>
                      </div>
                    </div>

                    <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                      <div
                        className={`h-full transition-all duration-200 ${
                          pairingSecondsLeft > 15
                            ? "bg-emerald-500"
                            : pairingSecondsLeft > 0
                              ? "bg-amber-500"
                              : "bg-rose-500"
                        }`}
                        style={{
                          width: `${Math.min(
                            100,
                            Math.max(
                              0,
                              Math.round(
                                (pairingSecondsLeft /
                                  Math.max(1, pairingInfo.ttl_seconds)) *
                                  100,
                              ),
                            ),
                          )}%`,
                        }}
                      />
                    </div>
                  </div>
                )}
              </div>

              <div className="rounded-xl border border-hub-border bg-[#0f141e] p-4">
                <div className="mb-3 flex items-center justify-between gap-2">
                  <div>
                    <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-200">
                      Сопряжённые клиенты ({handoffClients.length})
                    </h3>
                    <p className="text-[11px] text-slate-400">
                      Привязка по HMAC-SHA256 и закреплённому Chrome Extension ID.
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => void onRefreshHandoffClients()}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-hub-border px-2.5 py-1.5 text-[11px] text-slate-200 hover:bg-hub-elevated"
                  >
                    <RefreshCw className="h-3.5 w-3.5" />
                    <span>Обновить список</span>
                  </button>
                </div>

                {handoffClients.length === 0 ? (
                  <div className="rounded-lg border border-dashed border-hub-border px-4 py-6 text-center text-xs text-slate-400">
                    Пока нет сопряжённых расширений браузера.
                  </div>
                ) : (
                  <div className="overflow-x-auto rounded-lg border border-hub-border">
                    <table className="w-full border-collapse text-left text-xs">
                      <thead className="bg-hub-bg/80 text-[11px] text-slate-400">
                        <tr>
                          <th className="px-3 py-2 font-medium">Клиент</th>
                          <th className="px-3 py-2 font-medium">Extension ID</th>
                          <th className="px-3 py-2 font-medium">Последняя активность</th>
                          <th className="px-3 py-2 font-medium">Статус</th>
                          <th className="px-3 py-2 text-right font-medium">Действие</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-hub-border/70">
                        {handoffClients.map((client) => (
                          <tr key={client.id} className="hover:bg-hub-bg/40">
                            <td className="px-3 py-2">
                              <div className="font-medium text-slate-100">
                                {client.name}
                              </div>
                              <div className="font-mono text-[10px] text-slate-500">
                                {client.id}
                              </div>
                            </td>
                            <td className="px-3 py-2 font-mono text-[11px] text-slate-300">
                              {client.pinned_extension_id}
                            </td>
                            <td className="px-3 py-2 text-[11px] text-slate-400">
                              {client.last_seen_at
                                ? new Date(client.last_seen_at).toLocaleString("ru-RU")
                                : new Date(client.created_at).toLocaleString("ru-RU")}
                            </td>
                            <td className="px-3 py-2">
                              {client.is_revoked ? (
                                <span className="inline-flex items-center gap-1 rounded-full bg-rose-500/15 px-2 py-0.5 text-[10px] text-rose-300">
                                  <XCircle className="h-3 w-3" />
                                  Отозван
                                </span>
                              ) : (
                                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2 py-0.5 text-[10px] text-emerald-300">
                                  <CheckCircle2 className="h-3 w-3" />
                                  Активен
                                </span>
                              )}
                            </td>
                            <td className="px-3 py-2 text-right">
                              <button
                                type="button"
                                disabled={
                                  client.is_revoked ||
                                  revokingClientId === client.id
                                }
                                onClick={() => void handleRevokeClient(client.id)}
                                className="inline-flex items-center gap-1 rounded-md border border-rose-500/40 px-2.5 py-1 text-[11px] font-medium text-rose-300 hover:bg-rose-950/50 disabled:cursor-not-allowed disabled:opacity-40"
                              >
                                <Trash2 className="h-3 w-3" />
                                <span>
                                  {revokingClientId === client.id
                                    ? "Отзыв..."
                                    : "Revoke"}
                                </span>
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
