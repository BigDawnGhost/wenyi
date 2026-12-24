import { useEffect, useRef, useState } from "react";
import { api } from "../../api";
import { useActiveProjectId } from "../../hooks/useActiveProject";
import { useInvalidate } from "../../hooks/useAsync";
import { SaveConflict, useAutosave, useHeldDraft, type DraftKey } from "../../hooks/useAutosave";
import { useI18n } from "../../i18n";
import { isStaleWrite } from "../../model/review";
import type { ChapterSummary } from "../../model/types";
import { AutosaveNote } from "../AutosaveNote/AutosaveNote";
import { ChapterStatusBadge } from "../StatusBadge/StatusBadge";
import { toast } from "../Toast/Toast";
import { UiIcon } from "../UiIcon/UiIcon";

export type ChapterRowProps = {
  chapter: ChapterSummary;
  active: boolean;
  onSelect: (chapterIndex: number) => void;
  /** Why titles cannot be edited right now, or null. */
  editBlock: string | null;
};

/** One chapter of the directory: its select key, and a pencil that swaps it for the title editor. */
export function ChapterRow({ chapter, active, onSelect, editBlock }: ChapterRowProps) {
  const { t } = useI18n();
  const draftKey: DraftKey = ["chapter-title", useActiveProjectId(), chapter.index];
  // A title that could not be saved comes back open, so its reason and choices are in sight.
  const held = useHeldDraft(draftKey);
  const [editing, setEditing] = useState<"asked" | "held" | null>(held ? "held" : null);
  const editButton = useRef<HTMLButtonElement>(null);
  const number = chapter.index + 1;
  const translated = chapter.title_translated?.trim();

  if (editing) {
    return (
      <ChapterTitleEditor
        chapter={chapter}
        draftKey={draftKey}
        editBlock={editBlock}
        autoFocus={editing === "asked"}
        onClose={(hadFocus) => {
          setEditing(null);
          if (hadFocus) requestAnimationFrame(() => editButton.current?.focus());
        }}
      />
    );
  }
  return (
    <div className={`cp-row${active ? " is-active" : ""}`} aria-current={active ? "true" : undefined}>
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
        ref={editButton}
        aria-label={t("workbench.chapters.editTitle", { number })}
        title={editBlock ?? t("workbench.chapters.editTitle", { number })}
        aria-disabled={editBlock !== null || undefined}
        onClick={() => {
          if (editBlock === null) setEditing("asked");
        }}
      >
        <UiIcon name="edit" className="icon--sm" />
      </button>
    </div>
  );
}

/**
 * Renames like a file: Enter or leaving the field saves and closes, Esc drops the edit. The write
 * carries the title it started from as `expected_title_translated`; a title that changed
 * elsewhere meanwhile stays open for the person to choose. An emptied title is not a title, so
 * leaving it blank keeps the saved one.
 */
function ChapterTitleEditor({
  chapter,
  draftKey,
  editBlock,
  autoFocus,
  onClose,
}: {
  chapter: ChapterSummary;
  draftKey: DraftKey;
  editBlock: string | null;
  autoFocus: boolean;
  onClose: (hadFocus: boolean) => void;
}) {
  const { t } = useI18n();
  const projectId = useActiveProjectId();
  const invalidate = useInvalidate();
  const form = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  // An editor that comes back with an unsaved title was left before: it closes once that is settled.
  const [leaving, setLeaving] = useState(!autoFocus);
  const number = chapter.index + 1;
  const label = t("workbench.chapters.titleField", { number });
  const noteId = `chapter-title-note-${chapter.index}`;
  const blocked = editBlock !== null;

  const edit = useAutosave<string | null>({
    key: draftKey,
    saved: chapter.title_translated ?? null,
    save: async (draft, base) => {
      const title = draft?.trim();
      if (!title || title === base) return base;
      try {
        await api.updateChapterTitle(projectId, chapter.index, { title_translated: title, expected_title_translated: base });
      } catch (error) {
        if (!isStaleWrite(error)) throw error;
        await invalidate(["chapters", projectId]);
        throw new SaveConflict();
      }
      await invalidate(["chapters", projectId]);
      toast.success(t("contents.saved"));
      return title;
    },
    pause: null,
    blocked,
    label,
  });

  const { unsaved, saving, held } = edit;
  useEffect(() => {
    if (!leaving) return;
    if (!unsaved) onClose(form.current?.contains(document.activeElement) ?? false);
    else if (!saving && !held && !blocked) edit.leave();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [leaving, unsaved, saving, held, blocked]);

  return (
    <div className="cp-row cp-row--editing">
      <span className="cp-row__idx">{String(number).padStart(2, "0")}</span>
      <div
        className="cp-row__edit-form"
        ref={form}
        onBlur={(event) => {
          // Still the active element: only the window lost focus.
          if (event.currentTarget.contains(document.activeElement)) return;
          if (!event.currentTarget.contains(event.relatedTarget)) setLeaving(true);
        }}
      >
        <span className="cp-row__orig" title={chapter.title}>
          {t("workbench.chapters.original", { title: chapter.title || t("common.untitledChapter") })}
        </span>
        <input
          ref={input}
          className="input cp-row__input"
          aria-label={label}
          aria-describedby={noteId}
          placeholder={t("workbench.chapters.titlePlaceholder")}
          value={edit.value ?? ""}
          autoFocus={autoFocus}
          onChange={(event) => {
            setLeaving(false);
            edit.change(event.target.value);
          }}
          onKeyDown={(event) => {
            if (event.nativeEvent.isComposing) return;
            if (event.key === "Enter") {
              event.preventDefault();
              if (held) edit.save();
              setLeaving(true);
            } else if (event.key === "Escape") {
              event.preventDefault();
              if (saving) return;
              edit.discard();
              setLeaving(true);
            }
          }}
        />
        {blocked ? <p className="cp-row__note">{editBlock}</p> : null}
        <AutosaveNote
          edit={edit}
          hint="leave"
          id={noteId}
          latest={chapter.title_translated ?? ""}
          blocked={blocked}
          returnFocus={() => input.current}
        />
      </div>
    </div>
  );
}
