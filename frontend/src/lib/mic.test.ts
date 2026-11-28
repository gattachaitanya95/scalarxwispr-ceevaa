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
