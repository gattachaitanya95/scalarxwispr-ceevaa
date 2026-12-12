import { describe, expect, it } from "vitest";
import { clockTime, dayLabel, grams, quantity, sourceLabel } from "./format";

describe("format", () => {
  it("formats grams like the backend", () => {
    expect(grams(2400)).toBe("2.4 kg");
    expect(grams(1000)).toBe("1 kg");
    expect(grams(1250)).toBe("1.25 kg");
    expect(grams(400)).toBe("400 g");
  });

  it("formats each item in its own unit", () => {
    expect(quantity(2400, "g")).toBe("2.4 kg");
    expect(quantity(8000, "ml")).toBe("8 L");
    expect(quantity(250, "ml")).toBe("250 ml");
    expect(quantity(140, "piece", "Eggs")).toBe("140 eggs");
    expect(quantity(1, "piece", "Eggs")).toBe("1 egg");
  });

  it("shows demo (IST) times as written, regardless of viewer time zone", () => {
    expect(clockTime("2026-12-01T18:10:00+05:30")).toBe("6:10 PM");
    expect(clockTime("2026-12-01T08:00:00+05:30")).toBe("8:00 AM");
    expect(clockTime("2026-12-01T00:05:00+05:30")).toBe("12:05 AM");
  });

  it("labels days", () => {
    expect(dayLabel("2026-12-02")).toBe("Wed 2 Dec");
    expect(dayLabel("2026-12-01T18:00:00+05:30")).toBe("Tue 1 Dec");
  });

  it("labels source references", () => {
    expect(sourceLabel("sales_history:cupcake@Wednesdayx8")).toBe("Sales history · cupcake@Wednesday×8");
    expect(sourceLabel("purchases:PO-501")).toBe("Purchase order · PO-501");
  });
});

import { forOwner, splitFacts } from "../components/Evidence";

describe("evidence", () => {
  it("labels sources from any table, with @ or : details", () => {
    expect(sourceLabel("sales_orders@2026-12-09")).toBe("Orders · 2026-12-09");
    expect(sourceLabel("inventory_items:*")).toBe("Inventory · all");
    expect(sourceLabel("sales_history:cupcake@Wednesdayx8")).toBe("Sales history · cupcake@Wednesday×8");
  });
  it("splits the engine's result into its parts", () => {
    const parts = splitFacts("DONE: Recorded 1.2 kg. SAY FIRST: Only 60 of 124. NEXT STEP: Offer a backup. DETAILS (only if asked): Demand 124.");
    expect(parts.map((p) => p.label)).toEqual(["DONE", "SAY FIRST", "NEXT STEP", "DETAILS"]);
    expect(parts[1].text).toBe("Only 60 of 124.");
    expect(splitFacts("Butter on hand: 1.2 kg.")).toEqual([{ label: "Result", text: "Butter on hand: 1.2 kg." }]);
  });
});

describe("evidence wording", () => {
  it("hides tool instructions meant for the voice model", () => {
    expect(forOwner("Offer to watch Lakshmi Dairy's 1 kg butter (due 6:00 PM today); if yes, call create_monitoring_commitment for PO-501."))
      .toBe("Offer to watch Lakshmi Dairy's 1 kg butter (due 6:00 PM today).");
  });
});
