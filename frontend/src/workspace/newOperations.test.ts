import type { ColumnProfile } from "@/api/types";
import { CATEGORIES, CHOICES, DEFAULT_FORM, buildOperation, categoryOf, columnRestriction, filterValues, formForIssue } from "./operationForms";

const col = (name: string, is_text = true): ColumnProfile => ({
  name,
  type: is_text ? "text" : "integer",
  is_text,
  missing: 0,
  missing_pct: 0,
  completeness: 100,
  unique: 1,
});

describe("Keep or remove rows", () => {
  it("needs at least one condition", () => {
    expect(buildOperation("filter_rows", DEFAULT_FORM).error).toMatch(/condition/);
  });

  it("builds every kind of condition with only the fields the server expects", () => {
    const f = {
      ...DEFAULT_FORM,
      filterAction: "keep" as const,
      filterMatch: "all" as const,
      filterRegion: "gb",
      filterRegionColumn: "country",
      filterRules: [
        { column: "status", check: "is_one_of" as const, values: ["Cancelled", " "], ignore_case: false },
        { column: "age", check: "out_of_range" as const, min: " 0 ", max: "" },
        { column: "phone", check: "invalid_phone" as const },
        { column: "email", check: "missing" as const },
      ],
    };
    expect(buildOperation("filter_rows", f).operation).toEqual({
      type: "filter_rows",
      action: "keep",
      match: "all",
      rules: [
        { column: "status", check: "is_one_of", values: ["Cancelled"], ignore_case: false },
        { column: "age", check: "out_of_range", min: "0", max: null },
        { column: "phone", check: "invalid_phone", region: "GB", region_column: "country" },
        { column: "email", check: "missing" },
      ],
    });
  });

  it("refuses a value condition without values", () => {
    const f = { ...DEFAULT_FORM, filterRules: [{ column: "email", check: "contains" as const, values: [] }] };
    expect(buildOperation("filter_rows", f).error).toMatch(/value/);
  });

  it("splits typed values on commas and new lines", () => {
    expect(filterValues("Cancelled, refunded\n test ,,Cancelled")).toEqual(["Cancelled", "refunded", "test"]);
  });
});

describe("Fill down", () => {
  it("needs columns", () => {
    expect(buildOperation("fill_down", DEFAULT_FORM).error).toMatch(/column/);
    expect(buildOperation("fill_down", { ...DEFAULT_FORM, fillColumns: ["region"] }).operation).toEqual({ type: "fill_down", columns: ["region"] });
  });
});

describe("Fix broken characters", () => {
  it("uses every text column by default", () => {
    expect(buildOperation("fix_text", DEFAULT_FORM).operation).toEqual({ type: "fix_text", columns: [], html_entities: true });
  });

  it("can be limited to some columns", () => {
    const f = { ...DEFAULT_FORM, fixAll: false, fixColumns: [] };
    expect(buildOperation("fix_text", f).error).toMatch(/column/);
    expect(buildOperation("fix_text", { ...f, fixColumns: ["name"], fixHtml: false }).operation).toEqual({ type: "fix_text", columns: ["name"], html_entities: false });
  });

  it("only offers text columns and is pre-filled from a detected issue", () => {
    expect(columnRestriction("fix_text", DEFAULT_FORM, col("age", false))).toBe("Not text");
    const f = formForIssue("fix_text", "name", "encoding:name", [col("name")], DEFAULT_FORM);
    expect(f.fixAll).toBe(false);
    expect(f.fixColumns).toEqual(["name"]);
  });
});

it("every choice belongs to exactly one category", () => {
  for (const c of CHOICES) expect(CATEGORIES.filter((cat) => cat.choices.includes(c.id))).toHaveLength(1);
  expect(categoryOf("filter_rows")).toBe("filter");
  expect(categoryOf("fill_down")).toBe("missing");
  expect(categoryOf("fix_text")).toBe("text");
});
