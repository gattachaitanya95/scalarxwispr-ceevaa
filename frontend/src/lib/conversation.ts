// Conversation state: owner turns, assistant replies (with sources + pending confirmations) and alerts.
import type { Alert, ChatResponse, Severity, StoredMessage, ToolCall } from "./api";

export type PendingStatus = "open" | "confirmed" | "cancelled";

export interface Turn {
  id: string;
  role: "owner" | "assistant" | "alert" | "error";
  text: string;
  at: string;
  sources?: string[];
  toolCalls?: ToolCall[];
  pending?: { id: string; status: PendingStatus };
  severity?: Severity;
  alertId?: number;
  title?: string;
}

export interface ConversationState {
  turns: Turn[];
  busy: boolean;
}

export type ConversationAction =
  | { type: "load"; messages: StoredMessage[]; alerts: Alert[] }
  | { type: "owner"; text: string; at: string }
  | { type: "reply"; response: ChatResponse; at: string }
  | { type: "alert"; alert: Alert }
  | { type: "error"; text: string; at: string }
  | { type: "busy"; busy: boolean }
  | { type: "resolve"; pendingId: string; status: PendingStatus }
  | { type: "clear" };

export const initialConversation: ConversationState = { turns: [], busy: false };

let counter = 0;
const nextId = (prefix: string) => `${prefix}-${Date.now().toString(36)}-${(counter++).toString(36)}`;

export function alertTurn(alert: Alert): Turn {
  return {
    id: `alert-${alert.id}`,
    role: "alert",
    text: alert.message,
    title: alert.title,
    at: alert.created_at,
    severity: alert.severity,
    alertId: alert.id,
    sources: (alert.data?.source_refs as string[] | undefined) ?? [],
  };
}

export function conversationReducer(state: ConversationState, action: ConversationAction): ConversationState {
  switch (action.type) {
    case "load": {
      // Opening a conversation from history replaces the session. The server log is already
      // in insertion order (alerts are logged as they fire), so keep it.
      const byId = new Map(action.alerts.map((a) => [a.id, a]));
      const turns: Turn[] = [];
      for (const m of action.messages) {
        if (m.speaker === "alert") {
          const ref = m.source_refs.find((r) => r.startsWith("alert:"));
          const alert = ref ? byId.get(Number(ref.slice(6))) : undefined;
          if (alert) turns.push(alertTurn(alert));
          continue;
        }
        turns.push({
          id: `msg-${m.id}`,
          role: m.speaker === "owner" ? "owner" : "assistant",
          text: m.text,
          at: m.created_at,
          sources: m.source_refs,
        });
      }
      return { ...state, turns, busy: false };
    }
    case "owner":
      return { ...state, turns: [...state.turns, { id: nextId("owner"), role: "owner", text: action.text, at: action.at }] };
    case "reply": {
      const r = action.response;
      const turn: Turn = {
        id: nextId("reply"),
        role: "assistant",
        text: r.reply,
        at: action.at,
        sources: r.source_refs,
        toolCalls: r.tool_calls,
        pending: r.pending_action ? { id: r.pending_action.id, status: "open" } : undefined,
      };
      // A new proposal supersedes older open ones on the server; mirror that here.
      const turns = state.turns.map((t) =>
        r.pending_action && t.pending?.status === "open" ? { ...t, pending: { ...t.pending, status: "cancelled" as const } } : t,
      );
      let next = [...turns, turn];
      for (const alert of r.alerts ?? []) next = addAlert(next, alert);
      return { ...state, turns: next };
    }
    case "alert":
      return { ...state, turns: addAlert(state.turns, action.alert) };
    case "error":
      return { ...state, turns: [...state.turns, { id: nextId("err"), role: "error", text: action.text, at: action.at }] };
    case "busy":
      return { ...state, busy: action.busy };
    case "resolve":
      return {
        ...state,
        turns: state.turns.map((t) =>
          t.pending?.id === action.pendingId ? { ...t, pending: { ...t.pending, status: action.status } } : t,
        ),
      };
    case "clear":
      return initialConversation;
  }
}

function addAlert(turns: Turn[], alert: Alert): Turn[] {
  if (turns.some((t) => t.alertId === alert.id)) return turns; // pushed by socket AND returned by API
  return [...turns, alertTurn(alert)];
}

/** Which pending action a typed "haan"/"nahi" refers to: the latest open one. */
export function openPending(turns: Turn[]): string | null {
  for (let i = turns.length - 1; i >= 0; i--) {
    if (turns[i].pending?.status === "open") return turns[i].pending!.id;
  }
  return null;
}

/** Conversations end after 30 minutes of silence or when the (India) date changes. */
export const IDLE_LIMIT_MS = 30 * 60 * 1000;

const istDate = (ms: number) => new Date(ms + 5.5 * 3600 * 1000).toISOString().slice(0, 10);

export function needsNewConversation(lastActivityIso: string | null, nowMs: number): boolean {
  if (!lastActivityIso) return true;
  const last = Date.parse(lastActivityIso);
  if (Number.isNaN(last)) return true;
  return nowMs - last > IDLE_LIMIT_MS || istDate(last) !== istDate(nowMs);
}
