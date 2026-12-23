import { describe, expect, it, vi } from "vitest";

// The derivation never reaches the host; the hook modules only need the import to resolve.
vi.mock("../platform", () => ({ platform: () => ({}) }));

import { createTranslator } from "../i18n/catalog";
import type { WorkflowOut } from "../model/types";
import type { LiveProgress } from "./useProgress";
import { deriveWorkflow, type WorkflowFacts } from "./useWorkflow";

const en = createTranslator("en");
const zh = createTranslator("zh-CN");
const saved: WorkflowOut = {
  source: "snapshot",
  kind: "translation",
  status: "running",
  run_id: "run-1",
  review_id: null,
  stages: [
    { id: "prepare", label: "prepare", enabled: true },
    { id: "translation", label: "translation", enabled: true },
    { id: "review", label: "review", enabled: false },
  ],
  progress: null,
  progress_quiet: false,
};
const idle: LiveProgress = { frame: null, failure: null, connected: true };
const facts = (over: Partial<WorkflowFacts> = {}): WorkflowFacts => ({
  saved,
  project: { status: "translating", initialized: true, error: null, total_word_count: 0 },
  chapters: [
    { word_count: 10, target_word_count: 10 },
    { word_count: 10, target_word_count: 2 },
  ],
  live: idle,
  ...over,
});

describe("deriveWorkflow", () => {
  it("waits for progress while a run has reported nothing", () => {
    const workflow = deriveWorkflow(facts(), en);
    expect(workflow.stage).toBe("Waiting for progress updates");
    expect(workflow.error).toBeNull();
    expect(workflow.phases.map((phase) => phase.state)).toEqual(["done", "running", "off"]);
    expect(workflow.phases[1]).toMatchObject({ done: 12, total: 20 });
  });

  it("prefers a fresher live frame of the same run over the saved snapshot", () => {
    const workflow = deriveWorkflow(
      facts({
        saved: {
          ...saved,
          progress: { run_id: "run-1", label: "progress.stage.prescan", updated_at: "2026-01-01T00:00:00Z" },
        },
        live: {
          ...idle,
          frame: {
            kind: "translation",
            run_id: "run-1",
            label: "Chapter Two",
            payload: { label_kind: "text" },
            done: 15,
            total: 20,
            updated_at: "2026-01-01T00:00:05Z",
          },
        },
      }),
      en,
    );
    expect(workflow.stage).toBe("Current chapter: Chapter Two");
    expect(workflow.phases[1]).toMatchObject({ state: "running", done: 15, total: 20 });
  });

  it("ignores a frame from another run and counts non-translation stages", () => {
    const workflow = deriveWorkflow(
      facts({
        saved: { ...saved, progress: { run_id: "run-1", label: "progress.stage.prescan", done: 3, total: 5 } },
        project: { status: "preparing", initialized: false, error: null, total_word_count: 0 },
        live: { ...idle, frame: { kind: "translation", run_id: "run-0", label: "Old chapter" } },
      }),
      zh,
    );
    expect(workflow.stage).toBe(`${zh("progress.stage.prescan")}（3/5）`);
    expect(workflow.phases[0]).toMatchObject({ id: "preparation", state: "running", done: 3, total: 5 });
  });

  it("shows the failure frame of the run that failed, by code", () => {
    const workflow = deriveWorkflow(
      facts({
        saved: { ...saved, status: "error" },
        project: { status: "error", initialized: true, error: "raw server text", total_word_count: 0 },
        live: { ...idle, failure: { kind: "error", run_id: "run-1", code: "queue_unavailable", message: "Queue down" } },
      }),
      en,
    );
    expect(workflow.error).toBe(en("error.queueUnavailable"));
    expect(workflow.stage).toBeNull();
    expect(workflow.phases[1].state).toBe("failed");
  });

  it("falls back to the project's saved reason and labels a queued run", () => {
    const failed = deriveWorkflow(
      facts({
        saved: { ...saved, status: "error" },
        project: { status: "error", initialized: true, error: "Model refused", total_word_count: 0 },
        live: { ...idle, failure: { kind: "error", run_id: "run-0", code: "project_busy" } },
      }),
      en,
    );
    expect(failed.error).toBe("Model refused");
    expect(deriveWorkflow(facts({ saved: { ...saved, status: "queued" } }), en).stage).toBe("Queued");
    expect(deriveWorkflow(facts({ saved: { ...saved, status: "done" } }), en).stage).toBeNull();
  });

  it("carries no translation counts until the chapter list is known", () => {
    expect(deriveWorkflow(facts({ chapters: undefined }), en).phases[1]).toEqual({ id: "translation", state: "running" });
  });
});
