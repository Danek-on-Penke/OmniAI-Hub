/** MV3 Service Worker: Pairing, Phase 2 HMAC auth, persistent Handoff WS, alarms keepalive, and tab dispatch. */

import { generateRandomHex } from "./crypto";
import {
  GatewayHttpError,
  buildHandoffWsUrl,
  cancelHandoffSession,
  checkGatewayHealth,
  exchangePairingCode,
  listHandoffSessions,
  postHandoffClip,
  requestHandoffToken,
  submitHandoffSessionResult,
} from "./gateway";
import {
  clearPairingStorage,
  isTokenFresh,
  loadStoredData,
  normalizeGatewayHost,
  normalizeGatewayPort,
  saveStoredPatch,
} from "./storage";
import type {
  ExtensionStateSnapshot,
  HandoffClipAction,
  HandoffClipRequest,
  HandoffDispatchPayload,
  HandoffSessionItem,
  HandoffTargetSite,
  PageContextSnapshot,
  PairingRecord,
  RuntimeRequestMessage,
} from "./types";

const KEEPALIVE_ALARM = "omniai-keepalive";
const MENU_ROOT = "omniai-root";
const MENU_OBSIDIAN = "omniai-clip-obsidian";
const MENU_CHAT_OBSIDIAN = "omniai-clip-chat-obsidian";
const MENU_PIPELINE_SLIDES = "omniai-clip-pipeline-slides";

const SITE_URL_MATCHERS: Record<HandoffTargetSite, RegExp> = {
  claude_free: /^https:\/\/([a-z0-9-]+\.)?claude\.ai\//i,
  gamma: /^https:\/\/([a-z0-9-]+\.)?gamma\.app\//i,
  alice_ai: /^https:\/\/(alice\.yandex\.ru|ya\.ru)\//i,
  suno: /^https:\/\/([a-z0-9-]+\.)?suno\.(com|ai)\//i,
};

let ws: WebSocket | null = null;
let wsConnecting = false;
let wsConnected = false;
let reconnectAttempt = 0;
let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
const activeDispatchedTabs = new Map<string, number>();

async function updateBadge(connected: boolean, hasError: boolean, sessions: HandoffSessionItem[]): Promise<void> {
  try {
    const activeCount = sessions.filter((s) =>
      ["CREATED", "DISPATCHED", "INJECTED", "AWAITING_USER_ACTION"].includes(s.status),
    ).length;
    if (hasError && !connected) {
      await chrome.action.setBadgeBackgroundColor({ color: "#ef4444" });
      await chrome.action.setBadgeText({ text: "!" });
    } else if (activeCount > 0) {
      await chrome.action.setBadgeBackgroundColor({ color: "#10b981" });
      await chrome.action.setBadgeText({ text: String(activeCount) });
    } else if (connected) {
      await chrome.action.setBadgeBackgroundColor({ color: "#10b981" });
      await chrome.action.setBadgeText({ text: "ON" });
    } else {
      await chrome.action.setBadgeBackgroundColor({ color: "#64748b" });
      await chrome.action.setBadgeText({ text: "" });
    }
  } catch {
    // Ignore badge updates if action API is unavailable
  }
}

function scheduleReconnect(delayOverrideMs?: number): void {
  if (reconnectTimer !== null) {
    clearTimeout(reconnectTimer);
  }
  const exp = Math.min(30_000, 1000 * Math.pow(2, reconnectAttempt));
  const waitMs = delayOverrideMs ?? exp;
  reconnectAttempt = Math.min(reconnectAttempt + 1, 5);
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    void ensureWsConnected(true);
  }, waitMs);
}

