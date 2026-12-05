// The sign-in page's decisions, without the page (proprietary site code; tested in tests/site.test.ts).
// Everyone signs in through the school account service (dino-ums): Kerf has one "Sign in" button and no accounts, passwords or cards
// of its own. Card or account is chosen on the school account service's own page.
import type { App } from "../sso";

/** "busy": a ticket is being traded for a session. "notices": the school account service's messages, shown once after sign-in. */
export type View = "form" | "busy" | "notices";
export interface Plan {
  /** What the panel shows first. */
  view: View;
  /** Which part of Kerf sent the person here (`?app=`). Null: they came to /sign-in themselves. */
  app: App | null;
  /** A one-time ticket from the school identity service sign-in (`?ums=<ticket>&app=…`): traded for a session, then the app opens. */
  ums?: string;
}

const asApp = (v: string | null): App | null => (v === "editor" || v === "admin" ? v : null);
const TOKEN = /^[A-Za-z0-9_-]{20,200}$/;

/** What to show for this address: `?ums=<ticket>&app=…` (back from the school account sign-in), `?app=editor|admin` (sent here by the
 * Editor or the Admin site). Old emailed links (`?signin=`, `?register=`) no longer do anything: the plain sign-in shows. */
export function planSignIn(search: string): Plan {
  const q = new URLSearchParams(search);
  const app = asApp(q.get("app"));
  const ums = q.get("ums");
  if (ums !== null && TOKEN.test(ums)) return { view: "busy", app: app ?? "editor", ums };
  return { view: "form", app };
}

/** Where the school identity service sign-in (UMS) starts for this app: the Kerf Server sends the browser on to Keycloak. */
export const umsStartFor = (startUrl: string, app: App): string => `${startUrl}?app=${app}`;

/** Which app the Sign in button opens: the one that sent the person here, else the Editor. */
export const signInAppFor = (hint: App | null): App => hint ?? "editor";

/** Where a person goes once signed in. The Editor gets back the laser of a Station link the person followed before signing in. */
export function destinationFor(app: App, station: string | null = null): string {
  if (app === "admin") return "/admin/";
  return station ? `/editor/?station=${encodeURIComponent(station)}` : "/editor/";
}

/** "Work without signing in": the Editor, in its offline mode. */
export const OFFLINE_EDITOR = "/editor/?offline=1";
