// Station mode (laser PC, signed in with the station token) and the teacher's Queue screen.
// Station mode: the queue, the job that is next for this laser, Frame, confirm the material, Start, progress, Stop.
// Nothing here talks to the laser: the server relays to the Cutter on this PC.
import { createAlignView, type AlignView } from "./alignui";
import { openCalibration } from "./calibrateui";
import type { Calibration } from "./alignlogic";
import { confirmDialog, infoDialog, openDialog } from "./dialog";
import { describeDuplicates } from "./dedupe";
import { dedupeJob, openPathsOf } from "./stationfix";
import { fillWindow, shortDate } from "./dom";
import { adminHref, navFor } from "./admin/navlist";
import { findPreset, presetLabel, setPresets, type Preset } from "./presets";
import {
  STATUS_TEXT, ServerError, changeJobDesign, changeJobPreset, disconnectStation, getPreset, listPresets, markTested, pupilLabel, takeJob, approveJob, assignJob, cameraUrl, cancelJob, controlStation, deferJob, describeDuration, frameJob, getCalibration, getJob, getMachine, placeJob,
  listJobsByStatus, listQueue, listStations, moveInQueue, rejectJob,
  type JobSummary, type QueueEntry, type Session, type StationInfo,
} from "./server";
import { applyFilter, filterBar, type FilterBar, type Focus } from "./queuefilter";
import { bulkText, prune, runEach, toggleAll } from "./queueselect";
import { configRights, stationConfigPanel, stationForm } from "./stationconfig";
import { cutTimeEstimate, formatClock, jobSettings, jobsToLoad, previewSvg, progressPct, remainingText, sizeOf, sizeText, stepState } from "./stationlogic";

const POLL_MS = 2000;

type Kid = string | Node;
function h<K extends keyof HTMLElementTagNameMap>(tag: K, attrs: Record<string, string> = {}, ...kids: Kid[]): HTMLElementTagNameMap[K] {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) { if (k === "class") el.className = v; else el.setAttribute(k, v); }
  el.append(...kids);
  return el;
}
const button = (label: string, onClick: () => void, cls = ""): HTMLButtonElement => {
  const b = h("button", { type: "button", class: cls }, label);
  b.addEventListener("click", () => onClick());
  return b;
};
const msg = (e: unknown): string => (e instanceof Error ? e.message : String(e));

/** A poller that never overlaps itself and stops cleanly. */
function poller(fn: () => Promise<void>, ms = POLL_MS): () => void {
  let stopped = false, timer: ReturnType<typeof setTimeout> | undefined;
  const tick = async () => {
    if (stopped) return;
    try { await fn(); } catch { /* shown by the screen as "connection lost" next time */ }
    if (!stopped) timer = setTimeout(tick, ms);
  };
  void tick();
  return () => { stopped = true; clearTimeout(timer); };
}

// ---------------------------------------------------------------- Station mode

