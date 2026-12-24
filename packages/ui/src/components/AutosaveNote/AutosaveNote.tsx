import { useI18n } from "../../i18n";
import { errorMessage, rejectionDetail } from "../../lib/error-codes";
import type { Autosave } from "../../hooks/useAutosave";
import { Notice } from "../Notice/Notice";
import "./AutosaveNote.css";

export type AutosaveNoteProps = {
  edit: Pick<Autosave<unknown>, "unsaved" | "saving" | "saved" | "conflict" | "error" | "held" | "save" | "keep" | "discard">;
  /** When the field saves, said while something is unsaved; leave it out for controls that save at once. */
  hint?: "pause" | "leave";
  /** The saved text to weigh a conflicting draft against. */
  latest?: string;
  latestLang?: string;
  /** Lets the field name this note as its description. */
  id?: string;
  /** Writes are refused right now, so a failed save cannot be retried yet. */
  blocked?: boolean;
  /** Where focus goes when a choice removes the button that had it. */
  returnFocus: () => HTMLElement | null | undefined;
};

/**
 * What became of an edit that saves itself: a quiet status line, and a notice with a way on only
 * when the person has to act — a failed save, or saved text that changed elsewhere meanwhile.
 */
export function AutosaveNote({ edit, hint, latest, latestLang, id, blocked = false, returnFocus }: AutosaveNoteProps) {
  const { t } = useI18n();
  const choice = (label: string, action: () => void) => (
    <button
      type="button"
      className="link"
      onClick={() => {
        action();
        returnFocus()?.focus({ preventScroll: true });
      }}
    >
      {label}
    </button>
  );
  const message = edit.error === undefined ? "" : errorMessage(edit.error, t);
  const detail = message ? rejectionDetail(edit.error, message) : undefined;
  const status = edit.saving
    ? t("common.saving")
    : edit.saved
      ? t("style.saved")
      : hint && edit.unsaved
        ? t(`shell.autosave.${hint}`)
        : "";

  return (
    <>
      {edit.conflict ? (
        <Notice tone="info">
          <span>{t("shell.autosave.conflict")}</span>
          {latest !== undefined ? (
            <span className="autosave-note__latest">
              {t("shell.autosave.latest")}
              <span lang={latest ? latestLang : undefined} data-selectable>{latest || t("shell.autosave.latestEmpty")}</span>
            </span>
          ) : null}
          <span className="autosave-note__choices">
            {choice(t("shell.autosave.useLatest"), edit.discard)}
            {blocked ? null : choice(t("shell.autosave.keepMine"), edit.keep)}
          </span>
        </Notice>
      ) : message ? (
        <Notice>
          <span>{t("shell.autosave.failed", { reason: message })}</span>
          {detail ? <span className="autosave-note__detail text-code">{detail}</span> : null}
          <span className="autosave-note__choices">
            {blocked ? null : choice(t("common.retry"), edit.save)}
            {choice(t("shell.autosave.discard"), edit.discard)}
          </span>
        </Notice>
      ) : null}
      {hint ? <p className={edit.held ? "sr-only" : "autosave-note"} id={id} role="status">{edit.held ? "" : status}</p> : null}
    </>
  );
}
