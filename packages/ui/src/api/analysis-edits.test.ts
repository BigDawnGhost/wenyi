import { describe, expect, it } from "vitest";
import { fieldText, mergeAnalysisEdits } from "./analysis-edits";

describe("mergeAnalysisEdits", () => {
  it("applies only changed fields and keeps every other key as saved", () => {
    const latest = { tone: "calm", genre: "mystery", characters: [{ source: "A" }], custom: { x: 1 } };
    const merge = mergeAnalysisEdits(latest, { tone: "calm", genre: "mystery" }, { tone: "tense", genre: "mystery" });
    expect(merge.changed).toEqual(["tone"]);
    expect(merge.conflicts).toEqual([]);
    expect(merge.analysis).toEqual({ ...latest, tone: "tense" });
  });

  it("keeps a concurrent change to a field this edit left alone", () => {
    const merge = mergeAnalysisEdits({ tone: "calm", genre: "thriller" }, { tone: "calm", genre: "mystery" }, { tone: "tense", genre: "mystery" });
    expect(merge.conflicts).toEqual([]);
    expect(merge.analysis).toEqual({ tone: "tense", genre: "thriller" });
  });

  it("reports a field changed both here and elsewhere", () => {
    const merge = mergeAnalysisEdits({ tone: "grim" }, { tone: "calm" }, { tone: "tense" });
    expect(merge.conflicts).toEqual(["tone"]);
  });

  it("does not report identical concurrent edits", () => {
    expect(mergeAnalysisEdits({ tone: "tense" }, { tone: "calm" }, { tone: "tense" }).conflicts).toEqual([]);
  });

  it("reads missing and non-string values as text", () => {
    expect(fieldText(undefined)).toBe("");
    expect(fieldText(3)).toBe("3");
  });
});
