import { useEffect, useId, useRef, useState } from "react";
import { useAnalysisText, type AnalysisItem } from "../../hooks/useAnalysisText";
import { useI18n } from "../../i18n";
import type { AnalysisPayload } from "../../model/types";
import { AutosaveNote } from "../AutosaveNote/AutosaveNote";
import { Button } from "../Button/Button";
import { Notice } from "../Notice/Notice";
import { UiIcon } from "../UiIcon/UiIcon";
import "./SummaryPanel.css";

/** The analysis field that holds the whole-book synopsis. */
const SYNOPSIS = "book_synopsis";

type PanelProps = {
  projectId: string;
  data: AnalysisPayload;
  /** Why the summaries cannot be edited right now (a run owns the project). */
  blockedReason?: string;
  onSaved: (payload: AnalysisPayload) => void;
};

/**
 * Library → 概要: one scrolling list with the whole-book synopsis first, then every chapter
 * digest with its text in place. An entry edits inside its row and saves itself; opening another
 * closes it. Chapter entries also link into the workbench.
 */
export function SummaryPanel({ onGoChapter, ...props }: PanelProps & { onGoChapter: (chapterIndex: number) => void }) {
  const { t } = useI18n();
  const [open, setOpen] = useState<AnalysisItem | null>(null);
  const entry = (item: AnalysisItem, title: string, chapter?: number) => (
    <SummaryItem
      key={item}
      {...props}
      item={item}
      number={chapter === undefined ? undefined : chapter + 1}
      title={title}
      open={open === item}
      onOpen={() => setOpen(item)}
      onClose={() => setOpen((current) => (current === item ? null : current))}
      onGoChapter={chapter === undefined ? undefined : () => onGoChapter(chapter)}
    />
  );

  return (
    <section className="summary-panel">
      <ul className="summary-list">
        {entry(SYNOPSIS, t("library.summary.book"))}
        {props.data.chapter_digests.map(({ index, title }) =>
          entry(index, title || t("library.chapterNumber", { chapter: index + 1 }), index),
        )}
      </ul>
    </section>
  );
}

function SummaryItem({
  projectId,
  data,
  blockedReason,
  onSaved,
  item,
  number,
  title,
  open,
  onOpen,
  onClose,
  onGoChapter,
}: PanelProps & {
  item: AnalysisItem;
  /** Chapter number; absent for the whole-book synopsis. */
  number?: number;
  title: string;
  open: boolean;
  onOpen: () => void;
  onClose: () => void;
  onGoChapter?: () => void;
}) {
  const { t } = useI18n();
  const titleId = useId();
  const noteId = useId();
  const editKey = useRef<HTMLButtonElement>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  const blocked = blockedReason !== undefined;
  const edit = useAnalysisText({ projectId, data, item, label: title, blocked, onSaved });
  // An edit that could not be saved keeps its row open until the person has dealt with it.
  const editing = open || edit.held;
  const wasEditing = useRef(false);
  // Closing the editor removes the focused control: hand focus back to the key that opened it,
  // unless the person already moved on to another one.
  useEffect(() => {
    const left = document.activeElement === null || document.activeElement === document.body;
    if (wasEditing.current && !editing && left) editKey.current?.focus({ preventScroll: true });
    wasEditing.current = editing;
  }, [editing]);

  return (
    <li className="summary-item" aria-labelledby={titleId}>
      <span className="summary-item__num text-tabular">{number === undefined ? "" : String(number).padStart(2, "0")}</span>
      <h3 className="summary-item__title" id={titleId}>{title}</h3>
      {editing ? null : (
        <div className="summary-item__actions">
          {onGoChapter ? (
            <button type="button" className="link-btn" aria-describedby={titleId} onClick={onGoChapter}>
              {t("library.summary.goChapter")}
            </button>
          ) : null}
          <button
            ref={editKey}
            type="button"
            className="icon-button"
            aria-label={t("library.summary.edit", { title })}
            title={blockedReason ?? t("library.summary.edit", { title })}
            disabled={blocked}
            onClick={onOpen}
          >
            <UiIcon name="edit" />
          </button>
        </div>
      )}
      <div className="summary-item__body">
        {editing ? (
          <>
            {blockedReason ? <Notice tone="info">{blockedReason}</Notice> : null}
            {/* The wrapper mirrors the draft, so the field is always as tall as its text. */}
            <div className="summary-editor" data-value={edit.value}>
              <textarea
                ref={field}
                className="textarea summary-editor__input"
                aria-label={t("library.summary.editor")}
                aria-describedby={`${titleId} ${noteId}`}
                value={edit.value}
                readOnly={blocked}
                autoFocus={open}
                placeholder={t("library.summary.placeholder")}
                onChange={(event) => edit.change(event.target.value)}
                onBlur={edit.leave}
                onKeyDown={(event) => {
                  if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
                    event.preventDefault();
                    edit.save();
                  }
                }}
              />
            </div>
            <div className="summary-item__foot">
              <div className="summary-item__note">
                <AutosaveNote edit={edit} id={noteId} hint="pause" latest={edit.savedText} blocked={blocked} returnFocus={() => field.current} />
              </div>
              {edit.held ? null : <Button variant="outline" size="sm" onClick={onClose}>{t("library.summary.done")}</Button>}
            </div>
          </>
        ) : edit.value.trim() ? (
          <p className="summary-item__text" data-selectable>{edit.value}</p>
        ) : (
          <p className="summary-item__text is-empty">{number === undefined ? t("library.summary.bookEmpty") : t("library.summary.chapterEmpty")}</p>
        )}
      </div>
    </li>
  );
}
