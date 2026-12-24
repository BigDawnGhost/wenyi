/**
 * Geometry of the continuous chapter reader. The chapter is a column of window blocks separated
 * by the card gap; only blocks near the viewport are mounted, and each run of unmounted blocks
 * collapses into one spacer of the same height, so the scrollbar always spans the whole chapter.
 */
import { WINDOW_SIZE } from "../../hooks/useChapterWindows";

/** Rough card height before any block has been measured. */
export const DEFAULT_PARAGRAPH_HEIGHT = 150;

export const blockSize = (total: number, offset: number) => Math.max(0, Math.min(WINDOW_SIZE, total - offset));

/** Average height of one paragraph card, learned from the blocks measured so far. */
export function paragraphEstimate(measured: ReadonlyMap<number, number>, total: number, gap: number): number {
  let height = 0;
  let count = 0;
  for (const [offset, blockHeight] of measured) {
    const size = blockSize(total, offset);
    if (size === 0) continue;
    height += blockHeight - (size - 1) * gap;
    count += size;
  }
  return count > 0 ? Math.max(24, height / count) : DEFAULT_PARAGRAPH_HEIGHT;
}

/** Height of every block: its measured height when known, otherwise an estimate. */
export function blockHeights(
  offsets: readonly number[],
  total: number,
  measured: ReadonlyMap<number, number>,
  gap: number,
): number[] {
  const perParagraph = paragraphEstimate(measured, total, gap);
  return offsets.map((offset) => {
    const known = measured.get(offset);
    if (known !== undefined) return known;
    const size = blockSize(total, offset);
    return size * perParagraph + Math.max(0, size - 1) * gap;
  });
}

/** Indices of the blocks that intersect `[top, bottom]` (container coordinates). */
export function blocksInRange(heights: readonly number[], gap: number, top: number, bottom: number): number[] {
  const hits: number[] = [];
  let start = 0;
  for (let index = 0; index < heights.length; index += 1) {
    const end = start + heights[index];
    if (end >= top && start <= bottom) hits.push(index);
    if (start > bottom) break;
    start = end + gap;
  }
  return hits;
}

export type LayoutItem =
  | { kind: "block"; index: number }
  | { kind: "gap"; from: number; to: number; height: number };

/** Mounted blocks in chapter order, with one spacer per run of unmounted blocks between them. */
export function layoutItems(heights: readonly number[], gap: number, mounted: ReadonlySet<number>): LayoutItem[] {
  const items: LayoutItem[] = [];
  let run: { from: number; height: number } | null = null;
  const close = (to: number) => {
    if (run) items.push({ kind: "gap", from: run.from, to, height: run.height });
    run = null;
  };
  heights.forEach((height, index) => {
    if (mounted.has(index)) {
      close(index - 1);
      items.push({ kind: "block", index });
      return;
    }
    // Inside a spacer, the gaps between collapsed blocks become part of its height.
    if (run) run.height += gap + height;
    else run = { from: index, height };
  });
  close(heights.length - 1);
  return items;
}