async function ensureValidToken(forceRefresh = false): Promise<{
  host: "127.0.0.1" | "localhost";
  port: number;
  pairing: PairingRecord;
  bearerToken: string;
} | null> {
  const data = await loadStoredData();
  if (!data.pairing) {
    return null;
  }
  if (!forceRefresh && data.token && isTokenFresh(data.token)) {
    return {
      host: data.gatewayHost,
      port: data.gatewayPort,
      pairing: data.pairing,
      bearerToken: data.token.handoff_bearer_token,
    };
  }

  try {
    const issued = await requestHandoffToken(data.gatewayHost, data.gatewayPort, data.pairing);
    await saveStoredPatch({
      token: {
        handoff_bearer_token: issued.handoff_bearer_token,
        boot_id: issued.boot_id,
        expires_at: issued.expires_at,
      },
      lastError: null,
    });
    return {
      host: data.gatewayHost,
      port: data.gatewayPort,
      pairing: data.pairing,
      bearerToken: issued.handoff_bearer_token,
    };
  } catch (err) {
    const msg =
      err instanceof GatewayHttpError && (err.status === 401 || err.status === 403)
        ? `Токен отклонён (${err.message}). Проверьте сопряжение в настройках OmniAI Hub.`
        : err instanceof Error
          ? err.message
          : "Не удалось получить Handoff-токен";
    await saveStoredPatch({ token: null, lastError: msg });
    return null;
  }
}

async function withBearerRetry<T>(
  op: (ctx: {
    host: "127.0.0.1" | "localhost";
    port: number;
    bearerToken: string;
  }) => Promise<T>,
): Promise<T> {
  const first = await ensureValidToken(false);
  if (!first) {
    throw new Error("Расширение не сопряжено с OmniAI Hub или шлюз недоступен.");
  }
  try {
    return await op(first);
  } catch (err) {
    if (err instanceof GatewayHttpError && (err.status === 401 || err.status === 403)) {
      const refreshed = await ensureValidToken(true);
      if (!refreshed) {
        throw err;
      }
      return await op(refreshed);
    }
    throw err;
  }
}

async function refreshSessions(): Promise<HandoffSessionItem[]> {
  try {
    const sessions = await withBearerRetry(({ host, port, bearerToken }) =>
      listHandoffSessions(host, port, bearerToken, 30),
    );
    await saveStoredPatch({ sessions, lastError: null });
    const data = await loadStoredData();
    await updateBadge(wsConnected, Boolean(data.lastError), sessions);
    return sessions;
  } catch (err) {
    const data = await loadStoredData();
    const message = err instanceof Error ? err.message : "Ошибка синхронизации сессий";
    if (data.pairing) {
      await saveStoredPatch({ lastError: message });
    }
    await updateBadge(wsConnected, true, data.sessions);
    return data.sessions;
  }
}

async function pingGateway(): Promise<void> {
  const data = await loadStoredData();
  try {
    const health = await checkGatewayHealth(data.gatewayHost, data.gatewayPort);
    await saveStoredPatch({
      lastHealth: { ...health, checked_at: new Date().toISOString() },
      lastError: null,
    });
  } catch (err) {
    const msg = err instanceof Error ? err.message : "Шлюз OmniAI Hub недоступен";
    await saveStoredPatch({
      lastHealth: null,
      lastError: `Шлюз (${data.gatewayHost}:${data.gatewayPort}) недоступен: ${msg}`,
    });
  }
}

function sendWsMessage(payload: Record<string, unknown>): boolean {
  if (!ws || ws.readyState !== WebSocket.OPEN) {
    return false;
  }
  try {
    ws.send(JSON.stringify(payload));
    return true;
  } catch {
    return false;
  }
}

async function waitForTabComplete(tabId: number, timeoutMs = 15_000): Promise<void> {
  await new Promise<void>((resolve) => {
    let settled = false;
    const listener = (
      updatedId: number,
      changeInfo: { status?: string; url?: string },
    ): void => {
      if (updatedId === tabId && changeInfo.status === "complete") {
        finish();
      }
    };

    const finish = () => {
      if (settled) {
        return;
      }
      settled = true;
      clearTimeout(timer);
      chrome.tabs.onUpdated.removeListener(listener);
      resolve();
    };

    const timer = setTimeout(finish, timeoutMs);
    chrome.tabs.onUpdated.addListener(listener);
  });
}

