/** Canonical contracts for OmniAI Hub MV3 Extension (Contour D & Smart-Handoff). */

export type HandoffTargetSite = "claude_free" | "gamma" | "alice_ai" | "suno";

export type HandoffSessionStatus =
  | "CREATED"
  | "DISPATCHED"
  | "INJECTED"
  | "AWAITING_USER_ACTION"
  | "CAPTURED"
  | "COMPLETED"
  | "EXPIRED"
  | "CANCELLED"
  | "FAILED";

export type HandoffReturnFormat =
  | "markdown"
  | "audio_url"
  | "presentation_url"
  | "file_download";

export type HandoffClipAction = "save_to_obsidian" | "send_to_chat" | "run_pipeline";

export interface PairingRecord {
  client_id: string;
  client_secret: string;
  client_name: string;
  pinned_extension_id: string;
  paired_at: string;
}

export interface HandoffTokenRecord {
  handoff_bearer_token: string;
  boot_id: string;
  expires_at: string;
}

export interface HandoffSessionItem {
  id: string;
  client_id?: string | null;
  conversation_id?: string | null;
  pipeline_run_id?: string | null;
  target_site: HandoffTargetSite;
  target_url: string;
  status: HandoffSessionStatus;
  payload: Record<string, unknown>;
  result: Record<string, unknown>;
  fallback_clipboard: boolean;
  expires_at: string;
  created_at: string;
  updated_at: string;
  completed_at?: string | null;
}

export interface HealthResponse {
  status: "ok" | "degraded";
  version?: string;
  mode?: string;
  uptime_sec?: number;
}

export interface PairingExchangeResponse {
  client_id: string;
  pinned_extension_id: string;
  handoff_bearer_token: string;
  boot_id: string;
  expires_at: string;
}

export interface HandoffTokenResponse {
  handoff_bearer_token: string;
  boot_id: string;
  expires_at: string;
}

export interface HandoffClipRequest {
  action: HandoffClipAction;
  title?: string;
  url?: string;
  selected_text?: string;
  page_excerpt?: string;
  tags?: string[];
  folder?: string;
  pipeline_id?: string;
  cost_preference?: "balanced";
}

export interface HandoffClipResponse {
  action: HandoffClipAction;
  status: string;
  detail: string;
  obsidian_rel_path?: string | null;
  conversation_id?: string | null;
  message_id?: string | null;
  pipeline_run_id?: string | null;
}

export interface HandoffDispatchPayload {
  session_id: string;
  target_site: HandoffTargetSite;
  target_url: string;
  payload: Record<string, unknown>;
  return_format: HandoffReturnFormat;
}

export interface WebBridgeSelectors {
  input: string[];
  submit_button: string[];
  stop_button: string[];
  response_container: string[];
  new_chat_button: string[];
  captcha_indicators: string[];
  login_indicators?: string[];
}

export interface WebBridgeNetworkIntercept {
  sse_url_patterns: string[];
  json_content_paths?: string[];
}

export interface WebBridgeHumanBehavior {
  typing_mode: "paste_with_jitter" | "chunked_type";
  min_delay_ms: number;
  max_delay_ms: number;
  cooldown_between_requests_sec: number;
  max_requests_per_hour: number;
}

export interface WebBridgeExecutePayload {
  request_id: string;
  adapter_id: string;
  display_name: string;
  target_url: string;
  model_slug: string;
  prompt: string;
  selectors: WebBridgeSelectors;
  network_intercept: WebBridgeNetworkIntercept;
  human_behavior: WebBridgeHumanBehavior;
}

export interface WebBridgeOpenTabPayload {
  adapter_id: string;
  target_url: string;
}

export type WebBridgeExecStatus =
  | "TAB_READY"
  | "TYPING"
  | "STREAMING"
  | "CAPTCHA_REQUIRED"
  | "LOGIN_REQUIRED"
  | "RATE_LIMITED"
  | "FAILED";

export interface PageContextSnapshot {
  title: string;
  url: string;
  selected_text: string;
  page_excerpt: string;
  detected_site: HandoffTargetSite | null;
}

export interface ExtensionStateSnapshot {
  gatewayHost: "127.0.0.1" | "localhost";
  gatewayPort: number;
  pairing: {
    paired: boolean;
    client_id?: string;
    client_name?: string;
    pinned_extension_id?: string;
    paired_at?: string;
  };
  wsConnected: boolean;
  tokenValid: boolean;
  health: (HealthResponse & { checked_at: string }) | null;
  sessions: HandoffSessionItem[];
  lastError: string | null;
  extensionId: string;
}

export type RuntimeRequestMessage =
  | { type: "GET_STATE" }
  | { type: "SET_GATEWAY_CONFIG"; host: string; port: number }
  | { type: "PING_GATEWAY" }
  | { type: "PAIR"; pairingCode: string; clientName?: string }
  | { type: "UNPAIR_LOCAL" }
  | { type: "RECONNECT_WS" }
  | { type: "REFRESH_SESSIONS" }
  | { type: "CLIP_ACTIVE_TAB"; request: HandoffClipRequest; includeObsidianMention?: boolean }
  | { type: "OPEN_SIDEPANEL"; windowId?: number }
  | { type: "CANCEL_SESSION"; sessionId: string }
  | { type: "CAPTURE_FROM_ACTIVE_TAB"; sessionId: string }
  | {
      type: "CONTENT_SUBMIT_CAPTURE";
      sessionId: string;
      result: Record<string, unknown>;
      fallbackClipboard: boolean;
    }
  | {
      type: "CONTENT_REPORT_STATUS";
      sessionId: string;
      status: "INJECTED" | "AWAITING_USER_ACTION" | "FAILED";
      detail: string;
    }
  | { type: "CONTENT_CANCEL_SESSION"; sessionId: string }
  | {
      type: "WEB_BRIDGE_REPORT_STATUS";
      requestId: string;
      adapterId: string;
      status: WebBridgeExecStatus;
      detail: string;
      tabUrl?: string;
    }
  | {
      type: "WEB_BRIDGE_STREAM_CHUNK";
      requestId: string;
      adapterId: string;
      deltaText: string;
      source: "network_sse" | "dom_observer";
    }
  | {
      type: "WEB_BRIDGE_STREAM_COMPLETED";
      requestId: string;
      adapterId: string;
      finalText: string;
      source: "network_sse" | "dom_observer";
    };

export type TabCommandMessage =
  | { type: "EXTRACT_PAGE_CONTEXT" }
  | { type: "DISPATCH_HANDOFF"; dispatch: HandoffDispatchPayload }
  | { type: "EXECUTE_WEB_BRIDGE"; task: WebBridgeExecutePayload }
  | { type: "TRIGGER_CAPTURE"; sessionId: string }
  | { type: "CLEAR_OVERLAY"; sessionId?: string };
