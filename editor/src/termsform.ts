/** One line describing what a school's plan gives it today (`features` and `limits` from the school account, via Kerf). The plan
 * itself is the school account's (dino-ums); Kerf keeps no terms of its own and nobody sets them here. */

export type Feature = "laser" | "activities";
export type LimitKey = "groupsPerSchool" | "pupilsPerGroup" | "filesPerPupil" | "laserGroups";

export const FEATURES: [Feature, string][] = [["laser", "Send files to the laser (queue, approval, Station pages, camera)"], ["activities", "Activities and teacher feedback"]];
export const LIMITS: [LimitKey, string][] = [["groupsPerSchool", "Groups per school"], ["pupilsPerGroup", "Pupils per group"], ["filesPerPupil", "Files per pupil"], ["laserGroups", "Groups that send to the laser"]];

/** "Laser, activities · 20 groups, 50 pupils per group, 20 files per pupil" for a table cell. */
export function termsText(t: { features: Record<string, boolean>; limits: Record<string, number | null> }): string {
  const feats = FEATURES.filter(([k]) => t.features[k]).map(([k]) => (k === "laser" ? "laser" : "activities"));
  const lims = LIMITS.filter(([k]) => t.limits[k] != null).map(([k, label]) => `${t.limits[k]} ${label.toLowerCase()}`);
  return `${feats.length ? feats.join(", ") : "free tools only"}${lims.length ? " · " + lims.join(", ") : " · no limits"}`;
}
