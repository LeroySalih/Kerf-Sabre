// The station configuration panel at the top of a laser's Station page (staff only), and the add/edit station form.
// It replaces the Admin site's old Stations page: the laser's details, Edit and Delete, and which Cutter runs it (Practice or
// Creality Falcon) with a button that copies the command that starts that Cutter on this PC. The command is for this page's
// station unless the Station list picks another; Edit and Delete are always for this page's station.
import { infoDialog, openDialog, type DialogValue } from "./dialog";
import { profileFromForm, stationFields } from "./machineform";
import { btn, el, msg } from "./dom";
import {
  cutterCommand, cutterKinds, deleteMachine, getMachine, getMachineDoc, listStations, makeCutterPackage, putMachine,
  type CutterKind, type CutterPackage, type MachineInfo, type Session, type StationInfo,
} from "./server";

/** What a role may do in the panel: the server enforces it too (machines: teachers and admins; Cutter packages and delete: admins). */
export function configRights(role: string): { show: boolean; edit: boolean; cutter: boolean; remove: boolean } {
  const staff = role === "admin" || role === "teacher" || role === "technician";
  return { show: staff, edit: role === "admin" || role === "teacher", cutter: role === "admin", remove: role === "admin" };
}

/** The shell the command is for: Windows unless the browser says Mac or Linux. */
export function shellFor(platform: string): "windows" | "unix" {
  return /win/i.test(platform) || !platform ? "windows" : "unix";
}

/** The command that starts the chosen Cutter on this PC. The Creality Falcon Cutter only runs on Windows. */
export function agentCommand(base: string, p: Pick<CutterPackage, "token" | "station" | "kind">, platform: string): string {
  return cutterCommand(base, p.token, p.station, p.kind, p.kind === "creality-falcon" ? "windows" : shellFor(platform));
}

/** Small line icons for the panel's buttons (kept here, not in icons.ts, which is the design palette's set). */
export const PANEL_ICONS = {
  copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V5.5A1.5 1.5 0 0 0 14.5 4h-9A1.5 1.5 0 0 0 4 5.5v9A1.5 1.5 0 0 0 5.5 16H8"/>',
  pencil: '<path d="M4 20l1-4.2L16.3 4.5a1.8 1.8 0 0 1 2.5 0l.7.7a1.8 1.8 0 0 1 0 2.5L8.2 19z"/><path d="M14.5 6.3l3.2 3.2"/>',
  trash: '<path d="M4 7h16M10 4h4M6 7l1 13h10l1-13"/><path d="M10 11v6M14 11v6"/>',
} as const;
/** An icon-only button: the label is its tooltip and what a screen reader says. */
function iconBtn(icon: keyof typeof PANEL_ICONS, label: string, fn: () => void, cls = ""): HTMLButtonElement {
  const b = btn("", fn, `st-icon ${cls}`.trim());
  b.title = label;
  b.setAttribute("aria-label", label);
  b.innerHTML = `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${PANEL_ICONS[icon]}</svg>`;
  return b;
}

const KIND_KEY = (station: string) => `kerf.cutterKind.${station}`;
/** The Cutter last chosen for this laser on this browser (Practice until someone picks the Creality Falcon). */
export function rememberedKind(station: string, store: Pick<Storage, "getItem"> | null = safeStorage()): CutterKind {
  try { return store?.getItem(KIND_KEY(station)) === "creality-falcon" ? "creality-falcon" : "practice"; } catch { return "practice"; }
}
/** The stations the Cutter command can be for: every laser of the school, in name order, always including this page's own. */
export function stationChoices(ids: readonly string[], current: string): string[] {
  return [...new Set([current, ...ids])].sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
}
function safeStorage(): Storage | null { try { return localStorage; } catch { return null; } }

