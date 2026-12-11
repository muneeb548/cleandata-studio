import type { ColumnProfile } from "@/api/types";
import { CATEGORIES, CHOICES, DEFAULT_FORM, buildOperation, categoryOf, columnRestriction } from "./operationForms";

const col = (name: string, is_text = true): ColumnProfile => ({
  name,
  type: is_text ? "text" : "integer",
  is_text,
  missing: 0,
  missing_pct: 0,
  completeness: 100,
  unique: 1,
});

describe("Split full names", () => {
  it("needs a column", () => {
    expect(buildOperation("split_name", DEFAULT_FORM).error).toMatch(/full names/);
  });

  it("builds all five parts by default", () => {
    expect(buildOperation("split_name", { ...DEFAULT_FORM, snColumn: "name" }).operation).toEqual({
      type: "split_name",
      column: "name",
      title_column: "Title",
      first_column: "First name",
      middle_column: "Middle name",
      last_column: "Last name",
      suffix_column: "Suffix",
      keep_original: true,
    });
  });

  it("sends null for the parts that are switched off and trims names", () => {
    const f = { ...DEFAULT_FORM, snColumn: "name", snUseTitle: false, snUseMiddle: false, snUseSuffix: false, snFirst: " first ", snKeep: false };
    expect(buildOperation("split_name", f).operation).toEqual({
      type: "split_name",
      column: "name",
      title_column: null,
      first_column: "first",
      middle_column: null,
      last_column: "Last name",
      suffix_column: null,
      keep_original: false,
    });
  });

  it("rejects empty or repeated column names", () => {
    expect(buildOperation("split_name", { ...DEFAULT_FORM, snColumn: "name", snLast: " " }).error).toMatch(/name/);
    expect(buildOperation("split_name", { ...DEFAULT_FORM, snColumn: "name", snLast: "First name" }).error).toMatch(/different/);
    // A switched-off part may keep any name.
    expect(buildOperation("split_name", { ...DEFAULT_FORM, snColumn: "name", snUseTitle: false, snTitle: "" }).operation).toBeDefined();
  });

  it("works only on text columns and sits with split and merge", () => {
    expect(columnRestriction("split_name", DEFAULT_FORM, col("age", false))).toBe("Not text");
    expect(columnRestriction("split_name", DEFAULT_FORM, col("name"))).toBeNull();
    expect(categoryOf("split_name")).toBe("split");
    expect(CHOICES.some((c) => c.id === "split_name")).toBe(true);
    expect(CATEGORIES.flatMap((c) => c.choices).filter((c) => c === "split_name")).toHaveLength(1);
  });
});
