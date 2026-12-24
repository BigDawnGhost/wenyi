import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { UiIcon, type IconName } from "../UiIcon/UiIcon";
import "./ParagraphMenu.css";

export type ParagraphMenuItem =
  | { id: string; label: string; icon: IconName; disabled?: boolean; onSelect: () => void }
  | { id: string; separator: true };

const EDGE = 8;

/**
 * Context/overflow menu for one paragraph: same rounded portal panel as the sidebar project
 * menu, placed at the pointer or the trigger and clamped inside the viewport. Closes on outside
 * press, Escape, scroll or resize; arrow keys move between enabled items.
 */
export function ParagraphMenu({
  x,
  y,
  items,
  label,
  onClose,
}: {
  x: number;
  y: number;
  items: ParagraphMenuItem[];
  label: string;
  onClose: () => void;
}) {
  const panelRef = useRef<HTMLDivElement>(null);
  const [placement, setPlacement] = useState<{ top: number; left: number } | null>(null);

  useLayoutEffect(() => {
    const panel = panelRef.current;
    if (!panel) return;
    const rect = panel.getBoundingClientRect();
    setPlacement({
      left: Math.max(EDGE, Math.min(x, window.innerWidth - rect.width - EDGE)),
      top: Math.max(EDGE, Math.min(y, window.innerHeight - rect.height - EDGE)),
    });
    panel.querySelector<HTMLButtonElement>("button:not(:disabled)")?.focus({ preventScroll: true });
  }, [x, y]);

  useEffect(() => {
    const onDown = (event: MouseEvent) => {
      if (!panelRef.current?.contains(event.target as Node)) onClose();
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        onClose();
        return;
      }
      if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
      event.preventDefault();
      const buttons = Array.from(panelRef.current?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") ?? []);
      if (buttons.length === 0) return;
      const index = buttons.indexOf(document.activeElement as HTMLButtonElement);
      const next = buttons[(index + (event.key === "ArrowDown" ? 1 : -1) + buttons.length) % buttons.length];
      next?.focus();
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    window.addEventListener("resize", onClose);
    window.addEventListener("scroll", onClose, true);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
      window.removeEventListener("resize", onClose);
      window.removeEventListener("scroll", onClose, true);
    };
  }, [onClose]);

  return createPortal(
    <div
      ref={panelRef}
      role="menu"
      aria-label={label}
      className="para-menu"
      style={placement ?? { left: x, top: y, visibility: "hidden" }}
      onContextMenu={(event) => event.preventDefault()}
    >
      {items.map((item) =>
        "separator" in item ? (
          <div key={item.id} role="separator" className="para-menu__sep" />
        ) : (
          <button
            key={item.id}
            type="button"
            role="menuitem"
            className="para-menu__item"
            disabled={item.disabled}
            onClick={() => {
              onClose();
              item.onSelect();
            }}
          >
            <UiIcon name={item.icon} className="icon--sm" />
            <span>{item.label}</span>
          </button>
        ),
      )}
    </div>,
    document.body,
  );
}