/** A technician (or an admin) opens a laser's Station page: `stationId` says which laser; `onOtherStation` offers the picker again. */
export function openStation(session: Session, onSignOut: () => void, opts: { stationId?: string; onOtherStation?: () => void } = {}): void {
  const root = document.getElementById("station")!;
  root.hidden = false;
  root.replaceChildren();
  const stationId = opts.stationId ?? session.id;
  const jobCache = new Map<string, Awaited<ReturnType<typeof getJob>>>();
  /** Material versions files were sent with ("id@version"): a version never changes, so each is fetched once. */
  const sentPresets = new Map<string, Preset>();
  const sentKey = (p: { id: string; version: number }) => `${p.id}@${p.version}`;
  let presetPolls = 0;
  let confirmed = false;
  let confirmedFor = "";
  let notice = "";
  let noticeKind: "info" | "error" = "info";
  let lastJob: { id: string; text: string; ok: boolean } | null = null;
  let seenCurrent: string | null = null;
  let busy = false;
  let cam: string | null = null;
  let calib: Calibration | null | undefined; // undefined: not asked yet; null: this laser's camera is not calibrated
  let bed: { widthMm: number; heightMm: number } | null = null;
  let polls = 0;
  /** The file the technician clicked in the queue; until they click one, the file that is next for this laser. */
  let picked: string | null = null;
  let aligning: { jobId: string; view: AlignView } | null = null;
  let data: { queue: QueueEntry[]; station?: StationInfo; failed: boolean } = { queue: [], failed: false };
  let listedOnce = false; // the station list has been read at least once (until then, a missing station is not news)
  const qbar: FilterBar = filterBar(() => render(), `kerf.station.filter.${stationId}`);
  // the queue list is kept across the 2-second redraws so its scroll position stays put; it fills the window and scrolls inside
  const qscroll = h("div");
  const qfit = fillWindow(qscroll, 36, 200);
  // staff see the station's configuration above the pupils' part of the page; it is built once so typing in it survives the redraws
  const config = configRights(session.role).show ? stationConfigPanel(session, stationId, () => (opts.onOtherStation ? opts.onOtherStation() : onSignOut())) : null;
  // the files every laser has processed lately, under the queue; it refreshes itself and is moved into each redraw
  const processed = processedPanel(session);

  const say = (t: string, kind: "info" | "error" = "info") => { notice = t; noticeKind = kind; render(); };
  const guard = async (fn: () => Promise<unknown>) => {
    if (busy) return;
    busy = true; notice = ""; render(); // clear the old message first, so what `fn` says stays on screen
    try { await fn(); } catch (e) { notice = msg(e); noticeKind = "error"; if (e instanceof ServerError && e.status === 401) onSignOut(); }
    busy = false;
    await refresh();
  };

  async function refresh(): Promise<void> {
    try {
      const [q, stations] = await Promise.all([listQueue(session, stationId), listStations(session)]);
      data = { queue: q, station: stations.find((x) => x.id === stationId), failed: false };
      listedOnce = true;
    } catch (e) {
      if (e instanceof ServerError && e.status === 401) { onSignOut(); return; }
      data = { ...data, failed: true };
    }
    const st = data.station;
    if (seenCurrent && !st?.currentJobId) { // a cut just ended: say how it went
      try {
        const j = await getJob(session, seenCurrent);
        lastJob = { id: seenCurrent, ok: j.status === "done", text: j.status === "done" ? "Finished. Take your material out." : `${STATUS_TEXT[j.status] ?? j.status}${j.statusReason ? `: ${j.statusReason}` : ""}` };
      } catch { /* leave it */ }
    }
    seenCurrent = st?.currentJobId ?? null;
    if (st?.cameraAvailable && !aligning) { // a teacher may calibrate while this page is open
      if (!st.calibrated) calib = null;
      else if (!calib || polls++ % 15 === 0) {
        try { calib = await getCalibration(session, stationId); if (calib && !bed) bed = (await getMachine(session, stationId)).bed; } catch { /* try again later */ }
      }
    }
    if (st?.cameraAvailable) { const u = await cameraUrl(session, stationId); if (u) { if (cam) URL.revokeObjectURL(cam); cam = u; } }
    const next = focusEntry();
    for (const id of jobsToLoad([next?.jobId, st?.currentJobId], jobCache)) { try { jobCache.set(id, await getJob(session, id)); } catch { /* retry next poll */ } }
    // the material as it is now (a teacher may edit it while this page is open) and the version the selected file was sent with
    if (presetPolls++ % 15 === 0) { try { setPresets(await listPresets(session)); } catch { /* try again later */ } }
    const sent = next?.jobId ? jobCache.get(next.jobId)?.preset : undefined;
    if (sent && !sentPresets.has(sentKey(sent))) {
      const now = findPreset(sent.id);
      if (now?.version === sent.version) sentPresets.set(sentKey(sent), now);
      else { try { sentPresets.set(sentKey(sent), await getPreset(session, sent.id, sent.version)); } catch { /* retry next poll */ } }
    }
    render();
  }

  /** Can this file be looked at here? (Any waiting file; one meant for another laser can be taken over.) */
  const takeable = (e: QueueEntry): boolean => e.status === "approved" && !!e.jobId;
  /** Meant for, or being set up on, another laser: it has to be taken over before this laser can frame or cut it. */
  const foreign = (e: QueueEntry): boolean => (!!e.station && e.station !== stationId) || (!!e.framedOn && e.framedOn !== stationId);
  const headEntry = (): QueueEntry | undefined => data.queue.find((e) => e.next && e.status === "approved");
  /** The file on show: the one clicked, else the one that is next. */
  const focusEntry = (): QueueEntry | undefined => {
    const clicked = picked ? data.queue.find((e) => e.jobId === picked && takeable(e)) : undefined;
    if (picked && !clicked) picked = null; // it was cut, rejected or taken elsewhere
    return clicked ?? headEntry();
  };
  /** Taking a file ahead of the one that is next needs the queue to be skipped (the server allows it for a technician, teacher or admin). */
  const skip = (e: QueueEntry): { skipQueue?: boolean } => (e.jobId !== headEntry()?.jobId ? { skipQueue: true } : {});

  function render(): void {
    const st = data.station;
    const next = focusEntry();
    const running = st?.currentJobId ? data.queue.find((e) => e.jobId === st.currentJobId) : undefined;
    if (next?.jobId !== confirmedFor) { confirmed = false; confirmedFor = next?.jobId ?? ""; }
    if (aligning && (aligning.jobId !== next?.jobId || st?.currentJobId)) stopAlign(); // the job went away (or a cut started): leave the alignment
    if (aligning && root.contains(aligning.view.el)) return; // the picture and the outline are being worked on: do not rebuild them under the pupil's hand

    const head = h("header", { class: "st-head" },
      h("strong", {}, "Kerf"), h("span", {}, `Laser: ${stationId}`),
      h("span", { class: `st-dot ${st?.online ? "on" : "off"}` }, st?.online ? `Connected · ${st.state ?? "…"}` : "Cutter not connected"),
      h("span", { class: "spacer" }),
      ...(st?.cameraAvailable ? [button(st.calibrated ? "Recalibrate camera" : "Calibrate camera", () => void calibrate(), st.calibrated ? "" : "on")] : []),
      ...(st?.online && session.role !== "station" && !st.currentJobId ? [button("Disconnect Cutter", () => { if (confirm(`Disconnect the Cutter from ${stationId}? It stays disconnected until someone starts it again on its PC.`)) void guard(() => disconnectStation(session, stationId)); })] : []),
      ...(opts.onOtherStation ? [button("Other stations", () => opts.onOtherStation!())] : []),
      ...(session.role === "admin" || session.role === "teacher" ? [h("a", { class: "btnlink", href: "/editor/" }, "Editor")] : []),
      button("Sign out", onSignOut));
    const menu = adminMenu(session);
    const was = qbar.capture();
    const pwas = processed.capture();
    const main = h("div", { class: "st-main" });
    const shownQueue = applyFilter(data.queue, qbar.get());
    qbar.update(data.queue, shownQueue.length, data.queue.length);
    const qsec = h("section", { class: "st-card st-queue" }, h("h2", {}, "Queue"));
    main.append(qsec);
    const qtop = qscroll.scrollTop;
    qscroll.replaceChildren(queueList(shownQueue, stationId, { selected: next?.jobId ?? null, onPick: (e) => { if (!busy && !st?.currentJobId && !aligning) { picked = e.jobId ?? null; confirmed = false; notice = ""; void refresh(); } }, canPick: takeable }, data.queue.length));
    qsec.append(qscroll);
    const panel = h("section", { class: "st-card st-job" });
    if (data.failed) panel.append(h("p", { class: "st-error", role: "alert" }, "Lost contact with the server. Trying again…"));
    if (st?.currentJobId) panel.append(...cuttingPanel(st, running));
    else panel.append(...readyPanel(next, st));
    if (notice) panel.append(h("p", { class: noticeKind === "error" ? "st-error" : "st-note", role: "alert" }, notice));
    main.append(panel);
    config?.update(st, !listedOnce || data.failed || !!st);
    root.replaceChildren(head, ...(menu ? [menu] : []), ...(config ? [config.el] : []), main, processed.el);
    processed.restore(pwas);
    qbar.attach(qsec, qsec.children[1] ?? null, was); // the filter sits under the heading and keeps its focus across refreshes
    qfit.fit();
    qscroll.scrollTop = qtop;
  }

  /** Calibrating changes what every pupil sees, so only a technician, teacher or admin (signed in with DINO) may do it. */
  async function calibrate(): Promise<void> {
    if (aligning) return;
    if (!["technician", "teacher", "admin"].includes(session.role)) { say("Only a technician, teacher or admin can calibrate the camera.", "error"); return; }
    const ok = await openDialog("Calibrate the camera", [], { intro: "You will cut test squares in a scrap of material and click their corners in the camera picture. Have a scrap piece ready.", ok: "Continue" });
    if (!ok) return;
    try {
      if (await openCalibration(session, session, stationId)) { calib = undefined; polls = 0; say("The camera calibration was updated."); await refresh(); }
    } catch (e) { say(msg(e), "error"); }
  }

  const queueSkip = (jobId: string): { skipQueue?: boolean } => (jobId !== headEntry()?.jobId ? { skipQueue: true } : {});

  function stopAlign(): void {
    aligning?.view.destroy();
    aligning = null;
  }

  async function startAlign(jobId: string): Promise<void> {
    const job = jobCache.get(jobId);
    if (!job) return;
    try {
      calib = await getCalibration(session, stationId);
      if (calib && !bed) bed = (await getMachine(session, stationId)).bed;
    } catch (e) { say(msg(e), "error"); return; }
    if (!calib || !bed) { say("This laser's camera has not been set up yet. Ask a teacher to calibrate it on the Admin site.", "error"); return; }
    notice = "";
    const view = createAlignView({
      session, stationId, objects: job.objects, calibration: calib, bed,
      onCancel: () => { stopAlign(); render(); },
      onConfirm: async (matrix) => {
        await placeJob(session, jobId, stationId, matrix, queueSkip(jobId));
        jobCache.delete(jobId); // it moved: look at the saved version
        stopAlign();
        notice = "Position saved. Press Frame: the laser traces the outline (laser off) so you can check it sits on your material."; noticeKind = "info";
        await refresh();
      },
    });
    aligning = { jobId, view };
    render();
  }

  function cuttingPanel(st: StationInfo, e: QueueEntry | undefined): Node[] {
    const p = st.progress;
    const pct = progressPct(p);
    const est = p?.estimatedS ?? e?.estimatedS ?? 0;
    const bar = h("div", { class: "st-bar" }, h("div", { class: "st-fill", style: `width:${pct}%` }));
    const paused = st.state === "Hold";
    const out: Node[] = [
      h("h2", {}, e ? `Cutting: ticket ${e.ticket}${e.pupilId ? ` · ${pupilLabel(e.pupilId, e.pupilName)}` : ""}` : "Cutting"),
      bar,
      h("p", {}, p ? `${pct}%${p.actualS !== undefined ? ` · ${formatClock(p.actualS)} of about ${formatClock(est)}` : ""}${remainingText(p, est) ? ` · ${remainingText(p, est)}` : ""}${paused ? " · PAUSED" : ""}` : `Starting…${paused ? " · PAUSED" : ""}`),
      h("div", { class: "st-actions" },
        button(paused ? "Resume" : "Pause", () => void guard(() => controlStation(session, stationId, paused ? "resume" : "pause"))),
        button("Stop", () => { if (confirm("Stop cutting now? The job cannot be restarted from where it stopped.")) void guard(() => controlStation(session, stationId, "stop")); }, "danger")),
    ];
    // the design beside the camera picture, so the pupil can see what the laser is cutting and check it against the bed
    const job = st.currentJobId ? jobCache.get(st.currentJobId) : undefined;
    const svg = job ? previewSvg(job.objects, 360) : "";
    const watch = h("div", { class: "st-watch" });
    if (svg) {
      const pv = h("div", { class: "st-preview st-design" }); pv.innerHTML = svg;
      watch.append(h("figure", {}, pv, h("figcaption", {}, "The design")));
    }
    if (cam) watch.append(h("figure", {}, h("img", { class: "st-cam", src: cam, alt: "Camera view of the laser bed" }), h("figcaption", {}, "The laser camera")));
    if (watch.childElementCount) out.push(watch);
    return out;
  }

  /** The technician found a problem with the file: it leaves the queue and the pupil sees the note. */
  async function rejectWithNote(e: QueueEntry): Promise<void> {
    const v = await openDialog(`Reject ticket ${e.ticket}`, [{ key: "note", label: "What is wrong with the file?", type: "text", value: "", hint: "The pupil sees this note. Say what to fix, e.g. \"Lines overlap: please merge them\"." }],
      { intro: "The file is taken out of the queue and the pupil is told why. They can fix it and send it again.", ok: "Reject the file" });
    const note = v ? String(v.note).trim() : "";
    if (!note) return;
    await guard(async () => { await rejectJob(session, e.jobId!, note); picked = null; confirmed = false; say(`Ticket ${e.ticket} was rejected and the pupil can see your note.`); });
  }

  /** Staff fix a file at the laser before cutting it: duplicate lines, open paths, the material. Each change keeps the file's
   *  place in the queue and means framing it again. */
  function fixRow(next: QueueEntry, job: JobSummary, material: string): Node {
    const id = next.jobId!;
    const changed = (text: string) => { jobCache.delete(id); confirmed = false; say(`${text} It keeps its place in the queue. Frame it again before cutting.`); };
    const dupes = async () => {
      const { report, objects } = dedupeJob(job.objects);
      const text = describeDuplicates(report).replace(" (marked in pink)", "");
      if (!report.fixes.length) { say(`Ticket ${next.ticket}: ${text}`); return; }
      if (!(await confirmDialog("Duplicate lines", [text], { intro: `Ticket ${next.ticket}: some lines are on top of each other, so the laser would cut them twice.`, ok: "Remove duplicates", cancel: "Leave them" }))) return;
      await guard(async () => { await changeJobDesign(session, id, objects); changed(`Removed ${report.shapes + report.lines} duplicate${report.shapes + report.lines === 1 ? "" : "s"} from ticket ${next.ticket}.`); });
    };
    const open = async () => {
      const o = openPathsOf(job.objects);
      await infoDialog("Open paths", [o.text, ...(o.cut ? ["On the Cut layer they cut a line, not a part, so nothing drops out. They cannot be closed here: reject the file with a note so the pupil can close them in the Editor, or cut it as it is if a line is what they want."] : [])]);
    };
    const material2 = async () => {
      const list = await listPresets(session);
      const current = next.presetId ?? job.preset.id;
      const v = await openDialog("Change the material", [{ key: "preset", label: "Material", type: "select", value: current, options: list.map((p) => ({ value: p.id, label: presetLabel(p) })) }],
        { ok: "Change", intro: `Ticket ${next.ticket} is set to ${material}. Its estimate is worked out again.` });
      if (!v || v.preset === current) return;
      await guard(async () => { await changeJobPreset(session, id, String(v.preset)); setPresets(list); changed(`Ticket ${next.ticket} is now ${presetLabel(list.find((p) => p.id === v.preset)!)}.`); });
    };
    return h("div", { class: "st-fix" }, h("span", { class: "hint" }, "Check this file:"),
      button("Check duplicates", () => void dupes()), button("Check open paths", () => void open()), button("Change material…", () => void material2()));
  }

  function readyPanel(next: QueueEntry | undefined, st: StationInfo | undefined): Node[] {
    const out: Node[] = [];
    if (lastJob) out.push(h("p", { class: lastJob.ok ? "st-ok" : "st-error", role: "status" }, `${lastJob.id}: ${lastJob.text}`, button("OK", () => { lastJob = null; render(); })));
    const step = stepState(next, st, stationId, confirmed);
    if (!next?.jobId) { out.push(h("h2", {}, "Nothing waiting"), h("p", {}, step.say), ...(data.queue.some(takeable) ? [h("p", { class: "hint" }, "Files meant for another laser are in the queue. Click one to look at it or take it over.")] : [])); return out; }
    const job = jobCache.get(next.jobId);
    const preset = findPreset(next.presetId ?? job?.preset.id);
    const material = preset ? `${presetLabel(preset)}` : next.presetId ?? "the chosen material";
    const size = job ? sizeOf(job.objects) : null;
    const jumping = next.jobId !== headEntry()?.jobId;
    const cutTime = cutTimeEstimate(next.estimatedS, job?.estimate?.durationS);
    // the cutting time is part of the title: it decides what gets cut in the time left in a lesson
    const titleTime = cutTime ? [" · ", h("span", { class: "st-title-time" }, `${cutTime} to cut`)] : [];
    const settings = job ? jobSettings(sentPresets.get(sentKey(job.preset)), findPreset(job.preset.id), stationId) : null;
    if (foreign(next)) {
      const from = next.station && next.station !== stationId ? next.station : next.framedOn;
      out.push(h("h2", {}, `Ticket ${next.ticket}${next.pupilId ? ` · ${pupilLabel(next.pupilId, next.pupilName)}` : ""}`, ...titleTime),
        h("p", { class: "st-note" }, `This file is for ${from}. If ${stationId} should cut it instead, take it over: it keeps its place in the queue and ${from} will no longer offer it.`),
        h("div", { class: "st-actions" },
          button(`Take over for ${stationId}`, () => void guard(async () => { await takeJob(session, next.jobId!, stationId); picked = next.jobId!; say(`${stationId} now has ticket ${next.ticket}.`); }), busy ? "disabled" : "on"),
          button("Reject with a note…", () => void rejectWithNote(next), "danger")));
      return out;
    }
    out.push(h("h2", {}, `${jumping ? "Selected" : "Next"}: ticket ${next.ticket}${next.pupilId ? ` · ${pupilLabel(next.pupilId, next.pupilName)}` : ""}`, ...titleTime));
    if (jumping) out.push(h("p", { class: "st-note" }, `This is not the next file in the queue${headEntry() ? ` (ticket ${headEntry()!.ticket} is)` : ""}. Cutting it now takes it ahead of the others.`, button("Back to the next file", () => { picked = null; confirmed = false; void refresh(); }, "link")));
    const info = h("div", { class: "st-info" });
    if (job) { const pv = h("div", { class: "st-preview" }); pv.innerHTML = previewSvg(job.objects); info.append(pv); }
    const facts = h("ul", { class: "st-facts" },
      h("li", {}, `Material: ${material}`),
      ...(size ? [h("li", {}, `Size: ${Math.round(size.w * 10) / 10} × ${Math.round(size.h * 10) / 10} mm`)] : []),
      ...(settings ? [h("li", { class: "st-settings" }, `Cut: ${settings.cut}`), h("li", { class: "st-settings" }, `Score: ${settings.score}`)] : []),
      ...(settings?.newer ? [h("li", { class: "st-warn" }, `${material} has been changed since this file was sent, and this file still uses the settings above. The new settings are Cut: ${settings.newer.cut}; Score: ${settings.newer.score}.`,
        ...(["technician", "teacher", "admin"].includes(session.role) && !busy ? [" ", button("Use the new settings", () => void guard(async () => { await changeJobPreset(session, next.jobId!, job!.preset.id); jobCache.delete(next.jobId!); confirmed = false; say(`Ticket ${next.ticket} now uses the new ${material} settings. It keeps its place in the queue. Frame it again before cutting.`); }), "link")] : [])
      )] : []),
      ...(job?.origin.mode === "current-position" ? [h("li", {}, `Placed at the laser head (${job.origin.anchor.replace("-", " ")}). Move the head to that spot on your material before you Frame.`)] : []),
      ...(job?.warnings ?? []).map((w) => h("li", { class: "st-warn" }, w)));
    info.append(facts);
    if (aligning?.jobId === next.jobId) { out.push(aligning.view.el); return out; }
    out.push(info);
    const staff = ["technician", "teacher", "admin"].includes(session.role);
    if (st?.cameraAvailable && calib && bed && job) out.push(h("div", { class: "st-actions" }, button("Line up on the camera picture", () => void startAlign(next.jobId!), busy ? "disabled" : "on")));
    else if (st?.cameraAvailable && calib === null) out.push(h("p", { class: "hint" }, "Camera alignment is not set up for this laser yet. A teacher can do it on the Admin site (Lasers). Until then, move the laser head to your material and press Frame."));
    if (staff && job && !busy) out.push(fixRow(next, job, material));
    out.push(h("p", { class: "st-say" }, step.say));
    // Material not test-gridded on this laser: only a note (cutting is never blocked). Staff can mark it tested after cutting a test grid.
    const pr = findPreset(next.presetId ?? job?.preset.id);
    const isTestGrid = !!job?.objects.some((o) => (o as { settings?: unknown }).settings);
    if (staff && pr && !isTestGrid && !(pr.testedOn ?? []).includes(stationId)) {
      out.push(h("div", { class: "st-note" },
        h("p", {}, `Note: ${material} has not been test-gridded on ${stationId}. You can still cut. When you have run a test grid here (Editor: Tools > Material test grid) and the settings look right, mark it tested.`),
        h("div", { class: "st-actions" },
          button(`Mark ${material} tested on ${stationId}`, () => { if (confirm(`Mark ${material} as test-gridded on ${stationId}?`)) void guard(async () => { await markTested(session, pr.id, stationId); setPresets(await listPresets(session)); say(`${material} is now marked as tested on ${stationId}.`); }); }, "link"))));
    }
    const check = h("input", { type: "checkbox" }) as HTMLInputElement;
    check.checked = confirmed;
    check.disabled = !step.framed || busy;
    check.addEventListener("change", () => { confirmed = check.checked; render(); });
    // in the order they are done: Frame, tick that the material is loaded, Start cutting
    out.push(h("div", { class: "st-actions" },
      button(step.framed ? "Frame again" : "Frame", () => void guard(async () => { await frameJob(session, next.jobId!, stationId, skip(next)); say("The laser is tracing the outline (laser off). Check it sits on your material."); }), step.canFrame && !busy ? "" : "disabled")));
    out.push(h("label", { class: "st-confirm" }, check, ` I have loaded ${material}`));
    out.push(h("div", { class: "st-actions" },
      button("Start cutting", () => void guard(async () => { await assignJob(session, next.jobId!, stationId, true, skip(next)); confirmed = false; lastJob = null; }), step.canStart && !busy ? "go" : "disabled"),
      ...(cutTime ? [h("span", { class: "st-time" }, `Takes ${cutTime}`)] : [])));
    out.push(h("div", { class: "st-actions" },
      button("Not ready: let the next person go", () => void guard(async () => { await deferJob(session, next.jobId!); picked = null; }), "link"),
      button("Reject with a note…", () => void rejectWithNote(next), "danger")));
    // buttons that look disabled must not act
    out.forEach((n) => (n as HTMLElement).querySelectorAll?.("button.disabled").forEach((b) => ((b as HTMLButtonElement).disabled = true)));
    return out;
  }

  const stop = poller(refresh);
  (root as HTMLElement & { _stop?: () => void })._stop = () => { stop(); processed.stop(); stopAlign(); if (cam) URL.revokeObjectURL(cam); };
  render();
}

