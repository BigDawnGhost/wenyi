import { useRef, useState, type ReactNode } from "react";
import { useAnalysisText } from "../../hooks/useAnalysisText";
import { useI18n, type MessageKey } from "../../i18n";
import type { AnalysisPayload, StyleAnalysis } from "../../model/types";
import { AutosaveNote } from "../AutosaveNote/AutosaveNote";
import { EditTools } from "../EditTools/EditTools";
import { EmptyState } from "../EmptyState/EmptyState";
import { Notice } from "../Notice/Notice";
import "./StylePanel.css";

const STYLE_FIELDS: { key: keyof StyleAnalysis & string; label: MessageKey }[] = [
  { key: "genre", label: "library.style.genre" },
  { key: "tone", label: "library.style.tone" },
  { key: "narration", label: "library.style.narration" },
  { key: "pacing", label: "library.style.pacing" },
  { key: "register", label: "library.style.register" },
  { key: "dialogue_style", label: "library.style.dialogue" },
  { key: "rhetoric", label: "library.style.rhetoric" },
];

/** Style-guide lines without any leading "1." numbering (the UI adds its own index column). */
export function parseStyleGuide(guide: string): string[] {
  return guide
    .split(/\r?\n/)
    .map((line) => line.trim().replace(/^\d+[.、)]\s*/, ""))
    .filter(Boolean);
}

type FieldProps = {
  projectId: string;
  data: AnalysisPayload;
  /** The panel is in edit mode. A field whose edit could not be saved stays open regardless. */
  editing: boolean;
  /** Why the analysis cannot be edited right now (a run owns the project). */
  blockedReason?: string;
  onSaved: (payload: AnalysisPayload) => void;
};

/** One editable text of the style analysis: a field while editing, `children` otherwise. */
function StyleField({
  projectId,
  data,
  editing,
  blockedReason,
  onSaved,
  field,
  label,
  className,
  placeholder,
  children,
}: FieldProps & {
  field: string;
  label: string;
  className: string;
  placeholder?: string;
  children: (value: string) => ReactNode;
}) {
  const input = useRef<HTMLTextAreaElement>(null);
  const blocked = blockedReason !== undefined;
  const edit = useAnalysisText({ projectId, data, item: field, label, blocked, onSaved });
  if (!editing && !edit.held) return children(edit.value);
  const noteId = `style-${field}-note`;
  return (
    <>
      <textarea
        ref={input}
        className={`textarea ${className}`}
        aria-label={label}
        aria-describedby={noteId}
        value={edit.value}
        readOnly={blocked}
        placeholder={placeholder}
        onChange={(event) => edit.change(event.target.value)}
        onBlur={edit.leave}
        onKeyDown={(event) => {
          if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
            event.preventDefault();
            edit.save();
          }
        }}
      />
      <AutosaveNote edit={edit} id={noteId} hint="pause" latest={edit.savedText} blocked={blocked} returnFocus={() => input.current} />
    </>
  );
}

/**
 * Library → 风格分析: the style fields, character notes and style guide of the book analysis.
 * Three visual sections inside a full-height sheet: trait tiles in a balanced two-column grid,
 * character cards in an auto-fit grid, and the numbered style guide in balanced columns. The
 * floating EditTools key switches the traits and guide into textareas that save themselves, each
 * on its own; character cards stay read-only.
 */
export function StylePanel(props: Omit<FieldProps, "editing">) {
  const { t } = useI18n();
  const { data, blockedReason } = props;
  const analysis = data.analysis;
  const characters = Array.isArray(analysis.characters) ? analysis.characters : [];
  const [editing, setEditing] = useState(false);

  return (
    <section className="style-panel">
      <EditTools label={t("library.style.subject")} editing={editing} editBlocked={blockedReason} onEditingChange={setEditing} />

      <div className="style-body">
        {editing && blockedReason ? <Notice tone="info">{blockedReason}</Notice> : null}
        <section className="style-section">
          <h3 className="style-section__title">{t("library.style.traits")}</h3>
          <dl className="style-traits">
            {STYLE_FIELDS.map(({ key, label }) => (
              <div key={key} className="style-trait">
                <dt className="style-trait__label">{t(label)}</dt>
                <dd className="style-trait__body">
                  <StyleField {...props} editing={editing} field={key} label={t(label)} className="style-trait__input">
                    {(value) => (
                      <p className={value.trim() ? "style-trait__value" : "style-trait__value is-empty"}>{value.trim() || t("library.empty")}</p>
                    )}
                  </StyleField>
                </dd>
              </div>
            ))}
          </dl>
        </section>

        {characters.length > 0 ? (
          <section className="style-section">
            <h3 className="style-section__title">{t("library.style.characters", { count: characters.length })}</h3>
            <ul className="style-chars">
              {characters.map((character, index) => (
                <li key={`${character.source}-${index}`} className="style-char">
                  <div className="style-char__head">
                    <span className="style-char__name">{character.source}</span>
                    {character.gender ? <span className="style-char__meta">{character.gender}</span> : null}
                  </div>
                  <p className="style-char__note">{character.note || t("library.style.noNote")}</p>
                </li>
              ))}
            </ul>
          </section>
        ) : null}

        <section className="style-section">
          <h3 className="style-section__title">{t("library.style.guide")}</h3>
          <StyleField
            {...props}
            editing={editing}
            field="style_guide"
            label={t("library.style.guide")}
            className="style-guide__input"
            placeholder={t("library.style.guidePlaceholder")}
          >
            {(value) => {
              const guide = parseStyleGuide(value);
              return guide.length > 0 ? (
                <ol className="style-guide">
                  {guide.map((item, index) => (
                    <li key={index} className="style-guide__item">
                      <span className="style-guide__index text-tabular">{String(index + 1).padStart(2, "0")}</span>
                      <p className="style-guide__text">{item}</p>
                    </li>
                  ))}
                </ol>
              ) : (
                <EmptyState icon="file" title={t("library.style.guideEmpty")} hint={t("library.style.guideEmptyHint")} />
              );
            }}
          </StyleField>
        </section>
      </div>
    </section>
  );
}
