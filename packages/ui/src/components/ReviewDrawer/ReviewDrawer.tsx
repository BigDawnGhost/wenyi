import { useState } from "react";
import { api } from "../../api";
import { useActiveProjectId } from "../../hooks/useActiveProject";
import { useAsync, useInvalidate } from "../../hooks/useAsync";
import { workflowKey } from "../../hooks/useWorkflow";
import { useI18n } from "../../i18n";
import { errorMessage } from "../../lib/error-codes";
import {
  autofixLines,
  formatDateTime,
  issueTypeLabel,
  itemKindLabel,
  itemStatus,
  runStatus,
  summaryLabel,
} from "../../model/review";
import type { ReviewItem, ReviewLocation, ReviewRun } from "../../model/types";
import { Badge } from "../Badge/Badge";
import { Button } from "../Button/Button";
import { ReaderError } from "../ChapterReader/ReaderError";
import { ReaderPanel } from "../ReaderPanel/ReaderPanel";
import { Select } from "../Select/Select";
import { toast } from "../Toast/Toast";
import "./ReviewDrawer.css";

type DrawerTab = "issues" | "changes" | "summary" | "runs";
type Locate = (chapter: number, segment: number) => void;

/** Refresh cadence for review records while a run may be writing them. */
const LIVE_REFRESH_MS = 5_000;

const textOf = (value: unknown, fallback = "—"): string =>
  typeof value === "string" && value ? value : typeof value === "number" ? String(value) : fallback;

export type ReviewDrawerProps = {
  onClose: () => void;
  onLocate: Locate;
  /** A run owns the project: starting a review is refused and the records refresh live. */
  busy: boolean;
  /** Why a whole-book review cannot start (unprepared book, untranslated chapters), or null. */
  reviewBlocked: string | null;
};

/**
 * Whole-book AI review hosted in the shared right-gutter ReaderPanel: issues / revisions /
 * summary / run details of the selected run, plus the "run AI review" action. Clicking a
 * location jumps the reader to that chapter and paragraph.
 */