/** Files that have left the queue (cut, failed, cancelled or rejected). */
const PROCESSED = "done,failed,cancelled";
/** The latest 30 only: the list is for "what just happened", and each file comes with its whole design. */
export const PROCESSED_SHOWN = 30;

/** "Processed files" on a Station page: the 30 files most recently processed on any laser, newest first, filtered by pupil
 * name, group and laser. Built once and refreshed every 10 seconds; the Station page moves `el` into each of its redraws. */
function processedPanel(session: Session): { el: HTMLElement; capture(): Focus; restore(was: Focus): void; stop(): void } {
  let jobs: JobSummary[] = [];
  let lasers: string[] = [];
  let failed = false;
  const bar = filterBar(() => show(), "kerf.station.processedFilter", { stations: true });
  const body = h("div", { class: "st-plist" });
  const el = h("section", { class: "st-card st-processed" }, h("h2", {}, "Processed files"), bar.el, body);
  function show(): void {
    const rows = applyFilter(jobs, bar.get());
    bar.update(jobs, rows.length, jobs.length, lasers);
    if (failed && !jobs.length) return void body.replaceChildren(h("p", { class: "hint" }, "Could not load the processed files. Trying again…"));
    if (!jobs.length) return void body.replaceChildren(h("p", { class: "hint" }, "Nothing has been processed yet."));
    const foot = h("p", { class: "hint" }, `The ${PROCESSED_SHOWN} files most recently processed on any laser. The filter looks through these.`);
    if (!rows.length) return void body.replaceChildren(h("p", { class: "hint" }, "No processed files match the filter."), foot);
    const head = h("tr", {}, ...["Sent", "Pupil", "Groups", "File", "Laser", "Result"].map((t) => h("th", {}, t)));
    body.replaceChildren(h("table", { class: "st-ptable" }, h("thead", {}, head), h("tbody", {}, ...rows.map((j) => h("tr", {},
      h("td", {}, shortDate(j.createdAt)),
      h("td", {}, pupilLabel(j.pupilId, j.pupilName)),
      h("td", {}, (j.pupilGroups ?? []).map((g) => g.code).join(", ")),
      h("td", { title: j.id }, j.name || (j.ticket ? `Ticket ${j.ticket}` : j.id)),
      h("td", {}, j.station ?? "–"),
      h("td", {}, h("span", { class: `tag ${j.status === "done" ? "ok" : "warn"}` }, STATUS_TEXT[j.status] ?? j.status), ...(j.statusReason ? [h("div", { class: "hint" }, j.statusReason)] : [])))))), foot);
  }
  const stop = poller(async () => {
    try {
      const [js, sts] = await Promise.all([listJobsByStatus(session, PROCESSED, undefined, PROCESSED_SHOWN), listStations(session)]);
      jobs = js; lasers = sts.map((x) => x.id); failed = false;
    } catch { failed = true; }
    show();
  }, 10000);
  show();
  return { el, capture: () => bar.capture(), restore: (was) => bar.attach(el, body, was), stop };
}

