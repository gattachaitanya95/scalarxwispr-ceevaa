import { describe, expect, it } from "vitest";
import type { ScannedNote } from "../lib/api";
import { flagged } from "./Digitise";

describe("scanned note review", () => {
  it("highlights exactly the fields the server says need a check", () => {
    const note = { issues: [{ field: "quantity", reason: "low confidence (41%)" }, { field: "fulfilment_day", reason: "missing" }] } as ScannedNote;
    expect(flagged(note)).toEqual({ quantity: "low confidence (41%)", fulfilment_day: "missing" });
  });
});

import { shortProduct } from "./BusinessPanel";

describe("order rows", () => {
  it("use short product labels so rows do not wrap", () => {
    expect(shortProduct("Vanilla Butter Cupcake")).toBe("cupcake");
    expect(shortProduct("Chocolate Cake (1 kg)")).toBe("chocolate cake");
    expect(shortProduct("Butter Cookie")).toBe("butter cookie");
  });
});

import type { Alert } from "../lib/api";
import { alertText } from "./AlertInbox";

describe("alert cards", () => {
  it("never show the instructions meant for the voice model", () => {
    const risk = { message: "Tomorrow: only 122 of the 124 booked cupcakes can be made now (2 short).",
      data: { kind: "risk", message_en: "New shortfall... call recommend_purchase for butter." } } as unknown as Alert;
    expect(alertText(risk)).toBe("Tomorrow: only 122 of the 124 booked cupcakes can be made now (2 short).");
    const delivery = { message: "Hinglish", data: { message_en: "The 1 kg butter delivery is still unconfirmed. Has it arrived?" } } as unknown as Alert;
    expect(alertText(delivery)).toContain("still unconfirmed");
  });
});



import { calcBlocks, splitFacts } from "./Evidence";

describe("why panel", () => {
  it("lays out the engine's calculation one item at a time", () => {
    const facts = "SAY FIRST: Butter short. HOW (only when asked to explain a number; use these figures, never work one out): "
      + "Each product counts its booked orders or a typical day, whichever is larger. Walnuts is short 818 g. Needed 1.5 kg: "
      + "walnut brownies 150 × 10 g = 1.5 kg; on hand 682 g. DETAILS (only if asked): more";
    const how = splitFacts(facts).find((p) => p.label === "HOW")!;
    const { rule, items } = calcBlocks(how.text);
    expect(rule).toMatch(/^Each product counts/);
    expect(items).toEqual([{ name: "Walnuts", total: "short 818 g", lines: ["needed 1.5 kg", "walnut brownies 150 × 10 g = 1.5 kg", "on hand 682 g"] }]);
  });

  it("keeps the 'how many can be made' working together under its product", () => {
    const { items } = calcBlocks("Walnut brownies: only 68 of 200 can be made. Each one needs 25 g butter and 10 g walnuts. "
      + "The limit is walnuts: 682 g on hand ÷ 10 g each = 68. Each product counts its booked orders or a typical day, whichever is larger.");
    expect(items).toEqual([{ name: "Walnut brownies", total: "only 68 of 200 can be made",
      lines: ["Each one needs 25 g butter and 10 g walnuts", "The limit is walnuts: 682 g on hand ÷ 10 g each = 68"] }]);
  });
});
