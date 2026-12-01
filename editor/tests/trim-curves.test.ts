import { describe, expect, it } from "vitest";
import { Doc } from "../src/doc";
import { circle, ellipse, rectangle, translation, transformPath, type Matrix, type Path } from "../src/geometry";
import { roundedRectangle } from "../src/fillet";
import { planTrim } from "../src/trim";
import { boundsOf } from "../src/geometry";

const p = (x: number, y: number) => ({ x, y });
const scale = (sx: number, sy: number, dx = 0, dy = 0): Matrix => [sx, 0, 0, sy, dx, dy];
const inside = (pt: { x: number; y: number }, b: { minX: number; minY: number; maxX: number; maxY: number }, pad = 1e-6) =>
  pt.x >= b.minX - pad && pt.x <= b.maxX + pad && pt.y >= b.minY - pad && pt.y <= b.maxY + pad;

// A 40 x 20 rectangle from (0,-10) to (40,10) laid across a round shape centred on the origin: they cross at x = 0..r
function scene(round: Path, m: Matrix = translation(0, 0)) {
  const d = new Doc();
  const r = d.add(round, m).id;
  const box = d.add(rectangle(40, 20), translation(0, -10)).id;
  return { d, r, box };
}

describe("Trim: a rectangle on top of circles and ovals", () => {
  const shapes: [string, Path, Matrix][] = [
    ["circle", circle(20), translation(0, 0)],
    ["oval (ellipse tool)", ellipse(25, 15), translation(0, 0)],
    ["circle stretched into an oval", circle(20), scale(1.25, 0.75)],
    ["rounded rectangle", roundedRectangle(40, 30, 6), translation(-20, -15)],
  ];
  for (const [name, round, m] of shapes) {
    it(`${name}: the part of the round shape inside the rectangle can be trimmed`, () => {
      const { d, r } = scene(round, m);
      const bb = boundsOf(transformPath(round, m));
      const plan = planTrim(d.state.objects, p(bb.maxX, 0), 1);
      expect(plan, name).not.toBeNull();
      expect(plan!.objectId).toBe(r);
      const rb = boundsOf(plan!.removed);
      for (const c of [p(rb.minX, rb.minY), p(rb.maxX, rb.maxY)]) expect(inside(c, { minX: 0, minY: -10, maxX: 40, maxY: 10 }, 0.05)).toBe(true);
    });
    it(`${name}: the part of the round shape outside the rectangle can be trimmed`, () => {
      const { d, r } = scene(round, m);
      const bb = boundsOf(transformPath(round, m));
      const plan = planTrim(d.state.objects, p(bb.minX, 0), 1);
      expect(plan, name).not.toBeNull();
      expect(plan!.objectId).toBe(r);
      expect(plan!.keep).toHaveLength(1);
    });
    it(`${name}: the rectangle's edge inside the round shape can be trimmed`, () => {
      const { d, box } = scene(round, m);
      const plan = planTrim(d.state.objects, p(0, 0), 1);
      expect(plan, name).not.toBeNull();
      expect(plan!.objectId).toBe(box);
    });
    it(`${name}: the rectangle's top edge inside the round shape can be trimmed`, () => {
      const { d, box } = scene(round, m);
      const plan = planTrim(d.state.objects, p(2, 10), 1);
      expect(plan, name).not.toBeNull();
      expect(plan!.objectId).toBe(box);
      const rb = boundsOf(plan!.removed);
      expect(rb.minX).toBeCloseTo(0, 6); // from the corner to where the edge meets the round shape
      expect(rb.maxX).toBeGreaterThan(5);
      expect(rb.maxX).toBeLessThan(40);
    });
  }
});

describe("Trim: many trims in a row on ovals, circles and boxes always finish", () => {
  it("random ovals, stretched circles and rectangles, trimmed again and again", () => {
    let seed = 11;
    const rnd = () => ((seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648);
    for (let round = 0; round < 12; round++) {
      const d = new Doc();
      for (let i = 0; i < 3; i++) d.add(ellipse(5 + rnd() * 20, 5 + rnd() * 20), translation(30 + rnd() * 30, 30 + rnd() * 30));
      d.add(circle(5 + rnd() * 15), scale(1 + rnd(), 0.5 + rnd(), 30 + rnd() * 30, 30 + rnd() * 30));
      for (let i = 0; i < 3; i++) d.add(rectangle(10 + rnd() * 40, 10 + rnd() * 40), translation(rnd() * 60, rnd() * 60));
      for (let k = 0; k < 30; k++) {
        const plan = planTrim(d.state.objects, p(rnd() * 90, rnd() * 90), 3);
        if (!plan) continue;
        for (const kp of [...plan.keep, plan.removed]) expect(kp.segs.length).toBeLessThan(1000);
        const old = d.get(plan.objectId)!;
        d.remove([old.id]);
        for (const kp of plan.keep) d.add(kp, [1, 0, 0, 1, 0, 0], old.layer);
      }
    }
  });
});
