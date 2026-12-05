import { describe, expect, it } from "vitest";
import { cleanLinkFromAddress, endEmailSignIn, readLinkToken, restoreEmailSignIn, umsSignIn } from "../src/emailsignin";

class Mem implements Storage {
  m = new Map<string, string>();
  get length() { return this.m.size; }
  clear() { this.m.clear(); }
  getItem(k: string) { return this.m.get(k) ?? null; }
  key(i: number) { return [...this.m.keys()][i] ?? null; }
  removeItem(k: string) { this.m.delete(k); }
  setItem(k: string, v: string) { this.m.set(k, v); }
}
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const TOKEN = "A".repeat(43);

describe("email sign-in", () => {
  it("reads only a well-formed link token", () => {
    expect(readLinkToken(`?signin=${TOKEN}`)).toBe(TOKEN);
    expect(readLinkToken("?signin=short")).toBeNull();
    expect(readLinkToken("?signin=<script>aaaaaaaaaaaaaaaaaaaa")).toBeNull();
    expect(readLinkToken("?station=station-1")).toBeNull();
  });

  it("keeps the session in this tab, and restores and ends it", async () => {
    const calls: [string, string, string | null][] = [];
    const bodies: unknown[] = [];
    let alive = true;
    const f = (async (url: string, init?: RequestInit) => {
      calls.push([init?.method ?? "GET", url, (init?.headers as Record<string, string> | undefined)?.Authorization ?? null]);
      if (url.endsWith("/auth/ums/redeem")) { bodies.push(JSON.parse(String(init?.body))); return json({ token: "kt_session", expiresAt: "2026-11-24T20:00:00Z" }); }
      if (url.endsWith("/auth/me")) return alive ? json({ role: "teacher", id: "st-1", school: "westfield-high", plan: "free", method: "ums", name: "Ms Art", features: { laser: false, activities: false } }) : json({ code: "unauthorized", message: "no" }, 401);
      if (url.endsWith("/auth/logout")) { alive = false; return json({}); }
      return json({}, 404);
    }) as typeof fetch;
    const st = new Mem();
    const s = await umsSignIn("admin", "", TOKEN, f, st);
    expect(bodies).toEqual([{ ticket: TOKEN }]);
    expect(s).toMatchObject({ token: "kt_session", role: "teacher", school: "westfield-high", email: true, name: "Ms Art", features: { laser: false } });
    expect(JSON.parse(st.getItem("kerf.email.admin")!)).toEqual({ token: "kt_session", baseUrl: "" }); // never the UMS tokens
    expect((await restoreEmailSignIn("admin", f, st))?.id).toBe("st-1");
    await endEmailSignIn("admin", s, f, st);
    expect(st.getItem("kerf.email.admin")).toBeNull();
    expect(calls.at(-1)).toEqual(["POST", "/api/v1/auth/logout", "Bearer kt_session"]);
    st.setItem("kerf.email.admin", JSON.stringify({ token: "kt_session", baseUrl: "" }));
    expect(await restoreEmailSignIn("admin", f, st)).toBeNull(); // the server says it is over: forgotten
    expect(st.getItem("kerf.email.admin")).toBeNull();
  });

  it("carries a staff session from the Admin site to the Editor in the same tab, never a pupil's to Admin", async () => {
    let role = "admin", alive = true;
    const f = (async (url: string) => {
      if (url.endsWith("/auth/me")) return alive ? json({ role, id: "u-1", school: "westfield-high", method: "ums" }) : json({ code: "unauthorized", message: "no" }, 401);
      if (url.endsWith("/auth/logout")) { alive = false; return json({}); }
      return json({}, 404);
    }) as typeof fetch;
    const st = new Mem();
    st.setItem("kerf.email.admin", JSON.stringify({ token: "ku_staff", baseUrl: "" }));
    const s = await restoreEmailSignIn("editor", f, st);
    expect(s).toMatchObject({ token: "ku_staff", role: "admin" });
    expect(JSON.parse(st.getItem("kerf.email.editor")!).token).toBe("ku_staff");
    await endEmailSignIn("editor", s, f, st); // signing out ends it in both
    expect(st.getItem("kerf.email.editor")).toBeNull();
    expect(st.getItem("kerf.email.admin")).toBeNull();

    alive = true; role = "pupil";
    const pupil = new Mem();
    pupil.setItem("kerf.email.editor", JSON.stringify({ token: "ku_pupil", baseUrl: "" }));
    expect(await restoreEmailSignIn("admin", f, pupil)).toBeNull();
    expect(pupil.getItem("kerf.email.admin")).toBeNull();
  });

});