/** The Admin site's menu, on the Station pages too, for the staff who have one (a laser PC's station token has none). Each entry
 * opens that Admin page; "Station pages" is shown as the page you are on. */
export function adminMenu(session: Session): HTMLElement | null {
  const items = navFor(session.role, session.features ?? session.plan);
  if (!items.length) return null;
  return h("nav", { class: "st-nav", "aria-label": "Admin pages" },
    ...items.map((n) => h("a", { class: n.key === "stationpages" ? "btnlink on" : "btnlink", href: adminHref(n.key) }, n.title)));
}

/** A technician chooses which laser's Station page to open. */
export function openStationPicker(session: Session, onPick: (stationId: string) => void, onSignOut: () => void): void {
  const root = document.getElementById("station")!;
  root.hidden = false;
  const list = h("div", { class: "st-card" }, h("p", { class: "hint" }, "Loading the stations…"));
  const draw = async () => {
    try {
      const all = await listStations(session);
      const add = configRights(session.role).edit ? [h("p", {}, button("Add a station", () => void stationForm(session).then((saved) => { if (saved) void draw(); })))] : [];
      list.replaceChildren(h("h2", {}, "Choose a laser"), ...add, ...(all.length ? all.map((st) => h("p", {}, button(st.id, () => onPick(st.id), "on"), ` ${st.online ? `Connected · ${st.state ?? ""}` : "Cutter not connected"}`)) : [h("p", { class: "hint" }, "There are no stations yet.")]));
    } catch (e) { list.replaceChildren(h("p", { class: "st-error", role: "alert" }, msg(e))); }
  };
  void draw();
  const menu = adminMenu(session);
  root.replaceChildren(h("header", { class: "st-head" }, h("strong", {}, "Kerf"), h("span", {}, "Station pages"), h("span", { class: "spacer" }),
    button("Sign out", onSignOut)), ...(menu ? [menu] : []), h("div", { class: "st-main" }, list));
}

