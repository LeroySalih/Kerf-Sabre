import { describe, expect, it } from "vitest";
import { adminHref, navFor, pageFromHash } from "../src/admin/navlist";
import { pagesFor } from "../src/admin/pages";
import { readFileSync } from "node:fs";

describe("the Admin menu is the same on every page", () => {
  it("the menu list is exactly the Admin site's pages, in order and with the same titles", () => {
    for (const role of ["admin", "teacher", "technician"])
      for (const f of ["paid", "free", { laser: true, activities: false }, { laser: false, activities: true }] as const) {
        expect(navFor(role, f)).toEqual(pagesFor(role, f).map((p) => ({ key: p.key, title: p.title })));
      }
  });
  it("an admin of a paid school sees every school page; a laser PC's station token and a pupil see none", () => {
    expect(navFor("admin").map((n) => n.title)).toEqual(["Overview", "Classes", "Pupils", "Activities", "Queue", "Materials", "Stations", "Station pages", "School", "Station tokens"]);
    expect(navFor("station")).toEqual([]);
    expect(navFor("pupil")).toEqual([]);
  });
  it("a menu link opens /admin/ on that page", () => {
    expect(adminHref("queue")).toBe("/admin/#queue");
    expect(pageFromHash("#queue")).toBe("queue");
    expect(pageFromHash("")).toBe("");
    expect(pageFromHash("#%E0%A4%A")).toBe(""); // a broken address is ignored
  });
  it("the Station page and the laser picker both show the menu (and the old lone Admin site link is gone)", () => {
    const src = readFileSync(new URL("../src/stationui.ts", import.meta.url), "utf8");
    expect(src.match(/adminMenu\(session\)/g)?.length).toBe(2);
    expect(src).not.toContain('"Admin site")');
  });
});