describe("old links", () => {
  it("takes the link out of the address", () => {
    const seen: string[] = [];
    cleanLinkFromAddress({ pathname: "/sign-in", search: `?register=${TOKEN}` } as Location, { replaceState: (_a: unknown, _b: string, u: string) => seen.push(u) } as unknown as History);
    expect(seen).toEqual(["/sign-in"]);
  });
});

describe("school identity service (UMS) sign-in", () => {
  it("trades the one-time ticket for a session kept in this tab; the UMS tokens never reach the browser", async () => {
    let sent: unknown = null;
    const f = (async (url: string, init?: RequestInit) => {
      if (url.endsWith("/auth/ums/redeem")) { sent = JSON.parse(String(init?.body)); return json({ token: "ku_session", role: "teacher", id: "p-1", app: "admin", expiresAt: "2026-12-04T20:00:00Z" }); }
      if (url.endsWith("/auth/me")) return json({ role: "teacher", id: "p-1", school: "westfield-high", method: "ums" });
      return json({}, 404);
    }) as typeof fetch;
    const st = new Mem();
    const { umsSignIn } = await import("../src/emailsignin");
    const s = await umsSignIn("admin", "", TOKEN, f, st);
    expect(sent).toEqual({ ticket: TOKEN });
    expect(s).toMatchObject({ token: "ku_session", role: "teacher", email: true });
    expect(JSON.parse(st.getItem("kerf.email.admin")!)).toEqual({ token: "ku_session", baseUrl: "" });
  });

  it("passes on the school account service's notices, then marks them seen", async () => {
    const seen: unknown[] = [];
    const f = (async (url: string, init?: RequestInit) => {
      if (url.endsWith("/auth/ums/redeem")) return json({ token: "ku_s", role: "pupil", id: "p-2", notices: [{ id: "n1", text: "Your teacher reset your password." }, { id: 3 }] });
      if (url.endsWith("/auth/me")) return json({ role: "pupil", id: "p-2", school: "westfield-high", method: "ums" });
      if (url.endsWith("/auth/ums/notices/seen")) { seen.push(JSON.parse(String(init?.body))); return new Response(null, { status: 204 }); }
      return json({}, 404);
    }) as typeof fetch;
    const { umsSignIn, umsNoticesSeen } = await import("../src/emailsignin");
    const s = await umsSignIn("editor", "", TOKEN, f, new Mem());
    expect(s.notices).toEqual([{ id: "n1", text: "Your teacher reset your password." }]);
    await umsNoticesSeen(s, s.notices.map((n) => n.id), f);
    expect(seen).toEqual([{ ids: ["n1"] }]);
  });

  it("finds the start address only when the server offers it", async () => {
    const { fetchUmsStart } = await import("../src/emailsignin");
    const cfg = (body: unknown) => (async () => json(body)) as unknown as typeof fetch;
    expect(await fetchUmsStart("", cfg({ ums: { startUrl: "/api/v1/auth/ums/start" }, sso: null }))).toEqual({ startUrl: "/api/v1/auth/ums/start", dino: false });
    expect(await fetchUmsStart("", cfg({ ums: null, sso: {} }))).toBeNull();
    expect(await fetchUmsStart("", cfg({ ums: { startUrl: "//evil.example/x" } }))).toBeNull();
  });
});
