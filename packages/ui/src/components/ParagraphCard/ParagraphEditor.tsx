import { useI18n } from "../../i18n";
import type { ReaderSegment } from "../../model/types";
import { Button } from "../Button/Button";
import { ReaderError } from "../ChapterReader/ReaderError";
import { Notice } from "../Notice/Notice";
import type { ParagraphEdit } from "./useParagraphEdit";

export type ParagraphEditorProps = {
  segment: ReaderSegment;
  edit: ParagraphEdit;
  targetLang?: string;
  /** Why saving is refused right now (busy project, unprepared book, untranslated paragraph). */
  blocked: string | null;
};

/** In-card translation editor: paper-like field, unsaved/stale notes and its own action row. */
export function ParagraphEditor({ segment, edit, targetLang, blocked }: ParagraphEditorProps) {
  const { t } = useI18n();
  const fieldId = `bc-editor-${segment.index}`;
  const noteId = `${fieldId}-note`;
  const latest = segment.target === null ? t("workbench.card.untranslated") : segment.target === "" ? t("review.emptyTranslation") : segment.target;

  return (
    <div className="bc-editor">
      <label className="bc-editor__label" htmlFor={fieldId}>{t("workbench.editor.label")}</label>
      {blocked ? <Notice tone="info">{blocked}</Notice> : null}
      {edit.stale ? (
        <Notice tone="info">
          <span>{t("proofreading.changedWhileEditing")}</span>
          <span className="bc-editor__latest" lang={segment.target ? targetLang : undefined}>
            {t("workbench.editor.latest", { text: latest })}
          </span>
          <span className="bc-editor__choices">
            <button type="button" className="link-btn" onClick={edit.loadLatest}>{t("proofreading.loadLatest")}</button>
            <button type="button" className="link-btn" onClick={edit.keepDraft}>{t("workbench.editor.keepDraft")}</button>
          </span>
        </Notice>
      ) : edit.conflict ? (
        <Notice tone="info">
          <span>{t("workbench.editor.conflict")}</span>{" "}
          <button type="button" className="link-btn" onClick={edit.reload}>{t("common.retry")}</button>
        </Notice>
      ) : null}
      <textarea
        id={fieldId}
        className="textarea bc-editor__input"
        lang={targetLang}
        value={edit.draft}
        placeholder={t("workbench.editor.placeholder")}
        disabled={blocked !== null}
        aria-describedby={noteId}
        onChange={(event) => edit.setDraft(event.target.value)}
        onKeyDown={(event) => {
          if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
            event.preventDefault();
            void edit.save();
          }
        }}
      />
      <ReaderError error={edit.error} />
      <div className="bc-editor__foot">
        <span className="bc-editor__note" id={noteId}>{edit.dirty ? t("workbench.editor.unsaved") : ""}</span>
        <div className="bc-editor__actions">
          <Button variant="ghost" size="sm" disabled={!edit.dirty || edit.saving || blocked !== null} onClick={edit.revert}>
            {t("workbench.editor.revert")}
          </Button>
          <Button
            variant="primary"
            size="sm"
            busy={edit.saving}
            disabled={blocked !== null || edit.stale || !edit.dirty}
            title={blocked ?? (edit.stale ? t("proofreading.changedWhileEditing") : undefined)}
            onClick={() => void edit.save()}
          >
            {t("workbench.editor.save")}
          </Button>
        </div>
      </div>
    </div>
  );
}