/** Add a station (no `cur`) or change one. Opens the form, then saves the profile. Resolves true if something was saved. */
export async function stationForm(s: Session, cur?: Record<string, unknown>): Promise<boolean> {
  let typed: Record<string, DialogValue> | null = null;
  for (;;) {
    const fields = stationFields(cur as never).map((f) => (typed && f.key in typed ? { ...f, value: typed[f.key]! } : f));
    const v = await openDialog(cur ? `Edit ${String(cur.id)}` : "Add a station", fields, { ok: "Save", intro: cur ? "The Cutter reads the laser's real settings when it connects." : "A station is one laser and the PC that runs it. Open its Station page to get the command that starts its Cutter." });
    if (!v) return false;
    try {
      await putMachine(s, profileFromForm(v, cur));
      return true;
    } catch (e) {
      await infoDialog("That didn't work", [msg(e)]);
      typed = v; // a mistake does not mean typing it all again
    }
  }
}

/**
 * The panel. It is built once and kept across the Station page's 2-second redraws (so a half-typed address or an open
 * list is not lost); `update` refreshes the status line. `onDeleted` leaves the page once the laser is gone.
 */
export function stationConfigPanel(s: Session, station: string, onDeleted: () => void): { el: HTMLElement; update: (st: StationInfo | undefined, listed?: boolean) => void } {
  const rights = configRights(s.role);
  const box = el("details", { class: "st-card st-config" });
  try { box.open = localStorage.getItem("kerf.stationConfig.open") !== "0"; } catch { box.open = true; }
  box.addEventListener("toggle", () => { try { localStorage.setItem("kerf.stationConfig.open", box.open ? "1" : "0"); } catch { /* fine */ } window.dispatchEvent(new Event("resize")); });
  const summary = el("summary", {}, el("h2", {}, "Station configuration"));
  const status = el("div", { class: "st-cfg-status" });
  let machine: MachineInfo | null = null;
  const loadMachine = () => void getMachine(s, station).then((m) => { machine = m; }).catch(() => { /* shown as unknown */ });
  loadMachine();

  // which laser the Cutter command is for: this page's station unless someone picks another (e.g. setting up a PC for a different laser)
  const target = el("select", { "aria-label": "Which station" }, new Option(station, station)) as HTMLSelectElement;
  const fillTargets = (ids: readonly string[]) => {
    const keep = target.value || station;
    target.replaceChildren(...stationChoices(ids, station).map((id) => new Option(id === station ? `${id} (this station)` : id, id)));
    target.value = stationChoices(ids, station).includes(keep) ? keep : station;
  };
  fillTargets([]);
  if (rights.cutter) void listStations(s).then((all) => fillTargets(all.map((x) => x.id))).catch(() => { /* this station only */ });
  const kind = el("select", { "aria-label": "Which Cutter" },
    new Option("Practice: behaves like a laser, cuts nothing", "practice"),
    new Option("Creality Falcon: runs the real laser (Windows PC)", "creality-falcon")) as HTMLSelectElement;
  kind.value = rememberedKind(station);
  target.addEventListener("change", () => {
    const k = rememberedKind(target.value);
    if (!(kind.options[1] as HTMLOptionElement).disabled || k === "practice") kind.value = k;
    out.replaceChildren();
  });
  kind.addEventListener("change", () => { try { localStorage.setItem(KIND_KEY(target.value), kind.value); } catch { /* fine */ } out.replaceChildren(); });
  const url = el("input", { type: "text", value: s.baseUrl || location.origin, "aria-label": "Server address", style: "min-width:18em" }) as HTMLInputElement;
  const out = el("div", { class: "st-cfg-out" });

  if (rights.cutter) {
    void cutterKinds(s).then((k) => {
      const falcon = kind.options[1] as HTMLOptionElement;
      falcon.disabled = !k["creality-falcon"].available;
      if (falcon.disabled) { falcon.text = "Creality Falcon (not built on this server yet)"; if (kind.value === "creality-falcon") kind.value = "practice"; }
    }).catch(() => { /* the button says what is wrong */ });
  }

  const copy = iconBtn("copy", "Copy the command to run the Cutter", () => void (async () => {
    copy.disabled = true;
    try {
      const p = await makeCutterPackage(s, target.value || station, kind.value as CutterKind);
      const base = (url.value.trim() || location.origin).replace(/\/+$/, "");
      const cmd = agentCommand(base, p, navigator.platform || navigator.userAgent);
      let copied = false;
      try { await navigator.clipboard.writeText(cmd); copied = true; } catch { /* shown for copying by hand */ }
      const text = el("input", { type: "text", readonly: "", value: cmd, class: "st-cfg-cmd", "aria-label": "The command" }) as HTMLInputElement;
      const falcon = p.kind === "creality-falcon";
      out.replaceChildren(
        el("p", { class: "st-note" }, copied ? "Copied. Paste it into a Command Prompt (Terminal on a Mac) opened in the unzipped kerf-cutter folder." : "Select the command below and copy it (Ctrl+C), then paste it into a Command Prompt in the unzipped kerf-cutter folder."),
        el("div", { class: "row" }, text, btn("Copy again", () => void navigator.clipboard?.writeText(cmd).catch(() => { text.select(); }))),
        el("p", {}, el("a", { class: "btnlink", href: `${base}${p.downloadPath}`, download: p.fileName }, `Download ${p.fileName}`),
          el("span", { class: "hint" }, ` if this PC does not have it yet. The link works until ${new Date(p.expiresAt).toLocaleTimeString()}.`)),
        el("p", { class: "hint" }, falcon
          ? "Close LightBurn, LaserGRBL and any Creality software first: only one program can use the laser's USB port. After the first run, double-click run_cutter.bat instead."
          : "The practice Cutter needs Python 3.11 or newer and, once: python -m pip install websockets"),
        el("p", { class: "hint" }, `The command holds a new token for ${p.station}: keep it private. Each press makes a new one; old ones work until revoked on the Station tokens page.`));
      if (!copied) text.select();
    } catch (e) { out.replaceChildren(el("p", { class: "st-error", role: "alert" }, msg(e))); }
    copy.disabled = false;
  })(), "on");

  const edit = iconBtn("pencil", "Edit station", () => void (async () => {
    let cur;
    try { cur = await getMachineDoc(s, station); } catch (e) { await infoDialog("That didn't work", [msg(e)]); return; }
    if (await stationForm(s, cur)) loadMachine();
  })());
  const del = iconBtn("trash", "Delete station", () => void (async () => {
    if (!confirm(`Delete ${station}? Its camera calibration and its Cutter tokens are removed too. This cannot be undone.`)) return;
    try { await deleteMachine(s, station); onDeleted(); } catch (e) { await infoDialog("That didn't work", [msg(e)]); }
  })(), "danger");

  const tools = [...(rights.edit ? [edit] : []), ...(rights.remove ? [del] : [])];
  box.append(summary, status,
    ...(rights.cutter
      ? [el("div", { class: "st-cfg-row" }, el("label", {}, "Station ", target), el("label", {}, "Cutter ", kind), el("label", {}, "Server address ", url), copy, ...tools), out]
      : [el("p", { class: "hint" }, "Only a school admin can choose the Cutter and copy the command that starts it."), ...(tools.length ? [el("div", { class: "st-cfg-row" }, ...tools)] : [])]));

  const update = (st: StationInfo | undefined, listed = true) => {
    if (!listed) { // deleted (or replaced) since this page opened: say so instead of offering to set it up
      status.replaceChildren(el("span", { class: "st-error" }, `There is no station called ${station} any more. Choose another station.`));
      return;
    }
    const bits = [machine?.name, machine ? `${machine.bed.widthMm} x ${machine.bed.heightMm} mm bed` : "",
      st?.online ? `Cutter ${st.cutterVersion ?? "?"}` : `Cutter last seen ${st?.lastSeen ? new Date(st.lastSeen).toLocaleString() : "never"}`];
    status.replaceChildren(el("span", {}, bits.filter(Boolean).join(" · ")), " ",
      el("span", { class: `tag ${st?.calibrated ? "ok" : "warn"}` }, st?.calibrated ? "camera calibrated" : "camera not calibrated"));
  };
  return { el: box, update };
}
