import { describe, expect, it } from "vitest";
import { Doc } from "../src/doc";
import { IDENTITY, circle, line, rectangle, translation, type Matrix, type Path } from "../src/geometry";
import { describeDuplicates, findDuplicates } from "../src/dedupe";

const p = (x: number, y: number) => ({ x, y });
const rot = (deg: number, dx = 0, dy = 0): Matrix => { const a = (deg * Math.PI) / 180; return [Math.cos(a), Math.sin(a), -Math.sin(a), Math.cos(a), dx, dy]; };
const end = (path: Path) => path.segs[path.segs.length - 1]!.to;
const near = (a: { x: number; y: number }, x: number, y: number) => { expect(a.x).toBeCloseTo(x, 6); expect(a.y).toBeCloseTo(y, 6); };

describe("findDuplicates: whole shapes", () => {
  it("a rectangle duplicated in place (Ctrl+D left on top): the copy goes", () => {
    const d = new Doc();
    d.add(rectangle(20, 10), translation(5, 5));
    const copy = d.add(rectangle(20, 10), translation(5, 5)).id;
    const r = findDuplicates(d.state.objects);
    expect(r.fixes).toEqual([{ id: copy, pieces: null }]);
    expect(r.shapes).toBe(1);
    expect(r.marks).toHaveLength(1);
  });

  it("circles, rotated shapes, and the same outline drawn with a different placement", () => {
    const d = new Doc();
    d.add(circle(8), translation(30, 30));
    const c2 = d.add(circle(8), translation(30, 30)).id;
    d.add(rectangle(10, 6), rot(30, 50, 50));
    const r2 = d.add(rectangle(10, 6), rot(30, 50, 50)).id;
    d.add(rectangle(4, 4), translation(80, 80));
    const placed = d.add({ start: p(80, 80), segs: [{ t: "l", to: p(84, 80) }, { t: "l", to: p(84, 84) }, { t: "l", to: p(80, 84) }], closed: true }, IDENTITY).id;
    expect(findDuplicates(d.state.objects).fixes.map((f) => f.id).sort()).toEqual([c2, r2, placed].sort());
  });

  it("a copy moved by a little is not a duplicate; nor is a smaller shape inside", () => {
    const d = new Doc();
    d.add(rectangle(20, 10), translation(5, 5));
    d.add(rectangle(20, 10), translation(5.5, 5));
    d.add(rectangle(10, 5), translation(5, 5)); // shares two edges with the first, but is a different part
    const r = findDuplicates(d.state.objects);
    expect(r.fixes).toEqual([]);
    expect(r.shared).toBeGreaterThan(0);
  });

  it("Cut is kept over Score, whichever was drawn first; the Ignore layer is never looked at", () => {
    const d = new Doc();
    const score = d.add(rectangle(20, 10), IDENTITY, "score").id;
    d.add(rectangle(20, 10), IDENTITY, "cut");
    d.add(rectangle(20, 10), IDENTITY, "ignore");
    expect(findDuplicates(d.state.objects).fixes).toEqual([{ id: score, pieces: null }]);
  });

  it("touching parts keep their shared edges: a 3 x 3 grid of squares loses nothing", () => {
    const d = new Doc();
    for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) d.add(rectangle(10, 10), translation(i * 10, j * 10));
    const r = findDuplicates(d.state.objects);
    expect(r.fixes).toEqual([]);
    expect(r.shared).toBe(12);
    expect(describeDuplicates(r)).toContain("left as they are");
  });
});

describe("findDuplicates: lines", () => {
  it("the same line twice, and the same line drawn the other way: the later ones go", () => {
    const d = new Doc();
    d.add(line(20, 0), IDENTITY);
    const again = d.add(line(20, 0), IDENTITY).id;
    const back = d.add({ start: p(20, 0), segs: [{ t: "l", to: p(0, 0) }], closed: false }, IDENTITY).id;
    const r = findDuplicates(d.state.objects);
    expect(r.fixes).toEqual([{ id: again, pieces: null }, { id: back, pieces: null }]);
    expect(r.lines).toBe(2);
  });

  it("a line that partly overlaps another is cut back to the part that is its own", () => {
    const d = new Doc();
    d.add(line(20, 0), IDENTITY);
    const second = d.add(line(20, 0), translation(10, 0)).id; // 10..30 on top of 0..20
    const r = findDuplicates(d.state.objects);
    expect(r.fixes).toHaveLength(1);
    const f = r.fixes[0]!;
    expect(f.id).toBe(second);
    expect(f.pieces).toHaveLength(1);
    near(f.pieces![0]!.start, 20, 0);
    near(end(f.pieces![0]!), 30, 0);
    near(r.marks[0]!.start, 10, 0);
    near(end(r.marks[0]!), 20, 0);
  });

  it("a line in the middle of a longer one goes; the longer one is split if it came second", () => {
    const d = new Doc();
    d.add(line(10, 0), translation(10, 0)); // 10..20
    const long = d.add(line(40, 0), IDENTITY).id; // 0..40
    const f = findDuplicates(d.state.objects).fixes;
    expect(f).toHaveLength(1);
    expect(f[0]!.id).toBe(long);
    expect(f[0]!.pieces!.map((q) => [q.start.x, end(q).x])).toEqual([[0, 10], [20, 40]]);
  });

  it("a line drawn over a rectangle's edge goes, even if the line was drawn first", () => {
    const d = new Doc();
    const l = d.add(line(20, 0), IDENTITY).id;
    d.add(rectangle(20, 10), IDENTITY);
    expect(findDuplicates(d.state.objects).fixes).toEqual([{ id: l, pieces: null }]);
  });

  it("lines meeting end to end, or crossing, are not duplicates", () => {
    const d = new Doc();
    d.add(line(10, 0), IDENTITY);
    d.add(line(10, 0), translation(10, 0));
    d.add(line(0, 20), translation(5, -10));
    d.add(line(10, 0.02), translation(0, 1)); // close, but not on top
    expect(findDuplicates(d.state.objects).fixes).toEqual([]);
  });

  it("a line that doubles back over itself loses the part drawn twice", () => {
    const d = new Doc();
    const id = d.add({ start: p(0, 0), segs: [{ t: "l", to: p(10, 0) }, { t: "l", to: p(4, 0) }, { t: "l", to: p(4, 5) }], closed: false }, IDENTITY).id;
    const f = findDuplicates(d.state.objects).fixes;
    expect(f).toHaveLength(1);
    expect(f[0]!.id).toBe(id);
    expect(f[0]!.pieces!.map((q) => [q.start, ...q.segs.map((s) => s.to)].map((v) => [v.x, v.y]))).toEqual([[[0, 0], [10, 0]], [[4, 0], [4, 5]]]);
  });
});

