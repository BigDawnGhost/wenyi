import { useRef } from "react";
import { useI18n } from "../../i18n";
import type { ReaderSegment } from "../../model/types";
import { AutosaveNote } from "../AutosaveNote/AutosaveNote";
import { Notice } from "../Notice/Notice";
import { useParagraphEdit } from "./useParagraphEdit";

export type ParagraphEditorProps = {
  chapterIndex: number;
  segment: ReaderSegment;
  targetLang?: string;
  /** Why editing is refused right now (busy project, unprepared book, untranslated paragraph). */
  blocked: string | null;
  /** Re-read this paragraph's saved target (after a save or a conflict). */
  onRefresh: (index: number) => Promise<void>;
};

/** In-card translation editor: a paper-like field that saves itself, with its state below it. */
export function ParagraphEditor({ chapterIndex, segment, targetLang, blocked, onRefresh }: ParagraphEditorProps) {
  const { t } = useI18n();
  const field = useRef<HTMLTextAreaElement>(null);
  const edit = useParagraphEdit(chapterIndex, segment, blocked !== null, onRefresh);
  const fieldId = `bc-editor-${segment.index}`;
  const noteId = `${fieldId}-note`;

  return (
    <div className="bc-editor">
      <label className="bc-editor__label" htmlFor={fieldId}>{t("workbench.editor.label")}</label>
      {blocked ? <Notice tone="info">{blocked}</Notice> : null}
      <textarea
        ref={field}
        id={fieldId}
        className="textarea bc-editor__input"
        lang={targetLang}
        value={edit.value ?? ""}
        placeholder={t("workbench.editor.placeholder")}
        disabled={blocked !== null}
        aria-describedby={noteId}
        onChange={(event) => edit.change(event.target.value)}
        onBlur={edit.leave}
        onKeyDown={(event) => {
          if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
            event.preventDefault();
            edit.save();
          }
        }}
      />
      <AutosaveNote
        edit={edit}
        id={noteId}
        hint="pause"
        latest={segment.target ?? ""}
        latestLang={targetLang}
        blocked={blocked !== null}
        returnFocus={() => field.current}
      />
    </div>
  );
}
