import { api } from "../../api";
import { useActiveProjectId } from "../../hooks/useActiveProject";
import { useAsync } from "../../hooks/useAsync";
import { useI18n } from "../../i18n";
import { precisionReason } from "../../model/review";
import type { PrecisionDrafts, ReaderSegment } from "../../model/types";
import { ReaderError } from "../ChapterReader/ReaderError";

/** Archived precision drafts (T1/T2/T3 and the synthesis) of one paragraph, read-only. */
export function ParagraphDrafts({ chapterIndex, segment, targetLang }: { chapterIndex: number; segment: ReaderSegment; targetLang?: string }) {
  const { t } = useI18n();
  const projectId = useActiveProjectId();
  const drafts = useAsync<PrecisionDrafts>(
    ["precision-drafts", projectId, chapterIndex, segment.index, segment.revision],
    () => api.precisionDrafts(projectId, chapterIndex, segment.index),
  );

  if (drafts.loading) return <p className="bc-empty" role="status">{t("workbench.drafts.loading")}</p>;
  if (drafts.error && !drafts.data) return <ReaderError error={drafts.error} onRetry={drafts.reload} />;
  const data = drafts.data;
  if (!data) return null;
  if (!data.available) {
    return (
      <p className="bc-empty" role="status">
        {t("workbench.drafts.unavailable", { reason: precisionReason(data.reason, t) })}{" "}
        <button type="button" className="link-btn" disabled={drafts.fetching} onClick={drafts.reload}>{t("proofreading.retryDrafts")}</button>
      </p>
    );
  }
  const text = (value: string | null | undefined) => (value ? value : t("workbench.drafts.empty"));
  return (
    <>
      <div className="fold-title">{t("workbench.drafts.title")}</div>
      {data.candidates.map((candidate) => (
        <div key={candidate.id} className="draft-card">
          <div className="dc-head">
            <span>
              {candidate.id === data.before_polish_candidate
                ? t("workbench.drafts.candidateBeforePolish", { id: candidate.id })
                : t("workbench.drafts.candidate", { id: candidate.id })}
            </span>
          </div>
          <p className="draft-text" lang={candidate.target ? targetLang : undefined}>{text(candidate.target)}</p>
        </div>
      ))}
      <div className="draft-card">
        <div className="dc-head"><span>{t("workbench.drafts.synthesis")}</span></div>
        <p className="draft-text" lang={data.synthesized_target ? targetLang : undefined}>{text(data.synthesized_target)}</p>
        <p className="draft-note">{t("workbench.drafts.note")}</p>
      </div>
    </>
  );
}
