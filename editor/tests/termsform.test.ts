import { describe, expect, it } from "vitest";
import { termsText } from "../src/termsform";

describe("plan line", () => {
  it("describes what the plan gives in a line", () => {
    expect(termsText({ features: { laser: false, activities: false }, limits: { groupsPerSchool: 20, pupilsPerGroup: 50, filesPerPupil: 20, laserGroups: null } }))
      .toBe("free tools only · 20 groups per school, 50 pupils per group, 20 files per pupil");
    expect(termsText({ features: { laser: true, activities: true }, limits: { groupsPerSchool: null } })).toBe("laser, activities · no limits");
  });
});
