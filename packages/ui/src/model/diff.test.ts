import { describe, expect, it } from "vitest";
import { diffText } from "./diff";

const join = (parts: ReturnType<typeof diffText>, kind: "same" | "removed" | "added") =>
  parts.filter((part) => part.kind !== (kind === "removed" ? "added" : "removed")).map((part) => part.text).join("");

describe("diffText", () => {
  it("returns nothing for two empty texts and one span for equal texts", () => {
    expect(diffText("", "")).toEqual([]);
    expect(diffText("同一句", "同一句")).toEqual([{ text: "同一句", kind: "same" }]);
  });

  it("compares CJK text character by character", () => {
    expect(diffText("他走了", "她走了")).toEqual([
      { text: "他", kind: "removed" },
      { text: "她", kind: "added" },
      { text: "走了", kind: "same" },
    ]);
  });

  it("compares other scripts word by word and keeps the original spacing", () => {
    const parts = diffText("the quick fox", "the slow fox");
    expect(parts).toContainEqual({ text: "quick", kind: "removed" });
    expect(parts).toContainEqual({ text: "slow", kind: "added" });
    // Removing the insertions restores the old text, removing the deletions the new one.
    expect(join(parts, "removed")).toBe("the quick fox");
    expect(join(parts, "added")).toBe("the slow fox");
  });

  it("falls back to whole before / after for very large pairs", () => {
    const before = "甲".repeat(600);
    const after = "乙".repeat(600);
    expect(diffText(before, after)).toEqual([
      { text: before, kind: "removed" },
      { text: after, kind: "added" },
    ]);
  });
});
