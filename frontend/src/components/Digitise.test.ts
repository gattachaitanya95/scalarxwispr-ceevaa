import { describe, expect, it } from "vitest";
import type { ScannedNote } from "../lib/api";
import { flagged } from "./Digitise";

describe("scanned note review", () => {
  it("highlights exactly the fields the server says need a check", () => {
    const note = { issues: [{ field: "quantity", reason: "low confidence (41%)" }, { field: "fulfilment_day", reason: "missing" }] } as ScannedNote;
    expect(flagged(note)).toEqual({ quantity: "low confidence (41%)", fulfilment_day: "missing" });
  });
});
