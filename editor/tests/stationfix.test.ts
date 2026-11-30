import { describe, expect, it } from "vitest";
import { Doc } from "../src/doc";
import { IDENTITY, circle, line, rectangle, translation } from "../src/geometry";
import { toJobObject, type JobObject } from "../src/job";
import { dedupeJob, openPathsOf } from "../src/stationfix";

const jobOf = (d: Doc): JobObject[] => d.state.objects.map((o) => toJobObject(o)!);

describe("dedupeJob (Station page)", () => {
  it("takes out a doubled shape and keeps every other shape exactly as it came", () => {
    const d = new Doc();
    d.add(rectangle(20, 10), translation(5, 5));
    d.add(circle(4), translation(40, 10));
    d.add(rectangle(20, 10), translation(5, 5)); // the copy
    const objs = jobOf(d);
    objs[0]!.tabs = [{ atLengthMm: 3, widthMm: 1 }];
    const { report, objects } = dedupeJob(objs);
    expect(report.shapes).toBe(1);
    expect(objects).toEqual([objs[0], objs[1]]); // untouched, tabs and ids included
  });

  it("cuts a partly doubled line back and gives the piece a new id", () => {
    const d = new Doc();
    d.add(line(20, 0), IDENTITY);
    d.add(line(20, 0), translation(10, 0), "score");
    d.add(line(20, 0), translation(10, 0)); // Cut, 10..30, on top of 0..20 and of the Score line
    const objs = jobOf(d);
    const { report, objects } = dedupeJob(objs);
    expect(report.lines).toBe(2);
    const ids = objects.map((o) => o.id);
    expect(new Set(ids).size).toBe(ids.length);
    const cut = objects.filter((o) => o.layer === "cut");
    expect(cut.map((o) => [o.start[0], o.segments.at(-1)!.to[0]])).toEqual([[0, 20], [20, 30]]);
    expect(objects.filter((o) => o.layer === "score")).toHaveLength(0); // its whole length was on Cut lines
  });

  it("a file with nothing doubled comes back unchanged", () => {
    const d = new Doc();
    d.add(rectangle(10, 10), IDENTITY);
    const objs = jobOf(d);
    const r = dedupeJob(objs);
    expect(r.report.fixes).toEqual([]);
    expect(r.objects).toEqual(objs);
  });
});

describe("openPathsOf (Station page)", () => {
  it("counts open Cut paths and says what they do, without the Editor's marker words", () => {
    const d = new Doc();
    d.add(line(10, 0), IDENTITY);
    d.add(line(10, 0), translation(0, 5), "score");
    d.add(rectangle(5, 5), translation(20, 0));
    const o = openPathsOf(jobOf(d));
    expect(o.cut).toBe(1);
    expect(o.text).toBe("1 open path on the Cut layer: they would cut a line, not a part; 1 open line on the Score layer: these are fine.");
  });
});
