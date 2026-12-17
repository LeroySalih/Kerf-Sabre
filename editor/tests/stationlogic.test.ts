import { describe, expect, it } from "vitest";
import { Doc } from "../src/doc";
import { circle, rectangle, translation } from "../src/geometry";
import { buildJob } from "../src/job";
import type { QueueEntry, StationInfo } from "../src/server";
import { PLACEHOLDER_PRESETS, type Preset } from "../src/presets";
import { CUTTING_OFFLINE, connectionLabel, cutTimeEstimate, formatClock, jobSettings, jobsToLoad, previewSvg, progressPct, remainingText, sizeOf, stepState } from "../src/stationlogic";

const entry = (over: Partial<QueueEntry> = {}): QueueEntry => ({ ticket: 4, jobId: "job-1", status: "approved", position: 1, own: false, next: true, ...over });
const station = (over: Partial<StationInfo> = {}): StationInfo => ({ id: "station-1", online: true, state: "Idle", ...over });

describe("a cut that carries on while the connection is down", () => {
  it("says the laser is cutting offline and how to stop it, and offers nothing to press", () => {
    const st = station({ online: false, state: null, currentJobId: "job-1" });
    expect(stepState(entry(), st, "station-1", true)).toMatchObject({ canFrame: false, canStart: false, say: CUTTING_OFFLINE });
    expect(CUTTING_OFFLINE).toContain("stop button on the laser");
    expect(connectionLabel(st)).toBe("Cutting offline");
  });
  it("a laser that is simply not connected still says so", () => {
    expect(stepState(entry(), station({ online: false }), "station-1", true).say).toContain("not connected");
    expect(connectionLabel(station({ online: false }))).toBe("Cutter not connected");
    expect(connectionLabel(station())).toBe("Connected · Idle");
  });
});

describe("stepState", () => {
  it("walks the pupil through frame, confirm, start", () => {
    expect(stepState(entry(), station(), "station-1", false)).toMatchObject({ canFrame: true, canStart: false, framed: false });
    const framed = entry({ framedOn: "station-1" });
    expect(stepState(framed, station(), "station-1", false)).toMatchObject({ canFrame: true, canStart: false, framed: true });
    expect(stepState(framed, station(), "station-1", true)).toMatchObject({ canFrame: true, canStart: true });
  });
  it("being framed on another laser does not count as framed here", () => {
    expect(stepState(entry({ framedOn: "station-2" }), station(), "station-1", true).canStart).toBe(false);
  });
  it("nothing can be pressed when the Cutter is offline, busy, or already cutting", () => {
    for (const st of [station({ online: false }), station({ state: "Run" }), station({ currentJobId: "job-9" }), undefined]) {
      const s = stepState(entry({ framedOn: "station-1" }), st, "station-1", true);
      expect(s.canStart, JSON.stringify(st)).toBe(false);
      expect(s.canFrame, JSON.stringify(st)).toBe(false);
    }
  });
  it("says so when the queue is empty", () => {
    expect(stepState(undefined, station(), "station-1", false).say).toMatch(/nothing/i);
  });
});

describe("progress", () => {
  it("percent and clock", () => {
    expect(progressPct({ jobId: "j", line: 25, totalLines: 100 })).toBe(25);
    expect(progressPct({ jobId: "j", line: 500, totalLines: 100 })).toBe(100);
    expect(progressPct(null)).toBe(0);
    // by time when the estimate is known: the lines are queued far ahead of the cutting
    expect(progressPct({ jobId: "j", line: 36, totalLines: 38, estimatedS: 300, actualS: 135 })).toBe(45); // lines say 95%, the laser is under half way
    expect(progressPct({ jobId: "j", line: 38, totalLines: 38, estimatedS: 300, actualS: 400 })).toBe(99); // never 100 until the job reports done
    expect(progressPct({ jobId: "j", line: 0, totalLines: 38, estimatedS: 300, actualS: 0 })).toBe(0);
    expect(progressPct({ jobId: "j", line: 19, totalLines: 38, estimatedS: 0, actualS: 10 })).toBe(50); // no estimate: lines
    expect(formatClock(75)).toBe("1:15");
    expect(formatClock(5)).toBe("0:05");
  });
});

describe("outline preview", () => {
  const job = () => {
    const d = new Doc();
    d.add(rectangle(60, 40), translation(10, 10), "cut");
    d.add(circle(5), translation(30, 30), "score");
    return buildJob({ objects: d.state.objects, pupilId: "P1", presetId: "x", origin: { mode: "absolute" }, submit: false }).objects;
  };
  it("draws every shape in its layer colour and reports the size", () => {
    const svg = previewSvg(job());
    expect(svg.startsWith("<svg")).toBe(true);
    expect(svg).toContain("#dc2626");
    expect(svg).toContain("#2563eb");
    expect((svg.match(/<polyline/g) ?? []).length).toBe(2);
    expect(svg).toContain("60 by 40 millimetres");
    const s = sizeOf(job())!;
    expect(s.w).toBeCloseTo(60);
    expect(s.h).toBeCloseTo(40);
  });
  it("is empty for no shapes and contains only numbers and fixed markup", () => {
    expect(previewSvg([])).toBe("");
    expect(previewSvg(job())).not.toMatch(/<script|onerror/i);
  });
});

