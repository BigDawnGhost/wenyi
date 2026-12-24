import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useI18n } from "../../i18n";
import { blockOffsetOf, blockOffsets, useChapterWindows, WINDOW_SIZE } from "../../hooks/useChapterWindows";
import { useActiveProjectId } from "../../hooks/useActiveProject";
import { issuesBySegment, type ChapterIssue } from "../../model/review";
import type { ReaderSegment } from "../../model/types";
import { ParagraphCard } from "../ParagraphCard/ParagraphCard";
import { blockHeights, blocksInRange, layoutItems } from "./readerLayout";
import { ReaderError } from "./ReaderError";
import "./ChapterReader.css";

export type ReaderFocus = { segment: number; nonce: number } | null;

export type ChapterReaderProps = {
  chapterIndex: number;
  /** Review findings of this chapter, matched to paragraphs by segment index. */
  issues: ChapterIssue[];
  /** When true only paragraphs that carry a review issue are rendered. */
  filterIssue: boolean;
  /** Jump target requested from a review location button. */
  focus?: ReaderFocus;
  sourceLang?: string;
  targetLang?: string;
  /** A run owns the project: targets refresh live and editing is refused. */
  busy: boolean;
  /** False before preparation: the reader shows parsed source only. */
  initialized: boolean;
};

/** Mount blocks this many viewport heights above and below the visible area. */
const OVERSCAN = 1;

type Anchor = { id: string; top: number };
type Pin = { index: number; offset: number };

const sameList = (a: readonly number[], b: readonly number[]) => a.length === b.length && a.every((value, index) => value === b[index]);

/**
 * Continuous chapter reader. The chapter is laid out as 32-paragraph window blocks: blocks near
 * the viewport are read and mounted, the rest collapse into spacers sized from measured (or
 * estimated) heights, so long chapters stay light and a deep link can open in the middle. The
 * open paragraph and a jump target keep their blocks mounted. The topmost visible paragraph is
 * used as a scroll anchor, so blocks loading above it never move the text being read.
 */
