import { describe, expect, it } from "vitest";
import { matchWake } from "./wake";

describe("wake word", () => {
  it("hears 'Hi Ceevaa' the many ways a recogniser writes it", () => {
    for (const heard of ["Hi Ceevaa", "hi seva", "Hey Shiva.", "hello cheeva", "Hi, siva!", "ok c va", "hi see va",
      "hey jeeva", "hii ceeva", "Okay sewa"]) {
      expect(matchWake(heard), heard).not.toBeNull();
    }
  });

  it("passes on what was said after it", () => {
    expect(matchWake("Hi Ceevaa, aaj ka business update")?.rest).toBe("aaj ka business update");
    expect(matchWake("hey shiva 1.2 kilo butter use hua.")?.rest).toBe("1.2 kilo butter use hua");
    expect(matchWake("Hi Ceevaa")?.rest).toBe("");
  });

  it("ignores ordinary talk", () => {
    for (const heard of ["aaj ka business update", "Siva ne order diya", "hi, kal ka order", "every day",
      "she was here", "this is seven"]) {
      expect(matchWake(heard), heard).toBeNull();
    }
  });
});
