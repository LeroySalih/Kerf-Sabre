// Station mode: the small pure pieces (what can be pressed now, what to say, the outline preview).
import { flatten, transformPath } from "./geometry";
import type { JobObject } from "./job";
import { fromJobObjects } from "./job";
import { formatOperation, resolvePreset, type Operation, type Preset } from "./presets";
import { describeDuration, type Extent, type QueueEntry, type StationInfo } from "./server";

/**
 * A laser whose connection dropped during a cut carries on from its own copy of the file and reports when it is back (shared 0.2.58).
 * Stop on this page cannot reach it meanwhile, so say how to stop it.
 */
export const CUTTING_OFFLINE = "The connection to this laser dropped during the cut. The laser carries on by itself and reports when it is back. "
  + "To stop it now, use the stop button on the laser itself.";

/** The header's connection label. */
export const connectionLabel = (st: StationInfo | undefined): string =>
  st?.online ? `Connected · ${st.state ?? "…"}` : st?.currentJobId ? "Cutting offline" : "Cutter not connected";

export interface StepState {
  /** What the pupil should do next, in a sentence. */
  say: string;
  canFrame: boolean;
  canStart: boolean;
  framed: boolean;
}

/**
 * `entry` is the job that is next for this laser. Frame needs a connected, idle laser. Start also needs the outline
 * checked (framed on this laser) and the material confirmed.
 */
export function stepState(entry: QueueEntry | undefined, station: StationInfo | undefined, stationId: string, materialConfirmed: boolean): StepState {
  const none = { canFrame: false, canStart: false, framed: false };
  if (station && !station.online && station.currentJobId) return { ...none, say: CUTTING_OFFLINE };
  if (!station || !station.online) return { ...none, say: "The Cutter on this laser PC is not connected. Ask a teacher." };
  if (station.currentJobId) return { ...none, say: "Cutting in progress." };
  if (!entry) return { ...none, say: "Nothing is waiting for this laser." };
  const idle = station.state === "Idle" || !station.state;
  const framed = entry.framedOn === stationId;
  if (!idle) return { ...none, framed, say: `The laser is busy (${station.state}). Wait a moment.` };
  if (!framed) return { canFrame: true, canStart: false, framed, say: "Put your material on the bed, then press Frame to see where it will cut." };
  if (!materialConfirmed) return { canFrame: true, canStart: false, framed, say: "Check the outline sits on your material, then tick that the right material is loaded." };
  return { canFrame: true, canStart: true, framed, say: "Ready. Stand clear of the laser and press Start." };
}

/**
 * How far a cut has got, 0 to 99 while it runs. By time against the estimate when both are known: the laser's lines are sent far ahead of the
 * cutting (GRBL queues a short job in a second), so the line count says "nearly done" almost at once. Without an estimate it falls back to lines.
 */
export const progressPct = (p: StationInfo["progress"]): number => {
  if (!p) return 0;
  const est = p.estimatedS ?? 0;
  if (est > 0 && typeof p.actualS === "number") return Math.max(0, Math.min(99, Math.round((100 * p.actualS) / est)));
  return p.totalLines > 0 ? Math.min(100, Math.round((100 * p.line) / p.totalLines)) : 0;
};

/**
 * What to say about the time left in a cut: "about 2:45 left", or a note once it has run past its estimate. Empty when there is no estimate or
 * no time yet. `fallbackEstimateS` is the queue entry's estimate, for when the progress message has none.
 */
export function remainingText(p: StationInfo["progress"], fallbackEstimateS = 0): string {
  const est = p?.estimatedS || fallbackEstimateS;
  if (!p || !(est > 0) || typeof p.actualS !== "number") return "";
  const left = est - p.actualS;
  return left > 0 ? `about ${formatClock(left)} left` : "taking a little longer than estimated";
}

/**
 * The estimated cutting time to show before a cut starts: the queue entry's estimate, else the job's own. Empty when neither has one, so
 * the page never shows a made-up time.
 */
export function cutTimeEstimate(entryS: number | null | undefined, jobS?: number | null): string {
  const s = entryS && entryS > 0 ? entryS : jobS && jobS > 0 ? jobS : 0;
  return s ? `about ${describeDuration(s)}` : "";
}

export function formatClock(s: number): string {
  const m = Math.floor(s / 60), sec = Math.round(s % 60);
  return `${m}:${String(sec).padStart(2, "0")}`;
}

