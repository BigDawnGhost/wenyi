import { useRef, useState, type FocusEvent } from "react";
import type { ChapterSummary } from "../../model/types";
import { useI18n } from "../../i18n";
import { usePillHover } from "../../hooks/usePillHover";
import { useRailFollow } from "../../hooks/useRailFollow";
import { ChapterRailItem } from "../ChapterRailItem/ChapterRailItem";
import { RailScrollOverlay } from "../RailScrollOverlay/RailScrollOverlay";
import "./ChapterRail.css";

export type ChapterRailProps = {
  chapters: ChapterSummary[];
  activeIndex: number;
  onSelect: (chapterIndex: number) => void;
};

/**
 * Floating chapter locator on the left edge of the workbench: a nine-row scrolling window over
 * every chapter row. At rest only the bars show; the pill expands on pointer hover (tracked from
 * raw pointer coordinates, so a scrollbar drag never freezes it) or keyboard focus inside the
 * list, and a damped spring keeps the current chapter centred.
 */
export function ChapterRail({ chapters, activeIndex, onSelect }: ChapterRailProps) {
  const { t } = useI18n();
  const listRef = useRef<HTMLOListElement>(null);
  const pillRef = useRef<HTMLDivElement>(null);
  const [focused, setFocused] = useState(false);
  const hovered = usePillHover(pillRef);
  const expanded = hovered || focused;
  const { cancelSpring } = useRailFollow(listRef, expanded, String(activeIndex));

  const handleBlur = (event: FocusEvent<HTMLOListElement>) => {
    if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setFocused(false);
  };

  if (chapters.length === 0) return null;

  return (
    <nav className="chapter-rail" aria-label={t("workbench.rail.label")}>
      <div className="chapter-rail-pill" ref={pillRef} data-expanded={expanded ? "true" : "false"}>
        <ol className="chapter-rail-list" ref={listRef} onFocus={() => setFocused(true)} onBlur={handleBlur}>
          {chapters.map((chapter) => (
            <ChapterRailItem
              key={chapter.index}
              chapterIndex={chapter.index}
              label={chapter.title_translated?.trim() || chapter.title || t("workbench.rail.chapter", { number: chapter.index + 1 })}
              isActive={chapter.index === activeIndex}
              onSelect={onSelect}
            />
          ))}
        </ol>
        <RailScrollOverlay listRef={listRef} visible={expanded} onDragStart={cancelSpring} />
      </div>
    </nav>
  );
}