export function closeStation(): void {
  const root = document.getElementById("station") as (HTMLElement & { _stop?: () => void }) | null;
  if (!root) return;
  root._stop?.();
  root.hidden = true;
  root.replaceChildren();
}

function queueList(queue: QueueEntry[], stationId: string, pick?: { selected: string | null; onPick: (e: QueueEntry) => void; canPick: (e: QueueEntry) => boolean }, total = queue.length): Node {
  if (!queue.length) return h("p", { class: "hint" }, total ? "No files match the filter." : "The queue is empty.");
  const ul = h("ul", { class: "st-qlist" });
  for (const e of queue) {
    const label = e.status === "approved" ? (e.position === 1 ? "Next" : `${e.position}`) : e.status === "running" ? "Cutting" : "Starting";
    const where = e.station && e.station !== stationId ? ` (for ${e.station})` : e.framedOn && e.framedOn !== stationId ? ` (being set up on ${e.framedOn})` : "";
    const clickable = !!pick && pick.canPick(e);
    const li = h("li", { class: [e.next ? "next" : e.status !== "approved" ? "active" : "", clickable ? "pickable" : "", pick && e.jobId && e.jobId === pick.selected ? "picked" : ""].filter(Boolean).join(" ") },
      h("b", {}, `#${e.ticket}`), ` ${pupilLabel(e.pupilId, e.pupilName)} `, ...(e.pupilGroups?.length ? [h("span", { class: "hint" }, `${e.pupilGroups.map((g) => g.code).join(", ")} `)] : []), h("span", { class: "tag" }, label), where, e.extentMm ? ` · ${sizeText(e.extentMm)}` : "", e.estimatedS ? ` · ${describeDuration(e.estimatedS)}` : "");
    if (clickable) {
      li.tabIndex = 0; li.setAttribute("role", "button"); li.title = "Show this file";
      li.addEventListener("click", () => pick!.onPick(e));
      li.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); pick!.onPick(e); } });
    }
    ul.append(li);
  }
  return ul;
}