async function routeDispatchToTab(dispatch: HandoffDispatchPayload): Promise<void> {
  const data = await loadStoredData();
  const knownTabIdStr = data.tabSessions[dispatch.session_id] ?? activeDispatchedTabs.get(dispatch.session_id);
  let targetTab: chrome.tabs.Tab | undefined;

  if (knownTabIdStr !== undefined) {
    const tid = Number(knownTabIdStr);
    if (Number.isInteger(tid)) {
      try {
        targetTab = await chrome.tabs.get(tid);
      } catch {
        targetTab = undefined;
      }
    }
  }

  if (!targetTab) {
    const allTabs = await chrome.tabs.query({});
    const matcher = SITE_URL_MATCHERS[dispatch.target_site];
    targetTab = allTabs.find((t) => typeof t.url === "string" && matcher.test(t.url));
  }

  let createdNew = false;
  if (targetTab && targetTab.id !== undefined) {
    await chrome.tabs.update(targetTab.id, { active: true });
  } else {
    targetTab = await chrome.tabs.create({ url: dispatch.target_url, active: true });
    createdNew = true;
  }

  if (targetTab.id === undefined) {
    sendWsMessage({
      event_type: "handoff.status",
      payload: {
        session_id: dispatch.session_id,
        status: "FAILED",
        detail: "Failed to open browser tab for target site",
      },
    });
    return;
  }

  const tabId = targetTab.id;
  activeDispatchedTabs.set(dispatch.session_id, tabId);
  await saveStoredPatch({
    tabSessions: { ...data.tabSessions, [dispatch.session_id]: String(tabId) },
  });

  if (createdNew) {
    await waitForTabComplete(tabId, 12_000);
    await new Promise((r) => setTimeout(r, 800));
  }

  try {
    await chrome.scripting.executeScript({
      target: { tabId },
      files: ["dist/content.js"],
    });
  } catch {
    // Content script may already be injected via manifest match or tab blocked
  }

  try {
    await chrome.tabs.sendMessage(tabId, {
      type: "DISPATCH_HANDOFF",
      dispatch,
    });
  } catch (err) {
    sendWsMessage({
      event_type: "handoff.status",
      payload: {
        session_id: dispatch.session_id,
        status: "AWAITING_USER_ACTION",
        detail:
          err instanceof Error
            ? `Content script wait fallback: ${err.message}`
            : "Waiting for user action in browser tab",
      },
    });
  }
}

async function handleWsEnvelope(rawText: string): Promise<void> {
  let msg: Record<string, unknown>;
  try {
    msg = JSON.parse(rawText) as Record<string, unknown>;
  } catch {
    return;
  }
  if (msg.event_type === "handoff.dispatch" && msg.payload && typeof msg.payload === "object") {
    const payload = msg.payload as HandoffDispatchPayload;
    if (typeof payload.session_id === "string" && typeof payload.target_url === "string") {
      await routeDispatchToTab(payload);
      await refreshSessions();
    }
  }
}

async function ensureWsConnected(forceTokenRefresh = false): Promise<void> {
  if (wsConnecting) {
    return;
  }
  if (ws && ws.readyState === WebSocket.OPEN && !forceTokenRefresh) {
    return;
  }

  const data = await loadStoredData();
  if (!data.pairing) {
    wsConnected = false;
    await updateBadge(false, false, data.sessions);
    return;
  }

  wsConnecting = true;
  try {
    const auth = await ensureValidToken(forceTokenRefresh);
    if (!auth) {
      wsConnected = false;
      await updateBadge(false, true, data.sessions);
      return;
    }

    if (ws) {
      try {
        ws.close(1000, "reconnect");
      } catch {
        // Ignore close error
      }
      ws = null;
    }

    const socket = new WebSocket(buildHandoffWsUrl(auth.host, auth.port, auth.bearerToken));
    ws = socket;

    socket.onopen = () => {
      wsConnecting = false;
      wsConnected = true;
      reconnectAttempt = 0;
      void saveStoredPatch({ lastError: null });
      void refreshSessions();
    };

    socket.onmessage = (event) => {
      if (typeof event.data === "string") {
        void handleWsEnvelope(event.data);
      }
    };

    socket.onerror = () => {
      wsConnecting = false;
      wsConnected = false;
    };

    socket.onclose = (ev) => {
      wsConnecting = false;
      wsConnected = false;
      if (ws === socket) {
        ws = null;
      }
      void loadStoredData().then((st) => updateBadge(false, Boolean(st.lastError), st.sessions));
      if (ev.code !== 1000) {
        scheduleReconnect();
      }
    };
  } finally {
    wsConnecting = false;
  }
}

