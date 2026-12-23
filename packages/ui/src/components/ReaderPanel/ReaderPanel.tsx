import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { useI18n } from "../../i18n";
import { UiIcon } from "../UiIcon/UiIcon";
import "./ReaderPanel.css";

/** The three panels reachable from the floating ReaderTools keys. */
export type ReaderPanelKind = "chapters" | "digest" | "review";

export type ReaderPanelPlacement = { top: number; left: number; width: number; maxHeight: number };

const H_GAP = 12;
const V_MARGIN = 20;
const VIEW_MARGIN = 20;
/** Below this gutter width the panel opens as a right-aligned overlay instead of squeezing. */
const MIN_GUTTER_WIDTH = 280;
/** One shared width for all three reader panels (chapter directory, digest, review record). */
export const READER_PANEL_WIDTH = 368;

/**
 * Places a reader panel in the free gutter between the reading column and the right tool keys:
 * horizontally centred in that gutter, vertically centred in the workbench view. When the
 * window is too narrow for a usable gutter, the panel opens as an overlay anchored to the left
 * of the tool keys (covering the column's right side, never the keys) with its width clamped
 * inside the view. Height is left to the content (auto up to maxHeight = view height minus
 * equal top/bottom margins).
 */
export function readerPanelPlacement(
  view: DOMRect,
  column: DOMRect,
  tools: DOMRect,
  panelHeight = 0,
): ReaderPanelPlacement {
  const leftEdge = column.right + H_GAP;
  const rightEdge = tools.left - H_GAP;
  const available = rightEdge - leftEdge;
  let width: number;
  let left: number;
  if (available >= MIN_GUTTER_WIDTH) {
    width = Math.min(READER_PANEL_WIDTH, available);
    const center = (leftEdge + rightEdge) / 2;
    left = Math.max(leftEdge, center - width / 2);
  } else {
    const right = Math.min(view.right - VIEW_MARGIN, rightEdge);
    const leftBound = view.left + VIEW_MARGIN;
    width = Math.min(READER_PANEL_WIDTH, Math.max(0, right - leftBound));
    left = right - width;
  }
  const centerTop = view.top + view.height / 2;
  // Vertical centring uses the measured panel height instead of translateY(-50%): a persistent
  // fractional transform blurs the panel text. Snap top / left / width to whole CSS pixels.
  const top = panelHeight > 0
    ? Math.max(view.top + V_MARGIN, Math.min(centerTop - panelHeight / 2, view.top + view.height - V_MARGIN - panelHeight))
    : centerTop;
  const maxHeight = Math.max(180, view.height - V_MARGIN * 2);
  return { top: Math.round(top), left: Math.round(left), width: Math.round(width), maxHeight: Math.floor(maxHeight) };
}

export type ReaderPanelProps = {
  /** Accessible name of the dialog (also passed to aria-label). */
  label: string;
  onClose: () => void;
  className?: string;
  children: ReactNode;
};

/**
 * Shared floating rounded panel for the chapter directory, chapter digest and review record.
 * Portaled to the body and fixed-positioned, horizontally centred in the right gutter between
 * the reading column and the tool keys (all three panels share one width, shrinking to the
 * gutter when it is narrower), height taken from the content with equal top/bottom margins, tool
 * keys kept visible and the reading column never covered. Its top-right ✕ (or Escape while focus
 * is inside) dismisses it, returning focus to the control that opened it.
 */
export function ReaderPanel({ label, onClose, className, children }: ReaderPanelProps) {
  const { t } = useI18n();
  const [placement, setPlacement] = useState<ReaderPanelPlacement | null>(null);
  const panelRef = useRef<HTMLElement>(null);
  const mounted = placement !== null;
  const nodeRef = useRef<HTMLElement | null>(null);

  // Remember the opener; on close, give focus back unless the user already moved it elsewhere.
  useLayoutEffect(() => {
    const opener = document.activeElement;
    return () => {
      const active = document.activeElement;
      const lost = !active || active === document.body || Boolean(nodeRef.current?.contains(active));
      if (lost && opener instanceof HTMLElement && opener.isConnected) opener.focus({ preventScroll: true });
    };
  }, []);

  const measure = useCallback(() => {
    const view = document.querySelector<HTMLElement>(".wb-view");
    const column = view?.querySelector<HTMLElement>(".rv-col");
    const tools = view?.querySelector<HTMLElement>(".reader-tools");
    if (!view || !column || !tools) return;
    const next = readerPanelPlacement(
      view.getBoundingClientRect(),
      column.getBoundingClientRect(),
      tools.getBoundingClientRect(),
      panelRef.current?.offsetHeight ?? 0,
    );
    setPlacement((prev) =>
      prev && prev.top === next.top && prev.left === next.left && prev.width === next.width && prev.maxHeight === next.maxHeight ? prev : next,
    );
  }, []);

  useLayoutEffect(() => {
    measure();
  }, [measure]);

  // Re-center on the measured panel height once it has mounted and whenever its content resizes.
  useLayoutEffect(() => {
    if (mounted) measure();
  }, [mounted, placement, measure]);

  useEffect(() => {
    window.addEventListener("resize", measure);
    const view = document.querySelector<HTMLElement>(".wb-view");
    const observer = view && typeof ResizeObserver !== "undefined" ? new ResizeObserver(measure) : null;
    if (view && observer) observer.observe(view);
    if (observer && panelRef.current) observer.observe(panelRef.current);
    return () => {
      window.removeEventListener("resize", measure);
      observer?.disconnect();
    };
  }, [mounted, measure]);

  if (!placement) return null;

  return createPortal(
    <section
      ref={(node) => {
        panelRef.current = node;
        if (node) nodeRef.current = node;
      }}
      className={className ? `reader-panel ${className}` : "reader-panel"}
      role="dialog"
      aria-label={label}
      style={{ top: placement.top, left: placement.left, width: placement.width, maxHeight: placement.maxHeight }}
      onKeyDown={(event) => {
        if (event.key === "Escape" && !event.defaultPrevented) {
          event.preventDefault();
          onClose();
        }
      }}
    >
      <button type="button" className="reader-panel__close" aria-label={t("common.close")} title={t("common.close")} onClick={onClose}>
        <UiIcon name="x" />
      </button>
      <div className="reader-panel__content">{children}</div>
    </section>,
    document.body,
  );
}