import { sizeText } from "../src/stationlogic";
describe("sizeText", () => {
  it("shows the design's size in mm", () => {
    expect(sizeText({ widthMm: 120, heightMm: 85.04 })).toBe("120 × 85 mm");
    expect(sizeText({ widthMm: 99.96, heightMm: 12.3 })).toBe("100 × 12.3 mm");
  });
  it("is empty when the server has not measured it", () => {
    expect(sizeText(null)).toBe("");
    expect(sizeText(undefined)).toBe("");
    expect(sizeText({ widthMm: NaN, heightMm: 5 })).toBe("");
  });
});

describe("remainingText", () => {
  const p = (actualS: number, estimatedS = 300) => ({ jobId: "j", line: 1, totalLines: 2, estimatedS, actualS });
  it("says how long is left", () => {
    expect(remainingText(p(135))).toBe("about 2:45 left");
    expect(remainingText(p(0))).toBe("about 5:00 left");
    expect(remainingText(p(299))).toBe("about 0:01 left");
  });
  it("says so when the cut runs past its estimate", () => {
    expect(remainingText(p(300))).toMatch(/longer than estimated/);
    expect(remainingText(p(400))).toMatch(/longer than estimated/);
  });
  it("uses the queue's estimate when the progress has none, and is quiet when nothing is known", () => {
    expect(remainingText({ jobId: "j", line: 1, totalLines: 2, actualS: 60 }, 240)).toBe("about 3:00 left");
    expect(remainingText({ jobId: "j", line: 1, totalLines: 2, actualS: 60 })).toBe("");
    expect(remainingText({ jobId: "j", line: 1, totalLines: 2, estimatedS: 300 })).toBe("");
    expect(remainingText(null, 300)).toBe("");
  });
});

describe("cutTimeEstimate", () => {
  it("shows the queue entry's estimate before a cut", () => {
    expect(cutTimeEstimate(22 * 60)).toBe("about 22 min");
    expect(cutTimeEstimate(90 * 60, 5)).toBe("about 1 h 30 min");
  });
  it("falls back to the job's own estimate when the queue has none", () => {
    expect(cutTimeEstimate(null, 20)).toBe("about 20 s");
    expect(cutTimeEstimate(0, 600)).toBe("about 10 min");
  });
  it("shows nothing when there is no estimate", () => {
    expect(cutTimeEstimate(undefined, undefined)).toBe("");
    expect(cutTimeEstimate(null, 0)).toBe("");
  });
});

describe("jobsToLoad", () => {
  it("loads the job on the laser as well as the one on show, so its design can sit beside the camera", () => {
    expect(jobsToLoad(["job-2", "job-1"], new Set<string>())).toEqual(["job-2", "job-1"]);
  });
  it("loads each job once and skips ones already loaded or missing", () => {
    expect(jobsToLoad(["job-1", "job-1"], new Set<string>())).toEqual(["job-1"]);
    expect(jobsToLoad(["job-1", null, undefined, "job-3"], new Set(["job-1"]))).toEqual(["job-3"]);
  });
});

describe("jobSettings", () => {
  const ply = PLACEHOLDER_PRESETS.find((p) => p.id === "ply-3mm")!; // cut 100%, 3 mm/s, 2 passes; station-2 cuts at 2.5 mm/s
  const edited = (over: Partial<Preset>): Preset => ({ ...ply, version: ply.version + 1, ...over });

  it("shows the cut and score settings of the version the file was sent with, for this laser", () => {
    expect(jobSettings(ply, ply, "station-1")).toEqual({ cut: "100% power, 3 mm/s, 2 passes, air on", score: "20% power, 20 mm/s, 1 pass, air off", newer: null });
    expect(jobSettings(ply, ply, "station-2")!.cut).toBe("100% power, 2.5 mm/s, 2 passes, air on");
  });

  it("says when the material was edited after the file was sent, but keeps showing what the file cuts with", () => {
    const later = edited({ cut: { ...ply.cut, powerPct: 90 } });
    const s = jobSettings(ply, later, "station-1")!;
    expect(s.cut).toBe("100% power, 3 mm/s, 2 passes, air on");
    expect(s.newer).toEqual({ version: later.version, cut: "90% power, 3 mm/s, 2 passes, air on", score: "20% power, 20 mm/s, 1 pass, air off" });
  });

  it("does not flag a newer version that cuts the same on this laser (e.g. only marked tested, or another laser's override)", () => {
    expect(jobSettings(ply, edited({ testedOn: ["station-1", "station-3"] }), "station-1")!.newer).toBeNull();
    const other = edited({ laserOverrides: { ...ply.laserOverrides, "station-3": { cut: { powerPct: 80 } } } });
    expect(jobSettings(ply, other, "station-1")!.newer).toBeNull();
    expect(jobSettings(ply, other, "station-3")!.newer).not.toBeNull();
  });

  it("shows nothing until the sent version is known", () => {
    expect(jobSettings(undefined, ply, "station-1")).toBeNull();
  });
});
