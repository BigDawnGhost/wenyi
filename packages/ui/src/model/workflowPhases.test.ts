// The overview places a run on three book phases. The live phase must come from
// the run's own progress, and the others from saved facts, never from the plan.
import { describe, expect, it } from "vitest";
import type { Workflow, WorkflowPhase } from "./types";
import { currentStage, stagePhase, taskControl, workflowPercent, workflowPhases, type PhaseInput } from "./workflowPhases";

const plan = [
  { id: "prepare", enabled: true },
  { id: "book_understanding", enabled: true },
  { id: "translation", enabled: true },
  { id: "review", enabled: true },
  { id: "review_autofix", enabled: true },
];
const base: PhaseInput = {
  kind: "translation",
  status: "running",
  stages: plan,
  stage: null,
  initialized: true,
  segments: { done: 15, total: 24 },
};
const states = (phases: WorkflowPhase[]) => phases.map((phase) => phase.state);
const full = { done: 24, total: 24 };

describe("workflowPhases", () => {
  it("maps stage keys and chapter titles to their phase", () => {
    expect(stagePhase("progress.stage.prescan", false)).toBe("preparation");
    expect(stagePhase("progress.stage.chapter:3", false)).toBe("translation");
    expect(stagePhase("Chapter Two: The Road", true)).toBe("translation");
    expect(stagePhase("progress.stage.reviewRound:2", false)).toBe("review");
    expect(stagePhase("progress.stage.reviewRound1", false)).toBe("review");
    expect(stagePhase("progress.stage.publishingAutofix", false)).toBe("review");
    // Task boundaries and unmarked prose belong to no phase.
    expect(stagePhase("progress.stage.taskStart", false)).toBeNull();
    expect(stagePhase("Translating chapter titles…", false)).toBeNull();
    expect(stagePhase(undefined, false)).toBeNull();
  });

  it("shows a running translation's live paragraph counts", () => {
    const phases = workflowPhases({ ...base, stage: { label: "Chapter Two", textLabel: true, done: 17, total: 24 } });
    expect(states(phases)).toEqual(["done", "running", "pending"]);
    expect(phases[1]).toEqual({ id: "translation", state: "running", done: 17, total: 24 });
  });

  it("runs preparation before initialization and counts its own stage", () => {
    const phases = workflowPhases({
      ...base,
      initialized: false,
      segments: { done: 0, total: 24 },
      stage: { label: "progress.stage.prescan", textLabel: false, done: 3, total: 5 },
    });
    expect(states(phases)).toEqual(["running", "pending", "pending"]);
    expect(phases[0]).toEqual({ id: "preparation", state: "running", done: 3, total: 5 });
    expect(phases[1]).toEqual({ id: "translation", state: "pending", done: 0, total: 24 });
  });

  it("falls back to the run kind without a stage", () => {
    expect(states(workflowPhases(base))).toEqual(["done", "running", "pending"]);
    expect(states(workflowPhases({ ...base, kind: "review", segments: full }))).toEqual(["done", "done", "running"]);
    expect(states(workflowPhases({ ...base, kind: "parse", initialized: false }))).toEqual(["running", "pending", "pending"]);
  });

  it("keeps the phase of paused, interrupted and failed runs", () => {
    const stage = { label: "progress.stage.reviewRound:1", textLabel: false, done: 120, total: 240 };
    expect(states(workflowPhases({ ...base, status: "paused", stage, segments: full }))).toEqual(["done", "done", "paused"]);
    // A worker or process exit interrupts the run; it resumes like a pause.
    expect(states(workflowPhases({ ...base, status: "interrupted", stage, segments: full }))).toEqual(["done", "done", "paused"]);
    expect(states(workflowPhases({ ...base, status: "error", stage, segments: full }))).toEqual(["done", "done", "failed"]);
  });

  it("completes review only when the run enabled it", () => {
    expect(states(workflowPhases({ ...base, status: "done", segments: full }))).toEqual(["done", "done", "done"]);
    const noReview = plan.map((stage) => (stage.id.startsWith("review") ? { ...stage, enabled: false } : stage));
    expect(states(workflowPhases({ ...base, status: "done", stages: noReview, segments: full }))).toEqual(["done", "done", "off"]);
    // A single-chapter run saved by an earlier version planned no review: neither done nor off.
    expect(
      states(
        workflowPhases({
          ...base,
          kind: "chapter_translation",
          status: "done",
          stages: plan.filter((stage) => !stage.id.startsWith("review")),
          segments: full,
        }),
      ),
    ).toEqual(["done", "done", "pending"]);
  });

  it("keeps phases after the live one pending whatever earlier runs saved", () => {
    const phases = workflowPhases({
      ...base,
      projectStatus: "reviewed",
      segments: full,
      stage: { label: "progress.stage.language", textLabel: false },
    });
    expect(states(phases)).toEqual(["running", "pending", "pending"]);
  });

  it("reads every phase of an idle project from saved facts", () => {
    for (const stages of [[{ id: "parse", enabled: true }], plan]) {
      expect(states(workflowPhases({ ...base, kind: "parse", status: "done", stages, initialized: false }))).toEqual([
        "pending",
        "pending",
        "pending",
      ]);
    }
    expect(
      states(workflowPhases({ ...base, status: "not_started", projectStatus: "reviewed", segments: full })),
    ).toEqual(["done", "done", "done"]);
    // Without chapter counts the translation phase carries no numbers.
    expect(workflowPhases({ ...base, status: "not_started", segments: null })[1]).toEqual({ id: "translation", state: "pending" });
  });
});

describe("summaries", () => {
  const workflow = (phases: WorkflowPhase[], stage: string | null = null) =>
    ({ phases, stage, error: null }) as unknown as Workflow;

  it("averages only the planned phases", () => {
    expect(
      workflowPercent(
        workflow([
          { id: "preparation", state: "done" },
          { id: "translation", state: "running", done: 1, total: 2 },
          { id: "review", state: "off" },
        ]),
      ),
    ).toBe(75);
    expect(workflowPercent(workflow([]))).toBe(0);
  });

  it("names the live phase with its stage line", () => {
    const phases: WorkflowPhase[] = [
      { id: "preparation", state: "done" },
      { id: "translation", state: "paused" },
      { id: "review", state: "pending" },
    ];
    expect(currentStage(workflow(phases, "Chapter 3"))).toEqual({ phase: "translation", text: "Chapter 3" });
    expect(currentStage(workflow(phases))).toBeNull();
  });
});

describe("taskControl", () => {
  it("offers one control for each project state", () => {
    expect(taskControl({ status: "translating", fmt: "epub" }, true)).toEqual({ action: "pause", stopping: false });
    expect(taskControl({ status: "pausing", fmt: "epub" }, true)).toEqual({ action: "pause", stopping: true });
    expect(taskControl({ status: "parsing", fmt: null }, true)).toBeNull();
    expect(taskControl({ status: "paused", fmt: "epub" }, false)).toEqual({ action: "resume", stopping: false });
    expect(taskControl({ status: "error", fmt: "epub" }, false)).toEqual({ action: "resume", stopping: false });
    expect(taskControl({ status: "ready", fmt: "epub" }, false)).toEqual({ action: "translate", stopping: false });
    expect(taskControl({ status: "done", fmt: "epub" }, false)).toBeNull();
    expect(taskControl({ status: "reviewed", fmt: "epub" }, false)).toBeNull();
    expect(taskControl({ status: "created", fmt: null }, false)).toBeNull();
    expect(taskControl(undefined, false)).toBeNull();
  });
});
