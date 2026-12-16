// The bed size the pupil designs on. A pupil does not know which laser will cut their file (a teacher picks that when
// approving it), so the Editor starts with the chosen material's sheet (no bigger than every laser can cut), follows the material when it
// changes, offers the real laser sizes that fit the sheet, and allows a custom size.
import type { BedSize } from "./bounds";

export const MIN_BED_MM = 50;
export const MAX_BED_MM = 2000;

const same = (a: BedSize, b: BedSize): boolean => Math.abs(a.widthMm - b.widthMm) < 0.01 && Math.abs(a.heightMm - b.heightMm) < 0.01;
const round = (n: number): number => Math.round(n * 100) / 100;
export const bedText = (b: BedSize): string => `${round(b.widthMm)} × ${round(b.heightMm)} mm`;

/** The largest rectangle that fits on every laser's bed. */
export function commonBed(beds: BedSize[]): BedSize {
  if (!beds.length) return { widthMm: 400, heightMm: 400 };
  return { widthMm: Math.min(...beds.map((b) => b.widthMm)), heightMm: Math.min(...beds.map((b) => b.heightMm)) };
}

export interface BedChoice { value: string; label: string; bed: BedSize }

const cap = (b: BedSize, sheet: BedSize | null | undefined): BedSize =>
  sheet ? { widthMm: Math.min(b.widthMm, sheet.widthMm), heightMm: Math.min(b.heightMm, sheet.heightMm) } : b;

/** The area a pupil designs on for a material: its sheet, cut down to what every laser can cut. */
export function sheetBed(sheet: BedSize | null | undefined, beds: BedSize[]): BedSize {
  const b = cap(commonBed(beds), sheet);
  const clamp = (n: number): number => Math.min(MAX_BED_MM, Math.max(MIN_BED_MM, n));
  return { widthMm: clamp(b.widthMm), heightMm: clamp(b.heightMm) };
}

/** Dropdown choices: the material's sheet (or, if the lasers are smaller, the size every laser can cut) first, then each
 *  other laser size that still fits on the sheet, smallest first. */
export function bedChoices(beds: BedSize[], sheet?: BedSize | null): BedChoice[] {
  const all = commonBed(beds);
  const common = sheetBed(sheet, beds);
  const label = !same(common, all) ? `Material sheet (${bedText(common)})` : beds.length > 1 ? `Fits every laser (${bedText(common)})` : bedText(common);
  const out: BedChoice[] = [{ value: "common", label, bed: common }];
  const others: BedSize[] = [];
  for (const raw of beds) {
    const b = cap(raw, sheet);
    if (!same(b, common) && !others.some((o) => same(o, b))) others.push(b);
  }
  others.sort((a, b) => a.widthMm * a.heightMm - b.widthMm * b.heightMm);
  others.forEach((b, i) => out.push({ value: `laser-${i}`, label: bedText(b), bed: b }));
  return out;
}

export function validateBed(widthMm: number, heightMm: number): string | null {
  if (![widthMm, heightMm].every((n) => Number.isFinite(n) && n >= MIN_BED_MM && n <= MAX_BED_MM)) return `The bed must be between ${MIN_BED_MM} and ${MAX_BED_MM} mm each way.`;
  return null;
}

/** True if the design's extent fits at least one laser's bed. */
export const fitsAnyLaser = <T>(items: T[], beds: BedSize[], outside: (items: T[], bed: BedSize) => number[]): boolean =>
  !beds.length || beds.some((b) => outside(items, b).length === 0);
