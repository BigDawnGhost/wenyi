import { Link } from "react-router-dom";
import { Check, Circle, CircleDashed, CircleX, Pause, type LucideIcon } from "lucide-react";
import { useI18n, type MessageKey } from "../../i18n";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import { isTextProgressLabel, type ProgressMessage } from "../../lib/ws";
import { cardSurface } from "../../components/ui/card";
import { cn } from "../../lib/utils";
import { errorMessage } from "../../lib/error-codes";
import { progressInterval } from "../../lib/runtime";
import { workflowStageLabel } from "../../i18n/labels";
import { statusLabel } from "../../i18n/status";
import {
  PHASES,
  stagePhase,
  workflowPhases,
  type Phase,
  type PhaseId,
  type PhaseState,
} from "./workflowPhases";

const PHASE_LABELS: Record<PhaseId, MessageKey> = {
  prepare: "events.preparation",
  translation: "events.translation",
  review: "common.review",
};

const STATE_LABELS: Record<PhaseState, MessageKey> = {
  done: "common.completed",
  running: "common.running",
  paused: "common.paused",
  failed: "common.failed",
  pending: "common.pending",
  off: "progress.phaseOff",
};

const STATE_STYLES: Record<PhaseState, { icon: LucideIcon | null; name: string; fill: string }> = {
  done: { icon: Check, name: "text-foreground", fill: "bg-primary" },
  running: { icon: null, name: "font-medium text-status-info-foreground", fill: "bg-info" },
  paused: { icon: Pause, name: "font-medium text-foreground", fill: "bg-muted-foreground" },
  failed: { icon: CircleX, name: "font-medium text-status-danger-foreground", fill: "bg-destructive" },
  pending: { icon: Circle, name: "text-muted-foreground", fill: "bg-muted-foreground" },
  off: { icon: CircleDashed, name: "text-muted-foreground", fill: "bg-muted-foreground" },
};

export function WorkflowPanel({
  pid,
  msg,
  failure,
  projectError,
  connected = false,
  busy,
  initialized,
  projectStatus,
  segments,
}: {
  pid: string;
  msg: ProgressMessage | null;
  /** The run's terminal failure frame, which names it by code. */
  failure?: ProgressMessage | null;
  /** The reason the project saved when its run stopped; it survives a reload. */
  projectError?: string | null;
  connected?: boolean;
  busy: boolean;
  initialized: boolean;
  projectStatus?: string;
  /** Saved paragraph counts, or null until the chapter list arrives. */
  segments: { done: number; total: number } | null;
}) {
  const { t: tr } = useI18n();

  const query = useQuery({
    queryKey: ["workflow", pid],
    queryFn: () => api.getWorkflow(pid),
    refetchInterval: busy ? progressInterval(connected, 2500) : false,
  });
  const workflow = query.data;
  const cached = workflow?.progress;
  const cachedIsNewer =
    typeof cached?.updated_at === "string" &&
    !!msg?.updated_at &&
    Date.parse(cached.updated_at) > Date.parse(msg.updated_at);
  const stage =
    msg?.run_id &&
    msg.run_id === workflow?.run_id &&
    msg.label &&
    !cachedIsNewer
      ? msg
      : cached;
  const active = workflow?.status === "running";
  // A run that has started and not finished, whether or not it reported a
  // stage. An interrupted run stopped without being asked and resumes like a
  // paused one.
  const inRun =
    active ||
    workflow?.status === "paused" ||
    workflow?.status === "interrupted" ||
    workflow?.status === "error";
  const live = inRun ? stage : null;

  const label = live?.label ? String(live.label) : null;
  const textLabel = isTextProgressLabel(live?.payload);
  // Body translation reports a bare chapter title, which reads as nothing in
  // particular ("7") without saying what it is.
  const stageLabel = !label
    ? null
    : textLabel
      ? tr("workflowPanel.currentChapter", { title: label })
      : workflowStageLabel(label, label, tr);
  // Translation counts whole-book paragraphs, which its phase already shows.
  const stageCount =
    label && Number(live?.total) > 0 && stagePhase(label, textLabel) !== "translation"
      ? tr("workflow.stageCount", { done: Number(live?.done) || 0, total: Number(live?.total) })
      : null;
  // Held until the paragraph counts arrive too, so a finished book does not
  // flash "pending" before its checkmarks.
  const phases =
    workflow && segments
      ? workflowPhases({
          kind: workflow.kind,
          status: workflow.status,
          stages: workflow.stages,
          stage: live
            ? {
                label: label ?? undefined,
                textLabel,
                done: Number(live.done),
                total: Number(live.total),
              }
            : null,
          initialized,
          segments,
          projectStatus,
        })
      : null;
  // One reason, in the place the stage line would take. The failure frame
  // names it by code in the interface language, but only for the run it
  // ended: a resumed run on the same socket starts clean. The project's saved
  // reason also covers a pause, an interruption or a rejected start, survives
  // a reload, and is cleared by the next status change.
  const runFailure =
    workflow?.status === "error" && failure?.run_id === workflow.run_id ? failure : null;
  const runReason = runFailure ?? projectError;
  // A failed refresh sits beside the retained status instead of replacing it.
  const problems = [runReason, query.error].flatMap((error) =>
    error ? [errorMessage(error, tr)] : [],
  );
  // Only what the phases cannot say: where a run is, why it stopped, or that
  // it is still queued. A finished, ready or unstarted book needs no line.
  const stageLine = runReason
    ? null
    : inRun
      ? stageLabel || active
        ? { text: stageLabel ?? tr("workflowPanel.waitingForProgressUpdates"), count: stageCount }
        : null
      : workflow?.status === "queued"
        ? { text: statusLabel("queued", tr), count: null }
        : null;
  const quiet = !runReason && active && !!workflow?.progress_quiet;
  const detail = problems.length > 0 || !!stageLine || quiet;

  return (
    <section
      aria-label={tr("workflowPanel.currentWorkflow")}
      // Lifecycle marker, not chrome: a visible "live/polling" line flashed
      // "polling" on every load before the socket opened, and told users
      // nothing they could act on.
      data-progress-connection={connected ? "live" : "polling"}
      className={cn(cardSurface, "p-5")}
    >
      {/* The phases hold their place from the first paint, so the card does
          not change height when the workflow arrives. */}
      <ol aria-busy={phases ? undefined : true} className="grid grid-cols-3 gap-3">
        {phases
          ? phases.map((phase) => <PhaseItem key={phase.id} phase={phase} />)
          : PHASES.map((id) => <PhaseItem key={id} phase={{ id, state: "pending" }} loading />)}
      </ol>
      {/* While a run goes on, one line under the phases holds either its
          current stage or the reason it stopped, so a failure replaces the
          line instead of pushing the card down. */}
      <div className={cn("text-sm", detail && "mt-4 border-t border-subtle pt-4")}>
        {problems.length > 0 && (
          <div
            role="alert"
            className={cn(
              "space-y-1 text-status-danger-foreground [overflow-wrap:anywhere]",
              (stageLine || quiet) && "mb-1",
            )}
          >
            {problems.map((problem, index) => (
              <p key={index} className="flex items-start gap-1.5">
                <CircleX className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                <span className="min-w-0">{problem}</span>
              </p>
            ))}
          </div>
        )}
        {/* Kept mounted while it is empty, so the line that appears when a
            run starts or resumes is announced. */}
        <div role="status" aria-atomic="true" className="space-y-1 text-muted-foreground">
          {stageLine && (
            <p className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
              <span className="min-w-0 text-foreground [overflow-wrap:anywhere]">
                {stageLine.text}
              </span>
              {stageLine.count && <span className="shrink-0 tabular-nums">{stageLine.count}</span>}
            </p>
          )}
          {quiet && (
            <p>
              {tr("workflowPanel.noRecentProgress")}{" "}
              <Link className="text-primary underline underline-offset-4" to={`/projects/${pid}/events`}>
                {tr("common.eventLog")}
              </Link>
            </p>
          )}
        </div>
      </div>
    </section>
  );
}

