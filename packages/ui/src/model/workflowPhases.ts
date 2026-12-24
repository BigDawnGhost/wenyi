import type { PhaseId, PhaseState, Workflow, WorkflowPhase } from "./types";

/**
 * Pure phase derivation for the project bar, status popover and overview. The live phase comes
 * from the run's own progress; every other phase is read from saved project facts, never
 * inferred from the configured plan.
 */

export const PHASE_ORDER: readonly PhaseId[] = ["preparation", "translation", "review"];

export interface PhaseInput {
  /** Latest workflow kind and status, as `/workflow` reports them. */
  kind: string;
  status: string;
  stages: ReadonlyArray<{ id: string; enabled: boolean }>;
  /** Latest stage frame of a live run, with its counts. */
  stage?: { label?: string; textLabel: boolean; done?: number; total?: number } | null;
  initialized: boolean;
  /** Saved translated/source paragraph counts across chapters. */
  segments: { done: number; total: number } | null;
  projectStatus?: string;
}

// Keys the pipeline reports, by the phase that raises them. Keys missing here
// (task start/finish, legacy prose) fall back to the workflow kind.
const STAGE_PHASES: Record<string, PhaseId> = {
  parsing: "preparation",
  parsed: "preparation",
  locateSource: "preparation",
  locateProgress: "preparation",
  language: "preparation",
  prescan: "preparation",
  style: "preparation",
  synopsis: "preparation",
  chapter: "translation",
  translationDone: "translation",
  reviewChapters: "review",
  reviewCheckpoint: "review",
  reviewPrepare: "review",
  reviewRound: "review",
  reviewRound1: "review",
  arbitration: "review",
  shadowRevision: "review",
  publishingAutofix: "review",
};

const LIVE: Record<string, PhaseState> = {
  running: "running",
  paused: "paused",
  // Stopped without being asked (a worker or process exit); it resumes the same way as a pause.
  interrupted: "paused",
  error: "failed",
};

/** Workflow statuses of a run that started and has not finished. */
export const IN_RUN_STATUSES: readonly string[] = Object.keys(LIVE);

export function stagePhase(label: string | undefined, textLabel: boolean): PhaseId | null {
  if (!label) return null;
  // Body translation reports the chapter title itself, marked as literal text.
  if (textLabel) return "translation";
  const prefix = "progress.stage.";
  if (!label.startsWith(prefix)) return null;
  const key = label.slice(prefix.length).split(":")[0];
  return Object.hasOwn(STAGE_PHASES, key) ? STAGE_PHASES[key] : null;
}

function kindPhase(kind: string, initialized: boolean): PhaseId {
  if (kind === "review") return "review";
  if (kind === "parse" || kind === "prepare" || !initialized) return "preparation";
  return "translation";
}

/** Place the latest run on the three book phases. */
export function workflowPhases(input: PhaseInput): WorkflowPhase[] {
  const live = LIVE[input.status];
  const reported = input.stage ? stagePhase(input.stage.label, input.stage.textLabel) : null;
  const current = live ? (reported ?? kindPhase(input.kind, input.initialized)) : null;
  const review = input.stages.find((stage) => stage.id === "review");
  // Only a book translation or a review run passes through review, and only
  // when its frozen plan enabled it.
  const reviewed =
    input.projectStatus === "reviewed" ||
    (input.status === "done" &&
      (input.kind === "translation" || input.kind === "review") &&
      review?.enabled === true);
  const after = (id: PhaseId) => current !== null && PHASE_ORDER.indexOf(id) > PHASE_ORDER.indexOf(current);
  const segments = input.segments && input.segments.total > 0 ? input.segments : null;
  const stageTotal = Number(input.stage?.total);
  const stageDone = Number(input.stage?.done) || 0;

  return PHASE_ORDER.map((id): WorkflowPhase => {
    let state: PhaseState;
    if (id === current && live) state = live;
    else if (id === "review" && review && !review.enabled) state = "off";
    else if (after(id)) state = "pending";
    else if (id === "preparation") state = input.initialized ? "done" : "pending";
    else if (id === "translation") state = segments && segments.done >= segments.total ? "done" : "pending";
    else state = reviewed ? "done" : "pending";

    if (id === "translation") {
      // Live frames carry the same whole-book paragraph counts, only fresher.
      const frame =
        id === current && reported === "translation" && stageTotal > 0
          ? { done: stageDone, total: stageTotal }
          : segments;
      return frame ? { id, state, done: Math.min(frame.done, frame.total), total: frame.total } : { id, state };
    }
    if (id === current && reported === id && stageTotal > 0) {
      return { id, state, done: Math.min(stageDone, stageTotal), total: stageTotal };
    }
    return { id, state };
  });
}

export function phasePercent(phase: WorkflowPhase): number {
  if (phase.state === "done") return 100;
  if (!phase.total) return 0;
  return Math.max(0, Math.min(100, Math.round(((phase.done ?? 0) / phase.total) * 100)));
}

/** Overall progress across the phases the run plans; a disabled review does not count. */
export function workflowPercent(workflow: Pick<Workflow, "phases">): number {
  const counted = workflow.phases.filter((phase) => phase.state !== "off");
  if (counted.length === 0) return 0;
  const sum = counted.reduce((acc, phase) => acc + phasePercent(phase), 0);
  return Math.round(sum / counted.length);
}

/**
 * The phase a started run sits on (running, paused or failed) with the run's translated stage
 * line, or null when no run is under way or it has reported nothing to show.
 */
export function currentStage(workflow: Workflow): { phase: PhaseId; text: string } | null {
  const live = workflow.phases.find((p) => p.state === "running" || p.state === "paused" || p.state === "failed");
  if (!live || !workflow.stage) return null;
  return { phase: live.id, text: workflow.stage };
}

export type TaskAction = "translate" | "pause" | "resume";

// A finished book offers no task control: starting again would only re-run the
// workflow over chapters that are already translated.
const COMPLETED_STATUSES = new Set(["done", "reviewed"]);

/**
 * Which single task control a project offers, as data: pause while a run owns it, resume after a
 * pause or failure, start when a parsed source has not been finished. `stopping` marks a pause
 * that the backend is still carrying out.
 */
export function taskControl(
  project: { status?: string | null; fmt?: string | null } | undefined,
  busy: boolean,
): { action: TaskAction; stopping: boolean } | null {
  const status = project?.status ?? "";
  if (!project) return null;
  if (busy) return status === "parsing" ? null : { action: "pause", stopping: status === "pausing" };
  if (status === "paused" || status === "error") return { action: "resume", stopping: false };
  if (!COMPLETED_STATUSES.has(status) && project.fmt) return { action: "translate", stopping: false };
  return null;
}
