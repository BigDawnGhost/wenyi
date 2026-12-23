import type { PointerEvent as ReactPointerEvent } from "react";
import { useI18n } from "../../i18n";
import "./ChapterRailItem.css";

export type ChapterRailItemProps = {
  /** Chapter index inside the project. */
  chapterIndex: number;
  /** Row title shown when the rail expands. */
  label: string;
  isActive: boolean;
  onSelect: (chapterIndex: number) => void;
};

/**
 * One chapter locator row: a short bar in a fixed-length slot plus its title. The bar grows
 * inside its slot (idle 1x, hovered 1.5x, current 2x) and the title slides with it, so rows
 * never change width and the pill never resizes.
 */
export function ChapterRailItem({ chapterIndex, label, isActive, onSelect }: ChapterRailItemProps) {
  const { t } = useI18n();
  // A mouse click would leave the button focused and keep the rail expanded after the pointer
  // has left. Pointer activation is not keyboard focus: prevent the focus on mouse press, while
  // keyboard users keep normal Tab focus.
  const handleMouseDown = (event: ReactPointerEvent<HTMLButtonElement>) => {
    if (event.button === 0) event.preventDefault();
  };

  return (
    <li className="chapter-rail-item">
      <button
        type="button"
        className="chapter-rail-link"
        data-chapter-id={chapterIndex}
        aria-current={isActive ? "true" : undefined}
        title={t("workbench.rail.itemTitle", { number: chapterIndex + 1, title: label })}
        onMouseDown={handleMouseDown}
        onClick={(event) => {
          if (event.detail > 0) event.currentTarget.blur();
          onSelect(chapterIndex);
        }}
      >
        <span className="chapter-rail-bar-slot" aria-hidden="true">
          <span className="chapter-rail-bar" />
        </span>
        <span className="chapter-rail-label">{label}</span>
      </button>
    </li>
  );
}
