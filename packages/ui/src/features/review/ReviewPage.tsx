import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Play } from "lucide-react";
import { toast } from "../../lib/toast";
import { useI18n } from "../../i18n";
import { statusLabel } from "../../i18n/status";
import { api, isProjectBusy } from "../../api/client";
import { useProjectQuery } from "../../lib/projectQuery";
import { useProjectProgress } from "../../lib/ws";
import { PageContainer, PageHeader } from "../../components/layout/AppLayout";
import { Button } from "../../components/ui/button";
import { Card, cardSurface } from "../../components/ui/card";
import { cn } from "../../lib/utils";
import { Select, SelectItem } from "../../components/ui/select";
import { StatusBadge } from "../../components/StatusBadge";
import { ErrorNotice } from "../../components/ui/data";
import { EmptyState } from "../../components/ui/misc";
import { ReviewIssues } from "./ReviewIssues";
import { ReviewActivity } from "./ReviewActivity";
import { reviewPhase, reviewProgress } from "./reviewData";

export default function ReviewPage() {
  const { pid = "" } = useParams();
  return <ReviewWorkbench key={pid} pid={pid} />;
}

function ReviewWorkbench({ pid }: { pid: string }) {
  const { t, locale } = useI18n();
  const qc = useQueryClient();
  const [selected, setSelected] = useState<string>();
  const project = useProjectQuery(pid);
  const busy = isProjectBusy(project.data?.status);
  const chapters = useQuery({
    queryKey: ["chapters", pid],
    queryFn: () => api.listChapters(pid),
    refetchInterval: busy ? 4000 : false,
  });
  const runs = useQuery({
    queryKey: ["review-runs", pid],
    queryFn: () => api.listReviewRuns(pid),
    refetchInterval: busy ? 3000 : false,
  });
  const rid = selected || runs.data?.[0]?.id;
  const historical = !!selected && selected !== runs.data?.[0]?.id;
  const workflow = useQuery({
    queryKey: ["workflow", pid],
    queryFn: () => api.getWorkflow(pid),
    refetchInterval: busy ? 3000 : false,
  });
  const { msg } = useProjectProgress(pid);
  const run = useQuery({
    queryKey: ["review-run", pid, rid],
    queryFn: () => api.getReviewRun(pid, rid!),
    enabled: !!rid,
    refetchInterval: !historical && busy ? 3000 : false,
  });
  const progress = reviewProgress(pid, workflow.data, msg);
  const job = workflow.data;
  const active = job?.status === "running" || job?.status === "queued";
  const reviewing =
    !historical &&
    active &&
    (job?.kind === "review" || !!reviewPhase(progress));
  const sameRun = !!rid && job?.review_id === rid;
  const status =
    sameRun &&
    run.data?.status === "running" &&
    ["paused", "error", "interrupted"].includes(job?.status || "")
      ? job!.status
      : run.data?.status;
  const previousResults = reviewing && !!run.data && !sameRun;
  const showActivity =
    !historical &&
    (reviewing ||
      (sameRun &&
        (!!progress ||
          ["paused", "error", "interrupted"].includes(job?.status || ""))));
  const review = useMutation({
    mutationFn: () => api.runAiReview(pid),
    onSuccess: () => {
      for (const key of ["project", "workflow", "review-runs"])
        qc.invalidateQueries({ queryKey: [key, pid] });
      toast.success(t("review.wholeBookReviewSubmitted"));
    },
  });
  const translated =
    !!chapters.data?.length && chapters.data.every((c) => c.status === "done");
  const items = run.data?.items || [];
  const date = run.data?.created_at
    ? new Date(run.data.created_at).toLocaleString(locale)
    : undefined;
  const loading =
    project.isLoading ||
    runs.isLoading ||
    (!!rid && run.isLoading) ||
    workflow.isLoading;
  // Query errors make the page unreadable, so they also hide the submit button. A
  // failed submit must not hide the retry button: it is the only path that clears the
  // mutation error, so review.error stays out of this condition and is shown below.
  const error =
    project.error ||
    chapters.error ||
    runs.error ||
    run.error ||
    workflow.error;
  return (
    <>
      <PageHeader
        title={t("common.wholeBookReview")}
        actions={
          <>
            {(runs.data?.length || 0) > 1 && (
              <Select
                aria-label={t("review.history")}
                className="w-auto max-w-72"
                value={rid || ""}
                onValueChange={(value) =>
                  setSelected(
                    value === runs.data?.[0]?.id
                      ? undefined
                      : value,
                  )
                }
              >
                {runs.data?.map((entry) => (
                  <SelectItem key={entry.id} value={entry.id}>
                    {entry.created_at
                      ? new Date(entry.created_at).toLocaleString(locale)
                      : t("review.results")}{" "}
                    · {statusLabel(entry.status, t, "review")}
                  </SelectItem>
                ))}
              </Select>
            )}
            {!historical &&
              !busy &&
              !active &&
              translated &&
              !loading &&
              !error && (
                <Button
                  variant="outline"
                  aria-busy={review.isPending || undefined}
                  onClick={() => { if (!review.isPending) review.mutate(); }}
                >
                  <Play className="h-4 w-4" aria-hidden="true" />
                  {t("review.runWholeBookReview")}
                </Button>
              )}
          </>
        }
      />
      <PageContainer className="mx-auto w-full max-w-5xl space-y-5">
        <ErrorNotice error={error || review.error} />
        {historical && (
          <Card className="flex flex-wrap items-center gap-3 p-4 text-sm">
            <span className="text-muted-foreground">
              {t("review.viewingHistory")}
            </span>
            <Button variant="outline" onClick={() => setSelected(undefined)}>
              {t("review.latestResult")}
            </Button>
          </Card>
        )}
        {showActivity && (
          <ReviewActivity pid={pid} status={job!.status} progress={progress} />
        )}
        {!historical && busy && !reviewing && !showActivity && (
          <Card className="p-4">
            <p className="flex flex-wrap items-center gap-x-2 text-sm text-muted-foreground">
              {t("review.waitingTask")}
              <Link
                className="underline underline-offset-4"
                to={`/projects/${pid}`}
              >
                {t("review.openOverview")}
              </Link>
            </p>
          </Card>
        )}
        {reviewing && (
          <Card className="p-4">
            <p role="status" className="text-sm text-muted-foreground">{t("review.generating")}</p>
          </Card>
        )}
        {loading && !run.data && (
          <Card className="p-4">
            <p role="status" className="text-sm text-muted-foreground">{t("progress.loading")}</p>
          </Card>
        )}
        {run.data && (
          <section className={cn(cardSurface, "space-y-5 p-5")}>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="font-medium">
                {t(
                  previousResults
                    ? "review.previousResults"
                    : historical
                      ? "review.results"
                      : "review.currentRun",
                )}
                {date && (
                  <span className="ml-2 text-sm font-normal text-muted-foreground">
                    · {date}
                  </span>
                )}
              </h2>
              {!showActivity || previousResults ? (
                <StatusBadge status={status || "unknown"} context="review" />
              ) : null}
            </div>
            {status !== "completed" && !reviewing && (
              <p className="text-sm text-muted-foreground">
                {t("review.incomplete")}
              </p>
            )}
            {!!items.length && (
              <ReviewIssues key={run.data.id} pid={pid} items={items} />
            )}
            {!items.length &&
              status === "completed" &&
              (!reviewing || previousResults) && (
                <EmptyState>{t("review.noIssues")}</EmptyState>
              )}
            <details className="pt-4">
              <summary className="w-fit cursor-pointer text-xs text-muted-foreground">
                {t("review.technicalDetails")}
              </summary>
              <pre className="select-text mt-3 max-h-96 overflow-auto whitespace-pre-wrap text-xs [overflow-wrap:anywhere]">
                {JSON.stringify(run.data, null, 2)}
              </pre>
            </details>
          </section>
        )}
        {!loading && !error && !run.data && !reviewing && (
          <div className={cn(cardSurface, "space-y-2 p-5 text-sm text-muted-foreground")}>
            <p>{t("review.noReviewYet")}</p>
            {!chapters.isPending && !translated && (
              <p>{t("review.wholeBookReviewIsAvailableOnceAll")}</p>
            )}
          </div>
        )}
      </PageContainer>
    </>
  );
}
