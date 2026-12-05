// Shared school computers (dino-ums notice, 2026-12-05): nothing of a person may stay in the browser.
// - A guest (working without signing in) keeps nothing here: they open a file and save by downloading it.
// - At sign-out the person's open tabs, closed files and local drafts are removed, after offering to download any work that never
//   reached the server. Non-personal settings (the bed size) may stay.
import type { DocObject } from "./doc";
import { toSVG } from "./export";
import type { LocalDraft } from "./localdrafts";
import { asDocObjects } from "./stationfix";

export const GUEST = "offline";
export const GUEST_NOTICE = "Nothing is saved on this computer. Download your design before you close the page.";

type Store = Pick<Storage, "getItem" | "setItem" | "removeItem"> & { length?: number; key?: (i: number) => string | null };

/** Keys a person leaves in this browser while signed in (their tabs, their closed files). */
export const personKeys = (owner: string): string[] => [`kerf.workspace.${owner}`, `kerf.closed.${owner}`];

/** Old guest data from before this rule (the signed-out workspace mirror and closed files): removed when the Editor loads. */
export function forgetGuest(store: Store | null): void {
  for (const k of personKeys(GUEST)) { try { store?.removeItem(k); } catch { /* nothing to do */ } }
}

/** Remove everything this person left here: tabs, closed files, and their local drafts (others' drafts stay). */
export function forgetPerson(owner: string, store: Store | null): void {
  for (const k of personKeys(owner)) { try { store?.removeItem(k); } catch { /* nothing to do */ } }
  try {
    const drafts = JSON.parse(store?.getItem("kerf.localdrafts") ?? "[]") as LocalDraft[];
    if (Array.isArray(drafts)) {
      const keep = drafts.filter((d) => d?.job?.pupilId !== owner);
      if (keep.length) store?.setItem("kerf.localdrafts", JSON.stringify(keep)); else store?.removeItem("kerf.localdrafts");
    }
  } catch { try { store?.removeItem("kerf.localdrafts"); } catch { /* nothing to do */ } }
}

/** What to offer to download before signing out: local drafts the server never got, and open tabs with unsaved changes. */
export interface Leftover { name: string; svg: string }

const safe = (name: string): string => (name.replace(/[^\w\- ]+/g, "").trim().replace(/\s+/g, "-").slice(0, 60) || "design");

export function leftovers(drafts: LocalDraft[], tabs: { name: string; objects: DocObject[] }[]): Leftover[] {
  const out: Leftover[] = [];
  const taken = new Set<string>();
  const add = (name: string, objects: DocObject[]) => {
    if (!objects.length) return;
    let n = `${safe(name)}.svg`;
    for (let i = 2; taken.has(n); i++) n = `${safe(name)}-${i}.svg`;
    taken.add(n);
    out.push({ name: n, svg: toSVG(objects) });
  };
  for (const t of tabs) add(t.name, t.objects);
  for (const d of drafts) add(d.job.name ?? "unsaved-design", asDocObjects(d.job.objects));
  return out;
}

/** Should leaving the page warn? A guest with anything on the page has nothing saved anywhere. */
export const guestHasWork = (owner: string | null, shapesOnPage: number, otherTabsWithShapes: number): boolean =>
  owner === GUEST && shapesOnPage + otherTabsWithShapes > 0;
