import { describe, expect, it } from "vitest";
import type { LocalDraft } from "../src/localdrafts";
import { GUEST, forgetGuest, forgetPerson, guestHasWork, leftovers } from "../src/sharedcomputer";

class Mem {
  m = new Map<string, string>();
  getItem(k: string) { return this.m.get(k) ?? null; }
  setItem(k: string, v: string) { this.m.set(k, v); }
  removeItem(k: string) { this.m.delete(k); }
}

const square = { start: [0, 0], segments: [{ type: "line", to: [10, 0] }, { type: "line", to: [10, 10] }, { type: "line", to: [0, 0] }], closed: true,
  matrix: [1, 0, 0, 1, 0, 0], layer: "cut", id: "o1" };
const draft = (pupil: string, name: string | null = "Keyring"): LocalDraft =>
  ({ id: `local-${pupil}`, savedAt: "2026-12-05T10:00:00Z", reason: "offline", job: { pupilId: pupil, name, objects: [square] } as unknown as LocalDraft["job"] });

describe("shared school computers", () => {
  it("removes old guest work when the Editor loads", () => {
    const st = new Mem();
    st.setItem(`kerf.workspace.${GUEST}`, "{}");
    st.setItem(`kerf.closed.${GUEST}`, "[]");
    st.setItem("kerf.bedsize", "600x400");
    forgetGuest(st);
    expect([...st.m.keys()]).toEqual(["kerf.bedsize"]); // non-personal settings stay
  });

  it("sign-out leaves nothing of the person, and keeps other people's drafts", () => {
    const st = new Mem();
    st.setItem("kerf.workspace.p1", "{}");
    st.setItem("kerf.closed.p1", "[]");
    st.setItem("kerf.workspace.p2", "{}");
    st.setItem("kerf.localdrafts", JSON.stringify([draft("p1"), draft("p2")]));
    forgetPerson("p1", st);
    expect(st.getItem("kerf.workspace.p1")).toBeNull();
    expect(st.getItem("kerf.closed.p1")).toBeNull();
    expect(st.getItem("kerf.workspace.p2")).toBe("{}");
    expect(JSON.parse(st.getItem("kerf.localdrafts")!).map((d: LocalDraft) => d.job.pupilId)).toEqual(["p2"]);
    forgetPerson("p2", st);
    expect(st.getItem("kerf.localdrafts")).toBeNull();
  });

  it("offers unsaved tabs and local drafts as SVG downloads with distinct names", () => {
    const tabs = [{ name: "My box", objects: [] }, { name: "Keyring", objects: [{ id: 1, path: { start: { x: 0, y: 0 }, segs: [{ t: "l" as const, to: { x: 5, y: 0 } }], closed: false }, matrix: [1, 0, 0, 1, 0, 0] as [number, number, number, number, number, number], layer: "cut" as const }] }];
    const out = leftovers([draft("p1"), draft("p1", null)], tabs);
    expect(out.map((f) => f.name)).toEqual(["Keyring.svg", "Keyring-2.svg", "unsaved-design.svg"]); // an empty tab is left out
    expect(out.every((f) => f.svg.startsWith("<?xml") || f.svg.includes("<svg"))).toBe(true);
  });

  it("warns a guest before leaving with work on the page", () => {
    expect(guestHasWork(GUEST, 3, 0)).toBe(true);
    expect(guestHasWork(GUEST, 0, 1)).toBe(true);
    expect(guestHasWork(GUEST, 0, 0)).toBe(false);
    expect(guestHasWork("p1", 3, 0)).toBe(false); // signed in: the server has it (the Editor's own unsaved-changes warning covers the rest)
  });
});
