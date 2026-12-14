import { describe, expect, it } from "vitest";
import { sameFileName } from "../src/workspace";

describe("sameFileName (which waiting send a new send replaces)", () => {
  it("matches the same tab name, ignoring capitals and extra spaces", () => {
    expect(sameFileName("Keyring", "Keyring")).toBe(true);
    expect(sameFileName("  key  ring ", "Key Ring")).toBe(true);
  });
  it("keeps tabs with different names apart, so several can be sent at once", () => {
    expect(sameFileName("Keyring", "Box lid")).toBe(false);
  });
  it("never matches a file with no name (an Untitled tab)", () => {
    expect(sameFileName(null, null)).toBe(false);
    expect(sameFileName("", "")).toBe(false);
    expect(sameFileName(undefined, "Keyring")).toBe(false);
  });
});
