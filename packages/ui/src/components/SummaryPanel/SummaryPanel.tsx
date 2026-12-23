import { useState } from "react";
import { AnalysisConflict, fieldText, saveAnalysisEdits, saveChapterDigest } from "../../api/analysis-edits";
import { useI18n } from "../../i18n";
import { errorMessage } from "../../lib/error-codes";
import type { AnalysisPayload, ChapterDigest } from "../../model/types";
import { EmptyState } from "../EmptyState/EmptyState";
import { EditTools } from "../EditTools/EditTools";
import { Notice } from "../Notice/Notice";
import { toast } from "../Toast/Toast";
import "./SummaryPanel.css";

const chapterNo = (index: number) => String(index + 1).padStart(2, "0");

type Pick = "book" | number;

/**
 * Library → 概要: one pill per summary — the whole-book synopsis first, then every chapter digest.
 * Picking a pill shows it below in a raised reading sheet; chapter entries also carry the jump
 * link into the workbench. The floating edit key swaps the reading sheet into an editor with the
 * same paper typography; the synopsis saves into the analysis document, a chapter digest through
 * its own endpoint. Other pills wait while an edit is open.
 */
export function SummaryPanel({
  projectId,
  data,
  blockedReason,
  onSaved,
  onGoChapter,
}: {
  projectId: string;
  data: AnalysisPayload;
  blockedReason?: string;
  onSaved: (payload: AnalysisPayload) => void;
  onGoChapter: (chapterIndex: number) => void;
}) {
  const { t } = useI18n();
  const [picked, setPicked] = useState<Pick>("book");
  const [editing, setEditing] = useState(false);
  const [base, setBase] = useState("");
  const [draft, setDraft] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const digests: ChapterDigest[] = data.chapter_digests;
  const bookText = fieldText(data.analysis.book_synopsis);
  const chapter = picked === "book" ? undefined : digests.find((entry) => entry.index === picked);
  const rawText = chapter ? chapter.digest || "" : bookText;
  const chapterTitle = (entry: ChapterDigest) => entry.title || t("library.chapterNumber", { chapter: entry.index + 1 });

  const pick = (next: Pick) => {
    if (editing) return;
    setPicked(next);
    setError("");
  };

  const save = async () => {
    if (saving || draft === base || blockedReason) return;
    setSaving(true);
    setError("");
    try {
      const payload = chapter
        ? await saveChapterDigest(projectId, chapter.index, base, draft)
        : await saveAnalysisEdits(projectId, { book_synopsis: base }, { book_synopsis: draft });
      onSaved(payload);
      setEditing(false);
      toast.success(chapter ? t("style.chapterSummarySaved") : t("library.summary.saved"));
    } catch (failure) {
      if (failure instanceof AnalysisConflict) {
        onSaved(failure.latest);
        const latest = chapter
          ? failure.latest.chapter_digests.find((entry) => entry.index === chapter.index)?.digest ?? ""
          : fieldText(failure.latest.analysis.book_synopsis);
        setBase(latest);
        setError(t("library.analysis.conflict"));
      } else setError(errorMessage(failure, t));
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="summary-panel">
      <div className="summary-pills" role="group" aria-label={t("library.summary.pick")}>
        <button
          type="button"
          className="summary-pill"
          aria-pressed={!chapter}
          disabled={editing && Boolean(chapter)}
          title={t("library.summary.book")}
          onClick={() => pick("book")}
        >
          <span className="summary-pill__title">{t("library.summary.book")}</span>
        </button>
        {digests.map((entry) => (
          <button
            key={entry.index}
            type="button"
            className="summary-pill"
            aria-pressed={chapter?.index === entry.index}
            disabled={editing && chapter?.index !== entry.index}
            title={chapterTitle(entry)}
            onClick={() => pick(entry.index)}
          >
            <span className="summary-pill__num text-tabular">{chapterNo(entry.index)}</span>
            <span className="summary-pill__title">{chapterTitle(entry)}</span>
          </button>
        ))}
      </div>
      {error ? <Notice>{error}</Notice> : null}
      {editing && blockedReason ? <Notice tone="info">{blockedReason}</Notice> : null}
      <div className="summary-detail" role="region" aria-label={t("library.summary.content")} data-editing={editing ? "true" : undefined}>
        <div className="summary-detail__head">
          <div className="summary-detail__heading">
            {chapter ? (
              <h3 className="summary-detail__title">
                <span className="summary-detail__num text-tabular">{chapterNo(chapter.index)}</span>
                <span>{chapterTitle(chapter)}</span>
              </h3>
            ) : (
              <h3 className="summary-detail__title">{t("library.summary.book")}</h3>
            )}
            {chapter && !editing ? (
              <button type="button" className="link-btn summary-detail__link" onClick={() => onGoChapter(chapter.index)}>
                {t("library.summary.goChapter")}
              </button>
            ) : null}
          </div>
        </div>
        <div key={chapter ? chapter.index : "book"} className="summary-detail__scroll">
          {editing ? (
            <div className="summary-editor-wrap">
              <textarea
                className="summary-editor"
                aria-label={t("library.summary.editor")}
                value={draft}
                readOnly={saving}
                autoFocus
                placeholder={t("library.summary.placeholder")}
                onChange={(event) => setDraft(event.target.value)}
              />
            </div>
          ) : rawText.trim() ? (
            <p className="summary-detail__text">{rawText}</p>
          ) : (
            <EmptyState icon="book" title={chapter ? t("library.summary.chapterEmpty") : t("library.summary.bookEmpty")} />
          )}
        </div>
      </div>
      <EditTools
        label={t("library.summary.subject")}
        editing={editing}
        saving={saving}
        saveBlocked={blockedReason ?? (draft !== base ? null : t("library.edit.unchanged"))}
        editBlocked={blockedReason ?? null}
        onEdit={() => {
          setBase(rawText);
          setDraft(rawText);
          setError("");
          setEditing(true);
        }}
        onCancel={() => {
          setEditing(false);
          setError("");
        }}
        onSave={() => void save()}
      />
      <p className="summary-panel__hint">{t("library.summary.hint")}</p>
    </section>
  );
}
