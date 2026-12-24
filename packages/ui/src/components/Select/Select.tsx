import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import { UiIcon } from "../UiIcon/UiIcon";
import "./Select.css";

export type SelectOption = { value: string; label: string };

export type SelectProps = {
  value: string;
  onValueChange: (value: string) => void;
  options: SelectOption[];
  /** Accessible name of the control. */
  label: string;
  className?: string;
  disabled?: boolean;
  id?: string;
};

type Placement = { left: number; minWidth: number; maxWidth: number; maxHeight: number; top?: number; bottom?: number };

const GAP = 4;
const EDGE = 8;
const MAX_HEIGHT = 320;

/** Placement for the listbox: below the trigger unless the space there is cramped and above is roomier. */
export function listboxPlacement(trigger: DOMRect, viewportHeight: number, viewportWidth: number): Placement {
  const below = viewportHeight - trigger.bottom - GAP - EDGE;
  const above = trigger.top - GAP - EDGE;
  const flip = below < 160 && above > below;
  const maxHeight = Math.max(120, Math.min(MAX_HEIGHT, flip ? above : below));
  const left = Math.max(EDGE, Math.min(trigger.left, viewportWidth - trigger.width - EDGE));
  const base = { left, minWidth: trigger.width, maxWidth: Math.max(trigger.width, viewportWidth - EDGE * 2), maxHeight };
  return flip ? { ...base, bottom: viewportHeight - trigger.top + GAP } : { ...base, top: trigger.bottom + GAP };
}

/**
 * Single-select listbox following the wenyi-renais select recipe: a quiet trigger button and a
 * floating rounded panel with a check mark on the current option. Rendered in a portal so it is
 * never clipped by scrolling containers; keyboard support covers arrows, Home/End, Enter, Escape and Tab.
 */
export function Select({ value, onValueChange, options, label, className, disabled = false, id }: SelectProps) {
  const listboxId = useId();
  const triggerRef = useRef<HTMLButtonElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const [open, setOpen] = useState(false);
  const [highlight, setHighlight] = useState(0);
  const [placement, setPlacement] = useState<Placement | null>(null);

  const selectedIndex = Math.max(0, options.findIndex((option) => option.value === value));
  const current = options[selectedIndex];

  const close = useCallback((refocus = true) => {
    setOpen(false);
    if (refocus) triggerRef.current?.focus();
  }, []);

  const reposition = useCallback(() => {
    const trigger = triggerRef.current;
    if (!trigger) return;
    setPlacement(listboxPlacement(trigger.getBoundingClientRect(), window.innerHeight, window.innerWidth));
  }, []);

  useLayoutEffect(() => {
    if (open) reposition();
  }, [open, reposition]);

  // Keep the floating panel anchored while anything scrolls or the window resizes.
  useEffect(() => {
    if (!open) return;
    const onScrollOrResize = () => reposition();
    window.addEventListener("resize", onScrollOrResize);
    window.addEventListener("scroll", onScrollOrResize, true);
    return () => {
      window.removeEventListener("resize", onScrollOrResize);
      window.removeEventListener("scroll", onScrollOrResize, true);
    };
  }, [open, reposition]);

  // Pointer presses outside the trigger and the panel dismiss it.
  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => {
      const target = event.target as Node;
      if (triggerRef.current?.contains(target) || listRef.current?.contains(target)) return;
      setOpen(false);
    };
    document.addEventListener("pointerdown", onPointerDown);
    return () => document.removeEventListener("pointerdown", onPointerDown);
  }, [open]);

  // Keep the highlighted option in view.
  useEffect(() => {
    if (!open) return;
    listRef.current?.querySelector<HTMLElement>('[data-highlighted="true"]')?.scrollIntoView({ block: "nearest" });
  }, [open, highlight]);

  const choose = (index: number) => {
    const option = options[index];
    if (!option) return;
    onValueChange(option.value);
    close();
  };

  const onTriggerKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (disabled) return;
    const last = options.length - 1;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!open) {
        setHighlight(selectedIndex);
        setOpen(true);
        return;
      }
      setHighlight((index) => (event.key === "ArrowDown" ? Math.min(last, index + 1) : Math.max(0, index - 1)));
    } else if (event.key === "Home" || event.key === "End") {
      if (!open) return;
      event.preventDefault();
      setHighlight(event.key === "Home" ? 0 : last);
    } else if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      if (open) choose(highlight);
      else {
        setHighlight(selectedIndex);
        setOpen(true);
      }
    } else if (event.key === "Escape") {
      if (open) {
        event.preventDefault();
        close();
      }
    } else if (event.key === "Tab") {
      if (open) close(false);
    }
  };

  return (
    <div className={className ? `select ${className}` : "select"}>
      <button
        ref={triggerRef}
        id={id}
        type="button"
        className="select__trigger"
        role="combobox"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listboxId : undefined}
        aria-label={label}
        disabled={disabled}
        onClick={() => {
          if (open) {
            close();
            return;
          }
          setHighlight(selectedIndex);
          setOpen(true);
        }}
        onKeyDown={onTriggerKeyDown}
      >
        <span className="select__value">{current?.label ?? ""}</span>
        <UiIcon name="chevron-down" className="icon icon--sm select__chevron" />
      </button>

      {open && placement
        ? createPortal(
            <ul
              ref={listRef}
              id={listboxId}
              className="select__listbox"
              role="listbox"
              aria-label={label}
              style={{
                left: placement.left,
                minWidth: placement.minWidth,
                maxWidth: placement.maxWidth,
                maxHeight: placement.maxHeight,
                top: placement.top,
                bottom: placement.bottom,
              }}
            >
              {options.map((option, index) => (
                <li
                  key={option.value}
                  role="option"
                  aria-selected={option.value === value}
                  data-highlighted={index === highlight ? "true" : undefined}
                  className="select__option"
                  onPointerEnter={() => setHighlight(index)}
                  onClick={() => choose(index)}
                >
                  {option.value === value ? <UiIcon name="check" className="icon icon--sm select__check" /> : null}
                  <span>{option.label}</span>
                </li>
              ))}
            </ul>,
            // A modal <dialog> sits in the top layer; a listbox portalled to <body> would render
            // beneath it, so stay inside the nearest dialog when there is one.
            triggerRef.current?.closest("dialog") ?? document.body,
          )
        : null}
    </div>
  );
}
