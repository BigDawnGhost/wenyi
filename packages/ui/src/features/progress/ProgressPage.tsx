import { useI18n } from "../../i18n";
import { useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pause, Play, type LucideIcon } from "lucide-react";
import { api, isProjectBusy } from "../../api/client";
import { useProjectQuery } from "../../lib/projectQuery";
import { useProjectProgress } from "../../lib/ws";
import { PageContainer, PageHeader } from "../../components/layout/AppLayout";
import { Button } from "../../components/ui/button";
import { Card, CardContent } from "../../components/ui/card";
import { ErrorNotice } from "../../components/ui/data";
import { WorkflowPanel } from "./WorkflowPanel";
import { Accounting } from "./Accounting";
import { toast } from "../../lib/toast";
import { progressInterval } from "../../lib/runtime";

// A finished book offers no task control: starting again would only re-run the
// workflow over chapters that are already translated.
const COMPLETED_STATUSES = new Set(["done", "reviewed"]);

export default function ProgressPage() {
  const { t: tr } = useI18n();
  const { pid = "" } = useParams();
  const qc = useQueryClient();
  const { msg, failure, connected } = useProjectProgress(pid);
  const projectQuery = useProjectQuery(pid, progressInterval(connected, 2500));
  const project = projectQuery.data;
  const busy = isProjectBusy(project?.status);
  const chapterQuery = useQuery({
    queryKey: ["chapters", pid],
    queryFn: () => api.listChapters(pid),
    enabled: !!project,
    refetchInterval: busy ? progressInterval(connected, 3000) : false,
  });
  const stats = useQuery({
    queryKey: ["stats", pid],
    queryFn: () => api.getStats(pid),
    enabled: !!project,
    refetchInterval: busy
      ? progressInterval(connected, 5000)
      : false,
  });
  const invalidate = () => {
    // The workflow card is the page's only stage display, so it must follow
    // the button at once rather than at its next poll.
    for (const key of ["project", "workflow", "chapters", "stats"])
      qc.invalidateQueries({ queryKey: [key, pid] });
  };
  const action = useMutation({
    mutationFn: async (kind: "pause" | "resume" | "translate") =>
      api[kind](pid),
    onSuccess: (_, kind) => {
      invalidate();
      toast.success(
        kind === "pause"
          ? tr("progress.pauseRequested")
          : tr("progress.taskSubmitted"),
      );
    },
  });
  const chapters = chapterQuery.data || [];
  // Match CLI translation progress: segment counts, not finished chapters.
  const done = chapters.reduce((sum, c) => sum + (c.target_word_count || 0), 0);
  const total =
    chapters.reduce((sum, c) => sum + (c.word_count || 0), 0) ||
    project?.total_word_count ||
    0;
  const paused = project?.status === "paused";
  // Which control the header offers, as data rather than as three conditional
  // elements: the button survives the switch and keeps its hover state.
  const taskControl =
    busy && project?.status !== "parsing"
      ? {
          kind: "pause" as const,
          label: "progress.pause" as const,
          icon: Pause,
          pending: action.isPending || project?.status === "pausing",
        }
      : paused || project?.status === "error"
        ? {
            kind: "resume" as const,
            label: "progress.resumeTask" as const,
            icon: Play,
            pending: action.isPending,
          }
        : !busy &&
            !paused &&
            project?.status !== "error" &&
            !COMPLETED_STATUSES.has(project?.status || "") &&
            project?.fmt
          ? {
              kind: "translate" as const,
              label: "common.startTranslation" as const,
              icon: Play,
              pending: action.isPending,
            }
          : null;

  return (
    <>
      <PageHeader
        title={project?.name || tr("common.translationOverview")}
        subtitle={tr("progress.languageSummary", {
          source: project?.source_lang || tr("progress.detectAutomatically"),
          target: project?.target_lang || "—",
          title: project?.title || tr("progress.waitingForSource"),
        })}
        actions={
          /* One button that changes role, not three that take turns being
             mounted. Swapping the element under a stationary cursor unmounts the
             hovered control and mounts a fresh one, and the replacement has never
             been hovered, so its background animates in from transparent — the
             flash. Keeping the same node keeps the hover state with it. */
          taskControl && (
            <TaskControlButton
              label={tr(taskControl.label)}
              icon={taskControl.icon}
              pending={taskControl.pending}
              onClick={() => action.mutate(taskControl.kind)}
            />
          )
        }
      />
      <PageContainer className="mx-auto w-full max-w-5xl space-y-4">
        {/* A failed run's reason belongs to the workflow card, in place of its
            status line; this notice is for the page's own reads and actions. */}
        <ErrorNotice error={projectQuery.error || chapterQuery.error || action.error} />
        <WorkflowPanel
          pid={pid}
          msg={msg}
          failure={failure}
          projectError={project?.error}
          connected={connected}
          busy={busy}
          initialized={!!project?.initialized}
          projectStatus={project?.status}
          /* Held until the chapter list arrives, so translation does not read
             "0 / 0" and then jump to real numbers a beat later. */
          segments={chapterQuery.isPending ? null : { done, total }}
        />
        <Card>
          <CardContent className="space-y-4 p-5">
            <h2 className="font-medium">{tr("progress.totalUsageRunTime")}</h2>
            <ErrorNotice error={stats.error} />
            <Accounting value={stats.data} running={busy} />
          </CardContent>
        </Card>
      </PageContainer>
    </>
  );
}

function TaskControlButton({
  label,
  icon,
  pending,
  onClick,
}: {
  label: string;
  icon: LucideIcon;
  pending: boolean;
  onClick: () => void;
}) {
  const Idle = icon;
  // The same outline action as every other page header, with its label shown:
  // the overview's state is drawn by the workflow card, not by this control.
  return (
    <Button
      type="button"
      variant="outline"
      aria-busy={pending || undefined}
      // Not `disabled`: that applies the disabled face (half opacity, no shadow)
      // for the length of the request, so the control dims and comes back — a
      // blink at the corner of the header. The guard stops the second press instead.
      onClick={() => { if (!pending) onClick(); }}
    >
      {/* Play or pause, nothing else. A spinner in between added a third glyph —
          one that also animates — for the length of the request, so the control
          flickered through a state the role never has. */}
      <Idle className="h-4 w-4" aria-hidden="true" />
      {label}
    </Button>
  );
}
