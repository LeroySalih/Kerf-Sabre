// Duplicate lines: the same line, arc or curve placed more than once (Ctrl+D or a paste left on top of the original, a
// repeat laid over a shape, a DXF that already had doubled lines). The laser would cut it twice: more scorching, a wider
// cut, extra time. `findDuplicates` says what is doubled (for the Check duplicates tool and the checks before export and
// sending) and how to fix it; the caller applies the fix in one undoable step.
//
// Rules (as the Server's DXF clean-up, brief section 7):
// - a shape that is an exact copy of an earlier one is removed (Cut is kept over Score, then the first in the file);
// - an open line, or the part of one, that lies on an earlier line or outline is cut away (a line that doubles back on
//   itself too);
// - an edge two different closed shapes share (parts drawn touching) is left alone: removing it would open a part, and
//   with kerf compensation each part's edge is cut on its own side anyway. It is only counted;
// - the Ignore layer is never looked at. Everything is compared in bed space (after each shape's placement).
import type { Point } from "./coords";
import type { DocObject } from "./doc";
import { flatten, transformPath, type Path, type Seg } from "./geometry";
import { explicit, primOf, startsOf, subSeg, type ArcPrim } from "./trim";

/** Two lines closer than this (mm) are the same line. */
export const DUP_TOL = 0.01;
/** Overlaps, and leftovers, shorter than this (mm) do not count (lines meeting end to end touch in a point). */
export const MIN_MM = 0.05;
const TAU = Math.PI * 2;

export interface DuplicateFix {
  id: number;
  /** null: remove the whole shape. Otherwise the open pieces (bed space) that replace it. */
  pieces: Path[] | null;
}
export interface DuplicateReport {
  fixes: DuplicateFix[];
  /** What would go, in bed space, to mark on the drawing. */
  marks: Path[];
  /** whole shapes that are copies */
  shapes: number;
  /** lines that are partly or wholly on top of another line */
  lines: number;
  /** edges shared by two touching closed shapes (left alone) */
  shared: number;
}

type Iv = [number, number];
interface Box { minX: number; minY: number; maxX: number; maxY: number }
interface Prim { s: Seg; start: Point; box: Box; len: number; arc?: ArcPrim }
interface Shape { id: number; closed: boolean; prims: Prim[]; box: Box; len: number }

const dist = (a: Point, b: Point) => Math.hypot(a.x - b.x, a.y - b.y);
const mod = (a: number, m: number) => ((a % m) + m) % m;

function boxOf(pts: Point[], pad = DUP_TOL): Box {
  const xs = pts.map((p) => p.x), ys = pts.map((p) => p.y);
  return { minX: Math.min(...xs) - pad, minY: Math.min(...ys) - pad, maxX: Math.max(...xs) + pad, maxY: Math.max(...ys) + pad };
}
const meets = (a: Box, b: Box) => a.minX <= b.maxX && b.minX <= a.maxX && a.minY <= b.maxY && b.minY <= a.maxY;

function prim(start: Point, s: Seg): Prim | null {
  if (s.t === "l") {
    const len = dist(start, s.to);
    return len < 1e-9 ? null : { s, start, len, box: boxOf([start, s.to]) };
  }
  if (s.t === "a") {
    const a = primOf(start, s)[0] as ArcPrim;
    const len = a.r * Math.abs(a.sweep);
    if (len < 1e-9) return null;
    const pts = flatten({ start, segs: [s], closed: false }, 0.05);
    return { s, start, len, arc: a, box: boxOf(pts) };
  }
  const pts = flatten({ start, segs: [s], closed: false }, 0.02);
  let len = 0;
  for (let i = 1; i < pts.length; i++) len += dist(pts[i - 1]!, pts[i]!);
  return len < 1e-9 ? null : { s, start, len, box: boxOf([start, s.c1, s.c2, s.to]) };
}

function shapeOf(o: DocObject): Shape {
  const path = explicit(transformPath(o.path, o.matrix));
  const starts = startsOf(path);
  const prims = path.segs.map((s, i) => prim(starts[i]!, s)).filter((p): p is Prim => p !== null);
  const box = prims.length ? prims.map((p) => p.box).reduce((a, b) => ({ minX: Math.min(a.minX, b.minX), minY: Math.min(a.minY, b.minY), maxX: Math.max(a.maxX, b.maxX), maxY: Math.max(a.maxY, b.maxY) })) : { minX: 0, minY: 0, maxX: 0, maxY: 0 };
  return { id: o.id, closed: path.closed, prims, box, len: prims.reduce((n, p) => n + p.len, 0) };
}

