import { describe, expect, it } from "vitest";
import { NO_AGREEMENT_TEXT, READ_ONLY_TEXT, agreementText, showAgreementBanner } from "../src/agreement";

/** Just enough of a document for the banner. */
function fakeDoc() {
  const kids: { id: string; textContent: string; dataset: Record<string, string>; remove: () => void }[] = [];
  const make = () => {
    const e = { id: "", className: "", textContent: "", dataset: {} as Record<string, string>, setAttribute: () => undefined,
      remove: () => { kids.splice(kids.indexOf(e), 1); } };
    return e;
  };
  const doc = { kids, getElementById: (id: string) => kids.find((k) => k.id === id) ?? null, createElement: make,
    body: { prepend: (e: (typeof kids)[number]) => { kids.unshift(e); } } };
  return doc;
}

describe("the school's data agreement banner", () => {
  it("words each state", () => {
    expect(agreementText("read_only")).toBe(READ_ONLY_TEXT);
    expect(agreementText("none")).toBe(NO_AGREEMENT_TEXT);
    expect(agreementText("active")).toBeNull();
    expect(agreementText(undefined)).toBeNull();
  });
  it("shows once at the top of the page and goes away", () => {
    const doc = fakeDoc();
    showAgreementBanner("read_only", doc as unknown as Document);
    showAgreementBanner("read_only", doc as unknown as Document);
    expect(doc.kids.length).toBe(1);
    expect(doc.kids[0]!.textContent).toContain("read-only");
    showAgreementBanner("none", doc as unknown as Document);
    expect(doc.kids[0]!.dataset.state).toBe("none");
    showAgreementBanner("active", doc as unknown as Document);
    expect(doc.kids.length).toBe(0);
  });
});
