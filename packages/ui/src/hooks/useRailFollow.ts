import { useCallback, useEffect, useRef, type RefObject } from "react";
import { isSpringAtRest, stepSpring } from "./spring";

/** Seconds between the first two frames when no previous timestamp exists yet. */
const FIRST_FRAME_STEP = 1 / 60;

/** Used when the fade-out duration token is unavailable (e.g. styles not computed yet). */
const FALLBACK_FADE_OUT_MS = 260;

/** Keys that scroll the focused rail when pressed. */
const SCROLL_KEYS = new Set(["ArrowUp", "ArrowDown", "PageUp", "PageDown", "Home", "End", " "]);

type RailFollowController = {
  /** Leaving hover / focus: let the pill fade out first, then spring back from where the rail was left. */
  onCollapse: () => void;
  /** Entering hover / focus again: a pending return is abandoned; a running spring keeps going. */
  onExpand: () => void;
  /** The active chapter changed: follow it immediately when collapsed; ignore when expanded and settled. */
  onActiveChapterChange: () => void;
  /** An explicit user scroll (wheel, touch, scroll keys, dragging the overlay scrollbar). */
  cancel: () => void;
};

export type RailFollow = {
  /** Cancels a running spring because the user took over scrolling (e.g. dragging the overlay thumb). */
  cancelSpring: () => void;
};

/**
 * Parses a CSS duration such as "260ms" or "0.26s" into milliseconds, falling back when the value
 * is missing or malformed. Exported for unit testing.
 */
export function cssDurationToMs(value: string, fallback: number): number {
  const match = /^\s*(\d*\.?\d+)\s*(ms|s)\s*$/.exec(value);
  if (!match) return fallback;
  const amount = Number(match[1]);
  if (!Number.isFinite(amount) || amount < 0) return fallback;
  return match[2] === "s" ? amount * 1000 : amount;
}

/**
 * Rail scroll offset that centres the given chapter's row inside the rail's visible window,
 * clamped to the rail's scrollable range. Rows near the two ends cannot be centred: the first
 * chapters clamp to the top, the last chapters clamp to the bottom. The list's bottom padding is
 * part of scrollHeight, so the clamped bottom offset keeps that padding visible below the last
 * row instead of cutting it off. Returns null when the chapter has no row in the rail.
 */
export function railOffsetForChapter(list: HTMLElement, chapterId: string): number | null {
  const row = list.querySelector<HTMLElement>(`[data-chapter-id="${chapterId}"]`);
  if (!row) return null;
  const listRect = list.getBoundingClientRect();
  const rowRect = row.getBoundingClientRect();
  // Row centre in the list's scrollable content coordinates (padding included).
  const rowCentre = rowRect.top + rowRect.height / 2 - listRect.top + list.scrollTop;
  const max = Math.max(0, list.scrollHeight - list.clientHeight);
  return Math.min(max, Math.max(0, rowCentre - list.clientHeight / 2));
}

/**
 * Keeps the rail's active chapter centred in its nine-row window with a damped spring.
 *
 * The spring target is the rail offset that centres the active chapter's row (see
 * railOffsetForChapter), not a proportional mapping of the reader's scroll position: the active
 * chapter is the one whose card sits at the vertical centre of the reader, so the rail always
 * shows that chapter in the middle of its window, and clamps cleanly at both ends (the last
 * chapter rests at the bottom of the rail with its bottom padding visible).
 *
 * Collapse is choreographed with the pill's fade-out: the pill background, shadow, labels and
 * overlay thumb fade out over --rail-fade-out-transition while the rail stays still, so the
 * spring no longer moves rows underneath a half-faded pill. Once the fade has finished, the
 * spring returns the rail from wherever the user left it to the centred active chapter. Re-enter
 * before the fade ends: the pending return is abandoned and the rail stays where the user left it.
 *
 * - Collapsed (not hovered / focused): every change of the active chapter retargets the spring;
 *   a running spring keeps its velocity, a resting rail starts from where it is.
 * - Expanded and at rest: the user owns the rail scroll (wheel, touch, keys, dragging the thumb)
 *   and reader scrolling does not move it.
 * - Expanded while a spring is still settling: the spring keeps converging to the active chapter.
 * - Leaving hover / focus: the pill fades out in place; after the fade, the spring returns from
 *   wherever the rail was left to the centred position of the active chapter.
 * - Only an explicit user scroll of the rail (wheel, touch, scroll keys while focused, or dragging
 *   the overlay thumb) cancels a running spring or a pending return and hands the rail to the user.
 */