/** The ccw angular range of an arc: [from, from + length]. */
function ccwRange(a: ArcPrim): Iv {
  return a.sweep >= 0 ? [a.a0, a.a0 + a.sweep] : [a.a0 + a.sweep, a.a0];
}

/** The parts of `p` (as fractions along the way it runs) that `k` lies on. */
function cover(p: Prim, k: Prim): Iv[] {
  if (!meets(p.box, k.box)) return [];
  if (p.s.t === "l" && k.s.t === "l") {
    const a = p.start, b = p.s.to, d = { x: b.x - a.x, y: b.y - a.y }, L2 = d.x * d.x + d.y * d.y;
    const off = (q: Point) => Math.abs((q.x - a.x) * d.y - (q.y - a.y) * d.x) / Math.sqrt(L2);
    if (off(k.start) > DUP_TOL || off(k.s.to) > DUP_TOL) return [];
    const u = (q: Point) => ((q.x - a.x) * d.x + (q.y - a.y) * d.y) / L2;
    const u0 = Math.max(0, Math.min(u(k.start), u(k.s.to))), u1 = Math.min(1, Math.max(u(k.start), u(k.s.to)));
    return (u1 - u0) * p.len >= MIN_MM ? [[u0, u1]] : [];
  }
  if (p.arc && k.arc) {
    if (dist(p.arc.c, k.arc.c) > DUP_TOL || Math.abs(p.arc.r - k.arc.r) > DUP_TOL) return [];
    const [ps, pe] = ccwRange(p.arc), span = pe - ps;
    const [ks0, ke0] = ccwRange(k.arc);
    const ks = ps + mod(ks0 - ps, TAU), ke = ks + (ke0 - ks0); // k turned to start within one turn after p's start
    const out: Iv[] = [];
    for (const m of [0, -TAU]) { // k, and k one turn back (it may run over p's start)
      const lo = Math.max(ps, ks + m), hi = Math.min(pe, ke + m);
      if ((hi - lo) * p.arc.r >= MIN_MM) {
        const g0 = (lo - ps) / span, g1 = (hi - ps) / span; // fractions counter-clockwise
        out.push(p.arc.sweep >= 0 ? [g0, g1] : [1 - g1, 1 - g0]);
      }
    }
    return out;
  }
  if (p.s.t === "c" && k.s.t === "c") {
    const same = (q: Point, r: Point) => dist(q, r) <= DUP_TOL;
    const fwd = same(p.start, k.start) && same(p.s.c1, k.s.c1) && same(p.s.c2, k.s.c2) && same(p.s.to, k.s.to);
    const back = same(p.start, k.s.to) && same(p.s.c1, k.s.c2) && same(p.s.c2, k.s.c1) && same(p.s.to, k.start);
    return fwd || back ? [[0, 1]] : [];
  }
  return [];
}

/** [0, 1] minus the covered parts; leftovers shorter than MIN_MM go too. */
function remaining(covered: Iv[], len: number): Iv[] {
  const ivs = covered.slice().sort((a, b) => a[0] - b[0]);
  const out: Iv[] = [];
  let at = 0;
  for (const [a, b] of ivs) {
    if (a > at && (a - at) * len >= MIN_MM) out.push([at, a]);
    at = Math.max(at, b);
  }
  if (1 > at && (1 - at) * len >= MIN_MM) out.push([at, 1]);
  return out;
}

const piece = (p: Prim, iv: Iv): { from: Point; seg: Seg } => subSeg(p.start, p.s, iv[0], iv[1]);

