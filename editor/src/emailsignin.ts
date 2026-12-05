// Signing in through the school account service (dino-ums): the Kerf Server does the Keycloak + UMS exchange and sends the browser to
// /sign-in?ums=<ticket>, which `umsSignIn` trades for a Kerf session. Kerf has no accounts, passwords or cards of its own. The session
// is kept for this tab only (sessionStorage), so closing the tab signs the person out. Tested in tests/emailsignin.test.ts.
import { normaliseBase, request, type Session } from "./server";
import type { App } from "./sso";

type Fetch = typeof fetch;
const key = (app: App) => `kerf.email.${app}`;
interface Saved { token: string; baseUrl: string }

/** The token of an old Kerf sign-in email (`?signin=`), which is now only taken out of the address. */
export const readLinkToken = (search: string): string | null => {
  const t = new URLSearchParams(search).get("signin");
  return t && /^[A-Za-z0-9_-]{20,200}$/.test(t) ? t : null;
};

/** Take `signin=` (or a registration link's `register=`) out of the address so a reload or a bookmark never shows the (already used) link. */
export function cleanLinkFromAddress(loc: Location = location, hist: History = history): void {
  const q = new URLSearchParams(loc.search);
  q.delete("signin");
  q.delete("register");
  q.delete("ums");
  const rest = q.toString();
  try { hist.replaceState(null, "", `${loc.pathname}${rest ? `?${rest}` : ""}`); } catch { /* fine */ }
}

function keep(app: App, token: string, baseUrl: string, st: Storage): void {
  try { st.setItem(key(app), JSON.stringify({ token, baseUrl } satisfies Saved)); } catch { /* fine: it lasts until the page reloads */ }
}

async function sessionFrom(baseUrl: string, token: string, f: Fetch): Promise<Session> {
  const me = await request<{ role: string; id: string; school?: string | null; plan?: string | null; siteAdmin?: boolean; schoolCode?: string | null; features?: Session["features"]; limits?: Session["limits"]; name?: string | null; method?: string | null; dataState?: Session["dataState"] }>({ baseUrl, token }, "GET", "/auth/me", undefined, f);
  return { ...(me.name ? { name: me.name } : {}), ...(me.dataState && me.dataState !== "active" ? { dataState: me.dataState } : {}), baseUrl, token, role: me.role, id: me.id, school: me.school, plan: me.plan, siteAdmin: me.siteAdmin, schoolCode: me.schoolCode, features: me.features, limits: me.limits, email: true };
}

/** The school identity service (UMS) sign-in came back with a one-time ticket: trade it for a Kerf session, kept for this tab like the
 * others (sessionStorage `kerf.email.<app>`), so /editor/ or /admin/ picks it up. The UMS tokens themselves stay on the Kerf Server. */
/** A message from the school account service to show once after sign-in (e.g. "your teacher reset your password"). Never stored. */
export interface UmsNotice { id: string; text: string }

export async function umsSignIn(app: App, baseUrl: string, ticket: string, f: Fetch = fetch, st: Storage = sessionStorage): Promise<Session & { notices: UmsNotice[] }> {
  const base = normaliseBase(baseUrl);
  const r = await request<{ token: string; expiresAt?: string; notices?: UmsNotice[] }>({ baseUrl: base, token: "" }, "POST", "/auth/ums/redeem", { ticket }, f);
  const s = await sessionFrom(base, r.token, f);
  if (r.expiresAt) s.expiresAt = r.expiresAt;
  keep(app, r.token, base, st);
  const notices = Array.isArray(r.notices) ? r.notices.filter((n) => n && typeof n.id === "string" && typeof n.text === "string") : [];
  return Object.assign(s, { notices });
}

/** The person has read the sign-in notices: tell the server, which tells the school account service. Best effort. */
export async function umsNoticesSeen(s: { baseUrl: string; token: string }, ids: string[], f: Fetch = fetch): Promise<void> {
  if (!ids.length) return;
  try { await request(s, "POST", "/auth/ums/notices/seen", { ids }, f); } catch { /* they come back at the next sign-in */ }
}

/** Where the server's school identity service sign-in starts, or null when the server does not offer it. */
export async function fetchUmsStart(baseUrl: string, f: Fetch = fetch): Promise<{ startUrl: string; dino: boolean } | null> {
  try {
    const res = await f(`${normaliseBase(baseUrl)}/api/v1/auth/config`);
    if (!res.ok) return null;
    const c = (await res.json()) as { ums?: { startUrl?: unknown } | null; sso?: unknown };
    const u = c.ums?.startUrl;
    return typeof u === "string" && u.startsWith("/") && !u.startsWith("//") ? { startUrl: u, dino: !!c.sso } : null;
  } catch { return null; }
}

const other = (app: App): App => (app === "admin" ? "editor" : "admin");
const STAFF = new Set(["teacher", "admin", "technician"]);

function savedFor(app: App, st: Storage): Saved | null {
  try { const v = JSON.parse(st.getItem(key(app)) ?? "null") as Saved | null; return v?.token ? v : null; } catch { return null; }
}

/** After a reload: the tab's email session, if it is still good. Staff who signed in to the other app in this tab (the Admin site's
 * "Editor" link, or the Editor's "Admin site") carry that session over instead of signing in again; a pupil's never moves to Admin. */
export async function restoreEmailSignIn(app: App, f: Fetch = fetch, st: Storage = sessionStorage): Promise<Session | null> {
  const own = savedFor(app, st);
  if (own) {
    try { return await sessionFrom(own.baseUrl ?? "", own.token, f); } catch { try { st.removeItem(key(app)); } catch { /* fine */ } }
  }
  const theirs = savedFor(other(app), st);
  if (!theirs || theirs.token === own?.token) return null;
  try {
    const s = await sessionFrom(theirs.baseUrl ?? "", theirs.token, f);
    if (!STAFF.has(s.role)) return null;
    keep(app, theirs.token, theirs.baseUrl ?? "", st);
    return s;
  } catch { try { st.removeItem(key(other(app))); } catch { /* fine */ } return null; }
}

/** Sign out: end the session on the server (best effort) and forget it in this tab. */
export async function endEmailSignIn(app: App, s: Session | null, f: Fetch = fetch, st: Storage = sessionStorage): Promise<void> {
  try {
    st.removeItem(key(app));
    // the same session carried over to the other app ends with it on the server, so forget it there too
    if (s && savedFor(other(app), st)?.token === s.token) st.removeItem(key(other(app)));
  } catch { /* fine */ }
  if (s) { try { await f(`${s.baseUrl}/api/v1/auth/logout`, { method: "POST", headers: { Authorization: `Bearer ${s.token}` } }); } catch { /* it expires anyway */ } }
}
