import { describe, expect, it } from "vitest";
import { Doc } from "../src/doc";
import { IDENTITY, circle, line, rectangle, translation, type Path } from "../src/geometry";
import { planTrim } from "../src/trim";

const p = (x: number, y: number) => ({ x, y });
const end = (path: Path) => path.segs[path.segs.length - 1]!.to;
const near = (a: { x: number; y: number }, x: number, y: number) => {
  expect(a.x).toBeCloseTo(x, 6);
  expect(a.y).toBeCloseTo(y, 6);
};

describe("planTrim: lines", () => {
  // Horizontal line y=0, x -10..10, crossed by a vertical line at x=0 (y -10..10)
  const cross = () => {
    const d = new Doc();
    const h = d.add(line(20, 0), translation(-10, 0)).id;
    const v = d.add(line(0, 20), translation(0, -10)).id;
    return { d, h, v };
  };

  it("removes the part of a line past the intersection, on the side clicked", () => {
    const { d, h } = cross();
    const plan = planTrim(d.state.objects, p(5, 0), 1)!;
    expect(plan.objectId).toBe(h);
    expect(plan.keep.length).toBe(1);
    near(plan.keep[0]!.start, -10, 0);
    near(end(plan.keep[0]!), 0, 0);
    near(plan.removed.start, 0, 0);
    near(end(plan.removed), 10, 0);
  });

  it("works on the other side too", () => {
    const { d } = cross();
    const plan = planTrim(d.state.objects, p(-5, 0), 1)!;
    near(plan.keep[0]!.start, 0, 0);
    near(end(plan.keep[0]!), 10, 0);
  });

  it("clicking between two intersections leaves two pieces", () => {
    const d = new Doc();
    d.add(line(30, 0), translation(0, 0));
    d.add(line(0, 10), translation(10, -5));
    d.add(line(0, 10), translation(20, -5));
    const plan = planTrim(d.state.objects, p(15, 0), 1)!;
    expect(plan.keep.length).toBe(2);
    near(end(plan.keep[0]!), 10, 0);
    near(plan.keep[1]!.start, 20, 0);
    near(end(plan.keep[1]!), 30, 0);
  });

  it("a line with no intersections is removed entirely", () => {
    const d = new Doc();
    d.add(line(20, 0), IDENTITY);
    const plan = planTrim(d.state.objects, p(10, 0), 1)!;
    expect(plan.keep).toEqual([]);
  });

  it("returns null when the click is nowhere near geometry", () => {
    const { d } = cross();
    expect(planTrim(d.state.objects, p(50, 50), 1)).toBeNull();
  });

  it("respects the object's placement matrix", () => {
    const d = new Doc();
    d.add(line(20, 0), translation(100, 100));
    d.add(line(0, 20), translation(110, 90));
    const plan = planTrim(d.state.objects, p(118, 100), 1)!;
    near(plan.keep[0]!.start, 100, 100);
    near(end(plan.keep[0]!), 110, 100);
  });
});

describe("planTrim: shapes", () => {
  it("a rectangle edge is trimmed between its corners when nothing crosses it", () => {
    const d = new Doc();
    d.add(rectangle(10, 10), IDENTITY); // closed, 4 corners
    const plan = planTrim(d.state.objects, p(5, 0), 1)!;
    expect(plan.keep.length).toBe(1);
    expect(plan.keep[0]!.segs.length).toBe(3); // the other three edges, now an open path
    near(plan.removed.start, 0, 0);
    near(end(plan.removed), 10, 0);
  });

  it("a crossing line trims a rectangle edge only up to the intersection", () => {
    const d = new Doc();
    d.add(rectangle(10, 10), IDENTITY);
    d.add(line(0, 20), translation(4, -5)); // crosses the bottom edge at (4,0) and top at (4,10)
    const plan = planTrim(d.state.objects, p(7, 0), 1)!;
    near(plan.removed.start, 4, 0);
    near(end(plan.removed), 10, 0);
  });

  it("trimming a circle between two line crossings keeps the rest as true arcs", () => {
    const d = new Doc();
    d.add(circle(10), translation(0, 0));
    d.add(line(30, 0), translation(-15, 5)); // y=5 crosses the circle twice
    const plan = planTrim(d.state.objects, p(0, 10), 1)!; // top of the circle, between the crossings
    expect(plan.keep.length).toBe(1);
    const kept = plan.keep[0]!;
    expect(kept.segs.every((s) => s.t === "a")).toBe(true);
    const x = Math.sqrt(100 - 25);
    // the circle runs counter-clockwise from (10,0): it meets the right crossing first, then the left
    near(kept.start, -x, 5);
    near(end(kept), x, 5);
    // the removed arc is the short top arc, right crossing -> left crossing
    near(plan.removed.start, x, 5);
    near(end(plan.removed), -x, 5);
  });

  it("refuses to wipe a closed loop that has no boundaries", () => {
    const d = new Doc();
    d.add(circle(10), IDENTITY);
    expect(planTrim(d.state.objects, p(0, 10), 1)).toBeNull();
  });

  it("trims a line against an arc", () => {
    const d = new Doc();
    d.add(line(40, 0), translation(-20, 0)); // y=0
    d.add(circle(10), IDENTITY); // crosses at x=-10 and x=10
    const plan = planTrim(d.state.objects, p(-15, 0), 1)!;
    expect(plan.objectId).toBe(1);
    near(plan.keep[0]!.start, -10, 0);
    near(end(plan.keep[0]!), 20, 0);
  });

  it("does not treat the shared vertex of adjacent segments as an intersection", () => {
    const d = new Doc();
    d.add(rectangle(10, 10), IDENTITY);
    const plan = planTrim(d.state.objects, p(2, 0), 1)!;
    near(plan.removed.start, 0, 0); // whole edge, corner to corner
    near(end(plan.removed), 10, 0);
  });
});