export function ReviewDrawer({ onClose, onLocate, busy, reviewBlocked }: ReviewDrawerProps) {
  const { t, locale } = useI18n();
  const projectId = useActiveProjectId();
  const invalidate = useInvalidate();
  const live = busy ? LIVE_REFRESH_MS : false;
  const runsState = useAsync<ReviewRun[]>(["review-runs", projectId], () => api.listReviewRuns(projectId), { refetchInterval: live });
  const runs = runsState.data ?? [];
  const [selectedId, setSelectedId] = useState("");
  const [tab, setTab] = useState<DrawerTab>("issues");
  const [typeFilter, setTypeFilter] = useState("");
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<unknown>(null);

  // An explicit choice sticks while it still exists; otherwise follow the newest run.
  const runId = runs.some((entry) => entry.review_id === selectedId) ? selectedId : runs[0]?.review_id ?? "";
  const latest = runId === runs[0]?.review_id;
  const runState = useAsync<ReviewRun>(["review-runs", projectId, runId], () => api.getReviewRun(projectId, runId), {
    enabled: Boolean(runId),
    refetchInterval: latest ? live : false,
  });
  const run = runId ? runState.data : undefined;

  const blocked = busy ? t("workbench.review.busy") : reviewBlocked;
  const startReview = async () => {
    if (starting || blocked) return;
    setStarting(true);
    setStartError(null);
    try {
      await api.runAiReview(projectId);
      toast.success(t("review.wholeBookReviewSubmitted"));
      setSelectedId("");
      void invalidate(workflowKey(projectId), ["project", projectId], ["projects"], ["review-runs", projectId]);
    } catch (failure) {
      setStartError(failure);
      toast.error(errorMessage(failure, t));
    } finally {
      setStarting(false);
    }
  };

  const runButton = (
    <Button
      variant="outline"
      size="sm"
      busy={starting}
      disabled={blocked !== null}
      title={blocked ?? undefined}
      aria-describedby={blocked ? "rd-run-note" : undefined}
      onClick={() => void startReview()}
    >
      {t("workbench.review.run")}
    </Button>
  );
  const runNote = blocked ? <p className="rd-note" id="rd-run-note">{blocked}</p> : null;

  const items = run?.items ?? [];
  const issues = items.filter((item) => item.kind === "issue");
  const changes = items.filter((item) => item.kind !== "issue");
  const types = Array.from(new Set(issues.map((item) => item.type).filter(Boolean)));
  const visibleIssues = issues.filter((item) => !typeFilter || item.type === typeFilter);
  const status = run ? runStatus(run.status, t) : null;
  const summaryLines = Object.entries(run?.summary ?? {}).map(
    ([key, value]) => `${summaryLabel(key, t)}${t("workbench.review.separator")}${typeof value === "number" || typeof value === "string" ? value : JSON.stringify(value)}`,
  );
  const fixLines = autofixLines((run?.autofix ?? {}) as Record<string, unknown>, t);

  const tabButton = (id: DrawerTab, label: string, count?: number) => (
    <button
      type="button"
      role="tab"
      aria-selected={tab === id}
      className={tab === id ? "is-active" : undefined}
      onClick={() => setTab(id)}
    >
      {label}
      {count !== undefined ? <span className="n">{count}</span> : null}
    </button>
  );

  return (
    <ReaderPanel label={t("workbench.review.label")} onClose={onClose} className="review-panel">
      <div className="rd-head">
        <strong>{t("workbench.review.heading")}</strong>
      </div>

      {runsState.loading ? (
        <div className="rd-body"><p className="rd-status text-body text-muted" role="status">{t("workbench.review.loadingRuns")}</p></div>
      ) : runsState.error && !runsState.data ? (
        <div className="rd-body"><ReaderError error={runsState.error} onRetry={runsState.reload} /></div>
      ) : runs.length === 0 ? (
        <div className="rd-body">
          <div className="rd-empty">
            <strong>{t("workbench.review.noRuns")}</strong>
            <div>{runButton}</div>
            {runNote}
            <ReaderError error={startError} />
          </div>
        </div>
      ) : (
        <>
          <div className="rd-tabs" role="tablist" aria-label={t("workbench.review.tabs")}>
            {tabButton("issues", t("workbench.review.tabIssues"), issues.length)}
            {tabButton("changes", t("workbench.review.tabChanges"), changes.length)}
            {tabButton("summary", t("workbench.review.tabSummary"))}
            {tabButton("runs", t("workbench.review.tabRun"))}
          </div>

          <div className="rd-body">
            <div className="run-bar">
              <div className="run-bar__main">
                {status ? <Badge tone={status.tone}>{status.label}</Badge> : null}
                {runs.length > 1 ? (
                  <Select
                    label={t("workbench.review.pickRun")}
                    value={runId}
                    onValueChange={setSelectedId}
                    options={runs.map((entry) => ({
                      value: entry.review_id,
                      label: entry.created_at ? formatDateTime(entry.created_at, locale) : entry.review_id,
                    }))}
                  />
                ) : (
                  <span className="rid">{runId}</span>
                )}
                {run?.created_at && runs.length <= 1 ? <span className="rid">{formatDateTime(run.created_at, locale)}</span> : null}
              </div>
              {runButton}
            </div>
            {runNote}
            <ReaderError error={startError} />
            <ReaderError error={runsState.error} onRetry={runsState.reload} />
            <ReaderError error={runState.error} onRetry={runState.reload} />
            {runState.loading ? <p className="rd-status text-body text-muted" role="status">{t("workbench.review.loadingRun")}</p> : null}
            {run && run.status !== "completed" ? <p className="rd-note">{t("review.incomplete")}</p> : null}

            {run && tab === "issues" ? (
              <div className="rd-panel" role="tabpanel">
                {types.length > 1 ? (
                  <div className="rd-filter">
                    <Select
                      label={t("workbench.review.typeFilter")}
                      value={typeFilter}
                      onValueChange={setTypeFilter}
                      options={[
                        { value: "", label: t("workbench.review.allTypes", { count: issues.length }) },
                        ...types.map((value) => ({
                          value,
                          label: t("workbench.review.typeOption", { type: issueTypeLabel(value, t), count: issues.filter((item) => item.type === value).length }),
                        })),
                      ]}
                    />
                  </div>
                ) : null}
                {visibleIssues.length === 0 ? (
                  <p className="rd-empty-line">{t("workbench.review.noIssues")}</p>
                ) : (
                  visibleIssues.map((item) => <IssueCard key={item.id} item={item} onLocate={onLocate} />)
                )}
              </div>
            ) : null}

            {run && tab === "changes" ? (
              <div className="rd-panel" role="tabpanel">
                {changes.length === 0 ? (
                  <p className="rd-empty-line">{t("workbench.review.noChanges")}</p>
                ) : (
                  changes.map((item) => <ChangeCard key={item.id} item={item} onLocate={onLocate} />)
                )}
              </div>
            ) : null}

            {run && tab === "summary" ? (
              <div className="rd-panel" role="tabpanel">
                <div className="fold-title">{t("workbench.review.summaryTitle")}</div>
                <div className="summary-json">{summaryLines.length > 0 ? summaryLines.join("\n") : t("workbench.review.noSummary")}</div>
                {fixLines.length > 0 ? (
                  <>
                    <div className="fold-title">{t("workbench.review.autofixTitle")}</div>
                    <div className="summary-json">{fixLines.join("\n")}</div>
                  </>
                ) : null}
              </div>
            ) : null}

            {run && tab === "runs" ? (
              <div className="rd-panel" role="tabpanel">
                <div className="summary-json">
                  {[
                    `review_id: ${run.review_id}`,
                    `status: ${run.status}${status && status.label !== run.status ? ` (${status.label})` : ""}`,
                    `started_at: ${formatDateTime(textOf(run.result?.started_at, ""), locale)}`,
                    `finished_at: ${formatDateTime(textOf(run.result?.finished_at, ""), locale)}`,
                    `termination: ${textOf(run.result?.termination)}`,
                    `reviewed_content_digest: ${textOf(run.result?.reviewed_content_digest)}`,
                  ].join("\n")}
                </div>
              </div>
            ) : null}
          </div>
        </>
      )}
    </ReaderPanel>
  );
}

