// The school's data agreement in its school account (UMS), from /auth/me `dataState` (shared 0.2.51). While it has ended (read_only)
// nothing can be changed, only looked at and downloaded; while it is not signed yet (none) pupil features are off. A banner says so on
// every page of the Editor and the Admin site.

export type DataState = "active" | "none" | "read_only";

export const READ_ONLY_TEXT = "Your school's agreement with mr-salih.org has ended. Kerf is read-only: you can look at and download work, but not change it.";
export const NO_AGREEMENT_TEXT = "Your school needs to sign its data agreement in UMS first. Until then, pupils can't use Kerf.";

export function agreementText(state: string | null | undefined): string | null {
  if (state === "read_only") return READ_ONLY_TEXT;
  if (state === "none") return NO_AGREEMENT_TEXT;
  return null;
}

/** Show (or take away) the banner at the top of the page. */
export function showAgreementBanner(state: string | null | undefined, doc: Document = document): void {
  const text = agreementText(state);
  let el = doc.getElementById("kerf-agreement");
  if (!text) { el?.remove(); return; }
  if (!el) {
    el = doc.createElement("div");
    el.id = "kerf-agreement";
    el.className = "kerf-agreement";
    el.setAttribute("role", "status");
    doc.body.prepend(el);
  }
  el.dataset.state = String(state);
  el.textContent = text;
}
