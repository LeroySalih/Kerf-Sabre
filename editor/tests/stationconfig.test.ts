import { describe, expect, it } from "vitest";
import { PANEL_ICONS, agentCommand, configRights, rememberedKind, shellFor, stationChoices } from "../src/stationconfig";
import { readFileSync } from "node:fs";

describe("station configuration panel", () => {
  it("shows to staff only; the Cutter command and delete are for school admins", () => {
    expect(configRights("station").show).toBe(false);
    expect(configRights("pupil").show).toBe(false);
    expect(configRights("technician")).toEqual({ show: true, edit: false, cutter: false, remove: false });
    expect(configRights("teacher")).toEqual({ show: true, edit: true, cutter: false, remove: false });
    expect(configRights("admin")).toEqual({ show: true, edit: true, cutter: true, remove: true });
  });
  it("copies the command for this PC: Windows unless the browser is on a Mac or Linux", () => {
    expect(shellFor("Win32")).toBe("windows");
    expect(shellFor("MacIntel")).toBe("unix");
    expect(shellFor("Linux x86_64")).toBe("unix");
    const p = { token: "kst_abc", station: "station-2", kind: "practice" as const };
    expect(agentCommand("https://kerf.example.org/", p, "Win32")).toBe("python fake_cutter.py --url https://kerf.example.org --token kst_abc --station station-2");
    expect(agentCommand("https://kerf.example.org", p, "MacIntel")).toBe("python3 fake_cutter.py --url https://kerf.example.org --token kst_abc --station station-2");
  });
  it("the Creality Falcon Cutter is always the Windows run_cutter.bat", () => {
    const p = { token: "kst_abc", station: "station-2", kind: "creality-falcon" as const };
    expect(agentCommand("https://kerf.example.org", p, "MacIntel")).toBe("run_cutter.bat --url https://kerf.example.org --token kst_abc --station station-2");
  });
  it("remembers the Cutter chosen for each laser, Practice by default", () => {
    const store = (v: string | null) => ({ getItem: (k: string) => (k === "kerf.cutterKind.station-2" ? v : null) });
    expect(rememberedKind("station-2", store("creality-falcon"))).toBe("creality-falcon");
    expect(rememberedKind("station-2", store(null))).toBe("practice");
    expect(rememberedKind("station-2", store("nonsense"))).toBe("practice");
    expect(rememberedKind("station-2", null)).toBe("practice");
  });
  it("the Station list holds every laser in name order and always this page's own, which it starts on", () => {
    expect(stationChoices(["station-10", "station-2", "station-1"], "station-2")).toEqual(["station-1", "station-2", "station-10"]);
    expect(stationChoices([], "station-3")).toEqual(["station-3"]);
    expect(stationChoices(["station-1"], "station-3")).toEqual(["station-1", "station-3"]);
    const src = readFileSync(new URL("../src/stationconfig.ts", import.meta.url), "utf8");
    expect(src).toContain('el("label", {}, "Station ", target), el("label", {}, "Cutter ", kind)');
    expect(src).toContain("makeCutterPackage(s, target.value || station,");
  });
  it("Copy, Edit and Delete are icon buttons (copy, pencil, trash) on the Cutter's row, each named for screen readers", () => {
    expect(Object.keys(PANEL_ICONS).sort()).toEqual(["copy", "pencil", "trash"]);
    const src = readFileSync(new URL("../src/stationconfig.ts", import.meta.url), "utf8");
    expect(src).toContain('iconBtn("copy", "Copy the command to run the Cutter"');
    expect(src).toContain('iconBtn("pencil", "Edit station"');
    expect(src).toContain('iconBtn("trash", "Delete station"');
    expect(src).toMatch(/"Server address ", url\), copy, \.\.\.tools\)/);
  });
});