/** One book phase; `loading` keeps its shape while the workflow is read. */
function PhaseItem({ phase, loading = false }: { phase: Phase; loading?: boolean }) {
  const { t: tr } = useI18n();
  const style = STATE_STYLES[phase.state];
  const Icon = style.icon;
  const fill =
    phase.state === "done"
      ? 100
      : phase.total
        ? Math.round(((phase.done ?? 0) / phase.total) * 100)
        : 0;
  const state = tr(STATE_LABELS[phase.state]);
  const count =
    phase.id === "translation" && phase.total
      ? tr("progress.segmentCount", { done: phase.done ?? 0, total: phase.total })
      : null;
  // Paragraph counts describe translation in every state; elsewhere the state
  // itself is the caption. A stopped run keeps both. A non-breaking space
  // keeps the caption's line while loading.
  const stopped = phase.state === "paused" || phase.state === "failed";
  const caption = loading ? "\u00a0" : count ? (stopped ? `${state} · ${count}` : count) : state;
  return (
    <li
      aria-current={phase.state === "running" ? "step" : undefined}
      data-state={loading ? undefined : phase.state}
      className="min-w-0 space-y-2"
    >
      <p
        className={cn(
          "flex items-center gap-1.5 text-sm",
          loading ? "text-muted-foreground" : style.name,
        )}
      >
        {loading ? (
          <span className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
        ) : Icon ? (
          <Icon
            className={cn(
              "h-3.5 w-3.5 shrink-0",
              phase.state === "done" && "text-status-success-foreground",
            )}
            aria-hidden="true"
          />
        ) : (
          <span
            className="mx-0.5 h-2 w-2 shrink-0 rounded-full bg-info ring ring-status-info"
            aria-hidden="true"
          />
        )}
        {tr(PHASE_LABELS[phase.id])}
      </p>
      <div
        aria-hidden="true"
        className={cn(
          "h-1.5 overflow-hidden rounded-full",
          phase.state === "off" ? "border border-dashed border-border" : "bg-chart-track",
        )}
      >
        <div className={cn("h-full rounded-full", style.fill)} style={{ width: `${fill}%` }} />
      </div>
      <p className="text-xs tabular-nums text-muted-foreground [overflow-wrap:anywhere]">
        {caption}
      </p>
    </li>
  );
}