function LocationButton({ location, onLocate }: { location: ReviewLocation | null | undefined; onLocate: Locate }) {
  const { t } = useI18n();
  if (!location) return <span className="text-caption text-faint">{t("workbench.review.noLocation")}</span>;
  return (
    <button
      type="button"
      className="loc-btn"
      title={location.chapter_title || undefined}
      onClick={() => onLocate(location.chapter, location.segment_index)}
    >
      {t("workbench.review.locate", { chapter: location.chapter + 1, paragraph: location.text_index + 1 })}
    </button>
  );
}

function Comparison({ location }: { location: ReviewLocation | null | undefined }) {
  const { t } = useI18n();
  if (!location) return null;
  return (
    <details className="fold">
      <summary>{t("workbench.review.comparison")}</summary>
      <p className="fold-line"><b>{t("common.source")}</b>{location.source}</p>
      <p className="fold-line">
        <b>{t("workbench.review.currentTarget")}</b>
        {location.current_target === null
          ? t("workbench.card.untranslated")
          : location.current_target === ""
            ? t("review.emptyTranslation")
            : location.current_target}
      </p>
    </details>
  );
}

function ItemInfo({ item }: { item: ReviewItem }) {
  const { t } = useI18n();
  return (
    <details className="fold">
      <summary>{t("workbench.review.itemInfo")}</summary>
      <p className="fold-line text-code text-caption">{item.id}</p>
    </details>
  );
}

function IssueCard({ item, onLocate }: { item: ReviewItem; onLocate: Locate }) {
  const { t } = useI18n();
  const status = itemStatus(item.status, t);
  const changes = item.changes ?? [];
  const publications = item.publications ?? [];
  return (
    <article className="issue-card">
      <div className="ic-head">
        <Badge tone="warning">{issueTypeLabel(item.type, t)}</Badge>
        <Badge tone={status.tone}>{status.label}</Badge>
        <LocationButton location={item.location} onLocate={onLocate} />
      </div>
      <p className="ic-detail">{item.detail || t("workbench.card.noDetail")}</p>
      {item.suggestion ? <p className="ic-suggestion"><span>{t("workbench.card.suggestion")}</span>{item.suggestion}</p> : null}
      <Comparison location={item.location} />
      {changes.length > 0 ? (
        <details className="fold">
          <summary>{t("workbench.review.linkedChanges", { count: changes.length })}</summary>
          {changes.map((change, index) => (
            <p key={index} className="fold-line">{textOf(change.suggested_target, t("workbench.review.noSuggestedText"))}</p>
          ))}
        </details>
      ) : null}
      {publications.length > 0 ? (
        <details className="fold">
          <summary>{t("workbench.review.publications", { count: publications.length })}</summary>
          {publications.map((publication, index) => (
            <div key={index} className="fold-line">
              <span className="text-caption text-faint">
                {textOf(publication.record_id)} · {textOf(publication.origin)} · {textOf(publication.status)}
              </span>
              {typeof publication.after === "string" ? <p>{publication.after}</p> : null}
            </div>
          ))}
        </details>
      ) : null}
      <ItemInfo item={item} />
    </article>
  );
}

function ChangeCard({ item, onLocate }: { item: ReviewItem; onLocate: Locate }) {
  const { t } = useI18n();
  const status = itemStatus(item.status, t);
  const suggested = item.changes?.[0]?.suggested_target;
  const publication = item.publications?.[0];
  return (
    <article className="issue-card">
      <div className="ic-head">
        <Badge tone="accent">{itemKindLabel(item.kind, t)}</Badge>
        <Badge tone={status.tone}>{status.label}</Badge>
        <LocationButton location={item.location} onLocate={onLocate} />
      </div>
      {typeof suggested === "string" && suggested ? (
        <p className="ic-suggestion"><span>{t("workbench.review.suggestedTarget")}</span>{suggested}</p>
      ) : item.suggestion ? (
        <p className="ic-suggestion"><span>{t("workbench.review.suggestedTarget")}</span>{item.suggestion}</p>
      ) : item.detail ? (
        <p className="ic-detail">{item.detail}</p>
      ) : null}
      {item.kind === "publication" && item.status === "failed" ? <p className="ic-detail">{t("workbench.review.publicationFailed")}</p> : null}
      {publication && typeof publication.after === "string" ? (
        <p className="ic-suggestion"><span>{t("review.writtenTranslation")}</span>{publication.after}</p>
      ) : null}
      <Comparison location={item.location} />
      <ItemInfo item={item} />
    </article>
  );
}
