import { describe, expect, it, vi } from "vitest";

// Only the pure helpers are exercised; the host is never reached.
vi.mock("../platform", () => ({ platform: () => ({}) }));

import type { ChapterWindow, ParagraphUpdate, ReaderSegment } from "../model/types";
import { applyParagraphUpdates, blockOffsetOf, blockOffsets } from "./useChapterWindows";

const segment = (index: number, target: string | null, revision = `r${index}`): ReaderSegment => ({
  index,
  source: `source ${index}`,
  target,
  target_before_polish: null,
  anchor: null,
  kind: "text",
  position: index,
  revision,
});
const window = (segments: ReaderSegment[]): ChapterWindow => ({
  index: 0,
  title: "",
  title_translated: null,
  total: segments.length,
  saved_count: segments.filter((entry) => entry.target !== null).length,
  offset: 0,
  position: null,
  segments,
});
const update = (index: number, target: string | null, previous: string): ParagraphUpdate => ({
  index,
  target,
  target_before_polish: null,
  revision: `${previous}+`,
  previous_revision: previous,
});

describe("block grid", () => {
  it("aligns positions to 32-paragraph blocks", () => {
    expect(blockOffsets(0)).toEqual([]);
    expect(blockOffsets(65)).toEqual([0, 32, 64]);
    expect(blockOffsetOf(31)).toBe(0);
    expect(blockOffsetOf(32)).toBe(32);
  });
});

describe("applyParagraphUpdates", () => {
  it("patches targets whose previous revision matches and counts saved empty translations", () => {
    const before = window([segment(0, null), segment(1, "old"), segment(2, null)]);
    const after = applyParagraphUpdates(before, new Map([[0, update(0, "", "r0")], [1, update(1, "new", "r1")]]));
    expect(after.segments.map((entry) => entry.target)).toEqual(["", "new", null]);
    expect(after.segments[0].revision).toBe("r0+");
    expect(after.saved_count).toBe(3 - 1);
    expect(after.segments[2]).toBe(before.segments[2]);
  });

  it("ignores a stale patch and keeps the same window object when nothing applies", () => {
    const before = window([segment(0, "kept", "newer")]);
    expect(applyParagraphUpdates(before, new Map([[0, update(0, "older", "r0")]]))).toBe(before);
    expect(applyParagraphUpdates(before, new Map())).toBe(before);
  });

  it("lowers the saved count when a target goes back to untranslated", () => {
    const after = applyParagraphUpdates(window([segment(0, "text")]), new Map([[0, update(0, null, "r0")]]));
    expect(after.saved_count).toBe(0);
  });
});
