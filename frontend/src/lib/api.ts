// Typed client for the Ceevaa backend (served on the same origin through Nginx).

export type Severity = "critical" | "warning" | "info";

export type BaseUnit = "g" | "ml" | "piece";

/** An inventory item; quantities are integers in its base unit (g, ml or piece). */
export interface Ingredient {
  id: string;
  name: string;
  dimension: "mass" | "volume" | "count";
  base_unit: BaseUnit;
  on_hand: number;
  reorder_level: number;
  updated_at: string;
}

export interface Product {
  id: string;
  name: string;
  unit: string;
}

export interface Order {
  id: string;
  customer: string;
  product_id: string;
  quantity: number;
  fulfilment_date: string;
  channel: string;
  status: string;
  fulfilment_time?: string | null;
  unit_price?: string | null;
}

export interface Purchase {
  id: string;
  line_no?: number; // one row per purchase-order line
  supplier_name: string;
  ingredient_id: string;
  ordered_g: number; // in the item's base unit
  received_g: number;
  outstanding_g: number;
  expected_at: string;
  status: "pending" | "partial" | "received" | "cancelled";
}

export interface Commitment {
  id: string;
  purchase_id: string;
  supplier_name: string;
  deadline: string;
  status: "active" | "satisfied" | "alerted" | "cancelled";
}

export interface Alert {
  id: number;
  alert_key: string;
  severity: Severity;
  title: string;
  message: string;
  data: Record<string, unknown>;
  created_at: string;
  read_at: string | null;
}

export interface Movement {
  id: number;
  ingredient_id: string;
  delta: number; // signed, in the item's base unit
  reason: string;
  created_at: string;
  stock_after: number;
}

export interface Outlook {
  product_id: string;
  target_date: string;
  booked_units: number;
  baseline_units: number;
  baseline: { weekday: string; samples: { date: string; quantity: number }[] };
  capacity_now: number;
  capacity_if_pending_arrives: number;
  binding_ingredient: string;
  booked_covered: boolean;
  booked_shortfall: number;
  booked_covered_if_pending_arrives: boolean;
  gap_now: number;
  gap_if_pending_arrives: number;
  status: "ok" | "baseline_at_risk" | "bookings_at_risk";
}

export interface StoredMessage {
  id: number;
  speaker: "owner" | "assistant" | "alert";
  text: string;
  created_at: string;
  source_refs: string[];
  evidence?: Evidence[];
}

/** One tool call behind a reply: the engine's facts and the data they came from ("Why?"). */
export interface Evidence {
  tool: string;
  args: Record<string, unknown>;
  ok: boolean;
  facts: string;
  sources: string[];
}

export interface Capabilities {
  business_data_provider: string;
  voice: { stack: string; configured: boolean; reason: string | null };
  google_sheets: { configured: boolean };
}

export interface DemoState {
  business: { name: string; city: string };
  clock: { now: string; today: string; simulated: boolean; mode: "simulated" | "real"; jumped: boolean; label: string };
  capabilities: Capabilities;
  products: Product[];
  inventory: Ingredient[];
  orders_today: Order[];
  orders_tomorrow: Order[];
  outlook: Outlook[];
  purchases: Purchase[];
  movements: Movement[];
  commitments: Commitment[];
  risks?: { item: string; short: string; target_date: string }[];
  /** The fulfilment engine's own risk sentence for today/tomorrow ("" when nothing is short). */
  risk?: { level: "ok" | "typical_short" | "booked_short" | "urgent"; text: string; points?: string[]; fixes?: string[];
    ok_text?: string; short_items?: string[] };
  invoices?: { id: string; customer_name: string; sales_order_id: string; subtotal: string; status: string }[];
  alerts: Alert[];
  unread_alerts: number;
  supplier_draft?: SupplierDraft | null;
}

export interface SupplierDraft {
  supplier_name: string;
  text: string;
  whatsapp_url: string;
}