async function extractActiveTabContext(
  explicitSelection?: string,
  explicitTab?: chrome.tabs.Tab,
): Promise<PageContextSnapshot> {
  let tab = explicitTab;
  if (!tab) {
    const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
    tab = tabs[0];
  }
  const fallback: PageContextSnapshot = {
    title: tab?.title || "Веб-страница",
    url: tab?.url || "",
    selected_text: (explicitSelection || "").trim(),
    page_excerpt: "",
    detected_site: null,
  };

  if (!tab?.id || !tab.url || !/^https?:\/\//i.test(tab.url)) {
    return fallback;
  }

  try {
    const res = (await chrome.tabs.sendMessage(tab.id, {
      type: "EXTRACT_PAGE_CONTEXT",
    })) as { ok?: boolean; context?: PageContextSnapshot } | undefined;
    if (res?.ok && res.context) {
      return {
        ...res.context,
        selected_text: res.context.selected_text || fallback.selected_text,
      };
    }
  } catch {
    // Fallback to activeTab scripting extraction
  }

  try {
    const injected = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: () => {
        const selected = window.getSelection()?.toString().trim() ?? "";
        const excerpt = (document.body?.innerText || "").replace(/\s+/g, " ").trim().slice(0, 2500);
        return {
          title: document.title || "",
          url: window.location.href,
          selected_text: selected.slice(0, 12000),
          page_excerpt: excerpt,
        };
      },
    });
    const first = injected[0]?.result;
    if (first && typeof first === "object") {
      return {
        title: first.title || fallback.title,
        url: first.url || fallback.url,
        selected_text: first.selected_text || fallback.selected_text,
        page_excerpt: first.page_excerpt || fallback.page_excerpt,
        detected_site: null,
      };
    }
  } catch {
    // Active tab scripting blocked (e.g., Web Store or browser settings)
  }

  return fallback;
}

async function performClipAction(
  action: HandoffClipAction,
  overrides: Partial<HandoffClipRequest> = {},
  includeObsidianMention = false,
  explicitSelection?: string,
  explicitTab?: chrome.tabs.Tab,
) {
  const ctx = await extractActiveTabContext(explicitSelection, explicitTab);
  let selectedText = (overrides.selected_text ?? ctx.selected_text ?? "").trim();
  const excerpt = (overrides.page_excerpt ?? ctx.page_excerpt ?? "").trim();

  if (action === "send_to_chat" && includeObsidianMention) {
    const cleanRef =
      (overrides.title || ctx.title || "context")
        .replace(/["\r\n]+/g, " ")
        .trim()
        .slice(0, 80) || "context";
    const baseText = selectedText || excerpt || ctx.title;
    if (!/@obsidian:/i.test(baseText)) {
      selectedText = `@obsidian:"${cleanRef}"\n${baseText}`;
    } else if (!selectedText) {
      selectedText = baseText;
    }
  }

  const req: HandoffClipRequest = {
    action,
    title: overrides.title ?? ctx.title,
    url: overrides.url ?? ctx.url,
    selected_text: selectedText || undefined,
    page_excerpt: excerpt || undefined,
    tags: overrides.tags ?? ["browser-clip"],
    folder: overrides.folder ?? "Clippings",
    pipeline_id: overrides.pipeline_id,
    cost_preference: "balanced",
  };

  return withBearerRetry(({ host, port, bearerToken }) =>
    postHandoffClip(host, port, bearerToken, req),
  );
}

function setupContextMenus(): void {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({
      id: MENU_ROOT,
      title: "OmniAI Hub",
      contexts: ["selection", "page"],
    });
    chrome.contextMenus.create({
      id: MENU_OBSIDIAN,
      title: "Сохранить в Obsidian",
      contexts: ["selection", "page"],
    });
    chrome.contextMenus.create({
      id: MENU_CHAT_OBSIDIAN,
      title: "Отправить в чат с @obsidian",
      contexts: ["selection", "page"],
    });
    chrome.contextMenus.create({
      id: MENU_PIPELINE_SLIDES,
      title: "Запустить пайплайн (Слайды)",
      contexts: ["selection", "page"],
    });
  });
}

