import { describe, expect, it } from "vitest";
import { isLikelyEcho, micState } from "./mic";

describe("micState", () => {
  const base = { supported: true, active: false, busy: false, speaking: false };
  it("walks idle -> listening -> thinking -> speaking", () => {
    expect(micState(base)).toBe("idle");
    expect(micState({ ...base, active: true })).toBe("listening");
    expect(micState({ ...base, active: true, busy: true })).toBe("thinking");
    expect(micState({ ...base, active: true, speaking: true })).toBe("speaking");
  });
  it("reports unsupported browsers", () => {
    expect(micState({ ...base, supported: false, active: true })).toBe("unsupported");
  });
  it("shows speaking for spoken alerts even without a mic session", () => {
    expect(micState({ ...base, speaking: true })).toBe("speaking");
  });
});

describe("isLikelyEcho", () => {
  const reply = "Ho gaya. 1.2 kg butter use record kar diya, ab stock 1.2 kg hai. Abhi aap 60 bana sakte hain.";
  it("drops the assistant's own words picked up by the mic", () => {
    expect(isLikelyEcho("butter use record kar diya ab stock", reply)).toBe(true);
    expect(isLikelyEcho("", reply)).toBe(true);
  });
  it("lets a real interruption through", () => {
    expect(isLikelyEcho("lekin kal sirf 24 booked hain worry kyun", reply)).toBe(false);
    expect(isLikelyEcho("ruko ruko", reply)).toBe(false);
  });
  it("treats anything as speech when nothing is being spoken", () => {
    expect(isLikelyEcho("haan", "")).toBe(false);
  });
});

describe("reconnecting + restart policy", async () => {
  const { shouldGiveUp, recentFailures, FAILURE_WINDOW_MS } = await import("./mic");
  it("shows reconnecting when the owner wants the mic but the browser is not capturing", () => {
    expect(micState({ supported: true, active: true, listening: false, busy: false, speaking: false })).toBe("reconnecting");
    expect(micState({ supported: true, active: true, listening: true, busy: false, speaking: false })).toBe("listening");
  });
  it("gives up after 5 failures inside 20 s, not when they are spread out", () => {
    const now = 100_000;
    expect(shouldGiveUp([now - 4000, now - 3000, now - 2000, now - 1000, now], now)).toBe(true);
    expect(shouldGiveUp([now - 3000, now - 2000, now - 1000, now], now)).toBe(false);
    const spread = [now - FAILURE_WINDOW_MS - 5000, now - FAILURE_WINDOW_MS - 1, now - 2000, now - 1000, now];
    expect(recentFailures(spread, now)).toHaveLength(3);
    expect(shouldGiveUp(spread, now)).toBe(false);
  });
});

describe("micTapAction", async () => {
  const { micTapAction } = await import("./mic");
  it("ends an active session even while Ceevaa is speaking", () => {
    expect(micTapAction({ supported: true, active: true })).toBe("end");
  });
  it("starts listening when idle, and offers typing when unsupported", () => {
    expect(micTapAction({ supported: true, active: false })).toBe("start");
    expect(micTapAction({ supported: false, active: false })).toBe("type");
  });
});

describe("echoReference (tail window after speech)", async () => {
  const { echoReference, ECHO_TAIL_MS } = await import("./mic");
  const reply = "Ho gaya. 200 g butter use record kar diya, ab stock 2.2 kg hai.";
  it("drops 'Ho Gaya' heard just after the reply ended (the reported bug)", () => {
    const ref = echoReference({ text: reply, speaking: false, endedAt: 10_000 }, 10_800);
    expect(isLikelyEcho("Ho Gaya.", ref)).toBe(true);
  });
  it("stops filtering after the tail, so the owner can say anything", () => {
    expect(echoReference({ text: reply, speaking: false, endedAt: 10_000 }, 10_000 + ECHO_TAIL_MS + 1)).toBe("");
  });
  it("compares against the live text while speaking", () => {
    expect(echoReference({ text: reply, speaking: true, endedAt: null }, 0)).toBe(reply);
  });
});

describe("isLikelyEcho: contiguous-run rule (field bug: answers to the read-back were dropped)", () => {
  const readback = "200 g butter cake order ke liye use hua, record kar doon? Stock 2.4 kg se 2.2 kg ho jayega. Confirm karein (haan / nahi).";
  const confirmed = "Ho gaya. 200 g butter use record kar diya, ab stock 2.2 kg hai. Pichhle 8 Sunday ko cupcake ki total sale average 90 rahi.";
  it("never drops an owner's answer that only shares scattered words with the read-back", () => {
    expect(isLikelyEcho("Haan confirm kar do", readback)).toBe(false);
    expect(isLikelyEcho("haan", readback)).toBe(false);
    expect(isLikelyEcho("nahi", readback)).toBe(false);
    expect(isLikelyEcho("haan record kar do", readback)).toBe(false);
  });
  it("drops Ceevaa's own sentence coming back in order", () => {
    expect(isLikelyEcho("Ho Gaya.", confirmed)).toBe(true);
    expect(isLikelyEcho("ho gaya 200 g butter use", confirmed)).toBe(true);
    expect(isLikelyEcho("stock 2.2 kg hai", confirmed)).toBe(true);
  });
});

describe("alert read-aloud (field bug: Gemini and the browser voice both spoke an alert)", async () => {
  const { shouldReadAlertAloud } = await import("./mic");
  it("never uses the browser voice when live AI voice is configured", () => {
    expect(shouldReadAlertAloud({ liveVoiceConfigured: true, tabVisible: true })).toBe(false);
    expect(shouldReadAlertAloud({ liveVoiceConfigured: true, tabVisible: false })).toBe(false);
  });
  it("keyless: only the visible tab reads it", () => {
    expect(shouldReadAlertAloud({ liveVoiceConfigured: false, tabVisible: true })).toBe(true);
    expect(shouldReadAlertAloud({ liveVoiceConfigured: false, tabVisible: false })).toBe(false);
  });
});


describe("connecting state (live mode)", async () => {
  const { micState, liveMicTap, MIC_LABEL } = await import("./mic");
  it("shows Connecting while a live session is being set up, not Reconnecting", () => {
    const state = micState({ supported: true, active: true, listening: false, connecting: true, busy: false, speaking: false });
    expect(state).toBe("connecting");
    expect(MIC_LABEL[state].title).toBe("Connecting…");
  });
  it("ignores a tap while connecting, so it cannot cancel the session that is starting", () => {
    expect(liveMicTap("connecting")).toBe("ignore");
    expect(liveMicTap("live")).toBe("stop");
    expect(liveMicTap("idle")).toBe("start");
    expect(liveMicTap("error")).toBe("start");
  });
});
