// The overview places a run on three book phases. The live phase must come from
// the run's own progress, and the others from saved facts, never from the plan.
import assert from "node:assert/strict";
import { test } from "node:test";

import { stagePhase, workflowPhases } from "../src/features/progress/workflowPhases.ts";

const plan = [
  { id: "prepare", enabled: true },
  { id: "book_understanding", enabled: true },
  { id: "translation", enabled: true },
  { id: "review", enabled: true },
  { id: "review_autofix", enabled: true },
];
const base = {
  kind: "translation",
  status: "running",
  stages: plan,
  stage: null,
  initialized: true,
  segments: { done: 15, total: 24 },
};
const states = (phases) => phases.map((phase) => phase.state);

test("stage keys and chapter titles map to their phase", () => {
  assert.equal(stagePhase("progress.stage.prescan", false), "prepare");
  assert.equal(stagePhase("progress.stage.chapter:3", false), "translation");
  assert.equal(stagePhase("Chapter Two: The Road", true), "translation");
  assert.equal(stagePhase("progress.stage.reviewRound:2", false), "review");
  assert.equal(stagePhase("progress.stage.reviewRound1", false), "review");
  assert.equal(stagePhase("progress.stage.publishingAutofix", false), "review");
  // Task boundaries and unmarked prose belong to no phase.
  assert.equal(stagePhase("progress.stage.taskStart", false), null);
  assert.equal(stagePhase("Translating chapter titles…", false), null);
  assert.equal(stagePhase(undefined, false), null);
});

test("a running translation shows its live paragraph counts", () => {
  const phases = workflowPhases({
    ...base,
    stage: { label: "Chapter Two", textLabel: true, done: 17, total: 24 },
  });
  assert.deepEqual(states(phases), ["done", "running", "pending"]);
  assert.deepEqual(phases[1], { id: "translation", state: "running", done: 17, total: 24 });
});

test("preparation runs before initialization and counts its own stage", () => {
  const phases = workflowPhases({
    ...base,
    initialized: false,
    segments: { done: 0, total: 24 },
    stage: { label: "progress.stage.prescan", textLabel: false, done: 3, total: 5 },
  });
  assert.deepEqual(states(phases), ["running", "pending", "pending"]);
  assert.deepEqual(phases[0], { id: "prepare", state: "running", done: 3, total: 5 });
  assert.deepEqual(phases[1], { id: "translation", state: "pending", done: 0, total: 24 });
});

test("a run without a stage falls back to its kind", () => {
  assert.deepEqual(states(workflowPhases({ ...base })), ["done", "running", "pending"]);
  assert.deepEqual(
    states(workflowPhases({ ...base, kind: "review", segments: { done: 24, total: 24 } })),
    ["done", "done", "running"],
  );
  assert.deepEqual(
    states(workflowPhases({ ...base, kind: "parse", initialized: false })),
    ["running", "pending", "pending"],
  );
});

test("paused and failed runs keep their phase", () => {
  const stage = { label: "progress.stage.reviewRound:1", textLabel: false, done: 120, total: 240 };
  const full = { done: 24, total: 24 };
  assert.deepEqual(
    states(workflowPhases({ ...base, status: "paused", stage, segments: full })),
    ["done", "done", "paused"],
  );
  // A worker or process exit interrupts the run; it resumes like a pause.
  assert.deepEqual(
    states(workflowPhases({ ...base, status: "interrupted", stage, segments: full })),
    ["done", "done", "paused"],
  );
  assert.deepEqual(
    states(workflowPhases({ ...base, status: "error", stage, segments: full })),
    ["done", "done", "failed"],
  );
});

test("a completed run is done through review only when review was enabled", () => {
  const full = { done: 24, total: 24 };
  assert.deepEqual(
    states(workflowPhases({ ...base, status: "done", segments: full })),
    ["done", "done", "done"],
  );
  const noReview = plan.map((stage) =>
    stage.id.startsWith("review") ? { ...stage, enabled: false } : stage,
  );
  assert.deepEqual(
    states(workflowPhases({ ...base, status: "done", stages: noReview, segments: full })),
    ["done", "done", "off"],
  );
  // The latest job can still be a single-chapter run saved by an earlier
  // version. It planned no review, so review is neither done nor off.
  assert.deepEqual(
    states(workflowPhases({
      ...base,
      kind: "chapter_translation",
      status: "done",
      stages: plan.filter((stage) => !stage.id.startsWith("review")),
      segments: full,
    })),
    ["done", "done", "pending"],
  );
});

test("phases after the live one stay pending whatever earlier runs saved", () => {
  const phases = workflowPhases({
    ...base,
    projectStatus: "reviewed",
    segments: { done: 24, total: 24 },
    stage: { label: "progress.stage.language", textLabel: false },
  });
  assert.deepEqual(states(phases), ["running", "pending", "pending"]);
});

test("an idle project reads every phase from saved facts", () => {
  for (const stages of [[{ id: "parse", enabled: true }], plan]) {
    assert.deepEqual(
      states(workflowPhases({ ...base, kind: "parse", status: "done", stages, initialized: false })),
      ["pending", "pending", "pending"],
    );
  }
  assert.deepEqual(
    states(workflowPhases({ ...base, status: "not_started", projectStatus: "reviewed",
      segments: { done: 24, total: 24 } })),
    ["done", "done", "done"],
  );
  // Without chapter counts the translation phase carries no numbers.
  const phases = workflowPhases({ ...base, status: "not_started", segments: null });
  assert.deepEqual(phases[1], { id: "translation", state: "pending" });
});
