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