describe("findDuplicates: arcs", () => {
  it("an arc lying on a circle goes, including one that runs over the circle's start point", () => {
    const d = new Doc();
    d.add(circle(10), IDENTITY); // starts at (10, 0)
    const a1 = d.add({ start: p(0, 10), segs: [{ t: "a", c: p(0, 0), to: p(-10, 0), ccw: true }], closed: false }, IDENTITY).id;
    const s = Math.sin(0.3), c = Math.cos(0.3);
    const a2 = d.add({ start: p(10 * c, -10 * s), segs: [{ t: "a", c: p(0, 0), to: p(10 * c, 10 * s), ccw: true }], closed: false }, IDENTITY).id;
    const a3 = d.add({ start: p(10 * c, 10 * s), segs: [{ t: "a", c: p(0, 0), to: p(10 * c, -10 * s), ccw: false }], closed: false }, IDENTITY).id;
    expect(findDuplicates(d.state.objects).fixes).toEqual([{ id: a1, pieces: null }, { id: a2, pieces: null }, { id: a3, pieces: null }]);
  });

  it("an arc half on a circle keeps the half that is not", () => {
    const d = new Doc();
    d.add({ start: p(10, 0), segs: [{ t: "a", c: p(0, 0), to: p(-10, 0), ccw: true }], closed: false }, IDENTITY); // top half
    const a = d.add({ start: p(0, 10), segs: [{ t: "a", c: p(0, 0), to: p(0, -10), ccw: true }], closed: false }, IDENTITY).id; // left half
    const f = findDuplicates(d.state.objects).fixes;
    expect(f).toHaveLength(1);
    expect(f[0]!.id).toBe(a);
    near(f[0]!.pieces![0]!.start, -10, 0);
    near(end(f[0]!.pieces![0]!), 0, -10);
  });

  it("a circle of another size or centre is left alone", () => {
    const d = new Doc();
    d.add(circle(10), IDENTITY);
    d.add(circle(10.05), IDENTITY);
    d.add(circle(10), translation(0.05, 0));
    expect(findDuplicates(d.state.objects).fixes).toEqual([]);
  });
});

describe("findDuplicates: curves and size", () => {
  it("the same curve twice (either way round) goes", () => {
    const d = new Doc();
    const seg = { t: "c" as const, c1: p(3, 8), c2: p(7, -8), to: p(10, 0) };
    d.add({ start: p(0, 0), segs: [seg], closed: false }, IDENTITY);
    const back = d.add({ start: p(10, 0), segs: [{ t: "c", c1: p(7, -8), c2: p(3, 8), to: p(0, 0) }], closed: false }, IDENTITY).id;
    expect(findDuplicates(d.state.objects).fixes).toEqual([{ id: back, pieces: null }]);
  });

  it("a big design (1500 shapes, one in ten doubled) is checked quickly", () => {
    const d = new Doc();
    let seed = 3;
    const rnd = () => ((seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648);
    let doubled = 0;
    for (let i = 0; i < 1500; i++) {
      const m = translation(rnd() * 400, rnd() * 400);
      const shape = i % 3 === 0 ? circle(1 + rnd() * 5) : i % 3 === 1 ? rectangle(1 + rnd() * 5, 1 + rnd() * 5) : line(rnd() * 8, rnd() * 8);
      d.add(shape, m);
      if (i % 10 === 0) { d.add(shape, m); doubled++; }
    }
    const t = performance.now();
    const r = findDuplicates(d.state.objects);
    expect(performance.now() - t).toBeLessThan(3000);
    expect(r.fixes.length).toBeGreaterThanOrEqual(doubled);
  });
});

describe("describeDuplicates", () => {
  it("says what it found", () => {
    expect(describeDuplicates({ fixes: [], marks: [], shapes: 0, lines: 0, shared: 0 })).toBe("No duplicate lines.");
    expect(describeDuplicates({ fixes: [], marks: [], shapes: 2, lines: 1, shared: 0 })).toBe("Found 2 shapes placed on top of identical shapes and 1 line partly or wholly on top of another line (marked in pink): the laser would cut them twice.");
  });
});
