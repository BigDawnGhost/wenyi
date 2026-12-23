import { describe, expect, it, vi } from "vitest";

vi.mock("../../platform", () => ({ platform: () => ({}) }));

import { blockHeights, blocksInRange, DEFAULT_PARAGRAPH_HEIGHT, layoutItems, paragraphEstimate } from "./readerLayout";

describe("reader layout", () => {
  it("estimates paragraph height from measured blocks, without the gaps", () => {
    expect(paragraphEstimate(new Map(), 100, 10)).toBe(DEFAULT_PARAGRAPH_HEIGHT);
    // 32 cards of 100px with 31 gaps of 10px.
    expect(paragraphEstimate(new Map([[0, 32 * 100 + 31 * 10]]), 100, 10)).toBe(100);
  });

  it("uses measured heights where known and estimates the rest, including a short last block", () => {
    const heights = blockHeights([0, 32, 64], 70, new Map([[0, 32 * 100 + 31 * 10]]), 10);
    expect(heights[0]).toBe(3510);
    expect(heights[1]).toBe(3510);
    expect(heights[2]).toBe(6 * 100 + 5 * 10);
  });

  it("finds the blocks that intersect a range", () => {
    const heights = [100, 100, 100, 100];
    // Blocks span [0,100], [110,210], [220,320], [330,430].
    expect(blocksInRange(heights, 10, 0, 50)).toEqual([0]);
    expect(blocksInRange(heights, 10, 150, 230)).toEqual([1, 2]);
    expect(blocksInRange(heights, 10, 1000, 1200)).toEqual([]);
  });

  it("collapses unmounted runs into spacers whose height keeps the total length", () => {
    const heights = [100, 100, 100, 100, 100];
    const items = layoutItems(heights, 10, new Set([2]));
    expect(items).toEqual([
      { kind: "gap", from: 0, to: 1, height: 210 },
      { kind: "block", index: 2 },
      { kind: "gap", from: 3, to: 4, height: 210 },
    ]);
    const total = items.reduce((sum, item) => sum + (item.kind === "gap" ? item.height : heights[item.index]), 0) + (items.length - 1) * 10;
    expect(total).toBe(5 * 100 + 4 * 10);
    expect(layoutItems(heights, 10, new Set([0, 1, 2, 3, 4])).every((item) => item.kind === "block")).toBe(true);
  });
});