async function ensureAlarm(): Promise<void> {
  await chrome.alarms.create(KEEPALIVE_ALARM, { periodInMinutes: 0.5 });
}

async function buildSnapshot(): Promise<ExtensionStateSnapshot> {
  const data = await loadStoredData();
  return {
    gatewayHost: data.gatewayHost,
    gatewayPort: data.gatewayPort,
    pairing: data.pairing
      ? {
          paired: true,
          client_id: data.pairing.client_id,
          client_name: data.pairing.client_name,
          pinned_extension_id: data.pairing.pinned_extension_id,
          paired_at: data.pairing.paired_at,
        }
      : { paired: false },
    wsConnected,
    tokenValid: isTokenFresh(data.token),
    health: data.lastHealth,
    sessions: data.sessions,
    lastError: data.lastError,
    extensionId: chrome.runtime.id,
  };
}

chrome.runtime.onInstalled.addListener(() => {
  setupContextMenus();
  void ensureAlarm();
  void chrome.sidePanel?.setPanelBehavior?.({ openPanelOnActionClick: false });
  void pingGateway().then(() => ensureWsConnected(false));
});

chrome.runtime.onStartup.addListener(() => {
  setupContextMenus();
  void ensureAlarm();
  void pingGateway().then(() => ensureWsConnected(true));
});

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name !== KEEPALIVE_ALARM) {
    return;
  }
  void (async () => {
    await pingGateway();
    const data = await loadStoredData();
    if (data.pairing) {
      if (!ws || ws.readyState !== WebSocket.OPEN) {
        await ensureWsConnected(false);
      } else {
        await refreshSessions();
      }
    }
  })();
});

chrome.contextMenus.onClicked.addListener((info, tab) => {
  void (async () => {
    try {
      if (info.menuItemId === MENU_OBSIDIAN) {
        await performClipAction("save_to_obsidian", {}, false, info.selectionText, tab);
      } else if (info.menuItemId === MENU_CHAT_OBSIDIAN) {
        await performClipAction("send_to_chat", {}, true, info.selectionText, tab);
      } else if (info.menuItemId === MENU_PIPELINE_SLIDES) {
        await performClipAction(
          "run_pipeline",
          { pipeline_id: "slides_deck" },
          false,
          info.selectionText,
          tab,
        );
      }
    } catch (err) {
      await saveStoredPatch({
        lastError: err instanceof Error ? err.message : "Ошибка контекстного клиппинга",
      });
    }
  })();
});

