import { useEffect, useState, type RefObject } from "react";

/** True when the point lies inside a laid-out rectangle (zero-sized rects never match). */
export function isPointInsideRect(
  rect: { left: number; top: number; right: number; bottom: number; width: number; height: number },
  x: number,
  y: number,
): boolean {
  if (rect.width <= 0 || rect.height <= 0) return false;
  return x >= rect.left && x <= rect.right && y >= rect.top && y <= rect.bottom;
}

/**
 * Tracks whether the pointer is inside the pill by checking pointer coordinates against the pill
 * rectangle on every pointermove, instead of relying on :hover / mouseenter / mouseleave.
 *
 * Chromium freezes :hover while a mouse button is held and replays stale mouseout/mouseleave
 * events after the release, which made the pill collapse right after a scrollbar drag and stay
 * collapsed until the pointer left and re-entered. Pointer coordinates are never frozen: they keep
 * arriving during a drag, so hover expands and collapses at the right moment, before, during and
 * after a drag.
 */
export function usePillHover(pillRef: RefObject<HTMLElement | null>): boolean {
  const [hovered, setHovered] = useState(false);

  useEffect(() => {
    const handleMove = (event: PointerEvent) => {
      const pill = pillRef.current;
      if (!pill) return;
      setHovered(isPointInsideRect(pill.getBoundingClientRect(), event.clientX, event.clientY));
    };
    const handleLeave = () => setHovered(false);
    window.addEventListener("pointermove", handleMove, { passive: true });
    document.addEventListener("pointerleave", handleLeave);
    return () => {
      window.removeEventListener("pointermove", handleMove);
      document.removeEventListener("pointerleave", handleLeave);
    };
  }, [pillRef]);

  return hovered;
}
