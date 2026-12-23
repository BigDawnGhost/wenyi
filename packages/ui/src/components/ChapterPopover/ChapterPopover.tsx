import { useMemo, useRef, useState } from "react";
import { api } from "../../api";
import { useActiveProjectId } from "../../hooks/useActiveProject";
import { useInvalidate } from "../../hooks/useAsync";
import { useI18n, type MessageKey } from "../../i18n";
import { isStaleWrite } from "../../model/review";
import type { ChapterSummary } from "../../model/types";
import { Button } from "../Button/Button";
import { ReaderError } from "../ChapterReader/ReaderError";
import { SearchInput } from "../SearchInput/SearchInput";
import { ReaderPanel } from "../ReaderPanel/ReaderPanel";
import { Select } from "../Select/Select";
import { ChapterStatusBadge } from "../StatusBadge/StatusBadge";
import { toast } from "../Toast/Toast";
import { UiIcon } from "../UiIcon/UiIcon";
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

type TitleEdit = { index: number; draft: string; baseline: string | null };

/**
 * Chapter directory panel in the right gutter (rounded rectangle, content-height, ✕ to close).
 * Search, status filter, titles, saved counts and status badge; the pencil opens an inline
 * translated-title editor guarded by `expected_title_translated`: when the title changed
 * meanwhile, the list reloads and the user picks the latest title or keeps their draft.
 * Selecting a chapter keeps the panel open; only its ✕ dismisses it.
 */
export function ChapterPopover({ chapters, activeIndex, onSelect, onClose, busy, initialized }: ChapterPopoverProps) {
  const { t } = useI18n();
  const projectId = useActiveProjectId();
  const invalidate = useInvalidate();
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [editing, setEditing] = useState<TitleEdit | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const editKeys = useRef(new Map<number, HTMLButtonElement>());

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

  const finishEdit = (index: number) => {
    setEditing(null);
    setError(null);
    // Return focus to the row's edit key, which replaces the editor again.
    requestAnimationFrame(() => editKeys.current.get(index)?.focus());
  };

  const beginEdit = (chapter: ChapterSummary) => {
    setError(null);
    setEditing({ index: chapter.index, draft: chapter.title_translated ?? "", baseline: chapter.title_translated ?? null });
  };

  const save = async (chapter: ChapterSummary) => {
    if (!editing || saving || editBlock) return;
    const title = editing.draft.trim();
    if (!title || editing.baseline !== (chapter.title_translated ?? null)) return;
    setSaving(true);
    setError(null);
    try {
      await api.updateChapterTitle(projectId, chapter.index, { title_translated: title, expected_title_translated: editing.baseline });
      await invalidate(["chapters", projectId]);
      toast.success(t("contents.saved"));
      finishEdit(chapter.index);
    } catch (failure) {
      if (isStaleWrite(failure)) await invalidate(["chapters", projectId]);
      setError(failure);
    } finally {
      setSaving(false);
    }
  };

  return (
    <ReaderPanel label={t("workbench.chapters.label")} onClose={onClose} className="chap-panel">
      <div className="chap-pop__head">
        <div className="chap-pop__title">
          <strong className="text-caption">{t("workbench.chapters.heading", { count: chapters.length })}</strong>
          <span className="chap-pop__stats text-caption text-faint">
            {t("workbench.chapters.stats", { count: chapters.length, saved, total })}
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
          filtered.map((chapter) => {
            const active = chapter.index === activeIndex;
            const translated = chapter.title_translated?.trim();
            const number = chapter.index + 1;
            if (editing?.index === chapter.index) {
              const latest = chapter.title_translated ?? null;
              const stale = editing.baseline !== latest;
              const blocked = editBlock ?? (stale ? t("contents.changedWhileEditing") : null);
              return (
                <div key={chapter.index} className="cp-row cp-row--editing">
                  <span className="cp-row__idx">{String(number).padStart(2, "0")}</span>
                  <div className="cp-row__edit-form">
                    <span className="cp-row__orig" title={chapter.title}>
                      {t("workbench.chapters.original", { title: chapter.title || t("common.untitledChapter") })}
                    </span>
                    <input
                      className="input cp-row__input"
                      aria-label={t("workbench.chapters.titleField", { number })}
                      placeholder={t("workbench.chapters.titlePlaceholder")}
                      value={editing.draft}
                      autoFocus
                      onChange={(event) => setEditing({ ...editing, draft: event.target.value })}
                      onKeyDown={(event) => {
                        if (event.key === "Enter") {
                          event.preventDefault();
                          void save(chapter);
                        } else if (event.key === "Escape") {
                          event.preventDefault();
                          if (!saving) finishEdit(chapter.index);
                        }
                      }}
                    />
                    {stale ? (
                      <p className="cp-row__note" role="status">
                        {t("workbench.chapters.latest", { title: latest ?? t("workbench.chapters.noTranslatedTitle") })}{" "}
                        <button type="button" className="link-btn" onClick={() => setEditing({ ...editing, draft: latest ?? "", baseline: latest })}>
                          {t("contents.loadLatest")}
                        </button>{" "}
                        <button type="button" className="link-btn" onClick={() => setEditing({ ...editing, baseline: latest })}>
                          {t("workbench.editor.keepDraft")}
                        </button>
                      </p>
                    ) : null}
                    {error && !stale ? <ReaderError error={error} /> : null}
                    <div className="cp-row__edit-foot">
                      <span className="cp-row__note">{editBlock ?? ""}</span>
                      <div className="cp-row__edit-actions">
                        <button type="button" className="link-btn" disabled={saving} onClick={() => finishEdit(chapter.index)}>
                          {t("common.cancel")}
                        </button>
                        <Button
                          variant="primary"
                          size="sm"
                          busy={saving}
                          disabled={blocked !== null || !editing.draft.trim() || editing.draft.trim() === (latest ?? "")}
                          title={blocked ?? undefined}
                          onClick={() => void save(chapter)}
                        >
                          {t("common.save")}
                        </Button>
                      </div>
                    </div>
                  </div>
                </div>
              );
            }
            return (
              <div key={chapter.index} className={`cp-row${active ? " is-active" : ""}`} aria-current={active ? "true" : undefined}>
                <button type="button" className="cp-row__select" onClick={() => onSelect(chapter.index)}>
                  <span className="cp-row__idx">{String(number).padStart(2, "0")}</span>
                  <span className="cp-row__main">
                    <span className="cp-row__title">{translated || chapter.title || t("common.untitledChapter")}</span>
                    <span className="cp-row__meta">
                      {translated ? t("workbench.chapters.original", { title: chapter.title }) : t("workbench.chapters.noTranslatedTitle")}
                      {" · "}
                      {t("workbench.chapters.saved", { saved: chapter.target_word_count, total: chapter.word_count })}
                    </span>
                  </span>
                  <ChapterStatusBadge status={chapter.status} />
                </button>
                <button
                  type="button"
                  className="cp-row__edit"
                  ref={(element) => {
                    if (element) editKeys.current.set(chapter.index, element);
                    else editKeys.current.delete(chapter.index);
                  }}
                  aria-label={t("workbench.chapters.editTitle", { number })}
                  title={editBlock ?? t("workbench.chapters.editTitle", { number })}
                  aria-disabled={editBlock !== null || undefined}
                  onClick={() => {
                    if (editBlock === null) beginEdit(chapter);
                  }}
                >
                  <UiIcon name="edit" className="icon--sm" />
                </button>
              </div>
            );
          })
        )}
      </div>
    </ReaderPanel>
  );
}
