import { describe, expect, it } from "vitest";
import { connectionModels, isConnectionId, isModelReferenced, modelRefLabel, nextId, object, renameSelections, splitModelRef } from "./registry";

const llm = {
  models: { "ds/chat": {}, "or/org/model": {}, "ds/reasoner": {} },
  routes: { "translation.body": { model: "ds/chat", fallbacks: ["or/org/model"] }, "review.scan": { model: "ds/reasoner" } },
};

describe("registry helpers", () => {
  it("splits a model reference at the first slash only", () => {
    expect(splitModelRef("or/org/model")).toEqual({ provider: "or", model: "org/model" });
    expect(modelRefLabel("or/org/model")).toBe("or / org/model");
  });

  it("reads mappings defensively and finds free IDs", () => {
    expect(object(null)).toEqual({});
    expect(object([1])).toEqual({});
    expect(nextId("provider", ["provider1", "provider2"])).toBe("provider3");
    expect(isConnectionId("deep-seek_2")).toBe(true);
    expect(isConnectionId("2deep")).toBe(false);
    expect(isConnectionId("a/b")).toBe(false);
  });

  it("follows model renames in primary and fallback routes", () => {
    const routes = object(renameSelections(llm, { "or/org/model": "router/org/model" }).routes);
    expect(routes["translation.body"]).toEqual({ model: "ds/chat", fallbacks: ["router/org/model"] });
    expect(routes["review.scan"]).toEqual({ model: "ds/reasoner" });
  });

  it("knows which models stages use and which a connection owns", () => {
    expect(isModelReferenced(llm, "or/org/model")).toBe(true);
    expect(isModelReferenced(llm, "ds/unused")).toBe(false);
    expect(connectionModels(llm, "ds")).toEqual(["chat", "reasoner"]);
  });
});
