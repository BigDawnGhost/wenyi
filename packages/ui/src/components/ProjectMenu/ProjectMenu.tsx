import { useCallback, useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import { useI18n, type MessageKey } from "../../i18n";
import { UiIcon, type IconName } from "../UiIcon/UiIcon";
import "./ProjectMenu.css";

/** Actions the sidebar overflow menu can open for a project row. */
export type ProjectActionKind = "export" | "config" | "delete";

const ITEMS: { kind: ProjectActionKind; label: MessageKey; icon: IconName }[] = [
  { kind: "export", label: "shell.menu.export", icon: "upload" },
  { kind: "config", label: "shell.menu.config", icon: "sliders" },
  { kind: "delete", label: "shell.menu.delete", icon: "trash" },
];

const PANEL_WIDTH = 128;
const GAP = 4;
const EDGE = 8;

type Placement = { top: number; left: number };

/** Places the menu under the trigger, right-aligned and clamped inside the viewport; flips above when cramped. */
export function menuPlacement(trigger: DOMRect, panelHeight: number, viewportWidth: number, viewportHeight: number): Placement {
  const below = viewportHeight - trigger.bottom - GAP - EDGE;
  const above = trigger.top - GAP - EDGE;
  const flip = below < panelHeight && above > below;
  const left = Math.max(EDGE, Math.min(trigger.right - PANEL_WIDTH, viewportWidth - PANEL_WIDTH - EDGE));
  const top = flip ? Math.max(EDGE, trigger.top - GAP - panelHeight) : trigger.bottom + GAP;
  return { top, left };
}

/**
 * Three-dot overflow button for one sidebar project row. Opens an icon + text menu with
 * export / configuration / delete; closes on outside pointer, Escape or after picking an item,
 * and hands focus back to the trigger so a dialog opened from the menu can return it there.
 * The menu is portaled to the body with fixed placement so the sidebar scroll container never
 * clips it.
 */
export function ProjectMenu({ projectName, onAction }: { projectName: string; onAction: (kind: ProjectActionKind) => void }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [placement, setPlacement] = useState<Placement | null>(null);
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);

  const reposition = useCallback(() => {
    const trigger = triggerRef.current;
    if (!trigger) return;
    const panelHeight = panelRef.current?.offsetHeight ?? ITEMS.length * 32 + 10;
    setPlacement(menuPlacement(trigger.getBoundingClientRect(), panelHeight, window.innerWidth, window.innerHeight));
  }, []);

  useLayoutEffect(() => {
    if (open) reposition();
  }, [open, reposition]);

  useEffect(() => {
    if (!open) return;
    const onDown = (event: MouseEvent) => {
      const target = event.target as Node;
      if (rootRef.current?.contains(target) || panelRef.current?.contains(target)) return;
      setOpen(false);
    };
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
        triggerRef.current?.focus();
      }
    };
    const onScrollOrResize = () => setOpen(false);
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    window.addEventListener("resize", onScrollOrResize);
    window.addEventListener("scroll", onScrollOrResize, true);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
      window.removeEventListener("resize", onScrollOrResize);
      window.removeEventListener("scroll", onScrollOrResize, true);
    };
  }, [open]);

  // Move focus to the first item when opened from the keyboard so the menu is usable without a pointer.
  const openWithKeyboard = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    event.preventDefault();
    setOpen(true);
    requestAnimationFrame(() => panelRef.current?.querySelector<HTMLButtonElement>("button")?.focus());
  };

  // Arrow keys, Home and End move between the items; Tab closes the menu back onto its trigger,
  // since the portaled panel sits at the end of the document, far from the row.
  const navigateItems = (event: KeyboardEvent<HTMLDivElement>) => {
    const items = [...(panelRef.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]') ?? [])];
    const index = items.indexOf(document.activeElement as HTMLButtonElement);
    const last = items.length - 1;
    const next =
      event.key === "ArrowDown" ? (index + 1) % items.length
      : event.key === "ArrowUp" ? (index - 1 + items.length) % items.length
      : event.key === "Home" ? 0
      : event.key === "End" ? last
      : null;
    if (event.key === "Tab") {
      event.preventDefault();
      setOpen(false);
      triggerRef.current?.focus();
      return;
    }
    if (next === null || items.length === 0) return;
    event.preventDefault();
    items[next]?.focus();
  };

  const label = t("shell.menu.label", { name: projectName });

  return (
    <div className="project-menu" ref={rootRef}>
      <button
        ref={triggerRef}
        type="button"
        className="project-menu__trigger"
        aria-label={label}
        title={label}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
        onKeyDown={openWithKeyboard}
      >
        <UiIcon name="more" className="icon--sm" />
      </button>
      {open && placement
        ? createPortal(
            <div
              ref={panelRef}
              className="project-menu__panel"
              role="menu"
              aria-label={label}
              style={{ top: placement.top, left: placement.left }}
              onKeyDown={navigateItems}
            >
              {ITEMS.map((item) => (
                <button
                  key={item.kind}
                  type="button"
                  role="menuitem"
                  className={`project-menu__item${item.kind === "delete" ? " is-danger" : ""}`}
                  tabIndex={-1}
                  onClick={() => {
                    setOpen(false);
                    // The item is about to unmount; the trigger is where focus belongs afterwards.
                    triggerRef.current?.focus();
                    onAction(item.kind);
                  }}
                >
                  <UiIcon name={item.icon} className="icon--sm" />
                  <span>{t(item.label)}</span>
                </button>
              ))}
            </div>,
            document.body,
          )
        : null}
    </div>
  );
}