/** Find what is doubled. Objects are looked at Cut first, then Score, each in the order they were drawn. */
export function findDuplicates(objects: DocObject[]): DuplicateReport {
  const rank = (o: DocObject) => (o.layer === "cut" ? 0 : 1);
  const order = objects.filter((o) => o.layer !== "ignore" && o.path.segs.length > 0).map((o, i) => ({ o, i }))
    // closed shapes before open lines on the same layer, so a line drawn over an outline is the one cut back
    .sort((a, b) => rank(a.o) - rank(b.o) || Number(!a.o.path.closed) - Number(!b.o.path.closed) || a.i - b.i).map((x) => x.o);
  const kept: Shape[] = []; // what will still be there, in bed space
  const report: DuplicateReport = { fixes: [], marks: [], shapes: 0, lines: 0, shared: 0 };

  for (const o of order) {
    const sh = shapeOf(o);
    if (!sh.prims.length) continue;
    const near = kept.filter((k) => meets(k.box, sh.box));

    if (sh.closed) {
      // an exact copy of one earlier closed shape: the same outline, every edge on it, the same length
      const twin = near.find((k) => k.closed && Math.abs(k.len - sh.len) <= DUP_TOL * Math.max(1, sh.prims.length)
        && sh.prims.every((p) => remaining(k.prims.flatMap((q) => cover(p, q)), p.len).length === 0));
      if (twin) {
        report.fixes.push({ id: o.id, pieces: null });
        report.marks.push(explicit(transformPath(o.path, o.matrix)));
        report.shapes++;
        continue;
      }
      for (const p of sh.prims) if (near.some((k) => k.prims.some((q) => cover(p, q).length > 0))) report.shared++;
      kept.push(sh);
      continue;
    }

    // an open line: cut away what lies on anything already kept, or on its own earlier part
    const pieces: Path[] = [];
    const gone: Path[] = [];
    const own: Prim[] = [];
    let chain: Path | null = null;
    let changed = false;
    for (const p of sh.prims) {
      const cov: Iv[] = [];
      for (const k of near) for (const q of k.prims) cov.push(...cover(p, q));
      for (const q of own) cov.push(...cover(p, q));
      const keep = remaining(cov, p.len);
      if (keep.length !== 1 || keep[0]![0] > 0 || keep[0]![1] < 1) changed = true;
      // the parts that go, for the marks
      let at = 0;
      for (const iv of [...keep, [1, 1] as Iv]) {
        if (iv[0] - at > 1e-9 && (iv[0] - at) * p.len >= 1e-6) { const g = piece(p, [at, iv[0]]); gone.push({ start: g.from, segs: [g.seg], closed: false }); }
        at = iv[1];
      }
      for (const iv of keep) {
        const { from, seg } = piece(p, iv);
        if (chain && iv[0] === 0 && dist(chain.segs.length ? chain.segs[chain.segs.length - 1]!.to : chain.start, from) < 1e-9) chain.segs.push(seg);
        else { chain = { start: from, segs: [seg], closed: false }; pieces.push(chain); }
        if (iv[1] < 1) chain = null;
      }
      if (!keep.length || keep[keep.length - 1]![1] < 1) chain = null;
      own.push(p);
    }
    if (!changed) { kept.push(sh); continue; }
    report.lines++;
    report.marks.push(...gone);
    report.fixes.push({ id: o.id, pieces: pieces.length ? pieces : null });
    if (pieces.length) kept.push(...pieces.map((pc, i) => shapeOf({ ...o, id: -1 - i, path: pc, matrix: [1, 0, 0, 1, 0, 0] })));
  }
  return report;
}

/** The tool's words: what is doubled, or that nothing is. */
export function describeDuplicates(r: DuplicateReport): string {
  const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`;
  const parts: string[] = [];
  if (r.shapes) parts.push(`${plural(r.shapes, "shape")} placed on top of ${r.shapes === 1 ? "an identical shape" : "identical shapes"}`);
  if (r.lines) parts.push(`${plural(r.lines, "line")} partly or wholly on top of another line`);
  const text = parts.length ? `Found ${parts.join(" and ")} (marked in pink): the laser would cut ${r.shapes + r.lines === 1 ? "it" : "them"} twice.` : "No duplicate lines.";
  const shared = r.shared ? ` ${plural(r.shared, "edge")} ${r.shared === 1 ? "is" : "are"} shared by touching shapes; ${r.shared === 1 ? "it is" : "they are"} left as ${r.shared === 1 ? "it is" : "they are"} so each part keeps its outline.` : "";
  return text + shared;
}
