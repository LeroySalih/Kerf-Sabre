// The sign-in panel on the landing page and on /sign-in (proprietary site code). One "Sign in" button starts the school account
// sign-in (dino-ums, through the Kerf Server and Keycloak). Coming back with a one-time ticket, it trades the ticket for a session, shows
// the school account's notices once, and goes on to /editor/ or /admin/, where the session is picked up from this tab's sessionStorage.
// The decisions are in signinlogic.ts (tested).
import { cleanLinkFromAddress, fetchUmsStart, umsNoticesSeen, umsSignIn } from "../emailsignin";
import { takeProblem } from "../signinpage";
import { destinationFor, planSignIn, signInAppFor, umsStartFor, type View } from "./signinlogic";

const text = (e: unknown): string => (e instanceof Error ? e.message : String(e));
const base = (): string => (location.protocol.startsWith("http") ? location.origin : "");
const station = (): string | null => { try { return sessionStorage.getItem("kerf.station"); } catch { return null; } };

export function mountPanel(root: HTMLElement): void {
  const plan = planSignIn(location.search);
  let view: View = plan.view;
  const all = <T extends Element>(sel: string) => [...root.querySelectorAll<T>(sel)];
  const one = <T extends Element>(sel: string) => root.querySelector<T>(sel)!;
  const viewEl = (v: View) => one<HTMLElement>(`[data-view="${v}"]`);

  function alert(msg: string): void {
    for (const a of all<HTMLElement>("[data-alert]")) {
      const mine = viewEl(view).contains(a);
      a.textContent = mine ? msg : "";
      a.hidden = !mine || !msg;
    }
  }

  function show(v: View, focus = false): void {
    view = v;
    for (const el of all<HTMLElement>("[data-view]")) el.hidden = el.dataset.view !== v;
    one<HTMLElement>("[data-foot]").hidden = v !== "form";
    for (const h of all<HTMLElement>(".kp-title")) h.removeAttribute("id");
    const title = viewEl(v).querySelector<HTMLElement>(".kp-title");
    if (title) {
      title.id = "kerf-signin-title";
      if (focus) { title.tabIndex = -1; title.focus(); }
    }
    alert("");
  }

  const go = one<HTMLButtonElement>("[data-signin]");
  go.addEventListener("click", () => void (async () => {
    alert("");
    go.setAttribute("aria-busy", "true");
    const cfg = await fetchUmsStart(base());
    if (!cfg) { alert("Can't reach the school sign-in right now. Check your network and try again."); go.removeAttribute("aria-busy"); return; }
    location.assign(umsStartFor(cfg.startUrl, signInAppFor(plan.app)));
  })());

  show(view);
  const problem = takeProblem();
  if (problem && view === "form") alert(problem);

  if (plan.ums) {
    const umsApp = plan.app ?? "editor";
    cleanLinkFromAddress(); // the ticket works once: never leave it in the address bar or history
    const done = () => location.replace(destinationFor(umsApp, umsApp === "editor" ? station() : null));
    void umsSignIn(umsApp, base(), plan.ums)
      .then((s) => {
        if (!s.notices.length) return done();
        one<HTMLElement>("[data-notice-list]").replaceChildren(...s.notices.map((n) => { const li = document.createElement("li"); li.textContent = n.text; return li; }));
        show("notices", true);
        const ok = one<HTMLButtonElement>("[data-notices-ok]");
        ok.addEventListener("click", () => {
          ok.setAttribute("aria-busy", "true");
          void umsNoticesSeen(s, s.notices.map((n) => n.id)).finally(done);
        }, { once: true });
      })
      .catch((e) => { show("form"); alert(text(e)); });
  }
}
