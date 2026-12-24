import { api } from "../../api";
import { useActiveProjectId } from "../../hooks/useActiveProject";
import { useAsync } from "../../hooks/useAsync";
import { useI18n } from "../../i18n";
import { diffText } from "../../model/diff";
import { formatDateTime, historyEntries, revisionLabel, type HistoryEntry } from "../../model/review";
import type { ReaderSegment, SegmentRevision } from "../../model/types";
import { ReaderError } from "../ChapterReader/ReaderError";

export type ParagraphHistoryProps = {
  chapterIndex: number;
  segment: ReaderSegment;
  targetLang?: string;
  /** Load a version into the editor; absent while editing is refused. */
  onUse?: (text: string) => void;
};

/**
 * Revision timeline of one paragraph, newest first, with a token diff per change and the
 * derived "initial translation → current" comparison for projects without a polish revision.
 * The query key carries the paragraph revision, so a saved change reloads the history.
 */
export function ParagraphHistory({ chapterIndex, segment, targetLang, onUse }: ParagraphHistoryProps) {
  const { t, locale } = useI18n();
  const projectId = useActiveProjectId();
  const history = useAsync<SegmentRevision[]>(
    ["segment-history", projectId, chapterIndex, segment.index, segment.revision],
    () => api.segmentHistory(projectId, chapterIndex, segment.index),
  );

  if (history.loading) return <p className="bc-empty" role="status">{t("workbench.history.loading")}</p>;
  if (history.error && !history.data) return <ReaderError error={history.error} onRetry={history.reload} />;
  const entries = historyEntries(history.data ?? [], segment.target_before_polish, segment.target);
  if (entries.length === 0) return <p className="bc-empty">{t("workbench.history.empty")}</p>;

  const label = (entry: HistoryEntry) => {
    const name = entry.comparison ? t("proofreading.initialCurrentComparison") : revisionLabel(entry.kind, t);
    return entry.created_at ? `${name} · ${formatDateTime(entry.created_at, locale)}` : name;
  };
  const shown = (value: string | null) =>
    value === null ? t("workbench.history.noTarget") : value === "" ? t("workbench.history.emptyTarget") : value;

  return (
    <>
      <ReaderError error={history.error} onRetry={history.reload} />
      <div className="fold-title">{t("workbench.history.title", { count: entries.length })}</div>
      {entries.map((entry) => (
        <div key={entry.id} className="tl-item">
          <div className="tl-head">
            <span className="tl-meta">{label(entry)}</span>
            {entry.after !== null && !entry.comparison && onUse ? (
              <button type="button" className="link-btn" onClick={() => onUse(entry.after ?? "")}>{t("workbench.history.useAsDraft")}</button>
            ) : null}
          </div>
          {entry.comparison ? <span className="tl-before">{t("proofreading.initialCurrentNotice")}</span> : null}
          {entry.before !== null && entry.after !== null && entry.before !== entry.after ? (
            <details className="tl-diff" open={entry.comparison}>
              <summary>{t("workbench.history.diff")}</summary>
              <p className="tl-diff__text" lang={targetLang}>
                {diffText(entry.before, entry.after).map((part, index) =>
                  part.kind === "same" ? (
                    <span key={index}>{part.text}</span>
                  ) : part.kind === "removed" ? (
                    <del key={index} className="diff-del">{part.text}</del>
                  ) : (
                    <ins key={index} className="diff-add">{part.text}</ins>
                  ),
                )}
              </p>
            </details>
          ) : null}
          {entry.comparison ? null : (
            <span className="tl-text" lang={entry.after ? targetLang : undefined}>{shown(entry.after)}</span>
          )}
        </div>
      ))}
    </>
  );
}
