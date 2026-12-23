import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent, type RefObject } from "react";
import { isPointInsideRect } from "../../hooks/usePillHover";
import "./RailScrollOverlay.css";

export type RailScrollOverlayProps = {
  /** The rail list whose scroll position the overlay reflects and drives. */
  listRef: RefObject<HTMLElement | null>;
  /** Only shown while the locator block is expanded. */
  visible: boolean;
  /** Called when the thumb is pressed, so any running spring yields to the user. */
  onDragStart?: () => void;
  /** Called when the drag ends (pointer released or cancelled). */
  onDragEnd?: () => void;
};

type Thumb = {
  height: number;
  offset: number;
};

type DragState = {
  pointerId: number;
  startY: number;
  startScrollTop: number;
  travel: number;
};

/** Proportional thumb geometry for an overlay scrollbar. Returns null when nothing overflows. */
export function thumbMetrics(
  trackHeight: number,
  clientHeight: number,
  scrollHeight: number,
  scrollTop: number,
): Thumb | null {
  const scrollRange = scrollHeight - clientHeight;
  if (trackHeight <= 0 || scrollRange <= 0) return null;
  const height = Math.max(18, Math.round((clientHeight / scrollHeight) * trackHeight));
  const travel = Math.max(0, trackHeight - height);
  const progress = Math.min(1, Math.max(0, scrollTop / scrollRange));
  return { height, offset: Math.round(progress * travel) };
}

/** Scroll offset while dragging the thumb: follows the pointer delta from the press point, clamped to the scroll range. */
export function dragScrollTop(
  startScrollTop: number,
  startY: number,
  clientY: number,
  travel: number,
  scrollRange: number,
): number {
  if (travel <= 0 || scrollRange <= 0) return startScrollTop;
  const delta = ((clientY - startY) / travel) * scrollRange;
  return Math.min(scrollRange, Math.max(0, startScrollTop + delta));
}

/**
 * Overlay scrollbar inside the right edge of the rail pill: same 10px hit width, same visible
 * rounded thumb (3px border), same idle/hover shades. Only the thumb itself responds to dragging:
 * pressing the empty track does nothing, so the thumb never teleports to a clicked position.
 * The insets keep it clear of the pill's rounded corners.
 *
 * Dragging does not use pointer capture. Window-level pointer listeners are attached for the
 * lifetime of the drag so the thumb follows the pointer while it stays inside the expanded pill.
 * The drag ends when the pointer is released, cancelled, or moves outside the pill rectangle:
 * dragging out of the pill cancels the drag immediately (no longer treated as dragging), and the
 * pill collapses through usePillHover because the pointer is no longer inside it.
 */
export function RailScrollOverlay({ listRef, visible, onDragStart, onDragEnd }: RailScrollOverlayProps) {
  const trackRef = useRef<HTMLDivElement>(null);
  const [thumb, setThumb] = useState<Thumb | null>(null);
  const [dragging, setDragging] = useState(false);
  const dragRef = useRef<DragState | null>(null);
  const beginDragRef = useRef<((drag: DragState) => void) | null>(null);
  const onDragEndRef = useRef(onDragEnd);
  onDragEndRef.current = onDragEnd;

  useEffect(() => {
    const list = listRef.current;
    const track = trackRef.current;
    if (!list || !track) return;

    const update = () => {
      setThumb(thumbMetrics(track.clientHeight, list.clientHeight, list.scrollHeight, list.scrollTop));
    };

    update();
    list.addEventListener("scroll", update, { passive: true });
    window.addEventListener("resize", update);
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(update);
    observer?.observe(list);
    return () => {
      list.removeEventListener("scroll", update);
      window.removeEventListener("resize", update);
      observer?.disconnect();
    };
  }, [listRef]);

  // Window-level drag tracking: the thumb follows the pointer until the button is released.
  useEffect(() => {
    const handleMove = (event: PointerEvent) => {
      const drag = dragRef.current;
      if (!drag || event.pointerId !== drag.pointerId) return;
      const list = listRef.current;
      if (!list) return;
      // Dragging out of the pill cancels the drag: release the drag state as soon as the pointer leaves.
      const pill = trackRef.current?.closest<HTMLElement>(".chapter-rail-pill") ?? null;
      if (!isPointInsideRect(pill ? pill.getBoundingClientRect() : { left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0 }, event.clientX, event.clientY) && pill) {
        endDrag();
        return;
      }
      const scrollRange = list.scrollHeight - list.clientHeight;
      list.scrollTop = dragScrollTop(drag.startScrollTop, drag.startY, event.clientY, drag.travel, scrollRange);
    };

    const handleUp = (event: PointerEvent) => {
      const drag = dragRef.current;
      if (!drag || event.pointerId !== drag.pointerId) return;
      endDrag();
    };

    const endDrag = () => {
      if (!dragRef.current) return;
      dragRef.current = null;
      setDragging(false);
      window.removeEventListener("pointermove", handleMove);
      window.removeEventListener("pointerup", handleUp);
      window.removeEventListener("pointercancel", handleUp);
      onDragEndRef.current?.();
    };

    beginDragRef.current = (drag: DragState) => {
      dragRef.current = drag;
      setDragging(true);
      window.addEventListener("pointermove", handleMove);
      window.addEventListener("pointerup", handleUp);
      window.addEventListener("pointercancel", handleUp);
    };

    return () => {
      window.removeEventListener("pointermove", handleMove);
      window.removeEventListener("pointerup", handleUp);
      window.removeEventListener("pointercancel", handleUp);
      beginDragRef.current = null;
    };
  }, [listRef]);

  const handleThumbPointerDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    const list = listRef.current;
    const track = trackRef.current;
    if (!list || !track) return;
    const metrics = thumbMetrics(track.clientHeight, list.clientHeight, list.scrollHeight, list.scrollTop);
    if (!metrics) return;
    const travel = track.clientHeight - metrics.height;
    if (travel <= 0) return;

    // Only the thumb starts a drag. Pressing the empty track is ignored: no jump, no drag.
    event.preventDefault();
    event.stopPropagation();
    // The user grabbed the thumb: any running spring must yield before it moves.
    onDragStart?.();
    beginDragRef.current?.({ pointerId: event.pointerId, startY: event.clientY, startScrollTop: list.scrollTop, travel });
  };

  return (
    <div className="rail-scroll-overlay" ref={trackRef} data-visible={visible ? "true" : "false"}>
      {thumb ? (
        <div
          className="rail-scroll-overlay-thumb"
          data-dragging={dragging ? "true" : "false"}
          style={{ height: `${thumb.height}px`, transform: `translateY(${thumb.offset}px)` }}
          onPointerDown={handleThumbPointerDown}
        />
      ) : null}
    </div>
  );
}