describe("planTrim: never hangs at the very end of a line", () => {
  // A pupil's page froze (four pupils, four PCs): pointing at or just past the free end of an open path put the click at
  // u = n, so no boundary lay after it, the far end became Infinity and extract() looped for ever (also on hover).
  it("pointing past the free end of a crossed line trims the end piece", () => {
    const d = new Doc();
    const h = d.add(line(20, 0), translation(-10, 0)).id;
    d.add(line(0, 20), translation(0, -10));
    const plan = planTrim(d.state.objects, p(11, 0), 2)!;
    expect(plan.objectId).toBe(h);
    near(plan.removed.start, 0, 0);
    near(end(plan.removed), 10, 0);
  });

  it("pointing just before the start of a line works too", () => {
    const d = new Doc();
    const h = d.add(line(20, 0), translation(-10, 0)).id;
    d.add(line(0, 20), translation(0, -10));
    const plan = planTrim(d.state.objects, p(-11, 0), 2)!;
    expect(plan.objectId).toBe(h);
    near(plan.removed.start, -10, 0);
    near(end(plan.removed), 0, 0);
  });

  it("the end of a lone line, and of a two-segment polyline, give an answer", () => {
    const d = new Doc();
    d.add(line(20, 0), IDENTITY);
    expect(planTrim(d.state.objects, p(21, 0), 2)?.keep).toEqual([]);
    const d2 = new Doc();
    d2.add({ start: p(0, 0), segs: [{ t: "l", to: p(10, 0) }, { t: "l", to: p(20, 0) }], closed: false }, IDENTITY);
    const plan = planTrim(d2.state.objects, p(20.5, 0), 2)!;
    near(end(plan.removed), 20, 0);
  });
});

describe("planTrim: many trims in a row always finish", () => {
  it("random lines, circles and boxes, trimmed again and again, pointing anywhere (ends included)", () => {
    let seed = 7;
    const rnd = () => ((seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648);
    for (let round = 0; round < 20; round++) {
      const d = new Doc();
      for (let i = 0; i < 6; i++) d.add(line(5 + rnd() * 60, (rnd() - 0.5) * 60), translation(rnd() * 60, rnd() * 60));
      d.add(circle(5 + rnd() * 20), translation(30 + rnd() * 20, 30 + rnd() * 20));
      d.add(rectangle(10 + rnd() * 30, 10 + rnd() * 30), translation(rnd() * 40, rnd() * 40));
      for (let k = 0; k < 40; k++) {
        // half the clicks go to a free end of some path, where the freeze happened
        const objs = d.state.objects;
        const o = objs[Math.floor(rnd() * objs.length)];
        let at = p(rnd() * 100 - 10, rnd() * 100 - 10);
        if (o && rnd() < 0.5) {
          const m = o.matrix, q = rnd() < 0.5 ? o.path.start : o.path.segs[o.path.segs.length - 1]!.to;
          at = p(m[0] * q.x + m[2] * q.y + m[4] + (rnd() - 0.5), m[1] * q.x + m[3] * q.y + m[5] + (rnd() - 0.5));
        }
        const plan = planTrim(objs, at, 2);
        if (!plan) continue;
        for (const kp of [...plan.keep, plan.removed]) expect(kp.segs.length).toBeLessThan(1000);
        const old = d.get(plan.objectId)!;
        d.remove([old.id]);
        for (const kp of plan.keep) d.add(kp, IDENTITY, old.layer);
      }
    }
  });
});

describe("planTrim: a closed shape trimmed across its start point", () => {
  it("cuts the arc of a circle that runs through its start (r, 0)", () => {
    const d = new Doc();
    const c = d.add(circle(10), IDENTITY).id; // starts at (10, 0)
    d.add(line(0, 20), translation(8, -10)); // crosses the circle at (8, ±6)
    const plan = planTrim(d.state.objects, p(10, 0), 1)!;
    expect(plan.objectId).toBe(c);
    near(plan.removed.start, 8, -6);
    near(end(plan.removed), 8, 6);
    expect(plan.keep).toHaveLength(1);
  });
});
