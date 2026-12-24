import { describe, expect, it } from "vitest";
import { mergeDocument, sameValue, setIn } from "./documents";

const saved = {
  llm: { preset: "deepseek", routes: { "translation.body": { model: "a/x" }, "review.scan": { model: "a/x" } } },
  pipeline: { polish: true, review: true },
};

describe("JSON documents", () => {
  it("writes nested fields without touching the original", () => {
    expect(setIn(saved, ["pipeline", "polish"], false)).toEqual({ ...saved, pipeline: { polish: false, review: true } });
    expect(saved.pipeline.polish).toBe(true);
    expect(setIn(saved, ["pipeline", "polish"], undefined).pipeline).toEqual({ review: true });
    expect(setIn({}, ["output", "about_page"], true)).toEqual({ output: { about_page: true } });
  });

  it("compares JSON values structurally", () => {
    expect(sameValue({ a: 1, b: [1, { c: 2 }] }, { b: [1, { c: 2 }], a: 1 })).toBe(true);
    expect(sameValue({ a: 1 }, { a: 1, b: undefined })).toBe(false);
    expect(sameValue([1], { 0: 1 })).toBe(false);
  });
});

describe("mergeDocument", () => {
  const mine = setIn(saved, ["pipeline", "polish"], false);

  it("keeps independent changes from both sides", () => {
    const theirs = setIn(setIn(saved, ["pipeline", "review"], false), ["output"], { about_page: false });
    expect(mergeDocument(saved, mine, theirs)).toEqual({
      llm: saved.llm,
      pipeline: { polish: false, review: false },
      output: { about_page: false },
    });
  });

  it("carries removed fields over", () => {
    const removed = setIn(saved, ["llm", "routes", "review.scan"], undefined);
    const merged = mergeDocument(saved, removed, setIn(saved, ["pipeline", "review"], false));
    expect(merged).toEqual({ ...removed, pipeline: { polish: true, review: false } });
  });

  it("refuses when one field got two different values, and accepts the same value twice", () => {
    const theirs = setIn(saved, ["llm", "routes", "translation.body", "model"], "b/y");
    const other = setIn(saved, ["llm", "routes", "translation.body", "model"], "c/z");
    expect(mergeDocument(saved, other, theirs)).toBeUndefined();
    expect(mergeDocument(saved, theirs, theirs)).toEqual(theirs);
  });
});
