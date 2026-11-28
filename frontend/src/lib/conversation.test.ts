import { describe, expect, it } from "vitest";
import type { Alert, ChatResponse } from "./api";
import { conversationReducer, initialConversation, openPending } from "./conversation";

const reply = (over: Partial<ChatResponse> = {}): ChatResponse => ({
  reply: "ok",
  speech: "ठीक",
  intent: "briefing",
  language: "hi-en",
  tool_calls: [],
  pending_action: null,
  source_refs: [],
  alerts: [],
  conversation_id: "CNV-test",
  conversation_created: false,
  waiting_alerts: [],
  awaiting: null,
  ...over,
});

const alert: Alert = {
  id: 7,
  alert_key: "commitment:CMT-1:unconfirmed",
  severity: "warning",
  title: "Lakshmi Dairy butter delivery confirm nahi hui",
  message: "…abhi tak confirm nahi hui…",
  data: { source_refs: ["purchases:PO-501"] },
  created_at: "2026-12-01T18:10:00+05:30",
  read_at: null,
};

const AT = "2026-12-01T08:00:00+05:30";

describe("conversationReducer", () => {
  it("adds owner and assistant turns with sources", () => {
    let s = conversationReducer(initialConversation, { type: "owner", text: "update?", at: AT });
    s = conversationReducer(s, { type: "reply", response: reply({ source_refs: ["ingredients:butter"] }), at: AT });
    expect(s.turns.map((t) => t.role)).toEqual(["owner", "assistant"]);
    expect(s.turns[1].sources).toEqual(["ingredients:butter"]);
  });

  it("tracks a pending confirmation and resolves it", () => {
    let s = conversationReducer(initialConversation, {
      type: "reply",
      response: reply({ pending_action: { id: "ACT-1", readback: "…", expires_at: AT } }),
      at: AT,
    });
    expect(openPending(s.turns)).toBe("ACT-1");
    s = conversationReducer(s, { type: "resolve", pendingId: "ACT-1", status: "confirmed" });
    expect(openPending(s.turns)).toBeNull();
    expect(s.turns[0].pending?.status).toBe("confirmed");
  });

  it("a new proposal supersedes the previous open one", () => {
    const pending = (id: string) => reply({ pending_action: { id, readback: "…", expires_at: AT } });
    let s = conversationReducer(initialConversation, { type: "reply", response: pending("ACT-1"), at: AT });
    s = conversationReducer(s, { type: "reply", response: pending("ACT-2"), at: AT });
    expect(s.turns[0].pending?.status).toBe("cancelled");
    expect(openPending(s.turns)).toBe("ACT-2");
  });

  it("deduplicates an alert delivered by both the socket and the API response", () => {
    let s = conversationReducer(initialConversation, { type: "alert", alert });
    s = conversationReducer(s, { type: "reply", response: reply({ alerts: [alert] }), at: AT });
    expect(s.turns.filter((t) => t.role === "alert")).toHaveLength(1);
    expect(s.turns[0].severity).toBe("warning");
  });

  it("loads a conversation from history in insertion order, replacing the session", () => {
    const messages = [
      { id: 1, speaker: "owner" as const, text: "hi", created_at: AT, source_refs: [] },
      { id: 2, speaker: "alert" as const, text: alert.message, created_at: AT, source_refs: ["alert:7"] },
      { id: 3, speaker: "assistant" as const, text: "namaste", created_at: AT, source_refs: ["orders:ORD-1"] },
    ];
    let s = conversationReducer(initialConversation, { type: "load", messages, alerts: [alert] });
    // insertion order is preserved even though every timestamp is identical
    expect(s.turns.map((t) => t.role)).toEqual(["owner", "alert", "assistant"]);
    expect(s.turns[1].severity).toBe("warning");
    s = conversationReducer(s, { type: "load", messages: messages.slice(0, 1), alerts: [] });
    expect(s.turns).toHaveLength(1);
  });

  it("clear resets to the initial state", () => {
    const s = conversationReducer({ turns: [], busy: true }, { type: "clear" });
    expect(s).toEqual(initialConversation);
  });
});

describe("needsNewConversation", async () => {
  const { needsNewConversation } = await import("./conversation");
  const now = Date.parse("2026-11-28T19:00:00+05:30");
  it("starts a new conversation with no history, after 30 min idle, or on a new day", () => {
    expect(needsNewConversation(null, now)).toBe(true);
    expect(needsNewConversation("2026-11-28T18:45:00+05:30", now)).toBe(false);
    expect(needsNewConversation("2026-11-28T18:25:00+05:30", now)).toBe(true);
    const justAfterMidnight = Date.parse("2026-11-29T00:05:00+05:30");
    expect(needsNewConversation("2026-11-28T23:55:00+05:30", justAfterMidnight)).toBe(true);
  });
});

describe("live captions", () => {
  const at = "2026-11-28T20:00:00+05:30";
  it("updates a streaming caption in place and keeps the owner above the reply", () => {
    let s = conversationReducer(initialConversation, { type: "live_transcript", role: "assistant", text: "Abhi", turnKey: "s1-0", at });
    s = conversationReducer(s, { type: "live_transcript", role: "owner", text: "Butter kitna hai?", turnKey: "s1-0", at });
    s = conversationReducer(s, { type: "live_transcript", role: "assistant", text: "Abhi 2.4 kg hai.", turnKey: "s1-0", at });
    expect(s.turns.map((t) => [t.role, t.text])).toEqual([["owner", "Butter kitna hai?"], ["assistant", "Abhi 2.4 kg hai."]]);
  });
  it("attaches a proposal chip to the reply and supersedes older open ones", () => {
    let s = conversationReducer(initialConversation, { type: "live_tool", turnKey: "s1-0", pendingId: "ACT-1", at });
    expect(s.turns[0].pending).toEqual({ id: "ACT-1", status: "open" });
    s = conversationReducer(s, { type: "live_transcript", role: "assistant", text: "1.2 kg record kar doon?", turnKey: "s1-0", at });
    expect(s.turns[0].text).toBe("1.2 kg record kar doon?");
    s = conversationReducer(s, { type: "live_tool", turnKey: "s1-1", pendingId: "ACT-2", sources: ["ingredients:butter"], at });
    expect(s.turns[0].pending?.status).toBe("cancelled");
    expect(openPending(s.turns)).toBe("ACT-2");
    expect(s.turns[1].sources).toEqual(["ingredients:butter"]);
  });
});
