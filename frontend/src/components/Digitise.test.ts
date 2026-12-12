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
