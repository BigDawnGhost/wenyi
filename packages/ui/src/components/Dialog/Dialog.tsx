import { useEffect, useId, useLayoutEffect, useRef, type ReactNode, type RefObject } from "react";
import { useI18n } from "../../i18n";
import { UiIcon } from "../UiIcon/UiIcon";
import "./Dialog.css";

export type DialogProps = {
  open: boolean;
  title: string;
  /** Supporting text under the title; announced as the dialog's description. */
  description?: ReactNode;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  /** Width preset in px; defaults to 520. */
  width?: number;
  /** Control focused when the dialog opens; the first focusable control otherwise. */
  initialFocus?: RefObject<HTMLElement | null>;
  /** Focus target after closing when the control that opened the dialog no longer exists. */
  returnFocus?: () => HTMLElement | null;
  /** While a write runs: the close key, Escape and backdrop clicks do nothing. */
  closeDisabled?: boolean;
};

/**
 * Modal dialog on the native <dialog>: focus trap, Escape to close, backdrop click to close.
 * Closing (or unmounting while open) returns focus to the control that had it when the dialog
 * opened, or to `returnFocus()` when that control has gone, e.g. a deleted project's row.
 */
export function Dialog({
  open,
  title,
  description,
  onClose,
  children,
  footer,
  width = 520,
  initialFocus,
  returnFocus,
  closeDisabled = false,
}: DialogProps) {
  const { t } = useI18n();
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const descriptionId = useId();
  const returnFocusRef = useRef(returnFocus);
  returnFocusRef.current = returnFocus;
  const openRef = useRef(open);
  openRef.current = open;

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || !open) return;
    // Recorded before showModal() moves focus into the dialog.
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    if (!el.open) {
      if (typeof el.showModal === "function") el.showModal();
      else el.setAttribute("open", "");
    }
    initialFocus?.current?.focus();
    return () => {
      if (el.open) {
        if (typeof el.close === "function") el.close();
        else el.removeAttribute("open");
      }
      const target = opener?.isConnected ? opener : returnFocusRef.current?.() ?? null;
      target?.focus();
    };
    // The initial focus target is read once per opening.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const onCancel = (event: Event) => {
      event.preventDefault();
      if (!closeDisabled) onClose();
    };
    const onClick = (event: MouseEvent) => {
      if (event.target === el && !closeDisabled) onClose();
    };
    // A browser may close the dialog without a cancelable event (a repeated Escape); keep the
    // element and the `open` prop in step instead of leaving a closed dialog marked open.
    const onNativeClose = () => {
      // The event is queued: a dialog shown again since (StrictMode re-runs the opening effect)
      // is open now, and that stale close must not dismiss it.
      if (!openRef.current || el.open) return;
      if (closeDisabled && typeof el.showModal === "function") el.showModal();
      else onClose();
    };
    el.addEventListener("cancel", onCancel);
    el.addEventListener("click", onClick);
    el.addEventListener("close", onNativeClose);
    return () => {
      el.removeEventListener("cancel", onCancel);
      el.removeEventListener("click", onClick);
      el.removeEventListener("close", onNativeClose);
    };
  }, [onClose, closeDisabled]);

  return (
    <dialog
      ref={ref}
      className="dialog"
      style={{ width: `min(${width}px, calc(100vw - 32px))` }}
      aria-labelledby={titleId}
      aria-describedby={open && description ? descriptionId : undefined}
    >
      {open ? (
        <div className="dialog__inner">
          <div className="dialog__header">
            <h2 className="dialog__title" id={titleId}>{title}</h2>
            {description ? <div className="dialog__description" id={descriptionId}>{description}</div> : null}
            <button
              type="button"
              className="icon-button"
              aria-label={t("common.close")}
              title={t("common.close")}
              disabled={closeDisabled}
              onClick={onClose}
            >
              <UiIcon name="x" />
            </button>
          </div>
          <div className="dialog__body">{children}</div>
          {footer ? <div className="dialog__footer">{footer}</div> : null}
        </div>
      ) : null}
    </dialog>
  );
}
