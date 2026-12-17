// Pure phase derivation for the overview. It has no runtime imports, so the
// Node source tests can load it directly.

export type PhaseId = "prepare" | "translation" | "review";
export type PhaseState = "done" | "running" | "paused" | "failed" | "pending" | "off";

export interface Phase {
  id: PhaseId;
  state: PhaseState;
  /** Progress inside the phase, when it is known. */
  done?: number;
  total?: number;
}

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

export const PHASES: readonly PhaseId[] = ["prepare", "translation", "review"];

// Keys the pipeline reports, by the phase that raises them. Keys missing here
// (task start/finish, legacy prose) fall back to the workflow kind.
const STAGE_PHASES: Record<string, PhaseId> = {
  parsing: "prepare",
  parsed: "prepare",
  locateSource: "prepare",
  locateProgress: "prepare",
  language: "prepare",
  prescan: "prepare",
  style: "prepare",
  synopsis: "prepare",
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
  // Stopped without being asked (a worker or process exit); it resumes the
  // same way as a pause.
  interrupted: "paused",
  error: "failed",
};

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
  if (kind === "parse" || kind === "prepare" || !initialized) return "prepare";
  return "translation";
}

/** Place the latest run on the three book phases.
 *
 * The live phase comes from the run's own progress; every other phase is read
 * from saved project facts, never inferred from the configured plan.
 */
export function workflowPhases(input: PhaseInput): Phase[] {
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
  const after = (id: PhaseId) =>
    current !== null && PHASES.indexOf(id) > PHASES.indexOf(current);
  const segments = input.segments && input.segments.total > 0 ? input.segments : null;

  return PHASES.map((id): Phase => {
    let state: PhaseState;
    if (id === current && live) state = live;
    else if (id === "review" && review && !review.enabled) state = "off";
    else if (after(id)) state = "pending";
    else if (id === "prepare") state = input.initialized ? "done" : "pending";
    else if (id === "translation")
      state = segments && segments.done >= segments.total ? "done" : "pending";
    else state = reviewed ? "done" : "pending";

    if (id === "translation") {
      // Live frames carry the same whole-book paragraph counts, only fresher.
      const frame =
        id === current && reported === "translation" && Number(input.stage?.total) > 0
          ? { done: Number(input.stage?.done) || 0, total: Number(input.stage?.total) }
          : segments;
      return frame
        ? { id, state, done: Math.min(frame.done, frame.total), total: frame.total }
        : { id, state };
    }
    if (id === current && reported === id && Number(input.stage?.total) > 0) {
      const total = Number(input.stage?.total);
      return { id, state, done: Math.min(Number(input.stage?.done) || 0, total), total };
    }
    return { id, state };
  });
}