// ---------------------------------------------------------------- Teacher: approvals and queue

/** " · 120 x 85 mm": the design's size (not the bed), from the server, or worked out from the file's shapes for older files. */
function waitingSize(j: JobSummary): string {
  const ext = j.estimate?.extentMm ?? (() => { const s = sizeOf(j.objects); return s ? { widthMm: s.w, heightMm: s.h } : null; })();
  const t = sizeText(ext);
  return t ? ` · ${t}` : "";
}

/** The teacher's approvals and queue as a panel on a page (the admin site). Refreshes itself; returns a function that stops it. */
export function mountQueue(container: HTMLElement, session: Session): () => void {
  let waiting: JobSummary[] = [];
  let queue: QueueEntry[] = [];
  let stations: StationInfo[] = [];
  let materials: Preset[] = [];
  const bar = filterBar(() => draw(), "kerf.admin.queueFilter");
  const body = h("div");
  container.replaceChildren(bar.el, body); // the bar stays put (and keeps its focus) while the lists refresh
  // the lists fill the window below the search bar and scroll inside it, so the page itself does not scroll
  const { fit, stop: stopFit } = fillWindow(body, 24, 240);
  const act = async (fn: () => Promise<unknown>) => { try { await fn(); } catch (e) { await infoDialog("That didn't work", [msg(e)]); } await load(); };
  let busy = false;

  async function load(): Promise<void> {
    if (busy) return;
    busy = true;
    try {
      [waiting, queue, stations, materials] = await Promise.all([listJobsByStatus(session, "submitted"), listQueue(session), listStations(session), listPresets(session)]);
      draw();
    } finally { busy = false; }
  }

  const matName = (id?: string | null) => { const p = materials.find((m) => m.id === id); return p ? presetLabel(p) : id ?? ""; };
  const materialOptions = () => materials.map((m) => ({ value: m.id, label: presetLabel(m) }));
  /** Change a waiting file's material: the pupil does not have to send it again, and it keeps its place. */
  const changeMaterial = (id: string, current?: string | null) => void (async () => {
    const v = await openDialog("Change the material", [{ key: "preset", label: "Material", type: "select", value: current ?? materials[0]?.id ?? "", options: materialOptions() }],
      { ok: "Change", intro: "The file keeps its place. Its estimate is worked out again, and it must be framed again on the laser." });
    if (v && v.preset !== current) await act(() => changeJobPreset(session, id, String(v.preset)));
  })();

  /** Ticked files (job ids): waiting and queued files can be cancelled or given another material together. */
  let selected = new Set<string>();
  let working = "";
  const labelOf = new Map<string, string>();
  const bulk = (verb: string, fn: (id: string) => Promise<unknown>) => async () => {
    const ids = [...selected];
    working = `Working… 0 of ${ids.length}`; draw();
    const r = await runEach(ids, fn, (d, n) => { working = `Working… ${d} of ${n}`; draw(); });
    working = "";
    selected = new Set(r.failed.map((f) => f.id)); // keep the ones that did not work ticked, to try again
    await infoDialog(r.failed.length ? "Some files could not be changed" : "Done", bulkText(r, verb, (id) => labelOf.get(id) ?? id));
    await load();
  };
  const cancelSelected = () => {
    if (!selected.size || working) return;
    if (!confirm(`Cancel ${selected.size} file${selected.size === 1 ? "" : "s"}? The pupils see that they were cancelled.`)) return;
    void bulk("cancelled", (id) => cancelJob(session, id))();
  };
  const materialSelected = () => void (async () => {
    if (!selected.size || working) return;
    const v = await openDialog(`Change the material of ${selected.size} file${selected.size === 1 ? "" : "s"}`, [{ key: "preset", label: "Material", type: "select", value: materials[0]?.id ?? "", options: materialOptions() }],
      { ok: "Change", intro: "Each file keeps its place. Their estimates are worked out again, and each must be framed again on the laser. A file that does not fit the new material is left as it was and listed." });
    if (v) await bulk(`changed to ${matName(String(v.preset))}`, (id) => changeJobPreset(session, id, String(v.preset)))();
  })();

  /** The pupil's groups as chips (the label on hover); after three, "+N" lists the rest on hover. */
  const groupChips = (groups: { code: string; label?: string | null }[]): HTMLElement => {
    const tip = (g: { code: string; label?: string | null }) => (g.label ? `${g.code}: ${g.label}` : g.code);
    if (!groups.length) return h("span", { class: "qc-groups" }, h("span", { class: "qc-group none", title: "Not in any group" }, "No group"));
    const shown = groups.length > 4 ? groups.slice(0, 3) : groups;
    const rest = groups.slice(shown.length);
    return h("span", { class: "qc-groups", title: `Groups: ${groups.map(tip).join(", ")}` }, ...shown.map((g) => h("span", { class: "qc-group", title: tip(g) }, g.code)),
      ...(rest.length ? [h("span", { class: "qc-group more", title: rest.map(tip).join(", ") }, `+${rest.length}`)] : []));
  };

  /** One file on one row: tick box, the pupil's name large, then the details, then what can be done. */
  function card(o: { id: string | null; selectable: boolean; name: string; groups?: { code: string; label?: string | null }[]; details: string[]; status: string; statusClass: string; warn?: string; actions: Node[] }): HTMLElement {
    const row = h("div", { class: `qc-row${o.id && selected.has(o.id) ? " picked" : ""}` });
    const box = h("input", { type: "checkbox", "aria-label": `Select ${o.name}` }) as HTMLInputElement;
    if (o.selectable && o.id) {
      const id = o.id;
      box.checked = selected.has(id);
      box.addEventListener("change", () => { if (box.checked) selected.add(id); else selected.delete(id); draw(); });
    } else { box.disabled = true; box.title = "This file is on a laser"; }
    row.append(h("label", { class: "qc-tick" }, box),
      h("span", { class: "qc-name", title: o.name }, o.name),
      groupChips(o.groups ?? []),
      h("span", { class: "qc-details", title: o.details.filter(Boolean).join(" · ") }, o.details.filter(Boolean).join(" · ")),
      ...(o.warn ? [h("span", { class: "qc-warn", title: o.warn }, `⚠ ${o.warn}`)] : []),
      h("span", { class: `qc-status ${o.statusClass}` }, o.status),
      h("span", { class: "qc-actions" }, ...o.actions));
    return row;
  }

  function draw(): void {
    const f = bar.get();
    const showWaiting = applyFilter(waiting, f);
    const showQueue = applyFilter(queue, f);
    bar.update([...waiting, ...queue], showWaiting.length + showQueue.length, waiting.length + queue.length);
    const selectableIds = [...waiting.map((j) => j.id), ...queue.filter((e) => e.status === "approved" && e.jobId).map((e) => e.jobId!)];
    selected = prune(selected, selectableIds);
    labelOf.clear();
    for (const j of waiting) labelOf.set(j.id, `${pupilLabel(j.pupilId, j.pupilName)} (${j.name || j.id})`);
    for (const e of queue) if (e.jobId) labelOf.set(e.jobId, `${pupilLabel(e.pupilId, e.pupilName)} (ticket ${e.ticket})`);
    const shownIds = [...showWaiting.map((j) => j.id), ...showQueue.filter((e) => e.status === "approved" && e.jobId).map((e) => e.jobId!)];
    const allShown = shownIds.length > 0 && shownIds.every((id) => selected.has(id));

    const all = h("input", { type: "checkbox", "aria-label": "Select every file shown" }) as HTMLInputElement;
    all.checked = allShown;
    all.indeterminate = !allShown && shownIds.some((id) => selected.has(id));
    all.disabled = !shownIds.length || !!working;
    all.addEventListener("change", () => { selected = toggleAll(selected, shownIds); draw(); });
    const bulkBar = h("div", { class: `qc-bulk${selected.size ? " on" : ""}` },
      h("label", { class: "qc-tick" }, all, " Select all shown"),
      h("span", { class: "qc-count" }, working || (selected.size ? `${selected.size} selected` : "Tick files to cancel them or change their material together")),
      ...(selected.size && !working ? [button("Change material…", materialSelected), button("Cancel selected", cancelSelected, "danger"), button("Clear", () => { selected.clear(); draw(); })] : []));

    const approvals = h("div", { class: "qc-list" }, h("h3", {}, `Waiting for approval (${showWaiting.length === waiting.length ? waiting.length : `${showWaiting.length} of ${waiting.length}`})`));
    if (!waiting.length) approvals.append(h("p", { class: "hint" }, "Nothing to approve. (Classes set to skip approval send files straight to the queue.)"));
    else if (!showWaiting.length) approvals.append(h("p", { class: "hint" }, "No waiting files match the filter."));
    for (const j of showWaiting) {
      const sel = h("select", { title: "Pupils do not choose a laser: pick the one that should cut this file, or leave it on Any laser for the next free one" }, new Option("Any laser", ""), ...stations.map((s) => new Option(s.id, s.id)));
      approvals.append(card({
        id: j.id, selectable: !working, name: pupilLabel(j.pupilId, j.pupilName), groups: j.pupilGroups, statusClass: "wait", status: "Waiting",
        details: [j.name || j.id, matName(j.preset.id), waitingSize(j).replace(/^ · /, ""), j.estimate?.durationS ? describeDuration(j.estimate.durationS) : ""],
        warn: j.warnings?.length ? j.warnings.join(" ") : undefined,
        actions: [button("Approve", () => void act(() => approveJob(session, j.id, sel.value || undefined)), "go"), sel,
          button("Material…", () => changeMaterial(j.id, j.preset.id)),
          button("Reject…", () => void (async () => {
            const v = await openDialog("Reject this file", [{ key: "reason", label: "Reason (the pupil sees this)", type: "text", value: "" }], { ok: "Reject" });
            if (v && String(v.reason).trim()) await act(() => rejectJob(session, j.id, String(v.reason).trim()));
          })())],
      }));
    }
    const q = h("div", { class: "qc-list" }, h("h3", {}, `Queue (${showQueue.length === queue.length ? queue.length : `${showQueue.length} of ${queue.length}`})`));
    if (!queue.length) q.append(h("p", { class: "hint" }, "The queue is empty."));
    else if (!showQueue.length) q.append(h("p", { class: "hint" }, "No queued files match the filter."));
    for (const e of showQueue) {
      const queued = e.status === "approved" && !!e.jobId;
      const id = e.jobId;
      q.append(card({
        id, selectable: queued && !working, name: pupilLabel(e.pupilId, e.pupilName), groups: e.pupilGroups,
        status: e.status === "approved" ? (e.position === 1 ? "Next" : `Place ${e.position}`) : STATUS_TEXT[e.status] ?? e.status,
        statusClass: e.status === "approved" ? (e.position === 1 ? "next" : "queued") : "active",
        details: [`#${e.ticket}`, e.name ?? "", matName(e.presetId), e.extentMm ? sizeText(e.extentMm) : "", e.estimatedS ? describeDuration(e.estimatedS) : "", e.station ? `for ${e.station}` : ""],
        actions: queued && id ? [
          button("⤒", () => void act(() => moveInQueue(session, id, { to: "front" })), "icon"), button("↑", () => void act(() => moveInQueue(session, id, { to: "up" })), "icon"),
          button("↓", () => void act(() => moveInQueue(session, id, { to: "down" })), "icon"), button("⤓", () => void act(() => moveInQueue(session, id, { to: "back" })), "icon"),
          button("Material…", () => changeMaterial(id, e.presetId)),
          button("Cancel", () => { if (confirm(`Cancel ticket ${e.ticket}?`)) void act(() => cancelJob(session, id)); }, "danger")] : [],
      }));
    }
    body.replaceChildren(bulkBar, approvals, q);
    fit();
  }

  const stopPolling = poller(load, 3000);
  return () => { stopPolling(); stopFit(); };
}
