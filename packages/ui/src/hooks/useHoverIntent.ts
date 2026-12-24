import { useCallback, useEffect, useRef, useState } from "react";

/** Delay before a hover-opened popover closes, so crossing a small key → popover gap never flickers. */
const DEFAULT_CLOSE_DELAY = 160;

/**
 * Hover intent for popovers toggled by pointer position: opens immediately on enter, closes
 * after a short grace period on leave. Re-entering (including into an attached popover) cancels
 * the pending close; `closeNow` skips the grace (Escape or an explicit dismiss).
 */
export function useHoverIntent(closeDelayMs = DEFAULT_CLOSE_DELAY) {
  const [hovered, setHovered] = useState(false);
  const timer = useRef<number | null>(null);

  const cancel = useCallback(() => {
    if (timer.current !== null) {
      window.clearTimeout(timer.current);
      timer.current = null;
    }
  }, []);

  const onMouseEnter = useCallback(() => {
    cancel();
    setHovered(true);
  }, [cancel]);

  const onMouseLeave = useCallback(() => {
    cancel();
    timer.current = window.setTimeout(() => {
      timer.current = null;
      setHovered(false);
    }, closeDelayMs);
  }, [cancel, closeDelayMs]);

  const closeNow = useCallback(() => {
    cancel();
    setHovered(false);
  }, [cancel]);

  useEffect(() => cancel, [cancel]);

  return { hovered, onMouseEnter, onMouseLeave, closeNow };
}