export function useRailFollow(
  railRef: RefObject<HTMLElement | null>,
  expanded: boolean,
  activeChapterId: string,
): RailFollow {
  const expandedRef = useRef(expanded);
  expandedRef.current = expanded;
  const activeRef = useRef(activeChapterId);
  activeRef.current = activeChapterId;
  const controllerRef = useRef<RailFollowController | null>(null);
  const cancelSpring = useCallback(() => controllerRef.current?.cancel(), []);

  useEffect(() => {
    const rail = railRef.current;
    if (!rail) return;

    let position = rail.scrollTop;
    let velocity = 0;
    let target = 0;
    let frame = 0;
    let lastTime: number | null = null;
    /** Pending spring start waiting for the pill's fade-out to finish. */
    let returnTimer: number | null = null;

    const targetForActiveChapter = () => railOffsetForChapter(rail, activeRef.current);

    /** Milliseconds the pill takes to fade out; read from the same token the CSS transition uses. */
    const fadeOutMs = () => {
      const raw = getComputedStyle(rail).getPropertyValue("--rail-fade-out-transition");
      return cssDurationToMs(raw, FALLBACK_FADE_OUT_MS);
    };

    const cancelPendingReturn = () => {
      if (returnTimer === null) return;
      window.clearTimeout(returnTimer);
      returnTimer = null;
    };

    const tick = (time: number) => {
      frame = 0;
      const dt = lastTime === null ? FIRST_FRAME_STEP : Math.min(0.032, Math.max(0.001, (time - lastTime) / 1000));
      lastTime = time;
      const next = stepSpring({ position, velocity, target }, dt);
      position = next.position;
      velocity = next.velocity;
      rail.scrollTop = position;
      if (isSpringAtRest({ position, velocity, target })) {
        position = target;
        velocity = 0;
        lastTime = null;
        rail.scrollTop = target;
        return;
      }
      frame = requestAnimationFrame(tick);
    };

    const start = () => {
      if (frame !== 0) return;
      lastTime = null;
      frame = requestAnimationFrame(tick);
    };

    const snap = () => {
      position = target;
      velocity = 0;
      rail.scrollTop = target;
    };

    /**
     * Points the spring at the offset that centres the active chapter. A running spring is
     * retargeted without losing its velocity; a resting rail starts from wherever it currently is.
     */
    const aimAtActiveChapter = () => {
      cancelPendingReturn();
      const next = targetForActiveChapter();
      if (next === null) return;
      target = next;
      if (frame === 0) {
        position = rail.scrollTop;
        velocity = 0;
        if (Math.abs(position - target) < 0.5) {
          snap();
          return;
        }
      }
      start();
    };

    /**
     * The pointer / focus left the rail. The pill is fading out over --rail-fade-out-transition;
     * keep the rail still for that duration and only then spring back to the active chapter, so
     * the fade completes in place instead of competing with rows sliding underneath it.
     */
    const scheduleCollapseReturn = () => {
      if (frame !== 0 || returnTimer !== null) return;
      const next = targetForActiveChapter();
      if (next === null) return;
      // Read the live scroll position: the user may have scrolled the rail while it was expanded,
      // so the cached `position` from the last tick can be stale here.
      if (Math.abs(rail.scrollTop - next) < 0.5) return;
      const delay = fadeOutMs();
      if (delay <= 0) {
        aimAtActiveChapter();
        return;
      }
      returnTimer = window.setTimeout(() => {
        returnTimer = null;
        // Aim at the chapter that is active when the fade ends (it may have changed meanwhile).
        aimAtActiveChapter();
      }, delay);
    };

    const onActiveChapterChange = () => {
      // Expanded and at rest: the user owns the rail scroll; do not fight them.
      // Expanded while a spring is still settling: keep converging to the active chapter.
      if (expandedRef.current) {
        if (frame === 0) return;
        aimAtActiveChapter();
        return;
      }
      // Still fading out: the pending return aims at the latest active chapter when the fade ends.
      if (returnTimer !== null) return;
      aimAtActiveChapter();
    };

    const onExpand = () => {
      // Back before the fade finished: the return never started, so keep the rail where the user left it.
      // A spring already running is not interrupted; it keeps converging to the active chapter.
      cancelPendingReturn();
    };

    const onResize = () => {
      // A pending return will recompute its target when the fade ends.
      if (returnTimer !== null) return;
      // Expanded and at rest: the user owns the rail scroll; do not fight them.
      // Expanded while a spring is still settling: keep converging to the active chapter.
      if (expandedRef.current && frame === 0) return;
      aimAtActiveChapter();
    };

    /** Active scrolling by the user cancels a running spring or pending return and hands control back. */
    const onUserScroll = () => {
      cancelPendingReturn();
      if (frame === 0) return;
      cancelAnimationFrame(frame);
      frame = 0;
      lastTime = null;
      velocity = 0;
      position = rail.scrollTop;
    };

    const onWheel = () => onUserScroll();
    const onTouchStart = () => onUserScroll();
    const onKeyDown = (event: KeyboardEvent) => {
      if (SCROLL_KEYS.has(event.key)) onUserScroll();
    };

    controllerRef.current = {
      onCollapse: scheduleCollapseReturn,
      onExpand,
      onActiveChapterChange,
      cancel: onUserScroll,
    };

    // Initial placement: centre the active chapter (or glide there).
    aimAtActiveChapter();

    window.addEventListener("resize", onResize);
    rail.addEventListener("wheel", onWheel, { passive: true });
    rail.addEventListener("touchstart", onTouchStart, { passive: true });
    rail.addEventListener("keydown", onKeyDown);
    return () => {
      cancelPendingReturn();
      window.removeEventListener("resize", onResize);
      rail.removeEventListener("wheel", onWheel);
      rail.removeEventListener("touchstart", onTouchStart);
      rail.removeEventListener("keydown", onKeyDown);
      if (frame !== 0) cancelAnimationFrame(frame);
      controllerRef.current = null;
    };
  }, [railRef]);

  // The active chapter changed (reader scrolled, or a chapter was clicked): follow it.
  useEffect(() => {
    controllerRef.current?.onActiveChapterChange();
  }, [activeChapterId]);

  // Entering abandons a pending return; leaving starts the fade-out and schedules the return after it.
  useEffect(() => {
    if (expanded) controllerRef.current?.onExpand();
    else controllerRef.current?.onCollapse();
  }, [expanded]);

  return { cancelSpring };
}