/** An SVG of the job's outlines (Cut red, Score blue), true shape, Y up. Numbers only, so it is safe to inject. */
export function previewSvg(objects: JobObject[], size = 220): string {
  const shapes = fromJobObjects(objects).filter((sh) => sh.layer !== "ignore").map((sh) => ({ pts: flatten(transformPath(sh.path, sh.matrix), 0.2), layer: sh.layer, closed: sh.path.closed }));
  const all = shapes.flatMap((s) => s.pts);
  if (!all.length) return "";
  const minX = Math.min(...all.map((p) => p.x)), maxX = Math.max(...all.map((p) => p.x));
  const minY = Math.min(...all.map((p) => p.y)), maxY = Math.max(...all.map((p) => p.y));
  const w = Math.max(maxX - minX, 1), h = Math.max(maxY - minY, 1), pad = Math.max(w, h) * 0.05;
  const r = (n: number) => Math.round(n * 100) / 100;
  const lines = shapes.map((s) => `<polyline fill="none" stroke="${s.layer === "cut" ? "#dc2626" : "#2563eb"}" stroke-width="1.5" vector-effect="non-scaling-stroke" points="${s.pts.map((p) => `${r(p.x - minX)},${r(maxY - p.y)}`).join(" ")}${s.closed ? ` ${r(s.pts[0]!.x - minX)},${r(maxY - s.pts[0]!.y)}` : ""}"/>`);
  const box = `<rect x="0" y="0" width="${r(w)}" height="${r(h)}" fill="none" stroke="#9ca3af" stroke-dasharray="4 3" stroke-width="1" vector-effect="non-scaling-stroke"/>`;
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="${r(-pad)} ${r(-pad)} ${r(w + 2 * pad)} ${r(h + 2 * pad)}" role="img" aria-label="Outline of the job, ${r(w)} by ${r(h)} millimetres">${box}${lines.join("")}</svg>`;
}

/** The jobs the Station page must load: the one on show and, while cutting, the one on the laser (its design is shown
 *  beside the camera picture). Each once, and not ones already loaded. */
export function jobsToLoad(ids: (string | null | undefined)[], loaded: { has(id: string): boolean }): string[] {
  return [...new Set(ids.filter((id): id is string => !!id && !loaded.has(id)))];
}

export const sizeOf = (objects: JobObject[]): { w: number; h: number } | null => {
  const pts = fromJobObjects(objects).filter((sh) => sh.layer !== "ignore").flatMap((sh) => flatten(transformPath(sh.path, sh.matrix), 0.2));
  if (!pts.length) return null;
  return { w: Math.max(...pts.map((p) => p.x)) - Math.min(...pts.map((p) => p.x)), h: Math.max(...pts.map((p) => p.y)) - Math.min(...pts.map((p) => p.y)) };
};

/** "120 x 85 mm" for a design's size, or "" when the server has not measured it. */
export function sizeText(e: Extent | null | undefined): string {
  if (!e || !(e.widthMm >= 0) || !(e.heightMm >= 0)) return "";
  const r = (n: number) => String(Math.round(n * 10) / 10);
  return `${r(e.widthMm)} \u00d7 ${r(e.heightMm)} mm`;
}

/** What the Station page shows of the material settings a file cuts with. */
export interface JobSettings {
  /** "100% power, 3 mm/s, 2 passes, air on" for this laser (its own settings applied). */
  cut: string;
  score: string;
  /** The material has been edited since the file was sent and now cuts or scores differently on this laser; the file still uses `cut`/`score`. */
  newer: { version: number; cut: string; score: string } | null;
}

const sameOp = (a: Operation, b: Operation) => a.powerPct === b.powerPct && a.speedMmPerS === b.speedMmPerS && a.passes === b.passes && a.airAssist === b.airAssist
  && ((a as { dashMm?: number }).dashMm ?? 0) === ((b as { dashMm?: number }).dashMm ?? 0);

/**
 * The settings a file really cuts with on `stationId`: those of the material version it was sent with (`sent`, which the server's
 * G-code uses), not the latest. `latest` is the material as it is now; when it differs on this laser, `newer` says so. Null while the
 * sent version is not known, so the page never shows settings it is not sure of.
 */
export function jobSettings(sent: Preset | undefined, latest: Preset | undefined, stationId: string): JobSettings | null {
  if (!sent) return null;
  const r = resolvePreset(sent, stationId);
  let newer: JobSettings["newer"] = null;
  if (latest && latest.id === sent.id && latest.version > sent.version) {
    const l = resolvePreset(latest, stationId);
    if (!sameOp(l.cut, r.cut) || !sameOp(l.score, r.score) || l.kerfMm !== r.kerfMm) newer = { version: latest.version, cut: formatOperation(l.cut), score: formatOperation(l.score) };
  }
  return { cut: formatOperation(r.cut), score: formatOperation(r.score), newer };
}
