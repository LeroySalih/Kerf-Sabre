// The Admin site's menu: which pages a role sees, in order, with their titles. Kept apart from pages.ts (which draws the pages)
// so that the Station page can show the same menu without loading the Admin site. pagesFor (pages.ts) is built from this list.

export type Features = { laser: boolean; activities: boolean };
export type NavItem = { key: string; title: string };

export const featuresOf = (f: Features | string | null | undefined): Features =>
  f && typeof f === "object" ? f : f === "free" ? { laser: false, activities: false } : { laser: true, activities: true };

const T = {
  overview: "Overview", classes: "Classes", pupils: "Pupils", activities: "Activities", queue: "Queue", materials: "Materials",
  stations: "Stations", stationpages: "Station pages", school: "School", staff: "Station tokens", schools: "Schools",
} as const;
type Key = keyof typeof T;
const item = (key: Key): NavItem => ({ key, title: T[key] });

/** The Admin site's pages for this role and what the school's plan gives it (`features` from /auth/me, or an older server's
 * plan name). Without the laser there is no queue, overview, lasers or Station pages; without activities, no Activities page. */
export function navFor(role: string, features: Features | string | null | undefined = "paid"): NavItem[] {
  if (role === "platform") return [item("schools")];
  const f = featuresOf(features);
  if (role === "technician") return f.laser ? [item("stationpages")] : []; // technicians run the stations and see nothing else here
  if (role !== "admin" && role !== "teacher") return [];
  const base: Key[] = [...(f.laser ? ["overview" as const] : []), "classes", "pupils", ...(f.activities ? ["activities" as const] : []),
    ...(f.laser ? ["queue" as const] : []), "materials", ...(f.laser ? ["stations" as const] : [])];
  const keys: Key[] = role === "admin" ? [...base, ...(f.laser ? ["stationpages" as const] : []), "school", ...(f.laser ? ["staff" as const] : [])] : base;
  return keys.map(item);
}

/** The address of an Admin page from outside the Admin site (the Station page's menu): /admin/ opens on that page. */
export const adminHref = (key: string): string => `/admin/#${encodeURIComponent(key)}`;

/** The page an /admin/ address asks for (its #key), if any. */
export const pageFromHash = (hash: string): string => { try { return decodeURIComponent(hash.replace(/^#/, "")); } catch { return ""; } };