export function ChapterReader({ chapterIndex, issues, filterIssue, focus = null, sourceLang, targetLang, busy, initialized }: ChapterReaderProps) {
  const { t } = useI18n();
  const projectId = useActiveProjectId();
  const listRef = useRef<HTMLDivElement>(null);
  const scrollerRef = useRef<HTMLElement | null>(null);
  const measuredRef = useRef(new Map<number, number>());
  const anchorRef = useRef<Anchor | null>(null);
  const scrolledNonce = useRef<number | null>(null);
  const gapRead = useRef(false);
  const [gap, setGap] = useState(14);
  const [layoutVersion, setLayoutVersion] = useState(0);
  const [visible, setVisible] = useState<number[]>([0]);
  const [open, setOpen] = useState<Pin | null>(null);
  const [target, setTarget] = useState<(Pin & { nonce: number }) | null>(null);
  const [jumpError, setJumpError] = useState<unknown>(null);

  const bySegment = useMemo(() => issuesBySegment(issues), [issues]);
  const issueOffsets = useMemo(
    () => [...new Set(issues.flatMap((issue) => (issue.position === null ? [] : [blockOffsetOf(issue.position)])))],
    [issues],
  );

  // Blocks to read: the visible ones, the open paragraph's and the jump target's; in filter
  // mode only the blocks that hold a finding.
  const wanted = filterIssue
    ? issueOffsets
    : [...visible.map((index) => index * WINDOW_SIZE), ...(open ? [open.offset] : []), ...(target ? [target.offset] : [])];
  const windows = useChapterWindows(projectId, chapterIndex, { offsets: wanted, busy, live: initialized });
  const total = windows.head?.total ?? null;

  const offsets = useMemo(() => blockOffsets(total ?? 0), [total]);
  const heights = useMemo(
    () => blockHeights(offsets, total ?? 0, measuredRef.current, gap),
    // Measurements live in a ref; layoutVersion says when they changed.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [offsets, total, gap, layoutVersion],
  );
  const heightsRef = useRef(heights);
  heightsRef.current = heights;

  const recordAnchor = useCallback(() => {
    const scroller = scrollerRef.current;
    const list = listRef.current;
    if (!scroller || !list) return;
    // At the very top the natural flow is right: content added above (a notice) stays visible.
    if (scroller.scrollTop <= 0) {
      anchorRef.current = null;
      return;
    }
    const top = scroller.getBoundingClientRect().top;
    for (const child of Array.from(list.children) as HTMLElement[]) {
      const rect = child.getBoundingClientRect();
      if (rect.bottom <= top) continue;
      if (child.dataset.loaded) {
        for (const card of Array.from(child.children) as HTMLElement[]) {
          const cardRect = card.getBoundingClientRect();
          if (cardRect.bottom > top && card.dataset.anchor) {
            anchorRef.current = { id: card.dataset.anchor, top: cardRect.top - top };
            return;
          }
        }
      }
      if (child.dataset.anchor) anchorRef.current = { id: child.dataset.anchor, top: rect.top - top };
      return;
    }
  }, []);

  const updateVisible = useCallback(() => {
    const scroller = scrollerRef.current;
    const list = listRef.current;
    if (!scroller || !list) return;
    const listTop = list.getBoundingClientRect().top - scroller.getBoundingClientRect().top + scroller.scrollTop;
    const view = scroller.clientHeight;
    const top = scroller.scrollTop - listTop - view * OVERSCAN;
    const bottom = scroller.scrollTop - listTop + view * (1 + OVERSCAN);
    const hits = blocksInRange(heightsRef.current, gap, top, bottom);
    setVisible((prev) => (sameList(prev, hits) ? prev : hits));
  }, [gap]);

  // Find the scrolling reader column and start from the top of the chapter.
  useLayoutEffect(() => {
    scrollerRef.current = listRef.current?.closest<HTMLElement>(".rv-reader") ?? null;
    if (!focus && scrollerRef.current) scrollerRef.current.scrollTop = 0;
    // Mount-only: the reader is keyed by chapter.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const scroller = scrollerRef.current;
    if (!scroller) return;
    let frame = 0;
    const onScroll = () => {
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        recordAnchor();
        updateVisible();
      });
    };
    scroller.addEventListener("scroll", onScroll, { passive: true });
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(onScroll);
    observer?.observe(scroller);
    return () => {
      scroller.removeEventListener("scroll", onScroll);
      observer?.disconnect();
      if (frame) cancelAnimationFrame(frame);
    };
  }, [recordAnchor, updateVisible]);

  // Measure mounted blocks; their heights replace the estimate once they collapse to spacers.
  const blockObserver = useMemo(() => {
    if (typeof ResizeObserver === "undefined") return null;
    return new ResizeObserver((entries) => {
      let changed = false;
      for (const entry of entries) {
        const element = entry.target as HTMLElement;
        if (!element.isConnected || !element.dataset.loaded) continue;
        const offset = Number(element.dataset.offset);
        const height = element.getBoundingClientRect().height;
        if (Math.abs((measuredRef.current.get(offset) ?? -1) - height) >= 0.5) {
          measuredRef.current.set(offset, height);
          changed = true;
        }
      }
      if (changed) setLayoutVersion((version) => version + 1);
    });
  }, []);
  useEffect(() => () => blockObserver?.disconnect(), [blockObserver]);
  const observeBlock = useCallback(
    (element: HTMLDivElement | null) => {
      if (element && blockObserver) blockObserver.observe(element);
    },
    [blockObserver],
  );

  // Keep the anchored paragraph where it was after every layout change, then re-check which
  // blocks are in view (the change may have exposed new ones).
  useLayoutEffect(() => {
    const scroller = scrollerRef.current;
    const anchor = anchorRef.current;
    const list = listRef.current;
    if (list && !gapRead.current && list.classList.contains("rv-cards")) {
      // The block gap is the card gap token; spacer heights must use the same value.
      gapRead.current = true;
      const rowGap = Number.parseFloat(getComputedStyle(list).rowGap);
      if (Number.isFinite(rowGap) && rowGap !== gap) setGap(rowGap);
    }
    if (scroller && anchor && list) {
      const element = list.querySelector<HTMLElement>(`[data-anchor="${anchor.id}"]`);
      if (element) {
        const delta = element.getBoundingClientRect().top - scroller.getBoundingClientRect().top - anchor.top;
        if (Math.abs(delta) >= 1) scroller.scrollTop += delta;
      }
    }
    updateVisible();
  });

  // Resolve a jump target to its block, reading the window around it when needed.
  const focusNonce = focus?.nonce ?? null;
  useEffect(() => {
    if (!focus) return;
    let cancelled = false;
    setJumpError(null);
    windows.locate(focus.segment).then(
      ({ offset }) => {
        if (!cancelled) setTarget({ index: focus.segment, offset, nonce: focus.nonce });
      },
      (error: unknown) => {
        if (!cancelled) setJumpError(error);
      },
    );
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusNonce]);

  // Scroll the jump target into view once its card is rendered, and move keyboard focus to it.
  useLayoutEffect(() => {
    if (!target || scrolledNonce.current === target.nonce) return;
    const card = listRef.current?.querySelector<HTMLElement>(`#para-${target.index}`);
    if (!card) return;
    scrolledNonce.current = target.nonce;
    card.scrollIntoView({ block: "center" });
    card.querySelector<HTMLElement>(".bc-texts")?.focus({ preventScroll: true });
    recordAnchor();
  });

  const editBlock = !initialized ? t("workbench.editor.prepareFirst") : busy ? t("proofreading.pauseToEdit") : null;
  const { refreshParagraphs } = windows;
  const refreshParagraph = useCallback((index: number) => refreshParagraphs([index]), [refreshParagraphs]);

  const renderCard = (segment: ReaderSegment) => (
    <ParagraphCard
      key={segment.index}
      chapterIndex={chapterIndex}
      segment={segment}
      total={total ?? 0}
      issues={bySegment.get(segment.index) ?? []}
      sourceLang={sourceLang}
      targetLang={targetLang}
      open={open?.index === segment.index}
      onToggle={() =>
        setOpen((prev) => (prev?.index === segment.index ? null : { index: segment.index, offset: blockOffsetOf(segment.position) }))
      }
      editBlock={editBlock}
      inspectable={initialized}
      onRefresh={refreshParagraph}
    />
  );

  if (total === null) {
    return (
      <div className="chapter-reader" ref={listRef}>
        {windows.headError ? (
          <div className="reader-status"><ReaderError error={windows.headError} onRetry={windows.reloadHead} /></div>
        ) : (
          <p className="reader-status text-body text-muted" role="status">{t("workbench.reader.loading")}</p>
        )}
      </div>
    );
  }

  if (filterIssue) {
    const segments = issueOffsets
      .flatMap((offset) => windows.blocks.get(offset) ?? [])
      .filter((segment) => bySegment.has(segment.index))
      .sort((a, b) => a.position - b.position);
    const loading = issueOffsets.some((offset) => windows.pending.has(offset));
    return (
      <div className="chapter-reader">
        <ReaderError error={windows.blockError} onRetry={windows.retryBlocks} />
        {loading ? <p className="reader-status text-body text-muted" role="status">{t("workbench.reader.loading")}</p> : null}
        {!loading && segments.length === 0 ? (
          <p className="reader-status text-body text-muted" role="status">{t("workbench.reader.noIssueParagraphs")}</p>
        ) : null}
        <div className="rv-cards rv-cards--filtered" role="list" aria-label={t("workbench.reader.issueParagraphs")} ref={listRef}>
          {segments.map(renderCard)}
        </div>
      </div>
    );
  }

  const mounted = new Set(visible.filter((index) => index < offsets.length));
  if (open) mounted.add(open.offset / WINDOW_SIZE);
  if (target) mounted.add(target.offset / WINDOW_SIZE);
  const items = layoutItems(heights, gap, mounted);

  return (
    <div className="chapter-reader">
      <ReaderError error={jumpError} />
      <ReaderError error={windows.blockError} onRetry={windows.retryBlocks} />
      {total === 0 ? <p className="reader-status text-body text-muted">{t("workbench.reader.empty")}</p> : null}
      <div
        className="rv-cards"
        role="list"
        aria-label={t("workbench.reader.paragraphs")}
        aria-busy={wanted.some((offset) => windows.pending.has(offset)) || undefined}
        ref={listRef}
      >
        {items.map((item) => {
          if (item.kind === "gap") {
            return <div key={`gap-${item.from}`} className="rv-spacer" aria-hidden="true" data-anchor={`gap-${item.from}`} style={{ height: item.height }} />;
          }
          const offset = offsets[item.index];
          const segments = windows.blocks.get(offset);
          if (!segments) {
            return (
              <div
                key={`block-${offset}`}
                className="rv-block rv-block--pending"
                aria-hidden="true"
                data-anchor={`block-${offset}`}
                style={{ height: heights[item.index] }}
              >
                <p className="reader-status text-body text-muted">{t("workbench.reader.loadingBlock")}</p>
              </div>
            );
          }
          return (
            <div key={`block-${offset}`} ref={observeBlock} className="rv-block" role="none" data-loaded="true" data-offset={offset} data-anchor={`block-${offset}`}>
              {segments.map(renderCard)}
            </div>
          );
        })}
      </div>
      {total > 0 ? (
        <div className="rv-footer">
          <p className="rv-more text-tabular">{t("workbench.reader.end", { count: total })}</p>
        </div>
      ) : null}
    </div>
  );
}