export interface ConversationSummary {
  id: string;
  started_at: string;
  last_activity_at: string;
  title: string | null;
  message_count: number;
}

export interface ToolCall {
  name: string;
  args: Record<string, unknown>;
  ok: boolean;
  summary: string;
  source_refs: string[];
}

export interface ChatResponse {
  reply: string;
  /** Devanagari rendering of `reply` for Hindi text-to-speech. */
  speech: string;
  intent: string | null;
  language: string;
  tool_calls: ToolCall[];
  pending_action: { id: string; readback: string; expires_at: string } | null;
  source_refs: string[];
  evidence?: Evidence[];
  alerts: Alert[];
  conversation_id: string;
  conversation_created: boolean;
  /** Unread alerts that fired while nobody was talking; they open a new conversation. */
  waiting_alerts: Alert[];
  awaiting: Record<string, unknown> | null;
}

export type Intent =
  | "briefing"
  | "record_consumption"
  | "confirm"
  | "cancel"
  | "explain_risk"
  | "track_supplier"
  | "record_receipt"
  | "run_check";

export interface ClockResult {
  now: string;
  check: { alerts: Alert[] };
}

export interface DocField {
  value: string | number | null;
  confidence: number | null;
  region: number[] | null;
  reviewed: boolean;
}

/** A scanned order note: upload -> processing -> needs_review -> approved -> imported | rejected | failed. */
export interface ScannedNote {
  id: string;
  filename: string;
  mime: string;
  status: "uploaded" | "processing" | "needs_review" | "approved" | "imported" | "rejected" | "failed";
  provider: string | null;
  sample: boolean;
  fallback_reason: string | null;
  fields: Record<string, DocField>;
  error: string | null;
  order_id: string | null;
  order: { customer?: string | null; product_id?: string | null; quantity?: number | null;
           fulfilment_date?: string | null; fulfilment_time?: string | null };
  issues: { field: string; reason: string }[];
  duplicate_of: string | null;
}

export class ApiError extends Error {}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: { "content-type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(detail);
  }
  return response.json() as Promise<T>;
}

const post = <T>(path: string, body?: unknown) =>
  request<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });

export const api = {
  state: () => request<DemoState>("/api/demo/state"),
  chat: (body: { message?: string; intent?: Intent; args?: Record<string, unknown>; conversation_id?: string; resume?: boolean }) =>
    post<ChatResponse>("/api/chat", body),
  conversations: () => request<ConversationSummary[]>("/api/conversations"),
  conversationMessages: (id: string) => request<StoredMessage[]>(`/api/conversations/${id}/messages`),
  advanceClock: (minutes: number) => post<ClockResult>("/api/demo/clock", { advance_minutes: minutes }),
  jumpPastDeadline: () => post<ClockResult>("/api/demo/clock", { past_deadline: true }),
  reset: () => post<{ ok: boolean }>("/api/demo/reset"),
  readAlert: (id: number) => post<{ ok: boolean }>(`/api/alerts/${id}/read`),
  uploadNote: (file: Blob, name: string) =>
    request<{ document: ScannedNote; reused: boolean }>("/api/documents", {
      method: "POST", body: file, headers: { "content-type": file.type || "image/jpeg", "x-filename": name } }),
  note: (id: string) => request<ScannedNote>(`/api/documents/${id}`),
  reviewNote: (id: string, body: { fields?: Record<string, unknown>; reject?: boolean }) =>
    request<ScannedNote>(`/api/documents/${id}/review`, { method: "PATCH", body: JSON.stringify(body) }),
  importNote: (id: string) =>
    post<{ ok: boolean; summary: string; data: { pending_action_id?: string; readback?: string; order_id?: string } }>(
      `/api/documents/${id}/import`),
  confirmAction: (id: string) => post<{ ok: boolean; summary: string }>(`/api/actions/${id}/confirm`),
  cancelAction: (id: string) => post<{ ok: boolean; summary: string }>(`/api/actions/${id}/cancel`),
};
