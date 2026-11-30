// Fixing a waiting file at the laser (Station page, staff only): the same duplicate-line and open-path checks as the Editor,
// run on the file's job objects. Shapes that do not change go back exactly as they came (ids, tabs, settings); only the
// shapes that lose a doubled line are rebuilt. The server takes the result with `PUT /jobs/{id}/objects` (shared 0.2.48).
import type { DocObject } from "./doc";
import { findDuplicates, type DuplicateReport } from "./dedupe";
import { IDENTITY } from "./geometry";
import { fromJobObjects, toJobObject, type JobObject } from "./job";
import { describeOpen, openCutCount } from "./openpaths";

/** The job's shapes as Editor objects (id = position in the list). */
export function asDocObjects(objects: JobObject[]): DocObject[] {
  return fromJobObjects(objects).map((s, i): DocObject => ({ id: i, path: s.path, matrix: s.matrix, layer: s.layer, ...(s.settings ? { settings: s.settings } : {}) }));
}

/** What is doubled in the file, and the file's shapes with the duplicates taken out. */
export function dedupeJob(objects: JobObject[]): { report: DuplicateReport; objects: JobObject[] } {
  const docs = asDocObjects(objects);
  const report = findDuplicates(docs);
  const fixes = new Map(report.fixes.map((f) => [f.id, f]));
  const out: JobObject[] = [];
  let made = 0;
  objects.forEach((o, i) => {
    const f = fixes.get(i);
    if (!f) { out.push(o); return; }
    for (const pc of f.pieces ?? []) {
      const j = toJobObject({ id: 0, path: pc, matrix: IDENTITY, layer: o.layer, ...(docs[i]!.settings ? { settings: docs[i]!.settings } : {}) });
      if (j) out.push({ ...j, id: `${o.id}-d${++made}` });
    }
  });
  return { report, objects: out };
}

/** Open paths in the file: how many on the Cut layer (they cut a line, not a part) and the words to show. */
export function openPathsOf(objects: JobObject[]): { cut: number; text: string } {
  const docs = asDocObjects(objects);
  return { cut: openCutCount(docs), text: describeOpen(docs).replace(/ \((large red dots|small red rings)\)/g, "") };
}
