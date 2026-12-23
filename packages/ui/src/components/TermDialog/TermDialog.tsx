import { useState } from "react";
import { api } from "../../api";
import { useI18n } from "../../i18n";
import { errorMessage } from "../../lib/error-codes";
import type { Term } from "../../model/types";
import { draftIsComplete, termBody, termDraft, termStatusLabel, termTypeChoices, termTypeLabel, type TermDraft } from "../../model/glossary";
import { Button } from "../Button/Button";
import { Dialog } from "../Dialog/Dialog";
import { Input, Textarea } from "../Field/Field";
import { Notice } from "../Notice/Notice";
import { Select } from "../Select/Select";
import { UiIcon } from "../UiIcon/UiIcon";
import "./TermDialog.css";

export type TermDialogProps = {
  projectId: string;
  term: Term | null;
  isNew?: boolean;
  /** Explanation shown instead of the save key while the glossary refuses writes. */
  readOnlyReason?: string;
  /** Custom term types seen in this glossary, offered beside the known ones. */
  knownTypes?: Iterable<string>;
  onClose: () => void;
  onSaved: (term: Term, isNew: boolean) => void;
};

/**
 * Term details / edit dialog in the unified modal family (form card + footer). Opening with an
 * empty template acts as the add-term form. The source is the term's identity, so it is only
 * editable while adding. A failed save keeps the dialog and its input open with the error.
 */
export function TermDialog({ term, isNew = false, ...rest }: TermDialogProps) {
  if (!term) return null;
  return <TermDialogBody key={`${isNew ? "new" : "edit"}:${term.source}`} term={term} isNew={isNew} {...rest} />;
}

function TermDialogBody({
  projectId,
  term,
  isNew,
  readOnlyReason,
  knownTypes = [],
  onClose,
  onSaved,
}: Omit<TermDialogProps, "term" | "isNew"> & { term: Term; isNew: boolean }) {
  const { t } = useI18n();
  const [draft, setDraft] = useState<TermDraft>(() => termDraft(term));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const readOnly = Boolean(readOnlyReason);
  const complete = draftIsComplete(draft);
  const edit = (field: keyof TermDraft) => (value: string) => setDraft((current) => ({ ...current, [field]: value }));

  const typeOptions = termTypeChoices([...knownTypes, draft.type]).map((value) => ({ value, label: termTypeLabel(value, t) }));

  const save = async () => {
    if (saving || readOnly || !complete) return;
    setSaving(true);
    setError("");
    try {
      const body = termBody(draft);
      const saved = isNew ? await api.addTerm(projectId, body) : await api.updateTerm(projectId, term.source, body);
      onSaved(saved, isNew);
    } catch (failure) {
      setError(errorMessage(failure, t));
      setSaving(false);
    }
  };

  const close = () => {
    if (!saving) onClose();
  };

  return (
    <Dialog
      open
      title={isNew ? t("library.term.addTitle") : t("library.term.detailsTitle")}
      onClose={close}
      width={600}
      footer={
        <>
          <Button variant="outline" size="sm" disabled={saving} onClick={close}>
            {readOnly ? t("common.close") : t("common.cancel")}
          </Button>
          {readOnly ? null : (
            <Button
              variant="primary"
              size="sm"
              busy={saving}
              disabled={!complete}
              title={complete ? undefined : t("library.term.required")}
              icon={<UiIcon name="save" className="icon--sm" />}
              onClick={() => void save()}
            >
              {isNew ? t("library.term.add") : t("library.term.save")}
            </Button>
          )}
        </>
      }
    >
      <form
        className="term-form"
        onSubmit={(event) => {
          event.preventDefault();
          void save();
        }}
      >
        {readOnlyReason ? <Notice tone="info">{readOnlyReason}</Notice> : null}
        {error ? <Notice>{error}</Notice> : null}
        <div className="term-form__row">
          <div className="term-field">
            <label className="term-field__label" htmlFor="term-source">{t("library.term.source")}</label>
            <Input
              id="term-source"
              value={draft.source}
              readOnly={!isNew || readOnly}
              required
              autoFocus={isNew && !readOnly}
              placeholder={t("library.term.sourcePlaceholder")}
              onChange={(event) => edit("source")(event.target.value)}
            />
          </div>
          <div className="term-field">
            <label className="term-field__label" htmlFor="term-target">{t("library.term.target")}</label>
            <Input
              id="term-target"
              value={draft.target}
              readOnly={readOnly}
              required
              autoFocus={!isNew && !readOnly}
              placeholder={t("library.term.targetPlaceholder")}
              onChange={(event) => edit("target")(event.target.value)}
            />
          </div>
        </div>

        <div className="term-form__row">
          <div className="term-field">
            <span className="term-field__label" id="term-type-label">{t("library.term.type")}</span>
            <Select label={t("library.term.typeLabel")} value={draft.type} disabled={readOnly} onValueChange={edit("type")} options={typeOptions} />
          </div>
          <div className="term-field">
            <label className="term-field__label" htmlFor="term-reading">{t("library.term.reading")}</label>
            <Input
              id="term-reading"
              value={draft.reading}
              readOnly={readOnly}
              placeholder={t("library.term.readingPlaceholder")}
              onChange={(event) => edit("reading")(event.target.value)}
            />
          </div>
        </div>

        <div className="term-field">
          <label className="term-field__label" htmlFor="term-aliases">{t("library.term.aliases")}</label>
          <Input
            id="term-aliases"
            value={draft.aliases}
            readOnly={readOnly}
            placeholder={t("library.term.aliasesPlaceholder")}
            onChange={(event) => edit("aliases")(event.target.value)}
          />
        </div>

        <div className="term-field">
          <label className="term-field__label" htmlFor="term-note">{t("library.term.note")}</label>
          <Textarea
            id="term-note"
            className="term-note"
            value={draft.note}
            readOnly={readOnly}
            placeholder={t("library.term.notePlaceholder")}
            onChange={(event) => edit("note")(event.target.value)}
          />
        </div>

        {!isNew ? (
          <dl className="term-meta">
            <div>
              <dt>{t("library.term.firstChapter")}</dt>
              <dd className="text-tabular">{term.first_chapter == null ? "—" : t("library.chapterNumber", { chapter: term.first_chapter + 1 })}</dd>
            </div>
            <div><dt>{t("library.term.status")}</dt><dd>{termStatusLabel(term.status, t)}</dd></div>
            <div><dt>{t("library.term.gender")}</dt><dd>{term.gender || "—"}</dd></div>
          </dl>
        ) : null}
        {/* Enter in a field submits through the form; the visible save key lives in the footer. */}
        <button type="submit" hidden aria-hidden="true" tabIndex={-1} />
      </form>
    </Dialog>
  );
}
