import { useState } from "react";
import { useI18n, type MessageKey } from "../../i18n";
import { errorMessage } from "../../lib/error-codes";
import type { AnalysisPayload, StyleAnalysis } from "../../model/types";
import { AnalysisConflict, fieldText, saveAnalysisEdits } from "../../api/analysis-edits";
import { EmptyState } from "../EmptyState/EmptyState";
import { EditTools } from "../EditTools/EditTools";
import { Notice } from "../Notice/Notice";
import { toast } from "../Toast/Toast";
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
const EDITED_KEYS = [...STYLE_FIELDS.map(({ key }) => key), "style_guide"];

/** Style-guide lines without any leading "1." numbering (the UI adds its own index column). */
export function parseStyleGuide(guide: string): string[] {
  return guide
    .split(/\r?\n/)
    .map((line) => line.trim().replace(/^\d+[.、)]\s*/, ""))
    .filter(Boolean);
}

const snapshot = (analysis: Record<string, unknown>) => Object.fromEntries(EDITED_KEYS.map((key) => [key, fieldText(analysis[key])]));

/**
 * Library → 风格分析: the style fields, character notes and style guide of the book analysis.
 * Three visual sections inside a full-height sheet: trait tiles in a balanced two-column grid,
 * character cards in an auto-fit grid, and the numbered style guide in balanced columns. The
 * floating EditTools edit key switches the traits and guide into textareas (✕ above to cancel,
 * save below); character cards stay read-only. Saving keeps every other analysis field.
 */
export function StylePanel({
  projectId,
  data,
  blockedReason,
  onSaved,
}: {
  projectId: string;
  data: AnalysisPayload;
  /** Why the analysis cannot be edited right now (a run owns the project). */
  blockedReason?: string;
  onSaved: (payload: AnalysisPayload) => void;
}) {
  const { t } = useI18n();
  const analysis = data.analysis;
  const characters = Array.isArray(analysis.characters) ? analysis.characters : [];
  const guide = parseStyleGuide(fieldText(analysis.style_guide));
  const [editing, setEditing] = useState(false);
  const [base, setBase] = useState<Record<string, string>>({});
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const changed = EDITED_KEYS.some((key) => drafts[key] !== base[key]);

  const startEdit = () => {
    const current = snapshot(analysis);
    setBase(current);
    setDrafts(current);
    setError("");
    setEditing(true);
  };

  const save = async () => {
    if (saving || !changed || blockedReason) return;
    setSaving(true);
    setError("");
    try {
      onSaved(await saveAnalysisEdits(projectId, base, drafts));
      setEditing(false);
      toast.success(t("library.style.saved"));
    } catch (failure) {
      if (failure instanceof AnalysisConflict) {
        // Show what is saved now; the drafts stay so a second save overwrites deliberately.
        onSaved(failure.latest);
        setBase(snapshot(failure.latest.analysis));
        setError(t("library.analysis.conflict"));
      } else setError(errorMessage(failure, t));
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="style-panel">
      <EditTools
        label={t("library.style.subject")}
        editing={editing}
        saving={saving}
        saveBlocked={blockedReason ?? (changed ? null : t("library.edit.unchanged"))}
        editBlocked={blockedReason ?? null}
        onEdit={startEdit}
        onCancel={() => {
          setEditing(false);
          setError("");
        }}
        onSave={() => void save()}
      />

      <div className="style-body">
        {error ? <Notice>{error}</Notice> : null}
        {editing && blockedReason ? <Notice tone="info">{blockedReason}</Notice> : null}
        <section className="style-section">
          <h3 className="style-section__title">{t("library.style.traits")}</h3>
          <dl className="style-traits">
            {STYLE_FIELDS.map(({ key, label }) => {
              const value = fieldText(analysis[key]).trim();
              return (
                <div key={key} className="style-trait" data-editing={editing ? "true" : undefined}>
                  <dt className="style-trait__label">{t(label)}</dt>
                  {editing ? (
                    <textarea
                      className="textarea style-trait__input"
                      aria-label={t(label)}
                      value={drafts[key] ?? ""}
                      readOnly={saving}
                      onChange={(event) => setDrafts((prev) => ({ ...prev, [key]: event.target.value }))}
                    />
                  ) : (
                    <dd className={value ? "style-trait__value" : "style-trait__value is-empty"}>{value || t("library.empty")}</dd>
                  )}
                </div>
              );
            })}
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
          {editing ? (
            <textarea
              className="textarea style-guide__input"
              aria-label={t("library.style.guide")}
              value={drafts.style_guide ?? ""}
              readOnly={saving}
              placeholder={t("library.style.guidePlaceholder")}
              onChange={(event) => setDrafts((prev) => ({ ...prev, style_guide: event.target.value }))}
            />
          ) : guide.length > 0 ? (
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
          )}
        </section>
      </div>
    </section>
  );
}