chrome.tabs.onRemoved.addListener((closedTabId) => {
  for (const [sid, tid] of activeDispatchedTabs.entries()) {
    if (tid === closedTabId) {
      activeDispatchedTabs.delete(sid);
    }
  }
});

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  const req = message as RuntimeRequestMessage | undefined;
  if (!req || typeof req.type !== "string") {
    return false;
  }

  void (async () => {
    try {
      switch (req.type) {
        case "GET_STATE": {
          sendResponse({ ok: true, state: await buildSnapshot() });
          return;
        }
        case "SET_GATEWAY_CONFIG": {
          const host = normalizeGatewayHost(req.host);
          const port = normalizeGatewayPort(req.port);
          await saveStoredPatch({ gatewayHost: host, gatewayPort: port, lastError: null });
          await pingGateway();
          await ensureWsConnected(true);
          sendResponse({ ok: true, state: await buildSnapshot() });
          return;
        }
        case "PING_GATEWAY": {
          await pingGateway();
          sendResponse({ ok: true, state: await buildSnapshot() });
          return;
        }
        case "PAIR": {
          const data = await loadStoredData();
          const clientSecret = generateRandomHex(32);
          const clientName = req.clientName?.trim() || "Chrome / Yandex MV3 Extension";
          const res = await exchangePairingCode(
            data.gatewayHost,
            data.gatewayPort,
            req.pairingCode,
            clientName,
            clientSecret,
          );
          await saveStoredPatch({
            pairing: {
              client_id: res.client_id,
              client_secret: clientSecret,
              client_name: clientName,
              pinned_extension_id: res.pinned_extension_id,
              paired_at: new Date().toISOString(),
            },
            token: {
              handoff_bearer_token: res.handoff_bearer_token,
              boot_id: res.boot_id,
              expires_at: res.expires_at,
            },
            lastError: null,
          });
          await ensureWsConnected(false);
          await refreshSessions();
          sendResponse({ ok: true, state: await buildSnapshot() });
          return;
        }
        case "UNPAIR_LOCAL": {
          if (ws) {
            try {
              ws.close(1000, "unpair");
            } catch {
              // ignore
            }
            ws = null;
          }
          wsConnected = false;
          await clearPairingStorage();
          await saveStoredPatch({ lastError: null });
          await updateBadge(false, false, []);
          sendResponse({ ok: true, state: await buildSnapshot() });
          return;
        }
        case "RECONNECT_WS": {
          await ensureWsConnected(true);
          await refreshSessions();
          sendResponse({ ok: true, state: await buildSnapshot() });
          return;
        }
        case "REFRESH_SESSIONS": {
          await refreshSessions();
          sendResponse({ ok: true, state: await buildSnapshot() });
          return;
        }
        case "CLIP_ACTIVE_TAB": {
          const clipRes = await performClipAction(
            req.request.action,
            req.request,
            Boolean(req.includeObsidianMention),
          );
          sendResponse({ ok: true, result: clipRes });
          return;
        }
        case "OPEN_SIDEPANEL": {
          let windowId = req.windowId;
          if (windowId === undefined) {
            const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
            windowId = tabs[0]?.windowId;
          }
          if (windowId !== undefined && chrome.sidePanel?.open) {
            await chrome.sidePanel.open({ windowId });
          }
          sendResponse({ ok: true });
          return;
        }
        case "CANCEL_SESSION":
        case "CONTENT_CANCEL_SESSION": {
          const updated = await withBearerRetry(({ host, port, bearerToken }) =>
            cancelHandoffSession(host, port, bearerToken, req.sessionId),
          );
          await refreshSessions();
          sendResponse({ ok: true, session: updated });
          return;
        }
        case "CAPTURE_FROM_ACTIVE_TAB": {
          const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
          const activeTab = tabs[0];
          if (!activeTab?.id) {
            sendResponse({ ok: false, error: "Нет активной вкладки для захвата." });
            return;
          }
          try {
            await chrome.scripting.executeScript({
              target: { tabId: activeTab.id },
              files: ["dist/content.js"],
            });
          } catch {
            // already loaded
          }
          const tabReply = await chrome.tabs.sendMessage(activeTab.id, {
            type: "TRIGGER_CAPTURE",
            sessionId: req.sessionId,
          });
          await refreshSessions();
          sendResponse({ ok: true, reply: tabReply });
          return;
        }
        case "CONTENT_REPORT_STATUS": {
          sendWsMessage({
            event_type: "handoff.status",
            payload: {
              session_id: req.sessionId,
              status: req.status,
              detail: req.detail,
            },
          });
          sendResponse({ ok: true, senderTab: sender.tab?.id ?? null });
          return;
        }
        case "CONTENT_SUBMIT_CAPTURE": {
          const updated = await withBearerRetry(({ host, port, bearerToken }) =>
            submitHandoffSessionResult(
              host,
              port,
              bearerToken,
              req.sessionId,
              req.result,
              req.fallbackClipboard,
            ),
          );
          await refreshSessions();
          sendResponse({ ok: true, session: updated });
          return;
        }
        default: {
          sendResponse({ ok: false, error: "Unsupported message type" });
        }
      }
    } catch (err) {
      const errMsg = err instanceof Error ? err.message : "Неизвестная ошибка расширения";
      await saveStoredPatch({ lastError: errMsg });
      sendResponse({ ok: false, error: errMsg });
    }
  })();

  return true;
});

void ensureAlarm();
void pingGateway().then(() => ensureWsConnected(false));
