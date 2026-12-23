import { describe, expect, it } from "vitest";
import { applyDraft, EMPTY_DRAFT, getIn, sameValue, setIn, touches, withChange } from "./draft";

const saved = {
  llm: { preset: "deepseek", routes: { "translation.body": { model: "a/x" }, "review.scan": { model: "a/x" } } },
  pipeline: { polish: true, review: true },
  output: { about_page: true },
};

describe("settings draft", () => {
  it("reads and writes nested fields without touching the original", () => {
    const next = setIn(saved, ["pipeline", "polish"], false);
    expect(getIn(next, ["pipeline", "polish"])).toBe(false);
    expect(saved.pipeline.polish).toBe(true);
    expect(getIn(setIn(saved, ["output", "about_page"], undefined), ["output"])).toEqual({});
    expect(getIn(saved, ["missing", "field"])).toBeUndefined();
  });

  it("compares JSON values structurally", () => {
    expect(sameValue({ a: 1, b: [1, { c: 2 }] }, { b: [1, { c: 2 }], a: 1 })).toBe(true);
    expect(sameValue({ a: 1 }, { a: 1, b: undefined })).toBe(false);
    expect(sameValue([1], { 0: 1 })).toBe(false);
  });

  it("drops a change that returns a field to its saved value", () => {
    const changed = withChange(EMPTY_DRAFT, saved, ["pipeline", "polish"], false);
    expect(changed.size).toBe(1);
    expect(withChange(changed, saved, ["pipeline", "polish"], true).size).toBe(0);
  });

  it("replaces nested changes when a whole field changes, and reverts relative to it", () => {
    let draft = withChange(EMPTY_DRAFT, saved, ["llm", "routes", "review.scan"], { model: "b/y" });
    const routes = { "translation.body": { model: "b/y" }, "review.scan": { model: "a/x" } };
    draft = withChange(draft, saved, ["llm", "routes"], routes);
    expect([...draft.values()].map((entry) => entry.path)).toEqual([["llm", "routes"]]);
    // Choosing the saved model again after a whole-routes change still records the change.
    draft = withChange(draft, saved, ["llm", "routes", "translation.body"], { model: "a/x" });
    expect(getIn(applyDraft(saved, draft), ["llm", "routes", "translation.body", "model"])).toBe("a/x");
  });

  it("clears the preset only when a model field changes", () => {
    const flow = withChange(EMPTY_DRAFT, saved, ["pipeline", "review"], false);
    expect(getIn(applyDraft(saved, flow), ["llm", "preset"])).toBe("deepseek");
    const models = withChange(flow, saved, ["llm", "routes", "review.scan"], { model: "b/y" });
    const effective = applyDraft(saved, models);
    expect(getIn(effective, ["llm", "preset"])).toBeNull();
    expect(getIn(effective, ["pipeline", "review"])).toBe(false);
  });

  it("tells which sections hold changes", () => {
    const draft = withChange(EMPTY_DRAFT, saved, ["llm", "routes", "review.scan"], { model: "b/y" });
    expect(touches(draft, ["llm", "routes"])).toBe(true);
    expect(touches(draft, ["llm", "routes", "review.scan", "model"])).toBe(true);
    expect(touches(draft, ["pipeline"])).toBe(false);
  });
});
