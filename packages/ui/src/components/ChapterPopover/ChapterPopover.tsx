import { useMemo, useState } from "react";
import { useI18n, type MessageKey } from "../../i18n";
import type { ChapterSummary } from "../../model/types";
import { SearchInput } from "../SearchInput/SearchInput";
import { ReaderPanel } from "../ReaderPanel/ReaderPanel";
import { Select } from "../Select/Select";
import { ChapterRow } from "./ChapterRow";
import "./ChapterPopover.css";

const STATUS_KEYS: Record<string, MessageKey> = {
  pending: "workbench.chapters.status.pending",
  done: "workbench.chapters.status.done",
  reviewed: "workbench.chapters.status.reviewed",
  error: "workbench.chapters.status.error",
};

export type ChapterPopoverProps = {
  chapters: ChapterSummary[];
  activeIndex: number;
  onSelect: (chapterIndex: number) => void;
  onClose: () => void;
  /** A run owns the project: title edits are refused. */
  busy: boolean;
  /** Titles can only be edited once the book is prepared. */
  initialized: boolean;
};

/**
 * Chapter directory panel in the right gutter (rounded rectangle, content-height, ✕ to close).
 * Search, status filter, titles, saved counts and status badge; the pencil of a row opens its
 * inline translated-title editor. Selecting a chapter keeps the panel open; only its ✕ dismisses it.
 */
export function ChapterPopover({ chapters, activeIndex, onSelect, onClose, busy, initialized }: ChapterPopoverProps) {
  const { t } = useI18n();
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");

  const statusOptions = useMemo(() => {
    const present = new Set(chapters.map((chapter) => chapter.status));
    const extra = [...present].filter((value) => !STATUS_KEYS[value]);
    return [
      { value: "", label: t("workbench.chapters.status.all") },
      ...Object.entries(STATUS_KEYS).map(([value, key]) => ({ value, label: t(key) })),
      ...extra.map((value) => ({ value, label: value })),
    ];
  }, [chapters, t]);

  const query = search.trim().toLocaleLowerCase();
  const filtered = chapters.filter((chapter) => {
    if (status && chapter.status !== status) return false;
    if (!query) return true;
    return `${chapter.title} ${chapter.title_translated ?? ""}`.toLocaleLowerCase().includes(query);
  });
  const saved = chapters.reduce((sum, chapter) => sum + chapter.target_word_count, 0);
  const total = chapters.reduce((sum, chapter) => sum + chapter.word_count, 0);
  const editBlock = !initialized ? t("workbench.chapters.prepareFirst") : busy ? t("workbench.chapters.busy") : null;

  return (
    <ReaderPanel label={t("workbench.chapters.label")} onClose={onClose} className="chap-panel">
      <div className="chap-pop__head">
        <div className="chap-pop__title">
          <strong className="text-caption">{t("workbench.chapters.heading", { count: chapters.length })}</strong>
          <span className="chap-pop__stats text-caption text-faint">
            {t("workbench.chapters.stats", { saved, total })}
          </span>
        </div>
        <div className="chap-pop__filters">
          <SearchInput
            aria-label={t("workbench.chapters.search")}
            placeholder={t("workbench.chapters.searchPlaceholder")}
            value={search}
            onValueChange={setSearch}
            clearLabel={t("workbench.chapters.clearSearch")}
            autoFocus
          />
          <Select label={t("workbench.chapters.statusFilter")} value={status} onValueChange={setStatus} options={statusOptions} />
        </div>
      </div>
      <div className="chap-pop__list">
        {filtered.length === 0 ? (
          <p className="chap-pop__empty">{t("workbench.chapters.noMatches")}</p>
        ) : (
          filtered.map((chapter) => (
            <ChapterRow
              key={chapter.index}
              chapter={chapter}
              active={chapter.index === activeIndex}
              onSelect={onSelect}
              editBlock={editBlock}
            />
          ))
        )}
      </div>
    </ReaderPanel>
  );
}
